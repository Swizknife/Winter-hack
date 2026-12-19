import { useEffect, useMemo } from "react";
import { useNavigate, useParams, Link } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { AlertTriangle, CheckCircle2, Clock, Loader2, XCircle, RotateCcw, Ban } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { useDemoQuery } from "../hooks/useDemoQuery";
import { mockApi } from "../mocks/mockApi";
import { STAGE_ORDER, STAGE_LABELS } from "../mocks/demoData";
import type { StageState } from "../api/types";
import { cn } from "../lib/cn";

function iconFor(state: StageState | undefined) {
  if (state === "done") return CheckCircle2;
  if (state === "running") return Loader2;
  if (state === "failed") return XCircle;
  return Clock;
}

export function JobPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const reduce = useReducedMotion();
  const { data: job, error } = useDemoQuery(() => mockApi.getJob(id), [id]);

  useEffect(() => {
    if (!job) return;
    if (job.status === "NEEDS_REVIEW") { nav(`/review/${job.id}`, { replace: true }); return; }
    if (job.status === "READY") { nav(`/recipes/${job.id}`, { replace: true }); return; }
    if (["FAILED","CANCELLED"].includes(job.status)) return;
    const t = setInterval(() => { void mockApi.advanceJob(job.id); }, 1600);
    return () => clearInterval(t);
  }, [job, nav]);

  const stages = useMemo(() => STAGE_ORDER.map((name) => ({
    name,
    ...STAGE_LABELS[name],
    state: (job?.stageProgress?.[name] ?? "pending") as StageState,
  })), [job]);

  if (error || (!job && !error)) {
    return (
      <div>
        <PageHeader eyebrow="Processing" title="Recipe processing" description="We couldn't load this job." />
        <div className="rounded-[24px] border border-line bg-white p-6 text-sm text-ink-muted">
          {error ? error.message : "Loading..."}
          <div className="mt-4"><Link to="/" className="text-forest underline">Back to cookbook</Link></div>
        </div>
      </div>
    );
  }
  if (!job) return null;

  const active = !["NEEDS_REVIEW","READY","FAILED","CANCELLED"].includes(job.status);
  const failed = job.status === "FAILED";

  return (
    <div>
      <PageHeader
        eyebrow="Processing"
        title={failed ? "Processing needs attention." : active ? "Turning your video into a recipe draft." : "Processing update"}
        description={failed
          ? "Something went wrong during the demo processing run. You can retry safely — no measurements will be guessed."
          : "This timeline shows real stages. We never show fake percentages for recipe understanding."}
        actions={<span className="rounded-full bg-sage px-3 py-1.5 text-xs font-medium text-forest">Job {job.id.slice(0, 12)}</span>}
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <section className="rounded-[28px] border border-line bg-white/80 p-6 shadow-card sm:p-7">
          <div className="flex items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-2xl font-semibold text-ink">Pipeline status</h2>
              <p className="mt-1 text-sm text-ink-muted">Listening, watching, and assembling evidence-backed steps.</p>
            </div>
            <div className={cn("inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium",
              failed ? "bg-terracotta/10 text-terracotta" : active ? "bg-sage text-forest" : "bg-sage text-forest")}>
              {failed ? <AlertTriangle className="h-3.5 w-3.5" /> : active ? <Loader2 className={cn("h-3.5 w-3.5", !reduce && "animate-spin")} /> : <CheckCircle2 className="h-3.5 w-3.5" />}
              <span data-testid="progress" aria-live="polite">{job.status.replace(/_/g, " ")}</span>
            </div>
          </div>

          <div className="mt-8 space-y-0">
            {stages.map((s, idx) => {
              const Icon = iconFor(s.state);
              const running = s.state === "running";
              const done = s.state === "done";
              const failedStage = s.state === "failed";
              return (
                <motion.div key={s.name} initial={reduce ? false : { opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: idx * 0.03 }} className="relative flex gap-4 pb-7 last:pb-0">
                  {idx < stages.length - 1 && <span className={cn("absolute left-[17px] top-9 h-[calc(100%-18px)] w-px", done ? "bg-forest/30" : "bg-line")} aria-hidden="true" />}
                  <div className={cn("relative z-10 flex h-9 w-9 shrink-0 items-center justify-center rounded-full border",
                    done ? "border-forest/20 bg-forest text-parchment" : running ? "border-forest/20 bg-sage text-forest" : failedStage ? "border-terracotta/30 bg-terracotta/10 text-terracotta" : "border-line bg-white text-ink-muted")}>
                    <Icon className={cn("h-4 w-4", running && !reduce && "animate-spin")} />
                  </div>
                  <div className="pt-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className={cn("text-sm font-medium", done || running ? "text-ink" : "text-ink-muted")}>{s.label}</p>
                      <span className="text-[11px] uppercase tracking-[0.14em] text-ink-muted">{s.state}</span>
                    </div>
                    <p className="mt-1 text-sm leading-6 text-ink-muted">{s.detail}</p>
                  </div>
                </motion.div>
              );
            })}
          </div>

          {failed && (
            <div className="mt-8 rounded-2xl border border-terracotta/20 bg-terracotta/5 p-4">
              <p className="text-sm font-medium text-terracotta">Processing failed (demo)</p>
              <p className="mt-1 text-sm text-ink-muted">{job.error?.message ?? "An error occurred."}</p>
              <div className="mt-4 flex flex-wrap gap-3">
                <button type="button" onClick={() => void mockApi.retryJob(job.id)} className="inline-flex min-h-11 items-center gap-2 rounded-full bg-forest px-5 text-sm font-medium text-parchment"><RotateCcw className="h-4 w-4" />Retry</button>
                <Link to="/" className="inline-flex min-h-11 items-center rounded-full border border-line px-5 text-sm text-ink-muted">Back to cookbook</Link>
              </div>
            </div>
          )}

          {active && (
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <button type="button" onClick={() => void mockApi.cancelJob(job.id)} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line px-5 text-sm text-ink-muted hover:bg-sage/50"><Ban className="h-4 w-4" />Cancel</button>
              <p className="text-xs text-ink-muted">Demo simulation advances automatically every moment.</p>
            </div>
          )}
        </section>

        <div className="space-y-4">
          <section className="rounded-[24px] border border-line bg-sage/40 p-6">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-forest">What's happening</p>
            <ul className="mt-4 space-y-4 text-sm leading-6 text-ink-muted">
              <li><span className="font-medium text-ink">We listen.</span> Hindi/Hinglish speech becomes timestamped transcript.</li>
              <li><span className="font-medium text-ink">We watch.</span> Frames capture actions, ingredients, and visual cues.</li>
              <li><span className="font-medium text-ink">We stay honest.</span> Unclear amounts become questions — never fake precision.</li>
            </ul>
          </section>
          <section className="rounded-[24px] border border-line bg-white/70 p-6">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink-muted">After processing</p>
            <p className="mt-3 font-display text-2xl font-semibold text-ink">You review before it becomes "the recipe".</p>
            <p className="mt-3 text-sm leading-6 text-ink-muted">You'll confirm uncertain spoonfuls, check evidence, and save a new version. Original words stay preserved.</p>
          </section>
        </div>
      </div>
    </div>
  );
}
