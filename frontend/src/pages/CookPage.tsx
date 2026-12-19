import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Pause, Play, RotateCcw, Timer, CheckCircle2, Volume2, X } from "lucide-react";
import { useDemoQuery } from "../hooks/useDemoQuery";
import { mockApi } from "../mocks/mockApi";
import { formatTime } from "../lib/time";
import { StatusLabel } from "../components/StatusLabel";
import { useLocale } from "../app/locale";
import { cn } from "../lib/cn";

export function CookPage() {
  const { id = "" } = useParams();
  const { t } = useLocale();
  const { data: bundle } = useDemoQuery(() => mockApi.getRecipe(id), [id]);
  const { data: media } = useDemoQuery(() => mockApi.getMedia(id), [id]);
  const recipe = bundle?.recipe;
  const [index, setIndex] = useState(() => {
    const raw = localStorage.getItem(`andaaz_cook_${id}`);
    return raw ? Math.max(0, Number(raw) || 0) : 0;
  });
  const [showVideo, setShowVideo] = useState(false);
  const [timerS, setTimerS] = useState<number | null>(null);
  const [timerRunning, setTimerRunning] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);

  const steps = recipe?.steps ?? [];
  const step = steps[index];

  useEffect(() => { localStorage.setItem(`andaaz_cook_${id}`, String(index)); }, [id, index]);
  useEffect(() => { setTimerS(null); setTimerRunning(false); setShowVideo(false); }, [index]);

  useEffect(() => {
    if (!timerRunning || timerS === null) return;
    if (timerS <= 0) { setTimerRunning(false); return; }
    const t = setInterval(() => setTimerS((s) => (s === null ? null : s <= 1 ? 0 : s - 1)), 1000);
    return () => clearInterval(t);
  }, [timerRunning, timerS]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      if (e.key === "ArrowRight") setIndex((i) => Math.min(steps.length - 1, i + 1));
      if (e.key === "ArrowLeft") setIndex((i) => Math.max(0, i - 1));
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [steps.length]);

  function playClip() {
    if (!step?.startS) return;
    setShowVideo(true);
    setTimeout(() => {
      const v = videoRef.current; if (!v) return;
      v.currentTime = Math.max(0, step.startS! - 0.3);
      void v.play().catch(() => {});
    }, 60);
  }

  useEffect(() => {
    const v = videoRef.current;
    if (!v || !step?.endS) return;
    const onTime = () => { if (v.currentTime >= (step.endS! + 0.2)) { v.pause(); } };
    v.addEventListener("timeupdate", onTime);
    return () => v.removeEventListener("timeupdate", onTime);
  }, [step?.endS, showVideo]);

  const progress = steps.length ? ((index + 1) / steps.length) * 100 : 0;

  if (!recipe) return <main className="mx-auto max-w-4xl p-6 text-sm text-ink-muted">{t("Loading cooking modeâ€¦", "à¤•à¥à¤•à¤¿à¤‚à¤— à¤®à¥‹à¤¡ à¤²à¥‹à¤¡ à¤¹à¥‹ à¤°à¤¹à¤¾ à¤¹à¥ˆâ€¦")}</main>;

  return (
    <main className="min-h-screen bg-parchment text-ink">
      <div className="mx-auto max-w-6xl px-4 py-5 sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-line/70 pb-4">
          <div className="flex items-center gap-3">
            <Link to={`/recipes/${id}`} className="inline-flex min-h-10 min-w-10 items-center justify-center rounded-full border border-line bg-white text-forest" aria-label={t("Back to recipe", "à¤°à¥‡à¤¸à¤¿à¤ªà¥€ à¤ªà¤° à¤µà¤¾à¤ªà¤¸")}><ArrowLeft className="h-4 w-4" /></Link>
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-terracotta">{t("Cooking mode", "à¤•à¥à¤•à¤¿à¤‚à¤— à¤®à¥‹à¤¡")}</p>
              <h1 className="font-display text-2xl font-semibold text-ink sm:text-3xl">{recipe.title}</h1>
            </div>
          </div>
          <div className="text-sm text-ink-muted">{t("Step", "à¤šà¤°à¤£")} <span className="font-semibold text-ink">{index + 1}</span> {t("of", "à¤®à¥‡à¤‚ à¤¸à¥‡")} {steps.length}</div>
        </div>

        <div className="mt-4 h-2 overflow-hidden rounded-full bg-sage" aria-label={`Progress ${Math.round(progress)}%`}>
          <div className="h-full rounded-full bg-forest transition-all duration-300" style={{ width: `${progress}%` }} />
        </div>

        <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)]">
          <section className="rounded-[32px] border border-line bg-white/85 p-6 shadow-card sm:p-8">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-sage px-3 py-1 text-xs font-medium text-forest">{t("Step", "à¤šà¤°à¤£")} {index + 1}</span>
              {step?.startS !== undefined && <button type="button" onClick={playClip} className="inline-flex items-center gap-1.5 rounded-full bg-terracotta/10 px-3 py-1 text-xs font-medium text-terracotta hover:bg-terracotta/15"><Play className="h-3.5 w-3.5" />{t("Watch at", "à¤¦à¥‡à¤–à¥‡à¤‚")} {formatTime(step.startS)}</button>}
              {step?.provenance === "visual" && <StatusLabel status="visual" />}
            </div>

            <p className="mt-6 font-display text-3xl font-semibold leading-tight text-ink sm:text-4xl text-balance">
              {step?.instructionEn}
            </p>
            {step?.instructionOriginal && <p lang="hi" className="mt-5 font-devanagari text-xl leading-8 text-ink-muted">{step.instructionOriginal}</p>}

            {step?.ingredientIds?.length ? (
              <div className="mt-8">
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink-muted">{t("Ingredients in this step", "à¤‡à¤¸ à¤šà¤°à¤£ à¤•à¥€ à¤¸à¤¾à¤®à¤—à¥à¤°à¥€")}</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {step.ingredientIds.map((iid) => {
                    const ing = recipe.ingredients.find((i) => i.id === iid);
                    if (!ing) return null;
                    return <span key={iid} className="inline-flex items-center gap-2 rounded-full border border-line bg-parchment px-3 py-1.5 text-sm text-ink"><span className="font-medium">{ing.name}</span><span className="text-ink-muted">{ing.quantity.display}</span></span>;
                  })}
                </div>
              </div>
            ) : null}

            <div className="mt-10 flex flex-wrap items-center gap-3">
              <button type="button" onClick={() => setIndex((i) => Math.max(0, i - 1))} disabled={index === 0} className="inline-flex min-h-12 items-center gap-2 rounded-full border border-line bg-white px-5 text-sm font-medium text-ink disabled:opacity-40"><ArrowLeft className="h-4 w-4" />{t("Previous", "à¤ªà¤¿à¤›à¤²à¤¾")}</button>
              <button type="button" onClick={() => setIndex((i) => Math.min(steps.length - 1, i + 1))} disabled={index >= steps.length - 1} className="inline-flex min-h-12 items-center gap-2 rounded-full bg-forest px-6 text-sm font-semibold text-parchment disabled:opacity-40">{t("Next step", "à¤…à¤—à¤²à¤¾ à¤šà¤°à¤£")}<ArrowRight className="h-4 w-4" /></button>
              {index === steps.length - 1 && <span className="inline-flex items-center gap-2 rounded-full bg-sage px-4 py-2 text-sm font-medium text-forest"><CheckCircle2 className="h-4 w-4" />{t("Final step", "à¤…à¤‚à¤¤à¤¿à¤® à¤šà¤°à¤£")}</span>}
            </div>
            <p className="mt-4 text-xs text-ink-muted">{t("Tip: use â† â†’ keys to move between steps.", "à¤Ÿà¤¿à¤ª: à¤šà¤°à¤£ à¤¬à¤¦à¤²à¤¨à¥‡ à¤•à¥‡ à¤²à¤¿à¤ â† â†’ à¤•à¥à¤‚à¤œà¤¿à¤¯à¤¾à¤ à¤‰à¤ªà¤¯à¥‹à¤— à¤•à¤°à¥‡à¤‚à¥¤")}</p>
          </section>

          <div className="space-y-5">
            <section className="rounded-[28px] border border-line bg-white/80 p-5 shadow-card">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink-muted">{t("Step timer", "à¤šà¤°à¤£ à¤Ÿà¤¾à¤‡à¤®à¤°")}</p>
                  <h2 className="mt-1 font-display text-xl font-semibold text-ink">{t("Cook at your pace", "à¤…à¤ªà¤¨à¥€ à¤—à¤¤à¤¿ à¤¸à¥‡ à¤ªà¤•à¤¾à¤à¤")}</h2>
                </div>
                <Timer className="h-5 w-5 text-forest" />
              </div>
              {step?.statedDurationS ? (
                <div className="mt-4">
                  <div className="font-display text-5xl font-semibold tracking-tight text-forest">{formatTime(timerS ?? step.statedDurationS)}</div>
                  <p className="mt-2 text-sm text-ink-muted">{t("Suggested from the video (about ", "à¤µà¥€à¤¡à¤¿à¤¯à¥‹ à¤¸à¥‡ à¤¸à¥à¤à¤¾à¤¯à¤¾ à¤—à¤¯à¤¾ (à¤²à¤—à¤­à¤— ")}{Math.round(step.statedDurationS / 60)} min{t(").", ")à¥¤")}</p>
                  <div className="mt-4 flex gap-2">
                    <button type="button" onClick={() => { if (timerS === null) setTimerS(step.statedDurationS!); setTimerRunning((r) => !r); }} className="inline-flex min-h-10 items-center gap-2 rounded-full bg-sage px-4 text-sm font-medium text-forest">{timerRunning ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}{timerRunning ? t("Pause", "à¤°à¥‹à¤•à¥‡à¤‚") : t("Start timer", "à¤Ÿà¤¾à¤‡à¤®à¤° à¤¶à¥à¤°à¥‚ à¤•à¤°à¥‡à¤‚")}</button>
                    <button type="button" onClick={() => { setTimerRunning(false); setTimerS(step.statedDurationS!); }} className="inline-flex min-h-10 items-center gap-2 rounded-full border border-line px-4 text-sm text-ink-muted"><RotateCcw className="h-4 w-4" />{t("Reset", "à¤°à¥€à¤¸à¥‡à¤Ÿ")}</button>
                  </div>
                  {timerS === 0 && <p className="mt-3 rounded-xl bg-sage px-3 py-2 text-sm text-forest">{t("Time's up â€” check the visual cue before moving on.", "à¤¸à¤®à¤¯ à¤ªà¥‚à¤°à¤¾ â€” à¤†à¤—à¥‡ à¤¬à¤¢à¤¼à¤¨à¥‡ à¤¸à¥‡ à¤ªà¤¹à¤²à¥‡ à¤¦à¤¿à¤–à¤¾à¤µà¤Ÿ à¤œà¤¾à¤à¤šà¥‡à¤‚à¥¤")}</p>}
                </div>
              ) : (
                <p className="mt-4 text-sm leading-6 text-ink-muted">{t("No timer for this step. Follow the visual cue and the cook's instruction.", "à¤‡à¤¸ à¤šà¤°à¤£ à¤•à¥‡ à¤²à¤¿à¤ à¤Ÿà¤¾à¤‡à¤®à¤° à¤¨à¤¹à¥€à¤‚ à¤¹à¥ˆà¥¤ à¤¦à¤¿à¤–à¤¾à¤µà¤Ÿ à¤”à¤° à¤ªà¤•à¤¾à¤¨à¥‡ à¤µà¤¾à¤²à¥‡ à¤•à¥‡ à¤¨à¤¿à¤°à¥à¤¦à¥‡à¤¶ à¤•à¤¾ à¤ªà¤¾à¤²à¤¨ à¤•à¤°à¥‡à¤‚à¥¤")}</p>
              )}
            </section>

            <section className="rounded-[28px] border border-line bg-sage/35 p-5">
              <div className="flex items-center justify-between gap-3">
                <h2 className="font-display text-xl font-semibold text-ink">{t("Visual cue / source", "à¤¦à¥ƒà¤¶à¥à¤¯ à¤¸à¤‚à¤•à¥‡à¤¤ / à¤¸à¥à¤°à¥‹à¤¤")}</h2>
                {step?.startS !== undefined && <button type="button" onClick={playClip} className="inline-flex min-h-9 items-center gap-1.5 rounded-full bg-white px-3 text-xs font-medium text-forest border border-line"><Volume2 className="h-3.5 w-3.5" />{t("Play moment", "à¤ªà¤² à¤šà¤²à¤¾à¤à¤")}</button>}
              </div>
              {showVideo && media?.video?.src ? (
                <div className="mt-4 overflow-hidden rounded-2xl bg-black">
                  <div className="flex items-center justify-between px-3 py-2 text-xs text-white/80"><span>{t("Original clip (demo)", "à¤®à¥‚à¤² à¤•à¥à¤²à¤¿à¤ª (à¤¡à¥‡à¤®à¥‹)")}</span><button type="button" onClick={() => setShowVideo(false)} className="inline-flex min-h-8 min-w-8 items-center justify-center rounded-full bg-white/10"><X className="h-3.5 w-3.5" /></button></div>
                  <video ref={videoRef} src={media.video.src} controls className="aspect-video w-full" playsInline />
                </div>
              ) : (
                <div className="mt-4 rounded-2xl border border-line bg-white/70 p-5">
                  <StepIllustration index={index} />
                  <p className="mt-3 text-sm leading-6 text-ink-muted">{step?.checkpoint?.caption ?? t("Watch for the texture and color change described in this step.", "à¤‡à¤¸ à¤šà¤°à¤£ à¤®à¥‡à¤‚ à¤¬à¤¤à¤¾à¤ˆ à¤—à¤ˆ à¤¬à¤¨à¤¾à¤µà¤Ÿ à¤”à¤° à¤°à¤‚à¤— à¤•à¤¾ à¤¬à¤¦à¤²à¤¾à¤µ à¤¦à¥‡à¤–à¥‡à¤‚à¥¤")}</p>
                </div>
              )}
            </section>

            <section className="rounded-[24px] border border-line bg-white/70 p-5">
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink-muted">{t("All steps", "à¤¸à¤­à¥€ à¤šà¤°à¤£")}</p>
              <ol className="mt-3 space-y-2">
                {steps.map((s, i) => (
                  <li key={s.id}>
                    <button type="button" onClick={() => setIndex(i)} className={cn("flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-sm transition-colors", i === index ? "bg-sage text-forest" : "hover:bg-parchment text-ink-muted") }>
                      <span className={cn("flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold", i === index ? "bg-forest text-parchment" : i < index ? "bg-forest/15 text-forest" : "bg-line/60 text-ink-muted")}>{i < index ? "âœ“" : i + 1}</span>
                      <span className="line-clamp-1">{s.instructionEn}</span>
                    </button>
                  </li>
                ))}
              </ol>
            </section>
          </div>
        </div>
      </div>
    </main>
  );
}

