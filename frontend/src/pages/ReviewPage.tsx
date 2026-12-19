import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { Save, Check, Play, AlertTriangle, Eye, ChevronRight, ShieldCheck } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { StatusLabel } from "../components/StatusLabel";
import { TimeChip } from "../components/TimeChip";
import { useDemoQuery } from "../hooks/useDemoQuery";
import { mockApi } from "../mocks/mockApi";
import { formatTime } from "../lib/time";
import { useLocale } from "../app/locale";
import { cn } from "../lib/cn";
import type { AnswersRequest } from "../api/types";

type AnswerState = { choice: "option" | "custom" | "keep_approximate" | "unknown"; optionId?: string; customAmount?: string; customUnit?: string; note?: string };

export function ReviewPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const { t } = useLocale();
  const { data: bundle, error } = useDemoQuery(() => mockApi.getRecipe(id), [id]);
  const { data: media } = useDemoQuery(() => mockApi.getMedia(id), [id]);
  const recipe = bundle?.recipe;
  const [tab, setTab] = useState<"questions" | "ingredients" | "steps">("questions");
  const [answers, setAnswers] = useState<Record<string, AnswerState>>({});
  const [edits, setEdits] = useState<{ title: string; ingredients: Record<string, { name: string; amount: string; unit: string; display: string; status: string }>; steps: Record<string, { instructionEn: string }> }>({ title: "", ingredients: {}, steps: {} });
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const [saveErr, setSaveErr] = useState<string | null>(null);
  const [selectedEvidence, setSelectedEvidence] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    if (!recipe) return;
    setEdits({
      title: recipe.title,
      ingredients: Object.fromEntries(recipe.ingredients.map((i) => [i.id, { name: i.name, amount: i.quantity.amount?.toString() ?? "", unit: (i.quantity.unit as string) ?? "", display: i.quantity.display, status: i.quantity.status }])),
      steps: Object.fromEntries(recipe.steps.map((s) => [s.id, { instructionEn: s.instructionEn }])),
    });
    const init: Record<string, AnswerState> = {};
    for (const c of recipe.clarifications) {
      const a = c.answer as Record<string, unknown> | undefined;
      if (!a) { init[c.id] = { choice: "keep_approximate" }; continue; }
      if (a.choice === "option" || a.type === "choose_option") init[c.id] = { choice: "option", optionId: a.optionId as string | undefined };
      else if (a.choice === "custom" || a.type === "custom_quantity") { const q = (a.quantity ?? a.customQuantity) as {amount?:number;unit?:string} | undefined; init[c.id] = { choice: "custom", customAmount: q?.amount?.toString(), customUnit: q?.unit as string | undefined }; }
      else if (a.choice === "unknown" || a.type === "keep_unknown") init[c.id] = { choice: "unknown" };
      else init[c.id] = { choice: "keep_approximate" };
    }
    setAnswers(init);
  }, [recipe?.id, recipe?.version]);

  const openQuestions = recipe?.clarifications.filter((c) => c.status === "open") ?? [];
  const evidenceById = useMemo(() => new Map((bundle?.evidence ?? []).map((e) => [e.id, e])), [bundle]);
  const utterances = bundle?.utterances ?? [];

  function seekTo(sec: number) { const v = videoRef.current; if (!v) return; v.currentTime = sec; void v.play().catch(() => undefined); }
  function setAnswer(id: string, patch: Partial<AnswerState>) { setAnswers((p) => ({ ...p, [id]: { ...(p[id] ?? { choice: "keep_approximate" }), ...patch } })); }

  function buildRequest(finalize: boolean): AnswersRequest {
    if (!recipe) throw new Error("No recipe");
    const answersPayload = recipe.clarifications.map((c) => {
      const a = answers[c.id] ?? { choice: "keep_approximate" as const };
      if (a.choice === "option" && a.optionId) return { clarificationId: c.id, choice: "option" as const, optionId: a.optionId };
      if (a.choice === "custom") {
        const amt = a.customAmount ? Number(a.customAmount) : undefined;
        return { clarificationId: c.id, choice: "custom" as const, customQuantity: { amount: Number.isFinite(amt) ? amt : undefined, unit: (a.customUnit || undefined) as never, display: a.customAmount ? `${a.customAmount} ${a.customUnit ?? ""}`.trim() : "custom", status: "confirmed" as const } };
      }
      if (a.choice === "unknown") return { clarificationId: c.id, choice: "unknown" as const };
      return { clarificationId: c.id, choice: "keep_approximate" as const };
    });
    const ingredientEdits = Object.entries(edits.ingredients).map(([ingredientId, e]) => {
      const orig = recipe.ingredients.find((i) => i.id === ingredientId);
      const patch: Record<string, unknown> = {};
      if (orig && e.name !== orig.name) patch.name = e.name;
      const origDisplay = orig?.quantity.display ?? "";
      if (e.display !== origDisplay) patch.quantity = { ...(orig?.quantity ?? {}), display: e.display, status: orig?.quantity.status ?? "estimated" };
      return Object.keys(patch).length > 0 ? { ingredientId, ...patch } : null;
    }).filter(Boolean) as Array<Record<string, unknown>>;
    const stepEdits = Object.entries(edits.steps).map(([stepId, e]) => {
      const orig = recipe.steps.find((s) => s.id === stepId);
      if (!orig || e.instructionEn === orig.instructionEn) return null;
      return { stepId, instructionEn: e.instructionEn };
    }).filter(Boolean) as Array<Record<string, unknown>>;
    const editsPayload = [...ingredientEdits, ...stepEdits];
    if (edits.title !== recipe.title) editsPayload.unshift({ title: edits.title });
    return { expectedVersion: recipe.version, finalize, answers: answersPayload, edits: editsPayload };
  }

  async function handleSave(finalize: boolean) {
    if (!recipe) return;
    setSaving(true); setSaveErr(null); setSaveMsg(null);
    try {
      const req = buildRequest(finalize);
      const res = await mockApi.saveAnswers(id, req);
      setSaveMsg(finalize || res.job.status === "READY" ? t("Saved. Recipe marked ready.", "??? ?? ???? ?????? ????? ???") : t(`Saved as version ${res.bundle.recipe.version}.`, `?????? ${res.bundle.recipe.version} ?? ??? ??? ??? ????`));
      localStorage.removeItem(`andaaz_draft_${id}_${recipe.version}`);
      if (finalize || res.job.status === "READY") setTimeout(() => nav(`/recipes/${id}`), 700);
      else {
        setAnswers({});
        setEdits({ title: res.bundle.recipe.title, ingredients: Object.fromEntries(res.bundle.recipe.ingredients.map((i) => [i.id, { name: i.name, amount: i.quantity.amount?.toString() ?? "", unit: (i.quantity.unit as string) ?? "", display: i.quantity.display, status: i.quantity.status }])), steps: Object.fromEntries(res.bundle.recipe.steps.map((s) => [s.id, { instructionEn: s.instructionEn }])) });
      }
    } catch (e: unknown) {
      const err = e as { code?: string; message?: string };
      if (err?.code === "version_conflict") setSaveErr(t("This recipe changed elsewhere. Reloaded latest version ? please re-apply your changes.", "?? ?????? ???? ?? ??? ??? ?????? ?????? ??? ???? ??? ? ????? ????? ??? ?? ???? ?????"));
      else setSaveErr(err?.message || "Could not save.");
    } finally { setSaving(false); }
  }

  if (error) return <div className="p-6 text-sm text-terracotta">{error.message}</div>;
  if (!bundle || !recipe) return <div className="rounded-[24px] border border-line bg-white p-8 text-sm text-ink-muted">{t("Loading review studio?", "?????? ???????? ??? ?? ??? ???")}</div>;
  const selectedEv = selectedEvidence ? evidenceById.get(selectedEvidence) : null;

  return (
    <div data-testid="review">
      <PageHeader
        eyebrow={t("Review studio", "?????? ????????")}
        title={edits.title || recipe.title}
        description={t("Check the evidence, resolve uncertainty, and make this recipe yours. Nothing becomes an exact measurement unless you confirm it.", "???? ?????, ?????????? ???????, ?? ?? ?????? ?? ???? ?????? ?? ?? ?? ?????? ? ????, ??? ?? ?????? ????? ???? ???? ??????")}
        actions={<div className="flex flex-wrap gap-2"><button type="button" onClick={() => handleSave(false)} disabled={saving} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-line bg-white px-5 text-sm font-medium text-forest hover:bg-sage/50 disabled:opacity-50"><Save className="h-4 w-4" />{t("Save draft", "??????? ??? ????")}</button><button type="button" onClick={() => handleSave(true)} disabled={saving} className="inline-flex min-h-11 items-center gap-2 rounded-full bg-forest px-5 text-sm font-semibold text-parchment hover:bg-forest/92 disabled:opacity-50"><Check className="h-4 w-4" />{t("Confirm & finish", "?????? ???? ?? ???? ????")}</button></div>}
      >
        <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-full bg-sage px-3 py-1.5 text-forest">v{recipe.version}</span>
          <span className="rounded-full bg-white px-3 py-1.5 text-ink-muted border border-line">{openQuestions.length} {t("open questions", "???? ????")}</span>
          <span className="rounded-full bg-white px-3 py-1.5 text-ink-muted border border-line">{recipe.ingredients.length} {t("ingredients", "???????")}</span>
          <span className="rounded-full bg-white px-3 py-1.5 text-ink-muted border border-line">{recipe.steps.length} {t("steps", "???")}</span>
        </div>
      </PageHeader>

      {saveMsg && <div className="mb-4 rounded-2xl border border-forest/20 bg-sage/60 px-4 py-3 text-sm text-forest">{saveMsg}</div>}
      {saveErr && <div className="mb-4 rounded-2xl border border-terracotta/20 bg-terracotta/5 px-4 py-3 text-sm text-terracotta">{saveErr}</div>}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
        <div className="space-y-5">
          <section className="overflow-hidden rounded-[28px] border border-line bg-ink shadow-card">
            <div className="aspect-video bg-black/40">
              {media?.video?.src ? <video ref={videoRef} src={media.video.src} controls preload="metadata" className="h-full w-full object-contain" playsInline /> : <div className="flex h-full items-center justify-center text-sm text-parchment/70">Video unavailable</div>}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/10 px-4 py-3 text-xs text-parchment/80">
              <span className="inline-flex items-center gap-2"><Play className="h-3.5 w-3.5" />{t("Source video (demo)", "????? ?????? (????)")}</span>
              <span>{media?.video?.note ?? t("Demo sample video", "???? ????? ??????")}</span>
            </div>
          </section>

          <section className="rounded-[24px] border border-line bg-white/80 p-5 shadow-card">
            <div><h2 className="font-display text-xl font-semibold text-ink">{t("Transcript", "?????????????")}</h2><p className="mt-1 text-sm text-ink-muted">{t("Original speech preserved. Tap a time to jump.", "??? ????? ???????? ??? ?? ??? ??? ?? ??? ???? ?????? ?? ?????")}</p></div>
            <div className="mt-4 space-y-3 max-h-[340px] overflow-auto pr-1">
              {utterances.map((u) => (
                <button key={u.id} type="button" onClick={() => seekTo(u.startS)} className="flex w-full gap-3 rounded-2xl border border-transparent p-3 text-left hover:border-line hover:bg-sage/30">
                  <span className="mt-0.5 shrink-0 rounded-full bg-sage px-2 py-1 font-mono text-[11px] text-forest">{formatTime(u.startS)}</span>
                  <div><p className="font-devanagari text-sm leading-6 text-ink" lang="hi">{u.textOriginal}</p>{u.textTranslated && <p className="mt-1 text-sm leading-6 text-ink-muted">{u.textTranslated}</p>}</div>
                </button>
              ))}
            </div>
          </section>

          <section className="rounded-[24px] border border-line bg-sage/35 p-5">
            <div className="flex items-center gap-2 text-forest"><ShieldCheck className="h-4 w-4" /><h2 className="font-display text-lg font-semibold">{t("Evidence rule", "???? ?? ????")}</h2></div>
            <p className="mt-2 text-sm leading-6 text-ink-muted">{t("Every uncertain amount stays marked as estimated or unknown until you confirm it. We never convert \"thoda sa\" into grams.", "?? ?? ?? ?????? ? ????, ?? ???????? ?????? ????????/?????? ?????? ?? \"????? ??\" ?? ????? ??? ???? ??????")}</p>
          </section>
        </div>

        <div className="space-y-5">
          <div className="rounded-[24px] border border-line bg-white/80 p-2 shadow-card">
            <div className="flex gap-1 rounded-2xl bg-parchment p-1" role="tablist" aria-label="Review sections">
              {(["questions","ingredients","steps"] as const).map((k) => (
                <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn("min-h-11 flex-1 rounded-xl px-3 text-sm font-medium transition-colors", tab === k ? "bg-white text-forest shadow-sm" : "text-ink-muted hover:text-ink")}>
                  {k === "questions" ? t("Questions", "????") : k === "ingredients" ? t("Ingredients", "???????") : t("Steps", "???")}
                  {k === "questions" && openQuestions.length > 0 && <span className="ml-2 rounded-full bg-terracotta/10 px-2 py-0.5 text-[11px] text-terracotta">{openQuestions.length}</span>}
                </button>
              ))}
            </div>
          </div>

          {tab === "questions" && (
            <section className="space-y-4">
              {recipe.clarifications.length === 0 ? <div className="rounded-[24px] border border-line bg-white p-6 text-sm text-ink-muted">{t("No clarifications needed.", "??? ?????????? ????? ?????")}</div> : recipe.clarifications.map((c) => {
                const a = answers[c.id] ?? { choice: "keep_approximate" as const };
                const ing = recipe.ingredients.find((i) => i.id === c.targetId);
                return (
                  <div key={c.id} className={cn("rounded-[24px] border p-5 shadow-card", c.status === "answered" ? "border-forest/15 bg-sage/20" : "border-terracotta/20 bg-white")}>
                    <div className="flex items-start justify-between gap-3"><div><p className="text-xs font-semibold uppercase tracking-[0.14em] text-ink-muted">{ing?.name ?? "Ingredient"}</p><h3 className="mt-1 font-display text-xl font-semibold text-ink">{c.question}</h3></div>{c.status === "answered" && <StatusLabel status="confirmed" />}</div>
                    {(c.evidenceIds?.length ?? 0) > 0 && <div className="mt-3 flex flex-wrap gap-2">{(c.evidenceIds ?? []).map((eid) => { const ev = evidenceById.get(eid); return <button key={eid} type="button" onClick={() => { setSelectedEvidence(eid); if (ev?.startS !== undefined) seekTo(ev.startS); }} className="inline-flex items-center gap-1.5 rounded-full bg-parchment px-3 py-1.5 text-[11px] font-medium text-forest border border-line hover:bg-sage"><Eye className="h-3 w-3" />Evidence {ev?.startS !== undefined ? formatTime(ev.startS) : ""}</button>; })}</div>}
                    <div className="mt-4 space-y-2">
                      {c.options.map((opt) => (
                        <label key={opt.id} className={cn("flex cursor-pointer items-center gap-3 rounded-2xl border px-4 py-3 text-sm", a.choice === "option" && a.optionId === opt.id ? "border-forest bg-sage/40 text-ink" : "border-line bg-white text-ink-muted hover:bg-parchment")}>
                          <input type="radio" name={c.id} checked={a.choice === "option" && a.optionId === opt.id} onChange={() => setAnswer(c.id, { choice: "option", optionId: opt.id })} className="accent-[#254C3D]" />
                          <span>{opt.label}</span>
                        </label>
                      ))}
                      <label className={cn("block rounded-2xl border px-4 py-3", a.choice === "custom" ? "border-forest bg-sage/40" : "border-line bg-white")}>
                        <div className="flex items-center gap-3 text-sm text-ink-muted"><input type="radio" name={c.id} checked={a.choice === "custom"} onChange={() => setAnswer(c.id, { choice: "custom" })} className="accent-[#254C3D]" /><span>{t("Another amount", "???? ?????? ?????")}</span></div>
                        {a.choice === "custom" && <div className="mt-3 grid grid-cols-2 gap-2"><input value={a.customAmount ?? ""} onChange={(e) => setAnswer(c.id, { customAmount: e.target.value })} placeholder={t("Amount (e.g. 1.5)", "?????? (???? 1.5)")} className="min-h-10 rounded-xl border border-line px-3 text-sm" /><select value={a.customUnit ?? "tbsp"} onChange={(e) => setAnswer(c.id, { customUnit: e.target.value })} className="min-h-10 rounded-xl border border-line px-3 text-sm">{["tsp","tbsp","cup","g","kg","ml","l","piece"].map((u) => <option key={u} value={u}>{u}</option>)}</select><p className="col-span-2 text-xs text-ink-muted">{t("Custom amounts are saved as \"Confirmed by you\".", "????? ?????? \"???? ?????? ??????\" ?? ??? ??? ??? ?????")}</p></div>}
                      </label>
                      {c.allowKeepApproximate && <label className={cn("flex cursor-pointer items-center gap-3 rounded-2xl border px-4 py-3 text-sm", a.choice === "keep_approximate" ? "border-forest bg-sage/40 text-ink" : "border-line bg-white text-ink-muted")}><input type="radio" name={c.id} checked={a.choice === "keep_approximate"} onChange={() => setAnswer(c.id, { choice: "keep_approximate" })} className="accent-[#254C3D]" /><span>{t("Keep approximate (honest default)", "???????? ???? (??????? ????????)")}</span></label>}
                      {c.allowUnknown && <label className={cn("flex cursor-pointer items-center gap-3 rounded-2xl border px-4 py-3 text-sm", a.choice === "unknown" ? "border-forest bg-sage/40 text-ink" : "border-line bg-white text-ink-muted")}><input type="radio" name={c.id} checked={a.choice === "unknown"} onChange={() => setAnswer(c.id, { choice: "unknown" })} className="accent-[#254C3D]" /><span>{t("Leave unknown", "?????? ???? ???")}</span></label>}
                    </div>
                  </div>
                );
              })}
            </section>
          )}

          {tab === "ingredients" && (
            <section className="space-y-3">
              {recipe.ingredients.map((ing) => {
                const e = edits.ingredients[ing.id];
                return (
                  <div key={ing.id} className="rounded-[24px] border border-line bg-white p-5 shadow-card">
                    <input value={e?.name ?? ing.name} onChange={(ev) => setEdits((p) => ({ ...p, ingredients: { ...p.ingredients, [ing.id]: { ...(p.ingredients[ing.id] ?? { name: ing.name, amount: ing.quantity.amount?.toString() ?? "", unit: (ing.quantity.unit as string) ?? "", display: ing.quantity.display, status: ing.quantity.status }), name: ev.target.value } } }))} className="w-full rounded-xl border border-transparent bg-transparent px-0 py-1 font-display text-2xl font-semibold text-ink hover:border-line focus:border-line focus:bg-white focus:px-3" />
                    <div className="mt-2 flex flex-wrap items-center gap-2"><StatusLabel status={ing.quantity.status} />{ing.provenance === "visual" && <StatusLabel status="visual" />}</div>
                    <label className="block mt-4"><span className="text-xs font-medium uppercase tracking-[0.14em] text-ink-muted">{t("Displayed amount", "????? ?? ??????")}</span><input value={e?.display ?? ing.quantity.display} onChange={(ev) => setEdits((p) => ({ ...p, ingredients: { ...p.ingredients, [ing.id]: { ...(p.ingredients[ing.id] ?? { name: ing.name, amount: ing.quantity.amount?.toString() ?? "", unit: (ing.quantity.unit as string) ?? "", display: ing.quantity.display, status: ing.quantity.status }), display: ev.target.value } } }))} className="mt-1.5 min-h-11 w-full rounded-xl border border-line px-3 text-sm" /></label>
                    {ing.notes && <p className="mt-3 text-sm leading-6 text-ink-muted">{ing.notes}</p>}
                  </div>
                );
              })}
            </section>
          )}

          {tab === "steps" && (
            <section className="space-y-3">
              {recipe.steps.map((step) => {
                const e = edits.steps[step.id];
                return (
                  <div key={step.id} className="rounded-[24px] border border-line bg-white p-5 shadow-card">
                    <div className="flex items-start gap-4">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sage font-display text-base font-semibold text-forest">{step.order}</div>
                      <div className="min-w-0 flex-1">
                        <textarea value={e?.instructionEn ?? step.instructionEn} onChange={(ev) => setEdits((p) => ({ ...p, steps: { ...p.steps, [step.id]: { instructionEn: ev.target.value } } }))} rows={3} className="w-full resize-y rounded-xl border border-line bg-parchment/30 px-3 py-2 text-sm leading-6 text-ink" />
                        {step.instructionOriginal && <p lang="hi" className="mt-2 font-devanagari text-sm leading-6 text-ink-muted">{step.instructionOriginal}</p>}
                        <div className="mt-3 flex flex-wrap items-center gap-2">{step.startS !== undefined && <TimeChip seconds={step.startS} onClick={() => seekTo(step.startS!)} />}{step.endS !== undefined && <span className="text-xs text-ink-muted">to {formatTime(step.endS)}</span>}{step.provenance === "visual" && <StatusLabel status="visual" />}</div>
                        {step.evidenceIds.length > 0 && <div className="mt-3 flex flex-wrap gap-2">{step.evidenceIds.map((eid) => <button key={eid} type="button" onClick={() => { setSelectedEvidence(eid); const ev = evidenceById.get(eid); if (ev?.startS !== undefined) seekTo(ev.startS); }} className="inline-flex items-center gap-1.5 rounded-full bg-sage px-2.5 py-1 text-[11px] font-medium text-forest hover:bg-forest hover:text-parchment"><Eye className="h-3 w-3" />Evidence</button>)}</div>}
                      </div>
                    </div>
                  </div>
                );
              })}
            </section>
          )}
        </div>
      </div>

      {selectedEv && (
        <div className="fixed inset-0 z-50 flex justify-end bg-ink/20 backdrop-blur-[2px]" role="dialog" aria-modal="true" aria-label="Evidence">
          <button type="button" className="absolute inset-0" aria-label="Close evidence" onClick={() => setSelectedEvidence(null)} />
          <div className="relative h-full w-full max-w-xl overflow-auto border-l border-line bg-parchment p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-4"><div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink-muted">{t("Evidence", "????")}</p><h2 className="mt-1 font-display text-3xl font-semibold text-ink">{t("Why this is in the recipe", "?? ?????? ??? ????? ??")}</h2></div><button type="button" onClick={() => setSelectedEvidence(null)} className="min-h-10 min-w-10 rounded-full border border-line bg-white text-ink-muted">?</button></div>
            <div className="mt-6 space-y-4">
              <div className="rounded-2xl border border-line bg-white p-4"><p className="text-xs font-medium uppercase tracking-[0.14em] text-ink-muted">{t("Type", "??????")}</p><p className="mt-2 text-sm text-ink capitalize">{selectedEv.type}</p>{selectedEv.startS !== undefined && <button type="button" onClick={() => seekTo(selectedEv.startS!)} className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-forest">Jump to {formatTime(selectedEv.startS)} <ChevronRight className="h-4 w-4" /></button>}</div>
              {(selectedEv.quoteOriginal || selectedEv.quoteTranslated) && <div className="rounded-2xl border border-line bg-white p-4"><p className="text-xs font-medium uppercase tracking-[0.14em] text-ink-muted">{t("Transcript quote", "????????????? ??????")}</p>{selectedEv.quoteOriginal && <p lang="hi" className="mt-2 font-devanagari text-base leading-7 text-ink">?{selectedEv.quoteOriginal}?</p>}{selectedEv.quoteTranslated && <p className="mt-2 text-sm leading-7 text-ink-muted">{selectedEv.quoteTranslated}</p>}</div>}
              <div className="rounded-2xl border border-line bg-white p-4"><p className="text-xs font-medium uppercase tracking-[0.14em] text-ink-muted">{t("What was seen/heard", "???? ????/???? ???")}</p><p className="mt-2 text-sm leading-7 text-ink">{selectedEv.observation || selectedEv.quoteTranslated || selectedEv.quoteOriginal || "Evidence captured from the source video."}</p></div>
              {selectedEv.why && <div className="rounded-2xl border border-terracotta/15 bg-terracotta/5 p-4"><div className="flex items-center gap-2 text-terracotta"><AlertTriangle className="h-4 w-4" /><p className="text-xs font-medium uppercase tracking-[0.14em]">{t("Why this matters", "?? ????? ????? ???? ??")}</p></div><p className="mt-2 text-sm leading-7 text-ink">{selectedEv.why}</p></div>}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
