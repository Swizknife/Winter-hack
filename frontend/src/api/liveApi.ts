// The real backend behind the same methods as mockApi, so pages can switch with VITE_USE_MOCKS.
// Flow (docs/API.md): POST /sessions once (and again after a 401) -> POST /jobs -> PUT the file to
// the presigned uploadUrl with uploadHeaders -> POST /jobs/{id}/start -> poll GET /jobs/{id}.
import { apiFetch } from "./client";
import { ApiError } from "./errors";
import type { AnswersRequest, CreateJobResponse, Job, MediaUrls, RecipeBundle, RecipeVersionSummary } from "./types";
import type { DemoVideoSource } from "../mocks/demoData";
import { notifyDemo } from "../mocks/mockApi";

const CONSENT_VERSION = "2026-12-v1";
let session: Promise<unknown> | null = null;

function ensureSession(force = false): Promise<unknown> {
  if (force || !session) {
    session = apiFetch("/sessions", { method: "POST" }).catch((e) => { session = null; throw e; });
  }
  return session;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  await ensureSession();
  try {
    return await apiFetch<T>(path, init);
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      await ensureSession(true);
      return apiFetch<T>(path, init);
    }
    throw e;
  }
}

function put(url: string, file: File, headers: Record<string, string>, onProgress: (p: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) onProgress(Math.round((ev.loaded / ev.total) * 100)); };
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300
      ? (onProgress(100), resolve())
      : reject(new ApiError({ code: "upload_failed", message: "The upload failed. Please try again.", retryable: true, status: xhr.status })));
    xhr.onerror = () => reject(new ApiError({ code: "upload_failed", message: "The upload failed. Check your connection and try again.", retryable: true, status: 0 }));
    xhr.send(file);
  });
}

const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });

// ---- the API's contract shapes -> the shapes the pages were built on (api/types.ts) ----
/* eslint-disable @typescript-eslint/no-explicit-any */
type Raw = any;
const EVIDENCE_TYPE: Record<string, "transcript" | "frame" | "observation"> = { speech: "transcript", frame: "frame", visual_observation: "observation" };
const createdBy = (v: string): "system" | "user" => (v === "user" ? "user" : "system");

function display(q: Raw): string {
  if (!q) return "amount not confirmed";
  const n = q.amount != null ? String(Math.round(q.amount * 100) / 100) : "";
  if (q.amount != null && q.unit) return `${n} ${q.unit}`;
  if (q.vagueUnit) return `${n ? n + " " : ""}${q.vagueUnit}${q.status === "estimated" ? " (approx.)" : ""}`;
  if (q.amount != null) return n;
  return "amount not confirmed";
}

function toJob(j: Raw): Job {
  const stages: Record<string, string> = {};
  Object.entries(j.stageProgress ?? {}).forEach(([k, v]: [string, Raw]) => { stages[k] = typeof v === "string" ? v : v?.state ?? "pending"; });
  // the pipeline samples frames in two stages; the progress page shows them as one
  const parts = [stages.frames_coarse, stages.frames_dense].filter(Boolean);
  if (parts.length && !stages.frames) {
    stages.frames = parts.includes("failed") ? "failed" : parts.includes("running") ? "running"
      : parts.every((p) => p === "done" || p === "skipped") ? "done" : parts.includes("done") ? "running" : "pending";
  }
  return { ...j, stageProgress: stages };
}

function toBundle(r: Raw): RecipeBundle {
  const rec = r.recipe;
  const evidence = (r.evidence ?? []).map((e: Raw) => ({
    id: e.id,
    type: EVIDENCE_TYPE[e.kind] ?? "observation",
    startS: e.startS ?? undefined,
    endS: e.endS ?? undefined,
    utteranceIds: e.utteranceId ? [e.utteranceId] : [],
    frameIds: e.frameId ? [e.frameId] : [],
    quoteOriginal: e.textOriginal ?? undefined,
    quoteTranslated: e.translationEn ?? undefined,
    observation: e.observation ?? undefined,
    confidenceLabel: e.confidence == null ? undefined : e.confidence >= 0.85 ? "high" : e.confidence >= 0.6 ? "medium" : "low",
  }));
  const utterances = (r.evidence ?? []).filter((e: Raw) => e.kind === "speech" && e.utteranceId).map((e: Raw) => ({
    id: e.utteranceId, startS: e.startS, endS: e.endS, textOriginal: e.textOriginal ?? "", textTranslated: e.translationEn ?? undefined, confidence: e.confidence ?? undefined,
  }));
  const clarifications = (rec.clarifications ?? []).map((c: Raw) => ({
    ...c, targetId: c.target?.id, targetType: c.target?.type === "step" ? "step" : "ingredient",
    options: (c.options ?? []).map((o: Raw) => ({ ...o, quantity: o.quantity ? { ...o.quantity, display: display(o.quantity) } : undefined })),
  }));
  const recipe = {
    ...rec,
    id: rec.recipeId ?? rec.id,
    createdBy: createdBy(rec.createdBy),
    ingredients: (rec.ingredients ?? []).map((i: Raw) => ({ ...i, quantity: { ...i.quantity, display: display(i.quantity) } })),
    steps: (rec.steps ?? []).map((st: Raw) => {
      const cp = (st.visualCheckpoints ?? [])[0];
      return { ...st, checkpoint: cp ? { frameId: cp.frameId, timestampS: cp.tS, caption: cp.description } : undefined };
    }),
    clarifications,
    hasOpenClarifications: clarifications.some((c: Raw) => c.status === "open"),
  };
  return { recipe, evidence, utterances } as RecipeBundle;
}

