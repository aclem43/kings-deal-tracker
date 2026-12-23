#!/usr/bin/env python3
"""Build the static site into _site/ from data/products.json + data/changes.csv.

The site is organised around real products (not bundle listings). For each product
the "effective price" is the cheapest in-stock way to get it: on its own, or inside
any bundle that contains it. History, lows and the "usual price" all use that
effective price, because that is what you would actually pay.

Outputs:
  _site/index.html, assets/              (the built frontend, copied from web/dist/;
                                         run `npm run build` in web/ first)
  _site/data.json                        (products + bundles: today's state and the last
                                         90 days of history, all the cards need)
  _site/history.json                     (the whole history: each product's effective price,
                                         every listing's own price/stock change points;
                                         fetched only by the history page and shopping list)
  _site/feed.xml                         (RSS of recent effective-price drops)
  _site/feed/<sku>.xml                   (each item's own price cuts and restocks)
  _site/p/<slug>/index.html              (a static page per product, readable without
                                         JavaScript, so search engines can index it)
  _site/p/index.html                     (every product by department, linking to those pages)
  _site/sitemap.xml, robots.txt
"""
import csv
import datetime as dt
import html
import json
import pathlib
import re
import shutil
import statistics
from bisect import bisect_right
from collections import defaultdict
from email.utils import format_datetime
from xml.sax.saxutils import escape

import infer

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
WEB = ROOT / "web" / "dist"
OUT = ROOT / "_site"

TYPICAL_WINDOW_DAYS = 90
MIN_DAYS_FOR_TYPICAL = 14  # don't claim a "usual price" from a few days of data
TOP_BUNDLES = 3             # cheapest bundles listed on each product card
FEED_DAYS = 14
FEED_LIMIT = 200
ITEM_FEED_LIMIT = 30       # entries in each item's own alert feed (feed/<sku>.xml)
RECENT_DAYS = 90           # history kept in data.json for the card sparklines
SITE_URL = "https://aclem43.github.io/kings-deal-tracker/"  # links in the feeds, canonical URLs, sitemap
PAGES = "p"                # folder of the static product pages
FAVICON = "data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 32 32%27%3E%3Cpath d=%27M2 2h28v20l-8 8H2z%27 fill=%27%23f4c300%27/%3E%3Cpath d=%27M30 22h-8v8%27 fill=%27none%27 stroke=%27%2313110f%27 stroke-width=%272%27/%3E%3Cpath d=%27M7 10l6 6 4-4 7 7%27 fill=%27none%27 stroke=%27%2313110f%27 stroke-width=%273%27/%3E%3C/svg%3E"  # same as web/index.html
AEST = dt.timezone(dt.timedelta(hours=10))
SHOPIFY_SINCE = "2026-12-10"  # listings first seen since have no categories recorded (see infer.py)


def short(name):
    """'Kings Plus AK55 Fridge | 12V | ...' -> 'Kings Plus AK55 Fridge'."""
    return name.split(" | ")[0].split("|")[0].strip()


class History:
    """Price/stock change points per SKU, with point-in-time lookup."""

    def __init__(self, path):
        self.points = defaultdict(list)  # sku -> [(date, price, stock)] where stock is '1', '0' or 'gone'
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                self.points[row["sku"]].append((dt.date.fromisoformat(row["date"]), float(row["price"]), row["stock"]))
        self.dates = {sku: [p[0] for p in pts] for sku, pts in self.points.items()}

    def at(self, sku, day):
        i = bisect_right(self.dates.get(sku, []), day)
        return self.points[sku][i - 1] if i else None

    def current(self, sku):
        pts = self.points.get(sku)
        return pts[-1] if pts else None

    def live(self, sku):
        cur = self.current(sku)
        return cur is not None and cur[2] != "gone"


def daily_prices(points, start, end):
    """Expand (date, price, stock, ...) change points into one price per day in [start, end],
    counting only days it could be bought (in stock)."""
    out, i, price, stock = [], 0, None, None
    day = min(start, points[0][0])
    while day <= end:
        while i < len(points) and points[i][0] <= day:
            price, stock = points[i][1], points[i][2]
            i += 1
        if day >= start and price is not None and stock == "1":
            out.append(price)
        day += dt.timedelta(days=1)
    return out


