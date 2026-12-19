"""Tests for scraper/infer.py. Run from the repo root: python3 -m unittest discover -s scraper/tests"""
import csv
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import build  # noqa: E402
import infer  # noqa: E402


def single(name, depts=(), subs=(), first_seen="2026-11-17"):
    return {"name": name, "url": "https://store.test/products/x", "type": "simple", "depts": list(depts),
            "subs": list(subs), "first_seen": first_seen}


def bundle(name, parts=None, first_seen="2026-11-17", type_="bundle"):
    m = {"name": name, "url": "https://store.test/products/b", "type": type_, "depts": [], "subs": [],
         "first_seen": first_seen}
    if parts is not None:
        m["parts"] = [list(p) for p in parts]
    return m


# The old store listed these bundles' contents; they teach what "CHAIR", "TORCH", "Lantern" etc. stand for.
META = {
    "AKTA-CHAIR_01": single("Kings Throne Camping Chair | Padded", ["Camping"], ["Chairs"]),
    "AKLL-TORCH_01": single("Kings Premium Head Torch | 300 Lumens", ["Camping"], ["Lighting"]),
    "AKLL-LANT_01": single("Kings Mini Lantern", ["Camping"], ["Lighting"]),
    "AKFR-FR20_01": single("Kings 20L Fridge Freezer | 12V", ["Fridge/Freezers"], ["Portable Fridges"]),
    "AKFR-FRCOVER20_01": single("Kings 20L Fridge Cover | Insulated", ["Fridge/Freezers"], ["Fridge Covers"]),
    "SC-CO-CHAIR-TORCH": bundle("Kings Throne Camping Chair + Premium Head Torch",
                                [("AKTA-CHAIR_01", 1), ("AKLL-TORCH_01", 1)]),
    "SC-CO-CHAIR-LANT": bundle("Kings Throne Camping Chair + Mini Lantern",
                               [("AKTA-CHAIR_01", 1), ("AKLL-LANT_01", 1)]),
    "SC-CO-FR20-LANT": bundle("Kings 20L Fridge Freezer + Mini Lantern",
                              [("AKFR-FR20_01", 1), ("AKLL-LANT_01", 1)]),
}
PRICES = {"AKTA-CHAIR_01": 60, "AKLL-TORCH_01": 30, "AKLL-LANT_01": 20, "AKFR-FR20_01": 400,
          "AKFR-FRCOVER20_01": 40}
NEW = "2026-12-12"


def contents(extra, prices):
    meta = {**META, **extra}
    return infer.infer_contents(meta, {**PRICES, **prices}.get)


class Contents(unittest.TestCase):
    def test_reads_a_new_bundle_from_its_sku_and_name(self):
        got = contents({"SC-CO-2XCHAIR-TORCH": bundle("2x Kings Throne Camping Chair + Premium Head Torch",
                                                      first_seen=NEW)},
                       {"SC-CO-2XCHAIR-TORCH": 120})
        self.assertEqual(got["SC-CO-2XCHAIR-TORCH"], [["AKLL-TORCH_01", 1], ["AKTA-CHAIR_01", 2]])

    def test_a_bundle_sku_typed_simple_is_still_a_bundle(self):
        got = contents({"SC-CO-FR20-TORCH": bundle("Kings 20L Fridge Freezer + Premium Head Torch",
                                                   first_seen=NEW, type_="simple")},
                       {"SC-CO-FR20-TORCH": 380})
        self.assertEqual(got["SC-CO-FR20-TORCH"], [["AKFR-FR20_01", 1], ["AKLL-TORCH_01", 1]])

    def test_an_unknown_piece_leaves_the_contents_unknown(self):
        got = contents({"SC-CO-CHAIR-ESKY": bundle("Kings Throne Camping Chair + Mystery Esky", first_seen=NEW)},
                       {"SC-CO-CHAIR-ESKY": 100})
        self.assertEqual(got["SC-CO-CHAIR-ESKY"], [])

    def test_an_implausible_price_leaves_the_contents_unknown(self):
        got = contents({"SC-CO-FR20-TORCH": bundle("Kings 20L Fridge Freezer + Premium Head Torch", first_seen=NEW)},
                       {"SC-CO-FR20-TORCH": 25})  # far too cheap for a fridge and a torch
        self.assertEqual(got["SC-CO-FR20-TORCH"], [])

    def test_quantities_in_names(self):
        self.assertEqual(infer.split_qty("2x Camping Chair"), (2, "Camping Chair"))
        self.assertEqual(infer.split_qty("Window Poles (4-Pack)"), (4, "Window Poles"))
        self.assertEqual(infer.split_qty("Drawer Handles (Pair)"), (2, "Drawer Handles"))
        self.assertEqual(infer.sku_keys("SC-CO-ACHM-2XTRK"), [(1, "s:ACHM"), (2, "s:TRK")])

    def test_bundles_with_recorded_contents_are_left_alone(self):
        self.assertNotIn("SC-CO-CHAIR-TORCH", contents({}, {}))


