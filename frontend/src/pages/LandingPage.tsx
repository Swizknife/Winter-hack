import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { motion, useReducedMotion, useScroll, useTransform, type MotionValue } from "framer-motion";
import { ArrowRight, ChevronLeft, ChevronRight, Upload, ScanSearch, FileCheck2, BadgeCheck, Play, Eye, Quote, ShieldCheck, Sparkles, CheckCircle2, X } from "lucide-react";
import { IngredientExplodedView } from "../components/ingredients/IngredientExplodedView";
import { GAJAR_HALWA_HERO, resolveIngredientImage } from "../services/ingredientImages";

const HERO_IMG = GAJAR_HALWA_HERO.url;
const HERO_ALT = GAJAR_HALWA_HERO.alt;
const SPICES_IMG = "https://images.unsplash.com/photo-1596040033229-a9821ebd058d?auto=format&fit=crop&w=1600&q=80";

const steps = [
  { icon: Upload, num: "01", title: "Upload a cooking video", body: "A real kitchen recording — Hindi, Hinglish, and all the andaza." },
  { icon: ScanSearch, num: "02", title: "AI gathers evidence", body: "Speech and visuals are tied to moments in the video." },
  { icon: FileCheck2, num: "03", title: "A recipe takes shape", body: "Ingredients, steps, and proof — structured and readable." },
  { icon: BadgeCheck, num: "04", title: "You confirm the rest", body: "Ambiguous amounts stay honest until you decide." },
];