def price_stats(points, today, cuts=None):
    """Low/high/usual/previous price for a (date, price, stock, ...) series ending today.

    Low, high and the usual price only count days it was in stock: a price nobody could
    pay isn't a low. The history line (`h`) still shows every listed day.
    `cuts`, when given, is the set of days the price really was cut. A lower price that
    came another way (a cheaper bundle back in stock, a new bundle) then isn't a "drop".
    """
    listed = [(d, p) for d, p, s, *_ in points if s != "gone"]
    buyable = [p for _, p, s, *_ in points if s == "1"] or [p for _, p in listed]
    price = points[-1][1]
    days_tracked = (today - points[0][0]).days + 1
    typical = None
    if days_tracked >= MIN_DAYS_FOR_TYPICAL:
        window = daily_prices(points, today - dt.timedelta(days=TYPICAL_WINDOW_DAYS - 1), today)
        if window:
            typical = round(statistics.median(window), 2)
    prev = next((p for _, p in reversed(listed[:-1]) if p != price), None)
    since = points[-1][0]  # the day the current price started
    for d, p in reversed(listed):
        if p != price:
            break
        since = d
    if cuts is not None and prev is not None and price < prev and since not in cuts:
        prev = None
    # How often it could be bought for today's price or less: [such days, days in stock], over
    # the same window as the usual price. Only once there is enough history, and only when
    # today's price can be paid.
    often = None
    if typical is not None and points[-1][2] == "1":
        often = [sum(1 for p in window if p <= price + 0.005), len(window)]
    return {
        "lo": min(buyable),
        "hi": max(buyable),
        "ty": typical,
        "pv": prev,
        "pd": since.isoformat() if prev is not None else None,
        "pb": often,
        "h": [[d.isoformat(), p] for d, p in listed],
    }


def recent(h, start):
    """[[iso date, price], ...] cut to `start` onward, opening with the price in effect then."""
    start_iso = start.isoformat()
    i = next((i for i, (d, _) in enumerate(h) if d >= start_iso), len(h))
    if i == 0:
        return h
    return [[start_iso, h[i - 1][1]]] + h[i:] if i == len(h) or h[i][0] > start_iso else h[i:]


def own_series(points):
    """The listing's own (date, price, in stock 0/1) change points; delisted counts as out of stock.
    The shopping list replays its plan on these to show what the list cost on each past day."""
    out = []
    for d, p, s in points:
        pt = [d.isoformat(), p, 1 if s == "1" else 0]
        if not out or out[-1][1:] != pt[1:]:
            out.append(pt)
    return out


def cheapest(hist, sku, bundles_with, day):
    """Cheapest in-stock way to get `sku` on `day`: (price, bundle sku or None), or None if nothing in stock."""
    options = []
    own = hist.at(sku, day)
    if own and own[2] == "1":
        options.append((own[1], ""))
    for b in bundles_with.get(sku, []):
        st = hist.at(b, day)
        if st and st[2] == "1":
            options.append((st[1], b))
    return min(options) if options else None


def effective_series(hist, sku, bundles_with):
    """Change points (date, price, stock, winning listing) of the effective price. Falls back to
    the standalone price when nothing is in stock; the winner is then None."""
    days = sorted({d for s in [sku, *bundles_with.get(sku, [])] for d in hist.dates.get(s, [])})
    out = []
    for day in days:
        own = hist.at(sku, day)
        if own is None:
            continue
        best = cheapest(hist, sku, bundles_with, day)
        if best:
            point = (day, best[0], "1", best[1] or sku)
        else:
            point = (day, own[1], "0" if own[2] != "gone" else "gone", None)
        if not out or out[-1][1:3] != point[1:3]:
            out.append(point)
    return out


def price_cuts(hist, series):
    """The days the effective price fell because a listing was really cut in price:
    [(day, old price, new price)].

    The effective price also falls when a cheaper bundle comes back into stock, or a new
    bundle is listed. Those aren't price cuts, so they don't count: the listing that wins
    after the fall must have been on sale, in stock, the day before at a higher price.
    """
    cuts = []
    for (d0, p0, s0, _), (d1, p1, s1, win) in zip(series, series[1:]):
        if s1 != "1" or s0 == "gone" or p1 >= p0:
            continue
        before = hist.at(win, d1 - dt.timedelta(days=1))
        if before and before[2] == "1" and before[1] > p1:
            cuts.append((d1, p0, p1))
    return cuts


