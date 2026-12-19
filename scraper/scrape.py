#!/usr/bin/env python3
"""Pull the full 4WD Supacentre catalogue (Shopify's public /products.json) and record price/stock changes.

Writes, relative to the repo root:
  data/products.json  - metadata for every product ever seen (name, url, image, categories)
  data/changes.csv    - append-only log: one row whenever a product's price or stock changes

Standard library only, so the GitHub Action needs no dependencies.
"""
import csv
import datetime as dt
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

SITE = "https://www.4wdsupacentre.com.au/"
PAGE_SIZE = 250  # the most Shopify's /products.json returns per page
MAX_PAGES = 200  # safety stop; the catalogue is ~25 pages
PAUSE_SECONDS = 2  # between requests, to stay polite
USER_AGENT = "Mozilla/5.0 (compatible; kings-price-tracker/1.0; daily price history)"
IMAGE_WIDTH = 400  # Shopify's CDN resizes on request; originals are up to 3000px wide
RECHECK_LIMIT = 300  # most missing listings to look up one by one before calling them delisted
RECHECK_ATTEMPTS = 2  # tries per look-up; one that still fails leaves the listing as it was
RECHECK_GIVE_UP = 5  # look-ups failing in a row: the store is refusing us, so stop looking

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PRODUCTS_FILE = DATA / "products.json"
CHANGES_FILE = DATA / "changes.csv"
LAST_SCRAPE_FILE = DATA / "last_scrape.txt"  # AEST date of the last successful scrape
CHANGE_FIELDS = ["date", "sku", "price", "stock"]  # stock: 1 in stock, 0 out of stock, gone = delisted
# The store moved from Magento to Shopify in Dec 2026. Shopify's public feed has no categories
# or bundle contents, so these keep the values recorded from the old store (empty for new SKUs).
KEPT_FIELDS = ("depts", "subs", "tags", "parts")


class FetchError(Exception):
    pass


