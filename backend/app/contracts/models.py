"""Shared Pydantic models. Canonical definition: docs/INTEGRATION_CONTRACT.md §5-§7 (owner: M2).

Deviation from the 1.0.0-draft text (logged in CHANGELOG as C-7): ``ContractModel`` does not set
``strict=True``. Strict mode rejects enum strings in ``model_validate(dict)``, which breaks FastAPI
bodies, fixture loading and DynamoDB reads. Instead ``extra="forbid"`` stays and the numeric/bool
fields where silent coercion would matter are individually strict (``Num``, ``Count``, ``Flag``).
"""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, Strict, model_validator
from pydantic.alias_generators import to_camel

from .enums import (
    AnswerChoice,
    ClarificationKind,
    ClarificationStatus,
    EvidenceKind,
    JobStatus,
    ObservationKind,
    Provenance,
    QtyStatus,
    RecipeAuthor,
    StageName,
    StageState,
    StandardUnit,
    ValidationStatus,
)
from .errors import ErrorCode


def _round_ms(value: float) -> float:
    return round(value, 3)


class ContractModel(BaseModel):
    """Base for every shared model: camelCase on the wire, snake_case in Python, no extra fields."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


# Strict scalars: reject "5" for a number or "true" for a bool instead of coercing.
Num = Annotated[float, Strict()]
Count = Annotated[int, Strict()]
Flag = Annotated[bool, Strict()]
# Seconds on the normalized-media timeline, rounded to milliseconds (contract §1).
Seconds = Annotated[float, Strict(), Field(ge=0), AfterValidator(_round_ms)]
Confidence = Annotated[float, Strict(), Field(ge=0, le=1)]


# --------------------------------------------------------------------------- 5.1 Job


class JobError(ContractModel):
    code: ErrorCode
    stage: StageName | None
    retryable: Flag
    message: str  # user-safe: no stack traces, no URLs


class StageInfo(ContractModel):
    state: StageState
    started_at: str | None
    finished_at: str | None
    detail: str | None  # user-safe, e.g. "12 frames analysed"


class Consent(ContractModel):
    given: Flag  # must be True to create a job
    at: str
    version: str  # consent text version, e.g. "2026-12-v1"


class MediaInfo(ContractModel):
    filename: str  # sanitized, display only
    content_type: Literal["video/mp4", "video/quicktime"]
    size_bytes: Annotated[int, Strict(), Field(gt=0)]
    duration_s: Seconds | None  # set after probe
    video_codec: str | None
    audio_codec: str | None


class Job(ContractModel):
    id: str
    status: JobStatus
    stage_progress: dict[StageName, StageInfo]
    error: JobError | None
    attempts: Annotated[int, Strict(), Field(ge=0)]
    created_at: str
    updated_at: str
    current_recipe_version: Count | None
    consent: Consent
    media: MediaInfo
    language_hint: Literal["hi-en", "hi"] = "hi-en"


# owner_hash, lease_owner and lease_expires_at live in DynamoDB but are never part of Job.


# --------------------------------------------------------------------------- 5.2 Transcript, frames


class Word(ContractModel):
    w: str
    start_s: Seconds
    end_s: Seconds
    confidence: Confidence | None = None


class Utterance(ContractModel):
    id: str  # u-0007
    start_s: Seconds
    end_s: Seconds
    text_original: str  # Transcribe output, original script; NEVER overwritten
    text_corrected: str | None  # constrained ASR correction (lexicon-only)
    translation_en: str | None
    language_codes: list[str]  # e.g. ["hi-IN"] or ["hi-IN", "en-IN"]
    words: list[Word]
    confidence: Num | None
    low_confidence_spans: list[str] = []


class Transcript(ContractModel):
    job_id: str
    utterances: list[Utterance]
    source: Literal["amazon-transcribe", "fixture"]


class Frame(ContractModel):
    id: str  # f-018500
    t_s: Seconds  # decoded presentation timestamp
    s3_key: str  # never a URL
    width: Count
    height: Count
    sampling: Literal["coarse", "scene", "motion", "dense"]
    sharpness: Num | None


class VisualObservation(ContractModel):
    id: str  # v-0012
    frame_ids: list[str] = Field(min_length=1)
    start_s: Seconds
    end_s: Seconds
    kind: ObservationKind
    label: str  # short canonical label ("ghee")
    lexicon_id: str | None
    description: str
    confidence: Confidence  # calibrated (see MODEL_STRATEGY.md)
    uncertainty: str | None


# --------------------------------------------------------------------------- 5.3 Evidence


class Evidence(ContractModel):
    id: str  # e-0042
    kind: EvidenceKind
    start_s: Seconds
    end_s: Seconds
    utterance_id: str | None
    frame_id: str | None
    observation_id: str | None
    text_original: str | None  # copied from Utterance for speech evidence
    translation_en: str | None
    observation: str | None  # copied from VisualObservation.description
    confidence: Num | None
    provenance: Provenance

    @model_validator(mode="after")
    def _refs(self) -> "Evidence":
        if self.end_s < self.start_s:
            raise ValueError("end_s must be >= start_s")
        required = {
            EvidenceKind.SPEECH: ("utterance_id", self.utterance_id),
            EvidenceKind.FRAME: ("frame_id", self.frame_id),
            EvidenceKind.VISUAL_OBSERVATION: ("observation_id", self.observation_id),
        }[self.kind]
        if required[1] is None:
            raise ValueError(f"{self.kind.value} evidence requires {required[0]}")
        return self


class AlignedEvent(ContractModel):
    id: str  # ev-0003 (event id, internal)
    start_s: Seconds
    end_s: Seconds
    utterance_ids: list[str]
    observation_ids: list[str]
    evidence_ids: list[str]
    provenance: Provenance  # spoken | visual | spoken_and_visual
    alignment_score: Confidence


class EvidenceBundle(ContractModel):
    job_id: str
    transcript: Transcript
    frames: list[Frame]
    observations: list[VisualObservation]
    evidence: list[Evidence]
    alignment: list[AlignedEvent]


# --------------------------------------------------------------------------- 5.4 Quantity


class Quantity(ContractModel):
    """The core invariant: an exact standard unit is only valid as observed or confirmed."""

    amount: Annotated[float, Strict(), Field(gt=0)] | None = None
    unit: StandardUnit | None = None  # exact unit
    vague_unit: str | None = None  # spoonful, handful, pinch, katori...
    descriptor_original: str | None = None  # "thoda sa", "ek chammach"
    status: QtyStatus
    evidence_ids: list[str] = []
    clarification_id: str | None = None

    @model_validator(mode="after")
    def _invariant(self) -> "Quantity":
        if self.unit is not None and self.vague_unit is not None:
            raise ValueError("unit and vague_unit are mutually exclusive")
        match self.status:
            case QtyStatus.OBSERVED:
                if self.amount is None or self.unit is None or not self.evidence_ids:
                    raise ValueError("observed requires amount, unit and evidence_ids")
            case QtyStatus.ESTIMATED:
                if self.unit is not None:
                    raise ValueError("estimated quantities cannot use a standard unit")
                if self.vague_unit is None and self.descriptor_original is None:
                    raise ValueError("estimated requires vague_unit or descriptor_original")
            case QtyStatus.CONFIRMED:
                if self.clarification_id is None:
                    raise ValueError("confirmed requires clarification_id")
            case QtyStatus.UNKNOWN:
                if self.amount is not None or self.unit is not None:
                    raise ValueError("unknown cannot carry amount or unit")
        return self


# --------------------------------------------------------------------------- 5.5 Recipe


class VisualCheckpoint(ContractModel):
    description: str  # "carrots look glossy"
    frame_id: str
    t_s: Seconds
    evidence_ids: list[str] = Field(min_length=1)


class Ingredient(ContractModel):
    id: str  # i-03
    name: str  # English display name
    name_original: str | None  # as spoken ("gajar", "घी")
    lexicon_id: str | None
    quantity: Quantity
    evidence_ids: list[str]
    provenance: Provenance
    notes: str | None


class RecipeStep(ContractModel):
    id: str  # s-02
    order: Annotated[int, Strict(), Field(ge=1)]
    instruction_en: str
    instruction_original: str | None  # cook's own words, original script
    source_utterance_ids: list[str]
    evidence_ids: list[str]
    start_s: Seconds
    end_s: Seconds
    provenance: Provenance
    visual_checkpoints: list[VisualCheckpoint] = []
    ingredient_ids: list[str] = []
    stated_duration: str | None  # ONLY if spoken ("5 minute"); never inferred


class ClarificationOption(ContractModel):
    id: str  # "opt-1"
    label: str  # "Tablespoon"
    quantity: Quantity | None  # the value applied if chosen (status confirmed)


class ClarificationTarget(ContractModel):
    type: Literal["ingredient", "step", "observation"]
    id: str
    field: str  # "quantity" | "name" | "instruction_en" | "description"


class ClarificationAnswer(ContractModel):
    choice: AnswerChoice
    option_id: str | None
    custom_quantity: Quantity | None
    text: str | None
    answered_at: str


class Clarification(ContractModel):
    id: str  # c-01
    kind: ClarificationKind
    target: ClarificationTarget
    question: str  # "At 00:18, the cook added one spoonful of ghee. Was it ..."
    at_s: Seconds
    evidence_ids: list[str] = Field(min_length=1)
    options: list[ClarificationOption]
    allow_custom: Flag
    allow_keep_approximate: Flag
    allow_unknown: Flag
    blocking: Flag  # true -> job stays NEEDS_REVIEW until resolved
    status: ClarificationStatus
    answer: ClarificationAnswer | None


class ValidationIssue(ContractModel):
    code: Literal[
        "unknown_evidence_id",
        "unsupported_exact_quantity",
        "timestamp_out_of_range",
        "step_order",
        "contradiction",
        "unsupported_claim",
        "missing_evidence",
    ]
    target_ref: str  # "i-03.quantity", "s-02"
    message: str
    resolved_by: Literal["downgraded", "removed", "clarification", "repaired"] | None


class RecipeValidation(ContractModel):
    status: ValidationStatus
    issues: list[ValidationIssue]
    validator_version: str  # e.g. "validator-1.0+prompts-v1"


class Recipe(ContractModel):
    recipe_id: str  # "rcp_" + job ulid
    job_id: str
    version: Annotated[int, Strict(), Field(ge=1)]
    parent_version: Count | None
    title: str
    title_original: str | None
    description: str | None
    servings: str | None  # only if spoken; never inferred
    ingredients: list[Ingredient]
    steps: list[RecipeStep]
    clarifications: list[Clarification]
    validation: RecipeValidation
    created_by: RecipeAuthor
    change_summary: str | None
    created_at: str


class RecipeVersionSummary(ContractModel):
    version: Count
    parent_version: Count | None
    created_by: RecipeAuthor
    change_summary: str | None
    created_at: str
    open_clarifications: Count


# --------------------------------------------------------------------------- 5.6 API models


class CreateJobRequest(ContractModel):
    consent: Flag  # must be True -> else 400 invalid_request
    consent_version: str
    filename: str = Field(max_length=200)
    content_type: Literal["video/mp4", "video/quicktime"]
    size_bytes: Annotated[int, Strict(), Field(gt=0)]  # <= MAX_UPLOAD_MB enforced server-side
    language_hint: Literal["hi-en", "hi"] = "hi-en"


class CreateJobResponse(ContractModel):
    job: Job
    upload_url: str  # presigned PUT, PRESIGN_TTL_S (600 s)
    upload_headers: dict[str, str]  # {"Content-Type": ...} the client MUST send
    object_key: str


class MediaUrls(ContractModel):
    video_url: str  # presigned GET of normalized.mp4 (or original before normalize)
    frame_urls: dict[str, str]  # frameId -> presigned GET (only frames referenced by recipe)
    expires_at: str


class AnswerItem(ContractModel):
    clarification_id: str
    choice: AnswerChoice
    option_id: str | None = None
    custom_quantity: Quantity | None = None
    text: str | None = None


class EditItem(ContractModel):
    op: Literal[
        "update_ingredient",
        "update_step",
        "remove_ingredient",
        "remove_step",
        "add_ingredient",
        "reorder_steps",
        "update_title",
    ]
    target_id: str | None
    value: dict[str, Any]  # validated per-op by the service (typed in API.md)


class AnswersRequest(ContractModel):
    expected_version: Annotated[int, Strict(), Field(ge=1)]
    answers: list[AnswerItem] = []
    edits: list[EditItem] = []
    finalize: Flag = False  # move NEEDS_REVIEW -> READY if no blocking clarification is open


class JobList(ContractModel):
    items: list[Job]
    next_cursor: str | None


# --------------------------------------------------------------------------- 6 / 7 envelopes


class RecipeResponse(ContractModel):
    """GET /jobs/{id}/recipe: the recipe plus only the evidence it references (contract §6)."""

    recipe: Recipe
    evidence: list[Evidence]


class ErrorBody(ContractModel):
    code: ErrorCode
    message: str
    retryable: Flag
    details: dict[str, Any]
    request_id: str


class ErrorResponse(ContractModel):
    """The error envelope (contract §7): {"error": {...}}."""

    error: ErrorBody