def restocks(series):
    """[(day, price)] for each time it came back into stock (or back on sale) at `price`."""
    return [(d1, p1) for (_, _, s0, *_), (d1, p1, s1, *_) in zip(series, series[1:]) if s0 != "1" and s1 == "1"]


def events(cuts, back):
    """One item's alert-worthy moments, newest first: ("cut", day, old, new) / ("back", day, None, price)."""
    out = [("cut", d, p0, p1) for d, p0, p1 in cuts] + [("back", d, None, p) for d, p in back]
    out.sort(key=lambda e: e[1], reverse=True)
    return out[:ITEM_FEED_LIMIT]


def build(meta, hist, today):
    # A bundle with no known contents (infer.py couldn't work them out) is still a bundle,
    # never a product; it just has no parts to compare with.
    bundles = {s: m for s, m in meta.items() if infer.is_bundle(m, s) and hist.live(s)}
    bundles_with = defaultdict(list)  # component sku -> bundle skus that contain it
    for b, m in bundles.items():
        for part, _qty in m.get("parts", []):
            bundles_with[part].append(b)

    def base_fields(sku):
        m = meta[sku]
        return {"s": sku, "n": m["name"], "u": m["url"], "i": m.get("image", ""),
                "d": m.get("depts", []), "c": m.get("subs", []), "f": m.get("first_seen")}

    products, drops = [], []
    for sku, m in meta.items():
        if infer.is_bundle(m, sku) or not hist.live(sku):
            continue
        own_date, own_price, own_stock = hist.current(sku)
        series = effective_series(hist, sku, bundles_with)
        best_now = cheapest(hist, sku, bundles_with, today)
        price = best_now[0] if best_now else own_price
        via = best_now[1] if best_now else ""

        options = []
        for b in bundles_with.get(sku, []):
            _, bp, bst = hist.current(b)
            others = [f"{short(meta[s]['name'])}{f' ×{q}' if q > 1 else ''}"
                      for s, q in bundles[b]["parts"] if s != sku and s in meta]
            mine = next(q for s, q in bundles[b]["parts"] if s == sku)
            options.append({"s": b, "u": meta[b]["url"], "p": bp, "st": int(bst),
                            "x": others, "q": mine})
        options.sort(key=lambda o: (-o["st"], o["p"]))

        rec = base_fields(sku)
        rec.update({
            "p": price,
            "st": 1 if best_now else 0,
            "sp": own_price,
            "sst": int(own_stock),
            "via": via,
            # Only a saving on a price you could actually pay alone today.
            "sv": round((own_price - price) / own_price, 4) if via and own_price and own_stock == "1" else 0,
            "nb": len(options),
            "b": options[:TOP_BUNDLES],
        })
        cuts = price_cuts(hist, series)
        rec.update(price_stats(series, today, {d for d, _, _ in cuts}))
        rec["_ev"] = events(cuts, restocks(series))
        rec["o"] = own_series(hist.points[sku])
        products.append(rec)
        drops.extend((d, p0, p1, rec) for d, p0, p1 in cuts)

    bundle_recs = []
    for sku, m in bundles.items():
        _, price, stock = hist.current(sku)
        # Buying the parts separately is only a real alternative if every part is in stock
        # on its own today. Otherwise there is no parts price to compare with.
        parts_sum, missing = 0.0, 0
        for part, qty in m.get("parts", []):
            cur = hist.current(part)
            if cur and cur[2] == "1":
                parts_sum += qty * cur[1]
            else:
                missing += 1
        if missing:
            parts_sum = 0.0
        rec = base_fields(sku)
        rec.update({
            "p": price,
            "st": int(stock),
            "ps": round(parts_sum, 2),
            "pm": missing,  # parts that can't be bought on their own today
            "sv": round((parts_sum - price) / parts_sum, 4) if parts_sum else 0,
            "k": [s for s, _ in m.get("parts", [])],
            "kq": [q for _, q in m.get("parts", [])],  # how many of each part, in step with "k"
        })
        own = [(d, p, st, sku) for d, p, st in hist.points[sku]]
        rec.update(price_stats(hist.points[sku], today))
        rec["_ev"] = events(price_cuts(hist, own), restocks(own))
        rec["o"] = own_series(hist.points[sku])
        bundle_recs.append(rec)
    return products, bundle_recs, drops


