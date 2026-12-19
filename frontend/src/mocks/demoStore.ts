import type { DemoJobBundle, DemoVideoSource } from "./demoData";
import type { AnswersRequest } from "../api/types";
import { DEMO_JOBS, STAGE_ORDER } from "./demoData";
import type { Job, JobStatus, RecipeBundle, RecipeVersionSummary, MediaUrls, StageState, Ingredient } from "../api/types";

const KEY = "andaaz_demo_v1";
// (reserved) IndexedDB name for uploaded video blobs; refresh falls back to sample video.

type Db = { jobs: Record<string, DemoJobBundle> };

function clone<T>(v: T): T { return structuredClone(v); }

function seed(): Db {
  const jobs: Record<string, DemoJobBundle> = {};
  for (const b of DEMO_JOBS) jobs[b.job.id] = clone(b);
  return { jobs };
}

function load(): Db {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) { const s = seed(); save(s); return s; }
    const parsed = JSON.parse(raw) as Db;
    if (!parsed.jobs || Object.keys(parsed.jobs).length === 0) { const s = seed(); save(s); return s; }
    return parsed;
  } catch { const s = seed(); save(s); return s; }
}

function save(db: Db) { localStorage.setItem(KEY, JSON.stringify(db)); }

function uid(prefix: string) { return `${prefix}_${Math.random().toString(36).slice(2, 8)}${Date.now().toString(36).slice(-4)}`; }

function nowIso() { return new Date().toISOString(); }

function stageProgressForStatus(status: JobStatus): Partial<Record<string, StageState>> {
  const order = STAGE_ORDER;
  const doneAll = { normalize:"done",transcribe:"done",frames:"done",speech_normalize:"done",vision:"done",align:"done",synthesize:"done",validate:"done" } as Record<string,StageState>;
  if (status === "READY" || status === "NEEDS_REVIEW") return doneAll;
  if (status === "FAILED") return { normalize:"done",transcribe:"done",frames:"failed",speech_normalize:"pending",vision:"pending",align:"pending",synthesize:"pending",validate:"pending" };
  if (status === "CANCELLED") return { normalize:"done",transcribe:"done",frames:"pending",speech_normalize:"pending",vision:"pending",align:"pending",synthesize:"pending",validate:"pending" };
  if (status === "QUEUED" || status === "UPLOADED" || status === "CREATED") return { normalize:"pending",transcribe:"pending",frames:"pending",speech_normalize:"pending",vision:"pending",align:"pending",synthesize:"pending",validate:"pending" };
  const map: Record<string, number> = { TRANSCRIBING: 1, EXTRACTING: 2, ANALYZING: 5, VALIDATING: 7 };
  const idx = map[status] ?? 0;
  const p: Record<string,StageState> = {};
  order.forEach((s,i)=>{ if(i < idx) p[s] = "done"; else if(i===idx) p[s] = "running"; else p[s] = "pending"; });
  if (status === "TRANSCRIBING") { p.normalize = "done"; p.transcribe = "running"; }
  if (status === "EXTRACTING") { p.normalize="done"; p.transcribe="done"; p.frames="running"; }
  if (status === "ANALYZING") { p.normalize="done"; p.transcribe="done"; p.frames="done"; p.speech_normalize="done"; p.vision="running"; p.align="pending"; p.synthesize="pending"; }
  if (status === "VALIDATING") { p.normalize="done"; p.transcribe="done"; p.frames="done"; p.speech_normalize="done"; p.vision="done"; p.align="done"; p.synthesize="done"; p.validate="running"; }
  return p;
}

const statusSequence: JobStatus[] = ["QUEUED","TRANSCRIBING","EXTRACTING","ANALYZING","VALIDATING","NEEDS_REVIEW"];

