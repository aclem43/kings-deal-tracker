// Small fixtures for the tests: just the fields the code under test reads.
import { enrich, type Bundle, type Product } from "./data";

type Pt = [string, number, number];

export function product(s: string, sp: number, sst = 1, extra: Partial<Product> = {}): Product {
  return enrich({
    s, n: `Item ${s}`, u: `https://example.test/${s}`, i: "", d: [], c: [], f: null,
    p: sp, st: sst, sv: 0, lo: sp, hi: sp, ty: null, pv: null, pd: null, h: [],
    sp, sst, via: "", nb: 0, b: [],
    ...extra,
  }) as Product;
}

export function bundle(s: string, p: number, parts: [string, number][], st = 1, extra: Partial<Bundle> = {}): Bundle {
  return enrich({
    s, n: `Bundle ${s}`, u: `https://example.test/${s}`, i: "", d: [], c: [], f: null,
    p, st, sv: 0, lo: p, hi: p, ty: null, pv: null, pd: null, h: [],
    ps: 0, k: parts.map(([k]) => k), kq: parts.map(([, q]) => q), x: [],
    ...extra,
  }) as Bundle;
}

// A seeded random source, so a failing case can be re-run.
export function rng(seed: number) {
  let a = seed >>> 0;
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return { next, int: (lo: number, hi: number) => lo + Math.floor(next() * (hi - lo + 1)), pick: <T>(xs: T[]) => xs[Math.floor(next() * xs.length)] };
}

export const day = (n: number) => new Date(Date.UTC(2026, 0, 1 + n)).toISOString().slice(0, 10);
export type { Pt };