function StepIllustration({ index }: { index: number }) {
  const palettes = [["#C97843","#F2D9C7"],["#E8A44A","#F7E6C8"],["#D96B52","#F6D9D2"],["#7A9A6A","#DDE8D6"]];
  const [a,b] = palettes[index % palettes.length]!;
  return (
    <svg viewBox="0 0 320 140" className="w-full" role="img" aria-label="Step illustration">
      <rect x="0" y="0" width="320" height="140" rx="20" fill={b} />
      <ellipse cx="160" cy="108" rx="86" ry="14" fill="#000" opacity="0.08" />
      <path d="M95 72 C95 52 120 46 160 46 C200 46 225 52 225 72 L220 102 C218 114 196 124 160 124 C124 124 102 114 100 102 Z" fill="#6B4F3A" />
      <ellipse cx="160" cy="72" rx="56" ry="13" fill={a} />
      <path d="M135 38 C132 28 142 24 139 14" fill="none" stroke="#9A8B7A" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M160 34 C157 24 167 20 164 10" fill="none" stroke="#9A8B7A" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M185 38 C182 28 192 24 189 14" fill="none" stroke="#9A8B7A" strokeWidth="2.4" strokeLinecap="round" />
      <circle cx="252" cy="52" r="22" fill="#fff" opacity="0.55" />
      <path d="M252 42 L252 52 L260 57" fill="none" stroke="#6B4F3A" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}