export const demoStore = {
  listJobs(): Job[] {
    const db = load();
    return Object.values(db.jobs).map((b)=>b.job).sort((a,b)=> +new Date(b.updatedAt) - +new Date(a.updatedAt));
  },
  getBundle(jobId: string): DemoJobBundle | null {
    const db = load();
    return db.jobs[jobId] ? clone(db.jobs[jobId]) : null;
  },
  getJob(jobId: string): Job | null { return this.getBundle(jobId)?.job ?? null; },
  getRecipe(jobId: string, version?: number): RecipeBundle | null {
    const b = this.getBundle(jobId); if (!b) return null;
    if (version && version !== b.recipe.recipe.version) {
      // only current version stored fully in this demo; versions list is metadata
      return clone(b.recipe);
    }
    return clone(b.recipe);
  },
  getVersions(jobId: string): RecipeVersionSummary[] { return this.getBundle(jobId)?.versions ?? []; },
  getMedia(jobId: string): (MediaUrls & { video: DemoVideoSource }) | null {
    const b = this.getBundle(jobId); if (!b) return null;
    return { ...clone(b.media), video: clone(b.video) };
  },
  createJob(input: { filename: string; durationS: number; sizeBytes: number; languageHint: string; videoObjectUrl?: string }): DemoJobBundle {
    const db = load();
    const id = uid("job");
    const recipeId = uid("recipe");
    const createdAt = nowIso();
    const video: DemoVideoSource = input.videoObjectUrl
      ? { label: input.filename, src: input.videoObjectUrl, kind: "uploaded", note: "Uploaded locally for this demo. Processing is simulated; the generated draft uses demo evidence." }
      : { label: input.filename, src: "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4", kind: "sample", note: "Sample video used for demo playback." };
    // base draft on gajar template but personalized
    const base = clone(DEMO_JOBS[0]!);
    const bundle: DemoJobBundle = {
      job: { id, status: "UPLOADED", createdAt, updatedAt: createdAt, attempts: 1, currentRecipeVersion: 0, languageHint: input.languageHint as Job["languageHint"], media: { durationS: input.durationS, videoCodec: "h264", audioCodec: "aac" }, stageProgress: stageProgressForStatus("UPLOADED") },
      recipe: { ...base.recipe, recipe: { ...base.recipe.recipe, id: recipeId, jobId: id, version: 0, title: friendlyTitle(input.filename), createdAt, hasOpenClarifications: true } },
      versions: [],
      media: { videoUrl: video.src, frameUrls: {}, expiresAt: "2099-01-01T00:00:00Z" },
      video,
    };
    db.jobs[id] = bundle; save(db); return clone(bundle);
  },
  startJob(jobId: string): Job | null {
    const db = load(); const b = db.jobs[jobId]; if (!b) return null;
    if (b.job.status === "CREATED" || b.job.status === "UPLOADED") {
      b.job.status = "QUEUED"; b.job.updatedAt = nowIso(); b.job.stageProgress = stageProgressForStatus("QUEUED");
      save(db);
    }
    return clone(b.job);
  },
  advanceJob(jobId: string): Job | null {
    const db = load(); const b = db.jobs[jobId]; if (!b) return null;
    const s = b.job.status;
    const idx = statusSequence.indexOf(s);
    if (idx === -1 || s === "NEEDS_REVIEW" || s === "READY" || s === "FAILED" || s === "CANCELLED") return clone(b.job);
    const next = statusSequence[Math.min(idx + 1, statusSequence.length - 1)]!;
    b.job.status = next;
    b.job.updatedAt = nowIso();
    b.job.stageProgress = stageProgressForStatus(next);
    if (next === "NEEDS_REVIEW") {
      b.job.currentRecipeVersion = 1;
      b.recipe.recipe.version = 1;
      b.recipe.recipe.createdAt = nowIso();
      b.recipe.recipe.hasOpenClarifications = b.recipe.recipe.clarifications.some((c)=>c.status === "open");
      b.versions = [{ version: 1, createdAt: b.recipe.recipe.createdAt, createdBy: "system", changeSummary: "Initial draft generated from video evidence." }];
    }
    save(db); return clone(b.job);
  },
  failJob(jobId: string): Job | null {
    const db = load(); const b = db.jobs[jobId]; if (!b) return null;
    b.job.status = "FAILED"; b.job.updatedAt = nowIso();
    b.job.error = { code: "processing_failed", message: "Demo failure: processing hit a problem while analyzing frames.", retryable: true };
    b.job.stageProgress = stageProgressForStatus("FAILED");
    save(db); return clone(b.job);
  },
  retryJob(jobId: string): Job | null {
    const db = load(); const b = db.jobs[jobId]; if (!b) return null;
    b.job.status = "QUEUED"; b.job.updatedAt = nowIso(); b.job.error = null; b.job.attempts += 1;
    b.job.stageProgress = stageProgressForStatus("QUEUED");
    save(db); return clone(b.job);
  },
  cancelJob(jobId: string): Job | null {
    const db = load(); const b = db.jobs[jobId]; if (!b) return null;
    b.job.status = "CANCELLED"; b.job.updatedAt = nowIso(); b.job.stageProgress = stageProgressForStatus("CANCELLED");
    save(db); return clone(b.job);
  },
  saveAnswers(jobId: string, req: AnswersRequest): { bundle: RecipeBundle; job: Job } | null {
    const db = load(); const b = db.jobs[jobId]; if (!b) return null;
    if (req.expectedVersion !== b.recipe.recipe.version) {
      const err = new Error("version_conflict"); (err as Error & {code:string;details:unknown}).code = "version_conflict"; (err as Error & {code:string;details:unknown}).details = { currentVersion: b.recipe.recipe.version }; throw err;
    }
    const recipe = clone(b.recipe.recipe);
    // apply answers
    for (const ans of req.answers) {
      const c = recipe.clarifications.find((x)=>x.id === ans.clarificationId);
      if (!c) continue;
      c.status = "answered"; (c as unknown as {answer:unknown}).answer = ans;
      const ing = recipe.ingredients.find((i)=>i.id === c.targetId);
      if (ing) {
        if (ans.choice === "option") {
          const opt = c.options.find((o)=>o.id === ans.optionId);
          if (opt?.quantity) ing.quantity = { ...opt.quantity, status: "confirmed", clarificationId: c.id };
        } else if (ans.choice === "custom" && ans.customQuantity) {
          ing.quantity = { ...ans.customQuantity, status: "confirmed", clarificationId: c.id };
        } else if (ans.choice === "keep_approximate") {
          ing.quantity = { ...ing.quantity, status: "estimated", clarificationId: c.id, display: ing.quantity.display.replace(/\s*\(.*unconfirmed.*\)/i, " (kept approximate)") };
        } else if (ans.choice === "unknown") {
          ing.quantity = { status: "unknown", display: "amount not confirmed", clarificationId: c.id };
        } else if (ans.choice === "confirm") {
          // identity confirmed; no quantity change
        }
      }
    }
    // apply edits (minimal but real)
    for (const edit of req.edits) {
      const op = (edit as {op?:string}).op;
      if (op === "update_ingredient") {
        const ing = recipe.ingredients.find((i)=>i.id === (edit as {targetId?:string}).targetId);
        const val = (edit as {value?:Record<string,unknown>}).value ?? {};
        if (ing) {
          if (typeof val.name === "string") ing.name = val.name;
          if (val.quantity && typeof val.quantity === "object") ing.quantity = { ...ing.quantity, ...(val.quantity as object) } as typeof ing.quantity;
        }
      } else if (op === "update_step") {
        const step = recipe.steps.find((s)=>s.id === (edit as {targetId?:string}).targetId);
        const val = (edit as {value?:Record<string,unknown>}).value ?? {};
        if (step) {
          if (typeof val.instructionEn === "string") step.instructionEn = val.instructionEn;
          if (typeof val.instructionOriginal === "string") step.instructionOriginal = val.instructionOriginal;
        }
      } else if (op === "remove_ingredient") {
        recipe.ingredients = recipe.ingredients.filter((i)=>i.id !== (edit as {targetId?:string}).targetId);
      } else if (op === "remove_step") {
        recipe.steps = recipe.steps.filter((s)=>s.id !== (edit as {targetId?:string}).targetId).map((s,i)=>({ ...s, order: i+1 }));
      } else if (op === "add_ingredient") {
        const val = (edit as {value?:Record<string,unknown>}).value ?? {};
        recipe.ingredients.push({ id: uid("i"), name: String(val.name ?? "New ingredient"), quantity: (val.quantity as Ingredient["quantity"] | undefined) ?? { status: "unknown", display: "amount not confirmed" }, provenance: "user" });
      } else if (op === "update_title") {
        const val = (edit as {value?:Record<string,unknown>}).value ?? {};
        if (typeof val.title === "string") recipe.title = val.title;
      }
    }
    const nextVersion = recipe.version + 1;
    recipe.version = nextVersion;
    recipe.createdAt = nowIso();
    recipe.createdBy = "user";
    recipe.changeSummary = summarizeChanges(req);
    recipe.hasOpenClarifications = recipe.clarifications.some((c)=>c.status === "open");
    b.recipe.recipe = recipe;
    b.versions.push({ version: nextVersion, createdAt: recipe.createdAt, createdBy: "user", changeSummary: recipe.changeSummary });
    b.job.currentRecipeVersion = nextVersion;
    b.job.updatedAt = nowIso();
    if (req.finalize || !recipe.hasOpenClarifications) b.job.status = "READY";
    else b.job.status = "NEEDS_REVIEW";
    b.job.stageProgress = stageProgressForStatus(b.job.status);
    save(db);
    return { bundle: clone(b.recipe), job: clone(b.job) };
  },
  deleteJob(jobId: string) {
    const db = load(); delete db.jobs[jobId]; save(db);
  },
  resetDemo() { localStorage.removeItem(KEY); },
};

function summarizeChanges(req: AnswersRequest): string {
  const parts: string[] = [];
  if (req.answers.length) parts.push(`${req.answers.length} clarification${req.answers.length === 1 ? "" : "s"} answered`);
  if (req.edits.length) parts.push(`${req.edits.length} edit${req.edits.length === 1 ? "" : "s"}`);
  if (req.finalize) parts.push("marked ready");
  return parts.join(", ") || "Updated recipe";
}

function friendlyTitle(filename: string): string {
  const base = filename.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ").trim();
  if (!base) return "New recipe draft";
  return base.split(" ").filter(Boolean).slice(0, 6).map((w)=>w[0] ? w[0].toUpperCase()+w.slice(1) : w).join(" ");
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