def price_drops(cuts, today):
    """Recent real price cuts for the feed, newest and biggest first."""
    cutoff = today - dt.timedelta(days=FEED_DAYS)
    drops = [(d.isoformat(), (p0 - p1) / p0, prod, p0, p1) for d, p0, p1, prod in cuts if d >= cutoff]
    drops.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return drops[:FEED_LIMIT]


def item_link(rec):
    """The item's own page on this site (the store's page if SITE_URL isn't set)."""
    if not SITE_URL:
        return rec["u"]
    if rec.get("pg"):
        return f"{SITE_URL}{PAGES}/{rec['pg']}/"
    return SITE_URL + ("#q=" if "via" in rec else "#view=bundles&q=") + rec["s"]


def rss(title, link, description, now, entries):
    """An RSS 2.0 document. entries: [(day iso, title, link, description, guid)]."""
    items = []
    for day, t, l, desc, guid in entries:
        when = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(6), AEST)
        items.append(
            "<item>"
            f"<title>{escape(t)}</title>"
            f"<link>{escape(l)}</link>"
            f"<description>{escape(desc)}</description>"
            f"<guid isPermaLink=\"false\">{escape(guid)}</guid>"
            f"<pubDate>{format_datetime(when)}</pubDate>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>'
        f"<title>{escape(title)}</title>"
        f"<link>{escape(link)}</link>"
        f"<description>{escape(description)}</description>"
        f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>"
        + "".join(items)
        + "</channel></rss>\n"
    )


def write_feed(drops, now):
    entries = []
    for day, pct, prod, old, new in drops:
        how = "on its own" if not prod["via"] else "in a bundle"
        entries.append((day, f"{short(prod['n'])}: ${new:,.2f} (was ${old:,.2f}, -{pct:.0%})", item_link(prod),
                        f"Cheapest way to get it now: {how}.", f"{prod['s']}-{day}-{new:.2f}"))
    (OUT / "feed.xml").write_text(rss(
        "Kings / 4WD Supacentre price drops", SITE_URL or "https://www.4wdsupacentre.com.au/",
        "Products whose cheapest price (alone or in a bundle) was cut in the last two weeks.", now, entries))


def write_item_feeds(recs, now):
    """feed/<sku>.xml for every product and bundle: its price cuts and returns to stock,
    so a watch list can be followed in any feed reader. Written even when empty, so a
    subscription never breaks."""
    folder = OUT / "feed"
    folder.mkdir()
    for rec in recs:
        name = short(rec["n"])
        what = "cheapest price (alone or in a bundle)" if "via" in rec else "bundle price"
        entries = []
        for kind, day, old, new in rec.pop("_ev"):
            d = day.isoformat()
            if kind == "cut":
                title = f"{name}: ${new:,.2f} (was ${old:,.2f}, -{(old - new) / old:.0%})"
                desc = f"Its {what} was cut."
            else:
                title = f"{name}: back in stock at ${new:,.2f}"
                desc = f"It can be bought again; {what} ${new:,.2f}."
            entries.append((d, title, item_link(rec), desc, f"{rec['s']}-{kind}-{d}-{new:.2f}"))
        (folder / f"{rec['s']}.xml").write_text(rss(
            f"{name}: price cuts and restocks", item_link(rec),
            f"Price cuts and returns to stock for {rec['n']}, from Kings Deal Tracker (unofficial).", now, entries))


# ---------- static pages (for search engines and link previews) ----------

def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def assign_slugs(products):
    """Give each product `pg`, the folder of its page: the store's URL handle, which is
    readable and stays put, falling back to the SKU if the handle is missing or taken."""
    taken = set()
    for rec in products:
        slug = slugify(rec["u"].rstrip("/").rsplit("/", 1)[-1]) if rec.get("u") else ""
        if not slug or slug in taken:
            slug = "-".join(x for x in (slug, slugify(rec["s"])) if x)
        while slug in taken:
            slug += "-x"
        taken.add(slug)
        rec["pg"] = slug


def money(x):
    return f"${x:,.2f}"


