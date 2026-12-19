"""Tests for scraper/build.py. Run from the repo root: python3 -m unittest discover -s scraper/tests"""
import csv
import datetime as dt
import pathlib
import sys
import tempfile
import unittest
from collections import defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import build  # noqa: E402

D0 = dt.date(2026, 1, 1)


def day(n):
    return D0 + dt.timedelta(days=n)


def history(rows):
    """A History from [(day number, sku, price, stock)]."""
    path = pathlib.Path(tempfile.mkdtemp()) / "changes.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "sku", "price", "stock"])
        for n, sku, price, stock in rows:
            w.writerow([day(n).isoformat(), sku, f"{price:.2f}", stock])
    return build.History(path)


BUNDLES_WITH = {"P": ["B"]}


class EffectivePrice(unittest.TestCase):
    def test_cheapest_in_stock_way_wins(self):
        h = history([(0, "P", 100, "1"), (0, "B", 80, "1"), (3, "B", 80, "0")])
        s = build.effective_series(h, "P", BUNDLES_WITH)
        self.assertEqual([(p[0], p[1], p[2], p[3]) for p in s],
                         [(day(0), 80.0, "1", "B"), (day(3), 100.0, "1", "P")])

    def test_falls_back_to_own_price_when_nothing_in_stock(self):
        h = history([(0, "P", 100, "0")])
        s = build.effective_series(h, "P", {})
        self.assertEqual(s, [(day(0), 100.0, "0", None)])


class PriceCuts(unittest.TestCase):
    def cuts(self, rows):
        h = history(rows)
        return build.price_cuts(h, build.effective_series(h, "P", BUNDLES_WITH))

    def test_a_real_cut_counts(self):
        self.assertEqual(self.cuts([(0, "P", 100, "1"), (0, "B", 90, "1"), (5, "B", 70, "1")]),
                         [(day(5), 90.0, 70.0)])

    def test_a_cheaper_bundle_back_in_stock_is_not_a_cut(self):
        self.assertEqual(self.cuts([(0, "P", 100, "1"), (0, "B", 80, "1"), (3, "B", 80, "0"), (6, "B", 80, "1")]), [])

    def test_a_new_bundle_is_not_a_cut(self):
        self.assertEqual(self.cuts([(0, "P", 100, "1"), (5, "B", 60, "1")]), [])

    def test_a_cut_while_out_of_stock_is_not_a_cut(self):
        self.assertEqual(self.cuts([(0, "P", 100, "1"), (4, "P", 60, "0")]), [])


class Stats(unittest.TestCase):
    def test_low_high_and_usual_count_only_in_stock_days(self):
        h = history([(0, "P", 100, "1"), (3, "P", 40, "0"), (6, "P", 100, "1")])
        st = build.price_stats(h.points["P"], day(20))
        self.assertEqual((st["lo"], st["hi"], st["ty"]), (100.0, 100.0, 100.0))
        # The history line still shows the out-of-stock price.
        self.assertIn([day(3).isoformat(), 40.0], st["h"])

    def test_no_usual_price_before_enough_history(self):
        h = history([(0, "P", 100, "1")])
        st = build.price_stats(h.points["P"], day(build.MIN_DAYS_FOR_TYPICAL - 2))
        self.assertIsNone(st["ty"])
        self.assertIsNone(st["pb"])

    def test_how_often_todays_price_came_up(self):
        # 100 for days 0-9, 80 from day 10: today (day 19) is 80, seen on 10 of 20 days.
        h = history([(0, "P", 100, "1"), (10, "P", 80, "1")])
        st = build.price_stats(h.points["P"], day(19))
        self.assertEqual(st["pb"], [10, 20])

    def test_no_how_often_when_out_of_stock_today(self):
        h = history([(0, "P", 100, "1"), (10, "P", 80, "0")])
        self.assertIsNone(build.price_stats(h.points["P"], day(19))["pb"])

    def test_previous_price_only_after_a_real_cut(self):
        rows = [(0, "P", 100, "1"), (0, "B", 80, "1"), (3, "B", 80, "0"), (6, "B", 80, "1")]
        h = history(rows)
        s = build.effective_series(h, "P", BUNDLES_WITH)
        cut_days = {d for d, _, _ in build.price_cuts(h, s)}
        self.assertIsNone(build.price_stats(s, day(8), cut_days)["pv"])
        self.assertEqual(build.price_stats(s, day(8))["pv"], 100.0)


class Recent(unittest.TestCase):
    H = [["2026-01-01", 10], ["2026-03-01", 8], ["2026-05-01", 9]]

    def test_cut_to_the_window_opening_with_the_price_then(self):
        self.assertEqual(build.recent(self.H, dt.date(2026, 2, 1)),
                         [["2026-02-01", 10], ["2026-03-01", 8], ["2026-05-01", 9]])

    def test_window_on_a_change_point(self):
        self.assertEqual(build.recent(self.H, dt.date(2026, 3, 1)), self.H[1:])

    def test_window_before_the_history(self):
        self.assertEqual(build.recent(self.H, dt.date(2025, 1, 1)), self.H)

    def test_window_after_the_last_change(self):
        self.assertEqual(build.recent(self.H, dt.date(2026, 6, 1)), [["2026-06-01", 9]])


class Events(unittest.TestCase):
    def test_restocks_and_cuts_newest_first(self):
        s = [(day(0), 100.0, "1"), (day(2), 100.0, "0"), (day(4), 100.0, "1")]
        back = build.restocks(s)
        self.assertEqual(back, [(day(4), 100.0)])
        ev = build.events([(day(6), 100.0, 90.0)], back)
        self.assertEqual([e[0] for e in ev], ["cut", "back"])


