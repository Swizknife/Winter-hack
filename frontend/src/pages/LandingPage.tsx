import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { motion, useMotionValue, useReducedMotion, useScroll, useTransform, type MotionValue } from "framer-motion";
import { ArrowRight, ChevronDown, Upload, ScanSearch, FileCheck2, BadgeCheck, Play, Eye, Quote, ShieldCheck, Sparkles, CheckCircle2 } from "lucide-react";
import { IngredientExplodedView } from "../components/ingredients/IngredientExplodedView";
import { GAJAR_HALWA_HERO, resolveIngredientImage } from "../services/ingredientImages";

const HERO_IMG = GAJAR_HALWA_HERO.url;
const HERO_ALT = GAJAR_HALWA_HERO.alt;
const SPICES_IMG = "https://images.unsplash.com/photo-1596040033229-a9821ebd058d?auto=format&fit=crop&w=1600&q=80";

const steps = [
  { icon: Upload, num: "01", title: "Upload a real cooking video", body: "Drop in a Hindi or Hinglish kitchen recording — the kind where measurements live in gestures, memory, and \"thoda sa\"." },
  { icon: ScanSearch, num: "02", title: "AI listens, watches, and gathers evidence", body: "Speech, ingredients, and cooking actions are understood together. Every claim is tied back to a moment in the video." },
  { icon: FileCheck2, num: "03", title: "A structured recipe takes shape", body: "Ingredients, steps, timestamps, and evidence are assembled into a recipe draft you can actually use." },
  { icon: BadgeCheck, num: "04", title: "You review what only a human can confirm", body: "Ambiguous amounts stay honest. You confirm, correct, or keep them approximate — the recipe never guesses for you." },
];