def history_svg(h, today):
    """A step line of [[iso date, price], ...] running to `today`, as inline SVG (no JavaScript).
    The time axis ends today, so a price that has held since its last change keeps its width."""
    if len(h) < 2:
        return ""
    days = [dt.date.fromisoformat(d) for d, _ in h]
    prices = [p for _, p in h]
    lo, hi = min(prices), max(prices)
    end = max(today, days[-1])
    span_d = max((end - days[0]).days, 1)
    span_p = (hi - lo) or 1
    w, ht, pad = 600, 140, 8

    def x(d):
        return round(pad + (d - days[0]).days / span_d * (w - 2 * pad), 1)

    def y(p):
        return round(ht - pad - (p - lo) / span_p * (ht - 2 * pad), 1)

    path = [f"M{x(days[0])},{y(prices[0])}"]
    for d, p in zip(days[1:], prices[1:]):
        path.append(f"H{x(d)}V{y(p)}")
    path.append(f"H{x(end)}")
    label = f"Price from {money(prices[0])} on {days[0]:%-d %b %Y} to {money(prices[-1])} on {end:%-d %b %Y}"
    return (f'<svg class="chart" viewBox="0 0 {w} {ht}" role="img" aria-label="{html.escape(label)}">'
            f'<path d="{"".join(path)}" fill="none" stroke="currentColor" stroke-width="2.5" '
            f'vector-effect="non-scaling-stroke"/></svg>')


PAGE_CSS = """
:root{color-scheme:light dark;--bg:oklch(0.984 0.004 90);--ink:oklch(0.18 0.005 60);--muted:oklch(0.43 0.025 65);
--rule:oklch(0.86 0.015 80);--bar:oklch(0.17 0.005 60);--bar-ink:oklch(0.975 0.006 90);--hivis:oklch(0.837 0.171 90.3);
--good:oklch(0.47 0.13 150);--bad:oklch(0.52 0.19 28)}
@media (prefers-color-scheme:dark){:root{--bg:oklch(0.255 0.012 68);--ink:oklch(0.95 0.008 85);
--muted:oklch(0.77 0.02 78);--rule:oklch(0.4 0.012 68);--bar:oklch(0.13 0.008 65);--good:oklch(0.75 0.13 150);--bad:oklch(0.72 0.16 28)}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
a{color:inherit}.bar{background:var(--bar);color:var(--bar-ink);padding:.75rem 1rem}
.bar a{text-decoration:none;font-weight:700}.bar .brand{background:var(--hivis);color:oklch(0.18 0.01 70);padding:.1rem .4rem}
.bar span{opacity:.6;margin:0 .5rem}main,footer>div{max-width:52rem;margin:0 auto;padding:1.25rem 1rem}
.crumbs{font-size:.875rem;color:var(--muted)}.crumbs a{color:var(--muted)}
.top{display:flex;gap:1.25rem;flex-wrap:wrap;align-items:flex-start}
.top img{background:#fff;width:10rem;height:10rem;object-fit:contain;border:1px solid var(--rule)}
.top>div{flex:1;min-width:16rem}h1{font-size:1.5rem;line-height:1.2;margin:.25rem 0 .5rem}
.full{color:var(--muted);font-size:.875rem;margin:0 0 .75rem}.price{font-size:2rem;font-weight:800;margin:0}
.ok{color:var(--good)}.no{color:var(--bad)}dl{display:grid;grid-template-columns:max-content 1fr;gap:.25rem 1rem;margin:1rem 0}
dt{color:var(--muted)}dd{margin:0;font-variant-numeric:tabular-nums}h2{font-size:1.125rem;margin:1.75rem 0 .5rem}
.chart{width:100%;height:auto;color:var(--ink);border-bottom:1px solid var(--rule)}
.note{color:var(--muted);font-size:.875rem}ul.b{padding:0;list-style:none}ul.b li{border-top:1px solid var(--rule);padding:.6rem 0}
.actions a{display:inline-block;margin:.25rem .75rem .25rem 0;font-weight:600}
.cols{columns:18rem}.cols li{break-inside:avoid;margin:.2rem 0}.cols .p{color:var(--muted);font-variant-numeric:tabular-nums}
footer{background:var(--bar);color:oklch(0.78 0.015 80);font-size:.875rem;margin-top:2rem}
"""


