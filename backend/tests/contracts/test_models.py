"""Model conventions (contract §1), evidence refs (§5.3), error types (§7)."""

import json

import pytest
from pydantic import TypeAdapter, ValidationError

from backend.app.contracts.errors import ERROR_HTTP, ApiError, ErrorCode
from backend.app.contracts.models import (
    AnswersRequest,
    CreateJobRequest,
    ErrorResponse,
    Evidence,
    Job,
    Seconds,
    Utterance,
)


def job_dict(**over):
    base = {
        "id": "job_01jfq3x9k2m8r7t6v5w4y3z2a1",
        "status": "CREATED",
        "stageProgress": {
            "normalize": {"state": "pending", "startedAt": None, "finishedAt": None, "detail": None}
        },
        "error": None,
        "attempts": 0,
        "createdAt": "2026-12-18T10:00:00Z",
        "updatedAt": "2026-12-18T10:00:00Z",
        "currentRecipeVersion": None,
        "consent": {"given": True, "at": "2026-12-18T10:00:00Z", "version": "2026-12-v1"},
        "media": {
            "filename": "halwa.mp4",
            "contentType": "video/mp4",
            "sizeBytes": 1000,
            "durationS": None,
            "videoCodec": None,
            "audioCodec": None,
        },
    }
    base.update(over)
    return base


def test_job_loads_from_plain_dict_with_enum_strings():
    # Regression for C-7: strict=True made this fail on every enum field.
    job = Job.model_validate(job_dict())
    assert job.status == "CREATED" and job.language_hint == "hi-en"


def test_job_round_trips_by_alias():
    dumped = Job.model_validate(job_dict()).model_dump(by_alias=True, mode="json")
    assert dumped == {**job_dict(), "languageHint": "hi-en"}
    json.dumps(dumped)


def test_snake_case_field_names_are_also_accepted():
    j = job_dict()
    j["created_at"] = j.pop("createdAt")
    assert Job.model_validate(j).created_at == "2026-12-18T10:00:00Z"


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        Job.model_validate(job_dict(surprise=1))


def test_nullable_fields_are_required_not_omitted():
    d = job_dict()
    del d["error"]
    with pytest.raises(ValidationError):
        Job.model_validate(d)


def test_numbers_are_not_coerced_from_strings():
    with pytest.raises(ValidationError):
        Job.model_validate(job_dict(attempts="1"))
    with pytest.raises(ValidationError):
        CreateJobRequest.model_validate(
            {
                "consent": "true",
                "consentVersion": "v1",
                "filename": "a.mp4",
                "contentType": "video/mp4",
                "sizeBytes": 10,
            }
        )


def test_seconds_are_rounded_to_milliseconds_and_non_negative():
    ta = TypeAdapter(Seconds)
    assert ta.validate_python(18.123456) == 18.123
    assert ta.validate_python(3) == 3.0
    with pytest.raises(ValidationError):
        ta.validate_python(-0.001)


def utterance(**over):
    base = {
        "id": "u-0001",
        "startS": 1,
        "endS": 2,
        "textOriginal": "थोड़ा सा घी",
        "textCorrected": None,
        "translationEn": None,
        "languageCodes": ["hi-IN"],
        "words": [],
        "confidence": None,
    }
    base.update(over)
    return base


def test_utterance_defaults_and_original_text_preserved():
    u = Utterance.model_validate(utterance())
    assert u.text_original == "थोड़ा सा घी" and u.low_confidence_spans == []


def evidence(**over):
    base = {
        "id": "e-0001",
        "kind": "speech",
        "startS": 1,
        "endS": 2,
        "utteranceId": "u-0001",
        "frameId": None,
        "observationId": None,
        "textOriginal": "x",
        "translationEn": None,
        "observation": None,
        "confidence": None,
        "provenance": "spoken",
    }
    base.update(over)
    return base


@pytest.mark.parametrize(
    "over",
    [
        dict(),
        dict(kind="frame", utteranceId=None, frameId="f-001000", provenance="visual"),
        dict(
            kind="visual_observation", utteranceId=None, observationId="v-0001", provenance="visual"
        ),
    ],
)
def test_evidence_valid(over):
    Evidence.model_validate(evidence(**over))


@pytest.mark.parametrize(
    "over",
    [
        dict(utteranceId=None),  # speech without utterance
        dict(kind="frame", utteranceId=None),  # frame without frame id
        dict(kind="visual_observation", utteranceId=None),  # observation without observation id
        dict(startS=5, endS=1),  # end before start
    ],
)
def test_evidence_invalid(over):
    with pytest.raises(ValidationError):
        Evidence.model_validate(evidence(**over))


def test_answers_request_defaults():
    r = AnswersRequest.model_validate({"expectedVersion": 1})
    assert r.answers == [] and r.edits == [] and r.finalize is False
    with pytest.raises(ValidationError):
        AnswersRequest.model_validate({"expectedVersion": 0})


def test_error_envelope_shape():
    body = {
        "error": {
            "code": "version_conflict",
            "message": "m",
            "retryable": False,
            "details": {"currentVersion": 4},
            "requestId": "req_1",
        }
    }
    assert ErrorResponse.model_validate(body).model_dump(by_alias=True, mode="json") == body


def test_every_error_code_has_a_status_and_default():
    assert set(ERROR_HTTP) == set(ErrorCode)


@pytest.mark.parametrize(
    "code,status,retryable",
    [
        (ErrorCode.INVALID_REQUEST, 400, False),
        (ErrorCode.UNAUTHORIZED, 401, False),
        (ErrorCode.NOT_FOUND, 404, False),
        (ErrorCode.RATE_LIMITED, 429, True),
        (ErrorCode.INVALID_MEDIA, 422, False),
        (ErrorCode.MEDIA_TOO_LARGE, 413, False),
        (ErrorCode.MEDIA_TOO_LONG, 422, False),
        (ErrorCode.MEDIA_TOO_SHORT, 422, False),
        (ErrorCode.UNSUPPORTED_CODEC, 422, False),
        (ErrorCode.UPLOAD_MISSING, 409, True),
        (ErrorCode.UPLOAD_EXPIRED, 410, False),
        (ErrorCode.INVALID_STATE_TRANSITION, 409, False),
        (ErrorCode.VERSION_CONFLICT, 409, False),
        (ErrorCode.EXPORT_FAILED, 500, True),
        (ErrorCode.INTERNAL_ERROR, 500, True),
    ],
)
def test_api_error_matches_contract_table(code, status, retryable):
    e = ApiError(code, "msg")
    assert (e.status, e.retryable, e.details) == (status, retryable, {})


def test_api_error_overrides():
    e = ApiError(
        ErrorCode.VERSION_CONFLICT,
        "stale",
        details={"currentVersion": 4},
        retryable=True,
        status=409,
    )
    assert e.details == {"currentVersion": 4} and e.retryable is True
