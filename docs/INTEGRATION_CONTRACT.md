# INTEGRATION_CONTRACT.md — ANDAAZ SE Shared Contracts

| Field | Value |
|---|---|
| Document owner | Member 4 (process and integration) |
| Schema owner | Member 2 (Pydantic models in `backend/app/contracts/`) |
| Evidence/recipe semantics reviewer | Member 3 |
| Contract version | **1.0.0-draft** (becomes `1.0.0` when all four members sign §12) |
| Change process | §11. No member changes anything here alone |

This is the **single source of truth** for the interfaces between modules. If code disagrees with this document, the code is wrong. If this document needs to change, follow §11.

---

## 1. Conventions

| Topic | Convention |
|---|---|
| JSON casing on the wire | **camelCase**. Pydantic models use snake_case fields with `alias_generator=to_camel`, `populate_by_name=True`, and serialize `by_alias=True` |
| Python casing | snake_case |
| TypeScript types | **Generated** from `contracts/openapi.json` into `frontend/src/api/generated/schema.ts` with `openapi-typescript`. Never hand-edit |
| Strictness | Every model has `model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")`; enums are `StrEnum`. Model-level `strict=True` is **not** used (see CHANGELOG C-7). Numeric and bool fields use strict scalar types (`Num`, `Count`, `Flag`, `Seconds`, `Confidence`) so `"5"` is never coerced to a number |
| Timestamps (media) | `float` seconds, rounded to 3 decimals (ms), **relative to the start of the normalized media** `media/normalized.mp4`. Field suffix `S` (`startS`, `endS`, `tS`, `atS`). UI renders `mm:ss` |
| Timestamps (wall clock) | ISO-8601 UTC strings with `Z` (`createdAt`) |
| Money/tokens | integers (tokens), `float` USD only in eval reports |
| IDs | Created **only by code**, never by a model. Formats are in §2 |
| Nullability | Optional fields are `null`, never omitted, in API responses |
| API base path | `/api/v1` |
| Versioning | This contract uses semver. Breaking change → major. Additive → minor |

## 2. ID formats (deterministic, created by code)

| Entity | Format | Example | Created by |
|---|---|---|---|
| Job | `job_` + ULID (lowercase) | `job_01jfq3x9k2m8r7t6v5w4y3z2a1` | M2 (`POST /jobs`) |
| Utterance | `u-` + 4-digit sequence in time order | `u-0007` | M3 speech stage |
| Frame | `f-` + 6-digit PTS in milliseconds | `f-018500` (t = 18.500 s) | M3 frame stage |
| Visual observation | `v-` + 4-digit sequence | `v-0012` | M3 vision stage |
| Evidence | `e-` + 4-digit sequence | `e-0042` | M3 alignment stage |
| Ingredient | `i-` + 2-digit sequence | `i-03` | M3 synthesis post-processor |
| Step | `s-` + 2-digit sequence | `s-02` | M3 synthesis post-processor |
| Clarification | `c-` + 2-digit sequence | `c-01` | M3 validation stage |
| Recipe version | integer from 1 | `3` | M2 versioning service |

A model may **cite** an ID it was given. Any ID in model output that does not exist in the evidence bundle is rejected by the validator (M3) and causes the draft to be repaired or downgraded.

## 3. Enums

