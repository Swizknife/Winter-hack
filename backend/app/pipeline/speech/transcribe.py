"""The ``transcribe`` stage: Amazon Transcribe adapter (Transcriber port) and the stage logic.
docs/AI_PIPELINE.md §2.2.

- ``AmazonTranscriber`` implements the ``Transcriber`` port (INTEGRATION_CONTRACT §8.1) on a boto3
  ``transcribe`` client and the ``ObjectStore``. M4 builds the boto3 client and the store (adapters)
  and passes them in.
- ``transcribe_job_audio`` is the whole stage: idempotency check, consent and no-audio checks,
  start, poll with backoff until ``TRANSCRIBE_TIMEOUT_S``, fetch, parse (speech/parse.py), write
  ``artifacts/transcript.json``. ``run_transcribe(ctx)`` in pipeline/stages.py only maps the
  StageContext onto it and wraps the result in a
  StageResult; it is added when M2's contract types exist.

AWS behaviour this relies on (API reference, checked 2026-12-18):
- ``TranscriptionJobStatus`` is QUEUED, IN_PROGRESS, FAILED or COMPLETED; ``FailureReason`` is set
  when FAILED.
- With ``OutputKey`` ending in ``/``, the transcript is written to
  ``{OutputKey}{TranscriptionJobName}.json``.
- A job name that already exists gives ``ConflictException``; we treat it as "already started"
  (resume).
- ``LimitExceededException`` means too many requests: it is passed through like any throttling
  error. Every other error (AWS or network) becomes a retryable ``transcription_failed`` StageError
  (contract §8.2 rule 3).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import unquote

from backend.app.contracts.ports import Transcriber
from backend.app.pipeline.context import StageCancelled, StageError, StageOutcome
from backend.app.pipeline.keys import audio_key as audio_key
from backend.app.pipeline.keys import transcribe_prefix as output_prefix
from backend.app.pipeline.keys import transcript_key as transcript_key
from backend.app.pipeline.speech.parse import TranscribeOutputError, build_transcript

PollStatus = Literal["IN_PROGRESS", "COMPLETED", "FAILED"]
LanguageHint = Literal["hi-en", "hi"]

DEFAULT_TIMEOUT_S = 900.0  # TRANSCRIBE_TIMEOUT_S
DEFAULT_VOCABULARY = "andaaz-cooking-hi"  # TRANSCRIBE_VOCABULARY_NAME
FIRST_POLL_DELAY_S = 5.0
MAX_POLL_DELAY_S = 15.0
POLL_BACKOFF = 1.5

# Error codes treated as throttling and re-raised untouched for the runner's retry policy.
THROTTLING_CODES = frozenset(
    {
        "LimitExceededException",
        "ThrottlingException",
        "Throttling",
        "TooManyRequestsException",
        "RequestLimitExceeded",
        "RequestThrottled",
        "SlowDown",
    }
)


_JOB_ID_RE = re.compile(r"^job_[0-9a-z]{26}$")
_NAME_RE = re.compile(r"^andaaz-(job_[0-9a-z]{26})-a([1-9][0-9]*)$")


def job_name(job_id: str, attempt: int) -> str:
    """``andaaz-{jobId}-a{attempt}``: unique per job and attempt, so a restart inside an attempt
    resumes."""
    if not _JOB_ID_RE.match(job_id) or attempt < 1:
        raise ValueError("job_id must be job_<ulid> and attempt >= 1")
    return f"andaaz-{job_id}-a{attempt}"


def _job_id_from_name(name: str) -> str:
    m = _NAME_RE.match(name)
    if not m:
        raise ValueError(f"not an ANDAAZ transcription job name: {name!r}")
    return m.group(1)


def start_request(
    job_id: str,
    *,
    bucket: str,
    attempt: int,
    language_hint: str,
    vocabulary_name: str = DEFAULT_VOCABULARY,
    media_key: str | None = None,
) -> dict[str, Any]:
    """The ``StartTranscriptionJob`` arguments, exactly as docs/AI_PIPELINE.md §2.2 specifies."""
    request: dict[str, Any] = {
        "TranscriptionJobName": job_name(job_id, attempt),
        "Media": {"MediaFileUri": f"s3://{bucket}/{media_key or audio_key(job_id)}"},
        "MediaFormat": "flac",
        "OutputBucketName": bucket,
        "OutputKey": output_prefix(job_id),
    }
    if language_hint == "hi-en":
        request["IdentifyMultipleLanguages"] = True
        request["LanguageOptions"] = ["hi-IN", "en-IN"]
        request["LanguageIdSettings"] = {"hi-IN": {"VocabularyName": vocabulary_name}}
    elif language_hint == "hi":
        request["LanguageCode"] = "hi-IN"
        request["Settings"] = {"VocabularyName": vocabulary_name}
    else:
        raise ValueError(f"language_hint must be 'hi-en' or 'hi', not {language_hint!r}")
    return request


# --- sanitizing ----------------------------------------------------------------------------------

_SECRETS = [
    (re.compile(r"\bs3://\S+", re.I), "<s3-uri>"),
    (re.compile(r"\bhttps?://\S+", re.I), "<url>"),
    (re.compile(r"\barn:aws[a-z-]*:\S+", re.I), "<arn>"),
    (re.compile(r"\bjobs/job_[0-9a-z]{26}/\S*"), "<key>"),
    (re.compile(r"\bandaaz-job_[0-9a-z]{26}-a\d+\b"), "<job-name>"),
    (re.compile(r"(?<!\d)\d{12}(?!\d)"), "<account>"),
]


def sanitize(text: str, limit: int = 200) -> str:
    """Remove URIs, ARNs, keys, job names and account IDs from AWS text before it is logged."""
    for pattern, repl in _SECRETS:
        text = pattern.sub(repl, text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _aws_error_code(exc: BaseException) -> str | None:
    """The botocore ``ClientError`` code, read structurally so this module does not import
    botocore."""
    response = getattr(exc, "response", None)
    if isinstance(response, Mapping):
        error = response.get("Error")
        if isinstance(error, Mapping) and isinstance(error.get("Code"), str):
            return str(error["Code"])
    return None


def _as_stage_error(exc: Exception, what: str) -> StageError:
    code = _aws_error_code(exc) or type(exc).__name__
    return StageError(
        "transcription_failed",
        True,
        "Speech recognition failed. You can retry.",
        log_detail=sanitize(f"{what}: {code}: {exc}"),
    )


# --- the Transcriber port on Amazon Transcribe ---------------------------------------------------


class TranscribeClient(Protocol):
    """The part of the boto3 ``transcribe`` client used here."""

    def start_transcription_job(self, **kwargs: Any) -> Mapping[str, Any]: ...
    def get_transcription_job(self, *, TranscriptionJobName: str) -> Mapping[str, Any]: ...


class JsonStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) used here."""

    def get_json(self, key: str) -> dict[str, Any]: ...
    def put_json(self, key: str, obj: dict[str, Any]) -> None: ...
    def exists(self, key: str) -> bool: ...