// the review page sends every clarification and edits in its own shape; the API wants only the
// open ones and {op, targetId, value} edits (docs/API.md 2.11)
const QTY = /^\s*(\d+(?:\.\d+)?)\s*(g|kg|ml|l|tsp|tbsp|cup|piece)\s*$/i;
function toAnswersRequest(req: AnswersRequest, current?: Raw): Raw {
  const open = new Set((current?.clarifications ?? []).filter((c: Raw) => c.status === "open").map((c: Raw) => c.id));
  const answers = req.answers.filter((a) => !current || open.has(a.clarificationId)).map((a: Raw) => {
    const out: Raw = { clarificationId: a.clarificationId, choice: a.choice, optionId: a.optionId ?? null, customQuantity: null, text: a.value ?? null };
    if (a.choice === "custom" && a.customQuantity) {
      const q = a.customQuantity;
      out.customQuantity = q.amount != null && q.unit ? { amount: q.amount, unit: String(q.unit).toLowerCase(), status: "confirmed" } : { status: "unknown" };
    }
    return out;
  });
  const edits: Raw[] = [];
  req.edits.forEach((e: Raw) => {
    if (e.op) { edits.push(e); return; }
    if (e.title !== undefined) { edits.push({ op: "update_title", targetId: null, value: { title: e.title } }); return; }
    if (e.stepId) { edits.push({ op: "update_step", targetId: e.stepId, value: { instructionEn: e.instructionEn } }); return; }
    if (e.ingredientId) {
      const value: Raw = {};
      if (e.name !== undefined) value.name = e.name;
      const m = e.quantity?.display ? QTY.exec(e.quantity.display) : null;
      if (m) value.quantity = { amount: Number(m[1]), unit: (m[2] ?? "").toLowerCase(), status: "confirmed" };
      if (Object.keys(value).length) edits.push({ op: "update_ingredient", targetId: e.ingredientId, value });
    }
  });
  return { expectedVersion: req.expectedVersion, answers, edits, finalize: Boolean(req.finalize) };
}
const lastRecipe = new Map<string, Raw>();
/* eslint-enable @typescript-eslint/no-explicit-any */

export const liveApi = {
  async listJobs(): Promise<{ items: Job[] }> {
    const r = await call<{ items: Raw[] }>("/jobs");
    return { items: r.items.map(toJob) };
  },
  async getJob(id: string): Promise<Job> { return toJob(await call(`/jobs/${encodeURIComponent(id)}`)); },
  async getRecipe(id: string, version?: number): Promise<RecipeBundle> {
    const q = version ? `?version=${version}` : "";
    const raw = await call<Raw>(`/jobs/${encodeURIComponent(id)}/recipe${q}`);
    if (!version) lastRecipe.set(id, raw.recipe);
    return toBundle(raw);
  },
  async getVersions(id: string): Promise<{ items: RecipeVersionSummary[] }> {
    const r = await call<{ items: Raw[] }>(`/jobs/${encodeURIComponent(id)}/recipe/versions`);
    return { items: r.items.map((v) => ({ ...v, createdBy: createdBy(v.createdBy) })) };
  },
  async getMedia(id: string): Promise<MediaUrls & { video: DemoVideoSource }> {
    const m = await call<MediaUrls>(`/jobs/${encodeURIComponent(id)}/media`);
    return { ...m, video: { label: "Your video", src: m.videoUrl, kind: "uploaded", note: "Your uploaded video" } };
  },
  async createAndUpload(input: { file: File; durationS: number; languageHint: string; consent: boolean; onProgress: (p: number) => void }): Promise<Job> {
    if (!input.consent) throw new ApiError({ code: "invalid_request", message: "Consent is required before processing.", retryable: false, status: 400 });
    const created = await call<CreateJobResponse>("/jobs", {
      method: "POST",
      ...json({
        consent: true,
        consentVersion: CONSENT_VERSION,
        filename: input.file.name,
        contentType: input.file.type === "video/quicktime" ? "video/quicktime" : "video/mp4",
        sizeBytes: input.file.size,
        languageHint: input.languageHint === "hi" ? "hi" : "hi-en",
      }),
    });
    await put(created.uploadUrl, input.file, created.uploadHeaders, input.onProgress);
    const job = toJob(await call(`/jobs/${encodeURIComponent(created.job.id)}/start`, { method: "POST" }));
    notifyDemo();
    return job;
  },
  // the worker moves the job; the page's poll only needs a fresh read, then the pages re-query
  async advanceJob(): Promise<Job | null> { notifyDemo(); return null; },
  async retryJob(id: string): Promise<Job> { const j = toJob(await call(`/jobs/${encodeURIComponent(id)}/retry`, { method: "POST" })); notifyDemo(); return j; },
  async cancelJob(id: string): Promise<Job> { const j = toJob(await call(`/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" })); notifyDemo(); return j; },
  async saveAnswers(id: string, req: AnswersRequest) {
    const res = await call<Raw>(`/jobs/${encodeURIComponent(id)}/answers`, { method: "PATCH", ...json(toAnswersRequest(req, lastRecipe.get(id))) });
    lastRecipe.set(id, res.recipe);
    notifyDemo();
    return { bundle: toBundle(res), job: toJob(res.job) };
  },
  async deleteJob(id: string) { await call(`/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }); notifyDemo(); },
  reset() { /* nothing to reset on the real backend */ },
};