function Reveal({ children, delay = 0, className = "" }: { children: React.ReactNode; delay?: number; className?: string }) {
  const reduce = useReducedMotion() ?? false;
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

/* ---------- Sticky stacking cards (scroll-scrubbed) ---------- */
type StackCard = { kicker: string; title: string; titleAccent: string; body: string; image: string; alt: string; tone: string; accent: string };
const stackCards: StackCard[] = [
  { kicker: "The moment", title: "A recipe begins", titleAccent: "in a voice.", body: "Not in a cookbook. In a kitchen. Someone says \"just a little\" and everyone somehow knows what it means.", image: HERO_IMG, alt: HERO_ALT, tone: "bg-[#1a2a22] text-parchment", accent: "text-[#e7d6b8]" },
  { kicker: "The problem", title: "Most tools lose", titleAccent: "the andaza.", body: "The warmth, the timing, the handfuls, the \"until it smells right\" — flattened into fake precision or lost completely.", image: SPICES_IMG, alt: "Warm Indian spices on a dark surface", tone: "bg-[#efe8d8] text-ink", accent: "text-terracotta" },
  { kicker: "The evidence", title: "ANDAAZ keeps", titleAccent: "the proof.", body: "Every ingredient and step can point back to what was said and what was seen. The recipe explains itself.", image: resolveIngredientImage("grated carrots").url, alt: "Grated carrots prepared for cooking", tone: "bg-[#254C3D] text-parchment", accent: "text-[#e7d6b8]" },
  { kicker: "The control", title: "You decide", titleAccent: "what's certain.", body: "Ambiguous amounts stay honest until you confirm them. The final recipe carries your judgment, not a guess.", image: resolveIngredientImage("ghee").url, alt: "Ghee (clarified butter)", tone: "bg-[#f7f1e6] text-ink", accent: "text-forest" },
];

function StackCardItem({ card, index, total, progress, reduce }: { card: StackCard; index: number; total: number; progress: MotionValue<number>; reduce: boolean }) {
  // Scroll is divided into equal segments. Each card uses most of its segment to enter,
  // then remains while the next card covers it. All values are scrubbed to scroll progress.
  const segment = 1 / total;
  const enterStart = clamp01(index * segment);
  const enterEnd = clamp01(index * segment + segment * 0.82);
  const coverStart = clamp01((index + 1) * segment);
  const coverEnd = clamp01((index + 1) * segment + segment * 0.82);
  const enterMid = clamp01(enterStart + segment * 0.12);
  const safeEnterEnd = Math.min(1, Math.max(enterStart + 0.001, enterEnd));
  const safeEnterMid = Math.min(safeEnterEnd, Math.max(enterStart + 0.001, enterMid));
  const safeCoverStart = Math.min(0.999, coverStart);
  const safeCoverEnd = Math.min(1, Math.max(safeCoverStart + 0.001, coverEnd));

  // Incoming card: waits below, rises gradually, scales 0.78 -> 1 over the full entrance.
  const y = useTransform(progress, (v) => {
    if (index === 0) {
      // first card settles back slightly when second covers it
      const cover = clamp01((v - safeCoverStart) / Math.max(0.0001, safeCoverEnd - safeCoverStart));
      return index === total - 1 ? 0 : -18 * cover;
    }
    const enter = clamp01((v - enterStart) / Math.max(0.0001, safeEnterEnd - enterStart));
    const enterY = 520 * (1 - enter);
    if (v <= safeEnterEnd) return enterY;
    const cover = clamp01((v - safeCoverStart) / Math.max(0.0001, safeCoverEnd - safeCoverStart));
    return -18 * cover;
  });
  // Scale: enter 0.78 -> 1, then settle 1 -> 0.90 when covered by next card.
  const scale = useTransform(progress, (v) => {
    const a = index === 0 ? 1 : 0.78 + (1 - 0.78) * clamp01((v - enterStart) / Math.max(0.0001, safeEnterEnd - enterStart));
    const b = index === total - 1 ? 1 : 1 - (1 - 0.90) * clamp01((v - safeCoverStart) / Math.max(0.0001, safeCoverEnd - safeCoverStart));
    if (v <= safeEnterEnd) return a;
    return b;
  });
  const opacity = useTransform(progress, [enterStart, safeEnterMid], [index === 0 ? 1 : 0.25, 1]);
  const overlay = useTransform(progress, [safeCoverStart, safeCoverEnd], [0, index === total - 1 ? 0 : 0.42]);
  const imageScale = useTransform(progress, [enterStart, safeEnterEnd], [index === 0 ? 1 : 1.06, 1]);
  const contentY = useTransform(progress, [enterStart, safeEnterEnd], [index === 0 ? 0 : 40, 0]);

  if (reduce) {
    return (
      <div className={`grid overflow-hidden rounded-[32px] border border-black/5 shadow-[0_20px_80px_rgba(20,31,25,0.14)] md:grid-cols-2 ${card.tone}`}>
        <div className="relative flex flex-col justify-end p-7 sm:p-10 lg:p-14">
          <p className={`text-[11px] font-semibold uppercase tracking-[0.28em] ${card.tone.includes("text-parchment") ? "text-sage/70" : "text-forest/60"}`}>{card.kicker}</p>
          <h3 className="mt-5 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.94] tracking-[-0.03em] text-balance">{card.title}<span className={`block ${card.accent}`}>{card.titleAccent}</span></h3>
          <p className={`mt-6 max-w-xl text-base leading-8 sm:text-lg ${card.tone.includes("text-parchment") ? "text-sage/80" : "text-ink-muted"}`}>{card.body}</p>
          <div className="mt-8 flex items-center gap-3 text-xs uppercase tracking-[0.2em] opacity-60"><span>0{index + 1}</span><span className="h-px w-10 bg-current" /><span>0{total}</span></div>
        </div>
        <div className="relative min-h-[280px] md:min-h-0"><img src={card.image} alt={card.alt} className="absolute inset-0 h-full w-full object-cover" loading="lazy" /></div>
      </div>
    );
  }

  return (
    <motion.div className="absolute inset-0 will-change-transform" style={{ y, scale, opacity, zIndex: index + 1, transformOrigin: "center bottom" }}>
      <div className={`relative grid h-full w-full overflow-hidden rounded-[32px] border border-black/5 shadow-[0_24px_90px_rgba(20,31,25,0.22)] md:grid-cols-2 ${card.tone}`}>
        <div className="relative flex flex-col justify-end p-7 sm:p-10 lg:p-14 overflow-hidden">
          <motion.div style={{ y: contentY }}>
            <p className={`text-[11px] font-semibold uppercase tracking-[0.28em] ${card.tone.includes("text-parchment") ? "text-sage/70" : "text-forest/60"}`}>{card.kicker}</p>
            <h3 className="mt-5 font-display text-[clamp(2.2rem,5vw,4.8rem)] font-semibold leading-[0.94] tracking-[-0.03em] text-balance">{card.title}<span className={`block ${card.accent}`}>{card.titleAccent}</span></h3>
            <p className={`mt-6 max-w-xl text-base leading-8 sm:text-lg ${card.tone.includes("text-parchment") ? "text-sage/80" : "text-ink-muted"}`}>{card.body}</p>
            <div className="mt-8 flex items-center gap-3 text-xs uppercase tracking-[0.2em] opacity-60"><span>0{index + 1}</span><span className="h-px w-10 bg-current" /><span>0{total}</span></div>
          </motion.div>
        </div>
        <div className="relative min-h-[280px] overflow-hidden md:min-h-0">
          <motion.img src={card.image} alt={card.alt} className="absolute inset-0 h-full w-full object-cover" loading="lazy" style={{ scale: imageScale }} />
          <div className={`absolute inset-0 ${card.tone.includes("text-parchment") ? "bg-gradient-to-t from-black/25 to-transparent md:bg-gradient-to-r md:from-black/15 md:to-transparent" : "bg-gradient-to-t from-black/10 to-transparent md:bg-gradient-to-r md:from-black/5 md:to-transparent"}`} />
        </div>
        <motion.div className="pointer-events-none absolute inset-0 bg-[#141f19]" style={{ opacity: overlay }} />
      </div>
    </motion.div>
  );
}

function clamp01(v: number) { return Math.min(1, Math.max(0, v)); }

function StickyStackSection() {
  const reduce = useReducedMotion() ?? false;
  const ref = useRef<HTMLDivElement>(null);
  const [isDesktop, setIsDesktop] = useState(typeof window !== "undefined" ? window.innerWidth >= 768 : true);
  useLayoutEffect(() => {
    const onResize = () => setIsDesktop(window.innerWidth >= 768);
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end end"] });
  const pin = !reduce && isDesktop;
  return (
    <section ref={ref} className="relative bg-[#f4efe5]" style={pin ? { height: `${stackCards.length * 120 + 40}vh` } : undefined} aria-label="Story cards">
      {!pin ? (
        <div className="mx-auto max-w-[1400px] px-5 py-20 sm:px-8 lg:px-10">
          <div className="mb-10"><SectionLabel>The story</SectionLabel><h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.5rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-forest">A recipe is more <span className="text-terracotta">than numbers.</span></h2></div>
          <div className="space-y-6">{stackCards.map((card, i) => <StackCardItem key={i} card={card} index={i} total={stackCards.length} progress={scrollYProgress} reduce={reduce} />)}</div>
        </div>
      ) : (
        <div className="sticky top-0 flex h-[100svh] items-center overflow-hidden px-4 py-6 sm:px-8 lg:px-10">
          <div className="mx-auto w-full max-w-[1400px]">
            <div className="mb-5 flex items-end justify-between gap-4 px-1">
              <div><SectionLabel>The story</SectionLabel><h2 className="mt-4 font-display text-[clamp(1.8rem,3.5vw,3.2rem)] font-semibold leading-[0.98] tracking-[-0.02em] text-forest">A recipe is more <span className="text-terracotta">than numbers.</span></h2></div>
            </div>
            <div className="relative h-[min(72svh,760px)]">
              {stackCards.map((card, i) => <StackCardItem key={i} card={card} index={i} total={stackCards.length} progress={scrollYProgress} reduce={reduce} />)}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

/* ---------- Horizontal cinematic showcase ---------- */
type Panel = { kicker: string; title: string; body: string; image: string; alt: string; dark?: boolean };
const panels: Panel[] = [
  { kicker: "The ingredients", title: "Every element has a place.", body: "Carrots, milk, ghee, cardamom — the real cast of a real dish.", image: resolveIngredientImage("grated carrots").url, alt: "Grated carrots" },
  { kicker: "The heat", title: "Where flavor is built.", body: "A spoon of ghee, a warm pan, and the patience Indian cooking deserves.", image: resolveIngredientImage("ghee").url, alt: "Ghee in a jar", dark: true },
  { kicker: "The aroma", title: "Small things, big memory.", body: "Cardamom, nuts, the final finish — details a recipe should never lose.", image: resolveIngredientImage("cardamom").url, alt: "Green cardamom pods" },
  { kicker: "The dish", title: "Gajar ka Halwa.", body: "A winter classic, preserved with evidence — not guesswork.", image: HERO_IMG, alt: HERO_ALT, dark: true },
];

function HorizontalShowcase() {
  const reduce = useReducedMotion();
  const sectionRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const [maxX, setMaxX] = useState(0);
  const [viewportW, setViewportW] = useState(typeof window !== "undefined" ? window.innerWidth : 1200);

  useLayoutEffect(() => {
    const measure = () => {
      const vw = window.innerWidth;
      setViewportW(vw);
      const track = trackRef.current;
      if (track) {
        const overflow = Math.max(0, Math.round(track.scrollWidth - vw));
        setMaxX((prev) => (prev === overflow ? prev : overflow));
      }
    };
    measure();
    const raf1 = requestAnimationFrame(measure);
    const raf2 = requestAnimationFrame(() => requestAnimationFrame(measure));
    const t1 = window.setTimeout(measure, 200);
    const t2 = window.setTimeout(measure, 1000);
    window.addEventListener("resize", measure);
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => measure()) : null;
    if (ro && trackRef.current) ro.observe(trackRef.current);
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      window.removeEventListener("resize", measure);
      ro?.disconnect();
    };
  }); // re-run so measurement happens after pinned branch mounts

  const { scrollYProgress } = useScroll({ target: sectionRef, offset: ["start start", "end end"] });
  const maxXMv = useMotionValue(0);
  useEffect(() => { maxXMv.set(maxX); }, [maxX, maxXMv]);
  const x = useTransform([scrollYProgress, maxXMv], ([v, mx]: number[]) => -((v ?? 0) * (mx ?? 0)));
  const isDesktop = viewportW >= 768;
  // Pin when desktop + not reduced-motion. maxX may be 0 on first render; we still render
  // the pinned structure so trackRef mounts and can be measured.
  const canPin = isDesktop && !reduce;

  if (!canPin) {
    return (
      <section id="cinematic" className="bg-[#141f19] px-5 py-20 text-parchment sm:px-8" aria-label="Cinematic showcase">
        <div className="mx-auto max-w-[1400px]">
          <SectionLabel light>The showcase</SectionLabel>
          <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.5rem)] font-semibold leading-[0.95] tracking-[-0.03em]">A dish told <span className="text-[#e7d6b8]">in layers.</span></h2>
          <div className="mt-10 flex gap-5 overflow-x-auto pb-4 snap-x snap-mandatory [-webkit-overflow-scrolling:touch]">
            {panels.map((p, i) => (
              <article key={i} className="relative min-w-[82vw] sm:min-w-[60vw] md:min-w-[46vw] snap-center overflow-hidden rounded-[28px] border border-white/10 bg-[#1f2b24]">
                <div className="aspect-[4/5] overflow-hidden"><img src={p.image} alt={p.alt} className="h-full w-full object-cover" loading="lazy" /></div>
                <div className="p-6"><p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-[#e7d6b8]/75">{p.kicker}</p><h3 className="mt-3 font-display text-3xl font-semibold text-parchment">{p.title}</h3><p className="mt-3 text-sm leading-7 text-sage/75">{p.body}</p></div>
              </article>
            ))}
          </div>
        </div>
      </section>
    );
  }

  // Scroll distance = viewport height + horizontal overflow distance (1px vertical -> 1px horizontal travel)
  const sectionHeight = "calc(100svh + " + maxX + "px)";

  return (
    <section ref={sectionRef} id="cinematic" className="relative bg-[#141f19] text-parchment" style={{ height: sectionHeight }} aria-label="Cinematic showcase">
      <div className="sticky top-0 h-[100svh] overflow-hidden">
        <div className="flex h-full flex-col justify-center">
          <div className="mx-auto mb-8 w-full max-w-[1400px] px-5 sm:px-8 lg:px-10">
            <div className="flex items-end justify-between gap-6">
              <div>
                <SectionLabel light>The showcase</SectionLabel>
                <h2 className="mt-5 font-display text-[clamp(2rem,4.5vw,4.2rem)] font-semibold leading-[0.95] tracking-[-0.03em]">A dish told <span className="text-[#e7d6b8]">in layers.</span></h2>
              </div>
            </div>
          </div>
          <div className="overflow-hidden">
            <motion.div ref={trackRef} style={{ x }} className="flex w-max gap-6 pl-5 pr-10 sm:pl-8 sm:pr-16 lg:pl-[max(2.5rem,calc((100vw-1400px)/2+2.5rem))] lg:pr-24">
              {panels.map((p, i) => (
                <article key={i} className={"relative flex min-h-[58svh] w-[min(76vw,900px)] shrink-0 overflow-hidden rounded-[32px] border border-white/10 " + (p.dark ? "bg-[#1a2a22]" : "bg-[#f3eee4] text-ink")}>
                  <div className="absolute inset-0">
                    <img src={p.image} alt={p.alt} className="h-full w-full object-cover" loading="lazy" />
                    <div className={"absolute inset-0 " + (p.dark ? "bg-gradient-to-t from-[#141f19]/90 via-[#141f19]/25 to-[#141f19]/10" : "bg-gradient-to-t from-[#141f19]/75 via-[#141f19]/10 to-transparent")} />
                  </div>
                  <div className="relative z-10 flex max-w-xl flex-col justify-end p-8 sm:p-10 lg:p-12">
                    <p className={"text-[11px] font-semibold uppercase tracking-[0.26em] " + (p.dark ? "text-[#e7d6b8]/80" : "text-[#f3e6c8]/90")}>{p.kicker}</p>
                    <h3 className="mt-4 font-display text-[clamp(2rem,4vw,4rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-parchment">{p.title}</h3>
                    <p className="mt-4 max-w-md text-base leading-8 text-sage/85">{p.body}</p>
                    <div className="mt-8 text-xs uppercase tracking-[0.2em] text-sage/55">0{i + 1} / 0{panels.length}</div>
                  </div>
                </article>
              ))}
            </motion.div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function LandingPage() {
  const reduce = useReducedMotion() ?? false;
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
              <a href="#story" className="transition-colors hover:text-parchment">Story</a>
              <a href="#cinematic" className="transition-colors hover:text-parchment">Showcase</a>
              <a href="#trust" className="transition-colors hover:text-parchment">Trust</a>
            </nav>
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
              ANDAAZ SE listens to real home cooking — Hindi, Hinglish, and all the "thoda sa" in between — and turns it into a recipe you can trust, review, and keep.
            </motion.p>
            <motion.div initial={reduce ? false : { opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.5 }} className="mt-10 flex flex-wrap items-center gap-4">
              <Link to="/app" className="group inline-flex min-h-12 items-center gap-3 rounded-full bg-[#e7d6b8] px-7 py-3 text-sm font-semibold text-[#1a2a22] transition-all duration-300 hover:bg-[#f0e4cd] hover:shadow-[0_12px_40px_rgba(0,0,0,0.3)]">
                Try ANDAAZ SE
                <ArrowRight className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-1" aria-hidden="true" />
              </Link>
              <a href="#story" className="inline-flex min-h-12 items-center gap-2 rounded-full border border-white/25 px-6 py-3 text-sm font-medium text-parchment/90 backdrop-blur-sm transition-colors hover:bg-white/10">
                <Play className="h-4 w-4" aria-hidden="true" />
                See the story
              </a>
            </motion.div>
          </div>
          <motion.div initial={reduce ? false : { opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.9, delay: 0.55 }} className="hidden lg:block">
            <div className="ml-auto max-w-md rounded-[28px] border border-white/15 bg-white/8 p-6 backdrop-blur-md">
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#e7d6b8]/80">The ANDAAZ promise</p>
              <p className="mt-4 font-display text-3xl font-semibold leading-tight text-parchment">Preserve the voice.<span className="block text-[#e7d6b8]">Prove the recipe.</span></p>
              <div className="mt-6 space-y-3 border-t border-white/10 pt-5 text-sm text-sage/85">
                <div className="flex items-start gap-3"><Quote className="mt-0.5 h-4 w-4 shrink-0 text-[#e7d6b8]" aria-hidden="true" /><p><span lang="hi" className="font-devanagari text-parchment">"thoda sa ghee"</span> <span className="text-sage/70">→</span> kept honest, never guessed as grams.</p></div>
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

      {/* Sticky stacking cinematic sequence */}
      <div id="story"><StickyStackSection /></div>

      {/* How it works */}
      <section id="how-it-works" className="bg-[#1a2a22] px-5 py-20 sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:items-end">
            <Reveal>
              <SectionLabel light>How it works</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance">From video<span className="block text-[#e7d6b8]">to a recipe you can trust.</span></h2>
            </Reveal>
            <Reveal delay={0.1}>
              <p className="max-w-2xl text-lg leading-9 text-sage/75">Not a black box. Not a guess. A clear path from what was cooked to what gets written down — with evidence at every step.</p>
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
        </div>
      </section>

      {/* Horizontal cinematic showcase */}
      <HorizontalShowcase />

      {/* Ingredient exploded showcase */}
      <section id="showcase" className="relative overflow-hidden bg-[#f3eee4] px-5 py-20 text-ink sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:items-end">
            <Reveal>
              <SectionLabel>Ingredient intelligence</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance text-forest">See what goes in.<span className="block text-terracotta">Know what was proven.</span></h2>
            </Reveal>
            <Reveal delay={0.1}>
              <p className="max-w-2xl text-lg leading-9 text-ink-muted">Every ingredient carries its story — what was seen, what was said, and what still needs your confirmation. No silent guesses. No fake grams.</p>
            </Reveal>
          </div>
          <div className="mt-14 grid gap-8 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] xl:items-start">
            <Reveal className="min-w-0">
              <div className="rounded-[32px] border border-forest/10 bg-[#1a2a22] p-3 shadow-[0_20px_70px_rgba(37,76,61,0.18)] sm:p-4">
                <div className="mb-3 flex items-center justify-between gap-4 px-2 pt-2">
                  <div><p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-[#e7d6b8]/75">Exploded view</p><p className="mt-1 font-display text-2xl font-semibold text-parchment">Gajar ka Halwa</p></div>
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
                      <div className="aspect-[4/5] overflow-hidden bg-sage/30"><img src={item.src} alt={item.name} className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.04]" loading="lazy" /></div>
                      <div className="p-3"><p className="text-sm font-medium text-ink">{item.name}</p><p className="mt-0.5 text-[11px] uppercase tracking-[0.14em] text-ink-muted">{item.note}</p></div>
                    </div>
                  ))}
                </div>
              </Reveal>
              <Reveal delay={0.14}>
                <div className="rounded-[28px] border border-line bg-white p-7 shadow-sm">
                  <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-forest/70">What the recipe keeps</p>
                  <ul className="mt-5 space-y-4">
                    {[{ title: "The original moment", body: "Transcript and video evidence stay attached to the recipe." }, { title: "The honest quantity", body: "\"A little ghee\" stays approximate until you decide what it means." }, { title: "The final call", body: "You confirm, correct, or keep it unknown. Nothing is silently upgraded." }].map((item) => (
                      <li key={item.title} className="flex gap-4"><span className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sage text-forest"><CheckCircle2 className="h-3.5 w-3.5" /></span><div><p className="font-medium text-ink">{item.title}</p><p className="mt-1 text-sm leading-7 text-ink-muted">{item.body}</p></div></li>
                    ))}
                  </ul>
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
              <p className="mt-6 max-w-xl text-lg leading-9 text-ink-muted">The point isn't to sound confident. The point is to preserve a recipe the way it was really made — and be clear about what's known, what's estimated, and what's yours to decide.</p>
              <div className="mt-10 overflow-hidden rounded-[28px] border border-line bg-forest p-8 text-parchment">
                <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-sage/70">The rule</p>
                <p className="mt-4 font-display text-3xl font-semibold leading-tight">Never turn <span className="text-[#e7d6b8]" lang="hi">"thoda sa"</span> into a fake number.</p>
                <p className="mt-4 text-sm leading-7 text-sage/80">Ambiguity is preserved until evidence or you confirm it.</p>
              </div>
            </Reveal>
            <div className="grid gap-4 sm:grid-cols-2">
              {[
                { icon: Eye, title: "Preserves the original", body: "The cook's words and moments stay attached. You can see where a step came from.", tone: "bg-white" },
                { icon: ShieldCheck, title: "No silent inventions", body: "Missing or vague quantities are marked estimated or unknown — never quietly made exact.", tone: "bg-[#efe8d8]" },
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
            <h2 className="mt-6 max-w-4xl font-display text-[clamp(2.4rem,6vw,5.4rem)] font-semibold leading-[0.92] tracking-[-0.03em] text-balance text-parchment">The next family recipe<span className="block text-[#e7d6b8]">doesn't have to disappear.</span></h2>
            <p className="mt-7 max-w-2xl text-lg leading-9 text-sage/75">Turn a cooking video into a recipe you can trust — with evidence, honesty, and room for human judgment.</p>
          </Reveal>
          <Reveal delay={0.1} className="lg:pb-2">
            <Link to="/app" className="group inline-flex min-h-14 items-center gap-3 rounded-full bg-[#e7d6b8] px-8 py-4 text-base font-semibold text-[#1a2a22] transition-all duration-300 hover:bg-[#f0e4cd] hover:shadow-[0_12px_40px_rgba(0,0,0,0.3)]">
              Try ANDAAZ SE
              <ArrowRight className="h-5 w-5 transition-transform duration-300 group-hover:translate-x-1" aria-hidden="true" />
            </Link>
            <p className="mt-4 text-sm text-sage/60">Free demo • No account needed</p>
          </Reveal>
        </div>
      </section>

      <footer className="border-t border-white/10 bg-[#141f19] px-5 py-10 text-sage/75 sm:px-8 lg:px-10">
        <div className="mx-auto flex max-w-[1400px] flex-col gap-8 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-baseline gap-2 text-parchment"><span className="font-display text-2xl font-semibold tracking-tight">ANDAAZ</span><span className="rounded-full border border-parchment/20 px-2 py-0.5 text-[10px] font-semibold tracking-[0.2em] text-parchment/70">SE</span></div>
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
