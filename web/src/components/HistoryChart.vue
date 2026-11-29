<script setup lang="ts">
import { computed, ref, useTemplateRef } from "vue";
import { useElementSize } from "@vueuse/core";
import { money, shortDate } from "@/lib/data";
import { dayNum, isoOf, TODAY, valueAt, type Series } from "@/lib/history";

// A step chart of one or more price series on one axis. `change` plots each series as a
// percentage of its own first price, so a $40 dry bag and a $900 fridge can share the axis.
// Hovering (or arrow keys once focused) reads every series on the day under the crosshair.
const props = defineProps<{ series: Series[]; change?: boolean }>();

const box = useTemplateRef<HTMLElement>("box");
const { width } = useElementSize(box);
const W = computed(() => Math.max(280, Math.round(width.value)));
const H = computed(() => (W.value < 480 ? 200 : 260));
// Line ends are labelled when there is room; the legend above always names them.
const endLabels = computed(() => W.value >= 560 && props.series.length <= 4);
const M = computed(() => ({ t: 14, r: endLabels.value ? 132 : 14, b: 26, l: 58 }));

const base = (s: Series) => s.points.find((p) => p.v != null)?.v ?? null;
const shown = (s: Series, v: number | null | undefined) => {
  if (v == null) return null;
  if (!props.change) return v;
  const b = base(s);
  return b ? ((v - b) / b) * 100 : null;
};

const x0 = computed(() => Math.min(...props.series.flatMap((s) => s.points.map((p) => dayNum(p.d)))));
const x1 = computed(() => Math.max(dayNum(TODAY), ...props.series.flatMap((s) => s.points.map((p) => dayNum(p.d))), x0.value + 1));

// Round tick steps (1, 2, 2.5, 5 × 10^n) over the values actually drawn.
const yAxis = computed(() => {
  const vals = props.series.flatMap((s) => s.points.map((p) => shown(s, p.v))).filter((v): v is number => v != null);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (props.change) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  if (lo === hi) { const pad = props.change ? 5 : Math.max(1, Math.abs(lo) * 0.05); lo -= pad; hi += pad; }
  const raw = (hi - lo) / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw)!;
  const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step;
  const ticks: number[] = [];
  for (let v = a; v <= b + step / 2; v += step) ticks.push(Math.round(v * 100) / 100);
  return { lo: a, hi: b, ticks, step };
});

const px = (day: number) => M.value.l + ((day - x0.value) / (x1.value - x0.value)) * (W.value - M.value.l - M.value.r);
const py = (v: number) => M.value.t + (1 - (v - yAxis.value.lo) / (yAxis.value.hi - yAxis.value.lo)) * (H.value - M.value.t - M.value.b);

