import { describe, expect, it } from "vitest";
import { feedUrl, watchListOpml } from "./feeds";
import { bundle, product } from "./testing";

describe("watch list feeds", () => {
  it("points at each item's feed and page, escaped", () => {
    const site = "https://example.test/tracker/";
    const opml = watchListOpml([product("AK-1", 10, 1, { n: "Fridge & Freezer | 12V" }), bundle("B.2", 20, [["AK-1", 1]])], site);
    expect(opml).toContain('xmlUrl="https://example.test/tracker/feed/AK-1.xml"');
    expect(opml).toContain('text="Fridge &#38; Freezer"');
    expect(opml).toContain('htmlUrl="https://example.test/tracker/#q=AK-1"');
    expect(opml).toContain('htmlUrl="https://example.test/tracker/#view=bundles&#38;q=B.2"');
    expect(opml.match(/<outline type="rss"/g)).toHaveLength(2);
  });

  it("resolves feed links against the page, ignoring the hash", () => {
    expect(feedUrl("X", "https://example.test/tracker/#view=list")).toBe("https://example.test/tracker/feed/X.xml");
  });
});
