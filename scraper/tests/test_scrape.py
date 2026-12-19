"""Tests for scraper/scrape.py, with the store's API stubbed out.
Run from the repo root: python3 -m unittest discover -s scraper/tests"""
import csv
import datetime as dt
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import scrape  # noqa: E402


def item(sku, price, available=True, bundle=False, handle=None):
    """A product from Shopify's /products.json, with one variant."""
    handle = handle or sku.lower()
    return {
        "title": f"Item  {sku}", "handle": handle, "product_type": "bundle" if bundle else "simple",
        "images": [{"src": f"https://cdn.test/{sku}.jpg?v=1"}],
        "variants": [{"sku": sku, "title": "Default Title", "price": f"{price:.2f}",
                      "available": available, "requires_shipping": True, "featured_image": None}],
    }


def set_price(product, price):
    product["variants"][0]["price"] = f"{price:.2f}"


class Parse(unittest.TestCase):
    def test_listing_fields(self):
        voucher = {"title": "Gift Voucher", "handle": "gift", "product_type": "", "images": [],
                   "variants": [{"sku": "G", "title": "$25", "price": "25.00", "available": True,
                                 "requires_shipping": False}]}
        got = scrape.parse([item("A", 10), item("B", 25, available=False, bundle=True), None, voucher])
        self.assertEqual(sorted(got), ["A", "B"])
        a, b = got["A"], got["B"]
        self.assertEqual((a["name"], a["price"], a["stock"], a["type"]), ("Item A", 10.0, 1, "simple"))
        self.assertEqual(a["url"], "https://www.4wdsupacentre.com.au/products/a")
        self.assertEqual(a["image"], "https://cdn.test/A.jpg?width=400")
        self.assertEqual((b["stock"], b["type"]), (0, "bundle"))

    def test_each_variant_is_a_listing(self):
        p = item("X", 10)
        p["variants"] = [dict(p["variants"][0], sku="X1", title="Red"),
                         dict(p["variants"][0], sku="X2", title="Blue", price="12.00")]
        got = scrape.parse([p])
        self.assertEqual((got["X1"]["name"], got["X2"]["name"], got["X2"]["price"]),
                         ("Item X - Red", "Item X - Blue", 12.0))

    def test_handle_of_old_and_new_urls(self):
        self.assertEqual(scrape.handle_of("https://www.4wdsupacentre.com.au/kings-chair.html"), "kings-chair")
        self.assertEqual(scrape.handle_of("https://www.4wdsupacentre.com.au/products/kings-chair"), "kings-chair")