def fetch_json(url, what, missing_ok=False, attempts=5):
    """GET a JSON document, retrying on errors and rate limits; None for a 404 if missing_ok.
    Raises FetchError when every attempt fails."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(attempts):
        wait = 15 * (attempt + 1)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and missing_ok:
                return None
            if exc.code == 429:  # rate limited: wait as long as the store asks
                try:
                    wait = max(wait, min(int(exc.headers.get("Retry-After") or 0), 300))
                except ValueError:
                    pass
            err = exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            err = exc
        if attempt + 1 == attempts:
            break
        print(f"{what} attempt {attempt + 1} failed: {err}; retrying in {wait}s", file=sys.stderr)
        time.sleep(wait)
    raise FetchError(f"giving up on {what}: {err}")


def fetch_page(page):
    data = fetch_json(f"{SITE}products.json?limit={PAGE_SIZE}&page={page}", f"page {page}")
    return data["products"]


def fetch_handles(handles):
    """Look `handles` up one at a time: (the products the store still has, the handles that
    couldn't be checked). A look-up that fails (the store sometimes answers 403/503) doesn't
    stop the run; after several failures in a row the rest are left unchecked too."""
    products, unchecked, failing = [], [], 0
    for i, handle in enumerate(handles, 1):
        if failing >= RECHECK_GIVE_UP:
            unchecked.append(handle)
            continue
        time.sleep(PAUSE_SECONDS)
        try:
            data = fetch_json(f"{SITE}products/{handle}.json", f"re-check {i}/{len(handles)}",
                              missing_ok=True, attempts=RECHECK_ATTEMPTS)
        except FetchError as exc:
            print(exc, file=sys.stderr)
            unchecked.append(handle)
            failing += 1
            continue
        failing = 0
        if data and data.get("product"):
            products.append(data["product"])
    return products, unchecked


def handle_of(url):
    """Shopify handle from a stored product URL, in either the Shopify or the old Magento form."""
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    return tail.removesuffix(".html")


def image_of(product, variant):
    src = (variant.get("featured_image") or {}).get("src")
    if not src and product.get("images"):
        src = product["images"][0].get("src")
    if not src:
        return ""
    return f"{src.split('?')[0]}?width={IMAGE_WIDTH}"


def scrape():
    products = []
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(PAUSE_SECONDS)
        batch = fetch_page(page)
        if not batch:
            break
        products.extend(batch)
        print(f"  page {page}: {len(products)} products")
    else:
        raise SystemExit(f"still getting products after {MAX_PAGES} pages; not saving")
    return parse(products)


def parse(products):
    """{sku: listing} for the variants worth tracking (one listing per variant SKU)."""
    current = {}
    for pr in products:
        if not pr:
            continue
        variants = pr.get("variants") or []
        for v in variants:
            sku = (v.get("sku") or "").strip()
            if not sku or v.get("price") in (None, "") or v.get("requires_shipping") is False:
                continue  # no SKU, no price, or a digital product such as a gift voucher
            name = " ".join((pr.get("title") or "").split())
            if len(variants) > 1 and v.get("title") and v["title"] != "Default Title":
                name += f" - {v['title']}"
            current[sku] = {
                "name": name,
                "url": f"{SITE}products/{pr['handle']}",
                "image": image_of(pr, v),
                "type": "bundle" if pr.get("product_type") == "bundle" else "simple",
                "price": round(float(v["price"]), 2),
                "stock": 1 if v.get("available") else 0,
            }
    return current


def last_known_state():
    state = {}
    if CHANGES_FILE.exists():
        with CHANGES_FILE.open(newline="") as f:
            for row in csv.DictReader(f):
                state[row["sku"]] = row
    return state


def main():
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=10))).date().isoformat()  # AEST date
    current = scrape()
    if not current:
        raise SystemExit("the store returned no products; not saving")

    DATA.mkdir(exist_ok=True)
    meta = json.loads(PRODUCTS_FILE.read_text()) if PRODUCTS_FILE.exists() else {}
    previous = last_known_state()
    if previous:
        live_before = sum(1 for r in previous.values() if r["stock"] != "gone")
        if len(current) < 0.5 * live_before:
            raise SystemExit(f"catalogue shrank from {live_before} to {len(current)}; not saving")

    # Paging can skip a listing when the catalogue shifts mid-pull. Before calling anything
    # delisted, look the missing ones up by their product page; only those still missing are gone.
    # One that can't be looked up today stays as it was, and is looked for again tomorrow.
    missing = sorted(s for s, r in previous.items() if r["stock"] != "gone" and s not in current)
    unchecked = set()
    if missing and len(missing) <= RECHECK_LIMIT:
        handles = sorted({handle_of(meta[s]["url"]) for s in missing if meta.get(s, {}).get("url")})
        products, failed = fetch_handles(handles)
        found = {s: p for s, p in parse(products).items() if s in missing}
        current.update(found)
        failed = set(failed)
        unchecked = {s for s in missing if s not in found and meta.get(s, {}).get("url")
                     and handle_of(meta[s]["url"]) in failed}
        print(f"{len(missing)} listings missing from the pull; {len(found)} found on their pages"
              + (f", {len(unchecked)} couldn't be checked and stay as they were" if unchecked else ""))
    elif missing:
        print(f"{len(missing)} listings missing from the pull; too many to re-check, recording them as gone")

    rows = []
    for sku, p in current.items():
        old = previous.get(sku)
        price, stock = f"{p['price']:.2f}", str(p["stock"])
        if not old or old["price"] != price or old["stock"] != stock:
            rows.append({"date": today, "sku": sku, "price": price, "stock": stock})
        entry = meta.setdefault(sku, {"first_seen": today})
        for k in KEPT_FIELDS:
            entry.setdefault(k, [])
        # Only metadata that actually changes gets rewritten, so daily git diffs stay small.
        entry.update({k: p[k] for k in ("name", "url", "image", "type")})

    for sku, old in previous.items():
        if sku not in current and sku not in unchecked and old["stock"] != "gone":
            rows.append({"date": today, "sku": sku, "price": old["price"], "stock": "gone"})

    new_file = not CHANGES_FILE.exists()
    with CHANGES_FILE.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CHANGE_FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerows(rows)

    # One product per line: line-based git diffs stay small when a single product changes.
    lines = [f"{json.dumps(k)}:{json.dumps(v, sort_keys=True, ensure_ascii=False)}" for k, v in sorted(meta.items())]
    PRODUCTS_FILE.write_text("{\n" + ",\n".join(lines) + "\n}\n")
    # The workflow's later backup run reads this to skip a day that is already recorded.
    LAST_SCRAPE_FILE.write_text(today + "\n")
    print(f"{today}: {len(current)} products, {len(rows)} changes recorded")


if __name__ == "__main__":
    try:
        main()
    except FetchError as exc:
        raise SystemExit(f"{exc}; not saving")
