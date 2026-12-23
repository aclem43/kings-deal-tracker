import { computed } from "vue";
import { savedStore } from "@/lib/savedStore";

export function parseWatch(raw: string): string[] {
  const v: unknown = JSON.parse(raw);
  return Array.isArray(v) ? [...new Set(v.filter((s): s is string => typeof s === "string" && !!s))] : [];
}

// Starred SKUs, kept in this browser only.
const store = savedStore<string[]>("kings-watch", { empty: () => [], parse: parseWatch });
const set = computed(() => new Set(store.value.value));

export function useWatchList() {
  const has = (sku: string) => set.value.has(sku);
  const remove = (skus: string[]) => store.update((list) => list.filter((s) => !skus.includes(s)));
  // What the button showed decides between adding and removing, even if another tab got there first.
  const toggle = (sku: string) => {
    if (has(sku)) remove([sku]);
    else store.update((list) => (list.includes(sku) ? list : [...list, sku]));
  };
  return { set, has, toggle, remove };
}