def page_html(title, description, path, body, image="", ld=None, root="../../"):
    """A whole static page. `path` is its URL path under SITE_URL, for the canonical link."""
    url = SITE_URL + path
    e = html.escape
    head = [
        '<!doctype html>\n<html lang="en-AU">\n<head>\n<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="theme-color" content="#110f0d">',
        f"<title>{e(title)}</title>",
        f'<meta name="description" content="{e(description)}">',
        f'<link rel="canonical" href="{e(url)}">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="Kings Deal Tracker">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(description)}">',
        f'<meta property="og:url" content="{e(url)}">',
    ]
    if image:
        head += [f'<meta property="og:image" content="{e(image)}">', '<meta name="twitter:card" content="summary">']
    head.append(f'<link rel="icon" href="{FAVICON}">')
    if ld:
        head.append('<script type="application/ld+json">'
                    + json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") + "</script>")
    head.append(f'<link rel="stylesheet" href="{root}{PAGES}/page.css">\n</head>\n<body>')
    bar = (f'<header class="bar"><a class="brand" href="{root}">Kings Deal Tracker</a><span>/</span>'
           f'<a href="{root}{PAGES}/">All products</a></header>')
    foot = ('<footer><div>Unofficial and not affiliated with 4WD Supacentre. Prices are collected once a day '
            'from the public catalogue, and the usual price is the median over the last 90 days. Always check '
            'the price on <a href="https://www.4wdsupacentre.com.au/">4wdsupacentre.com.au</a> before buying.'
            '</div></footer>')
    return "\n".join(head) + "\n" + bar + "\n<main>\n" + body + "\n</main>\n" + foot + "\n</body>\n</html>\n"


def breadcrumbs(rec, root):
    """Breadcrumb HTML and its schema.org list: All products > department > category."""
    trail = [("All products", f"{root}{PAGES}/", f"{SITE_URL}{PAGES}/")]
    if rec.get("d"):
        anchor = "d-" + slugify(rec["d"][0])
        trail.append((rec["d"][0], f"{root}{PAGES}/#{anchor}", f"{SITE_URL}{PAGES}/#{anchor}"))
    links = " › ".join(f'<a href="{html.escape(h)}">{html.escape(n)}</a>' for n, h, _ in trail)
    if rec.get("c"):
        links += f" › {html.escape(rec['c'][0])}"
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, _, u) in enumerate(trail)]}
    return f'<nav class="crumbs" aria-label="Breadcrumb">{links}</nav>', ld