class BuildRecords(unittest.TestCase):
    META = {
        "A": {"name": "Part A | x", "url": "u/A", "first_seen": "2026-01-01"},
        "C": {"name": "Part C", "url": "u/C", "first_seen": "2026-01-01"},
        "B": {"name": "Bundle B", "url": "u/B", "parts": [["A", 1], ["C", 2]], "first_seen": "2026-01-01"},
    }

    def test_parts_price_needs_every_part_in_stock(self):
        h = history([(0, "A", 50, "1"), (0, "C", 30, "1"), (0, "B", 90, "1")])
        _, bundles, _ = build.build(self.META, h, day(1))
        self.assertEqual((bundles[0]["ps"], bundles[0]["pm"]), (110.0, 0))
        self.assertAlmostEqual(bundles[0]["sv"], (110 - 90) / 110, places=4)

        h = history([(0, "A", 50, "1"), (0, "C", 30, "0"), (0, "B", 90, "1")])
        _, bundles, _ = build.build(self.META, h, day(1))
        self.assertEqual((bundles[0]["ps"], bundles[0]["pm"], bundles[0]["sv"]), (0, 1, 0))

    def test_no_saving_over_an_alone_price_that_cant_be_paid(self):
        h = history([(0, "A", 100, "0"), (0, "C", 30, "1"), (0, "B", 90, "1")])
        products, _, _ = build.build(self.META, h, day(1))
        a = next(p for p in products if p["s"] == "A")
        self.assertEqual((a["via"], a["sv"]), ("B", 0))


class Feeds(unittest.TestCase):
    def test_rss_escapes_and_lists_entries(self):
        now = dt.datetime(2026, 1, 2, 6, tzinfo=build.AEST)
        xml = build.rss("A & B", "https://x.test/", "d", now, [("2026-01-02", "T <1>", "https://x.test/#q=A", "desc", "g1")])
        self.assertIn("<title>A &amp; B</title>", xml)
        self.assertIn("<title>T &lt;1&gt;</title>", xml)
        self.assertEqual(xml.count("<item>"), 1)

    def test_product_feed_links_to_its_page(self):
        self.assertEqual(build.item_link({"s": "A", "via": "", "pg": "a-thing", "u": "u"}),
                         build.SITE_URL + "p/a-thing/")
        self.assertTrue(build.item_link({"s": "B", "u": "u"}).endswith("#view=bundles&q=B"))


class Pages(unittest.TestCase):
    META = {
        "A": {"name": "Swag <Deluxe> | 12V", "url": "https://store.test/products/kings-swag", "depts": ["Camping"],
              "subs": ["Swags"], "first_seen": "2026-01-01"},
        "C": {"name": "Pillow", "url": "https://store.test/products/pillow", "first_seen": "2026-01-01"},
        "B": {"name": "Swag + Pillow", "url": "https://store.test/products/swag-pillow", "parts": [["A", 1], ["C", 1]],
              "first_seen": "2026-01-01"},
    }

    def products(self):
        h = history([(0, "A", 120, "1"), (0, "C", 20, "1"), (0, "B", 100, "1"), (20, "B", 90, "1")])
        products, _, _ = build.build(self.META, h, day(30))
        build.assign_slugs(products)
        return {p["s"]: p for p in products}, h

    def test_slug_is_the_store_handle_unless_taken(self):
        recs = [{"s": "X_1", "u": "https://s.test/products/Same"}, {"s": "X_2", "u": "https://s.test/products/same"},
                {"s": "Y.3", "u": ""}]
        build.assign_slugs(recs)
        self.assertEqual([r["pg"] for r in recs], ["same", "same-x-2", "y-3"])

    def test_page_has_its_content_without_javascript(self):
        products, _ = self.products()
        page = build.product_page(products["A"], {s: build.short(m["name"]) for s, m in self.META.items()}, day(30))
        self.assertIn("<title>Swag &lt;Deluxe&gt; price history: $90.00 | Kings Deal Tracker</title>", page)
        self.assertIn(f'<link rel="canonical" href="{build.SITE_URL}p/kings-swag/">', page)
        self.assertIn("inside the <a", page)
        self.assertIn("Swag + Pillow</a> bundle, which also includes Pillow", page)
        self.assertIn("<svg", page)  # the history chart
        self.assertIn('"@type": "BreadcrumbList"', page)
        self.assertNotIn("<Deluxe>", page)

    def test_chart_time_axis_runs_to_today(self):
        # $100 for 10 days, then $80 for the 30 days since: the drop sits a quarter of the way along.
        svg = build.history_svg([[day(0).isoformat(), 100.0], [day(10).isoformat(), 80.0]], day(40))
        path = svg.split(' d="')[1].split('"')[0]
        self.assertEqual(path, "M8.0,8.0H154.0V132.0H592.0")
        self.assertIn(f"on {day(40):%-d %b %Y}", svg)

    def test_writes_pages_sitemap_and_robots(self):
        products, _ = self.products()
        out = pathlib.Path(tempfile.mkdtemp())
        old, build.OUT = build.OUT, out
        try:
            build.write_pages(list(products.values()), self.META, day(30))
        finally:
            build.OUT = old
        self.assertTrue((out / "p" / "kings-swag" / "index.html").exists())
        self.assertIn('href="kings-swag/"', (out / "p" / "index.html").read_text())
        sitemap = (out / "sitemap.xml").read_text()
        self.assertEqual(sitemap.count("<url>"), 2 + len(products))
        self.assertIn(f"<loc>{build.SITE_URL}p/kings-swag/</loc><lastmod>{day(20).isoformat()}</lastmod>", sitemap)
        self.assertIn(f"Sitemap: {build.SITE_URL}sitemap.xml", (out / "robots.txt").read_text())


if __name__ == "__main__":
    unittest.main()