@runtime_checkable
class ReportsFailure(Protocol):
    """Optional: a transcriber that can say why a job FAILED (sanitized)."""

    def failure_reason(self, transcription_job_name: str) -> str | None: ...


class AmazonTranscriber:
    def __init__(
        self,
        client: TranscribeClient,
        store: JsonStore,
        *,
        bucket: str,
        attempt: int,
        vocabulary_name: str = DEFAULT_VOCABULARY,
    ) -> None:
        self._client = client
        self._store = store
        self._bucket = bucket
        self._attempt = attempt
        self._vocabulary = vocabulary_name
        self._failures: dict[str, str] = {}

    def start(self, job_id: str, media_key: str, language_hint: str) -> str:
        request = start_request(
            job_id,
            bucket=self._bucket,
            attempt=self._attempt,
            language_hint=language_hint,
            vocabulary_name=self._vocabulary,
            media_key=media_key,
        )
        name: str = request["TranscriptionJobName"]
        try:
            self._client.start_transcription_job(**request)
        except Exception as exc:
            code = _aws_error_code(exc)
            if code == "ConflictException":
                return name  # started before this restart: resume polling it
            if code in THROTTLING_CODES:
                raise
            raise _as_stage_error(exc, "start") from exc
        return name

    def _job(self, name: str) -> Mapping[str, Any]:
        try:
            response = self._client.get_transcription_job(TranscriptionJobName=name)
        except Exception as exc:
            if _aws_error_code(exc) in THROTTLING_CODES:
                raise
            raise _as_stage_error(exc, "get") from exc
        job = response.get("TranscriptionJob")
        if not isinstance(job, Mapping):
            raise StageError(
                "transcription_failed",
                True,
                "Speech recognition failed. You can retry.",
                log_detail="get: response without TranscriptionJob",
            )
        return job

    def poll(self, transcription_job_name: str) -> PollStatus:
        job = self._job(transcription_job_name)
        status = job.get("TranscriptionJobStatus")
        if status in ("QUEUED", "IN_PROGRESS"):
            return "IN_PROGRESS"
        if status == "COMPLETED":
            return "COMPLETED"
        if status == "FAILED":
            self._failures[transcription_job_name] = sanitize(
                str(job.get("FailureReason") or "no reason given")
            )
            return "FAILED"
        raise StageError(
            "transcription_failed",
            True,
            "Speech recognition failed. You can retry.",
            log_detail=sanitize(f"unknown status {status!r}"),
        )

    def failure_reason(self, transcription_job_name: str) -> str | None:
        return self._failures.get(transcription_job_name)

    def fetch(self, transcription_job_name: str) -> dict[str, Any]:
        """The raw Transcribe JSON, read from our own bucket (never over the presigned URI)."""
        key = (
            output_prefix(_job_id_from_name(transcription_job_name))
            + transcription_job_name
            + ".json"
        )
        uri = (self._job(transcription_job_name).get("Transcript") or {}).get("TranscriptFileUri")
        if not isinstance(uri, str) or not unquote(uri.split("?", 1)[0]).endswith("/" + key):
            raise StageError(
                "transcription_failed",
                True,
                "Speech recognition failed. You can retry.",
                log_detail="fetch: transcript is not at the expected output key",
            )
        return self._store.get_json(key)