class Main(unittest.TestCase):
    """The daily run against a temporary data folder."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.patches = [
            mock.patch.object(scrape, "DATA", self.dir),
            mock.patch.object(scrape, "PRODUCTS_FILE", self.dir / "products.json"),
            mock.patch.object(scrape, "CHANGES_FILE", self.dir / "changes.csv"),
            mock.patch.object(scrape, "LAST_SCRAPE_FILE", self.dir / "last_scrape.txt"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def run_day(self, listings, by_handle=(), unchecked=()):
        current = scrape.parse(listings)
        with mock.patch.object(scrape, "scrape", return_value=current), \
                mock.patch.object(scrape, "fetch_handles", return_value=(list(by_handle), list(unchecked))) as fetch:
            scrape.main()
        return fetch

    def rows(self):
        with (self.dir / "changes.csv").open(newline="") as f:
            return [(r["sku"], r["price"], r["stock"]) for r in csv.DictReader(f)]

    def test_records_only_changes(self):
        listings = [item(f"S{i}", 10 + i) for i in range(10)]
        self.run_day(listings)
        self.assertEqual(len(self.rows()), 10)
        set_price(listings[0], 5)
        self.run_day(listings)
        self.assertEqual(self.rows()[-1], ("S0", "5.00", "1"))
        self.assertEqual(len(self.rows()), 11)
        meta = json.loads((self.dir / "products.json").read_text())
        self.assertEqual(len(meta), 10)

    def test_records_the_date_of_a_successful_scrape(self):
        self.run_day([item(f"S{i}", 10) for i in range(10)])
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=10))).date().isoformat()
        self.assertEqual((self.dir / "last_scrape.txt").read_text(), today + "\n")

    def test_a_failed_scrape_records_no_date(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        (self.dir / "last_scrape.txt").unlink()
        with self.assertRaises(SystemExit):
            self.run_day(listings[:2])  # catalogue shrank: nothing saved
        self.assertFalse((self.dir / "last_scrape.txt").exists())

    def test_a_listing_missed_by_the_pull_but_found_on_its_page_is_not_delisted(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        fetch = self.run_day(listings[1:], by_handle=[listings[0]])
        fetch.assert_called_once_with(["s0"])
        self.assertNotIn(("S0", "10.00", "gone"), self.rows())

    def test_a_listing_the_store_no_longer_has_is_delisted(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        self.run_day(listings[1:], by_handle=[])
        self.assertEqual(self.rows()[-1], ("S0", "10.00", "gone"))

    def test_a_listing_that_couldnt_be_looked_up_stays_as_it_was(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        self.run_day(listings[2:], by_handle=[], unchecked=["s0"])
        self.assertNotIn(("S0", "10.00", "gone"), self.rows())
        self.assertIn(("S1", "10.00", "gone"), self.rows())  # looked up, and really gone

    def test_a_shrunken_catalogue_saves_nothing(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        before = (self.dir / "changes.csv").read_text()
        current = scrape.parse(listings[:4])
        with mock.patch.object(scrape, "scrape", return_value=current), self.assertRaises(SystemExit):
            scrape.main()
        self.assertEqual((self.dir / "changes.csv").read_text(), before)

    def test_metadata_the_feed_lacks_is_kept(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        path = self.dir / "products.json"
        meta = json.loads(path.read_text())
        meta["S0"].update(depts=["Camping"], parts=[["S1", 2]])
        meta["S0"]["url"] = "https://www.4wdsupacentre.com.au/s0.html"
        path.write_text(json.dumps(meta))
        self.run_day(listings)
        s0 = json.loads(path.read_text())["S0"]
        self.assertEqual((s0["depts"], s0["parts"]), (["Camping"], [["S1", 2]]))
        self.assertEqual(s0["url"], "https://www.4wdsupacentre.com.au/products/s0")
        self.assertEqual(json.loads(path.read_text())["S5"]["parts"], [])

    def test_too_many_missing_are_not_rechecked(self):
        listings = [item(f"S{i}", 10) for i in range(10)]
        self.run_day(listings)
        with mock.patch.object(scrape, "RECHECK_LIMIT", 2):
            fetch = self.run_day(listings[:7])
        fetch.assert_not_called()
        self.assertEqual(sum(r[2] == "gone" for r in self.rows()), 3)


class FetchHandles(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(scrape.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def fetch(self, answers):
        """fetch_handles with each handle's look-up answering from `answers` (an exception is raised)."""
        def fake(url, what, missing_ok=False, attempts=5):
            answer = answers[url.rsplit("/", 1)[-1].removesuffix(".json")]
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.object(scrape, "fetch_json", side_effect=fake) as f:
            return scrape.fetch_handles(list(answers)), f

    def test_a_failed_look_up_is_left_unchecked_not_fatal(self):
        (found, unchecked), _ = self.fetch({"a": {"product": item("A", 10)}, "b": scrape.FetchError("403"),
                                            "c": None})
        self.assertEqual([p["handle"] for p in found], ["a"])
        self.assertEqual(unchecked, ["b"])

    def test_stops_looking_once_the_store_keeps_refusing(self):
        answers = {f"h{i}": scrape.FetchError("503") for i in range(scrape.RECHECK_GIVE_UP + 3)}
        (found, unchecked), f = self.fetch(answers)
        self.assertEqual(f.call_count, scrape.RECHECK_GIVE_UP)
        self.assertEqual(unchecked, list(answers))

    def test_fetch_json_raises_after_its_attempts(self):
        err = scrape.urllib.error.URLError("refused")
        with mock.patch.object(scrape.urllib.request, "urlopen", side_effect=err) as op, \
                self.assertRaises(scrape.FetchError):
            scrape.fetch_json("https://x.test/a.json", "a", attempts=2)
        self.assertEqual(op.call_count, 2)
        self.assertEqual(self.sleep.call_count, 1)  # no wait after the last attempt


if __name__ == "__main__":
    unittest.main()
