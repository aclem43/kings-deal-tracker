"""Fill in what the store's Shopify feed no longer says: bundle contents and categories.

The store moved from Magento to Shopify in Dec 2026. Listings recorded before then keep
the contents and categories the old store gave them, but the Shopify feed has neither, so
listings first seen since have none. Rather than store guesses in data/, build.py works
them out afresh on every build from what was recorded before:

- Bundle contents. A bundle's SKU (SC-CO-ACHM-TRK) and its name ("Kings Thumper ... +
  Tyre Repair Kit") are made of codes and names that keep coming up across bundles. Each
  code or name piece is matched to the products it stands for, using the ~4,700 bundles
  whose contents the old store listed. A bundle is read only if every code, or every name
  piece, is known, the two readings don't disagree, and its price is plausible for those
  parts. Checked against the known bundles (each left out of its own learning), a reading
  is right 99% of the time and one comes out for 95% of them.
- Categories. A new product takes the departments and categories of the product with the
  most similar name; a new bundle takes those of its parts.
"""
import re
from collections import Counter, defaultdict

BUNDLE_SKU = re.compile(r"^(SC-|FSPA-CO-)")  # the store's bundle SKUs (some aren't typed "bundle")
STOP_WORDS = {"kings", "adventure", "the", "with", "and", "for", "of", "plus", "inc"}
# A bundle costs this share of buying its parts alone. Known bundles fall between 0.37 and
# 1.59 (1st to 99th percentile), so a reading outside this range is likely wrong.
PRICE_RATIO = (0.25, 1.6)
MIN_NAME_SIMILARITY = 0.25  # word overlap needed to borrow another product's categories
LEARN_ROUNDS = 4


def is_bundle(m, sku):
    return bool(m.get("parts")) or m.get("type") == "bundle" or bool(BUNDLE_SKU.match(sku))


def short(name):
    return name.split("|")[0].strip()


def norm(text):
    """'Adventure Kings Mini Lantern' and 'Kings Mini-Lantern' -> 'mini lantern'."""
    text = text.lower().replace("’", "'").replace("”", '"')
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(w for w in text.split() if w not in STOP_WORDS)


def split_qty(piece):
    """'2x Camping Chair' / 'Window Poles (4-Pack)' / 'Handles (Pair)' -> (qty, name)."""
    piece = piece.strip()
    m = re.match(r"(\d+)\s*x\s+(.+)", piece, re.I)
    if m:
        return int(m.group(1)), m.group(2)
    m = re.match(r"(.+?)\s*\((\d+)[- ]?pack\)\s*$", piece, re.I)
    if m:
        return int(m.group(2)), m.group(1)
    m = re.match(r"(.+?)\s*\(pair\)\s*$", piece, re.I)
    if m:
        return 2, m.group(1)
    return 1, piece


def name_keys(name):
    """A bundle name's pieces as [(qty, key)]: 'A + 2x B' -> [(1, 'n:a'), (2, 'n:b')]."""
    return [(q, "n:" + norm(p)) for q, p in map(split_qty, short(name).split(" + ")) if p.strip()]


def sku_keys(sku):
    """A bundle SKU's codes as [(qty, key)]: 'SC-CO-ACHM-2XTRK' -> [(1, 's:ACHM'), (2, 's:TRK')]."""
    out = []
    for code in BUNDLE_SKU.sub("", sku).removeprefix("CO-").split("-"):
        q, m = 1, re.match(r"(\d+)X(.+)", code)
        if m:
            q, code = int(m.group(1)), m.group(2)
        out.append((q, "s:" + code))
    return out


