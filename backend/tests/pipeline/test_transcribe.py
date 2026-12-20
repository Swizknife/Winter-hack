"""speech/transcribe.py and fakes/transcriber.py. docs/AI_PIPELINE.md §2.2, INTEGRATION_CONTRACT
§8."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from backend.app.pipeline.context import StageCancelled, StageError
from backend.app.pipeline.fakes import FakeTranscriber
from backend.app.pipeline.speech.transcribe import (
    AmazonTranscriber,
    job_name,
    sanitize,
    start_request,
    transcribe_job_audio,
    transcript_key,
    wait_for_completion,
)

FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures" / "gajar_ka_halwa"
JOB = "job_01jfq3x9k2m8r7t6v5w4y3z2a1"
BUCKET = "andaaz-test-bucket"
NAME = f"andaaz-{JOB}-a1"
RAW_KEY = f"jobs/{JOB}/transcribe/{NAME}.json"


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


# --- test doubles --------------------------------------------------------------------------------


class AwsError(Exception):
    """Shaped like botocore's ClientError: the code is in ``response["Error"]["Code"]``."""

    def __init__(self, code: str, message: str = "request failed") -> None:
        super().__init__(f"An error occurred ({code}): {message}")
        self.response = {"Error": {"Code": code, "Message": message}}


class FakeClient:
    def __init__(
        self,
        statuses: Sequence[str] = ("COMPLETED",),
        *,
        start_error: Exception | None = None,
        get_error: Exception | None = None,
        failure_reason: str = "Unsupported media format",
        uri: str | None = None,
    ) -> None:
        self.statuses = list(statuses)
        self.start_error = start_error
        self.get_error = get_error
        self.failure_reason = failure_reason
        self.uri = uri
        self.started: list[dict[str, Any]] = []
        self.gets = 0

    def start_transcription_job(self, **kwargs: Any) -> Mapping[str, Any]:
        if self.start_error:
            raise self.start_error
        self.started.append(kwargs)
        return {
            "TranscriptionJob": {
                "TranscriptionJobName": kwargs["TranscriptionJobName"],
                "TranscriptionJobStatus": "QUEUED",
            }
        }

    def get_transcription_job(self, *, TranscriptionJobName: str) -> Mapping[str, Any]:
        if self.get_error:
            raise self.get_error
        status = self.statuses[min(self.gets, len(self.statuses) - 1)]
        self.gets += 1
        job: dict[str, Any] = {
            "TranscriptionJobName": TranscriptionJobName,
            "TranscriptionJobStatus": status,
        }
        if status == "FAILED":
            job["FailureReason"] = self.failure_reason
        if status == "COMPLETED":
            job["Transcript"] = {
                "TranscriptFileUri": self.uri
                or f"https://s3.us-east-1.amazonaws.com/{BUCKET}/{RAW_KEY}"
            }
        return {"TranscriptionJob": job}


class MemoryStore:
    def __init__(self, objects: dict[str, Any] | None = None) -> None:
        self.objects = {k: json.dumps(v, ensure_ascii=False) for k, v in (objects or {}).items()}

    def put_json(self, key: str, obj: dict[str, Any]) -> None:
        self.objects[key] = json.dumps(obj, ensure_ascii=False)

    def get_json(self, key: str) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.objects[key])
        return data

    def exists(self, key: str) -> bool:
        return key in self.objects


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def amazon(client: FakeClient, store: MemoryStore | None = None) -> AmazonTranscriber:
    return AmazonTranscriber(client, store or MemoryStore(), bucket=BUCKET, attempt=1)


def user_safe(text: str) -> bool:
    return not any(s in text for s in ("s3://", "http", "arn:", "job_", BUCKET, "andaaz-"))


# --- request shape (AI_PIPELINE §2.2) ------------------------------------------------------------


def test_start_request_for_hinglish() -> None:
    assert start_request(JOB, bucket=BUCKET, attempt=1, language_hint="hi-en") == {
        "TranscriptionJobName": NAME,
        "Media": {"MediaFileUri": f"s3://{BUCKET}/jobs/{JOB}/media/audio.flac"},
        "MediaFormat": "flac",
        "OutputBucketName": BUCKET,
        "OutputKey": f"jobs/{JOB}/transcribe/",
        "IdentifyMultipleLanguages": True,
        "LanguageOptions": ["hi-IN", "en-IN"],
        "LanguageIdSettings": {"hi-IN": {"VocabularyName": "andaaz-cooking-hi"}},
    }


def test_start_request_for_hindi_only() -> None:
    req = start_request(JOB, bucket=BUCKET, attempt=2, language_hint="hi", vocabulary_name="v2")
    assert req["TranscriptionJobName"] == f"andaaz-{JOB}-a2"
    assert req["LanguageCode"] == "hi-IN" and req["Settings"] == {"VocabularyName": "v2"}
    assert "IdentifyMultipleLanguages" not in req and "LanguageIdSettings" not in req


