"""Shared enums. Canonical definition: docs/INTEGRATION_CONTRACT.md §3 (owner: M2)."""

from enum import StrEnum


class JobStatus(StrEnum):
    CREATED = "CREATED"
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    TRANSCRIBING = "TRANSCRIBING"
    EXTRACTING = "EXTRACTING"
    ANALYZING = "ANALYZING"
    VALIDATING = "VALIDATING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class StageName(StrEnum):
    """Keys of Job.stageProgress."""

    NORMALIZE = "normalize"
    TRANSCRIBE = "transcribe"
    FRAMES_COARSE = "frames_coarse"
    FRAMES_DENSE = "frames_dense"
    SPEECH_NORMALIZE = "speech_normalize"
    VISION = "vision"
    ALIGN = "align"
    SYNTHESIZE = "synthesize"
    VALIDATE = "validate"


class StageState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class QtyStatus(StrEnum):
    OBSERVED = "observed"
    ESTIMATED = "estimated"
    CONFIRMED = "confirmed"
    UNKNOWN = "unknown"


class StandardUnit(StrEnum):
    """Exact measuring units. PIECE counts discrete items and is also an exact unit."""

    G = "g"
    KG = "kg"
    ML = "ml"
    L = "l"
    TSP = "tsp"
    TBSP = "tbsp"
    CUP = "cup"
    PIECE = "piece"


class EvidenceKind(StrEnum):
    SPEECH = "speech"
    FRAME = "frame"
    VISUAL_OBSERVATION = "visual_observation"


class Provenance(StrEnum):
    SPOKEN = "spoken"
    VISUAL = "visual"
    SPOKEN_AND_VISUAL = "spoken_and_visual"
    USER = "user"


class ObservationKind(StrEnum):
    INGREDIENT = "ingredient"
    UTENSIL = "utensil"
    ACTION = "action"
    TEXTURE = "texture"
    COLOR = "color"
    LABEL_TEXT = "label_text"
    TRANSITION = "transition"


class ClarificationKind(StrEnum):
    QUANTITY = "quantity"
    INGREDIENT_IDENTITY = "ingredient_identity"
    VISUAL_OBSERVATION = "visual_observation"
    MISSING_INFO = "missing_info"


class ClarificationStatus(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    DISMISSED = "dismissed"


class AnswerChoice(StrEnum):
    OPTION = "option"
    CUSTOM = "custom"
    KEEP_APPROXIMATE = "keep_approximate"
    UNKNOWN = "unknown"
    CORRECT_TEXT = "correct_text"
    CONFIRM = "confirm"


class ValidationStatus(StrEnum):
    PASSED = "passed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class RecipeAuthor(StrEnum):
    PIPELINE = "pipeline"
    USER = "user"


class ExportFormat(StrEnum):
    JSON = "json"
    MD = "md"
