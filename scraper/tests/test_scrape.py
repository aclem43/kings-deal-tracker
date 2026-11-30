"""Tests for scraper/scrape.py, with the store's API stubbed out.
Run from the repo root: python3 -m unittest discover -s scraper/tests"""
import csv
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import scrape  # noqa: E402


def item(sku, price, stock="IN_STOCK", parts=None):
    it = {
        "__typename": "BundleProduct" if parts else "SimpleProduct",
        "sku": sku, "name": f"Item  {sku}", "url_key": sku.lower(), "url_suffix": ".html",
        "stock_status": stock, "small_image": {"url": f"https://img.test/{sku}.jpg?x=1"},
        "categories": [{"name": "Camping", "level": 2, "url_path": "camping"},
                       {"name": "Chairs", "level": 3, "url_path": "camping/chairs"},
                       {"name": "Black Friday", "level": 3, "url_path": "specials/bf"}],
        "price_range": {"minimum_price": {"final_price": {"value": price}}},
    }
    if parts:
        it["items"] = [{"options": [{"quantity": q, "product": {"sku": s}}]} for s, q in parts]
    return it


class Parse(unittest.TestCase):
    def test_listing_fields(self):
        got = scrape.parse([item("A", 10), item("B", 25, "OUT_OF_STOCK", [("A", 2), ("C", 1)]), None,
                            {"__typename": "GiftCardProduct", "sku": "G"}])
        self.assertEqual(sorted(got), ["A", "B"])
        a, b = got["A"], got["B"]
        self.assertEqual((a["name"], a["price"], a["stock"], a["type"]), ("Item A", 10.0, 1, "simple"))
        self.assertEqual(a["image"], "https://img.test/A.jpg")
        self.assertEqual((a["depts"], a["subs"], a["tags"]), (["Camping"], ["Chairs"], ["Black Friday"]))
        self.assertEqual((b["stock"], b["parts"]), (0, [["A", 2], ["C", 1]]))


class Main(unittest.TestCase):
    """The daily run against a temporary data folder."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.patches = [
            mock.patch.object(scrape, "DATA", self.dir),
            mock.patch.object(scrape, "PRODUCTS_FILE", self.dir / "products.json"),
            mock.patch.object(scrape, "CHANGES_FILE", self.dir / "changes.csv"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def run_day(self, listings, by_sku=()):
        current = scrape.parse(listings)
        with mock.patch.object(scrape, "scrape", return_value=(current, len(current))), \
                mock.patch.object(scrape, "fetch_skus", return_value=list(by_sku)) as fetch:
            scrape.main()
        return fetch

    def rows(self):
        with (self.dir / "changes.csv").open(newline="") as f:
            return [(r["sku"], r["price"], r["stock"]) for r in csv.DictReader(f)]

    def test_records_only_changes(self):
        listings = [item(f"S{i}", 10 + i) for i in range(10)]
        self.run_day(listings)
        self.assertEqual(len(self.rows()), 10)
        listings[0]["price_range"]["minimum_price"]["final_price"]["value"] = 5
        self.run_day(listings)
        self.assertEqual(self.rows()[-1], ("S0", "5.00", "1"))
        self.assertEqual(len(self.rows()), 11)
        meta = json.loads((self.dir / "products.json").read_text())
        self.assertEqual(len(meta), 10)

    def test_a_listing_missed_by_the_pull_but_found_by_sku_is_not_delisted(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        fetch = self.run_day(listings[1:], by_sku=[listings[0]])
        fetch.assert_called_once_with(["S0"])
        self.assertNotIn(("S0", "10.00", "gone"), self.rows())

    def test_a_listing_the_store_no_longer_has_is_delisted(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        self.run_day(listings[1:], by_sku=[])
        self.assertEqual(self.rows()[-1], ("S0", "10.00", "gone"))

    def test_a_partial_pull_saves_nothing(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        before = (self.dir / "changes.csv").read_text()
        current = scrape.parse(listings[:5])
        with mock.patch.object(scrape, "scrape", return_value=(current, 10)), self.assertRaises(SystemExit):
            scrape.main()
        self.assertEqual((self.dir / "changes.csv").read_text(), before)


if __name__ == "__main__":
    unittest.main()