@pytest.mark.parametrize(
    ("job_id", "attempt", "hint"),
    [
        (JOB, 1, "en"),
        (JOB, 0, "hi"),
        ("job_ABC", 1, "hi"),
        ("../etc", 1, "hi"),
    ],
)
def test_start_request_rejects_bad_input(job_id: str, attempt: int, hint: str) -> None:
    with pytest.raises(ValueError):
        start_request(job_id, bucket=BUCKET, attempt=attempt, language_hint=hint)


def test_job_name_is_per_attempt() -> None:
    assert job_name(JOB, 1) != job_name(JOB, 2) == f"andaaz-{JOB}-a2"


# --- AmazonTranscriber ---------------------------------------------------------------------------


def test_start_sends_the_documented_request() -> None:
    client = FakeClient()
    assert amazon(client).start(JOB, f"jobs/{JOB}/media/audio.flac", "hi-en") == NAME
    assert client.started == [start_request(JOB, bucket=BUCKET, attempt=1, language_hint="hi-en")]


def test_start_resumes_a_job_that_already_exists() -> None:
    assert (
        amazon(FakeClient(start_error=AwsError("ConflictException"))).start(JOB, "k", "hi") == NAME
    )


@pytest.mark.parametrize(
    "code", ["LimitExceededException", "ThrottlingException", "TooManyRequestsException"]
)
def test_throttling_is_passed_through(code: str) -> None:
    error = AwsError(code)
    with pytest.raises(AwsError) as info:
        amazon(FakeClient(start_error=error)).start(JOB, "k", "hi")
    assert info.value is error
    with pytest.raises(AwsError):
        amazon(FakeClient(get_error=AwsError(code))).poll(NAME)


@pytest.mark.parametrize(
    "error",
    [
        AwsError(
            "BadRequestException",
            f"The requested vocabulary couldn't be found. s3://{BUCKET}/jobs/{JOB}/x",
        ),
        AwsError(
            "AccessDeniedException",
            "User: arn:aws:sts::123456789012:assumed-role/w is not authorized",
        ),
        AwsError("InternalFailureException"),
        OSError("Could not connect to the endpoint URL"),
    ],
)
def test_other_errors_become_a_retryable_stage_error(error: Exception) -> None:
    with pytest.raises(StageError) as info:
        amazon(FakeClient(start_error=error)).start(JOB, "k", "hi")
    assert info.value.code == "transcription_failed" and info.value.retryable
    assert user_safe(info.value.message)
    assert info.value.log_detail is not None and not any(
        s in info.value.log_detail for s in ("s3://", "arn:", "123456789012", f"jobs/{JOB}")
    )


@pytest.mark.parametrize(
    ("aws_status", "port_status"),
    [
        ("QUEUED", "IN_PROGRESS"),
        ("IN_PROGRESS", "IN_PROGRESS"),
        ("COMPLETED", "COMPLETED"),
        ("FAILED", "FAILED"),
    ],
)
def test_poll_maps_statuses(aws_status: str, port_status: str) -> None:
    assert amazon(FakeClient([aws_status])).poll(NAME) == port_status


def test_failure_reason_is_sanitized() -> None:
    reason = (
        f"Failed to read s3://{BUCKET}/jobs/{JOB}/media/audio.flac via "
        "arn:aws:iam::123456789012:role/transcribe for job " + NAME
    )
    t = amazon(FakeClient(["FAILED"], failure_reason=reason))
    assert t.poll(NAME) == "FAILED"
    logged = t.failure_reason(NAME)
    assert logged is not None and logged.startswith("Failed to read")
    assert not any(s in logged for s in ("s3://", "arn:", "123456789012", JOB))


def test_unknown_status_is_a_stage_error() -> None:
    with pytest.raises(StageError):
        amazon(FakeClient(["PAUSED"])).poll(NAME)


@pytest.mark.parametrize(
    "uri",
    [
        None,
        f"https://{BUCKET}.s3.us-east-1.amazonaws.com/{RAW_KEY}",
        f"https://s3.us-east-1.amazonaws.com/{BUCKET}/{RAW_KEY}?X-Amz-Signature=abc",
    ],
)
def test_fetch_reads_the_output_from_our_bucket(uri: str | None) -> None:
    raw = fixture("transcribe_raw.json")
    assert amazon(FakeClient(uri=uri), MemoryStore({RAW_KEY: raw})).fetch(NAME) == raw


def test_fetch_refuses_an_unexpected_output_location() -> None:
    t = amazon(
        FakeClient(uri="https://s3.us-east-1.amazonaws.com/other-bucket/elsewhere.json"),
        MemoryStore({RAW_KEY: {}}),
    )
    with pytest.raises(StageError):
        t.fetch(NAME)


# --- polling -------------------------------------------------------------------------------------


def test_poll_backoff_goes_from_5_to_15_seconds() -> None:
    clock = Clock()
    t = FakeTranscriber(polls_until_done=5)
    name = t.start(JOB, "k", "hi-en")
    assert wait_for_completion(t, name, timeout_s=900, clock=clock, sleep=clock.sleep) == 6
    assert clock.sleeps == [5.0, 7.5, 11.25, 15.0, 15.0]


