"""The ``speech_normalize`` stage (docs/AI_PIPELINE.md §2.5): constrained ASR correction, English
translation and mentions from one batched model call (one per ``MAX_UTTERANCES_PER_CALL``
utterances), then code checks.

Code checks. §2.5 lists the first four; the ones marked * are added here:
- an item must name an utterance that was sent; a second item for the same utterance is ignored;
- ``textOriginal`` must equal the stored text byte for byte, otherwise the item is rejected and the
  utterance stays
  untranslated (status ``text_mismatch``);
- a correction is kept only when its ``lexiconId`` exists and that entry's variants include ``to``.
  * ``from`` must be whole words of the text, and * it must pass the candidate rule against ``to``
    (lexicon/fuzzy.py ``similar``),
  so a correction can fix a misheard word but cannot swap one ingredient for another.
  ``textCorrected`` is then rebuilt by code from the kept corrections with the lexicon's spelling,
  so it holds no model-written words;
- ``numeralParsed`` (and * ``unitParsed``) must agree with numerals.py on the same span, otherwise
  the mention is marked ``conflict`` and cannot support an ``observed`` quantity;
- * a mention's span must occur in the text, and an unknown ``lexiconId`` becomes null.

Utterances without an answer (the call limit, a refusal) are ``not_analyzed``: they keep the cook's
own words, without translation or mentions, and the job goes on.

``transcript.json`` is never changed. ``speech_normalized.json`` holds the merged transcript
(``textCorrected``, ``translationEn``) that later stages read, plus the checked items. Logs and
metrics carry counts only, no text.
"""

from __future__ import annotations

import copy
import math
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from backend.app.pipeline.agents.calls import ask
from backend.app.pipeline.agents.ports import ModelRefused
from backend.app.pipeline.agents.ports import TextModel as TextModel
from backend.app.pipeline.answers import SavedAnswers
from backend.app.pipeline.config import MAX_UTTERANCES_PER_CALL, PROMPT_VERSION
from backend.app.pipeline.context import CallBudget, StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import artifact_key, transcript_key
from backend.app.pipeline.lexicon.fuzzy import FuzzyIndex, similar
from backend.app.pipeline.lexicon.loader import Lexicon, default_lexicon, match_key
from backend.app.pipeline.prompts import evidence_json, load_prompt
from backend.app.pipeline.schemas.speech import (
    CheckedMention,
    Correction,
    ItemStatus,
    Mention,
    NormalizedUtterance,
    SpeechNormalizationOutput,
    SpeechNormalized,
    UtteranceNormalization,
)
from backend.app.pipeline.speech.numerals import (
    DESCRIPTORS,
    MULTI_TOKEN_UNITS,
    UNITS,
    find_quantities,
)
from backend.app.pipeline.speech.transcribe import JsonStore

ROLE = "speech"  # TextModel role → SPEECH_MODEL_ID
DEFAULT_EFFORT = "medium"  # MODEL_EFFORT_SPEECH
UNIT_CODES: tuple[str, ...] = tuple(
    sorted(
        {unit for unit, _ in UNITS.values()}
        | {unit for unit, _ in MULTI_TOKEN_UNITS.values()}
        | {unit for _, unit in DESCRIPTORS}
    )
)
_WORD_EDGE = set("।॥.,;:?!\"'()[]")

FAILED = "Speech processing failed. You can retry."


def speech_normalized_key(job_id: str) -> str:
    return artifact_key(job_id, "speech_normalized.json")


# --- prompt --------------------------------------------------------------------------------------


def build_prompt(utterances: Sequence[Mapping[str, Any]], index: FuzzyIndex) -> tuple[str, str]:
    """(system, user) for one call. Lexicon candidates come from the fuzzy index, never from the
    model."""
    evidence = {
        "utterances": [
            {
                "id": u["id"],
                "textOriginal": u["textOriginal"],
                "lowConfidenceSpans": list(u.get("lowConfidenceSpans") or []),
                "candidates": [
                    {"lexiconId": c.lexicon_id, "term": c.term, "heard": c.span}
                    for c in index.candidates(u["textOriginal"])
                ],
            }
            for u in utterances
        ]
    }
    return load_prompt("speech_normalize").render(
        unit_codes=", ".join(UNIT_CODES), evidence=evidence_json(evidence)
    )


# --- checks --------------------------------------------------------------------------------------