# --- the stage -----------------------------------------------------------------------------------


def wait_for_completion(
    transcriber: Transcriber,
    name: str,
    *,
    timeout_s: float,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Poll until COMPLETED with backoff 5 s → 15 s. Returns the number of polls.

    FAILED and timeout raise a retryable ``transcription_failed``; cancellation raises
    ``StageCancelled``.
    """
    started = clock()
    delay = FIRST_POLL_DELAY_S
    polls = 0
    while True:
        status = transcriber.poll(name)
        polls += 1
        if status == "COMPLETED":
            return polls
        if status == "FAILED":
            reason = (
                transcriber.failure_reason(name)
                if isinstance(transcriber, ReportsFailure)
                else None
            )
            raise StageError(
                "transcription_failed",
                True,
                "Speech recognition failed. You can retry.",
                log_detail=f"Transcribe FAILED: {reason or 'no reason given'}",
            )
        if cancelled():
            raise StageCancelled()
        remaining = timeout_s - (clock() - started)
        if remaining <= 0:
            raise StageError(
                "transcription_failed",
                True,
                "Speech recognition took too long. You can retry.",
                log_detail=f"timeout after {timeout_s:.0f} s and {polls} polls",
            )
        sleep(min(delay, remaining))
        delay = min(delay * POLL_BACKOFF, MAX_POLL_DELAY_S)


def _summary(transcript: Mapping[str, Any]) -> dict[str, float]:
    utterances = transcript["utterances"]
    return {
        "utterances": float(len(utterances)),
        "words": float(sum(len(u["words"]) for u in utterances)),
        "low_confidence_words": float(sum(len(u["lowConfidenceSpans"]) for u in utterances)),
    }


def transcribe_job_audio(
    job_id: str,
    *,
    transcriber: Transcriber,
    store: JsonStore,
    language_hint: str,
    consent_given: bool,
    has_audio: bool,
    source: Literal["amazon-transcribe", "fixture"] = "amazon-transcribe",
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cancelled: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> StageOutcome:
    """Run the transcribe stage for one job. Idempotent: an existing transcript is returned without
    any call."""
    key = transcript_key(job_id)
    if store.exists(key):
        return StageOutcome(
            [key], "Transcript already available.", {**_summary(store.get_json(key)), "reused": 1.0}
        )
    if not consent_given:
        raise StageError(
            "invalid_request", False, "Consent is required before the video is processed."
        )
    if not has_audio:
        transcript = {"jobId": job_id, "utterances": [], "source": source}
        store.put_json(key, transcript)
        return StageOutcome(
            [key],
            "No audio track, so there is no speech to transcribe.",
            {**_summary(transcript), "no_audio": 1.0},
        )

    started = clock()
    name = transcriber.start(job_id, audio_key(job_id), language_hint)
    polls = wait_for_completion(
        transcriber, name, timeout_s=timeout_s, cancelled=cancelled, clock=clock, sleep=sleep
    )
    raw = transcriber.fetch(name)
    try:
        transcript = build_transcript(raw, job_id=job_id, source=source)
    except TranscribeOutputError as exc:
        raise StageError(
            "transcription_failed",
            True,
            "Speech recognition returned an unreadable result.",
            log_detail=sanitize(f"parse: {exc}"),
        ) from exc
    store.put_json(key, transcript)
    metrics = {
        **_summary(transcript),
        "polls": float(polls),
        "latency_s": round(clock() - started, 3),
    }
    n = len(transcript["utterances"])
    detail = (
        f"{n} spoken sentence{'s' if n != 1 else ''} transcribed."
        if n
        else "No speech was recognised."
    )
    return StageOutcome([key], detail, metrics)