def test_timeout_is_a_retryable_failure_and_never_overshoots() -> None:
    clock = Clock()
    t = FakeTranscriber(polls_until_done=10_000)
    name = t.start(JOB, "k", "hi-en")
    with pytest.raises(StageError) as info:
        wait_for_completion(t, name, timeout_s=60, clock=clock, sleep=clock.sleep)
    assert info.value.code == "transcription_failed" and info.value.retryable
    assert sum(clock.sleeps) == 60 and clock.now == 60


def test_failed_job_reports_the_reason_in_the_log_only() -> None:
    t = FakeTranscriber(fail_reason="Unsupported media format")
    name = t.start(JOB, "k", "hi")
    with pytest.raises(StageError) as info:
        wait_for_completion(t, name, timeout_s=900, sleep=lambda _: None)
    assert info.value.retryable and "Unsupported media format" in (info.value.log_detail or "")
    assert "Unsupported" not in info.value.message


def test_cancellation_stops_polling() -> None:
    t = FakeTranscriber(polls_until_done=100)
    name = t.start(JOB, "k", "hi")
    with pytest.raises(StageCancelled) as info:
        wait_for_completion(t, name, timeout_s=900, cancelled=lambda: True, sleep=lambda _: None)
    assert isinstance(info.value, StageError) and not info.value.retryable


# --- the stage -----------------------------------------------------------------------------------


def run(transcriber: Any, store: MemoryStore, **overrides: Any) -> Any:
    args: dict[str, Any] = {
        "transcriber": transcriber,
        "store": store,
        "language_hint": "hi-en",
        "consent_given": True,
        "has_audio": True,
        "source": "fixture",
        "sleep": lambda _: None,
    }
    args.update(overrides)
    return transcribe_job_audio(JOB, **args)


def test_fixture_mode_reproduces_the_golden_transcript() -> None:
    store = MemoryStore()
    outcome = run(FakeTranscriber(polls_until_done=2), store)
    assert store.get_json(transcript_key(JOB)) == fixture("transcript.json")
    assert outcome.artifact_keys == [transcript_key(JOB)]
    assert outcome.detail == "12 spoken sentences transcribed."
    assert outcome.metrics["utterances"] == 12 and outcome.metrics["polls"] == 3
    assert outcome.metrics["low_confidence_words"] == 1


def test_stage_is_idempotent() -> None:
    store = MemoryStore()
    run(FakeTranscriber(), store)
    again = FakeTranscriber()
    outcome = run(again, store)
    assert again.calls == [] and outcome.metrics["reused"] == 1.0


def test_no_audio_skips_transcription() -> None:
    store, t = MemoryStore(), FakeTranscriber()
    outcome = run(t, store, has_audio=False)
    assert t.calls == [] and outcome.metrics["no_audio"] == 1.0
    assert store.get_json(transcript_key(JOB)) == {
        "jobId": JOB,
        "utterances": [],
        "source": "fixture",
    }


def test_no_consent_means_no_external_call() -> None:
    store, t = MemoryStore(), FakeTranscriber()
    with pytest.raises(StageError) as info:
        run(t, store, consent_given=False)
    assert info.value.code == "invalid_request" and not info.value.retryable
    assert t.calls == [] and store.objects == {}


def test_unreadable_result_is_a_stage_error_and_writes_nothing() -> None:
    store = MemoryStore()
    with pytest.raises(StageError) as info:
        run(FakeTranscriber({"results": {"items": [{"type": "pronunciation"}]}}), store)
    assert info.value.code == "transcription_failed" and store.objects == {}


def test_amazon_path_end_to_end() -> None:
    raw = fixture("transcribe_raw.json")
    store, client = MemoryStore({RAW_KEY: raw}), FakeClient(["QUEUED", "IN_PROGRESS", "COMPLETED"])
    outcome = run(amazon(client, store), store, source="amazon-transcribe")
    expected = {**fixture("transcript.json"), "source": "amazon-transcribe"}
    assert store.get_json(transcript_key(JOB)) == expected
    assert client.started == [start_request(JOB, bucket=BUCKET, attempt=1, language_hint="hi-en")]
    assert outcome.metrics["polls"] == 3


# --- helpers -------------------------------------------------------------------------------------


def test_sanitize_collapses_and_truncates() -> None:
    assert sanitize("a \n  b") == "a b"
    assert len(sanitize("x" * 500)) == 200


def test_stage_error_rejects_unknown_codes() -> None:
    with pytest.raises(ValueError):
        StageError("transcribe_broke", True, "x")


def test_fake_requires_start_before_poll_or_fetch() -> None:
    t = FakeTranscriber()
    with pytest.raises(KeyError):
        t.poll(NAME)
    with pytest.raises(KeyError):
        t.fetch(NAME)
    with pytest.raises(ValueError):
        t.start(JOB, "k", "en")
