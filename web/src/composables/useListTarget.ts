import { computed } from "vue";
import { useLocalStorage } from "@vueuse/core";

// A price the shopping list should come in under. A static site can't send alerts, so
// this is checked whenever the site is opened in this browser, on any view.
// With a null default, useLocalStorage can't tell the type and would read the value back as
// a string, so it gets an explicit number serializer.
const store = useLocalStorage<number | null>("kings-list-target", null, {
  listenToStorageChanges: true,
  onError: () => {},
  serializer: {
    read: (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : null; },
    write: (v) => String(v),
  },
});

export function useListTarget() {
  const target = computed(() => {
    const v = store.value;
    return typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null;
  });
  const set = (v: number | null) => { store.value = v != null && Number.isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : null; };
  return { target, set };
}

// Met when every item can be bought today and the cheapest plan is at or under the target.
export function targetMet(total: number, complete: boolean, target: number | null): boolean {
  return target != null && complete && total <= target + 0.005;
}
