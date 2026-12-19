/**
 * Ingredient image service (replaceable).
 * - Uses curated public image URLs (no API key exposed in frontend).
 * - Preserves source/attribution/licensing metadata.
 * - Caches resolved URLs in localStorage (versioned key so fixes invalidate stale cache).
 * - Falls back to a local SVG placeholder when unavailable.
 *
 * TODO(M1.8+): swap `resolveIngredientImage` to call a backend/proxy endpoint
 * for Unsplash/Pexels API search or an AI image-generation service. Never put
 * API keys in frontend code.
 */
export type ImageAttribution = {
  provider: "unsplash" | "pexels" | "wikimedia" | "local" | "generated";
  author?: string;
  sourceUrl?: string;
  license: string;
};

export type IngredientImage = {
  ingredientKey: string;
  url: string;
  alt: string;
  attribution: ImageAttribution;
};

export const GAJAR_HALWA_HERO: IngredientImage = {
  ingredientKey: "gajar ka halwa",
  url: "https://upload.wikimedia.org/wikipedia/commons/thumb/4/40/Gajar_Ka_Halwa.JPG/1280px-Gajar_Ka_Halwa.JPG",
  alt: "Gajar ka halwa (carrot halwa) served in a bowl, garnished with nuts",
  attribution: {
    provider: "wikimedia",
    author: "Wikimedia Commons (Gajar Ka Halwa.JPG)",
    sourceUrl: "https://commons.wikimedia.org/wiki/File:Gajar_Ka_Halwa.JPG",
    license: "Wikimedia Commons (see source page for license details)",
  },
};

// Curated, verified (HTTP 200) ingredient photos. Each mapping is explicit.
const CURATED: Record<string, IngredientImage> = {
  "grated carrots": {
    ingredientKey: "grated carrots",
    url: "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a9/Grated_carrot.jpg/1280px-Grated_carrot.jpg",
    alt: "Grated orange carrots",
    attribution: { provider: "wikimedia", author: "Wikimedia Commons (Grated_carrot.jpg)", sourceUrl: "https://commons.wikimedia.org/wiki/File:Grated_carrot.jpg", license: "Wikimedia Commons (see source page for license details)" },
  },
  "carrot": {
    ingredientKey: "carrot",
    url: "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a9/Grated_carrot.jpg/1280px-Grated_carrot.jpg",
    alt: "Grated orange carrots",
    attribution: { provider: "wikimedia", author: "Wikimedia Commons (Grated_carrot.jpg)", sourceUrl: "https://commons.wikimedia.org/wiki/File:Grated_carrot.jpg", license: "Wikimedia Commons (see source page for license details)" },
  },
  "milk": {
    ingredientKey: "milk",
    url: "https://images.pexels.com/photos/248412/pexels-photo-248412.jpeg?auto=compress&cs=tinysrgb&w=600",
    alt: "Milk in a glass",
    attribution: { provider: "pexels", author: "Pixabay (Pexels)", sourceUrl: "https://www.pexels.com/photo/healthy-milk-glass-drink-248412/", license: "Pexels License (free to use)" },
  },
  "ghee": {
    ingredientKey: "ghee",
    url: "https://upload.wikimedia.org/wikipedia/commons/thumb/c/c7/Home_made_Ghee.jpg/960px-Home_made_Ghee.jpg",
    alt: "Homemade ghee (clarified butter) in a jar",
    attribution: { provider: "wikimedia", author: "Wikimedia Commons (Home_made_Ghee.jpg)", sourceUrl: "https://commons.wikimedia.org/wiki/File:Home_made_Ghee.jpg", license: "Wikimedia Commons (see source page for license details)" },
  },
  "sugar": {
    ingredientKey: "sugar",
    url: "https://images.unsplash.com/photo-1610219171189-286769cc9b20?auto=format&fit=crop&w=600&q=80",
    alt: "White sugar crystals",
    attribution: { provider: "unsplash", author: "Faran Raufi", sourceUrl: "https://unsplash.com/photos/u_Mwofs_zu0", license: "Unsplash License (free to use)" },
  },
  "cardamom": {
    ingredientKey: "cardamom",
    url: "https://upload.wikimedia.org/wikipedia/commons/thumb/8/82/Green_Cardamom_Pods.jpg/960px-Green_Cardamom_Pods.jpg",
    alt: "Green cardamom pods",
    attribution: { provider: "wikimedia", author: "Wikimedia Commons (Green_Cardamom_Pods.jpg)", sourceUrl: "https://commons.wikimedia.org/wiki/File:Green_Cardamom_Pods.jpg", license: "Wikimedia Commons (see source page for license details)" },
  },
  "cardamom powder": {
    ingredientKey: "cardamom powder",
    url: "https://upload.wikimedia.org/wikipedia/commons/thumb/8/82/Green_Cardamom_Pods.jpg/960px-Green_Cardamom_Pods.jpg",
    alt: "Green cardamom pods",
    attribution: { provider: "wikimedia", author: "Wikimedia Commons (Green_Cardamom_Pods.jpg)", sourceUrl: "https://commons.wikimedia.org/wiki/File:Green_Cardamom_Pods.jpg", license: "Wikimedia Commons (see source page for license details)" },
  },
  "cashews": {
    ingredientKey: "cashews",
    url: "https://images.pexels.com/photos/4499226/pexels-photo-4499226.jpeg?auto=compress&cs=tinysrgb&w=600",
    alt: "Cashew nuts",
    attribution: { provider: "pexels", author: "Pexels contributor", sourceUrl: "https://www.pexels.com/photo/close-up-photo-of-cashew-nuts-4499226/", license: "Pexels License (free to use)" },
  },
  "almonds": {
    ingredientKey: "almonds",
    url: "https://images.unsplash.com/photo-1508061253366-f7da158b6d46?auto=format&fit=crop&w=600&q=80",
    alt: "Almonds",
    attribution: { provider: "unsplash", author: "Tom Hermans", sourceUrl: "https://unsplash.com/photos/O6nOEZcLCWQ", license: "Unsplash License (free to use)" },
  },
  "chopped nuts": {
    ingredientKey: "chopped nuts",
    url: "https://images.unsplash.com/photo-1508061253366-f7da158b6d46?auto=format&fit=crop&w=600&q=80",
    alt: "Mixed nuts",
    attribution: { provider: "unsplash", author: "Tom Hermans", sourceUrl: "https://unsplash.com/photos/O6nOEZcLCWQ", license: "Unsplash License (free to use)" },
  },
  "water": {
    ingredientKey: "water",
    url: "https://images.unsplash.com/photo-1548839140-29a749e1cf4d?auto=format&fit=crop&w=600&q=80",
    alt: "Water pouring",
    attribution: { provider: "unsplash", author: "Manki Kim", sourceUrl: "https://unsplash.com/photos/L82-kkEBOd0", license: "Unsplash License (free to use)" },
  },
  "tea": {
    ingredientKey: "tea",
    url: "https://images.unsplash.com/photo-1571934811356-5cc061b6821f?auto=format&fit=crop&w=600&q=80",
    alt: "Tea leaves",
    attribution: { provider: "unsplash", author: "Miti", sourceUrl: "https://unsplash.com/photos/DFtvglCPWjY", license: "Unsplash License (free to use)" },
  },
  "ginger": {
    ingredientKey: "ginger",
    url: "https://images.unsplash.com/photo-1615485500704-8e990f9900f7?auto=format&fit=crop&w=600&q=80",
    alt: "Fresh ginger",
    attribution: { provider: "unsplash", author: "Jocelyn Morales", sourceUrl: "https://unsplash.com/photos/trGaaSlz6d0", license: "Unsplash License (free to use)" },
  },
};

