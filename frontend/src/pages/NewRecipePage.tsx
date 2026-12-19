import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { Upload, FileVideo2, X, ShieldCheck, Clock, Languages, AlertTriangle, ArrowRight } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { mockApi } from "../mocks/mockApi";
import { formatBytes } from "../mocks/demoStore";
import { useLocale } from "../app/locale";

const MAX_MB = Number(import.meta.env.VITE_MAX_UPLOAD_MB || 100);
const MIN_S = Number(import.meta.env.VITE_MIN_DURATION_S || 30);
const MAX_S = Number(import.meta.env.VITE_MAX_DURATION_S || 300);

type Stage = "idle" | "selected" | "uploading" | "starting" | "done" | "error";

export function NewRecipePage() {
  const { t } = useLocale();
  const reduce = useReducedMotion();
  const nav = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [durationS, setDurationS] = useState<number | null>(null);
  const [language, setLanguage] = useState("hi-en");
  const [consent, setConsent] = useState(false);
  const [stage, setStage] = useState<Stage>("idle");
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

  const validation = useMemo(() => {
    if (!file) return null;
    const nameOk = /\.(mp4|mov)$/i.test(file.name);
    const typeOk = ["video/mp4", "video/quicktime", ""].includes(file.type) || nameOk;
    if (!typeOk) return { ok: false, message: t("Please choose an MP4 or MOV video.", "Please choose an MP4 or MOV video.")};
    if (file.size > MAX_MB * 1024 * 1024) return { ok: false, message: t(`This video is larger than ${MAX_MB} MB.`, `This video is larger than ${MAX_MB} MB.`) };
    if (durationS !== null && durationS < MIN_S) return { ok: false, message: t("Videos must be at least 30 seconds.", "Videos must be at least 30 seconds.")};
    if (durationS !== null && durationS > MAX_S) return { ok: false, message: t("Videos must be 5 minutes or less.", "Videos must be 5 minutes or less.")};
    return { ok: true, message: null as string | null };
  }, [file, durationS, t]);

  function pick(f: File | null) {
    setError(null); setProgress(0); setStage("idle");
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    if (!f) { setFile(null); setPreviewUrl(null); setDurationS(null); return; }
    setFile(f);
    const url = URL.createObjectURL(f);
    setPreviewUrl(url);
    setStage("selected");
  }

  function onLoadedMetadata() {
    const d = videoRef.current?.duration;
    if (d && Number.isFinite(d)) setDurationS(Math.round(d));
  }

  async function submit() {
    if (!file || !validation?.ok) return;
    if (!consent) { setError(t("Please confirm consent before processing.", "Please confirm consent before processing.")); return; }
    try {
      setError(null); setStage("uploading"); setProgress(0);
      const job = await mockApi.createAndUpload({
        file,
        durationS: durationS ?? 120,
        languageHint: language,
        consent,
        onProgress: (p) => setProgress(p),
      });
      setStage("starting");
      await new Promise((r) => setTimeout(r, 500));
      setStage("done");
      nav(`/jobs/${job.id}`);
    } catch (e) {
      setStage("error");
      setError(e instanceof Error ? e.message : t("Something went wrong.", "Something went wrong."));
    }
  }

  const canSubmit = !!file && !!validation?.ok && consent && stage !== "uploading" && stage !== "starting";

  return (
    <div>
      <PageHeader
        eyebrow={t("New recipe", "New recipe")}
        title={t("Start with a real cooking video.", "Start with a real cooking video.")}
        description={t("Upload a short MP4 or MOV. We'll keep every measurement evidence-backed ? and never guess what the cook meant.", "Upload a short MP4 or MOV. We'll keep every measurement evidence-backed ? and never guess what the cook meant.")}
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
        <motion.section initial={reduce ? false : { opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="rounded-[28px] border border-forest/10 bg-forest p-7 text-parchment shadow-card sm:p-8">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-sage/80">{t("The promise", "The promise")}</p>
          <h2 className="mt-3 font-display text-4xl font-semibold leading-tight text-balance">
            {t("Preserve the recipe.", "Preserve the recipe.")} <span className="text-[#d8c9a7]">{t("Not the guesswork.", "Not the guesswork.")}</span>
          </h2>
          <p className="mt-5 max-w-prose text-base leading-8 text-sage/85">
            {t("When someone says ", "When someone says ")}
            <span lang="hi" className="font-devanagari text-parchment">"thoda sa ghee"</span>
            {t(", ANDAAZ keeps it honest: ", ", ANDAAZ keeps it honest: ")}
            <span className="font-medium text-white">{t("a little ghee ? amount unconfirmed", "a little ghee ? amount unconfirmed")}</span>.
            {t(" You decide what it means.", " You decide what it means.")}
          </p>
          <div className="mt-8 space-y-3">
            <div className="flex items-center gap-3 rounded-2xl bg-white/8 px-4 py-3"><ShieldCheck className="h-5 w-5 text-[#d8c9a7]" aria-hidden="true" /><span className="text-sm text-sage/90">Consent before processing</span></div>
            <div className="flex items-center gap-3 rounded-2xl bg-white/8 px-4 py-3"><Clock className="h-5 w-5 text-[#d8c9a7]" aria-hidden="true" /><span className="text-sm text-sage/90">30 seconds to 5 minutes, MP4/MOV</span></div>
            <div className="flex items-center gap-3 rounded-2xl bg-white/8 px-4 py-3"><Languages className="h-5 w-5 text-[#d8c9a7]" aria-hidden="true" /><span className="text-sm text-sage/90">Hindi / Hinglish understood</span></div>
          </div>
          <div className="mt-8 rounded-2xl border border-white/10 bg-white/5 p-4">
            <p className="text-xs uppercase tracking-[0.16em] text-sage/70">{t("Demo mode", "Demo mode")}</p>
            <p className="mt-2 text-sm leading-6 text-sage/85">{t("This build uses a local mock pipeline. Your file stays in your browser; processing is simulated and produces a realistic demo recipe draft.", "This build uses a local mock pipeline. Your file stays in your browser; processing is simulated and produces a realistic demo recipe draft.")}</p>
          </div>
        </motion.section>

        <motion.section initial={reduce ? false : { opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.05 }} className="rounded-[28px] border border-line bg-white/80 p-6 shadow-card sm:p-7">
          <div className="flex items-center justify-between gap-4">
            <div>
              <h2 className="font-display text-2xl font-semibold text-ink">{t("Upload video", "Upload video")}</h2>
              <p className="mt-1 text-sm text-ink-muted">{t("MP4 or MOV, 30s?5 min, up to 100 MB.", "MP4 or MOV, 30s?5 min, up to 100 MB.")}</p>
            </div>
          </div>

          {!file ? (
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) pick(f); }}
              className="mt-6 flex min-h-[260px] w-full flex-col items-center justify-center rounded-[24px] border-2 border-dashed border-line bg-parchment/70 px-6 py-10 text-center transition-colors hover:border-forest/30 hover:bg-sage/40"
            >
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-sage text-forest"><Upload className="h-6 w-6" /></div>
              <p className="mt-4 font-medium text-ink">{t("Drop a cooking video here", "Drop a cooking video here")}</p>
              <p className="mt-2 text-sm text-ink-muted">{t("or click to choose a file", "or click to choose a file")}</p>
            </button>
          ) : (
            <div className="mt-6 overflow-hidden rounded-[24px] border border-line bg-parchment/50">
              <div className="aspect-video bg-ink/5">
                {previewUrl && <video ref={videoRef} src={previewUrl} controls preload="metadata" onLoadedMetadata={onLoadedMetadata} className="h-full w-full object-contain" />}
              </div>
              <div className="flex items-start justify-between gap-4 p-4">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-sm font-medium text-ink"><FileVideo2 className="h-4 w-4 text-forest" /><span className="truncate">{file.name}</span></div>
                  <div className="mt-2 flex flex-wrap gap-2 text-xs text-ink-muted">
                    <span className="rounded-full bg-white px-2.5 py-1">{formatBytes(file.size)}</span>
                    <span className="rounded-full bg-white px-2.5 py-1">{durationS !== null ? `${Math.floor(durationS/60)}:${String(durationS%60).padStart(2,"0")}` : t("Reading duration?", "Reading duration?")}</span>
                    <span className="rounded-full bg-white px-2.5 py-1">{file.type || "video"}</span>
                  </div>
                </div>
                <button type="button" onClick={() => pick(null)} className="inline-flex min-h-10 min-w-10 items-center justify-center rounded-full border border-line bg-white text-ink-muted hover:text-ink" aria-label={t("Remove video", "Remove video")}><X className="h-4 w-4" /></button>
              </div>
            </div>
          )}

          <input ref={inputRef} data-testid="upload" type="file" accept="video/mp4,video/quicktime,.mp4,.mov" className="hidden" onChange={(e) => pick(e.target.files?.[0] ?? null)} />

          {validation && !validation.ok && (
            <div className="mt-4 flex items-start gap-3 rounded-2xl border border-terracotta/20 bg-terracotta/5 px-4 py-3 text-sm text-terracotta">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><p>{validation.message}</p>
            </div>
          )}

          <div className="mt-6 space-y-5">
            <label className="block">
              <span className="text-sm font-medium text-ink">{t("Recipe language", "Recipe language")}</span>
              <select value={language} onChange={(e) => setLanguage(e.target.value)} className="mt-2 min-h-11 w-full rounded-2xl border border-line bg-white px-4 text-sm text-ink">
                <option value="hi-en">{t("Hindi + English (recommended)", "Hindi + English (recommended)")}</option>
                <option value="hi">{t("Hindi", "हिंदी")}</option>
                <option value="en">{t("English", "English")}</option>
              </select>
            </label>

            <label className="flex cursor-pointer items-start gap-3 rounded-2xl border border-line bg-parchment/50 p-4">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-1 h-4 w-4 rounded border-line text-forest accent-[#254C3D]" />
              <span className="text-sm leading-6 text-ink-muted">
                <span className="font-medium text-ink">{t("I have consent to process this video.", "I have consent to process this video.")}</span>{" "}
                {t("The person cooking agreed to this recording being processed for recipe extraction in this demo.", "The person cooking agreed to this recording being processed for recipe extraction in this demo.")}
              </span>
            </label>

            {(stage === "uploading" || stage === "starting" || stage === "done") && (
              <div className="rounded-2xl border border-line bg-white p-4">
                <div className="flex items-center justify-between gap-4 text-sm">
                  <span className="font-medium text-ink">{stage === "uploading" ? t("Uploading video?", "Uploading video?") : stage === "starting" ? t("Starting processing?", "Starting processing?") : t("Ready to process", "Ready to process")}</span>
                  <span className="text-ink-muted">{progress}%</span>
                </div>
                <div className="mt-3 h-2 overflow-hidden rounded-full bg-sage" aria-hidden="true">
                  <motion.div data-testid="progress" className="h-full rounded-full bg-forest" initial={{ width: 0 }} animate={{ width: `${progress}%` }} transition={{ duration: 0.2 }} />
                </div>
                <p className="mt-2 text-xs text-ink-muted">{t("Real progress is shown for upload. Processing stages come next.", "Real progress is shown for upload. Processing stages come next.")}</p>
              </div>
            )}

            {error && (
              <div className="flex items-start gap-3 rounded-2xl border border-terracotta/20 bg-terracotta/5 px-4 py-3 text-sm text-terracotta" role="alert">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><p>{error}</p>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-3">
              <button type="button" data-testid="start" onClick={submit} disabled={!canSubmit} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-forest px-6 py-2.5 text-sm font-semibold text-parchment transition-all hover:bg-forest/92 disabled:cursor-not-allowed disabled:opacity-45">
                {stage === "uploading" || stage === "starting" ? t("Working?", "Working?") : t("Upload and create recipe draft", "Upload and create recipe draft")}
                <ArrowRight className="h-4 w-4" />
              </button>
              <p className="text-xs text-ink-muted">{t("You can review and correct everything before saving.", "You can review and correct everything before saving.")}</p>
            </div>
          </div>
        </motion.section>
      </div>
    </div>
  );
}
