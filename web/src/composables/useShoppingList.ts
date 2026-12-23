import { savedStore } from "@/lib/savedStore";

export const MAX_QTY = 20;

type Quantities = Record<string, number>;

export function parseList(raw: string): Quantities {
  const v: unknown = JSON.parse(raw);
  if (!v || typeof v !== "object" || Array.isArray(v)) return {};
  return Object.fromEntries(
    Object.entries(v)
      .filter(([, n]) => typeof n === "number" && n >= 1)
      .map(([s, n]) => [s, Math.min(MAX_QTY, Math.floor(n))]),
  );
}

// The shopping list: product SKU -> quantity wanted, kept in this browser only.
const store = savedStore<Quantities>("kings-list", { empty: () => ({}), parse: parseList });
const items = store.value;

function withQty(list: Quantities, sku: string, qty: number): Quantities {
  const next = { ...list };
  if (qty <= 0) delete next[sku];
  else next[sku] = Math.min(MAX_QTY, Math.floor(qty));
  return next;
}

export function useShoppingList() {
  const has = (sku: string) => sku in items.value;
  const setQty = (sku: string, qty: number) => store.update((l) => withQty(l, sku, qty));
  const add = (sku: string) => store.update((l) => withQty(l, sku, (l[sku] ?? 0) + 1));
  const remove = (sku: string) => setQty(sku, 0);
  const toggle = (sku: string) => (has(sku) ? remove(sku) : setQty(sku, 1));
  const clear = () => store.update(() => ({}));
  const replace = (next: Quantities) => store.update(() => ({ ...next }));
  const merge = (more: Quantities) =>
    store.update((l) => Object.entries(more).reduce((acc, [s, n]) => withQty(acc, s, (acc[s] ?? 0) + n), l));
  return { items, has, setQty, add, remove, toggle, clear, replace, merge };
}
