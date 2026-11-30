<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronRight, Rss, X } from "@lucide/vue";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import HistoryChart from "./HistoryChart.vue";
import SearchAutocomplete, { type Suggestion } from "./SearchAutocomplete.vue";
import { useFilters } from "@/composables/useFilters";
import { isProduct, loadHistory, oftenText, money, pct, shortDate, shortName, thumbUrl, type Item, type Product } from "@/lib/data";
import { rankMatches } from "@/lib/search";
import { feedUrl } from "@/lib/feeds";
import { changeRows, compareSeries, deltas, detailSeries, mainSeries, TODAY, valueAt } from "@/lib/history";

// One item's price over time, or that item against up to three others. The compared
// SKUs live in the URL (#q=SKU&vs=SKU2,SKU3) so a comparison can be shared like a filter.
const props = defineProps<{
  item: Item;
  bySku: Map<string, Product>;
  all: Map<string, Item>;
  trackedSince: string;
}>();

const MAX_COMPARE = 3;

// The page opens on the recent history in data.json; the rest fills in when it arrives.
loadHistory();

const { state } = useFilters();
const others = computed(() => state.vs.split(",").filter((s) => s && s !== props.item.s)
  .map((s) => props.all.get(s)).filter((p): p is Item => !!p).slice(0, MAX_COMPARE));
const comparing = computed(() => others.value.length > 0);
const items = computed(() => [props.item, ...others.value]);

const setOthers = (list: Item[]) => { state.vs = list.map((p) => p.s).join(","); };
const removeOther = (s: string) => setOthers(others.value.filter((p) => p.s !== s));

// Prices of very different things only line up on one axis as a percentage change.
const change = ref(false);

const series = computed(() => (comparing.value ? compareSeries(items.value) : detailSeries(props.item, props.bySku)));
const main = computed(() => mainSeries(props.item));
const moves = computed(() => deltas(main.value));
const moved = computed(() => main.value.points.filter((p) => p.v != null).length > 1);

const rows = computed(() => changeRows(series.value));
const signed = (v: number) => (v > 0 ? "+" : v < 0 ? "−" : "±") + money(Math.abs(v));
const tone = (v: number) => (v < 0 ? "text-good" : v > 0 ? "text-bad" : "text-muted-foreground");

// For each compared item: today, its range, and how far it has moved since first seen.
const table = computed(() => items.value.map((p, i) => {
  const s = mainSeries(p, i + 1);
  const first = s.points.find((x) => x.v != null);
  const now = valueAt(s.points, TODAY);
  return {
    p, slot: i + 1, now, lo: p.lo, hi: p.hi,
    since: first && first.v && now != null ? { d: first.d, pct: (now - first.v) / first.v, diff: now - first.v } : null,
  };
}));

/* ---------- picking items to compare ---------- */

const q = ref("");
const pool = computed(() => [...props.all.values()].filter((p) => p.s !== props.item.s && !others.value.some((o) => o.s === p.s)));
const groups = computed(() => [{
  label: "Products and bundles",
  items: rankMatches(pool.value, q.value, 6).map<Suggestion>((p) => ({
    id: p.s,
    label: shortName(p.n),
    detail: isProduct(p) ? "Product" : "Bundle",
    image: thumbUrl(p.i),
    aside: money(p.p),
    muted: !p.st,
  })),
}]);
function pick(s: Suggestion) {
  const p = props.all.get(s.id);
  if (p) setOthers([...others.value, p]);
  q.value = "";
}

const days = computed(() => Math.round((new Date(TODAY).getTime() - new Date(props.trackedSince).getTime()) / 86400000) + 1);
</script>

