import { motion, useReducedMotion } from "framer-motion";
import { Link } from "react-router-dom";
import { ArrowRight, Play, Sparkles } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { RecipeJobCard } from "../components/RecipeJobCard";
import { useDemoQuery } from "../hooks/useDemoQuery";
import { mockApi } from "../mocks/mockApi";
import { DEMO_NOTICE } from "../mocks/demoData";

export function CookbookPage() {
  const reduce = useReducedMotion();
  const { data } = useDemoQuery(() => mockApi.listJobs(), []);
  const jobs = data?.items ?? [];
  const drafts = jobs.filter((j) => j.status !== "READY");
  const ready = jobs.filter((j) => j.status === "READY");
  return (
    <div>
      <PageHeader
        eyebrow="My cookbook"
        title="Recipes worth keeping."
        description="Turn a real cooking video into a recipe you can trust. Every step keeps its evidence, and every uncertain measurement stays honest until you confirm it."
        actions={
          <div className="flex items-center gap-3">
            <button type="button" data-testid="reset-demo" onClick={() => { mockApi.reset(); window.location.reload(); }} className="inline-flex min-h-11 items-center rounded-full border border-line px-4 text-sm text-ink-muted hover:bg-sage/60">Reset demo</button>
            <Link to="/new" className="inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-terracotta px-5 py-2.5 text-sm font-semibold text-white transition-all duration-200 hover:bg-terracotta/90 hover:shadow-md">
              New recipe <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        }
      >
        <p className="mt-4 inline-flex items-center gap-2 rounded-full bg-sage px-3 py-1.5 text-xs text-forest"><Sparkles className="h-3.5 w-3.5" /> {DEMO_NOTICE}</p>
      </PageHeader>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <div className="space-y-8">
          <section aria-labelledby="recipes-heading">
            <div className="mb-4 flex items-center justify-between gap-4">
              <div>
                <h2 id="recipes-heading" className="font-display text-2xl font-semibold text-ink">Ready recipes</h2>
                <p className="mt-1 text-sm text-ink-muted">Confirmed and ready to cook.</p>
              </div>
              <span className="rounded-full bg-sage px-3 py-1 text-xs font-medium text-forest">{ready.length}</span>
            </div>
            {ready.length === 0 ? <EmptyCard text="No ready recipes yet. Review a draft to confirm it." /> : (
              <div className="grid gap-4 sm:grid-cols-2">{ready.map((job, i) => <RecipeJobCard key={job.id} job={job} index={i} />)}</div>
            )}
          </section>
          <section aria-labelledby="drafts-heading">
            <div className="mb-4 flex items-center justify-between gap-4">
              <div>
                <h2 id="drafts-heading" className="font-display text-2xl font-semibold text-ink">Drafts & processing</h2>
                <p className="mt-1 text-sm text-ink-muted">Uploads that need review or are still being prepared.</p>
              </div>
              <span className="rounded-full bg-sage px-3 py-1 text-xs font-medium text-forest">{drafts.length}</span>
            </div>
            {drafts.length === 0 ? <EmptyCard text="No drafts. Start a new recipe from a cooking video." /> : (
              <div className="grid gap-4 sm:grid-cols-2">{drafts.map((job, i) => <RecipeJobCard key={job.id} job={job} index={i} />)}</div>
            )}
          </section>
        </div>

        <div className="space-y-4">
          <motion.section initial={reduce ? false : { opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, delay: 0.15 }} className="overflow-hidden rounded-[24px] border border-forest/10 bg-forest p-6 text-parchment shadow-card">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-sage/80">The ANDAAZ promise</p>
            <h2 className="mt-3 font-display text-3xl font-semibold leading-tight text-balance">Preserve the voice. <span className="text-[#d8c9a7]">Prove the recipe.</span></h2>
            <p className="mt-4 text-sm leading-7 text-sage/85">When a cook says <span lang="hi" className="font-devanagari text-parchment">"thoda sa ghee"</span>, we don't guess grams. We keep the moment, show the evidence, and ask you to confirm.</p>
            <div className="mt-6 flex items-center gap-3 rounded-2xl bg-white/10 p-4">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-parchment/15"><Play className="h-4 w-4 fill-current" aria-hidden="true" /></div>
              <div><p className="text-sm font-medium">Evidence, not guesswork</p><p className="text-xs text-sage/75">Every claim links back to the video.</p></div>
            </div>
          </motion.section>

          <motion.section initial={reduce ? false : { opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, delay: 0.22 }} className="rounded-[24px] border border-line bg-sage/50 p-6">
            <h2 className="font-display text-xl font-semibold text-forest">How trust works</h2>
            <ul className="mt-4 space-y-3 text-sm leading-6 text-ink-muted">
              <li className="flex gap-3"><span className="mt-0.5 h-2 w-2 shrink-0 rounded-full bg-forest" /><span><span className="font-medium text-ink">Observed</span> ? said by the cook or visible on a label.</span></li>
              <li className="flex gap-3"><span className="mt-0.5 h-2 w-2 shrink-0 rounded-full bg-amber-700" /><span><span className="font-medium text-ink">Estimated</span> ? seen or said loosely; never faked as exact.</span></li>
              <li className="flex gap-3"><span className="mt-0.5 h-2 w-2 shrink-0 rounded-full bg-forest" /><span><span className="font-medium text-ink">Confirmed by you</span> ? a choice you made during review.</span></li>
              <li className="flex gap-3"><span className="mt-0.5 h-2 w-2 shrink-0 rounded-full border border-ink-muted" /><span><span className="font-medium text-ink">Unknown</span> ? unclear, and left honest.</span></li>
            </ul>
          </motion.section>
        </div>
      </div>
    </div>
  );
}

function EmptyCard({ text }: { text: string }) {
  return <div className="rounded-[20px] border border-dashed border-line bg-white/50 p-8 text-sm text-ink-muted">{text}</div>;
}
