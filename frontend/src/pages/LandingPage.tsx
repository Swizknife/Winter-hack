import { useRef } from "react";
import { Link } from "react-router-dom";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import { ArrowRight, ChevronDown, Upload, ScanSearch, FileCheck2, BadgeCheck, Play, Eye, Quote, ShieldCheck, Sparkles, Clock, CheckCircle2 } from "lucide-react";
import { IngredientExplodedView } from "../components/ingredients/IngredientExplodedView";
import { GAJAR_HALWA_HERO, resolveIngredientImage } from "../services/ingredientImages";
import { useLocale } from "../app/locale";

const HERO_IMG = GAJAR_HALWA_HERO.url;
const HERO_ALT = GAJAR_HALWA_HERO.alt;
const SPICES_IMG = "https://images.unsplash.com/photo-1596040033229-a9821ebd058d?auto=format&fit=crop&w=1600&q=80";

const steps = [
  { icon: Upload, num: "01", title: "Upload a real cooking video", body: "Drop in a Hindi or Hinglish kitchen recording ? the kind where measurements live in gestures, memory, and \"thoda sa\"." },
  { icon: ScanSearch, num: "02", title: "AI listens, watches, and gathers evidence", body: "Speech, ingredients, and cooking actions are understood together. Every claim is tied back to a moment in the video." },
  { icon: FileCheck2, num: "03", title: "A structured recipe takes shape", body: "Ingredients, steps, timestamps, and evidence are assembled into a recipe draft you can actually use." },
  { icon: BadgeCheck, num: "04", title: "You review what only a human can confirm", body: "Ambiguous amounts stay honest. You confirm, correct, or keep them approximate ? the recipe never guesses for you." },
];

