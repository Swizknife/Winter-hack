import { motion, useReducedMotion } from "framer-motion";
import { Link } from "react-router-dom";
import { ArrowRight, Clock, AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import type { Job } from "../api/types";
import { StatusLabel } from "./StatusLabel";
import { formatTime } from "../lib/time";
import { cn } from "../lib/cn";
import { demoStore } from "../mocks/demoStore";

function statusMeta(status: Job["status"]) {
  switch (status) {
    case "NEEDS_REVIEW": return { label: "Needs review", tone: "needs_review" as const, icon: AlertCircle, cta: "Review recipe" };
    case "READY": return { label: "Ready", tone: "confirmed" as const, icon: CheckCircle2, cta: "Open recipe" };
    case "FAILED": return { label: "Needs attention", tone: "needs_review" as const, icon: AlertCircle, cta: "See details" };
    case "CANCELLED": return { label: "Cancelled", tone: "unknown" as const, icon: AlertCircle, cta: "View" };
    default: return { label: "Processing", tone: "visual" as const, icon: Loader2, cta: "View progress" };
  }
}

export function RecipeJobCard({ job, index = 0 }: { job: Job; index?: number }) {
  const reduce = useReducedMotion();
  const meta = statusMeta(job.status);
  const Icon = meta.icon;
  const to = job.status === "NEEDS_REVIEW" ? `/review/${job.id}` : job.status === "READY" ? `/recipes/${job.id}` : `/jobs/${job.id}`;
  const bundle = demoStore.getBundle(job.id);
  const title = bundle?.recipe.recipe.title ?? "Cooking video";
  const subtitle = job.status === "NEEDS_REVIEW"
    ? "Draft ready. Confirm the uncertain measurements to finish the recipe."
    : job.status === "READY"
      ? "Confirmed recipe with evidence-backed steps."
      : job.status === "FAILED"
        ? "Processing paused. You can retry safely."
        : "We're turning this video into a recipe draft.";

  return (
    <motion.article initial={reduce ? false : { opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, delay: index * 0.06, ease: "easeOut" }} whileHover={reduce ? undefined : { y: -4 }} className="group">
      <Link to={to} className="flex h-full flex-col overflow-hidden rounded-[20px] border border-line/80 bg-white/80 shadow-card transition-shadow duration-200 hover:shadow-[0_8px_30px_rgb(0_0_0/0.07)] focus-visible:outline-none">
        {bundle?.video?.poster ? (
          <div className="aspect-[4/3] overflow-hidden bg-sage/30">
            <img src={bundle.video.poster} alt={title + " (demo photo)"} className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.02]" loading="lazy" />
          </div>
        ) : null}
        <div className="p-5">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-sage text-forest">
              <Icon className={cn("h-5 w-5", !["READY","NEEDS_REVIEW","FAILED","CANCELLED"].includes(job.status) && "animate-spin")} aria-hidden="true" style={reduce ? { animation: "none" } : undefined} />
            </div>
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.14em] text-ink-muted">{job.languageHint === "hi-en" ? "Hindi / Hinglish" : "Recipe"}</p>
              <h3 className="mt-1 font-display text-2xl font-semibold leading-tight text-ink">{title}</h3>
            </div>
          </div>
          <StatusLabel status={meta.tone} />
        </div>
        <p className="mt-4 text-sm leading-6 text-ink-muted">{subtitle}</p>
        <div className="mt-5 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-parchment px-2.5 py-1"><Clock className="h-3.5 w-3.5" aria-hidden="true" />{job.media?.durationS ? formatTime(job.media.durationS) : "?"}</span>
          <span className="rounded-full bg-parchment px-2.5 py-1">v{Math.max(job.currentRecipeVersion, 0)}</span>
          <span className="rounded-full bg-parchment px-2.5 py-1">{new Date(job.createdAt).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</span>
        </div>
        <div className="mt-6 flex items-center justify-between border-t border-line/70 pt-4">
          <span className="text-sm font-medium text-forest">{meta.cta}</span>
          <span className="flex h-9 w-9 items-center justify-center rounded-full bg-sage text-forest transition-transform duration-200 group-hover:translate-x-1"><ArrowRight className="h-4 w-4" aria-hidden="true" /></span>
        </div>
        </div>
      </Link>
    </motion.article>
  );
}