def product_page(rec, names, today):
    """The static page for one product record (as build() makes it, with its whole history)."""
    e = html.escape
    root = "../../"
    name = short(rec["n"])
    in_stock = rec["st"] == 1
    price = money(rec["p"])
    if rec["via"]:
        how = f"inside the {names.get(rec['via'], rec['via'])} bundle"
    else:
        how = "on its own"

    if not in_stock:
        how_html = f'<p class="no">Out of stock everywhere today. Last listed price on its own: {money(rec["sp"])}.</p>'
    elif rec["via"]:
        bundle = next((o for o in rec["b"] if o["s"] == rec["via"]), None)
        extras = f", which also includes {e(', '.join(bundle['x']))}" if bundle and bundle["x"] else ""
        href = bundle["u"] if bundle else rec["u"]
        alone = (f" On its own it costs {money(rec['sp'])}" + ("" if rec["sst"] else " (out of stock)") + ".")
        how_html = (f'<p>The cheapest way to get it today is inside the '
                    f'<a href="{e(href)}" rel="noopener">{e(names.get(rec["via"], rec["via"]))}</a> bundle{extras}.'
                    f'{alone}</p>')
    else:
        how_html = "<p>The cheapest way to get it today is on its own.</p>"

    stats = [("Lowest seen", money(rec["lo"])), ("Highest seen", money(rec["hi"]))]
    stats.append(("Usual price", money(rec["ty"]) + " (median, last 90 days)" if rec["ty"] is not None
                  else f"Not enough history yet (needs {MIN_DAYS_FOR_TYPICAL} days)"))
    if rec["pv"] is not None:
        stats.append(("Last price cut", f"from {money(rec['pv'])} on {dt.date.fromisoformat(rec['pd']):%-d %b %Y}"))
    if rec["pb"]:
        n, of = rec["pb"]
        stats.append(("How often", f"This price or less on {n} of {of} days in stock"))
    dl = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in stats)

    first = rec["h"][0][0] if rec["h"] else today.isoformat()
    chart = history_svg(rec["h"], today)
    chart_html = (f'<h2>Price history</h2>{chart}<p class="note">Cheapest in-stock price each day since '
                  f'{dt.date.fromisoformat(first):%-d %b %Y}, alone or in a bundle.</p>') if chart else ""

    bundles_html = ""
    if rec["b"]:
        items = []
        for o in rec["b"]:
            qty = f' <span class="note">(comes with {o["q"]})</span>' if o["q"] > 1 else ""
            extras = f'<br><span class="note">Also includes {e(", ".join(o["x"]))}</span>' if o["x"] else ""
            stock = "" if o["st"] else ' <span class="no">(out of stock)</span>'
            items.append(f'<li><a href="{e(o["u"])}" rel="noopener">{e(names.get(o["s"], o["s"]))}</a>: '
                         f'<strong>{money(o["p"])}</strong>{qty}{stock}{extras}</li>')
        more = (f'<p><a href="{root}#q={e(rec["s"])}">All {rec["nb"]} bundles with it in the tracker</a></p>'
                if rec["nb"] > len(rec["b"]) else "")
        bundles_html = f'<h2>Cheapest bundles that include it</h2><ul class="b">{"".join(items)}</ul>{more}'

    crumbs, crumbs_ld = breadcrumbs(rec, root)
    img = f'<img src="{e(rec["i"])}" alt="" width="160" height="160">' if rec.get("i") else ""
    stock_html = '<span class="ok">In stock</span>' if in_stock else '<span class="no">Out of stock</span>'
    full = f'<p class="full">{e(rec["n"])}</p>' if rec["n"] != name else ""
    body = f"""{crumbs}
<div class="top">{img}<div>
<h1>{e(name)} price history</h1>{full}
<p class="price">{price}</p>
<p>{stock_html} · today, {today:%-d %b %Y}</p>
</div></div>
{how_html}
<dl>{dl}</dl>
{chart_html}
{bundles_html}
<p class="actions"><a href="{e(rec['u'])}" rel="noopener">See it at 4wdsupacentre.com.au</a>
<a href="{root}#q={e(rec['s'])}">Open in the tracker</a>
<a href="{root}feed/{e(rec['s'])}.xml">RSS: price cuts and restocks</a></p>
<p class="note">SKU {e(rec['s'])}</p>"""

    if in_stock:
        desc = f"{name}: {price} today, cheapest {how}. Lowest seen {money(rec['lo'])}"
        desc += f", usual {money(rec['ty'])}." if rec["ty"] is not None else "."
    else:
        desc = f"{name}: out of stock today. Lowest seen {money(rec['lo'])}."
    desc += " Daily price history from 4WD Supacentre, bundles included."
    title = f"{name} price history: {price} | Kings Deal Tracker"
    return page_html(title, desc, f"{PAGES}/{rec['pg']}/", body, rec.get("i", ""), crumbs_ld, root)


def index_page(products, today):
    """p/index.html: every product by department, so each page is one link from somewhere."""
    e = html.escape
    by_dept = defaultdict(list)
    for rec in products:
        by_dept[rec["d"][0] if rec.get("d") else "Other"].append(rec)
    order = sorted(by_dept, key=lambda d: (d == "Other", -len(by_dept[d]), d))
    toc = " · ".join(f'<a href="#d-{slugify(d)}">{e(d)}</a>' for d in order)
    sections = []
    for d in order:
        items = []
        for rec in sorted(by_dept[d], key=lambda r: short(r["n"]).lower()):
            p = money(rec["p"]) if rec["st"] else "out of stock"
            items.append(f'<li><a href="{e(rec["pg"])}/">{e(short(rec["n"]))}</a> <span class="p">{p}</span></li>')
        sections.append(f'<h2 id="d-{slugify(d)}">{e(d)} ({len(items)})</h2><ul class="cols">{"".join(items)}</ul>')
    body = (f"<h1>Every 4WD Supacentre product, with today's price</h1>"
            f'<p class="note">{len(products)} products, updated {today:%-d %b %Y}. Each price is the cheapest '
            f'in-stock way to get it, on its own or inside a bundle.</p><p>{toc}</p>' + "".join(sections))
    return page_html("All 4WD Supacentre / Adventure Kings products and prices | Kings Deal Tracker",
                     f"Today's cheapest price for all {len(products)} 4WD Supacentre / Adventure Kings products, "
                     "bundles included, with each one's daily price history.",
                     f"{PAGES}/", body, root="../")