```python
class JobStatus(StrEnum):
    CREATED = "CREATED"; UPLOADED = "UPLOADED"; QUEUED = "QUEUED"
    TRANSCRIBING = "TRANSCRIBING"; EXTRACTING = "EXTRACTING"; ANALYZING = "ANALYZING"
    VALIDATING = "VALIDATING"; NEEDS_REVIEW = "NEEDS_REVIEW"; READY = "READY"
    FAILED = "FAILED"; CANCELLED = "CANCELLED"

class StageName(StrEnum):           # keys of Job.stageProgress
    NORMALIZE = "normalize"; TRANSCRIBE = "transcribe"; FRAMES_COARSE = "frames_coarse"
    FRAMES_DENSE = "frames_dense"; SPEECH_NORMALIZE = "speech_normalize"; VISION = "vision"
    ALIGN = "align"; SYNTHESIZE = "synthesize"; VALIDATE = "validate"

class StageState(StrEnum):
    PENDING = "pending"; RUNNING = "running"; DONE = "done"; FAILED = "failed"; SKIPPED = "skipped"

class QtyStatus(StrEnum):
    OBSERVED = "observed"; ESTIMATED = "estimated"; CONFIRMED = "confirmed"; UNKNOWN = "unknown"

class StandardUnit(StrEnum):        # exact measuring units
    G = "g"; KG = "kg"; ML = "ml"; L = "l"; TSP = "tsp"; TBSP = "tbsp"; CUP = "cup"; PIECE = "piece"

class EvidenceKind(StrEnum):
    SPEECH = "speech"; FRAME = "frame"; VISUAL_OBSERVATION = "visual_observation"

class Provenance(StrEnum):
    SPOKEN = "spoken"; VISUAL = "visual"; SPOKEN_AND_VISUAL = "spoken_and_visual"; USER = "user"

class ObservationKind(StrEnum):
    INGREDIENT = "ingredient"; UTENSIL = "utensil"; ACTION = "action"; TEXTURE = "texture"
    COLOR = "color"; LABEL_TEXT = "label_text"; TRANSITION = "transition"

class ClarificationKind(StrEnum):
    QUANTITY = "quantity"; INGREDIENT_IDENTITY = "ingredient_identity"
    VISUAL_OBSERVATION = "visual_observation"; MISSING_INFO = "missing_info"

class ClarificationStatus(StrEnum):
    OPEN = "open"; ANSWERED = "answered"; DISMISSED = "dismissed"

class AnswerChoice(StrEnum):
    OPTION = "option"; CUSTOM = "custom"; KEEP_APPROXIMATE = "keep_approximate"
    UNKNOWN = "unknown"; CORRECT_TEXT = "correct_text"; CONFIRM = "confirm"

class ValidationStatus(StrEnum):
    PASSED = "passed"; NEEDS_REVIEW = "needs_review"; FAILED = "failed"

class RecipeAuthor(StrEnum):
    PIPELINE = "pipeline"; USER = "user"

class ExportFormat(StrEnum):
    JSON = "json"; MD = "md"
```

`PIECE` counts discrete items ("2 onions"). It counts as a standard unit, so it needs `observed` or `confirmed` status.

**Vague units** (`vagueUnit`, free string, normalized by the lexicon): `spoonful`, `handful`, `pinch`, `katori`, `glass`, `cup_unspecified`, `ladle`, `as_needed` ("andaaz se"), `thoda_sa`.

## 4. Job state machine

Implemented once, in `backend/app/contracts/state_machine.py` (owner M2). The API and the worker both use it, and nothing else may change `status`.

```
CREATED ──start(valid upload)──▶ UPLOADED ──enqueue──▶ QUEUED ──claim──▶ TRANSCRIBING
TRANSCRIBING ──▶ EXTRACTING ──▶ ANALYZING ──▶ VALIDATING ──▶ NEEDS_REVIEW | READY
NEEDS_REVIEW ──all blocking clarifications resolved / user finalizes──▶ READY
any of {CREATED, UPLOADED, QUEUED, TRANSCRIBING, EXTRACTING, ANALYZING, VALIDATING} ──▶ FAILED
any of {CREATED, UPLOADED, QUEUED, TRANSCRIBING, EXTRACTING, ANALYZING, VALIDATING, NEEDS_REVIEW} ──cancel──▶ CANCELLED
FAILED ──retry (error.retryable && attempts < MAX_ATTEMPTS)──▶ QUEUED
```

```python
ALLOWED: dict[JobStatus, set[JobStatus]] = {
    CREATED:      {UPLOADED, FAILED, CANCELLED},
    UPLOADED:     {QUEUED, FAILED, CANCELLED},
    QUEUED:       {TRANSCRIBING, FAILED, CANCELLED},
    TRANSCRIBING: {EXTRACTING, FAILED, CANCELLED},
    EXTRACTING:   {ANALYZING, FAILED, CANCELLED},
    ANALYZING:    {VALIDATING, FAILED, CANCELLED},
    VALIDATING:   {NEEDS_REVIEW, READY, FAILED, CANCELLED},
    NEEDS_REVIEW: {READY, CANCELLED},
    READY:        set(),          # edits create recipe versions; status stays READY
    FAILED:       {QUEUED},       # only via POST /retry when retryable
    CANCELLED:    set(),
}
TERMINAL = {READY, FAILED, CANCELLED}      # FAILED is terminal unless retried
ACTIVE   = {UPLOADED, QUEUED, TRANSCRIBING, EXTRACTING, ANALYZING, VALIDATING}
```

**Status vs. stage mapping** (the worker sets status when it enters the first stage of a group):