function Reveal({ children, delay = 0, className = "" }: { children: React.ReactNode; delay?: number; className?: string }) {
  const reduce = useReducedMotion() ?? false;
  return (
    <motion.div className={className} initial={reduce ? false : { opacity: 0, y: 24 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: "-80px" }} transition={{ duration: 0.65, delay, ease: [0.22, 1, 0.36, 1] }}>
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
  { kicker: "The moment", title: "A recipe begins", titleAccent: "in a voice.", body: "Not in a cookbook. In a kitchen — where \"thoda sa\" means exactly enough.", image: HERO_IMG, alt: HERO_ALT, tone: "bg-[#1a2a22] text-parchment", accent: "text-[#e7d6b8]" },
  { kicker: "The problem", title: "Most tools lose", titleAccent: "the andaza.", body: "Handfuls and instinct can?t become fake numbers.", image: SPICES_IMG, alt: "Warm Indian spices on a dark surface", tone: "bg-[#efe8d8] text-ink", accent: "text-terracotta" },
  { kicker: "The evidence", title: "ANDAAZ keeps", titleAccent: "the proof.", body: "Every step points back to the source.", image: resolveIngredientImage("grated carrots").url, alt: "Grated carrots prepared for cooking", tone: "bg-[#254C3D] text-parchment", accent: "text-[#e7d6b8]" },
  { kicker: "The control", title: "You decide", titleAccent: "what's certain.", body: "Ambiguity stays honest until you confirm it.", image: resolveIngredientImage("ghee").url, alt: "Ghee (clarified butter)", tone: "bg-[#f7f1e6] text-ink", accent: "text-forest" },
];

function StackCardItem({ card, index, total, progress, reduce }: { card: StackCard; index: number; total: number; progress: MotionValue<number>; reduce: boolean }) {
  // N cards => N-1 transitions. Each transition gets an equal slice of scroll progress.
  const stepsCount = Math.max(1, total - 1);
  const tStart = (i: number) => i / stepsCount;
  const tEnd = (i: number) => (i + 1) / stepsCount;

  const enterStart = index === 0 ? 0 : tStart(index - 1);
  const enterEnd = index === 0 ? 0 : tEnd(index - 1);
  const coverStart = index < total - 1 ? tStart(index) : 1;
  const coverEnd = index < total - 1 ? tEnd(index) : 1;

  const enterP = (v: number) => clamp01((v - enterStart) / Math.max(0.0001, enterEnd - enterStart));
  const coverP = (v: number) => clamp01((v - coverStart) / Math.max(0.0001, coverEnd - coverStart));

  // Card 1 peeks in from below at progress 0 so motion starts immediately (no dead scroll).
  const initialY = index === 0 ? 0 : index === 1 ? 380 : 520;
  const initialScale = index === 0 ? 1 : index === 1 ? 0.84 : 0.78;
  const initialOpacity = index === 0 ? 1 : index === 1 ? 0.72 : 0.2;

  const y = useTransform(progress, (v) => {
    if (index === 0) return index === total - 1 ? 0 : -22 * coverP(v);
    const ep = enterP(v);
    const enterY = initialY * (1 - ep);
    if (v <= enterEnd) return enterY;
    if (index === total - 1) return 0;
    return -22 * coverP(v);
  });

  const scale = useTransform(progress, (v) => {
    const a = index === 0 ? 1 : initialScale + (1 - initialScale) * enterP(v);
    if (v <= enterEnd || index === total - 1) return a;
    return 1 - (1 - 0.9) * coverP(v);
  });

  const opacity = useTransform(progress, (v) => {
    if (index === 0) return 1;
    const ep = enterP(v);
    if (ep <= 0) return initialOpacity;
    if (ep >= 0.35) return 1;
    return initialOpacity + (1 - initialOpacity) * (ep / 0.35);
  });

  const overlay = useTransform(progress, (v) => (index === total - 1 ? 0 : 0.42 * coverP(v)));
  const imageScale = useTransform(progress, (v) => (index === 0 ? 1 : 1.06 - 0.06 * enterP(v)));
  const contentY = useTransform(progress, (v) => (index === 0 ? 0 : 36 * (1 - enterP(v))));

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
        <div className="relative flex flex-col justify-end overflow-hidden p-7 sm:p-10 lg:p-14">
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
  const [isDesktop, setIsDesktop] = useState(typeof window !== "undefined" ? window.innerWidth >= 1024 : true);
  useLayoutEffect(() => {
    const onResize = () => setIsDesktop(window.innerWidth >= 1024);
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end end"] });
  const pin = !reduce && isDesktop;
  const staticImage = SPICES_IMG;
  const staticAlt = "Indian spices and ingredients, editorial food photograph";

  return (
    <section ref={ref} className="relative bg-[#f4efe5]" style={pin ? { height: `${(stackCards.length - 1) * 100 + 100}vh` } : undefined} aria-label="Story cards">
      {!pin ? (
        <div className="mx-auto max-w-[1400px] px-5 py-20 sm:px-8 lg:px-10">
          <div className="mb-10 max-w-2xl">
            <SectionLabel>The story</SectionLabel>
            <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.2rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-forest">A recipe is more <span className="text-terracotta">than numbers.</span></h2>
          </div>
          <div className="grid gap-8 lg:grid-cols-[minmax(0,0.42fr)_minmax(0,0.58fr)] lg:items-start">
            <div className="overflow-hidden rounded-[28px] border border-line/60 bg-[#ddd3c2] shadow-[0_18px_60px_rgba(20,31,25,0.10)]">
              <div className="aspect-[4/5] sm:aspect-[5/6]">
                <img src={staticImage} alt={staticAlt} className="h-full w-full object-cover" loading="lazy" />
              </div>
            </div>
            <div className="space-y-6">
              {stackCards.map((card, i) => <StackCardItem key={i} card={card} index={i} total={stackCards.length} progress={scrollYProgress} reduce={true} />)}
            </div>
          </div>
        </div>
      ) : (
        <div className="sticky top-0 flex h-[100svh] items-center overflow-hidden px-6 py-8 lg:px-10">
          <div className="mx-auto grid w-full max-w-[1480px] grid-cols-[minmax(0,0.42fr)_minmax(0,0.58fr)] items-end gap-8 xl:gap-12">
            <div className="self-end">
              <div className="mb-6 max-w-md">
                <SectionLabel>The story</SectionLabel>
                <h2 className="mt-5 font-display text-[clamp(2rem,3.2vw,3.6rem)] font-semibold leading-[0.96] tracking-[-0.03em] text-forest text-balance">A recipe is more <span className="text-terracotta">than numbers.</span></h2>
              </div>
              <div className="overflow-hidden rounded-[30px] border border-[#d8ccb8] bg-[#ddd3c2] shadow-[0_24px_80px_rgba(20,31,25,0.12)]">
                <div className="aspect-[4/5] max-h-[68svh]">
                  <img src={staticImage} alt={staticAlt} className="h-full w-full object-cover" loading="eager" />
                </div>
              </div>
            </div>
            <div className="min-w-0 pb-2">
              <div className="relative ml-auto h-[min(68svh,700px)] w-full max-w-[860px]">
                {stackCards.map((card, i) => <StackCardItem key={i} card={card} index={i} total={stackCards.length} progress={scrollYProgress} reduce={false} />)}
              </div>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

/* ---------- Visual showcase carousel (Bihar Pass-inspired) ---------- */
type ShowcaseSlide = {
  kicker: string;
  title: string;
  note: string;
  image: string;
  alt: string;
  badge: string;
  previewTitle: string;
  previewBody: string;
};

const slides: ShowcaseSlide[] = [
  {
    kicker: "The dish",
    title: "Gajar ka Halwa",
    note: "A winter classic, captured with care.",
    image: HERO_IMG,
    alt: HERO_ALT,
    badge: "Recipe video",
    previewTitle: "From video to recipe",
    previewBody: "Watch a real cook. ANDAAZ turns it into a recipe you can trust — with evidence, not guesses.",
  },
  {
    kicker: "The base",
    title: "Carrots, slow-cooked",
    note: "The color, texture, and patience behind the dish.",
    image: resolveIngredientImage("grated carrots").url,
    alt: "Grated carrots prepared for gajar ka halwa",
    badge: "Ingredient",
    previewTitle: "Seen in the video",
    previewBody: "Ingredients are picked up from what’s said and shown — then linked back to the source.",
  },
  {
    kicker: "The richness",
    title: "Ghee in the pan",
    note: "A small moment that changes everything.",
    image: resolveIngredientImage("ghee").url,
    alt: "Ghee (clarified butter)",
    badge: "Kitchen moment",
    previewTitle: "“Thoda sa ghee” stays honest",
    previewBody: "When a quantity is vague, ANDAAZ keeps it vague until you confirm it.",
  },
  {
    kicker: "The aroma",
    title: "Cardamom & warmth",
    note: "The finishing notes that make it home.",
    image: resolveIngredientImage("cardamom").url,
    alt: "Green cardamom pods",
    badge: "Detail",
    previewTitle: "Small details, preserved",
    previewBody: "Aroma cues and finishing touches don’t get lost in translation.",
  },
  {
    kicker: "The masala",
    title: "Spice, color, memory",
    note: "Indian cooking is felt as much as measured.",
    image: SPICES_IMG,
    alt: "Indian spices on a dark surface",
    badge: "Mood",
    previewTitle: "Built for real Indian kitchens",
    previewBody: "Hindi, Hinglish, and andaza — understood with respect for how people actually cook.",
  },
];

function CarouselShowcase() {
  const reduce = useReducedMotion() ?? false;
  const [active, setActive] = useState(0);
  const [preview, setPreview] = useState<ShowcaseSlide | null>(null);
  const touchStartX = useRef<number | null>(null);
  const [paused, setPaused] = useState(false);
  const count = slides.length;

  const go = (dir: number) => setActive((i) => (i + dir + count) % count);
  const goTo = (i: number) => setActive(((i % count) + count) % count);

  useEffect(() => {
    if (reduce || preview || paused) return;
    const id = window.setInterval(() => setActive((i) => (i + 1) % count), 4200);
    return () => window.clearInterval(id);
  }, [reduce, preview, paused, count]);

  useEffect(() => {
    if (!preview) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setPreview(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [preview]);

  const onTouchStart = (e: React.TouchEvent) => { touchStartX.current = e.touches[0]?.clientX ?? null; };
  const onTouchEnd = (e: React.TouchEvent) => {
    const start = touchStartX.current;
    const end = e.changedTouches[0]?.clientX ?? null;
    touchStartX.current = null;
    if (start == null || end == null) return;
    const dx = end - start;
    if (Math.abs(dx) > 40) go(dx < 0 ? 1 : -1);
  };

  const cardStyle = (offset: number): React.CSSProperties => {
    // offset: 0 = active, -1 left, 1 right, others hidden-ish
    const abs = Math.abs(offset);
    const isActive = offset === 0;
    const x = offset * 58; // percent shift
    const scale = isActive ? 1 : abs === 1 ? 0.82 : 0.68;
    const opacity = isActive ? 1 : abs === 1 ? 0.55 : 0;
    const z = isActive ? 30 : abs === 1 ? 20 : 10;
    return {
      transform: `translateX(${x}%) scale(${scale})`,
      opacity,
      zIndex: z,
      transition: reduce ? "none" : "transform 650ms cubic-bezier(0.22,1,0.36,1), opacity 500ms ease",
      pointerEvents: abs > 1 ? "none" : "auto",
    };
  };

  const visibleOffsets = [-1, 0, 1];

  return (
    <section className="overflow-hidden bg-[#141f19] px-5 py-20 text-parchment sm:px-8 sm:py-28 lg:px-10" aria-label="Visual showcase">
      <div className="mx-auto max-w-[1400px]">
        <div className="flex flex-col gap-6 md:flex-row md:items-end md:justify-between">
          <Reveal>
            <SectionLabel light>Visual showcase</SectionLabel>
            <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance">
              Real food.
              <span className="block text-[#e7d6b8]">Real moments.</span>
            </h2>
          </Reveal>
          <Reveal delay={0.08} className="md:max-w-sm md:pb-2">
            <p className="text-base leading-8 text-sage/75">A closer look at the dish, the ingredients, and the evidence behind every recipe.</p>
          </Reveal>
        </div>

        <div className="relative mt-12" onTouchStart={onTouchStart} onTouchEnd={onTouchEnd} onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)} onFocus={() => setPaused(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setPaused(false); }} onKeyDown={(e) => { if (e.key === 'ArrowLeft') { e.preventDefault(); go(-1); } if (e.key === 'ArrowRight') { e.preventDefault(); go(1); } }} tabIndex={0} role="region" aria-roledescription="carousel" aria-label="Food showcase carousel">
          <div className="relative mx-auto h-[420px] max-w-[1120px] sm:h-[500px] lg:h-[600px]">
            {visibleOffsets.map((offset) => {
              const index = (active + offset + count) % count;
              const slide = slides[index];
              if (!slide) return null;
              const isActive = offset === 0;
              return (
                <div key={`${index}-${offset}`} className="absolute inset-0 flex items-center justify-center" style={cardStyle(offset)} aria-hidden={!isActive}>
                  <article className="relative h-full w-[min(86vw,760px)] overflow-hidden rounded-[30px] border border-white/10 bg-[#1f2b24] shadow-[0_30px_100px_rgba(0,0,0,0.35)]">
                    <img src={slide.image} alt={slide.alt} className="absolute inset-0 h-full w-full object-cover" loading={isActive ? "eager" : "lazy"} />
                    <div className="absolute inset-0 bg-gradient-to-t from-[#141f19] via-[#141f19]/25 to-transparent" />
                    <div className="absolute inset-0 bg-gradient-to-r from-[#141f19]/35 to-transparent" />
                    <div className="absolute left-5 top-5 sm:left-7 sm:top-7">
                      <span className="inline-flex items-center rounded-full border border-white/20 bg-black/20 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.2em] text-parchment/90 backdrop-blur-sm">{slide.badge}</span>
                    </div>
                    {isActive && (
                      <button
                        type="button"
                        onClick={() => setPreview(slide)}
                        className="absolute right-5 top-5 inline-flex h-12 w-12 items-center justify-center rounded-full border border-white/20 bg-black/25 text-parchment backdrop-blur-sm transition-transform duration-300 hover:scale-105 hover:bg-black/35 sm:right-7 sm:top-7"
                        aria-label={`Preview: ${slide.title}`}
                      >
                        <Play className="ml-0.5 h-5 w-5" aria-hidden="true" />
                      </button>
                    )}
                    <div className="absolute inset-x-0 bottom-0 p-6 sm:p-8 lg:p-10">
                      <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-[#e7d6b8]/80">{slide.kicker}</p>
                      <h3 className="mt-3 font-display text-[clamp(2rem,4.5vw,3.8rem)] font-semibold leading-[0.95] tracking-[-0.02em] text-parchment">{slide.title}</h3>
                      <p className="mt-3 max-w-lg text-sm leading-7 text-sage/80 sm:text-base">{slide.note}</p>
                    </div>
                  </article>
                </div>
              );
            })}
          </div>

          <div className="mt-8 flex items-center justify-center gap-4 sm:gap-6">
            <button type="button" onClick={() => go(-1)} className="inline-flex h-12 w-12 items-center justify-center rounded-full border border-white/15 bg-white/[0.03] text-parchment transition-colors hover:bg-white/10" aria-label="Previous slide">
              <ChevronLeft className="h-5 w-5" aria-hidden="true" />
            </button>
            <div className="flex items-center gap-2" aria-label="Slide position">
              {slides.map((s, i) => (
                <button
                  key={s.title}
                  type="button"
                  onClick={() => goTo(i)}
                  aria-label={`Go to slide ${i + 1}`}
                  aria-current={i === active ? "true" : undefined}
                  className={`h-2.5 rounded-full transition-all duration-300 ${i === active ? "w-8 bg-[#e7d6b8]" : "w-2.5 bg-white/25 hover:bg-white/45"}`}
                />
              ))}
            </div>
            <button type="button" onClick={() => go(1)} className="inline-flex h-12 w-12 items-center justify-center rounded-full border border-white/15 bg-white/[0.03] text-parchment transition-colors hover:bg-white/10" aria-label="Next slide">
              <ChevronRight className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {preview && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#141f19]/70 p-5 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label={preview.previewTitle} onClick={() => setPreview(null)}>
          <div className="relative w-full max-w-3xl overflow-hidden rounded-[28px] border border-white/10 bg-[#1a2a22] shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="relative aspect-[16/9] bg-black/30">
              <img src={preview.image} alt={preview.alt} className="h-full w-full object-cover" />
              <div className="absolute inset-0 bg-gradient-to-t from-[#1a2a22] via-[#1a2a22]/20 to-transparent" />
              <div className="absolute inset-0 flex items-center justify-center">
                <div className="flex h-16 w-16 items-center justify-center rounded-full border border-white/25 bg-black/30 text-parchment backdrop-blur-sm">
                  <Play className="ml-1 h-7 w-7" aria-hidden="true" />
                </div>
              </div>
              <button type="button" onClick={() => setPreview(null)} className="absolute right-4 top-4 inline-flex h-10 w-10 items-center justify-center rounded-full bg-black/35 text-parchment hover:bg-black/50" aria-label="Close preview">
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            <div className="p-7 sm:p-8">
              <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-[#e7d6b8]/75">{preview.kicker}</p>
              <h3 className="mt-3 font-display text-3xl font-semibold text-parchment">{preview.previewTitle}</h3>
              <p className="mt-3 max-w-2xl text-base leading-8 text-sage/80">{preview.previewBody}</p>
              <Link to="/app" className="mt-6 inline-flex min-h-11 items-center gap-2 rounded-full bg-[#e7d6b8] px-6 py-3 text-sm font-semibold text-[#1a2a22] transition-colors hover:bg-[#f0e4cd]">
                Try it in ANDAAZ SE <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>
          </div>
        </div>
      )}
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
              <a href="#showcase" className="transition-colors hover:text-parchment">Showcase</a>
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
          <img src={HERO_IMG} alt={HERO_ALT} className="h-full w-full object-cover" decoding="async" />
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
              Real Indian cooking, captured with evidence — not guesses.
            </motion.p>
            <motion.div initial={reduce ? false : { opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, delay: 0.5 }} className="mt-10 flex flex-wrap items-center gap-4">
              <Link to="/app" className="group inline-flex min-h-12 items-center gap-3 rounded-full bg-[#e7d6b8] px-7 py-3 text-sm font-semibold text-[#1a2a22] transition-all duration-300 hover:bg-[#f0e4cd] hover:shadow-[0_12px_40px_rgba(0,0,0,0.3)]">
                Try ANDAAZ SE
                <ArrowRight className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-1" aria-hidden="true" />
              </Link>
              <a href="#showcase" className="inline-flex min-h-12 items-center gap-2 rounded-full border border-white/25 px-6 py-3 text-sm font-medium text-parchment/90 backdrop-blur-sm transition-colors hover:bg-white/10">
                <Play className="h-4 w-4" aria-hidden="true" />
                See the showcase
              </a>
            </motion.div>
          </div>
          <motion.div initial={reduce ? false : { opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.9, delay: 0.55 }} className="hidden lg:block">
            <div className="ml-auto max-w-md rounded-[28px] border border-white/15 bg-white/8 p-6 backdrop-blur-md">
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[#e7d6b8]/80">The ANDAAZ promise</p>
              <p className="mt-4 font-display text-3xl font-semibold leading-tight text-parchment">Preserve the voice.<span className="block text-[#e7d6b8]">Prove the recipe.</span></p>
              <div className="mt-6 space-y-3 border-t border-white/10 pt-5 text-sm text-sage/85">
                <div className="flex items-start gap-3"><Quote className="mt-0.5 h-4 w-4 shrink-0 text-[#e7d6b8]" aria-hidden="true" /><p><span lang="hi" className="font-devanagari text-parchment">"thoda sa ghee"</span> <span className="text-sage/70">→</span> never guessed as grams.</p></div>
                <div className="flex items-start gap-3"><Eye className="mt-0.5 h-4 w-4 shrink-0 text-[#e7d6b8]" aria-hidden="true" /><p>Every claim links back to the video.</p></div>
              </div>
            </div>
          </motion.div>
        </motion.div>
      </section>

      {/* Sticky stacking cinematic sequence */}
      <div id="story" className="relative">
        <div className="pointer-events-none absolute inset-x-0 top-0 z-20 h-24 bg-gradient-to-b from-[#141f19]/18 to-transparent" aria-hidden="true" />
        <StickyStackSection />
      </div>

      {/* Visual showcase carousel */}
      <div id="showcase"><CarouselShowcase /></div>

      {/* How it works */}
      <section id="how-it-works" className="bg-[#1a2a22] px-5 py-20 sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:items-end">
            <Reveal>
              <SectionLabel light>How it works</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance">From video<span className="block text-[#e7d6b8]">to trusted recipe.</span></h2>
            </Reveal>
            <Reveal delay={0.1}>
              <p className="max-w-xl text-lg leading-9 text-sage/75">A clear path from what was cooked to what gets written down.</p>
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

      {/* Ingredient exploded showcase */}
      <section className="relative overflow-hidden bg-[#f3eee4] px-5 py-20 text-ink sm:px-8 sm:py-28 lg:px-10">
        <div className="mx-auto max-w-[1400px]">
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:items-end">
            <Reveal>
              <SectionLabel>Ingredient intelligence</SectionLabel>
              <h2 className="mt-6 font-display text-[clamp(2.2rem,5vw,4.6rem)] font-semibold leading-[0.95] tracking-[-0.03em] text-balance text-forest">See what goes in.<span className="block text-terracotta">Know what’s proven.</span></h2>
            </Reveal>
            <Reveal delay={0.1}>
              <p className="max-w-xl text-lg leading-9 text-ink-muted">Every ingredient shows what was seen, what was said, and what still needs you.</p>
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
                  <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-forest/70">What stays honest</p>
                  <ul className="mt-5 space-y-4">
                    {[{ title: "Original moment", body: "Transcript and video evidence stay attached." }, { title: "No fake precision", body: "“A little ghee” stays approximate until you confirm it." }, { title: "Your final call", body: "You confirm, correct, or keep it unknown." }].map((item) => (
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
              <p className="mt-6 max-w-xl text-lg leading-9 text-ink-muted">Known, estimated, or yours to decide — clearly labeled, never guessed.</p>
              <div className="mt-10 overflow-hidden rounded-[28px] border border-line bg-forest p-8 text-parchment">
                <p className="text-[11px] font-semibold uppercase tracking-[0.24em] text-sage/70">The rule</p>
                <p className="mt-4 font-display text-3xl font-semibold leading-tight">Never turn <span className="text-[#e7d6b8]" lang="hi">"thoda sa"</span> into a fake number.</p>
                <p className="mt-4 text-sm leading-7 text-sage/80">Ambiguity stays until evidence or you confirm it.</p>
              </div>
            </Reveal>
            <div className="grid gap-4 sm:grid-cols-2">
              {[
                { icon: Eye, title: "Evidence you can see", body: "Words and moments stay attached to the recipe.", tone: "bg-white" },
                { icon: ShieldCheck, title: "No silent inventions", body: "Vague quantities stay estimated or unknown — never faked.", tone: "bg-[#efe8d8]" },
                { icon: Quote, title: "The original voice", body: "Transcript quotes and timestamps make it explain itself.", tone: "bg-white" },
                { icon: Sparkles, title: "You stay in control", body: "Review, correct, confirm, then save.", tone: "bg-sage/70" },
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
            <h2 className="mt-6 max-w-4xl font-display text-[clamp(2.4rem,6vw,5.4rem)] font-semibold leading-[0.92] tracking-[-0.03em] text-balance text-parchment">The next family recipe<span className="block text-[#e7d6b8]">doesn’t have to disappear.</span></h2>
            <p className="mt-7 max-w-xl text-lg leading-9 text-sage/75">Preserve it with evidence, honesty, and your judgment.</p>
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
