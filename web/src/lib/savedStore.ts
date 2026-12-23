import { computed, ref, shallowRef, type ComputedRef } from "vue";

// Values kept in this browser (localStorage). Unlike a watched ref, every change is applied
// to what is stored right now and written straight away, so a tab that has been asleep can't
// put its old copy back over changes made in another one, and a failed write is reported.

export interface SavedOptions<T> {
  empty: () => T;
  parse: (raw: string) => T;             // may throw or meet old formats: return only valid data
  write?: (value: T) => string | null;   // null removes the key
  storage?: () => Storage;               // for the tests
}

export interface Saved<T> {
  value: ComputedRef<T>;
  update: (change: (current: T) => T) => void;
  sync: () => void;
}

const failed = ref(new Set<string>());
// True while something changed on this page isn't in the browser's storage.
export const saveFailed = computed(() => failed.value.size > 0);

function setFailed(key: string, on: boolean) {
  if (failed.value.has(key) === on) return;
  const next = new Set(failed.value);
  if (on) next.add(key);
  else next.delete(key);
  failed.value = next;
}

// Ask the browser not to clear this site's data when it runs low on space. Asked once per
// visit, and only after something was saved, since Firefox shows the question to the visitor.
let asked = false;
async function keepStorage() {
  if (asked || typeof navigator === "undefined" || !navigator.storage?.persist) return;
  asked = true;
  try {
    if (!(await navigator.storage.persisted())) await navigator.storage.persist();
  } catch { /* not allowed here: saving still works, it just isn't protected */ }
}

export function savedStore<T>(key: string, opts: SavedOptions<T>): Saved<T> {
  const storage = opts.storage ?? (() => window.localStorage);
  const write = opts.write ?? ((v: T) => JSON.stringify(v));

  function read(): T {
    const raw = storage().getItem(key); // throws when storage is blocked
    if (raw == null) return opts.empty();
    try { return opts.parse(raw); } catch { return opts.empty(); }
  }

  const value = shallowRef<T>(opts.empty()) as { value: T };
  let lastRaw: string | null | undefined;

  function sync() {
    if (failed.value.has(key)) return; // this page holds changes that storage doesn't
    try {
      const raw = storage().getItem(key);
      if (raw === lastRaw) return;
      value.value = read();
      lastRaw = raw;
    } catch { /* storage blocked: keep what this page has */ }
  }

  function update(change: (current: T) => T) {
    sync();
    value.value = change(value.value);
    try {
      const raw = write(value.value);
      if (raw == null) storage().removeItem(key);
      else storage().setItem(key, raw);
      lastRaw = raw;
      setFailed(key, false);
      if (raw != null) void keepStorage();
    } catch {
      setFailed(key, true);
    }
  }

  sync();
  if (typeof window !== "undefined") {
    window.addEventListener("storage", (e) => { if (e.key === key || e.key === null) sync(); });
    // A page brought back from the background or by the back button may have missed those.
    window.addEventListener("pageshow", sync);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) sync(); });
  }
  return { value: computed(() => value.value), update, sync };
}
