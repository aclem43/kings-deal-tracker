<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watchEffect } from "vue";
import { Check, Gift, ImageOff, Link2, Minus, Plus, ShoppingCart, Target, Trash2, TriangleAlert, Undo2 } from "@lucide/vue";
import { Button } from "@/components/ui/button";
import { historyBadges, loadHistory, money, pct, shortDate, shortName, statsLine, thumbUrl, type Bundle, type Product } from "@/lib/data";
import { rankMatches } from "@/lib/search";
import SearchAutocomplete, { type SuggestionGroup } from "./SearchAutocomplete.vue";
import { optimise, type Buy } from "@/lib/optimise";
import { listHistory } from "@/lib/listHistory";
import Sparkline from "./Sparkline.vue";
import ToneBadge from "./ToneBadge.vue";
import { MAX_QTY, useShoppingList } from "@/composables/useShoppingList";
import { itemsParam, useFilters } from "@/composables/useFilters";
import { targetMet, useListTarget } from "@/composables/useListTarget";

const props = defineProps<{ products: Product[]; bundles: Bundle[]; bySku: Map<string, Product>; gone: Record<string, string>; asOf: string }>();

const list = useShoppingList();
const { sharedList } = useFilters();
const thumb = thumbUrl;
const name = (sku: string) => shortName(props.bySku.get(sku)?.n ?? props.gone[sku] ?? sku);

// Items on the list that still exist in today's data, in the order they were added.
const rows = computed(() =>
  Object.entries(list.items.value)
    .map(([sku, qty]) => ({ p: props.bySku.get(sku), sku, qty }))
    .filter((r): r is { p: Product; sku: string; qty: number } => !!r.p),
);

// The rest: saved items the store no longer lists. They can't be priced, but they are shown
// until they're removed, so nothing disappears from the list by itself.
const goneRows = computed(() => Object.entries(list.items.value).filter(([sku]) => !props.bySku.has(sku)).map(([sku, qty]) => ({ sku, qty })));
const hasAny = computed(() => rows.value.length + goneRows.value.length > 0);

const needs = computed(() => new Map(rows.value.map((r) => [r.sku, r.qty])));
const plan = computed(() => (rows.value.length ? optimise(needs.value, props.bySku, props.bundles) : null));

// Each row's own history: badges that say something (stock is already in the row) and the low/high line.
const rowHistory = (p: Product) => ({
  badges: historyBadges(p).filter((b) => b.tone !== "warn"),
  stats: statsLine(p),
});

/* ---------- what this list would have cost on past days ---------- */

// Needs the whole history (history.json); fetched once there is something on the list.
watchEffect(() => { if (rows.value.length) loadHistory(); });

