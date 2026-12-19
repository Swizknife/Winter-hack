/**
 * Manual contract-mirrored types for M1 mock-first development.
 * Source of truth: docs/INTEGRATION_CONTRACT.md / docs/API.md / contracts/openapi.json (when available).
 * TODO(M1.8): replace with imports from ./generated/schema.ts once M2 exports OpenAPI.
 * Do not treat this file as a contract definition.
 */
export type JobStatus =
  | "CREATED" | "UPLOADED" | "QUEUED" | "TRANSCRIBING" | "EXTRACTING"
  | "ANALYZING" | "VALIDATING" | "NEEDS_REVIEW" | "READY" | "FAILED" | "CANCELLED";

export type StageName = "normalize" | "transcribe" | "frames" | "speech_normalize" | "vision" | "align" | "synthesize" | "validate";
export type StageState = "pending" | "running" | "done" | "failed" | "skipped";
export interface StageInfo { name: StageName; state: StageState; startedAt?: string; endedAt?: string; message?: string }
export interface JobError { code: string; message: string; retryable: boolean; details?: Record<string, unknown> }
export interface Job {
  id: string; ownerHash?: string; status: JobStatus; createdAt: string; updatedAt: string;
  attempts: number; currentRecipeVersion: number; languageHint?: string;
  media?: { durationS?: number; videoCodec?: string; audioCodec?: string };
  stageProgress: Partial<Record<StageName, StageState>>; error?: JobError | null;
}
export interface JobList { items: Job[]; nextCursor?: string | null }

export type QtyStatus = "observed" | "estimated" | "confirmed" | "unknown";
export type StandardUnit = "g"|"kg"|"ml"|"l"|"tsp"|"tbsp"|"cup"|"piece";
export interface Quantity { status: QtyStatus; display: string; amount?: number; unit?: string | StandardUnit; clarificationId?: string }
export interface Ingredient { id: string; name: string; quantity: Quantity; provenance?: "spoken"|"visual"|"spoken_and_visual"|"user"; notes?: string }
export interface VisualCheckpoint { frameId: string; timestampS: number; caption: string }
export interface RecipeStep {
  id: string; order: number; instructionEn: string; instructionOriginal?: string;
  startS?: number; endS?: number; statedDurationS?: number;
  ingredientIds: string[]; evidenceIds: string[]; checkpoint?: VisualCheckpoint;
  provenance?: "spoken"|"visual"|"spoken_and_visual"|"user";
}
export interface ClarificationOption { id: string; label: string; quantity?: Quantity }
export interface Clarification {
  id: string; targetId: string; targetType: "ingredient"|"step"; question: string;
  status: "open"|"answered"; options: ClarificationOption[];
  allowKeepApproximate?: boolean; allowUnknown?: boolean; answer?: unknown;
  evidenceIds?: string[];
}
export interface Utterance { id: string; startS: number; endS: number; textOriginal: string; textTranslated?: string; confidence?: number }
export interface Frame { id: string; timestampS: number; imageUrl?: string; label?: string }
export interface Evidence {
  id: string; type: "transcript"|"frame"|"observation"; startS?: number; endS?: number;
  utteranceIds?: string[]; frameIds?: string[]; quoteOriginal?: string; quoteTranslated?: string;
  observation?: string; confidenceLabel?: string; why?: string;
}
export interface Recipe {
  id: string; jobId: string; version: number; title: string; language?: string;
  servings?: string; ingredients: Ingredient[]; steps: RecipeStep[];
  clarifications: Clarification[]; createdAt: string; createdBy: "system"|"user"; changeSummary?: string;
  hasOpenClarifications?: boolean;
}
export interface RecipeBundle { recipe: Recipe; evidence: Evidence[]; utterances?: Utterance[]; frames?: Frame[] }
export interface RecipeVersionSummary { version: number; createdAt: string; createdBy: "system"|"user"; changeSummary?: string }
export interface MediaUrls { videoUrl: string; frameUrls: Record<string,string>; expiresAt: string }
export interface CreateJobResponse { job: Job; uploadUrl: string; uploadHeaders: Record<string,string>; objectKey: string }
export interface AnswersRequest {
  expectedVersion: number;
  answers: Array<{ clarificationId: string; choice: "option"|"custom"|"keep_approximate"|"unknown"|"correct_text"|"confirm"; optionId?: string; customQuantity?: Quantity; value?: string }>;
  edits: Array<Record<string, unknown>>;
  finalize?: boolean;
}
export interface ApiErrorBody { error: { code: string; message: string; retryable: boolean; details?: Record<string, unknown>; requestId?: string } }

export const ERROR_MESSAGES: Record<string, { message: string; action?: string }> = {
  invalid_media: { message: "We couldn't read this video. Try an MP4 or MOV recorded on a phone.", action: "Choose another file" },
  unsupported_codec: { message: "We couldn't read this video. Try an MP4 or MOV recorded on a phone.", action: "Choose another file" },
  media_too_large: { message: "This video is larger than the allowed size.", action: "Choose another file" },
  media_too_long: { message: "Videos must be between 30 seconds and 5 minutes.", action: "Choose another file" },
  media_too_short: { message: "Videos must be between 30 seconds and 5 minutes.", action: "Choose another file" },
  upload_missing: { message: "Upload didn't finish.", action: "Retry upload" },
  upload_expired: { message: "Upload link expired.", action: "Start again" },
  transcription_failed: { message: "Processing hit a problem while listening to the video.", action: "Retry" },
  model_throttled: { message: "Processing hit a problem while analyzing the recipe.", action: "Retry" },
  processing_failed: { message: "Processing hit a problem.", action: "Retry" },
  version_conflict: { message: "This recipe changed elsewhere.", action: "Reload, then re-apply unsaved edits" },
  rate_limited: { message: "You're making recipes quickly. Try again in a moment.", action: "Wait" },
  not_found: { message: "This recipe doesn't exist or isn't yours.", action: "Go to the cookbook" },
  internal_error: { message: "Something went wrong on our side.", action: "Retry" },
  invalid_request: { message: "Something about that request wasn't valid.", action: "Check and try again" },
  unauthorized: { message: "Your session couldn't be confirmed.", action: "Refresh and try again" },
  invalid_state_transition: { message: "That action isn't available right now.", action: "Refresh" },
  export_failed: { message: "Export couldn't be completed.", action: "Retry" },
};