const fmtTick = (v: number) => {
  if (props.change) return (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toLocaleString("en-AU", { maximumFractionDigits: 1 }) + "%";
  return "$" + v.toLocaleString("en-AU", { minimumFractionDigits: yAxis.value.step < 1 ? 2 : 0, maximumFractionDigits: yAxis.value.step < 1 ? 2 : 0 });
};
const fmt = (s: Series, v: number | null | undefined) => {
  if (v == null) return "Not available";
  if (!props.change) return money(v);
  const c = shown(s, v)!;
  return `${money(v)} (${c > 0 ? "+" : c < 0 ? "−" : "±"}${Math.abs(c).toFixed(1)}%)`;
};

const xTicks = computed(() => {
  const span = x1.value - x0.value;
  const max = Math.max(2, Math.floor((W.value - M.value.l - M.value.r) / 80));
  const step = Math.max(1, Math.ceil(span / max));
  const out: number[] = [];
  for (let d = x1.value; d >= x0.value; d -= step) out.unshift(d);
  return out;
});

// A step line that breaks wherever the value is null, running on to today.
const lines = computed(() => props.series.map((s) => {
  let d = "", open = false;
  s.points.forEach((p, i) => {
    const v = shown(s, p.v);
    const a = px(dayNum(p.d));
    const b = px(i + 1 < s.points.length ? dayNum(s.points[i + 1].d) : x1.value);
    if (v == null) { open = false; return; }
    d += open ? `V${py(v).toFixed(1)}H${b.toFixed(1)}` : `M${a.toFixed(1)},${py(v).toFixed(1)}H${b.toFixed(1)}`;
    open = true;
  });
  const last = shown(s, valueAt(s.points, isoOf(x1.value)));
  return { s, d, end: last == null ? null : py(last) };
}));

// Line-end labels, pushed apart so they never overlap, with a short leader back to the line.
const labels = computed(() => {
  if (!endLabels.value) return [];
  const rows = lines.value.filter((l) => l.end != null).map((l) => ({ ...l, y: l.end! })).sort((a, b) => a.y - b.y);
  const GAP = 30;
  for (let i = 1; i < rows.length; i++) rows[i].y = Math.max(rows[i].y, rows[i - 1].y + GAP);
  const over = rows.length ? rows[rows.length - 1].y - (H.value - M.value.b) : 0;
  if (over > 0) for (const r of rows) r.y -= over;
  for (let i = rows.length - 2; i >= 0; i--) rows[i].y = Math.min(rows[i].y, rows[i + 1].y - GAP);
  return rows.map((r) => ({ ...r, y: Math.max(M.value.t + 6, r.y) }));
});

/* ---------- hover and keyboard ---------- */

const hover = ref<number | null>(null);
function onMove(e: PointerEvent) {
  const r = (e.currentTarget as SVGElement).getBoundingClientRect();
  const frac = (e.clientX - r.left - M.value.l) / (r.width - M.value.l - M.value.r);
  hover.value = Math.min(x1.value, Math.max(x0.value, Math.round(x0.value + frac * (x1.value - x0.value))));
}
function onKey(e: KeyboardEvent) {
  const cur = hover.value ?? x1.value;
  const next = { ArrowLeft: cur - 1, ArrowRight: cur + 1, Home: x0.value, End: x1.value }[e.key];
  if (next == null) return;
  e.preventDefault();
  hover.value = Math.min(x1.value, Math.max(x0.value, next));
}
const tip = computed(() => {
  if (hover.value == null) return null;
  const day = isoOf(hover.value);
  const x = px(hover.value);
  return {
    x,
    left: x > W.value / 2,
    date: shortDate(day) + (day === TODAY ? " · today" : ""),
    rows: props.series.map((s) => {
      const v = valueAt(s.points, day);
      const y = shown(s, v);
      return { s, text: v === undefined ? "Not yet listed" : fmt(s, v), y: y == null ? null : py(y) };
    }),
  };
});

const summary = computed(() =>
  props.series.map((s) => `${s.label}: ` + s.points.map((p) => `${shortDate(p.d)} ${p.v == null ? "not available" : money(p.v)}`).join(", ")).join(". "));
</script>

<template>
  <div class="flex flex-col gap-2">
    <ul v-if="series.length > 1" class="flex flex-wrap gap-x-4 gap-y-1 text-[0.8125rem]" aria-label="Legend">
      <li v-for="s in series" :key="s.key" class="flex min-w-0 items-center gap-1.5">
        <span class="h-0.5 w-4 shrink-0" :style="{ background: `var(--series-${s.slot})` }" />
        <span class="truncate">{{ s.label }}</span>
      </li>
    </ul>

    <div ref="box" class="relative">
      <svg
        :width="W"
        :height="H"
        :viewBox="`0 0 ${W} ${H}`"
        class="block max-w-full touch-pan-y outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        role="img"
        tabindex="0"
        :aria-label="`Price history. ${summary}. Use the left and right arrow keys to read each day.`"
        @pointermove="onMove"
        @pointerdown="onMove"
        @pointerleave="hover = null"
        @blur="hover = null"
        @keydown="onKey"
      >
        <!-- recessive grid and axes -->
        <g class="text-[11px] tabular-nums" fill="currentColor">
          <template v-for="t in yAxis.ticks" :key="t">
            <line :x1="M.l" :x2="W - M.r" :y1="py(t)" :y2="py(t)" class="stroke-rule" :class="change && t === 0 && 'stroke-muted-foreground'" shape-rendering="crispEdges" />
            <text :x="M.l - 8" :y="py(t)" dy="0.32em" text-anchor="end" class="fill-muted-foreground">{{ fmtTick(t) }}</text>
          </template>
          <text v-for="(d, i) in xTicks" :key="d" :x="px(d)" :y="H - 6" :text-anchor="i === xTicks.length - 1 ? 'end' : i === 0 && px(d) - M.l < 24 ? 'start' : 'middle'" class="fill-muted-foreground">{{ shortDate(isoOf(d)) }}</text>
        </g>

        <path v-for="l in lines" :key="l.s.key" :d="l.d" fill="none" :stroke="`var(--series-${l.s.slot})`" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
        <circle v-for="l in lines.filter((x) => x.end != null)" :key="l.s.key + 'end'" :cx="px(x1)" :cy="l.end!" r="4.5" :fill="`var(--series-${l.s.slot})`" class="stroke-card" stroke-width="2" />

        <g v-for="l in labels" :key="l.s.key + 'lbl'" class="text-xs">
          <line v-if="Math.abs(l.y - l.end!) > 2" :x1="px(x1) + 6" :x2="px(x1) + 14" :y1="l.end!" :y2="l.y" class="stroke-muted-foreground" />
          <text :x="px(x1) + 16" :y="l.y" dy="-0.15em" class="fill-foreground font-semibold tabular-nums">{{ fmt(l.s, valueAt(l.s.points, TODAY)).replace(/ \(.*\)$/, "") }}</text>
          <text :x="px(x1) + 16" :y="l.y" dy="1.05em" class="fill-muted-foreground">{{ l.s.label.length > 18 ? l.s.label.slice(0, 17) + "…" : l.s.label }}</text>
        </g>

        <g v-if="tip" pointer-events="none">
          <line :x1="tip.x" :x2="tip.x" :y1="M.t" :y2="H - M.b" class="stroke-foreground" stroke-width="1" />
          <circle v-for="r in tip.rows.filter((r) => r.y != null)" :key="r.s.key" :cx="tip.x" :cy="r.y!" r="4" :fill="`var(--series-${r.s.slot})`" class="stroke-card" stroke-width="2" />
        </g>
      </svg>

      <div
        v-if="tip"
        class="pointer-events-none absolute top-1 z-10 min-w-40 border-2 border-border bg-popover px-2.5 py-1.5 text-[0.8125rem] text-popover-foreground shadow-sm"
        :style="tip.left ? { right: `${W - tip.x + 10}px` } : { left: `${tip.x + 10}px` }"
        aria-hidden="true"
      >
        <p class="label-caps text-muted-foreground">{{ tip.date }}</p>
        <p v-for="r in tip.rows" :key="r.s.key" class="flex items-center gap-1.5 whitespace-nowrap">
          <span class="h-0.5 w-3 shrink-0" :style="{ background: `var(--series-${r.s.slot})` }" />
          <strong class="font-bold tabular-nums">{{ r.text }}</strong>
          <span v-if="series.length > 1" class="max-w-40 truncate text-muted-foreground">{{ r.s.label }}</span>
        </p>
      </div>
    </div>
  </div>
</template>