class Categories(unittest.TestCase):
    def test_new_listings_get_categories_and_old_ones_keep_theirs(self):
        meta = {**META,
                "AKFR-FRCOVER35_01": single("Kings 35L Fridge Cover | Tough", first_seen=NEW),
                "SC-CO-CHAIR-TORCH-NEW": bundle("Kings Throne Camping Chair + Premium Head Torch",
                                                [("AKTA-CHAIR_01", 1), ("AKLL-TORCH_01", 1)], first_seen=NEW),
                "AKXX-OLD_01": single("Kings Old Thing", first_seen="2026-11-20")}
        out = infer.fill_gaps(meta, {**PRICES}.get, "2026-12-10")
        self.assertEqual(out["AKFR-FRCOVER35_01"]["depts"], ["Fridge/Freezers"])
        self.assertEqual(out["AKFR-FRCOVER35_01"]["subs"], ["Fridge Covers"])
        self.assertEqual(out["SC-CO-CHAIR-TORCH-NEW"]["subs"], ["Chairs", "Lighting"])
        self.assertEqual(out["AKXX-OLD_01"]["depts"], [])  # before the move: the old store gave it none
        self.assertEqual(meta["AKFR-FRCOVER35_01"]["depts"], [])  # the input isn't changed


class BuildKeepsBundlesOutOfProducts(unittest.TestCase):
    def test_a_bundle_with_unknown_contents_is_listed_as_a_bundle(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "changes.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["date", "sku", "price", "stock"])
            w.writerow(["2026-12-12", "AKTA-CHAIR_01", "60.00", "1"])
            w.writerow(["2026-12-12", "SC-CO-CHAIR-ESKY", "100.00", "1"])
        h = build.History(path)
        meta = {"AKTA-CHAIR_01": META["AKTA-CHAIR_01"],
                "SC-CO-CHAIR-ESKY": bundle("Kings Throne Camping Chair + Mystery Esky", first_seen=NEW,
                                           type_="simple")}
        products, bundles, _ = build.build(meta, h, build.dt.date(2026, 12, 13))
        self.assertEqual([p["s"] for p in products], ["AKTA-CHAIR_01"])
        self.assertEqual([(b["s"], b["k"]) for b in bundles], [("SC-CO-CHAIR-ESKY", [])])


class Summary(unittest.TestCase):
    def test_counts_what_was_filled_in(self):
        recorded = {"P": {"depts": []}, "B1": {"parts": [["P", 1]], "depts": ["Camping"]},
                    "B2": {"depts": []}, "B3": {"depts": []}}
        products = [{"s": "P", "d": ["Camping"]}]
        bundles = [{"s": "B1", "k": ["P"], "d": ["Camping"]}, {"s": "B2", "k": ["P"], "d": ["Camping"]},
                   {"s": "B3", "k": [], "d": []}]
        self.assertEqual(build.inference_summary(recorded, products, bundles),
                         "inferred: contents for 1 bundles, 1 bundles with contents unknown, "
                         "categories for 2 listings")


if __name__ == "__main__":
    unittest.main()
