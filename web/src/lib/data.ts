// Shapes of _site/data.json as written by scraper/build.py (short keys keep the file small).
import { ref } from "vue";

export type View = "products" | "bundles" | "list";

interface BaseRaw {
  s: string;        // sku
  n: string;        // name
  u: string;        // url
  i: string;        // image
  d: string[];      // departments
  c: string[];      // categories
  f: string | null; // first seen (ISO date)
  p: number;        // current price (effective price for products)
  st: number;       // in stock (0/1)
  sv: number;       // saving as a fraction
  lo: number;        // lowest price while in stock
  hi: number;        // highest price while in stock
  ty: number | null; // usual (typical) price
  pv: number | null; // previous price
  pd: string | null; // date of last change
  pb?: [number, number] | null; // days at or below today's price, days in stock (usual-price window); null until there's enough history
  h: [string, number][]; // recent history (the last 90 days), enough for the card sparkline
  // Loaded on demand from history.json (loadHistory), not part of data.json:
  hf?: [string, number][]; // the whole history
  o?: [string, number, number][]; // own price change points: date, price, in stock 0/1
}

export interface BundleOption {
  s: string;
  u: string;
  p: number;
  st: number;
  x: string[]; // the other things in the bundle
  q: number;   // how many of this product it contains
}

export interface ProductRaw extends BaseRaw {
  sp: number;  // price on its own
  sst: number; // in stock on its own
  via: string; // bundle sku when that is the cheapest way, else ""
  nb: number;  // number of bundles that contain it
  b: BundleOption[];
}

export interface BundleRaw extends BaseRaw {
  ps: number;  // parts bought separately; 0 when some part can't be bought alone today
  pm?: number; // how many parts can't be bought on their own today (older data.json files don't have it)
  k: string[]; // part skus
  kq?: number[]; // how many of each part (older data.json files don't have it)
  x: string[]; // part names ("Kings Lantern ×4"), in step with "k"; built in loadData from k and kq
}

interface Derived {
  recentDrop: boolean;
  dropPct: number;
  belowTypical: number | null;
  atLow: boolean;
  hay: string;
}

export type Product = ProductRaw & Derived;
export type Bundle = BundleRaw & Derived;
export type Item = Product | Bundle;

export interface Payload {
  generated: string;
  trackedSince: string;
  minDaysForTypical: number;
  products: ProductRaw[];
  bundles: BundleRaw[];
  partNames?: Record<string, string>; // short names of bundle parts that aren't live products
  gone?: Record<string, string>; // short names of listings the store has taken down, for saved lists that still hold them
}

// history.json: the whole history, fetched only by the views that need it.
interface HistoryPayload {
  h: Record<string, [string, number][]>;         // products: the whole effective-price history
  o: Record<string, [string, number, number][]>; // every listing: own price and stock change points
}

export const RECENT_DAYS = 14;
export const DAY = 86400000;
// Today's date in Brisbane time (AEST, no daylight saving), as UTC midnight. The data is
// dated in AEST, and dates parse as UTC midnight, so day counts line up. Using the UTC
// date instead put Australian mornings a day behind until 10am.
export const AEST_OFFSET = 10 * 3600 * 1000;
export const today = new Date(new Date(Date.now() + AEST_OFFSET).toISOString().slice(0, 10));