| Status | Stages run while in it |
|---|---|
| TRANSCRIBING | `normalize`, `transcribe` (submit + poll); `frames_coarse` runs **concurrently** |
| EXTRACTING | `frames_coarse` (finish), `frames_dense` (needs the transcript) |
| ANALYZING | `speech_normalize`, `vision`, `align`, `synthesize` |
| VALIDATING | `validate` (deterministic + verifier + clarification generation) |

**Rules:**
- Every transition is a DynamoDB conditional update `status = :expected` (see [DATABASE.md](DATABASE.md)). A failed condition raises `InvalidStateTransition` (`409 invalid_state_transition`) or, for duplicate starts, returns the current job.
- `stageProgress` changes do not change `status`.
- When `CANCELLED` is set, the worker stops at the next stage boundary and calls cleanup.

## 5. Shared models (Python, canonical)

Location: `backend/app/contracts/models.py` (owner M2). Base:

```python
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

class ContractModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

# Strict scalars (reject "5" for a number, "true" for a bool) instead of model-level strict=True:
Num = Annotated[float, Strict()]
Count = Annotated[int, Strict()]
Flag = Annotated[bool, Strict()]
Seconds = Annotated[float, Strict(), Field(ge=0), AfterValidator(round_ms)]  # rounded to 3 dp
Confidence = Annotated[float, Strict(), Field(ge=0, le=1)]
```

### 5.1 Job

```python
class JobError(ContractModel):
    code: ErrorCode                 # see §7
    stage: StageName | None
    retryable: bool
    message: str                    # user-safe, no stack traces, no URLs

class StageInfo(ContractModel):
    state: StageState
    started_at: str | None
    finished_at: str | None
    detail: str | None              # user-safe e.g. "12 frames analysed"

class Consent(ContractModel):
    given: bool                     # must be True to create a job
    at: str
    version: str                    # consent text version, e.g. "2026-12-v1"

class MediaInfo(ContractModel):
    filename: str                   # sanitized, display only
    content_type: Literal["video/mp4", "video/quicktime"]
    size_bytes: int = Field(gt=0)
    duration_s: Seconds | None      # set after probe
    video_codec: str | None
    audio_codec: str | None

class Job(ContractModel):
    id: str
    status: JobStatus
    stage_progress: dict[StageName, StageInfo]
    error: JobError | None
    attempts: int = Field(ge=0)
    created_at: str
    updated_at: str
    current_recipe_version: int | None
    consent: Consent
    media: MediaInfo
    language_hint: Literal["hi-en", "hi"] = "hi-en"
```

`owner_hash`, `lease_owner` and `lease_expires_at` are stored in DynamoDB but are **never** part of the API model.

### 5.2 Transcript, frames, observations

```python
class Word(ContractModel):
    w: str
    start_s: Seconds
    end_s: Seconds
    confidence: float | None = Field(default=None, ge=0, le=1)

class Utterance(ContractModel):
    id: str                          # u-0007
    start_s: Seconds
    end_s: Seconds
    text_original: str               # Transcribe output, original script; NEVER overwritten
    text_corrected: str | None       # constrained ASR correction (lexicon-only)
    translation_en: str | None
    language_codes: list[str]        # e.g. ["hi-IN"] or ["hi-IN","en-IN"]
    words: list[Word]
    confidence: float | None
    low_confidence_spans: list[str] = []

class Transcript(ContractModel):
    job_id: str
    utterances: list[Utterance]
    source: Literal["amazon-transcribe", "fixture"]

class Frame(ContractModel):
    id: str                          # f-018500
    t_s: Seconds                     # decoded presentation timestamp
    s3_key: str                      # never a URL
    width: int
    height: int
    sampling: Literal["coarse", "scene", "motion", "dense"]
    sharpness: float | None

class VisualObservation(ContractModel):
    id: str                          # v-0012
    frame_ids: list[str] = Field(min_length=1)
    start_s: Seconds
    end_s: Seconds
    kind: ObservationKind
    label: str                       # short canonical label ("ghee")
    lexicon_id: str | None
    description: str
    confidence: float = Field(ge=0, le=1)       # calibrated (see MODEL_STRATEGY.md)
    uncertainty: str | None
```

### 5.3 Evidence

