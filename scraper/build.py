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
"""
import csv
import datetime as dt
import json
import pathlib
import shutil
import statistics
from bisect import bisect_right
from collections import defaultdict
from email.utils import format_datetime
from xml.sax.saxutils import escape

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
SITE_URL = "https://aclem43.github.io/kings-deal-tracker/"  # used for links in the RSS feed
AEST = dt.timezone(dt.timedelta(hours=10))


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
    bundles = {s: m for s, m in meta.items() if m.get("parts") and hist.live(s)}
    bundles_with = defaultdict(list)  # component sku -> bundle skus that contain it
    for b, m in bundles.items():
        for part, _qty in m["parts"]:
            bundles_with[part].append(b)

    def base_fields(sku):
        m = meta[sku]
        return {"s": sku, "n": m["name"], "u": m["url"], "i": m.get("image", ""),
                "d": m.get("depts", []), "c": m.get("subs", []), "f": m.get("first_seen")}

    products, drops = [], []
    for sku, m in meta.items():
        if m.get("parts") or not hist.live(sku):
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
        for part, qty in m["parts"]:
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
            "k": [s for s, _ in m["parts"]],
            "kq": [q for _, q in m["parts"]],  # how many of each part, in step with "k"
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


def main():
    now = dt.datetime.now(AEST)
    today = now.date()
    meta = json.loads((DATA / "products.json").read_text())
    hist = History(DATA / "changes.csv")
    products, bundles, cuts = build(meta, hist, today)
    drops = price_drops(cuts, today)
    tracked_since = min((pts[0][0] for pts in hist.points.values()), default=today)

    if not (WEB / "index.html").exists():
        raise SystemExit(f"{WEB} is missing: run `npm ci && npm run build` in web/ first")
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(WEB, OUT)
    (OUT / ".nojekyll").write_text("")
    write_item_feeds(products + bundles, now)  # takes each record's alert events out ("_ev")
    # The whole history goes to history.json; data.json keeps what every card needs.
    # A bundle's whole history is its own change points, so only products ship `h` there.
    start = today - dt.timedelta(days=RECENT_DAYS - 1)
    history = {"h": {}, "o": {}}
    for rec in products + bundles:
        history["o"][rec["s"]] = rec.pop("o")
        if "via" in rec:
            history["h"][rec["s"]] = rec["h"]
        rec["h"] = recent(rec["h"], start)
    live = {p["s"] for p in products}
    part_names = {s: short(meta[s]["name"]) for b in bundles for s in b["k"] if s not in live and s in meta}

    payload = {
        "generated": now.isoformat(timespec="minutes"),
        "trackedSince": tracked_since.isoformat(),
        "minDaysForTypical": MIN_DAYS_FOR_TYPICAL,
        "products": products,
        "bundles": bundles,
        "partNames": part_names,
    }
    (OUT / "data.json").write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
    (OUT / "history.json").write_text(json.dumps(history, separators=(",", ":"), ensure_ascii=False))
    write_feed(drops, now)
    cheaper = sum(1 for p in products if p["via"])
    print(f"built {len(products)} products ({cheaper} cheapest in a bundle), {len(bundles)} bundles, "
          f"{len(drops)} recent drops -> {OUT}")


if __name__ == "__main__":
    main()