export const money = (v: number) =>
  "$" + v.toLocaleString("en-AU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
// A real but tiny saving reads "<1%", never "0%".
export const pct = (v: number) => {
  const r = Math.round(Math.abs(v) * 100);
  return (r === 0 && v !== 0 ? "<1" : String(r)) + "%";
};
export const daysAgo = (iso: string) => Math.round((today.getTime() - new Date(iso).getTime()) / DAY);
// "2026-11-19" -> "19 Nov", read as a calendar date, not shifted by the viewer's time zone.
export const shortDate = (iso: string) =>
  new Date(iso + "T00:00:00").toLocaleDateString("en-AU", { day: "numeric", month: "short" });
export const shortName = (n: string) => n.split("|")[0].trim();

// Bundle part names come as "Kings Lantern ×4"; split off the count.
export function splitQty(s: string): { name: string; qty: number } {
  const m = s.match(/^(.*?)\s*×(\d+)$/);
  return m ? { name: m[1], qty: +m[2] } : { name: s, qty: 1 };
}


export function enrich<T extends BaseRaw>(p: T): T & Derived {
  const dropped = p.pv != null && p.p < p.pv;
  return Object.assign(p, {
    recentDrop: dropped && !!p.pd && daysAgo(p.pd) <= RECENT_DAYS,
    dropPct: dropped ? (p.pv! - p.p) / p.pv! : 0,
    belowTypical: p.ty ? (p.ty - p.p) / p.ty : null,
    // An out-of-stock price can't be bought, so it is never "at the low".
    atLow: !!p.st && p.hi > p.lo && p.p <= p.lo,
    hay: (p.n + " " + p.s + " " + p.c.join(" ")).toLowerCase(),
  });
}

export const isProduct = (p: Item): p is Product => "via" in p;

export type Tone = "good" | "warn" | "bad";
// `hint` says what a number is measured against; it shows as the badge's tooltip.
export interface BadgeInfo { text: string; tone: Tone; hint?: string }

export const USUAL_HINT = "Usual price: the median price over the last 90 days";

export function historyBadges(p: Item): BadgeInfo[] {
  const out: BadgeInfo[] = [];
  const bt = p.belowTypical;
  if (bt != null && bt >= 0.02) out.push({ text: `${pct(bt)} below usual`, tone: "good", hint: USUAL_HINT });
  if (p.atLow) out.push({ text: "All-time low", tone: "good", hint: "The lowest price seen since tracking began" });
  else if (rarePrice(p)) out.push({ text: "Rare price", tone: "good", hint: oftenText(p) });
  if (p.recentDrop && bt == null) out.push({ text: `Down ${pct(p.dropPct)}`, tone: "good", hint: `Compared with the previous price, ${money(p.pv!)}` });
  if (bt != null && bt <= -0.02) out.push({ text: `${pct(-bt)} above usual`, tone: "bad", hint: USUAL_HINT });
  if (!p.st) out.push({ text: "Out of stock", tone: "warn" });
  return out;
}

export function productBadges(p: Product): BadgeInfo[] {
  const out = historyBadges(p);
  // Out of stock alone, there is no alone price to beat; the card's "how" line says so.
  if (p.via && p.sst) {
    out.unshift(p.sv >= 0.01
      ? { text: `${pct(p.sv)} less than alone`, tone: "good", hint: `Compared with the store's own price for it alone today, ${money(p.sp)}` }
      : { text: "Extras free", tone: "good", hint: "Same price as buying it alone, with extra items included" });
  }
  return out;
}

export function bundleBadges(p: Bundle): BadgeInfo[] {
  const out = historyBadges(p);
  if (!p.k.length) {
    out.push({
      text: "Contents unknown",
      tone: "warn",
      hint: "The store no longer lists what's in its bundles, and this one's contents couldn't be worked out from its name",
    });
  } else if (p.ps) {
    const hint = `Compared with buying each part on its own today, ${money(p.ps)}`;
    if (p.sv < -0.005) out.unshift({ text: `${money(p.p - p.ps)} more than parts`, tone: "bad", hint });
    else if (p.sv > 0.005) out.unshift({ text: `${pct(p.sv)} off the parts`, tone: "good", hint });
  } else if (p.pm) {
    out.push({
      text: p.pm === p.k.length ? "Parts not sold alone" : `${p.pm} part${p.pm === 1 ? "" : "s"} not sold alone`,
      tone: "warn",
      hint: "Not every part is in stock on its own today, so there is no parts price to compare with",
    });
  }
  return out;
}

// Only says something once the price has moved or a usual price exists; until then the
// header band explains that history is still building, so cards stay quiet.
export function statsLine(p: Item): string {
  return [
    p.hi > p.lo ? `Low ${money(p.lo)} · High ${money(p.hi)}` : "",
    p.ty ? `Usual ${money(p.ty)}` : "",
  ].filter(Boolean).join(" · ");
}

// "$39.95 or less on 3 of the last 30 days it was in stock": how often today's price comes up.
export function oftenText(p: Item): string {
  if (!p.pb) return "";
  const [n, of] = p.pb;
  return `${money(p.p)} or less on ${n === of ? "every one" : n} of the last ${of} day${of === 1 ? "" : "s"} it was in stock`;
}

// Today's price came up on at most a fifth of the in-stock days, and the price does move.
export const rarePrice = (p: Item) => !!p.st && !!p.pb && p.hi > p.lo && p.pb[1] >= 7 && p.pb[0] / p.pb[1] <= 0.2;

export const hasHistory = (p: Item) => p.hi > p.lo || p.ty != null;

export function imageUrl(p: Item): string {
  return p.i ? `${p.i}?width=320&height=240&fit=bounds&quality=75` : "";
}

export const thumbUrl = (src: string) => (src ? `${src}?width=96&height=96&fit=bounds&quality=70` : "");

// Every listing loaded, so history.json can be attached to them when it arrives.
let loaded: Item[] = [];

export async function loadData() {
  const res = await fetch("data.json", { cache: "no-cache" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const payload = (await res.json()) as Payload;
  const products = payload.products.map(enrich) as Product[];
  const bundles = payload.bundles.map(enrich) as Bundle[];
  const names = new Map(products.map((p) => [p.s, shortName(p.n)]));
  for (const b of bundles) {
    if (b.x) continue; // older data.json files carry the names
    b.x = b.k.map((s, i) => {
      const q = b.kq?.[i] ?? 1;
      return (names.get(s) ?? payload.partNames?.[s] ?? s) + (q > 1 ? ` ×${q}` : "");
    });
  }
  loaded = [...products, ...bundles];
  if (loaded.some((p) => p.o)) historyReady.value = true; // an older data.json with history built in
  return { meta: payload, products, bundles };
}

// True once the whole history is attached (`hf`, `o`). Code that reads those fields reads
// this too, so it re-runs when the history arrives.
export const historyReady = ref(false);
let historyLoad: Promise<void> | null = null;

export function loadHistory(): Promise<void> {
  if (historyReady.value) return Promise.resolve();
  historyLoad ??= (async () => {
    const res = await fetch("history.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const hist = (await res.json()) as HistoryPayload;
    for (const p of loaded) {
      const o = hist.o[p.s];
      if (o) p.o = o;
      // A bundle's history is its own listed price, so it comes from its change points.
      p.hf = hist.h[p.s] ?? o?.map(([d, v]) => [d, v] as [string, number]) ?? p.h;
    }
    historyReady.value = true;
  })().catch((e) => {
    historyLoad = null; // let a later view try again
    console.warn("history.json:", e);
  });
  return historyLoad;
}
