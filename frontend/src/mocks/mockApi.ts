import { demoStore } from "./demoStore";
import type { AnswersRequest } from "../api/types";
import type { Job, RecipeBundle, RecipeVersionSummary, MediaUrls } from "../api/types";
import type { DemoVideoSource } from "./demoData";

const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms));
const listeners = new Set<() => void>();
function emit() { listeners.forEach((l) => l()); }
/** Tell every page to re-query (used by liveApi after the backend changes). */
export function notifyDemo() { emit(); }
export function subscribeDemo(listener: () => void) { listeners.add(listener); return () => listeners.delete(listener); }

export const mockApi = {
  async listJobs(): Promise<{ items: Job[] }> { await delay(200); return { items: demoStore.listJobs() }; },
  async getJob(id: string): Promise<Job> { await delay(150); const j = demoStore.getJob(id); if (!j) throw notFound(); return j; },
  async getRecipe(id: string, version?: number): Promise<RecipeBundle> { await delay(150); const r = demoStore.getRecipe(id, version); if (!r) throw notFound(); return r; },
  async getVersions(id: string): Promise<{ items: RecipeVersionSummary[] }> { await delay(100); return { items: demoStore.getVersions(id) }; },
  async getMedia(id: string): Promise<MediaUrls & { video: DemoVideoSource }> { await delay(100); const m = demoStore.getMedia(id); if (!m) throw notFound(); return m; },
  async createAndUpload(input: { file: File; durationS: number; languageHint: string; consent: boolean; onProgress: (p:number)=>void }): Promise<Job> {
    if (!input.consent) throw err("invalid_request", "Consent is required before processing.");
    // simulate upload
    for (let p = 0; p <= 100; p += 10) { await delay(120); input.onProgress(p); }
    const url = URL.createObjectURL(input.file);
    const bundle = demoStore.createJob({ filename: input.file.name, durationS: input.durationS, sizeBytes: input.file.size, languageHint: input.languageHint, videoObjectUrl: url });
    emit();
    await delay(300);
    demoStore.startJob(bundle.job.id);
    emit();
    return demoStore.getJob(bundle.job.id)!;
  },
  async advanceJob(id: string): Promise<Job | null> { await delay(100); const j = demoStore.advanceJob(id); emit(); return j; },
  async retryJob(id: string): Promise<Job> { await delay(200); const j = demoStore.retryJob(id); if (!j) throw notFound(); emit(); return j; },
  async cancelJob(id: string): Promise<Job> { await delay(200); const j = demoStore.cancelJob(id); if (!j) throw notFound(); emit(); return j; },
  async saveAnswers(id: string, req: AnswersRequest) { await delay(350); const res = demoStore.saveAnswers(id, req); if (!res) throw notFound(); emit(); return res; },
  async deleteJob(id: string) { await delay(200); demoStore.deleteJob(id); emit(); },
  reset() { demoStore.resetDemo(); emit(); },
};

function notFound() { return err("not_found", "This recipe doesn't exist or isn't yours."); }
function err(code: string, message: string) { const e = new Error(message) as Error & { code: string; retryable: boolean; status: number }; e.code = code; e.retryable = false; e.status = code === "not_found" ? 404 : 400; return e; }