```python
class Evidence(ContractModel):
    id: str                          # e-0042
    kind: EvidenceKind
    start_s: Seconds
    end_s: Seconds
    utterance_id: str | None
    frame_id: str | None
    observation_id: str | None
    text_original: str | None        # copied from Utterance for speech evidence
    translation_en: str | None
    observation: str | None          # copied from VisualObservation.description
    confidence: float | None
    provenance: Provenance

    @model_validator(mode="after")
    def _refs(self):
        # speech → utterance_id required; frame → frame_id; visual_observation → observation_id
        # end_s >= start_s
        ...

class EvidenceBundle(ContractModel):
    job_id: str
    transcript: Transcript
    frames: list[Frame]
    observations: list[VisualObservation]
    evidence: list[Evidence]
    alignment: list["AlignedEvent"]

class AlignedEvent(ContractModel):
    id: str                          # ev-0003 (event id, internal)
    start_s: Seconds
    end_s: Seconds
    utterance_ids: list[str]
    observation_ids: list[str]
    evidence_ids: list[str]
    provenance: Provenance           # spoken | visual | spoken_and_visual
    alignment_score: float = Field(ge=0, le=1)
```

### 5.4 Quantity (the core invariant)

```python
class Quantity(ContractModel):
    amount: float | None = Field(default=None, gt=0)
    unit: StandardUnit | None = None        # exact unit
    vague_unit: str | None = None           # spoonful, handful, pinch, katori...
    descriptor_original: str | None = None  # "thoda sa", "ek chammach"
    status: QtyStatus
    evidence_ids: list[str] = []
    clarification_id: str | None = None

    @model_validator(mode="after")
    def _invariant(self):
        if self.unit is not None and self.vague_unit is not None:
            raise ValueError("unit and vague_unit are mutually exclusive")
        match self.status:
            case QtyStatus.OBSERVED:
                # exact amount + exact unit, backed by evidence
                if self.amount is None or self.unit is None or not self.evidence_ids:
                    raise ValueError("observed requires amount, unit and evidence_ids")
            case QtyStatus.ESTIMATED:
                # NEVER a standard unit; only a vague-unit count or descriptor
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
```

The model validator enforces the shape. The **pipeline validator** (M3) also enforces the semantics:
- For `observed`, at least one cited speech evidence (its `text_original`, or `text_corrected` if the correction came from the lexicon) or `label_text` observation contains the same number. The number is parsed by the rule-based Hindi/Hinglish numeral parser.
- For `confirmed`, the referenced clarification must be `answered`, and its answer must equal this quantity.

**Examples:**

| Situation | Quantity |
|---|---|
| "500 gram gajar" spoken | `{amount:500, unit:"g", status:"observed", evidenceIds:["e-0003"]}` |
| "thoda sa ghee", one spoon visible | `{amount:1, vagueUnit:"spoonful", descriptorOriginal:"thoda sa", status:"estimated", evidenceIds:["e-0011","e-0012"]}` |
| User says it was a tablespoon | `{amount:1, unit:"tbsp", status:"confirmed", clarificationId:"c-01", evidenceIds:[...]}` |
| Sugar added, amount never shown or said | `{status:"unknown"}` |

### 5.5 Recipe

