import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Clock, Eye, Printer, Trash2, AlertTriangle, CheckCircle2, ChefHat, FileJson, FileText, UtensilsCrossed, Flame, Camera } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { StatusLabel } from "../components/StatusLabel";
import { TimeChip } from "../components/TimeChip";
import { formatTime } from "../lib/time";
import { useDemoQuery } from "../hooks/useDemoQuery";
import { mockApi } from "../mocks/mockApi";
import { useLocale } from "../app/locale";
import { DEMO_NOTICE } from "../mocks/demoData";
import { demoStore } from "../mocks/demoStore";
import { IngredientExplodedView } from "../components/ingredients/IngredientExplodedView";
import { resolveIngredientImage } from "../services/ingredientImages";

function download(name: string, content: string, type: string) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a"); a.href = url; a.download = name; a.click();
  URL.revokeObjectURL(url);
}

export function RecipePage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { t } = useLocale();
  const reduce = useReducedMotion();
  const { data: bundle, error } = useDemoQuery(() => mockApi.getRecipe(id), [id]);
  const { data: job } = useDemoQuery(() => mockApi.getJob(id), [id]);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [selectedEvidence, setSelectedEvidence] = useState<string | null>(null);
  const [activeIngredient, setActiveIngredient] = useState<string | null>(null);

  const recipe = bundle?.recipe;
  const evidenceById = useMemo(() => new Map((bundle?.evidence ?? []).map((e) => [e.id, e])), [bundle]);
  const selectedEv = selectedEvidence ? evidenceById.get(selectedEvidence) : null;

  if (error) return <div className="rounded-[24px] border border-terracotta/20 bg-terracotta/5 p-6 text-sm text-terracotta">{error.message} <Link to="/" className="ml-2 underline text-forest">Back</Link></div>;
  if (!bundle || !recipe) return <div className="rounded-[24px] border border-line bg-white p-8 text-sm text-ink-muted">{t("Loading recipe…", "रेसिपी लोड हो रही है…")}</div>;

  const openCount = recipe.clarifications.filter((c) => c.status === "open").length;
  const stepsForIngredient = (ingredientId: string) => recipe.steps.filter((s) => s.ingredientIds.includes(ingredientId));

  function exportJson() {
    download(`${slug(recipe!.title)}-v${recipe!.version}.json`, JSON.stringify({ ...bundle, exportedAt: new Date().toISOString(), notice: DEMO_NOTICE }, null, 2), "application/json");
  }
  function exportMarkdown() {
    const lines: string[] = [];
    lines.push(`# ${recipe!.title}`);
    lines.push("");
    lines.push(`> ${DEMO_NOTICE}`);
    lines.push("");
    lines.push(`Servings: ${recipe!.servings ?? "—"}  `);
    lines.push(`Version: v${recipe!.version}`);
    lines.push("");
    lines.push(`## Ingredients`);
    for (const ing of recipe!.ingredients) {
      lines.push(`- ${ing.name} — ${ing.quantity.display} (${labelForStatus(ing.quantity.status)})`);
    }
    lines.push("");
    lines.push(`## Steps`);
    for (const s of recipe!.steps) {
      const tms = s.startS !== undefined ? ` [${formatTime(s.startS)}]` : "";
      lines.push(`${s.order}. ${s.instructionEn}${tms}`);
      if (s.instructionOriginal) lines.push(`   - Original: ${s.instructionOriginal}`);
    }
    lines.push("");
    lines.push(`## Evidence & notes`);
    for (const ing of recipe!.ingredients.filter(i => i.quantity.status !== "observed")) {
      lines.push(`- ${ing.name}: ${labelForStatus(ing.quantity.status)}${ing.notes ? ` — ${ing.notes}` : ""}`);
    }
    download(`${slug(recipe!.title)}-v${recipe!.version}.md`, lines.join("\n"), "text/markdown");
  }

  return (
    <div data-testid="recipe">
      <PageHeader
        eyebrow={t("Recipe", "रेसिपी")}
        title={recipe.title}
        description={t("An evidence-backed recipe. Uncertain amounts are labeled honestly — never guessed.", "सबूत-आधारित रेसिपी। अनिश्चित मात्रा ईमानदारी से बताई गई है — अंदाज़ा नहीं लगाया गया।")}
        actions={
          <div className="flex flex-wrap gap-2">
            <Link to={`/cook/${id}`} className="inline-flex min-h-11 items-center gap-2 rounded-full bg-forest px-5 text-sm font-semibold text-parchment hover:bg-forest/92"><ChefHat className="h-4 w-4" />{t("Start cooking", "बनाना शुरू करें")}</Link>
            <Link to={`/recipes/${id}/print`} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line bg-white px-5 text-sm font-medium text-forest hover:bg-sage/50"><Printer className="h-4 w-4" />{t("Print", "प्रिंट")}</Link>
          </div>
        }
      >
        <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-full bg-sage px-3 py-1.5 text-forest">v{recipe.version}</span>
          <span className="rounded-full bg-white px-3 py-1.5 text-ink-muted border border-line">{recipe.servings ?? "Servings not set"}</span>
          {job?.status === "READY" ? <span className="inline-flex items-center gap-1 rounded-full bg-sage px-3 py-1.5 text-forest"><CheckCircle2 className="h-3.5 w-3.5" />{t("Confirmed recipe", "पक्की रेसिपी")}</span> : <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-3 py-1.5 text-amber-900 border border-amber-200"><AlertTriangle className="h-3.5 w-3.5" />{openCount} {t("open questions", "खुले सवाल")}</span>}
        </div>
      </PageHeader>

      <div className="mb-6 rounded-2xl border border-line bg-sage/30 px-4 py-3 text-xs text-ink-muted">{DEMO_NOTICE}</div>

      <div className="mb-8 overflow-hidden rounded-[28px] border border-line bg-white shadow-card">
        <div className="grid md:grid-cols-[1.1fr_0.9fr]">
          <div className="aspect-[4/3] md:aspect-auto md:min-h-[320px] bg-sage/20">
            <img src={demoStore.getBundle(id)?.video.poster ?? ""} alt={recipe.title + " (demo hero photo)"} className="h-full w-full object-cover" loading="eager" />
          </div>
          <div className="p-6 sm:p-7 flex flex-col justify-center">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-forest/70">Signature dish</p>
            <h2 className="mt-2 font-display text-3xl font-semibold text-ink text-balance">{recipe.title}</h2>
            <p className="mt-3 text-sm leading-6 text-ink-muted">A warm, homestyle carrot halwa ? grated carrots slow-cooked with milk, ghee, and sugar, finished with cardamom and nuts. The image is a verified Gajar ka Halwa photo (demo reference), not the uploaded video frame.</p>
            <div className="mt-4 flex flex-wrap gap-2 text-xs">
              <span className="rounded-full bg-sage px-3 py-1.5 text-forest">{recipe.ingredients.length} ingredients</span>
              <span className="rounded-full bg-sage px-3 py-1.5 text-forest">{recipe.steps.length} steps</span>
              <span className="rounded-full bg-amber-50 border border-amber-200 px-3 py-1.5 text-amber-900">Uncertain amounts kept honest</span>
            </div>
          </div>
        </div>
      </div>

      {/* Signature exploded ingredient visual */}
      <div className="mb-8">
        <IngredientExplodedView
          title={recipe.title}
          ingredients={recipe.ingredients.map((ing) => ({
            id: ing.id,
            name: ing.name,
            display: ing.quantity.display,
            status: ing.quantity.status,
            notes: ing.notes,
          }))}
          selectedId={activeIngredient}
          onSelect={(id) => setActiveIngredient((prev) => (prev === id ? null : id))}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
        <div className="space-y-6">
          <motion.section initial={reduce ? false : { opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="rounded-[28px] border border-line bg-white/80 p-6 shadow-card">
            <div className="flex items-center justify-between gap-4">
              <h2 className="font-display text-2xl font-semibold text-ink">{t("Ingredients", "सामग्री")}</h2>
              <span className="text-xs text-ink-muted">{recipe.ingredients.length} items</span>
            </div>
            <p className="mt-2 text-sm text-ink-muted">{t("Tap an ingredient to see where it appears in the steps.", "किसी सामग्री पर टैप करें और देखें वह किन चरणों में आती है।")}</p>
            <ul className="mt-5 space-y-3">
              {recipe.ingredients.map((ing) => {
                const img = resolveIngredientImage(ing.name);
                const usedIn = stepsForIngredient(ing.id);
                const active = activeIngredient === ing.id;
                return (
                  <li key={ing.id}>
                    <button type="button" onClick={() => setActiveIngredient(active ? null : ing.id)} className={`w-full text-left rounded-2xl border px-4 py-3 transition-colors ${active ? "border-forest/25 bg-sage/40" : "border-line/70 bg-parchment/40 hover:bg-sage/20"}`}>
                      <div className="flex items-start gap-3">
                        <img src={img.url} alt={img.alt} className="h-14 w-14 rounded-xl object-cover border border-line/60 bg-white shrink-0" loading="lazy" />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <p className="font-medium text-ink">{ing.name}</p>
                              <p className="mt-0.5 text-sm text-ink-muted">{ing.quantity.display}</p>
                            </div>
                            <StatusLabel status={ing.quantity.status} className="shrink-0" />
                          </div>
                          {active && (
                            <div className="mt-3 text-xs text-ink-muted">
                              {ing.notes && <p className="mb-2">{ing.notes}</p>}
                              <p className="font-medium text-ink/80">{t("Used in steps:", "चरणों में:")} {usedIn.length ? usedIn.map((s) => `#${s.order}`).join(", ") : t("not linked to a step", "किसी चरण से जुड़ा नहीं")}</p>
                              <p className="mt-1 text-[11px] text-ink-muted/80">Photo: {img.attribution.author ?? img.attribution.provider} ({img.attribution.provider}, {img.attribution.license})</p>
                            </div>
                          )}
                        </div>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          </motion.section>

          <section className="rounded-[28px] border border-line bg-white/75 p-6 shadow-card">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-terracotta">From the video (demo)</p>
            <h2 className="mt-2 font-display text-2xl font-semibold text-ink">{t("What the system noticed", "सिस्टम ने क्या देखा")}</h2>
            <p className="mt-2 text-sm text-ink-muted">{t("Synthetic demo observations showing the kind of evidence ANDAAZ surfaces.", "सिंथेटिक डेमो अवलोकन — ANDAAZ किस तरह का सबूत दिखाता है, इसका उदाहरण।")}</p>
            <div className="mt-5 grid gap-3 sm:grid-cols-3">
              <div className="rounded-2xl bg-sage/40 p-4">
                <div className="flex items-center gap-2 text-forest"><UtensilsCrossed className="h-4 w-4" /><span className="text-xs font-semibold uppercase tracking-[0.12em]">Utensils</span></div>
                <p className="mt-2 text-sm text-ink">Karahi (heavy pan), steel cup, stirring spoon, grater</p>
              </div>
              <div className="rounded-2xl bg-sage/40 p-4">
                <div className="flex items-center gap-2 text-forest"><Flame className="h-4 w-4" /><span className="text-xs font-semibold uppercase tracking-[0.12em]">Actions</span></div>
                <p className="mt-2 text-sm text-ink">Grate, add, roast, pour, stir, reduce, garnish, serve</p>
              </div>
              <div className="rounded-2xl bg-sage/40 p-4">
                <div className="flex items-center gap-2 text-forest"><Camera className="h-4 w-4" /><span className="text-xs font-semibold uppercase tracking-[0.12em]">Evidence</span></div>
                <p className="mt-2 text-sm text-ink">{bundle.evidence.length} evidence items · {bundle.utterances?.length ?? 0} transcript lines · {bundle.frames?.length ?? 0} key frames</p>
              </div>
            </div>
          </section>

          <section className="rounded-[24px] border border-line bg-white/70 p-5">
            <h2 className="font-display text-xl font-semibold text-ink">{t("Export & actions", "एक्सपोर्ट और एक्शन")}</h2>
            <div className="mt-4 flex flex-wrap gap-3">
              <button type="button" data-testid="export" onClick={exportJson} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line bg-white px-4 text-sm text-forest hover:bg-sage/50"><FileJson className="h-4 w-4" />JSON</button>
              <button type="button" onClick={exportMarkdown} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line bg-white px-4 text-sm text-forest hover:bg-sage/50"><FileText className="h-4 w-4" />Markdown</button>
              <Link to={`/recipes/${id}/print`} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line bg-white px-4 text-sm text-forest hover:bg-sage/50"><Printer className="h-4 w-4" />{t("Print / PDF", "प्रिंट / PDF")}</Link>
              <button type="button" onClick={() => setConfirmDelete(true)} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-terracotta/20 bg-white px-4 text-sm text-terracotta hover:bg-terracotta/5"><Trash2 className="h-4 w-4" />{t("Delete", "हटाएँ")}</button>
            </div>
            {confirmDelete && (
              <div className="mt-4 rounded-2xl border border-terracotta/20 bg-terracotta/5 p-4">
                <p className="text-sm font-medium text-ink">{t("Delete this recipe?", "यह रेसिपी हटाएँ?")}</p>
                <p className="mt-1 text-sm text-ink-muted">{t("This removes the demo recipe from this device.", "इससे यह डेमो रेसिपी इस डिवाइस से हट जाएगी।")}</p>
                <div className="mt-3 flex gap-2">
                  <button type="button" onClick={async () => { await mockApi.deleteJob(id); nav("/"); }} className="min-h-10 rounded-full bg-terracotta px-4 text-sm font-medium text-white">Delete</button>
                  <button type="button" onClick={() => setConfirmDelete(false)} className="min-h-10 rounded-full border border-line px-4 text-sm">Cancel</button>
                </div>
              </div>
            )}
          </section>
        </div>

        <section className="rounded-[28px] border border-line bg-white/80 p-6 shadow-card">
          <div className="flex items-center justify-between gap-4">
            <h2 className="font-display text-2xl font-semibold text-ink">{t("Steps", "विधि")}</h2>
            <span className="text-xs text-ink-muted">{recipe.steps.length} steps</span>
          </div>
          <div className="mt-6 space-y-5">
            {recipe.steps.map((step, idx) => {
              const hasActiveIng = activeIngredient ? step.ingredientIds.includes(activeIngredient) : false;
              return (
              <motion.div key={step.id} initial={reduce ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: idx * 0.04 }} className={`rounded-[24px] border p-5 transition-colors ${hasActiveIng ? "border-forest/30 bg-sage/30" : "border-line/80 bg-parchment/30"}`}>
                <div className="flex gap-4">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-forest font-display text-lg font-semibold text-parchment">{step.order}</div>
                  <div className="min-w-0 flex-1">
                    <p className="text-base leading-7 text-ink">{step.instructionEn}</p>
                    {step.instructionOriginal && <p lang="hi" className="mt-2 font-devanagari text-sm leading-6 text-ink-muted">{step.instructionOriginal}</p>}
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      {step.startS !== undefined && <TimeChip seconds={step.startS} onClick={() => { const ev = step.evidenceIds[0] ?? null; setSelectedEvidence(ev); }} />}
                      {step.endS !== undefined && <span className="text-xs text-ink-muted">to {formatTime(step.endS)}</span>}
                      {step.statedDurationS && <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 text-[11px] text-ink-muted"><Clock className="h-3 w-3" />~{Math.round(step.statedDurationS/60)} min</span>}
                      {step.provenance === "visual" && <StatusLabel status="visual" />}
                    </div>
                    {step.ingredientIds.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {step.ingredientIds.map((iid) => {
                          const ing = recipe.ingredients.find((i) => i.id === iid);
                          if (!ing) return null;
                          return <span key={iid} className={`rounded-full px-2 py-0.5 text-[11px] ${activeIngredient === iid ? "bg-forest text-parchment" : "bg-white border border-line text-ink-muted"}`}>{ing.name}</span>;
                        })}
                      </div>
                    )}
                    {step.evidenceIds.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        {step.evidenceIds.map((eid) => (
                          <button key={eid} type="button" onClick={() => setSelectedEvidence(eid)} className="inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1 text-[11px] font-medium text-forest border border-line hover:bg-sage"><Eye className="h-3 w-3" />Evidence</button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </motion.div>
            );})}
          </div>
          <div className="mt-6 rounded-2xl bg-sage/40 p-4 text-sm text-ink-muted">
            <p className="font-medium text-ink">{t("Need to change something?", "कुछ बदलना है?")}</p>
            <p className="mt-1">{t("Open the review studio to answer questions or edit steps. Changes create a new version.", "सवालों के जवाब देने या चरण बदलने के लिए रिव्यू स्टूडियो खोलें। बदलाव से नया वर्ज़न बनता है।")}</p>
            <Link to={`/review/${id}`} data-testid="edit" className="mt-3 inline-flex items-center gap-1 text-forest font-medium">Go to review studio <ArrowRight className="h-4 w-4" /></Link>
          </div>
        </section>
      </div>

      {selectedEv && (
        <div className="fixed inset-0 z-50 flex justify-end bg-ink/20 backdrop-blur-[2px]" role="dialog" aria-modal="true">
          <button type="button" className="absolute inset-0" aria-label="Close" onClick={() => setSelectedEvidence(null)} />
          <div className="relative h-full w-full max-w-xl overflow-auto border-l border-line bg-parchment p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-4">
              <div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-terracotta">Evidence</p><h2 className="mt-2 font-display text-3xl font-semibold text-ink">{selectedEv.type === "transcript" ? "What was said" : "What was seen"}</h2></div>
              <button type="button" onClick={() => setSelectedEvidence(null)} className="inline-flex min-h-10 min-w-10 items-center justify-center rounded-full border border-line bg-white">✕</button>
            </div>
            <div className="mt-6 space-y-4">
              {selectedEv.startS !== undefined && <div className="text-sm text-ink-muted">Timestamp: <span className="font-mono text-forest">{formatTime(selectedEv.startS)}</span>{selectedEv.endS !== undefined ? ` — ${formatTime(selectedEv.endS)}` : ""}</div>}
              {selectedEv.quoteOriginal && <div className="rounded-2xl border border-line bg-white p-4"><p lang="hi" className="font-devanagari text-base leading-7 text-ink">“{selectedEv.quoteOriginal}”</p>{selectedEv.quoteTranslated && <p className="mt-3 text-sm leading-6 text-ink-muted">{selectedEv.quoteTranslated}</p>}</div>}
              {selectedEv.observation && <div className="rounded-2xl border border-line bg-white p-4"><p className="text-sm leading-6 text-ink">{selectedEv.observation}</p></div>}
              <div className="rounded-2xl bg-sage/50 p-4"><p className="text-xs font-medium uppercase tracking-[0.14em] text-ink-muted">Why this matters</p><p className="mt-2 text-sm leading-6 text-ink">{selectedEv.why ?? "Supports the linked recipe claim."}</p>{selectedEv.confidenceLabel && <p className="mt-3 text-xs text-ink-muted">Confidence: {selectedEv.confidenceLabel}</p>}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function labelForStatus(s: string) { return ({ observed: "Observed", estimated: "Estimated", confirmed: "Confirmed by you", unknown: "Unknown" } as Record<string,string>)[s] ?? s; }
function slug(s: string) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, ""); }