const history = computed(() => {
  const p = plan.value;
  if (!p) return null;
  const pts = listHistory(needs.value, props.bySku, props.bundles);
  if (!pts.length) return null;
  // Days when something couldn't be bought have a smaller total that isn't comparable, so
  // the low, high and chart use only days when the whole list was in stock.
  const full = pts.filter((x) => x.complete);
  const lo = full.length ? full.reduce((a, b) => (b.total < a.total ? b : a)) : null;
  const hi = full.length ? full.reduce((a, b) => (b.total > a.total ? b : a)) : null;
  const todayComplete = !p.unavailable.length;
  // The same list bought only as single items, so the bundle saving over time is visible.
  const alone = pts.filter((x) => x.separate != null);
  const aloneLo = alone.length ? alone.reduce((a, b) => (b.separate! < a.separate! ? b : a)) : null;
  const aloneHi = alone.length ? alone.reduce((a, b) => (b.separate! > a.separate! ? b : a)) : null;
  // Newest first, each with its change from the day before it (when both are comparable).
  const changes = pts.map((x, i) => {
    const prev = pts[i - 1];
    return { ...x, delta: prev && prev.complete && x.complete ? x.total - prev.total : null };
  }).reverse().slice(0, 5);
  return {
    since: pts[0].d,
    moved: !!lo && !!hi && hi.total > lo.total,
    lo, hi, todayComplete, changes, aloneLo, aloneHi,
    more: pts.length > 5,
    atLow: todayComplete && !!lo && !!hi && hi.total > lo.total && p.total <= lo.total,
    series: { h: full.map((x) => [x.d, x.total] as [string, number]), lo: lo?.total ?? 0, hi: hi?.total ?? 0, p: p.total },
  };
});
// How a past day's total was made up: one short line per purchase, so rows scan down
// instead of running into a paragraph. Single items bought alone share one line.
function howLines(buys: Buy[]): { text: string; bundle: boolean }[] {
  const bundles = buys.filter((b) => b.listing.bundle);
  const own = buys.filter((b) => !b.listing.bundle);
  if (!bundles.length) return [{ text: needs.value.size === 1 ? "On its own" : "Each on its own", bundle: false }];
  // One item on the list: name what the bundle adds, which is what tells its bundles apart.
  if (needs.value.size === 1 && buys.length === 1) {
    const b = buys[0];
    const extras = b.extras.map(([s, n]) => name(s) + (n > 1 ? ` ×${n}` : "")).join(", ");
    return [{ text: (b.count > 1 ? `${b.count} × bundle` : "Bundle") + (extras ? ` with ${extras}` : ""), bundle: true }];
  }
  const out = bundles.map((b) => ({ text: (b.count > 1 ? `${b.count} × ` : "") + shortName(b.listing.n), bundle: true }));
  if (own.length) out.push({ text: `On ${own.length === 1 ? "its" : "their"} own: ${own.map((b) => name(b.listing.s)).join(", ")}`, bundle: false });
  return out;
}
const isBundled = (buys: Buy[]) => buys.some((b) => b.listing.bundle);

const purchases = computed(() => plan.value?.buys.reduce((n, b) => n + b.count, 0) ?? 0);
// "5 purchases" over 4 rows reads as a mismatch, so say how many listings they come from.
const purchaseText = computed(() => {
  const n = purchases.value;
  const rowsN = plan.value?.buys.length ?? 0;
  const base = `${n} purchase${n === 1 ? "" : "s"}`;
  return n !== rowsN ? `${base} from ${rowsN} listing${rowsN === 1 ? "" : "s"}` : base;
});
const saving = computed(() => {
  const p = plan.value;
  if (!p || p.separate == null || p.separate - p.total < 0.005) return null;
  return { amount: p.separate - p.total, pct: (p.separate - p.total) / p.separate };
});

/* ---------- a target price for the whole list ---------- */

const listTarget = useListTarget();
const targetDraft = ref<string>(listTarget.target.value != null ? String(listTarget.target.value) : "");
const editingTarget = ref(false);
const met = computed(() => !!plan.value && targetMet(plan.value.total, !plan.value.unavailable.length, listTarget.target.value));
function saveTarget() {
  const v = parseFloat(targetDraft.value.replace(/[$,\s]/g, ""));
  listTarget.set(Number.isFinite(v) ? v : null);
  targetDraft.value = listTarget.target.value != null ? String(listTarget.target.value) : "";
  editingTarget.value = false;
}
function clearTarget() {
  listTarget.set(null);
  targetDraft.value = "";
  editingTarget.value = false;
}

/* ---------- a list opened from a shared link ---------- */

const incoming = computed(() => {
  const s = sharedList.value;
  if (!s) return null;
  const known = Object.entries(s).filter(([sku]) => props.bySku.has(sku));
  return known.length ? Object.fromEntries(known) : null;
});
// What the shared link holds, named, so Replace / Merge / Keep isn't a blind choice.
const incomingNames = computed(() => {
  const e = Object.entries(incoming.value ?? {});
  const named = e.slice(0, 3).map(([s, n]) => name(s) + (n > 1 ? ` ×${n}` : ""));
  return e.length > 3 ? `${named.join(", ")} and ${e.length - 3} more` : named.join(", ");
});
const sameAsMine = computed(() => !!incoming.value && itemsParam(incoming.value) === itemsParam(Object.fromEntries(needs.value)));
function useShared(how: "replace" | "merge") {
  if (!incoming.value) return;
  if (how === "replace") list.replace(incoming.value);
  else list.merge(incoming.value);
  sharedList.value = null;
}
// With nothing on this browser's list yet, a shared list just becomes the list.
if (incoming.value && !hasAny.value) useShared("replace");