```python
class VisualCheckpoint(ContractModel):
    description: str                 # "carrots look glossy"
    frame_id: str
    t_s: Seconds
    evidence_ids: list[str] = Field(min_length=1)

class Ingredient(ContractModel):
    id: str                          # i-03
    name: str                        # English display name
    name_original: str | None        # as spoken ("gajar", "घी")
    lexicon_id: str | None
    quantity: Quantity
    evidence_ids: list[str]
    provenance: Provenance
    notes: str | None

class RecipeStep(ContractModel):
    id: str                          # s-02
    order: int = Field(ge=1)
    instruction_en: str
    instruction_original: str | None # cook's own words, original script
    source_utterance_ids: list[str]
    evidence_ids: list[str]
    start_s: Seconds
    end_s: Seconds
    provenance: Provenance
    visual_checkpoints: list[VisualCheckpoint] = []
    ingredient_ids: list[str] = []
    stated_duration: str | None      # ONLY if spoken ("5 minute"); never inferred

class ClarificationOption(ContractModel):
    id: str                          # "opt-1"
    label: str                       # "Tablespoon"
    quantity: Quantity | None        # the value applied if chosen (status confirmed)

class ClarificationTarget(ContractModel):
    type: Literal["ingredient", "step", "observation"]
    id: str
    field: str                       # "quantity" | "name" | "instruction_en" | "description"

class ClarificationAnswer(ContractModel):
    choice: AnswerChoice
    option_id: str | None
    custom_quantity: Quantity | None
    text: str | None
    answered_at: str

class Clarification(ContractModel):
    id: str                          # c-01
    kind: ClarificationKind
    target: ClarificationTarget
    question: str                    # "At 00:18, the cook added one spoonful of ghee. Was it ..."
    at_s: Seconds
    evidence_ids: list[str] = Field(min_length=1)
    options: list[ClarificationOption]
    allow_custom: bool
    allow_keep_approximate: bool
    allow_unknown: bool
    blocking: bool                   # true → job stays NEEDS_REVIEW until resolved
    status: ClarificationStatus
    answer: ClarificationAnswer | None

class ValidationIssue(ContractModel):
    code: Literal["unknown_evidence_id", "unsupported_exact_quantity", "timestamp_out_of_range",
                  "step_order", "contradiction", "unsupported_claim", "missing_evidence"]
    target_ref: str                  # "i-03.quantity", "s-02"
    message: str
    resolved_by: Literal["downgraded", "removed", "clarification", "repaired"] | None

class RecipeValidation(ContractModel):
    status: ValidationStatus
    issues: list[ValidationIssue]
    validator_version: str           # e.g. "validator-1.0+prompts-v1"

class Recipe(ContractModel):
    recipe_id: str                   # "rcp_" + job ulid
    job_id: str
    version: int = Field(ge=1)
    parent_version: int | None
    title: str
    title_original: str | None
    description: str | None
    servings: str | None             # only if spoken; never inferred
    ingredients: list[Ingredient]
    steps: list[RecipeStep]
    clarifications: list[Clarification]
    validation: RecipeValidation
    created_by: RecipeAuthor
    change_summary: str | None
    created_at: str

class RecipeVersionSummary(ContractModel):
    version: int
    parent_version: int | None
    created_by: RecipeAuthor
    change_summary: str | None
    created_at: str
    open_clarifications: int
```

**Recipe-level invariants** (checked by the M3 validator before saving and re-checked by the M2 versioning service on every new version):
1. Every `evidence_ids` entry exists in the job's evidence bundle.
2. Every `*_s` timestamp is between 0 and `media.duration_s`.
3. Steps are ordered by `order`, and `start_s` does not decrease (±1 s tolerance for overlapping actions).
4. Every `ingredient_ids` and `target.id` reference resolves.
5. No Quantity breaks §5.4.

### 5.6 API request models

```python
class CreateJobRequest(ContractModel):
    consent: bool                    # must be True → else 400 invalid_request
    consent_version: str
    filename: str = Field(max_length=200)
    content_type: Literal["video/mp4", "video/quicktime"]
    size_bytes: int = Field(gt=0)    # <= MAX_UPLOAD_MB enforced server-side
    language_hint: Literal["hi-en", "hi"] = "hi-en"

class CreateJobResponse(ContractModel):
    job: Job
    upload_url: str                  # presigned PUT, PRESIGN_TTL_S (600 s)
    upload_headers: dict[str, str]   # {"Content-Type": ...} the client MUST send
    object_key: str

class MediaUrls(ContractModel):
    video_url: str                   # presigned GET of normalized.mp4 (or original before normalize)
    frame_urls: dict[str, str]       # frameId → presigned GET (only frames referenced by recipe)
    expires_at: str

class AnswerItem(ContractModel):
    clarification_id: str
    choice: AnswerChoice
    option_id: str | None = None
    custom_quantity: Quantity | None = None
    text: str | None = None

class EditItem(ContractModel):
    op: Literal["update_ingredient", "update_step", "remove_ingredient", "remove_step",
                "add_ingredient", "reorder_steps", "update_title"]
    target_id: str | None
    value: dict                      # validated per-op by the service (typed in API.md)

class AnswersRequest(ContractModel):
    expected_version: int = Field(ge=1)
    answers: list[AnswerItem] = []
    edits: list[EditItem] = []
    finalize: bool = False           # move NEEDS_REVIEW → READY if no blocking clarification is open

class JobList(ContractModel):
    items: list[Job]
    next_cursor: str | None
```

## 6. TypeScript types

These are generated. The expected shape is shown here only for reference, and `frontend/src/api/generated/schema.ts` is the real source:

```ts
export type QtyStatus = "observed" | "estimated" | "confirmed" | "unknown";
export type JobStatus = "CREATED" | "UPLOADED" | "QUEUED" | "TRANSCRIBING" | "EXTRACTING"
  | "ANALYZING" | "VALIDATING" | "NEEDS_REVIEW" | "READY" | "FAILED" | "CANCELLED";
export interface Quantity { amount: number | null; unit: StandardUnit | null; vagueUnit: string | null;
  descriptorOriginal: string | null; status: QtyStatus; evidenceIds: string[]; clarificationId: string | null; }
export interface Evidence { id: string; kind: "speech" | "frame" | "visual_observation";
  startS: number; endS: number; utteranceId: string | null; frameId: string | null;
  observationId: string | null; textOriginal: string | null; translationEn: string | null;
  observation: string | null; confidence: number | null; provenance: Provenance; }
export interface Ingredient { id: string; name: string; nameOriginal: string | null;
  lexiconId: string | null; quantity: Quantity; evidenceIds: string[]; provenance: Provenance; notes: string | null; }
// ...Job, RecipeStep, Clarification, Recipe, etc. as in §5
```

`GET /jobs/{id}/recipe` returns a `RecipeResponse = { recipe: Recipe, evidence: Evidence[] }`. Only the evidence referenced by the recipe is included, so the UI can render the evidence drawer without a second call.

**Frontend aliases:** `frontend/src/api/types.ts` may re-export generated types under short names (`export type Recipe = components["schemas"]["Recipe"]`). That file contains no new shapes.

## 7. Error envelope and codes

```json
{ "error": { "code": "version_conflict", "message": "This recipe was updated elsewhere. Reload to see the latest version.",
             "retryable": false, "details": { "currentVersion": 4 }, "requestId": "req_01jf..." } }
```

| Code | HTTP | Retryable | Meaning / UI action |
|---|---|---|---|
| `invalid_request` | 400 | no | Malformed body or consent missing. Show field errors |
| `unauthorized` | 401 | no | No or invalid owner cookie. UI calls `POST /sessions` and retries once |
| `not_found` | 404 | no | Missing **or owned by someone else** (no enumeration) |
| `rate_limited` | 429 | yes | Includes a `Retry-After` header |
| `invalid_media` | 422 | no | Probe failed or the file is not a video |
| `media_too_large` | 413 | no | Over `MAX_UPLOAD_MB` |
| `media_too_long` | 422 | no | Over `MAX_DURATION_S` |
| `media_too_short` | 422 | no | Under `MIN_DURATION_S` |
| `unsupported_codec` | 422 | no | Codec not in the allow-list |
| `upload_missing` | 409 | yes | `start` called before the PUT finished |
| `upload_expired` | 410 | no | The job is older than the presign TTL with no object. Create a new job |
| `invalid_state_transition` | 409 | no | For example, retrying a job that is not FAILED |
| `version_conflict` | 409 | no | `expectedVersion` is stale. `details.currentVersion` is included |
| `processing_failed` | 500 (in `Job.error`) | depends | Generic stage failure |
| `transcription_failed` | in `Job.error` | yes | Transcribe returned FAILED |
| `model_throttled` | in `Job.error` | yes | Bedrock throttling after retries were exhausted |
| `export_failed` | 500 | yes | |
| `internal_error` | 500 | yes | No details are ever leaked |

Python: `class ErrorCode(StrEnum)` in `backend/app/contracts/errors.py`, plus `ApiError(code, message, retryable, details, status)`. Messages are written for users and never contain stack traces, presigned URLs, model IDs or prompt text.

## 8. Internal seams (Python interfaces)

### 8.1 Ports (owner M4 defines AWS adapters; M2 owns JobRepository; M3 owns model ports)

