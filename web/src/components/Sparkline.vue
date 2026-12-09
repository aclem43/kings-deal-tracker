<script setup lang="ts">
import { computed, ref } from "vue";
import { DAY, money, shortDate, today, type Item } from "@/lib/data";

// Takes an item, or any series with the same shape (the shopping list's total over time).
type Series = Pick<Item, "h" | "lo" | "hi" | "p">;
const props = defineProps<{ item: Series; label?: string }>();

const W = 200, H = 36, PAD = 4;
// Under a week of history every change crowds into the right-hand edge, so the chart waits;
// the low/high line under it says the same thing in words until then.
const MIN_SPAN_DAYS = 7;

// A step line: prices hold until the next change, then the line runs on to today.
// Drawn only once the price has actually moved; a flat line carries no information.
// No area fill: with a short history a single drop would shade the whole strip into a block.
const chart = computed(() => {
  const h = props.item.h;
  if (h.length < 2) return null;
  const pts = h.map(([d, v]) => [new Date(d).getTime(), v] as const);
  const end = Math.max(today.getTime(), pts[pts.length - 1][0]);
  if (end - pts[0][0] < MIN_SPAN_DAYS * DAY) return null;
  const start = pts[0][0];
  // Scale to the line itself: lo/hi count only in-stock days, and the line also shows
  // out-of-stock prices.
  const vals = [...pts.map((pt) => pt[1]), props.item.p];
  const lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) return null;
  const x = (t: number) => ((t - start) / (end - start)) * W;
  const y = (v: number) => PAD + (1 - (v - lo) / (hi - lo)) * (H - 2 * PAD);
  let d = `M${x(pts[0][0]).toFixed(1)},${y(pts[0][1]).toFixed(1)}`;
  for (let i = 1; i < pts.length; i++) d += `H${x(pts[i][0]).toFixed(1)}V${y(pts[i][1]).toFixed(1)}`;
  d += `H${W}`;
  return {
    d,
    pts,
    start,
    end,
    x,
    y,
    cy: y(props.item.p),
    label: (props.label ?? "Price history") + ": " + h.map(([dd, v]) => `${dd} ${money(v)}`).join(", "),
  };
});

// Hovering reads the price on the day under the pointer.
const hoverT = ref<number | null>(null);
function onMove(e: PointerEvent) {
  const c = chart.value;
  if (!c) return;
  const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
  const frac = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  hoverT.value = Math.round((c.start + frac * (c.end - c.start)) / DAY) * DAY;
}
const tip = computed(() => {
  const c = chart.value;
  if (!c || hoverT.value == null) return null;
  const t = Math.min(c.end, Math.max(c.start, hoverT.value));
  let v = c.pts[0][1];
  for (const [pt, pv] of c.pts) if (pt <= t) v = pv;
  const iso = new Date(t).toISOString().slice(0, 10);
  const left = (c.x(t) / W) * 100;
  return {
    left,
    top: (c.y(v) / H) * 100,
    flip: left > 50,
    date: shortDate(iso) + (t >= today.getTime() ? " · today" : ""),
    price: money(v),
  };
});
</script>

<template>
  <div
    v-if="chart"
    class="relative h-9 w-full touch-pan-y"
    @pointermove="onMove"
    @pointerdown="onMove"
    @pointerleave="hoverT = null"
  >
    <svg
      class="absolute inset-0 h-full w-full overflow-visible"
      :viewBox="`0 0 ${W} ${H}`"
      preserveAspectRatio="none"
      role="img"
      :aria-label="chart.label"
    >
      <line x1="0" :y1="H - 0.5" :x2="W" :y2="H - 0.5" class="stroke-rule" vector-effect="non-scaling-stroke" />
      <path :d="chart.d" class="fill-none stroke-foreground" stroke-width="1.5" vector-effect="non-scaling-stroke" />
    </svg>
    <span
      class="absolute right-0 size-2 translate-x-1/2 -translate-y-1/2 bg-foreground ring-2 ring-card"
      :style="{ top: `${(chart.cy / H) * 100}%` }"
    />
    <template v-if="tip">
      <span class="pointer-events-none absolute inset-y-0 w-px -translate-x-1/2 bg-muted-foreground" :style="{ left: `${tip.left}%` }" />
      <span
        class="pointer-events-none absolute size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground ring-2 ring-card"
        :style="{ left: `${tip.left}%`, top: `${tip.top}%` }"
      />
      <div
        class="pointer-events-none absolute bottom-full z-10 mb-1 border-2 border-border bg-popover px-2 py-1 text-xs whitespace-nowrap text-popover-foreground shadow-sm"
        :class="tip.flip ? '-translate-x-full' : ''"
        :style="tip.flip ? { left: `calc(${tip.left}% - 6px)` } : { left: `calc(${tip.left}% + 6px)` }"
        aria-hidden="true"
      >
        <span class="text-muted-foreground">{{ tip.date }}</span>
        <strong class="ml-1.5 font-bold tabular-nums">{{ tip.price }}</strong>
      </div>
    </template>
  </div>
</template>