<template>
  <section class="label-stock flex min-w-0 flex-col gap-4 p-4" aria-labelledby="history-title">
    <header class="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <div>
        <h2 id="history-title" class="font-heading text-xl leading-tight font-bold uppercase">
          {{ comparing ? "Compared over time" : "Price history" }}
        </h2>
        <p class="text-[0.8125rem] text-muted-foreground">
          Prices collected once a day since {{ shortDate(trackedSince) }} ({{ days }} day{{ days === 1 ? "" : "s" }})<template v-if="comparing"> · cheapest way to buy each one</template>
        </p>
        <a v-if="!comparing" :href="feedUrl(item.s)" class="mt-0.5 inline-flex min-h-8 items-center gap-1 text-[0.8125rem] text-muted-foreground hover:text-foreground hover:underline pointer-coarse:min-h-11" title="An RSS feed of this item's price cuts and returns to stock, for any feed reader">
          <Rss class="size-3.5" /> Follow price cuts and restocks (RSS)
        </a>
      </div>
      <div v-if="comparing" class="flex border-2 border-border text-sm font-semibold" role="group" aria-label="Chart scale">
        <button type="button" class="min-h-8 px-2.5 pointer-coarse:min-h-11" :class="!change ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'" :aria-pressed="!change" @click="change = false">Price</button>
        <button type="button" class="min-h-8 px-2.5 pointer-coarse:min-h-11" :class="change ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'" :aria-pressed="change" @click="change = true">% change</button>
      </div>
    </header>

    <!-- one item: today against earlier points, only as far back as the history goes -->
    <dl v-if="!comparing && moves.length" class="grid grid-cols-[repeat(auto-fit,minmax(8.5rem,1fr))] gap-px border border-rule bg-rule">
      <div v-for="m in moves" :key="m.label" class="bg-card px-3 py-2">
        <dt class="label-caps text-muted-foreground">{{ m.label }}</dt>
        <dd class="font-heading text-xl leading-tight font-bold tabular-nums">{{ money(m.then) }}</dd>
        <dd class="text-[0.8125rem] font-semibold tabular-nums" :class="tone(m.diff)">
          <template v-if="Math.abs(m.diff) < 0.005">Same as now</template>
          <template v-else>Now {{ m.diff < 0 ? "down" : "up" }} {{ money(Math.abs(m.diff)) }} ({{ pct(m.pct) }})</template>
        </dd>
      </div>
    </dl>

    <p v-if="!comparing && item.pb" class="-mt-1 text-[0.8125rem]" :title="`Counted over the same window as the usual price`">
      <span class="font-semibold">{{ oftenText(item) }}.</span>
      <template v-if="item.pb[0] === item.pb[1] && item.hi > item.lo"> It hasn't cost more in that time.</template>
    </p>
    <HistoryChart :series="series" :change="comparing && change" />
    <p v-if="!comparing && !moved" class="-mt-2 text-[0.8125rem] text-muted-foreground">
      No price change since it was first seen on {{ shortDate(main.points[0]?.d ?? trackedSince) }}.
    </p>

    <!-- compared items: today and how far each has moved -->
    <div v-if="comparing" class="-mx-4 overflow-x-auto px-4">
      <table class="w-full min-w-[30rem] text-left text-[0.8125rem] tabular-nums">
        <thead class="label-caps text-muted-foreground">
          <tr class="border-b-2 border-border">
            <th class="py-1.5 pr-2 font-bold">Item</th>
            <th class="px-2 py-1.5 text-right font-bold">Today</th>
            <th class="px-2 py-1.5 text-right font-bold">Low</th>
            <th class="px-2 py-1.5 text-right font-bold">High</th>
            <th class="py-1.5 pl-2 text-right font-bold">Since first seen</th>
            <th class="w-9"><span class="sr-only">Remove</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in table" :key="r.p.s" class="border-b border-rule">
            <td class="py-1.5 pr-2">
              <span class="flex min-w-0 items-center gap-2">
                <span class="h-0.5 w-4 shrink-0" :style="{ background: `var(--series-${r.slot})` }" />
                <a :href="r.p.u" target="_blank" rel="noopener" class="line-clamp-2 font-semibold hover:underline" :title="r.p.n">{{ shortName(r.p.n) }}</a>
              </span>
            </td>
            <td class="px-2 py-1.5 text-right font-bold">{{ r.now != null ? money(r.now) : "—" }}</td>
            <td class="px-2 py-1.5 text-right">{{ money(r.lo) }}</td>
            <td class="px-2 py-1.5 text-right">{{ money(r.hi) }}</td>
            <td class="py-1.5 pl-2 text-right font-semibold whitespace-nowrap" :class="r.since ? tone(r.since.diff) : ''">
              <template v-if="!r.since">—</template>
              <template v-else-if="Math.abs(r.since.diff) < 0.005"><span class="text-muted-foreground">No change</span></template>
              <template v-else>{{ r.since.diff < 0 ? "Down" : "Up" }} {{ pct(r.since.pct) }}</template>
            </td>
            <td class="text-right">
              <button
                v-if="r.p.s !== item.s"
                type="button"
                class="inline-flex size-8 items-center justify-center hover:bg-muted pointer-coarse:size-11"
                :aria-label="`Stop comparing ${shortName(r.p.n)}`"
                :title="`Stop comparing ${shortName(r.p.n)}`"
                @click="removeOther(r.p.s)"
              ><X class="size-4" /></button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="flex flex-col gap-1.5">
      <template v-if="others.length < MAX_COMPARE">
        <p class="label-caps text-muted-foreground">Compare with another product or bundle</p>
        <SearchAutocomplete v-model="q" :groups="groups" placeholder="Search by name or SKU" label="Compare with" :empty-text="`Nothing matches “${q.trim()}”.`" @select="pick" @submit="groups[0].items[0] && pick(groups[0].items[0])" />
      </template>
      <p v-else class="text-[0.8125rem] text-muted-foreground">Comparing the most the chart can show clearly ({{ MAX_COMPARE + 1 }}). Remove one to add another.</p>
      <button v-if="comparing" type="button" class="inline-flex min-h-8 items-center gap-1 self-start text-[0.8125rem] text-muted-foreground hover:text-foreground hover:underline" @click="setOthers([])">
        <X class="size-3.5" /> Stop comparing
      </button>
    </div>

    <!-- every change as a table: the chart's numbers without hovering -->
    <Collapsible class="text-[0.8125rem]">
      <CollapsibleTrigger class="group flex min-h-8 w-full items-center gap-1 text-muted-foreground hover:text-foreground pointer-coarse:min-h-11">
        <ChevronRight class="size-4 transition-transform group-data-[state=open]:rotate-90" />
        Every price change ({{ rows.length }} date{{ rows.length === 1 ? "" : "s" }})
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div class="-mx-4 mt-1 max-h-96 overflow-auto px-4">
          <table class="w-full text-left tabular-nums">
            <thead class="label-caps sticky top-0 bg-card text-muted-foreground">
              <tr class="border-b-2 border-border">
                <th class="py-1.5 pr-2 font-bold">Date</th>
                <th v-for="s in series" :key="s.key" class="px-2 py-1.5 text-right font-bold">
                  <span class="inline-flex items-center gap-1.5"><span class="h-0.5 w-3 shrink-0" :style="{ background: `var(--series-${s.slot})` }" /><span class="max-w-36 truncate">{{ s.label }}</span></span>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in rows" :key="r.d" class="border-b border-rule">
                <td class="py-1.5 pr-2 whitespace-nowrap">{{ shortDate(r.d) }}</td>
                <td v-for="(c, i) in r.cells" :key="i" class="px-2 py-1.5 text-right whitespace-nowrap" :class="!c.changed && 'text-muted-foreground'">
                  <template v-if="c.v === undefined">—</template>
                  <template v-else-if="c.v === null">Out of stock</template>
                  <template v-else>
                    <span :class="c.changed && 'font-semibold'">{{ money(c.v) }}</span>
                    <span v-if="c.diff" class="ml-1.5 text-xs font-semibold" :class="tone(c.diff)">{{ signed(c.diff) }}</span>
                  </template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </CollapsibleContent>
    </Collapsible>
  </section>
</template>