```python
class ObjectStore(Protocol):           # M4: adapters/aws/s3.py ; tests: moto
    def put_json(self, key: str, obj: BaseModel | dict) -> None: ...
    def get_json(self, key: str) -> dict: ...
    def put_file(self, key: str, path: Path, content_type: str) -> None: ...
    def download(self, key: str, path: Path) -> None: ...
    def exists(self, key: str) -> bool: ...
    def head(self, key: str) -> dict | None: ...
    def presign_put(self, key: str, content_type: str, ttl_s: int) -> str: ...
    def presign_get(self, key: str, ttl_s: int) -> str: ...
    def delete_prefix(self, prefix: str) -> int: ...

class JobQueue(Protocol):              # M4: adapters/aws/sqs.py | local in-process queue
    def enqueue(self, job_id: str, attempt: int) -> None: ...
    def receive(self, wait_s: int) -> list["QueueMessage"]: ...
    def extend(self, msg: "QueueMessage", visibility_s: int) -> None: ...
    def ack(self, msg: "QueueMessage") -> None: ...

class JobRepository(Protocol):         # M2: repositories/jobs.py (the ONLY DynamoDB job/recipe code)
    def create(self, job: Job, owner_hash: str) -> None: ...
    def get(self, job_id: str) -> Job | None: ...
    def get_for_owner(self, job_id: str, owner_hash: str) -> Job | None: ...
    def list_for_owner(self, owner_hash: str, limit: int, cursor: str | None) -> JobList: ...
    def transition(self, job_id: str, expected: JobStatus, new: JobStatus,
                   *, error: JobError | None = None) -> Job: ...      # conditional
    def claim(self, job_id: str, worker_id: str, lease_s: int) -> Job | None: ...
    def renew_lease(self, job_id: str, worker_id: str, lease_s: int) -> bool: ...
    def set_stage(self, job_id: str, stage: StageName, info: StageInfo) -> None: ...
    def increment_attempts(self, job_id: str) -> int: ...
    def put_recipe_version(self, recipe: Recipe, expected_current: int | None) -> None: ...
    def get_recipe(self, job_id: str, version: int | None = None) -> Recipe | None: ...
    def list_recipe_versions(self, job_id: str) -> list[RecipeVersionSummary]: ...
    def delete_job(self, job_id: str) -> None: ...

class Transcriber(Protocol):           # M3: pipeline/speech/transcribe.py | FakeTranscriber
    def start(self, job_id: str, media_key: str, language_hint: str) -> str: ...
    def poll(self, transcription_job_name: str) -> Literal["IN_PROGRESS", "COMPLETED", "FAILED"]: ...
    def fetch(self, transcription_job_name: str) -> dict: ...  # raw Transcribe JSON

class VisionModel(Protocol):           # M3: pipeline/vision/bedrock_vision.py | FakeVision
    def analyze_window(self, window: "VisionWindowInput") -> "VisionWindowOutput": ...

class TextModel(Protocol):             # M3: pipeline/agents/models.py | FakeTextModel
    def structured(self, *, role: str, system: str, user: str,
                   schema: type[BaseModel], effort: str) -> BaseModel: ...

class Embedder(Protocol):              # M3: pipeline/embeddings/ | FakeEmbedder
    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...
    def embed_images(self, image_keys: list[str]) -> list[list[float]]: ...
```

### 8.2 Pipeline stage seam (M3 produces, M4 consumes)

```python
@dataclass(frozen=True)
class StageContext:
    job: Job
    store: ObjectStore
    transcriber: Transcriber
    vision: VisionModel
    text_model: TextModel
    embedder: Embedder
    settings: Settings                 # M4's core/settings.py
    workdir: Path                      # per-job temp dir; worker deletes after run
    budget: "CallBudget"               # enforces MAX_* model-call & token caps
    log: "JobLogger"                   # structured, redacting logger
    cancelled: Callable[[], bool]      # cooperative cancellation check

@dataclass(frozen=True)
class StageResult:
    stage: StageName
    artifact_keys: list[str]           # S3 keys written (immutable)
    detail: str                        # user-safe progress text
    metrics: dict[str, float]          # counts, latency, tokens (no content)

# M3 exports, in backend/app/pipeline/stages.py:
STAGES: list[tuple[StageName, JobStatus, Callable[[StageContext], StageResult]]] = [
    (StageName.NORMALIZE,        JobStatus.TRANSCRIBING, run_normalize),
    (StageName.TRANSCRIBE,       JobStatus.TRANSCRIBING, run_transcribe),      # frames_coarse in parallel
    (StageName.FRAMES_COARSE,    JobStatus.EXTRACTING,   run_frames_coarse),
    (StageName.FRAMES_DENSE,     JobStatus.EXTRACTING,   run_frames_dense),
    (StageName.SPEECH_NORMALIZE, JobStatus.ANALYZING,    run_speech_normalize),
    (StageName.VISION,           JobStatus.ANALYZING,    run_vision),
    (StageName.ALIGN,            JobStatus.ANALYZING,    run_align),
    (StageName.SYNTHESIZE,       JobStatus.ANALYZING,    run_synthesize),
    (StageName.VALIDATE,         JobStatus.VALIDATING,   run_validate),       # returns final status hint
]
```