/* ---------- sharing and clearing ---------- */

const copied = ref(false);
let copiedTimer: number | undefined;
async function copyLink() {
  const url = `${location.origin}${location.pathname}#view=list&items=${encodeURIComponent(itemsParam(list.items.value)).replace(/%3A/g, ":").replace(/%2C/g, ",")}`;
  try {
    await navigator.clipboard.writeText(url);
    copied.value = true;
  } catch {
    window.prompt("Copy this link", url);
  }
  clearTimeout(copiedTimer);
  copiedTimer = window.setTimeout(() => { copied.value = false; }, 2500);
}

// Clearing keeps the old list for a while so it can be put back.
const cleared = ref<Record<string, number> | null>(null);
let undoTimer: number | undefined;
function clearList() {
  cleared.value = { ...list.items.value };
  removed.value = null;
  list.clear();
  clearTimeout(undoTimer);
  undoTimer = window.setTimeout(() => { cleared.value = null; }, 10000);
}
function undoClear() {
  if (cleared.value) list.replace(cleared.value);
  cleared.value = null;
}

// Removing one row (the × or "−" at one) can be undone too, back in its old place.
const removed = ref<{ sku: string; qty: number; at: number } | null>(null);
let removedTimer: number | undefined;
function removeRow(sku: string) {
  const entries = Object.entries(list.items.value);
  const at = entries.findIndex(([s]) => s === sku);
  if (at < 0) return;
  removed.value = { sku, qty: entries[at][1], at };
  list.remove(sku);
  clearTimeout(removedTimer);
  removedTimer = window.setTimeout(() => { removed.value = null; }, 10000);
}
function undoRemove() {
  const r = removed.value;
  if (!r) return;
  const entries = Object.entries(list.items.value).filter(([s]) => s !== r.sku);
  entries.splice(Math.min(r.at, entries.length), 0, [r.sku, r.qty]);
  list.replace(Object.fromEntries(entries));
  removed.value = null;
}
onBeforeUnmount(() => { clearTimeout(undoTimer); clearTimeout(copiedTimer); clearTimeout(removedTimer); });

/* ---------- adding items ---------- */

const q = ref("");
const groups = computed<SuggestionGroup[]>(() => [{
  label: "Products",
  items: rankMatches(props.products, q.value, 8).map((p) => ({
    id: p.s,
    label: shortName(p.n),
    detail: list.has(p.s) ? `On your list (${list.items.value[p.s]}) · add one more` : p.s,
    image: thumb(p.i),
    aside: money(p.p),
    muted: !p.st && !p.sst,
  })),
}]);
function add(sku: string) { list.add(sku); q.value = ""; }
function addFirst() { const s = groups.value[0].items[0]; if (s) add(s.id); }

const qtyBtn = "flex size-9 items-center justify-center hover:bg-muted disabled:opacity-40 pointer-coarse:size-11 [&_svg]:size-4";
</script>

