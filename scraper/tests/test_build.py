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


if __name__ == "__main__":
    unittest.main()