def learn(examples):
    """{key: Counter of parts one of it stands for}, from [(keys, Counter of parts)].

    Peels known keys off each example: when one key is left unknown, the parts left over
    (divided by its quantity) are what it stands for. A key is learned when its examples
    agree, or at least 80% of two or more do.
    """
    learned = {}
    for _ in range(LEARN_ROUNDS):
        seen = defaultdict(list)
        for keys, parts in examples:
            rest, unknown = Counter(parts), []
            for q, k in keys:
                if k in learned:
                    for p, n in learned[k].items():
                        rest[p] -= n * q
                else:
                    unknown.append((q, k))
            rest = +rest
            if len(unknown) == 1 and rest:
                q, k = unknown[0]
                if all(n % q == 0 for n in rest.values()):
                    seen[k].append(tuple(sorted((p, n // q) for p, n in rest.items())))
        for k, readings in seen.items():
            if k in learned:
                continue
            top, count = Counter(readings).most_common(1)[0]
            if count == len(readings) or (count >= 2 and count >= 0.8 * len(readings)):
                learned[k] = Counter(dict(top))
    return learned


def read(keys, learned, codes=None):
    """The parts `keys` add up to, or None if any key is unknown. With `codes`, an unknown
    SKU code may still name a product directly (s:AKCAMPCHAIR -> AKTA-AKCAMPCHAIR_01)."""
    out = Counter()
    for q, k in keys:
        if k in learned:
            for p, n in learned[k].items():
                out[p] += n * q
        elif codes and len(codes.get(k, ())) == 1:
            out[next(iter(codes[k]))] += q
        else:
            return None
    return out


def product_code(sku):
    """'AKEP-BATBOX_01' -> 'BATBOX', the part of a product SKU that bundle SKUs reuse."""
    return re.sub(r"_0?\d$", "", sku.split("-", 1)[-1])


def infer_contents(meta, price_of):
    """{bundle sku: [[part sku, qty], ...] or []} for every bundle with no recorded contents;
    [] when its contents can't be worked out. `price_of(sku)` is its current price or None."""
    singles = {s: m for s, m in meta.items() if not is_bundle(m, s)}
    examples = [([(1, "n:" + norm(short(m["name"])))], Counter({s: 1})) for s, m in singles.items()]
    for s, m in meta.items():
        if m.get("parts"):
            parts = Counter({p: q for p, q in m["parts"]})
            examples += [(sku_keys(s), parts), (name_keys(m["name"]), parts)]
    learned = learn(examples)
    codes = defaultdict(set)
    for s in singles:
        codes["s:" + product_code(s)].add(s)

    out = {}
    for s, m in meta.items():
        if m.get("parts") or not is_bundle(m, s):
            continue
        by_sku = read(sku_keys(s), learned, codes)
        by_name = read(name_keys(m["name"]), learned)
        if by_sku and by_name and by_sku != by_name:
            # A purely learned SKU reading beats the name; a direct code match doesn't.
            parts = None if read(sku_keys(s), learned) else by_name
        else:
            parts = by_sku or by_name
        if parts and plausible(price_of(s), parts, price_of):
            out[s] = sorted([p, q] for p, q in parts.items())
        else:
            out[s] = []
    return out


def plausible(price, parts, price_of):
    prices = [price_of(p) for p in parts]
    if price is None or None in prices:
        return False
    alone = sum(p * q for p, q in zip(prices, parts.values()))
    return alone > 0 and PRICE_RATIO[0] <= price / alone <= PRICE_RATIO[1]


def words(name):
    return set(norm(short(name)).split())


def infer_categories(meta, skus):
    """{sku: (depts, subs)} for `skus` (listings with none recorded). A single product takes
    those of the most similarly named product that has some; a bundle, the union of its
    parts' (so do the parts first). Leaves out any it can't place."""
    known = {s: m for s, m in meta.items() if not is_bundle(m, s) and m.get("depts")}
    vocab = {s: words(m["name"]) for s, m in known.items()}
    out = {}
    for s in sorted(skus, key=lambda s: bool(meta[s].get("parts"))):  # single products first
        m = meta[s]
        if m.get("parts"):
            depts, subs = set(), set()
            for p, _ in m["parts"]:
                d, c = out.get(p) or (meta.get(p, {}).get("depts", []), meta.get(p, {}).get("subs", []))
                depts.update(d)
                subs.update(c)
            if depts:
                out[s] = (sorted(depts), sorted(subs))
        elif not is_bundle(m, s):
            w = words(m["name"])
            score, best = max(((len(w & v) / len(w | v), o) for o, v in vocab.items() if o != s and w | v),
                              default=(0, None))
            if best and score >= MIN_NAME_SIMILARITY:
                out[s] = (known[best]["depts"], known[best]["subs"])
    return out


def fill_gaps(meta, price_of, since):
    """A copy of `meta` with inferred contents for bundles that have none, marked type
    "bundle", and inferred categories for listings first seen on or after `since` (ISO date)
    that have none."""
    meta = {s: dict(m) for s, m in meta.items()}
    for s, parts in infer_contents(meta, price_of).items():
        meta[s].update(parts=parts, type="bundle")
    bare = [s for s, m in meta.items()
            if (m.get("first_seen") or "") >= since and not m.get("depts") and not m.get("subs")]
    for s, (depts, subs) in infer_categories(meta, bare).items():
        meta[s].update(depts=list(depts), subs=list(subs))
    return meta