const CACHE_KEY = "andaaz_img_cache_v3";

function normalize(name: string): string {
  return name.toLowerCase().replace(/[^a-z\s]/g, "").replace(/\s+/g, " ").trim();
}

function cacheGet(key: string): IngredientImage | null {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const map = JSON.parse(raw) as Record<string, IngredientImage>;
    return map[key] ?? null;
  } catch { return null; }
}
function cacheSet(key: string, value: IngredientImage) {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    const map = raw ? (JSON.parse(raw) as Record<string, IngredientImage>) : {};
    map[key] = value;
    localStorage.setItem(CACHE_KEY, JSON.stringify(map));
  } catch { /* ignore */ }
}

export function placeholderFor(name: string): IngredientImage {
  const initials = name.split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? "").join("");
  const hue = Array.from(name).reduce((a, c) => a + c.charCodeAt(0), 0) % 360;
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='400' height='400'><defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'><stop offset='0%' stop-color='hsl(${hue},28%,88%)'/><stop offset='100%' stop-color='hsl(${(hue+30)%360},22%,78%)'/></linearGradient></defs><rect width='400' height='400' rx='32' fill='url(%23g)'/><circle cx='200' cy='175' r='70' fill='rgba(37,76,61,0.10)'/><text x='200' y='190' text-anchor='middle' font-size='54' font-family='Georgia,serif' fill='#254C3D'>${initials}</text><text x='200' y='320' text-anchor='middle' font-size='24' font-family='Inter,Arial,sans-serif' fill='#4A5A52'>${escapeXml(name)}</text></svg>`;
  return {
    ingredientKey: normalize(name),
    url: `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`,
    alt: `${name} (illustrative placeholder)`,
    attribution: { provider: "local", license: "Generated locally (demo placeholder)" },
  };
}
function escapeXml(s: string) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

/** Resolve a real (curated) image for an ingredient name. No API key. */
export function resolveIngredientImage(name: string): IngredientImage {
  const key = normalize(name);
  const cached = cacheGet(key);
  if (cached) return cached;
  let found = CURATED[key];
  if (!found) {
    const entry = Object.entries(CURATED).find(([k]) => key.includes(k) || k.includes(key));
    if (entry) found = entry[1];
  }
  if (!found) {
    if (key.includes("carrot")) found = CURATED["carrot"];
    else if (key.includes("milk")) found = CURATED["milk"];
    else if (key.includes("ghee") || key.includes("butter")) found = CURATED["ghee"];
    else if (key.includes("sugar")) found = CURATED["sugar"];
    else if (key.includes("cardamom") || key.includes("elaichi")) found = CURATED["cardamom"];
    else if (key.includes("cashew") || key.includes("kaju")) found = CURATED["cashews"];
    else if (key.includes("almond") || key.includes("badam")) found = CURATED["almonds"];
    else if (key.includes("nut")) found = CURATED["chopped nuts"];
    else if (key.includes("water")) found = CURATED["water"];
    else if (key.includes("tea") || key.includes("chai")) found = CURATED["tea"];
    else if (key.includes("ginger") || key.includes("adrak")) found = CURATED["ginger"];
  }
  const result = found ? { ...found, ingredientKey: key, alt: `${name} photo` } : placeholderFor(name);
  cacheSet(key, result);
  return result;
}