**Stage function rules:**
1. **Idempotent and checkpointed.** A stage first checks whether its output artifact already exists. If it does, it returns the existing `StageResult` without calling any model.
2. **No direct status changes.** Only the M4 runner calls `JobRepository.transition` and `set_stage`.
3. **Typed exceptions.** Stages raise only `StageError(code: ErrorCode, retryable: bool, message: str)`, or let `botocore` throttling errors through for the runner's retry policy.
4. `run_validate` writes the first `Recipe` (version 1) through `JobRepository.put_recipe_version(expected_current=None)` and returns `detail` together with `final_status ∈ {NEEDS_REVIEW, READY}` in `metrics["needs_review"]`.

## 9. S3 key layout

```
jobs/{jobId}/source/original.{mp4|mov}
jobs/{jobId}/media/normalized.mp4         # H.264/AAC, ≤720p, canonical timeline
jobs/{jobId}/media/audio.flac             # 16 kHz mono
jobs/{jobId}/transcribe/                  # Transcribe OutputKey prefix
jobs/{jobId}/frames/{frameId}.jpg         # 768px long edge
jobs/{jobId}/artifacts/transcript.json
jobs/{jobId}/artifacts/frames.json
jobs/{jobId}/artifacts/speech_normalized.json
jobs/{jobId}/artifacts/observations.json
jobs/{jobId}/artifacts/alignment.json
jobs/{jobId}/artifacts/evidence_bundle.json
jobs/{jobId}/artifacts/recipe_draft.json
jobs/{jobId}/artifacts/validation.json
jobs/{jobId}/artifacts/metrics.json       # tokens, calls, latency (no content)
jobs/{jobId}/exports/recipe_v{n}.{json|md}
eval/videos/{videoId}.mp4                 # consented eval set only (never in git)
```

## 10. Golden fixtures (owner M3, due at G0)

`contracts/fixtures/gajar_ka_halwa/`. These are hand-written, internally consistent and validate against §5:

| File | Content |
|---|---|
| `job_created.json` … `job_ready.json` | One `Job` per status, including `job_failed_retryable.json` |
| `transcript.json` | About 12 utterances, Hinglish, including "thoda sa ghee daal do" at 18.2–19.6 s |
| `frames.json` | About 40 frames, including `f-018500` (spoon over the pan) |
| `observations.json` | Including "milk poured" at 71 s with **no** utterance (visual-only) |
| `evidence_bundle.json` | The full `EvidenceBundle` |
| `recipe_v1.json` | Pipeline output: ghee `estimated` 1 spoonful; open clarification `c-01` (blocking); carrots 500 g `observed`; milk step `provenance: visual`; sugar `unknown` |
| `recipe_v2.json` | After answering `c-01` with "tablespoon": ghee `confirmed` 1 tbsp, `parentVersion: 1`, `createdBy: user` |
| `answers_c01_tbsp.json` | The `AnswersRequest` that turns v1 into v2 |
| `frames/*.jpg` | Placeholder images clearly marked "FIXTURE". Never presented as real evidence |
| `transcribe_raw.json` | A recorded Transcribe JSON shape used by `FakeTranscriber` |
| `vision_responses/*.json` | Recorded `VisionWindowOutput` objects used by `FakeVision` |

`backend/tests/contracts/test_fixtures_valid.py` (owner M2) loads every fixture into its model. It also checks recipe invariants 1–5. CI fails if a fixture drifts from the contract.

## 11. Contract change process

1. Open a `contract/<topic>` branch and PR that edits **this file** and `backend/app/contracts/**` together.
2. The PR description gives the reason, the affected modules, whether the change is breaking or additive, and a migration note.
3. **Required approvals:** M2 (schema owner) plus every member whose module consumes the changed shape. M4 approves as process owner.
4. After merge: bump the version in the header, add an entry to [CHANGELOG.md](../CHANGELOG.md), regenerate `contracts/openapi.json` and the TS types, update fixtures, and notify all members via the status board in [TEAM_INTEGRATION_PLAYBOOK.md](../TEAM_INTEGRATION_PLAYBOOK.md).
5. No feature branch may contain a contract change. CI rejects PRs from `feature/*` that touch `backend/app/contracts/**`, `contracts/**` or this file (M4 implements the check).

## 12. Sign-off (G0)

| Member | Role | Approved version | Date | Signature (GitHub handle) |
|---|---|---|---|---|
| M1 | Frontend | | | |
| M2 | Backend / schema owner | | | |
| M3 | AI / evidence semantics | | | |
| M4 | Infra / process owner | | | |