<template>
  <div class="flex flex-col gap-4 pb-8">
    <!-- a shared list, when this browser already has one of its own -->
    <div v-if="incoming && !sameAsMine" role="status" class="flex flex-col gap-3 border-2 border-border bg-hivis p-4 text-hivis-ink sm:flex-row sm:items-center sm:justify-between">
      <p class="text-sm font-semibold">
        This link has a list: {{ incomingNames }}. You already have a list in this browser.
      </p>
      <div class="flex flex-wrap gap-2">
        <Button size="lg" class="rounded-none" @click="useShared('replace')">Use the shared list</Button>
        <Button size="lg" variant="outline" class="rounded-none border-2 border-border" @click="useShared('merge')">Add it to mine</Button>
        <Button size="lg" variant="ghost" class="rounded-none hover:bg-hivis-ink/10" @click="sharedList = null">Keep mine</Button>
      </div>
    </div>

    <!-- phone: the answer first, before the list editor -->
    <a v-if="plan" href="#plan" class="label-stock grid grid-cols-[1fr_auto] items-end gap-x-3 px-4 py-3 lg:hidden" @click.prevent="($refs.planEl as HTMLElement)?.scrollIntoView({ behavior: 'smooth' })">
      <span>
        <span class="block label-caps text-muted-foreground">Cheapest total</span>
        <span class="font-heading text-[2rem] leading-none font-bold">{{ money(plan.total) }}</span>
      </span>
      <span class="flex flex-col items-end gap-1 text-right">
        <span v-if="saving" class="bg-good px-1.5 py-0.5 font-heading text-sm font-bold tracking-wide whitespace-nowrap text-background uppercase">Saves {{ money(saving.amount) }}</span>
        <span class="text-sm">{{ purchaseText }} · <span class="font-semibold whitespace-nowrap underline">See plan</span></span>
      </span>
    </a>

    <div class="grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <!-- the list -->
      <section class="label-stock lg:col-start-1 lg:row-start-1" aria-labelledby="list-h">
        <div class="flex items-center justify-between gap-2 border-b-2 border-border px-4 py-2.5">
          <h2 id="list-h" class="font-heading text-xl font-bold uppercase">Your list</h2>
          <Button v-if="hasAny" variant="ghost" size="lg" class="rounded-none" @click="copyLink">
            <Check v-if="copied" /><Link2 v-else />
            {{ copied ? "Link copied" : "Copy link" }}
          </Button>
        </div>

        <div class="border-b-2 border-border p-4">
          <SearchAutocomplete
            v-model="q"
            :groups="groups"
            placeholder="Add a product"
            label="Add a product"
            empty-text="No products match."
            @select="add($event.id)"
            @submit="addFirst"
          />
        </div>

        <ul v-if="rows.length">
          <li v-for="r in rows" :key="r.sku" class="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 border-b border-rule px-4 py-3 last:border-b-0 max-sm:grid-cols-[auto_minmax(0,1fr)]">
            <a :href="r.p.u" target="_blank" rel="noopener" class="shrink-0" tabindex="-1">
              <img v-if="r.p.i" :src="thumb(r.p.i)" alt="" class="size-12 border border-rule bg-well object-contain dark:mix-blend-multiply" />
              <span v-else class="flex size-12 items-center justify-center bg-well"><ImageOff class="size-5 text-well-ink" /></span>
            </a>
            <div class="min-w-0 flex-1">
              <a :href="r.p.u" target="_blank" rel="noopener" class="line-clamp-2 text-sm leading-snug font-semibold hover:underline">{{ shortName(r.p.n) }}</a>
              <p class="text-xs text-muted-foreground">
                <template v-if="r.p.sst">{{ money(r.p.sp) }} on its own<template v-if="r.p.via"> · cheaper in a bundle</template></template>
                <template v-else>Out of stock on its own</template>
              </p>
              <template v-for="h in [rowHistory(r.p)]" :key="r.sku">
                <div v-if="h.badges.length" class="mt-1 flex flex-wrap gap-1">
                  <ToneBadge v-for="b in h.badges" :key="b.text" :badge="b" />
                </div>
                <p v-if="h.stats" class="mt-0.5 text-xs text-muted-foreground" title="The cheapest way to get it, alone or in a bundle">{{ h.stats }}</p>
              </template>
            </div>
            <div class="flex items-center justify-end max-sm:col-start-2 max-sm:justify-start">
            <div class="flex shrink-0 items-center border-2 border-border">
              <button v-if="r.qty > 1" type="button" :class="qtyBtn" aria-label="One fewer" @click="list.setQty(r.sku, r.qty - 1)"><Minus /></button>
              <button v-else type="button" :class="qtyBtn" :aria-label="`Remove ${shortName(r.p.n)}`" title="Remove" @click="removeRow(r.sku)"><Trash2 /></button>
              <span class="w-7 text-center text-sm font-semibold" aria-live="polite">{{ r.qty }}</span>
              <button type="button" :class="qtyBtn" aria-label="One more" :disabled="r.qty >= MAX_QTY" @click="list.setQty(r.sku, r.qty + 1)"><Plus /></button>
            </div>
            </div>
          </li>
        </ul>
        <div v-if="goneRows.length" class="border-rule px-4 py-3" :class="rows.length ? 'border-t-2' : ''">
          <h3 class="text-sm font-semibold">No longer sold</h3>
          <p class="text-xs text-muted-foreground">The store has taken {{ goneRows.length === 1 ? "this" : "these" }} down, so {{ goneRows.length === 1 ? "it isn't" : "they aren't" }} in the plan or its total.</p>
          <ul class="mt-1">
            <li v-for="r in goneRows" :key="r.sku" class="flex items-center justify-between gap-3">
              <span class="min-w-0 text-sm text-muted-foreground">{{ name(r.sku) }}<template v-if="r.qty > 1"> ×{{ r.qty }}</template></span>
              <button type="button" :class="qtyBtn" class="shrink-0" :aria-label="`Remove ${name(r.sku)}`" title="Remove" @click="removeRow(r.sku)"><Trash2 /></button>
            </li>
          </ul>
        </div>
        <div v-if="removed && hasAny" role="status" class="flex flex-wrap items-center justify-between gap-2 border-t-2 border-border bg-hivis px-4 py-2 text-sm text-hivis-ink">
          <span>Removed <strong class="font-semibold">{{ name(removed.sku) }}</strong>.</span>
          <Button variant="ghost" class="rounded-none hover:bg-hivis-ink/10 pointer-coarse:h-11" @click="undoRemove"><Undo2 /> Undo</Button>
        </div>
        <div v-else-if="removed" role="status" class="flex flex-wrap items-center justify-center gap-3 px-6 py-10 text-sm">
          <span>Removed {{ name(removed.sku) }}.</span>
          <Button variant="outline" size="lg" class="rounded-none border-2 border-border" @click="undoRemove"><Undo2 /> Undo</Button>
        </div>
        <div v-else-if="cleared && !hasAny" role="status" class="flex flex-wrap items-center justify-center gap-3 px-6 py-10 text-sm">
          <span>List cleared.</span>
          <Button variant="outline" size="lg" class="rounded-none border-2 border-border" @click="undoClear"><Undo2 /> Undo</Button>
        </div>
        <div v-else-if="!hasAny" class="flex flex-col items-center gap-2 px-6 py-12 text-center text-sm text-muted-foreground">
          <ShoppingCart class="size-8" />
          <p class="max-w-xs text-pretty">Add products above, or with the cart button on any product. The plan works out the cheapest mix of bundles and single items, and bundle extras count as free.</p>
        </div>

        <!-- clearing is kept apart from everything else, and can be undone -->
        <div v-if="hasAny" class="flex justify-end border-t-2 border-border px-4 py-3">
          <Button variant="outline" size="lg" class="rounded-none border-2 border-border" @click="clearList">
            <Trash2 /> Clear list
          </Button>
        </div>
      </section>

      <!-- the plan -->
      <section v-if="plan" id="plan" ref="planEl" class="label-stock scroll-mt-4 lg:sticky lg:top-4 lg:col-start-2 lg:row-span-2 lg:row-start-1" aria-labelledby="plan-h">
        <div class="border-b-2 border-border">
          <h2 id="plan-h" class="px-4 pt-2.5 font-heading text-xl font-bold uppercase">Cheapest way to buy it</h2>
          <div class="mt-2 grid grid-cols-[auto_1fr] items-stretch border-t-2 border-border max-sm:grid-cols-1">
            <span class="bg-primary px-4 py-1.5 font-heading text-[2.5rem] leading-tight font-bold text-primary-foreground">{{ money(plan.total) }}</span>
            <span class="flex flex-col justify-center px-4 text-sm leading-snug max-sm:py-2">
              <span class="font-semibold">{{ purchaseText }}</span>
              <span class="text-muted-foreground">Prices as of {{ asOf }}</span>
            </span>
          </div>
          <p v-if="saving" class="bg-good px-4 py-1.5 text-background">
            <span class="block font-heading text-base font-bold tracking-wide uppercase">Saves {{ money(saving.amount) }} ({{ pct(saving.pct) }})</span>
            <span class="block text-[0.8125rem]">against buying each on its own, {{ money(plan.separate!) }}</span>
          </p>
          <p v-else-if="plan.separate != null && plan.buys.length" class="px-4 py-2 text-sm text-muted-foreground">
            Buying each on its own is already the cheapest way.
          </p>
          <p v-if="!plan.exact" class="border-t border-rule px-4 py-2 text-xs text-muted-foreground">
            This list is large, so this is a very good plan rather than a guaranteed best one.
          </p>
          <!-- a target price: checked whenever the site is opened in this browser -->
          <div class="border-t border-rule px-4 py-2 text-sm">
            <p v-if="listTarget.target.value != null && !editingTarget" class="flex flex-wrap items-center gap-x-2 gap-y-1">
              <Target class="size-4 shrink-0" :class="met ? 'text-good' : 'text-muted-foreground'" />
              <span v-if="met" class="font-semibold text-good">Under your {{ money(listTarget.target.value) }} target</span>
              <span v-else>Target {{ money(listTarget.target.value) }}<template v-if="plan.unavailable.length"> · waiting for everything to be in stock</template><template v-else> · {{ money(plan.total - listTarget.target.value) }} to go</template></span>
              <button type="button" class="min-h-8 text-muted-foreground underline hover:text-foreground pointer-coarse:min-h-11" @click="editingTarget = true">Change</button>
              <button type="button" class="min-h-8 text-muted-foreground underline hover:text-foreground pointer-coarse:min-h-11" @click="clearTarget">Remove</button>
            </p>
            <form v-else class="flex flex-wrap items-center gap-2" @submit.prevent="saveTarget">
              <label for="list-target" class="text-muted-foreground">Tell me when this list is under</label>
              <span class="inline-flex items-center border-2 border-border bg-card">
                <span class="pl-2 text-muted-foreground">$</span>
                <input id="list-target" v-model="targetDraft" type="text" inputmode="decimal" autocomplete="off" :placeholder="String(Math.floor(plan.total * 0.9))" class="w-24 bg-transparent px-1.5 py-1 tabular-nums outline-none" />
              </span>
              <Button type="submit" variant="outline" size="sm" class="rounded-none border-2 border-border">Set</Button>
              <button v-if="editingTarget" type="button" class="min-h-8 text-muted-foreground underline hover:text-foreground" @click="editingTarget = false">Cancel</button>
              <span class="basis-full text-xs text-muted-foreground">Checked each time you open this site in this browser; a note shows on every page when it's met.</span>
            </form>
          </div>
        </div>

        <div v-if="plan.unavailable.length" class="flex gap-2 border-b-2 border-border bg-hivis p-4 text-sm text-hivis-ink">
          <TriangleAlert class="mt-0.5 size-4 shrink-0" />
          <p>
            Not in stock anywhere right now, so not included:
            <strong class="font-semibold">{{ plan.unavailable.map(name).join(", ") }}</strong>
          </p>
        </div>

        <ul>
          <li v-for="b in plan.buys" :key="b.listing.s" class="flex gap-3 border-b border-rule p-4 last:border-b-0">
            <a :href="b.listing.u" target="_blank" rel="noopener" class="shrink-0" tabindex="-1">
              <img v-if="b.listing.i" :src="thumb(b.listing.i)" alt="" class="size-14 border border-rule bg-well object-contain dark:mix-blend-multiply" />
              <span v-else class="flex size-14 items-center justify-center bg-well"><ImageOff class="size-5 text-well-ink" /></span>
            </a>
            <div class="min-w-0 flex-1">
              <div class="flex items-start justify-between gap-3">
                <a :href="b.listing.u" target="_blank" rel="noopener" class="line-clamp-2 text-sm leading-snug font-semibold hover:underline">
                  {{ shortName(b.listing.n) }}
                </a>
                <span class="text-right font-bold whitespace-nowrap">
                  <template v-if="b.count > 1"><span class="font-normal text-muted-foreground">{{ b.count }} × {{ money(b.listing.p) }}</span><br /></template>
                  {{ money(b.listing.p * b.count) }}
                </span>
              </div>
              <span class="mt-1 inline-block border border-current px-1.5 label-caps text-muted-foreground">{{ b.listing.bundle ? "Bundle" : "On its own" }}</span>
              <p v-if="b.listing.bundle" class="mt-1.5 text-[0.8125rem]">
                <span class="text-muted-foreground">For:</span>
                {{ b.covers.map(([s, n]) => name(s) + (n > 1 ? ` ×${n}` : "")).join(", ") }}
              </p>
              <p v-if="b.extras.length" class="mt-1 flex gap-1 text-[0.8125rem] font-semibold">
                <Gift class="mt-0.5 size-3.5 shrink-0 text-good" />
                <span>Also comes with {{ b.extras.map(([s, n]) => name(s) + (n > 1 ? ` ×${n}` : "")).join(", ") }}</span>
              </p>
            </div>
          </li>
        </ul>

        <div class="flex flex-wrap items-center justify-between gap-2 border-t-2 border-border px-4 py-3">
          <span class="text-sm">Send this plan to someone, or keep it for later.</span>
          <Button variant="outline" size="lg" class="rounded-none border-2 border-border pointer-coarse:h-11" @click="copyLink">
            <Check v-if="copied" /><Link2 v-else />
            {{ copied ? "Link copied" : "Copy link to this list" }}
          </Button>
        </div>
        <p class="border-t border-rule px-4 py-3 text-xs text-muted-foreground">
          Uses in-stock prices for single products and every bundle, collected once a day. Check prices on the store before buying.
        </p>
      </section>

      <!-- desktop, empty list: show where the answer will land -->
      <section v-else class="flex flex-col gap-2 border-2 border-dashed border-page-ink/50 p-6 max-lg:hidden lg:col-start-2 lg:row-start-1" aria-label="Plan">
        <h2 class="font-heading text-xl font-bold text-page-ink uppercase">Cheapest way to buy it</h2>
        <p class="max-w-md text-[0.9375rem] text-pretty text-page-muted">
          Your plan appears here: one total, every listing to buy, and anything a bundle adds for free. It checks every bundle and single item, so the total is the lowest in-stock price today.
        </p>
      </section>

      <section v-if="plan && history" class="label-stock lg:col-start-1 lg:row-start-2" aria-labelledby="hist-h">
        <!-- the list's price history: the plan re-run on each past day's prices.
             Desktop: under the list, so the two columns balance; phone: after the plan. -->
        <div class="flex flex-wrap items-center justify-between gap-2 border-b-2 border-border px-4 py-2.5">
          <h2 id="hist-h" class="font-heading text-xl font-bold uppercase">This list over time</h2>
          <ToneBadge v-if="history.atLow" :badge="{ text: 'Lowest yet', tone: 'good', hint: `The lowest this list has cost since ${shortDate(history.since)}` }" />
        </div>
        <div class="px-4 py-3">
          <p v-if="!history.todayComplete" class="mt-1.5 text-sm text-muted-foreground">
            Something on the list is out of stock today, so today's total can't be compared with other days.
          </p>
          <p v-else-if="!history.moved" class="mt-1.5 text-sm">
            {{ money(plan.total) }} every day since {{ shortDate(history.since) }}. Changes will show here.
          </p>
          <template v-else>
            <Sparkline :item="history.series" label="This list's total over time" class="mt-2 mb-1" />
          </template>
          <!-- low and high as a readout: the plan, and the same list with no bundles -->
          <table v-if="(history.todayComplete && history.moved) || history.aloneLo" class="mt-2 w-full text-sm">
            <thead>
              <tr class="label-caps text-muted-foreground">
                <th class="py-1 text-left font-bold"><span class="sr-only">Way to buy</span></th>
                <th class="py-1 pl-3 text-right font-bold">Low</th>
                <th class="py-1 pl-3 text-right font-bold">High</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="history.todayComplete && history.moved" class="border-t border-rule">
                <th scope="row" class="py-1.5 text-left font-semibold">Cheapest way</th>
                <td class="py-1.5 pl-3 text-right"><span class="font-semibold">{{ money(history.lo!.total) }}</span><span class="block text-xs text-muted-foreground">{{ shortDate(history.lo!.d) }}</span></td>
                <td class="py-1.5 pl-3 text-right"><span class="font-semibold">{{ money(history.hi!.total) }}</span><span class="block text-xs text-muted-foreground">{{ shortDate(history.hi!.d) }}</span></td>
              </tr>
              <tr v-if="history.aloneLo" class="border-t border-rule" title="What the list cost with no bundles, buying each item on its own">
                <th scope="row" class="py-1.5 text-left font-normal text-muted-foreground">{{ needs.size === 1 ? "On its own" : "Each on its own" }}</th>
                <template v-if="history.aloneHi!.separate! > history.aloneLo.separate!">
                  <td class="py-1.5 pl-3 text-right"><span class="font-semibold">{{ money(history.aloneLo.separate!) }}</span><span class="block text-xs text-muted-foreground">{{ shortDate(history.aloneLo.d) }}</span></td>
                  <td class="py-1.5 pl-3 text-right"><span class="font-semibold">{{ money(history.aloneHi!.separate!) }}</span><span class="block text-xs text-muted-foreground">{{ shortDate(history.aloneHi!.d) }}</span></td>
                </template>
                <td v-else colspan="2" class="py-1.5 pl-3 text-right"><span class="font-semibold">{{ money(history.aloneLo.separate!) }}</span><span class="block text-xs text-muted-foreground">every day</span></td>
              </tr>
            </tbody>
          </table>
          <ol v-if="history.changes.length > 1" class="mt-2 text-sm">
            <li v-for="c in history.changes" :key="c.d" class="flex items-baseline justify-between gap-3 border-t border-rule py-1.5">
              <span class="flex min-w-0 flex-1 flex-col gap-0.5">
                <span class="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span class="text-muted-foreground">{{ c.d === history.since ? `${shortDate(c.d)}, first seen` : shortDate(c.d) }}</span>
                  <ToneBadge v-if="history.moved && c.complete && c.total === history.lo!.total" :badge="{ text: 'Cheapest', tone: 'good', hint: `The lowest this list has cost since ${shortDate(history.since)}` }" />
                </span>
                <span v-for="h in howLines(c.buys)" :key="h.text" class="flex min-w-0 items-start gap-1 text-xs text-muted-foreground" :title="h.text">
                  <Gift v-if="h.bundle" class="mt-px size-3 shrink-0 text-good" aria-label="Bundle" />
                  <span class="line-clamp-2">{{ h.text }}</span>
                </span>
              </span>
              <span class="text-right whitespace-nowrap">
                <template v-if="!c.complete"><span class="text-xs text-muted-foreground">Not all in stock · </span></template>
                <span v-if="c.delta" class="mr-2 text-xs font-semibold" :class="c.delta < 0 ? 'text-good' : 'text-bad'">{{ c.delta < 0 ? "−" : "+" }}{{ money(Math.abs(c.delta)) }}</span>
                <span :class="c.complete ? 'font-semibold' : 'text-muted-foreground'">{{ money(c.total) }}</span>
                <span v-if="isBundled(c.buys) && c.separate != null && c.separate - c.total >= 0.005" class="block text-xs text-muted-foreground" :title="`Buying ${needs.size === 1 ? 'it' : 'each'} on its own that day`">{{ money(c.separate) }} alone</span>
              </span>
            </li>
          </ol>
          <p v-if="history.more" class="mt-1 text-xs text-muted-foreground">Latest five changes shown.</p>
        </div>

      </section>
    </div>
  </div>
</template>
