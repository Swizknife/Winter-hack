import { useMemo, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { ExternalLink, Info } from "lucide-react";
import { resolveIngredientImage, GAJAR_HALWA_HERO } from "../../services/ingredientImages";
import { StatusLabel } from "../StatusLabel";
import { cn } from "../../lib/cn";

export type ExplodedIngredient = {
  id: string;
  name: string;
  display: string;
  status: "observed" | "estimated" | "confirmed" | "unknown";
  notes?: string;
};

type Pos = { x: number; y: number; lx: number; ly: number; anchor: "left" | "right" | "bottom" };

const POSITIONS: Pos[] = [
  { x: 250, y: 175, lx: 40,  ly: 55,  anchor: "left" },   // carrots (top-left)
  { x: 650, y: 175, lx: 700, ly: 55,  anchor: "right" },  // milk (top-right)
  { x: 210, y: 340, lx: 40,  ly: 300, anchor: "left" },   // ghee (mid-left)
  { x: 690, y: 340, lx: 700, ly: 300, anchor: "right" },  // sugar (mid-right)
  { x: 250, y: 500, lx: 40,  ly: 520, anchor: "left" },   // cardamom (bottom-left)
  { x: 650, y: 500, lx: 700, ly: 520, anchor: "right" },  // cashews (bottom-right)
  { x: 450, y: 585, lx: 450, ly: 640, anchor: "bottom" }, // almonds (bottom-center)
];

const CARD_W = 170;
const CARD_H = 74;

export function IngredientExplodedView({
  ingredients,
  title,
  selectedId,
  onSelect,
}: {
  ingredients: ExplodedIngredient[];
  title: string;
  selectedId?: string | null;
  onSelect?: (id: string) => void;
}) {
  const reduce = useReducedMotion();
  const [internal, setInternal] = useState<string | null>(ingredients[0]?.id ?? null);
  const selected = selectedId !== undefined ? selectedId : internal;
  const setSelected = (id: string) => { setInternal(id); onSelect?.(id); };
  const items = ingredients.slice(0, 7);
  const selectedItem = items.find((i) => i.id === selected) ?? items[0];
  const images = useMemo(() => new Map(items.map((i) => [i.id, resolveIngredientImage(i.name)])), [items]);
  const hero = GAJAR_HALWA_HERO;

  return (
    <div className="rounded-[32px] border border-forest/10 bg-[#1f4235] text-parchment shadow-card overflow-hidden">
      <div className="px-6 pt-6 sm:px-8 sm:pt-8">
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-sage/75">Signature ingredient view</p>
        <h2 className="mt-2 font-display text-3xl sm:text-4xl font-semibold text-balance">What goes into {title}</h2>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-sage/80">
          A real-photo exploded composition: the finished dish at the center, each ingredient pulled apart with frontend-drawn connectors and labels.
          Select an ingredient to inspect evidence and highlight where it appears in the steps.
        </p>
      </div>

      <div className="grid gap-0 xl:grid-cols-[minmax(0,1.65fr)_minmax(0,0.85fr)]">
        <div className="p-3 sm:p-6">
          <svg viewBox="0 0 900 730" className="w-full h-auto" role="img" aria-label={"Exploded ingredient composition for " + title}>
            <defs>
              <radialGradient id="bgGlow" cx="50%" cy="45%" r="45%">
                <stop offset="0%" stopColor="#F3DFC6" stopOpacity="0.22" />
                <stop offset="100%" stopColor="#F3DFC6" stopOpacity="0" />
              </radialGradient>
              <filter id="softShadow" x="-10%" y="-10%" width="130%" height="140%">
                <feDropShadow dx="0" dy="8" stdDeviation="10" floodColor="#000" floodOpacity="0.28" />
              </filter>
              <filter id="cardShadow" x="-10%" y="-10%" width="130%" height="150%">
                <feDropShadow dx="0" dy="4" stdDeviation="5" floodColor="#000" floodOpacity="0.22" />
              </filter>
              <clipPath id="heroClip"><circle cx="450" cy="345" r="150" /></clipPath>
              <clipPath id="heroClipInner"><circle cx="450" cy="345" r="142" /></clipPath>
              {items.map((ing) => (
                <clipPath key={"c-"+ing.id} id={"clip-"+ing.id}>
                  <rect x="8" y="10" width="54" height="54" rx="12" />
                </clipPath>
              ))}
            </defs>

            {/* background glow */}
            <ellipse cx="450" cy="345" rx="280" ry="240" fill="url(#bgGlow)" />
            {!reduce && (
              <motion.ellipse cx="450" cy="345" rx="210" ry="180" fill="none" stroke="#D8C9A7" strokeOpacity="0.18" strokeWidth="1" strokeDasharray="6 10"
                animate={{ rotate: 360 }} transition={{ duration: 60, repeat: Infinity, ease: "linear" }} style={{ originX: "450px", originY: "345px" }} />
            )}

            {/* connector lines behind hero */}
            {items.map((ing, i) => {
              const pos = POSITIONS[i] ?? POSITIONS[POSITIONS.length - 1]!;
              const isSel = selected === ing.id;
              const cardCx = pos.anchor === "right" ? pos.lx - CARD_W : pos.anchor === "bottom" ? pos.lx : pos.lx + CARD_W;
              const cardCy = pos.anchor === "bottom" ? pos.ly : pos.ly + CARD_H / 2;
              const dx = 450 - cardCx;
              const dy = 345 - cardCy;
              const len = Math.sqrt(dx*dx+dy*dy) || 1;
              const endX = 450 - (dx/len) * 155;
              const endY = 345 - (dy/len) * 155;
              const startX = cardCx + (dx/len) * 10;
              const startY = cardCy + (dy/len) * 10;
              const midX = (startX + endX) / 2;
              const midY = (startY + endY) / 2 - (pos.anchor === "bottom" ? 0 : 18);
              return (
                <g key={"line-"+ing.id}>
                  <path d={"M "+startX+" "+startY+" Q "+midX+" "+midY+" "+endX+" "+endY}
                    fill="none" stroke={isSel ? "#F2D9C7" : "#D8C9A7"} strokeWidth={isSel ? 2.2 : 1.1}
                    strokeDasharray={isSel ? "0" : "5 5"} opacity={isSel ? 1 : 0.55} />
                  <circle cx={endX} cy={endY} r={isSel ? 5 : 3.5} fill={isSel ? "#F2D9C7" : "#D8C9A7"} />
                  {!reduce && isSel && <motion.circle cx={endX} cy={endY} r={10} fill="none" stroke="#F2D9C7" strokeWidth="1" initial={{ opacity: 0.9, scale: 0.7 }} animate={{ opacity: 0, scale: 1.8 }} transition={{ duration: 1.2, repeat: Infinity }} />}
                </g>
              );
            })}

            {/* center dish (real photo) */}
            <g filter="url(#softShadow)">
              <circle cx="450" cy="345" r="154" fill="#F4EBDD" />
              <circle cx="450" cy="345" r="150" fill="#D9C7A7" />
              <image href={hero.url} x="300" y="195" width="300" height="300" preserveAspectRatio="xMidYMid slice" clipPath="url(#heroClip)" />
              <circle cx="450" cy="345" r="150" fill="none" stroke="#F4EBDD" strokeWidth="4" />
              <circle cx="450" cy="345" r="154" fill="none" stroke="rgba(255,255,255,0.25)" strokeWidth="1" />
            </g>
            {/* center label */}
            <g>
              <rect x="360" y="470" width="180" height="34" rx="17" fill="rgba(37,76,61,0.88)" stroke="rgba(244,235,221,0.35)" />
              <text x="450" y="492" textAnchor="middle" fontSize="13" fontFamily="Fraunces, Georgia, serif" fontWeight="600" fill="#F4EBDD">Gajar ka Halwa</text>
            </g>

            {/* ingredient nodes */}
            {items.map((ing, i) => {
              const pos = POSITIONS[i] ?? POSITIONS[POSITIONS.length - 1]!;
              const isSel = selected === ing.id;
              const img = images.get(ing.id);
              const cardX = pos.anchor === "right" ? pos.lx - CARD_W : pos.anchor === "bottom" ? pos.lx - CARD_W / 2 : pos.lx;
              const cardY = pos.ly;
              return (
                <g key={ing.id} transform={"translate("+cardX+","+cardY+")"} onClick={() => setSelected(ing.id)}
                  style={{ cursor: "pointer" }} tabIndex={0} role="button" aria-label={"Select " + ing.name} aria-pressed={isSel}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(ing.id); } }}>
                  <motion.g initial={false} animate={{ scale: isSel ? 1.04 : 1, y: isSel ? -2 : 0 }} transition={{ duration: 0.18 }}>
                    <rect x="0" y="0" width={CARD_W} height={CARD_H} rx="18" fill={isSel ? "#FFF9F2" : "#FBF8F1"}
                      stroke={isSel ? "#F2D9C7" : "rgba(220,214,200,0.75)"} strokeWidth={isSel ? 2.5 : 1} filter="url(#cardShadow)" />
                    <image href={img?.url} x="8" y="10" width="54" height="54" preserveAspectRatio="xMidYMid slice" clipPath={"url(#clip-"+ing.id+")"} />
                    <rect x="8" y="10" width="54" height="54" rx="12" fill="none" stroke="rgba(0,0,0,0.06)" />
                    <text x="70" y="30" fontSize="12" fontFamily="Inter, system-ui, sans-serif" fontWeight="700" fill="#202F28">{truncate(ing.name, 14)}</text>
                    <text x="70" y="48" fontSize="9.5" fontFamily="Inter, system-ui, sans-serif" fill="#5C5A55">{truncate(ing.display, 18)}</text>
                    <circle cx={CARD_W - 12} cy="12" r="5" fill={statusColor(ing.status)} />
                    <title>{ing.name}: {ing.display} ({ing.status})</title>
                  </motion.g>
                </g>
              );
            })}

            <text x="450" y="718" textAnchor="middle" fontSize="11" fontFamily="Inter, system-ui, sans-serif" fill="#D8C9A7" opacity="0.8">
              Real ingredient photos ? frontend SVG connectors & labels ? tap to inspect
            </text>
          </svg>
        </div>

        <div className="border-t border-white/10 p-5 sm:p-6 xl:border-l xl:border-t-0">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-sage/70">Selected ingredient</p>
          {selectedItem && (
            <motion.div key={selectedItem.id} initial={reduce ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="mt-4">
              <div className="overflow-hidden rounded-2xl border border-white/10 bg-white/5">
                <div className="aspect-[4/3] bg-white/5">
                  <img src={images.get(selectedItem.id)?.url} alt={images.get(selectedItem.id)?.alt ?? selectedItem.name}
                    className="h-full w-full object-cover" loading="lazy"
                    onError={(e) => { (e.currentTarget as HTMLImageElement).src = placeholderDataUrl(selectedItem.name); }} />
                </div>
                <div className="p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h3 className="font-display text-2xl font-semibold text-parchment">{selectedItem.name}</h3>
                      <p className="mt-1 text-sm text-sage/80">{selectedItem.display}</p>
                    </div>
                    <StatusLabel status={selectedItem.status} className="bg-white/10 border-white/20 text-parchment" />
                  </div>
                  {selectedItem.notes && <p className="mt-3 text-sm leading-6 text-sage/80">{selectedItem.notes}</p>}
                  <div className="mt-4 rounded-xl bg-black/15 p-3 text-xs text-sage/75">
                    <div className="flex items-center gap-1.5 font-medium text-sage/90"><Info className="h-3.5 w-3.5" />Image source</div>
                    <p className="mt-1">{images.get(selectedItem.id)?.attribution.author ?? "Curated photo"} ? {images.get(selectedItem.id)?.attribution.license}</p>
                    {images.get(selectedItem.id)?.attribution.sourceUrl && <a href={images.get(selectedItem.id)?.attribution.sourceUrl} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 underline decoration-white/30 underline-offset-2 hover:text-white">Source <ExternalLink className="h-3 w-3" /></a>}
                  </div>
                </div>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-2">
                {items.map((ing) => (
                  <button key={ing.id} type="button" onClick={() => setSelected(ing.id)} className={cn("flex items-center gap-2 rounded-xl border px-3 py-2 text-left text-xs transition-colors", selected === ing.id ? "border-[#F2D9C7]/50 bg-white/10 text-parchment" : "border-white/10 bg-transparent text-sage/75 hover:bg-white/5")}>
                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: statusColor(ing.status) }} />
                    <span className="truncate">{ing.name}</span>
                  </button>
                ))}
              </div>
            </motion.div>
          )}
        </div>
      </div>

      <div className="border-t border-white/10 px-6 py-4 sm:px-8">
        <p className="text-[11px] leading-5 text-sage/65">
          Demo note: the central dish photo is a verified Gajar ka Halwa image (Wikimedia Commons, see source). Ingredient photos are curated Unsplash/Pexels images (free licenses) with attribution. The exploded layout, connector lines, and labels are frontend-rendered SVG/HTML. No amounts are invented ? uncertain values remain marked as estimated/unknown.
        </p>
      </div>
    </div>
  );
}

function truncate(s: string, n: number) { return s.length > n ? s.slice(0, n - 1) + "?" : s; }
function statusColor(status: string) {
  if (status === "confirmed") return "#86C98A";
  if (status === "observed") return "#D8C9A7";
  if (status === "estimated") return "#F2B36D";
  return "#D9D2C6";
}
function placeholderDataUrl(name: string) {
  const initials = name.split(/\s+/).slice(0,2).map(w=>w[0]?.toUpperCase()??"").join("");
  const svg = "<svg xmlns='http://www.w3.org/2000/svg' width='400' height='400'><rect width='400' height='400' fill='%23E9EFE6'/><text x='200' y='210' text-anchor='middle' font-size='64' font-family='Georgia' fill='%23254C3D'>"+initials+"</text></svg>";
  return "data:image/svg+xml;charset=UTF-8," + encodeURIComponent(svg);
}