def write_pages(products, meta, today):
    """The product pages, their index, sitemap.xml and robots.txt. Needs each product's
    whole history in `h`, so it runs before data.json trims it."""
    names = {s: short(m["name"]) for s, m in meta.items()}
    folder = OUT / PAGES
    for rec in products:
        (folder / rec["pg"]).mkdir(parents=True)
        (folder / rec["pg"] / "index.html").write_text(product_page(rec, names, today))
    (folder / "index.html").write_text(index_page(products, today))
    (folder / "page.css").write_text(PAGE_CSS.strip() + "\n")

    urls = [(SITE_URL, today.isoformat()), (f"{SITE_URL}{PAGES}/", today.isoformat())]
    urls += [(f"{SITE_URL}{PAGES}/{r['pg']}/", r["h"][-1][0] if r["h"] else today.isoformat()) for r in products]
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"<url><loc>{escape(u)}</loc><lastmod>{d}</lastmod></url>\n" for u, d in urls)
        + "</urlset>\n")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}sitemap.xml\n")


def inference_summary(recorded, products, bundles):
    """One line on what infer.py filled in among the listed items, so a rise in bundles it
    can't read shows in the build log."""
    inferred = sum(1 for b in bundles if b["k"] and not recorded[b["s"]].get("parts"))
    unknown = sum(1 for b in bundles if not b["k"])
    placed = sum(1 for r in products + bundles
                 if r["d"] and not recorded[r["s"]].get("depts") and not recorded[r["s"]].get("subs"))
    return (f"inferred: contents for {inferred} bundles, {unknown} bundles with contents unknown, "
            f"categories for {placed} listings")


def main():
    now = dt.datetime.now(AEST)
    today = now.date()
    recorded = json.loads((DATA / "products.json").read_text())
    hist = History(DATA / "changes.csv")
    meta = infer.fill_gaps(recorded, lambda s: (hist.current(s) or (None, None))[1], SHOPIFY_SINCE)
    products, bundles, cuts = build(meta, hist, today)
    drops = price_drops(cuts, today)
    tracked_since = min((pts[0][0] for pts in hist.points.values()), default=today)

    if not (WEB / "index.html").exists():
        raise SystemExit(f"{WEB} is missing: run `npm ci && npm run build` in web/ first")
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(WEB, OUT)
    (OUT / ".nojekyll").write_text("")
    assign_slugs(products)
    write_item_feeds(products + bundles, now)  # takes each record's alert events out ("_ev")
    write_pages(products, meta, today)
    write_feed(drops, now)  # links to the pages, so before their slugs are taken out
    # The whole history goes to history.json; data.json keeps what every card needs.
    # A bundle's whole history is its own change points, so only products ship `h` there.
    start = today - dt.timedelta(days=RECENT_DAYS - 1)
    history = {"h": {}, "o": {}}
    for rec in products + bundles:
        rec.pop("pg", None)
        history["o"][rec["s"]] = rec.pop("o")
        if "via" in rec:
            history["h"][rec["s"]] = rec["h"]
        rec["h"] = recent(rec["h"], start)
    live = {p["s"] for p in products}
    part_names = {s: short(meta[s]["name"]) for b in bundles for s in b["k"] if s not in live and s in meta}

    # Names of everything no longer listed, so a list saved in a browser can still name it.
    listed = live | {b["s"] for b in bundles}
    gone = {s: short(m["name"]) for s, m in meta.items() if s not in listed}

    payload = {
        "generated": now.isoformat(timespec="minutes"),
        "trackedSince": tracked_since.isoformat(),
        "minDaysForTypical": MIN_DAYS_FOR_TYPICAL,
        "products": products,
        "bundles": bundles,
        "partNames": part_names,
        "gone": gone,
    }
    (OUT / "data.json").write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
    (OUT / "history.json").write_text(json.dumps(history, separators=(",", ":"), ensure_ascii=False))
    cheaper = sum(1 for p in products if p["via"])
    print(f"built {len(products)} products ({cheaper} cheapest in a bundle), {len(bundles)} bundles, "
          f"{len(drops)} recent drops -> {OUT}")
    print(inference_summary(recorded, products, bundles))


if __name__ == "__main__":
    main()
