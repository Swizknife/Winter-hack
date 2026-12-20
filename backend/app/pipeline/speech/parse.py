"""Amazon Transcribe output → words → utterances (deterministic). docs/AI_PIPELINE.md §2.2.

Rules:
- Words come only from ``results.items`` of type ``pronunciation``, with their own ``start_time``,
  ``end_time``, ``alternatives[0].confidence`` and ``language_code`` (multi-language jobs).
- A punctuation item is appended to the previous word's text. It keeps that word's times:
  **no offset is ever invented.** Punctuation before the first word has nothing to attach to and is
  dropped.
- A new utterance starts after a pause of at least 0.6 s, after sentence-final punctuation
  (``। . ? !``), or when adding the next word would make the utterance longer than 12 s.
- Utterance IDs are ``u-0001…`` in time order. ``text_original`` is the words joined by spaces,
  exactly as Transcribe returned them, and is never modified afterwards.

The output is the wire form (camelCase) of ``Transcript`` from INTEGRATION_CONTRACT.md §5.2, ready
for ``Transcript.model_validate`` once M2's contract package exists.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

PAUSE_SPLIT_S = 0.6
MAX_UTTERANCE_S = 12.0
LOW_CONFIDENCE_BELOW = 0.6
SENTENCE_END = ("।", ".", "?", "!")


class TranscribeOutputError(ValueError):
    """The Transcribe JSON does not have the documented shape. The stage maps it to
    transcription_failed."""


@dataclass(frozen=True)
class ParsedWord:
    text: str
    start_s: float
    end_s: float
    confidence: float | None
    language_code: str | None

    @property
    def ends_sentence(self) -> bool:
        return self.text.endswith(SENTENCE_END)


def _r3(x: float) -> float:
    return round(x, 3)


def _float(item: Mapping[str, Any], key: str, index: int) -> float:
    try:
        value = float(item[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise TranscribeOutputError(f"item {index}: missing or invalid {key}") from exc
    if value < 0:
        raise TranscribeOutputError(f"item {index}: negative {key}")
    return value


def _confidence(alt: Mapping[str, Any], index: int) -> float | None:
    raw = alt.get("confidence")
    if raw is None or raw == "":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise TranscribeOutputError(f"item {index}: invalid confidence") from exc
    if not 0.0 <= value <= 1.0:
        raise TranscribeOutputError(f"item {index}: confidence outside [0, 1]")
    return value


def extract_words(raw: Mapping[str, Any]) -> list[ParsedWord]:
    """Read the pronunciation items of a Transcribe result, attaching punctuation to the previous
    word."""
    results = raw.get("results")
    if not isinstance(results, Mapping):
        raise TranscribeOutputError("missing results")
    items = results.get("items", [])
    if not isinstance(items, Sequence):
        raise TranscribeOutputError("results.items is not a list")
    default_language = results.get("language_code")

    words: list[ParsedWord] = []
    for i, item in enumerate(items):
        alternatives = item.get("alternatives") or []
        if not alternatives or not isinstance(alternatives[0].get("content"), str):
            raise TranscribeOutputError(f"item {i}: missing alternatives[0].content")
        content: str = alternatives[0]["content"]
        kind = item.get("type")
        if kind == "punctuation":
            if words:
                words[-1] = replace(words[-1], text=words[-1].text + content)
            continue
        if kind != "pronunciation":
            raise TranscribeOutputError(f"item {i}: unknown type {kind!r}")
        start, end = _float(item, "start_time", i), _float(item, "end_time", i)
        if end < start:
            raise TranscribeOutputError(f"item {i}: end_time before start_time")
        words.append(
            ParsedWord(
                text=content,
                start_s=_r3(start),
                end_s=_r3(end),
                confidence=_confidence(alternatives[0], i),
                language_code=item.get("language_code") or default_language,
            )
        )
    return words


def group_utterances(
    words: Sequence[ParsedWord],
    *,
    pause_split_s: float = PAUSE_SPLIT_S,
    max_utterance_s: float = MAX_UTTERANCE_S,
) -> list[list[ParsedWord]]:
    """Split words into utterances by pause, sentence-final punctuation and maximum length."""
    groups: list[list[ParsedWord]] = []
    current: list[ParsedWord] = []
    for word in words:
        if current:
            prev = current[-1]
            pause = _r3(word.start_s - prev.end_s)
            too_long = _r3(word.end_s - current[0].start_s) > max_utterance_s
            if pause >= pause_split_s or prev.ends_sentence or too_long:
                groups.append(current)
                current = []
        current.append(word)
    if current:
        groups.append(current)
    return groups


def utterance_payload(
    index: int,
    words: Sequence[ParsedWord],
    *,
    default_language: str,
    low_confidence_below: float = LOW_CONFIDENCE_BELOW,
) -> dict[str, Any]:
    """One ``Utterance`` in wire form. Corrections and translations are added later, in other
    fields."""
    confidences = [w.confidence for w in words if w.confidence is not None]
    languages: list[str] = []
    for w in words:
        code = w.language_code or default_language
        if code not in languages:
            languages.append(code)
    return {
        "id": f"u-{index:04d}",
        "startS": words[0].start_s,
        "endS": max(w.end_s for w in words),
        "textOriginal": " ".join(w.text for w in words),
        "textCorrected": None,
        "translationEn": None,
        "languageCodes": languages,
        "words": [
            {"w": w.text, "startS": w.start_s, "endS": w.end_s, "confidence": w.confidence}
            for w in words
        ],
        "confidence": _r3(sum(confidences) / len(confidences)) if confidences else None,
        "lowConfidenceSpans": [
            w.text
            for w in words
            if w.confidence is not None and w.confidence < low_confidence_below
        ],
    }


def build_transcript(
    raw: Mapping[str, Any],
    *,
    job_id: str,
    source: Literal["amazon-transcribe", "fixture"] = "amazon-transcribe",
    default_language: str = "hi-IN",
    pause_split_s: float = PAUSE_SPLIT_S,
    max_utterance_s: float = MAX_UTTERANCE_S,
    low_confidence_below: float = LOW_CONFIDENCE_BELOW,
) -> dict[str, Any]:
    """Transcribe JSON → ``Transcript`` (wire form). An empty result gives an empty utterance
    list."""
    words = extract_words(raw)
    groups = group_utterances(words, pause_split_s=pause_split_s, max_utterance_s=max_utterance_s)
    return {
        "jobId": job_id,
        "utterances": [
            utterance_payload(
                i, g, default_language=default_language, low_confidence_below=low_confidence_below
            )
            for i, g in enumerate(groups, 1)
        ],
        "source": source,
    }