function Reveal({ children, delay = 0, className = "" }: { children: React.ReactNode; delay?: number; className?: string }) {
  const reduce = useReducedMotion();
  return (
    <motion.div className={className} initial={reduce ? false : { opacity: 0, y: 28 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-80px" }} transition={{ duration: 0.7, delay, ease: [0.22, 1, 0.36, 1] }}>
      {children}
    </motion.div>
  );
}

function SectionLabel({ children, light }: { children: React.ReactNode; light?: boolean }) {
  return (
    <p className={`inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.28em] ${light ? "text-sage/80" : "text-forest/70"}`}>
      <span className={`inline-block h-px w-8 ${light ? "bg-sage/60" : "bg-forest/40"}`} aria-hidden="true" />
      {children}
    </p>
  );
}

export function LandingPage() {
  const { locale, setLocale } = useLocale();
  const reduce = useReducedMotion();
  const heroRef = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({ target: heroRef, offset: ["start start", "end start"] });
  const heroY = useTransform(scrollYProgress, [0, 1], ["0%", "22%"]);
  const heroScale = useTransform(scrollYProgress, [0, 1], [1, 1.06]);
  const heroOpacity = useTransform(scrollYProgress, [0, 0.85], [1, 0.25]);

  const showcaseIngredients = [
    { id: "i-01", name: "grated carrots", display: "1 kg (observed)", status: "observed" as const },
    { id: "i-02", name: "milk", display: "1 litre (observed)", status: "observed" as const },
    { id: "i-03", name: "ghee", display: "a little (needs confirmation)", status: "estimated" as const },
    { id: "i-04", name: "sugar", display: "to taste (estimated)", status: "estimated" as const },
    { id: "i-05", name: "cardamom powder", display: "a little (estimated)", status: "estimated" as const },
    { id: "i-06", name: "cashews", display: "a handful (estimated)", status: "estimated" as const },
    { id: "i-07", name: "almonds", display: "a handful (estimated)", status: "estimated" as const },
  ];
  const carrot = resolveIngredientImage("grated carrots").url;
  const ghee = resolveIngredientImage("ghee").url;
  const cardamom = resolveIngredientImage("cardamom").url;

  return (
    <div className="bg-[#1a2a22] text-parchment">
      <header className="absolute top-0 left-0 right-0 z-40">
        <div className="mx-auto flex max-w-[1400px] items-center justify-between gap-4 px-5 py-5 sm:px-8 lg:px-10">
          <Link to="/" className="flex items-baseline gap-2 text-parchment" aria-label="ANDAAZ SE home">
            <span className="font-display text-2xl font-semibold tracking-tight sm:text-3xl">ANDAAZ</span>
            <span className="rounded-full border border-parchment/25 px-2 py-0.5 text-[10px] font-semibold tracking-[0.2em] text-parchment/80">SE</span>
          </Link>
          <div className="flex items-center gap-3 sm:gap-5">
            <nav aria-label="Primary" className="hidden items-center gap-5 text-sm text-parchment/80 md:flex">
              <a href="#how-it-works" className="transition-colors hover:text-parchment">How it works</a>
              <a href="#showcase" className="transition-colors hover:text-parchment">The dish</a>
              <a href="#trust" className="transition-colors hover:text-parchment">Trust</a>
            </nav>
            <div className="hidden items-center rounded-full border border-white/20 bg-white/5 p-0.5 text-xs backdrop-blur sm:flex" aria-label="Language">
              <button type="button" onClick={() => setLocale("en")} className={`min-h-9 rounded-full px-3 font-medium transition-colors ${locale === "en" ? "bg-parchment text-forest" : "text-parchment/75 hover:text-parchment"}`} aria-pressed={locale === "en"}>EN</button>
              <button type="button" onClick={() => setLocale("hi")} className={`min-h-9 rounded-full px-3 font-medium transition-colors ${locale === "hi" ? "bg-parchment text-forest" : "text-parchment/75 hover:text-parchment"}`} aria-pressed={locale === "hi"}>HI</button>
            </div>
            <Link to="/app" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-parchment px-5 py-2.5 text-sm font-semibold text-forest transition-all duration-300 hover:bg-white hover:shadow-[0_8px_30px_rgba(0,0,0,0.25)]">
              Try ANDAAZ SE <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </header>

      <section ref={heroRef} className="relative flex min-h-[100svh] items-end overflow-hidden">
        <motion.div className="absolute inset-0" style={reduce ? undefined : { y: heroY, scale: heroScale }}>
          <img src={HERO_IMG} alt={HERO_ALT} className="h-full w-full object-cover" fetchPriority="high" decoding="async" />
        </motion.div>
        <div className="absolute inset-0 bg-gradient-to-t from-[#141f19] via-[#141f19]/45 to-[#141f19]/20" />
        <div className="absolute inset-0 bg-gradient-to-r from-[#141f19]/70 via-[#141f19]/20 to-transparent" />
        <motion.div style={reduce ? undefined : { opacity: heroOpacity }} className="relative z-10 mx-auto grid w-full max-w-[1400px] gap-10 px-5 pb-16 pt-32 sm:px-8 sm:pb-20 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)] lg:items-end lg:px-10 lg:pb-24">
          <div>
            <motion.p initial={reduce ? false : { opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.1 }} className="inline-flex items-center gap-3 text-[11px] font-semibold uppercase tracking-[0.3em] text-[#e7d6b8]">
              <span className="inline-block h-px w-10 bg-[#e7d6b8]/60" aria-hidden="true" />
              From kitchen video to trusted recipe
            </motion.p>
            <motion.h1 initial={reduce ? false : { opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.9, delay: 0.2, ease: [0.22, 1, 0.36, 1] }} className="mt-6 font-display text-[clamp(2.8rem,7vw,6.2rem)] font-semibold leading-[0.92] tracking-[-0.03em] text-balance">
              Turn a cooking video
              <span className="block text-[#e7d6b8]">into a recipe.</span>
            </motion.h1>
            <motion.p initial={reduce ? false : { opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, delay: 0.35 }} className="mt-7 max-w-xl text-base leading-8 text-sage/85 sm:text-lg">
              ANDAAZ SE listens to real home cooking ? Hindi, Hinglish, and all the "thoda sa" in between ? and turns it into a recipe you can trust, review, and keep.
            </motion.p>
            <motion.div initial={reduce ? false : { opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.5 }} className="mt-10 flex flex-wrap items-center gap-4">
              <Link to="/app" className="group inline-flex min-h-12 items-center gap-3 rounded-full bg-[#e7d6b8] px-7 py-3 text-sm font-semibold text-[#1a2a22] transition-all duration-300 hover:bg-[#f0e4cd] hover:shadow-[0_12px_40px_rgba(0,0,0,0.3)]">
                Try ANDAAZ SE
                <ArrowRight className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-1" aria-hidden="true" />
              </Link>
              <a href="#how-it-works" className="inline-flex min-h-12 items-center gap-2 rounded-full border border-white/25 px-6 py-3 text-sm font-medium text-parchment/90 backdrop-blur-sm transition-colors hover:bg-white/10">
                <Play className="h-4 w-4" aria-hidden="true" />
                See how it works
              </a>
            </motion.div>
          </div>
          <motion.div initial={reduce ? false : { opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.9, delay: 0.55 }} className="hidden lg:block">
            <div className="ml-auto max-w-md rounded-[28px] border border-white/15 bg-white/8 p-6 backdrop-blur-md">
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#e7d6b8]/80">The ANDAAZ promise</p>
              <p className="mt-4 font-display text-3xl font-semibold leading-tight text-parchment">
                Preserve the voice.
                <span className="block text-[#e7d6b8]">Prove the recipe.</span>
              </p>
              <div className="mt-6 space-y-3 border-t border-white/10 pt-5 text-sm text-sage/85">
                <div className="flex items-start gap-3"><Quote className="mt-0.5 h-4 w-4 shrink-0 text-[#e7d6b8]" aria-hidden="true" /><p><span lang="hi" className="font-devanagari text-parchment">"thoda sa ghee"</span> <span className="text-sage/70">?</span> kept honest, never guessed as grams.</p></div>
                <div className="flex items-start gap-3"><Eye className="mt-0.5 h-4 w-4 shrink-0 text-[#e7d6b8]" aria-hidden="true" /><p>Every claim links back to the video.</p></div>
              </div>
            </div>
          </motion.div>
        </motion.div>
        <a href="#story" className="absolute bottom-6 left-1/2 z-10 hidden -translate-x-1/2 flex-col items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.28em] text-parchment/60 transition-colors hover:text-parchment/90 sm:flex" aria-label="Scroll to content">
          <span>Scroll</span>
          <motion.span animate={reduce ? undefined : { y: [0, 6, 0] }} transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }}><ChevronDown className="h-4 w-4" /></motion.span>
        </a>
      </section>

      <section id="story" className="relative overflow-hidden bg-[#fbf6ee] px-5 py-20 text-ink sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto grid max-w-[1400px] gap-12 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-end">
          <Reveal>
            <SectionLabel>Why ANDAAZ</SectionLabel>
            <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.5rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance text-forest">
              Family recipes are spoken,<span className="block text-terracotta">not measured.</span>
            </h2>
          </Reveal>
          <Reveal delay={0.12} className="lg:pb-3">
            <p className="max-w-2xl text-lg leading-9 text-ink-muted sm:text-xl">A pinch here. A handful there. "Until it smells right." Most recipe tools lose that. ANDAAZ SE keeps the real instructions, captures the evidence, and only asks you when a human decision matters.</p>
            <div className="mt-8 flex flex-wrap gap-x-8 gap-y-3 text-sm text-ink-muted">
              <span className="inline-flex items-center gap-2"><span className="h-1.5 w-1.5 rounded-full bg-terracotta" />Hindi / Hinglish speech</span>
              <span className="inline-flex items-center gap-2"><span className="h-1.5 w-1.5 rounded-full bg-terracotta" />Evidence-backed steps</span>
              <span className="inline-flex items-center gap-2"><span className="h-1.5 w-1.5 rounded-full bg-terracotta" />No fake precision</span>
            </div>
          </Reveal>
        </div>
        <div className="mx-auto mt-14 grid max-w-[1400px] gap-4 md:grid-cols-12 md:grid-rows-[280px_280px]">
          <Reveal className="relative overflow-hidden rounded-[28px] md:col-span-7 md:row-span-2">
            <img src={HERO_IMG} alt="Gajar ka halwa served warm with nuts" className="h-full min-h-[340px] w-full object-cover transition-transform duration-700 hover:scale-[1.02]" loading="lazy" />
            <div className="absolute inset-0 bg-gradient-to-t from-[#1a2a22]/70 via-transparent to-transparent" />
            <div className="absolute bottom-0 left-0 p-6 sm:p-8">
              <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-[#e7d6b8]/85">The real dish</p>
              <p className="mt-2 font-display text-3xl font-semibold text-parchment sm:text-4xl">Gajar ka Halwa</p>
              <p className="mt-2 max-w-md text-sm leading-7 text-sage/85">A winter classic, full of warmth, memory, and measurements nobody ever wrote down.</p>
            </div>
          </Reveal>
          <Reveal delay={0.1} className="relative overflow-hidden rounded-[28px] bg-[#254C3D] p-7 text-parchment md:col-span-5">
            <div className="absolute -right-10 -top-10 h-40 w-40 rounded-full bg-[#e7d6b8]/10 blur-2xl" />
            <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-sage/70">What gets lost</p>
            <p className="mt-5 font-display text-3xl font-semibold leading-tight sm:text-4xl">
              <span className="text-[#e7d6b8]">"andaza"</span>
              <span className="mt-2 block text-lg font-normal leading-8 text-sage/85 font-sans">A feeling for quantity. Real. Meaningful. Not a number you can fake.</span>
            </p>
            <div className="mt-8 flex items-center gap-3 text-sm text-sage/80"><Clock className="h-4 w-4 text-[#e7d6b8]" /><span>30 sec to 5 min videos</span></div>
          </Reveal>
          <Reveal delay={0.16} className="relative overflow-hidden rounded-[28px] md:col-span-5">
            <img src={SPICES_IMG} alt="Warm Indian spices on a dark surface" className="h-full min-h-[260px] w-full object-cover transition-transform duration-700 hover:scale-[1.02]" loading="lazy" />
            <div className="absolute inset-0 bg-gradient-to-t from-[#1a2a22]/65 to-transparent" />
            <div className="absolute bottom-0 left-0 p-6">
              <p className="font-display text-2xl font-semibold text-parchment">Every ingredient matters.</p>
              <p className="mt-1 text-sm text-sage/80">Seen, heard, and shown with evidence.</p>
            </div>
          </Reveal>
        </div>
      </section>

      <section id="how-it-works" className="bg-[#1a2a22] px-5 py-20 sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:items-end">
            <Reveal>
              <SectionLabel light>How it works</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance">
                From video<span className="block text-[#e7d6b8]">to a recipe you can trust.</span>
              </h2>
            </Reveal>
            <Reveal delay={0.1}>
              <p className="max-w-2xl text-lg leading-9 text-sage/75">Not a black box. Not a guess. A clear path from what was cooked to what gets written down ? with evidence at every step.</p>
            </Reveal>
          </div>
          <div className="mt-14 grid gap-6 md:grid-cols-2 xl:grid-cols-4">
            {steps.map((s, i) => {
              const Icon = s.icon;
              return (
                <Reveal key={s.num} delay={i * 0.08}>
                  <div className="group relative flex h-full flex-col rounded-[28px] border border-white/10 bg-white/[0.03] p-7 transition-all duration-300 hover:-translate-y-1 hover:border-[#e7d6b8]/25 hover:bg-white/[0.06]">
                    <div className="flex items-start justify-between gap-4">
                      <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#e7d6b8]/10 text-[#e7d6b8]"><Icon className="h-5 w-5" aria-hidden="true" /></div>
                      <span className="font-display text-4xl font-semibold text-white/10">{s.num}</span>
                    </div>
                    <h3 className="mt-8 font-display text-2xl font-semibold leading-tight text-parchment">{s.title}</h3>
                    <p className="mt-4 text-sm leading-7 text-sage/75">{s.body}</p>
                    <div className="mt-6 h-px w-full bg-gradient-to-r from-[#e7d6b8]/30 to-transparent" aria-hidden="true" />
                  </div>
                </Reveal>
              );
            })}
          </div>
          <Reveal delay={0.1} className="mt-12">
            <div className="flex flex-col gap-4 rounded-[28px] border border-white/10 bg-[#23382e] p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8">
              <div className="flex items-start gap-4">
                <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#e7d6b8]/15 text-[#e7d6b8]"><Play className="h-4 w-4 fill-current" /></div>
                <div>
                  <p className="font-display text-xl font-semibold text-parchment">Built for real kitchen speech</p>
                  <p className="mt-1 text-sm leading-7 text-sage/75">Hindi, Hinglish, mixed instructions, and the human language of cooking ? understood with care.</p>
                </div>
              </div>
              <Link to="/app" className="inline-flex min-h-11 shrink-0 items-center gap-2 self-start rounded-full border border-[#e7d6b8]/35 px-5 py-2.5 text-sm font-medium text-[#e7d6b8] transition-colors hover:bg-[#e7d6b8]/10 sm:self-center">
                Open the app <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </Reveal>
        </div>
      </section>

      <section id="showcase" className="relative overflow-hidden bg-[#f3eee4] px-5 py-20 text-ink sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:items-end">
            <Reveal>
              <SectionLabel>Ingredient intelligence</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance text-forest">
                See what goes in.<span className="block text-terracotta">Know what was proven.</span>
              </h2>
            </Reveal>
            <Reveal delay={0.1}>
              <p className="max-w-2xl text-lg leading-9 text-ink-muted">Every ingredient carries its story ? what was seen, what was said, and what still needs your confirmation. No silent guesses. No fake grams.</p>
            </Reveal>
          </div>
          <div className="mt-14 grid gap-8 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] xl:items-start">
            <Reveal className="min-w-0">
              <div className="rounded-[32px] border border-forest/10 bg-[#1a2a22] p-3 shadow-[0_20px_70px_rgba(37,76,61,0.18)] sm:p-4">
                <div className="mb-3 flex items-center justify-between gap-4 px-2 pt-2">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-[#e7d6b8]/75">Exploded view</p>
                    <p className="mt-1 font-display text-2xl font-semibold text-parchment">Gajar ka Halwa</p>
                  </div>
                  <p className="hidden text-xs text-sage/70 sm:block">Tap an ingredient to inspect it</p>
                </div>
                <IngredientExplodedView ingredients={showcaseIngredients} title="Gajar ka Halwa" />
              </div>
            </Reveal>
            <div className="space-y-5">
              <Reveal delay={0.08}>
                <div className="grid grid-cols-3 gap-3">
                  {[{ src: carrot, name: "Carrots", note: "observed" }, { src: ghee, name: "Ghee", note: "to confirm" }, { src: cardamom, name: "Cardamom", note: "visual" }].map((item) => (
                    <div key={item.name} className="group overflow-hidden rounded-[22px] border border-line bg-white shadow-sm">
                      <div className="aspect-[4/5] overflow-hidden bg-sage/30">
                        <img src={item.src} alt={item.name} className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.04]" loading="lazy" />
                      </div>
                      <div className="p-3">
                        <p className="text-sm font-medium text-ink">{item.name}</p>
                        <p className="mt-0.5 text-[11px] uppercase tracking-[0.14em] text-ink-muted">{item.note}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </Reveal>
              <Reveal delay={0.14}>
                <div className="rounded-[28px] border border-line bg-white p-7 shadow-sm">
                  <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-forest/70">What the recipe keeps</p>
                  <ul className="mt-5 space-y-4">
                    {[
                      { title: "The original moment", body: "Transcript and video evidence stay attached to the recipe." },
                      { title: "The honest quantity", body: "\"A little ghee\" stays approximate until you decide what it means." },
                      { title: "The final call", body: "You confirm, correct, or keep it unknown. Nothing is silently upgraded." },
                    ].map((item) => (
                      <li key={item.title} className="flex gap-4">
                        <span className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sage text-forest"><CheckCircle2 className="h-3.5 w-3.5" /></span>
                        <div>
                          <p className="font-medium text-ink">{item.title}</p>
                          <p className="mt-1 text-sm leading-7 text-ink-muted">{item.body}</p>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              </Reveal>
              <Reveal delay={0.18}>
                <div className="rounded-[28px] bg-[#254C3D] p-6 text-parchment">
                  <p className="font-display text-2xl font-semibold leading-tight">A recipe card you can actually trust.</p>
                  <p className="mt-3 text-sm leading-7 text-sage/80">Because the evidence is right there ? not hidden behind a confident guess.</p>
                </div>
              </Reveal>
            </div>
          </div>
        </div>
      </section>

      <section id="trust" className="bg-[#fbf6ee] px-5 py-20 text-ink sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-10 lg:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)] lg:items-start">
            <Reveal className="lg:sticky lg:top-10">
              <SectionLabel>Trust & accuracy</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance text-forest">Honest where it matters.</h2>
              <p className="mt-6 max-w-xl text-lg leading-9 text-ink-muted">The point isn't to sound confident. The point is to preserve a recipe the way it was really made ? and be clear about what's known, what's estimated, and what's yours to decide.</p>
              <div className="mt-10 overflow-hidden rounded-[28px] border border-line bg-forest p-8 text-parchment">
                <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-sage/70">The rule</p>
                <p className="mt-4 font-display text-3xl font-semibold leading-tight">Never turn <span className="text-[#e7d6b8]" lang="hi">"thoda sa"</span> into a fake number.</p>
                <p className="mt-4 text-sm leading-7 text-sage/80">Ambiguity is preserved until evidence or you confirm it.</p>
              </div>
            </Reveal>
            <div className="grid gap-4 sm:grid-cols-2">
              {[
                { icon: Eye, title: "Preserves the original", body: "The cook's words and moments stay attached. You can see where a step came from.", tone: "bg-white" },
                { icon: ShieldCheck, title: "No silent inventions", body: "Missing or vague quantities are marked estimated or unknown ? never quietly made exact.", tone: "bg-[#efe8d8]" },
                { icon: Quote, title: "Evidence you can inspect", body: "Transcript quotes, timestamps, and visual cues make the recipe explain itself.", tone: "bg-white" },
                { icon: Sparkles, title: "You stay in control", body: "Review, correct, confirm, then save. The final recipe reflects your judgment.", tone: "bg-sage/70" },
              ].map((card, i) => {
                const Icon = card.icon;
                return (
                  <Reveal key={card.title} delay={i * 0.06}>
                    <div className={`flex h-full flex-col rounded-[28px] border border-line p-7 ${card.tone}`}>
                      <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-forest/8 text-forest"><Icon className="h-5 w-5" aria-hidden="true" /></div>
                      <h3 className="mt-6 font-display text-2xl font-semibold leading-tight text-ink">{card.title}</h3>
                      <p className="mt-3 text-sm leading-7 text-ink-muted">{card.body}</p>
                    </div>
                  </Reveal>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      <section className="relative overflow-hidden bg-[#1a2a22] px-5 py-20 sm:px-8 sm:py-28 lg:px-10">
        <div className="absolute inset-0">
          <img src={HERO_IMG} alt="" aria-hidden="true" className="h-full w-full object-cover opacity-20" loading="lazy" />
          <div className="absolute inset-0 bg-gradient-to-r from-[#1a2a22] via-[#1a2a22]/92 to-[#1a2a22]/70" />
        </div>
        <div className="relative mx-auto grid max-w-[1400px] gap-10 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
          <Reveal>
            <SectionLabel light>Start preserving</SectionLabel>
            <h2 className="mt-6 max-w-4xl font-display text-[clamp(2.4rem,6vw,5.4rem)] font-semibold leading-[0.92] tracking-[-0.03em] text-balance text-parchment">
              The next family recipe<span className="block text-[#e7d6b8]">doesn't have to disappear.</span>
            </h2>
            <p className="mt-7 max-w-2xl text-lg leading-9 text-sage/75">Turn a cooking video into a recipe you can trust ? with evidence, honesty, and room for human judgment.</p>
          </Reveal>
          <Reveal delay={0.1} className="lg:pb-2">
            <Link to="/app" className="group inline-flex min-h-14 items-center gap-3 rounded-full bg-[#e7d6b8] px-8 py-4 text-base font-semibold text-[#1a2a22] transition-all duration-300 hover:bg-[#f0e4cd] hover:shadow-[0_12px_40px_rgba(0,0,0,0.3)]">
              Try ANDAAZ SE
              <ArrowRight className="h-5 w-5 transition-transform duration-300 group-hover:translate-x-1" aria-hidden="true" />
            </Link>
            <p className="mt-4 text-sm text-sage/60">Free demo ? No account needed</p>
          </Reveal>
        </div>
      </section>

      <footer className="border-t border-white/10 bg-[#141f19] px-5 py-10 text-sage/75 sm:px-8 lg:px-10">
        <div className="mx-auto flex max-w-[1400px] flex-col gap-8 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-baseline gap-2 text-parchment">
              <span className="font-display text-2xl font-semibold tracking-tight">ANDAAZ</span>
              <span className="rounded-full border border-parchment/20 px-2 py-0.5 text-[10px] font-semibold tracking-[0.2em] text-parchment/70">SE</span>
            </div>
            <p className="mt-4 max-w-md text-sm leading-7 text-sage/65">Evidence-backed recipes from real cooking videos. Built with care for the way families actually cook.</p>
          </div>
          <div className="space-y-3 text-sm">
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              <Link to="/app" className="transition-colors hover:text-parchment">Open app</Link>
              <Link to="/new" className="transition-colors hover:text-parchment">New recipe</Link>
              <a href="#how-it-works" className="transition-colors hover:text-parchment">How it works</a>
            </div>
            <p className="text-xs text-sage/45">Photo: Gajar Ka Halwa by KannanVM (Wikimedia Commons, CC BY-SA 4.0). Spices photo: Unsplash. Ingredient photos: Wikimedia Commons / Pexels / Unsplash (see in-app credits).</p>
          </div>
        </div>
      </footer>
    </div>
  );
}