def _occurrences(text: str, phrase: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    if not phrase:
        return out
    i = text.find(phrase)
    while i != -1:
        out.append((i, i + len(phrase)))
        i = text.find(phrase, i + 1)
    return out


def _whole_words(text: str, phrase: str) -> list[tuple[int, int]]:
    """Occurrences of ``phrase`` that start and end at word edges (space, punctuation or the ends of
    the text)."""
    if phrase != phrase.strip():
        return []

    def edge(i: int) -> bool:
        return i < 0 or i >= len(text) or text[i].isspace() or text[i] in _WORD_EDGE

    return [(i, j) for i, j in _occurrences(text, phrase) if edge(i - 1) and edge(j)]


def check_corrections(
    text: str, corrections: Sequence[Correction], lexicon: Lexicon, enabled: bool = True
) -> tuple[str | None, list[Correction], list[str]]:
    """(text_corrected or None, kept corrections, flags). The corrected text uses the lexicon's
    spelling."""
    if not enabled:
        return None, [], ["correction_disabled"] * len(corrections)
    current, kept, flags = text, [], []
    for c in corrections:
        entry = lexicon.get(c.lexicon_id)
        spelling = (
            None
            if entry is None
            else next((t for t in entry.terms if match_key(t) == match_key(c.to)), None)
        )
        if entry is None:
            flags.append("correction_rejected:unknown_lexicon_id")
        elif spelling is None:
            flags.append("correction_rejected:to_not_in_lexicon")
        elif match_key(c.from_) == match_key(spelling):
            flags.append("correction_rejected:no_change")
        elif not similar(c.from_, spelling):
            flags.append("correction_rejected:not_similar")
        elif not (spans := _whole_words(current, c.from_)):
            flags.append("correction_rejected:from_not_in_text")
        else:
            for i, j in reversed(spans):
                current = current[:i] + spelling + current[j:]
            kept.append(c.model_copy(update={"to": spelling, "lexicon_id": entry.id}))
    return (current if kept else None), kept, flags


def check_mentions(
    original: str, corrected: str | None, mentions: Sequence[Mention], lexicon: Lexicon
) -> tuple[list[CheckedMention], list[str]]:
    """Mentions whose span is in the text, with unknown lexicon IDs cleared and numerals checked by
    numerals.py."""
    rule = find_quantities(original)
    out: list[CheckedMention] = []
    flags: list[str] = []
    for m in mentions:
        places = _occurrences(original, m.span)
        if not places and not (corrected and m.span and m.span in corrected):
            flags.append("mention_dropped:span_not_in_text")
            continue
        lexicon_id = m.lexicon_id
        if lexicon_id is not None and lexicon_id not in lexicon:
            flags.append("mention_lexicon_id_cleared")
            lexicon_id = None
        near = [q for q in rule if any(q.start < end and start < q.end for start, end in places)]
        conflict = False
        if m.numeral_parsed is not None:
            values = [v for q in near for v in (q.amount, q.amount_max) if v is not None]
            conflict = not any(math.isclose(m.numeral_parsed, v, abs_tol=1e-9) for v in values)
        if m.unit_parsed is not None and m.unit_parsed not in {q.unit for q in near}:
            conflict = True
        if conflict:
            flags.append("mention_conflict")
        out.append(
            CheckedMention(
                span=m.span,
                kind=m.kind,
                lexicon_id=lexicon_id,
                numeral_parsed=m.numeral_parsed,
                unit_parsed=m.unit_parsed,
                conflict=conflict,
            )
        )
    return out, flags


@dataclass
class _Checked:
    item: NormalizedUtterance
    text_corrected: str | None = None
    translation_en: str | None = None


@dataclass
class _Counts:
    values: dict[str, float] = field(default_factory=dict)

    def add(self, name: str, n: float = 1.0) -> None:
        self.values[name] = self.values.get(name, 0.0) + n


def _empty(utterance_id: str, status: ItemStatus, flags: list[str]) -> _Checked:
    return _Checked(
        NormalizedUtterance(
            utterance_id=utterance_id, status=status, corrections=[], mentions=[], flags=flags
        )
    )


def check_output(
    chunk: Sequence[Mapping[str, Any]],
    output: SpeechNormalizationOutput,
    lexicon: Lexicon,
    *,
    asr_correction: bool,
    counts: _Counts,
) -> dict[str, _Checked]:
    sent = {u["id"]: u for u in chunk}
    first: dict[str, UtteranceNormalization] = {}
    duplicates: dict[str, int] = {}
    for item in output.items:
        if item.utterance_id not in sent:
            counts.add("unknown_items")
        elif item.utterance_id in first:
            duplicates[item.utterance_id] = duplicates.get(item.utterance_id, 0) + 1
            counts.add("duplicate_items")
        else:
            first[item.utterance_id] = item
    result: dict[str, _Checked] = {}
    for uid, u in sent.items():
        extra = ["duplicate_item_ignored"] * duplicates.get(uid, 0)
        found = first.get(uid)
        if found is None:
            result[uid] = _empty(uid, "missing", extra)
            counts.add("missing")
            continue
        item = found
        if item.text_original != u["textOriginal"]:
            result[uid] = _empty(uid, "text_mismatch", ["text_original_changed", *extra])
            counts.add("text_mismatch")
            continue
        corrected, kept, c_flags = check_corrections(
            u["textOriginal"], item.corrections, lexicon, asr_correction
        )
        mentions, m_flags = check_mentions(u["textOriginal"], corrected, item.mentions, lexicon)
        if corrected is not None and item.text_corrected != corrected:
            c_flags.append("text_corrected_rebuilt")
        translation = item.translation_en.strip() or None
        result[uid] = _Checked(
            NormalizedUtterance(
                utterance_id=uid,
                status="ok",
                corrections=kept,
                mentions=mentions,
                flags=[*c_flags, *m_flags, *extra],
            ),
            corrected,
            translation,
        )
        counts.add("translated", translation is not None)
        counts.add("corrections", len(kept))
        counts.add(
            "corrections_rejected", sum(f.startswith("correction_rejected") for f in c_flags)
        )
        counts.add("mentions", len(mentions))
        counts.add("mention_conflicts", sum(m.conflict for m in mentions))
    return result


# --- the stage -----------------------------------------------------------------------------------


def _chunks(items: Sequence[Mapping[str, Any]], size: int) -> Iterator[Sequence[Mapping[str, Any]]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _utterances(transcript: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    malformed = StageError(
        "processing_failed", True, FAILED, log_detail="speech_normalize: malformed transcript.json"
    )
    raw = transcript.get("utterances")
    if not isinstance(raw, list):
        raise malformed
    out: list[Mapping[str, Any]] = []
    for u in raw:
        if not (
            isinstance(u, Mapping)
            and isinstance(u.get("id"), str)
            and isinstance(u.get("textOriginal"), str)
        ):
            raise malformed
        out.append(u)
    if len({u["id"] for u in out}) != len(out):
        raise malformed
    return out


def _summary(items: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    return {
        "utterances": float(len(items)),
        "translated_ok": float(sum(i["status"] == "ok" for i in items)),
        "mention_conflicts": float(sum(m["conflict"] for i in items for m in i["mentions"])),
    }


def normalize_job_speech(
    job_id: str,
    *,
    store: JsonStore,
    text_model: TextModel,
    budget: CallBudget,
    lexicon: Lexicon | None = None,
    asr_correction: bool = True,
    effort: str = DEFAULT_EFFORT,
    max_per_call: int = MAX_UTTERANCES_PER_CALL,
    answers: SavedAnswers | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> StageOutcome:
    """Run speech_normalize for one job. Idempotent: an existing artifact is returned without any
    model call."""
    key = speech_normalized_key(job_id)
    if store.exists(key):
        return StageOutcome(
            [key],
            "Speech already processed.",
            {**_summary(store.get_json(key)["items"]), "reused": 1.0},
        )
    if not store.exists(transcript_key(job_id)):
        raise StageError(
            "processing_failed",
            True,
            FAILED,
            log_detail="speech_normalize: transcript.json missing",
        )
    transcript = store.get_json(transcript_key(job_id))
    utterances = _utterances(transcript)
    lexicon = lexicon or default_lexicon()
    index = FuzzyIndex(lexicon)
    answers = answers or SavedAnswers(store, job_id)
    counts = _Counts()
    checked: dict[str, _Checked] = {}
    started = clock()

    for chunk in _chunks(utterances, max_per_call):
        if cancelled():
            raise StageCancelled()
        system, user = build_prompt(chunk, index)
        used = budget.used("llm")
        why = "call_budget_exhausted"
        try:
            output = ask(
                text_model,
                budget,
                role=ROLE,
                system=system,
                user=user,
                schema=SpeechNormalizationOutput,
                effort=effort,
                failed=FAILED,
                answers=answers,
            )
        except ModelRefused:
            output, why = None, "refused"
            counts.add("refusals")
        counts.add("calls", budget.used("llm") - used)
        if output is None:
            for u in chunk:
                checked[u["id"]] = _empty(u["id"], "not_analyzed", [why])
            counts.add("not_analyzed", len(chunk))
            continue
        checked.update(
            check_output(chunk, output, lexicon, asr_correction=asr_correction, counts=counts)
        )

    merged = copy.deepcopy(dict(transcript))
    for u in merged["utterances"]:
        u["textCorrected"] = checked[u["id"]].text_corrected
        u["translationEn"] = checked[u["id"]].translation_en
    artifact = SpeechNormalized(
        job_id=job_id,
        prompt_version=PROMPT_VERSION,
        lexicon_version=lexicon.version,
        asr_correction=asr_correction,
        transcript=merged,
        items=[checked[u["id"]].item for u in utterances],
    )
    store.put_json(key, artifact.wire())

    metrics = {
        "utterances": float(len(utterances)),
        "calls": 0.0,
        **counts.values,
        **answers.metrics(),
        "latency_s": round(clock() - started, 3),
    }
    n, done = len(utterances), int(counts.values.get("translated", 0))
    if n == 0:
        detail = "No speech to process."
    else:
        detail = f"{done} of {n} spoken sentence{'s' if n != 1 else ''} translated."
        if counts.values.get("refusals"):
            detail += " Some speech could not be analyzed."
        elif counts.values.get("not_analyzed"):
            detail += " Some speech was not analyzed because the model-call limit was reached."
    return StageOutcome([key], detail, metrics)
