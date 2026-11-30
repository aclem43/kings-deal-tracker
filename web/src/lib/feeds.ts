import { shortName, type Item } from "./data";

// Every product and bundle has its own feed of price cuts and returns to stock
// (feed/<SKU>.xml, written by scraper/build.py). A watch list becomes an OPML file:
// the standard list of feeds that any feed reader can import in one go.

export const feedUrl = (sku: string, base = location.href) => new URL(`feed/${sku}.xml`, base).href;

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export function watchListOpml(items: Item[], siteUrl: string): string {
  const lines = items.map((p) => {
    const page = `${siteUrl}#${"via" in p ? "" : "view=bundles&"}q=${p.s}`;
    return `    <outline type="rss" text="${esc(shortName(p.n))}" title="${esc(shortName(p.n))}" xmlUrl="${esc(feedUrl(p.s, siteUrl))}" htmlUrl="${esc(page)}"/>`;
  });
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<opml version="2.0">',
    "  <head><title>Kings Deal Tracker watch list</title></head>",
    "  <body>",
    '   <outline text="Kings Deal Tracker watch list">',
    ...lines,
    "   </outline>",
    "  </body>",
    "</opml>",
    "",
  ].join("\n");
}

export function downloadWatchList(items: Item[]) {
  const site = location.origin + location.pathname;
  const blob = new Blob([watchListOpml(items, site)], { type: "text/x-opml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "kings-watch-list.opml";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
