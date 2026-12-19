# Kings Deal Tracker

An unofficial price-history site for 4WD Supacentre / Adventure Kings products.
A GitHub Action pulls the whole public catalogue once a day, records any price or
stock changes, and publishes a static site to GitHub Pages. No server: the scraper
uses only Python's standard library, and the frontend is a small Vue app built with Vite.

## How it works

| Piece | What it does |
| --- | --- |
| `scraper/scrape.py` | Pages through the store's public Shopify feed (`/products.json`, 250 products per request, 2 s apart). Appends a row to `data/changes.csv` only when a product's price or stock changes, and keeps product names, links and categories in `data/products.json`. Listings missing from the pull are looked up on their product page before being recorded as delisted, and if a pull looks partial, it stops without saving. |
| `scraper/infer.py` | The store moved from Magento to Shopify in Dec 2026, and the Shopify feed lists neither bundle contents nor categories. At build time this works out a new bundle's contents from its SKU codes and name pieces, learned from the bundles the old store described, and gives new listings the categories of their parts or of the most similarly named product. Nothing it guesses is stored in `data/`. A bundle it can't read is still listed as a bundle, marked "Contents unknown". |
| `scraper/build.py` | Replays the change log into per-product stats (current, low, high, 90-day median "usual" price, recent drop) and writes `_site/data.json` (today's state and the last 90 days of history, all the cards need), `_site/history.json` (the whole history, fetched only by the price history page and the shopping list) `_site/feed.xml` (RSS of real price cuts in the last 14 days) `_site/feed/<SKU>.xml` (each item's own price cuts and restocks), and `_site/p/<slug>/` (a plain HTML page per product, with its price, history chart and cheapest bundles, so search engines can index it without running JavaScript), `_site/p/` (every product by department), `sitemap.xml` and `robots.txt`. Copies in the built frontend from `web/dist/`. |
| `web/` | The frontend: Vue 3 + Vite + Tailwind CSS + [shadcn-vue](https://www.shadcn-vue.com/) components (in `web/src/components/ui/`; add more with `npx shadcn-vue add <name>`). Search, department and category filters, deal sorting, sparklines, watch list. Filters are kept in the URL, so they can be shared. |
| `.github/workflows/ci.yml` | Tests (`scraper/tests/`, Vitest in `web/`) and a full build on pull requests and code pushes. Never deploys. |
| `.github/workflows/update.yml` | Daily at about 1am AEST (GitHub often starts it hours late), with a backup run at about 7am that scrapes only if `data/last_scrape.txt` shows today isn't recorded yet: scrape, commit data, build the frontend and site, deploy to Pages. A failed scrape still deploys the existing data, then fails the run. Changes to `web/`, `scraper/build.py` or `scraper/infer.py` redeploy without scraping. |

### Bundles

Most of the catalogue (~4,400 of ~4,900 listings) is fixed-price bundles built
from about 510 real products, and a bundle is often cheaper than one of its parts
bought alone. So the site is organised around real products:

- **Products view:** each product's price is its *effective price*, the cheapest
  in-stock way to get it (alone, or in any bundle that contains it). The card
  lists the cheapest bundles and what extras come with them. History, lows and
  the usual price all use this effective price.
- **Bundles view:** every bundle compared with buying its parts separately,
  including the ones that cost *more* than their parts.

A "usual price" is only shown once a product has 14 days of history. Until then,
"best deal" ranks by bundle savings and recent drops.

### Shopping list

Add products (with quantities) to a shopping list, kept in the browser, and the site
works out the cheapest mix of in-stock bundles and single items that covers the whole
list. Bundle extras count as free. It solves this exactly (`web/src/lib/optimise.ts`)
and only falls back to a greedy plan for very large lists, which the page says.

### Alerts

There are no accounts, so alerts work through feed readers and the browser:

- **Watch list:** every product and bundle has a feed of its price cuts and returns to stock
  (`feed/<SKU>.xml`, linked from its price history page). With the watch-list filter on,
  "Follow in a feed reader" downloads an OPML file of all your watched items' feeds,
  which any feed reader can import.
- **Shopping list target:** set a price the list should come in under. It is checked
  whenever you open the site in that browser, and a note shows on every page when it's met.

## Setup

1. Create a public GitHub repo and push this folder to `main`.
2. Repo **Settings → Pages → Source: GitHub Actions**.
3. **Actions** tab → *Update prices and deploy* → **Run workflow** for the first run.
4. Set `SITE_URL` in `scraper/build.py` to your Pages URL so the RSS feed links back to the site.

Live site: https://aclem43.github.io/kings-deal-tracker/

GitHub disables scheduled workflows in a public repo after 60 days without
repository activity. The daily data commit should count as activity; if the
schedule is ever disabled, re-enable it from the Actions tab.

## Run locally

```bash
python3 scraper/scrape.py              # ~3-4 minutes
(cd web && npm ci && npm run build)    # needs Node 20+
python3 scraper/build.py
python3 -m http.server -d _site 8000
```

Tests:

```bash
python3 -m unittest discover -s scraper/tests
(cd web && npm test)
```

To work on the frontend, run `python3 scraper/build.py` once, then `npm run dev` in
`web/`: the dev server reads `data.json` and `feed.xml` from `_site/`.
