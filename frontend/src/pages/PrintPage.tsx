import { Link, useParams } from "react-router-dom";
import { Printer, ArrowLeft } from "lucide-react";
import { useDemoQuery } from "../hooks/useDemoQuery";
import { mockApi } from "../mocks/mockApi";
import { formatTime } from "../lib/time";
import { DEMO_NOTICE } from "../mocks/demoData";
import { useLocale } from "../app/locale";

function labelForStatus(s: string) { return ({ observed: "Observed", estimated: "Estimated", confirmed: "Confirmed by you", unknown: "Unknown" } as Record<string,string>)[s] ?? s; }

export function PrintPage() {
  const { id = "" } = useParams();
  const { t } = useLocale();
  const { data: bundle } = useDemoQuery(() => mockApi.getRecipe(id), [id]);
  const recipe = bundle?.recipe;
  if (!recipe) return <main className="p-8 text-sm text-ink-muted">Loadingâ€¦</main>;

  return (
    <main className="mx-auto max-w-4xl bg-white p-6 text-ink print:p-0 sm:p-10">
      <div className="mb-6 flex items-center justify-between gap-4 border-b border-line pb-4 print:hidden">
        <Link to={`/recipes/${id}`} className="inline-flex items-center gap-2 text-sm text-forest hover:underline"><ArrowLeft className="h-4 w-4" />{t("Back to recipe", "à¤°à¥‡à¤¸à¤¿à¤ªà¥€ à¤ªà¤° à¤µà¤¾à¤ªà¤¸")}</Link>
        <button type="button" onClick={() => window.print()} className="inline-flex min-h-11 items-center gap-2 rounded-full bg-forest px-5 text-sm font-medium text-parchment"><Printer className="h-4 w-4" />{t("Print / Save PDF", "à¤ªà¥à¤°à¤¿à¤‚à¤Ÿ / PDF à¤¸à¥‡à¤µ à¤•à¤°à¥‡à¤‚")}</button>
      </div>

      <header className="border-b border-line pb-6">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-ink-muted">ANDAAZ SE Â· Evidence-backed recipe</p>
        <h1 className="mt-3 font-display text-4xl font-semibold text-forest sm:text-5xl">{recipe.title}</h1>
        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm text-ink-muted">
          <span>{recipe.servings ?? "Servings: not set"}</span>
          <span>Version {recipe.version}</span>
          <span>{recipe.language === "hi-en" ? "Hindi / Hinglish source" : recipe.language ?? ""}</span>
          <span>Generated {new Date(recipe.createdAt).toLocaleDateString()}</span>
        </div>
        <p className="mt-4 max-w-3xl rounded-xl bg-parchment px-4 py-3 text-xs leading-5 text-ink-muted print:bg-transparent print:px-0">{DEMO_NOTICE}</p>
      </header>

      <section className="mt-8">
        <h2 className="font-display text-2xl font-semibold text-ink">Ingredients</h2>
        <ul className="mt-4 grid gap-3 sm:grid-cols-2">
          {recipe.ingredients.map((ing) => (
            <li key={ing.id} className="rounded-xl border border-line px-4 py-3">
              <div className="flex items-start justify-between gap-3">
                <p className="font-medium text-ink">{ing.name}</p>
                <span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-ink-muted">{labelForStatus(ing.quantity.status)}</span>
              </div>
              <p className="mt-1 text-sm text-ink-muted">{ing.quantity.display}</p>
              {ing.notes && <p className="mt-1 text-xs text-ink-muted">{ing.notes}</p>}
            </li>
          ))}
        </ul>
      </section>

      <section className="mt-10">
        <h2 className="font-display text-2xl font-semibold text-ink">Steps</h2>
        <div className="mt-5 space-y-5">
          {recipe.steps.map((step) => (
            <div key={step.id} className="break-inside-avoid border-b border-line/70 pb-5 last:border-0">
              <div className="flex gap-4">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-forest text-sm font-semibold text-white">{step.order}</div>
                <div>
                  <p className="text-[15px] leading-7 text-ink">{step.instructionEn}</p>
                  {step.instructionOriginal && <p lang="hi" className="mt-2 font-devanagari text-sm leading-6 text-ink-muted">{step.instructionOriginal}</p>}
                  <div className="mt-2 flex flex-wrap gap-3 text-xs text-ink-muted">
                    {step.startS !== undefined && <span>Video: {formatTime(step.startS)}{step.endS !== undefined ? `â€“${formatTime(step.endS)}` : ""}</span>}
                    {step.statedDurationS && <span>Approx. {Math.round(step.statedDurationS / 60)} min</span>}
                    {step.provenance === "visual" && <span>Seen, not said</span>}
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="mt-10 break-inside-avoid rounded-2xl border border-line bg-parchment/50 p-5 print:bg-transparent">
        <h2 className="font-display text-xl font-semibold text-ink">Trust notes</h2>
        <ul className="mt-3 space-y-2 text-sm leading-6 text-ink-muted">
          <li><span className="font-medium text-ink">Observed:</span> stated by the cook or visible on a label.</li>
          <li><span className="font-medium text-ink">Estimated:</span> seen or said loosely; kept honest, not converted to a fake exact value.</li>
          <li><span className="font-medium text-ink">Confirmed by you:</span> you reviewed and confirmed this amount.</li>
          <li><span className="font-medium text-ink">Unknown:</span> not clear from the video; left unconfirmed.</li>
        </ul>
      </section>

      <footer className="mt-10 border-t border-line pt-4 text-xs text-ink-muted">
        ANDAAZ SE â€” Every recipe has a story. Â· {recipe.title} Â· v{recipe.version}
      </footer>
    </main>
  );
}
