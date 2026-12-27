"""Links the same physical product across stores (→ products.product_group_key)
so the site can show "Compare prices" / "From £X" / "N stores".

Runs once a night after every store has loaded. Two passes, both exact (no
fuzzy scoring — a wrong match sends a shopper to a different product):

1. Barcode (EAN/GTIN). Set by the manufacturer, identical on the same bottle
   in every shop → exact. Covers Perfume Click, Scentsational, Pure Beauty,
   Opulensi (~95% of rows carry one).
2. Brand + name + size + concentration, for rows without a barcode
   (MyBeauty.Boutique, Ayurveda) or whose barcode no other shop carries.
   The size is REQUIRED (50ml and 100ml of a perfume are different products)
   and so is the concentration word for fragrance (EDP ≠ EDT ≠ Extrait ≠
   Elixir). A name group that would bridge two DIFFERENT barcode groups is
   ambiguous and not used.

Safety (same rule as BabySorted): if one store ends up with 2+ rows in a group,
that store is dropped from the group — a shop doesn't list the same item twice,
so it means two variants (shades, sizes) collapsed onto one key.

Market is part of the key: UK and US never share a group.

Env: DB_URL. Without it: dry run against PRODUCTS_JSON (exported rows).
"""

from collections import Counter, defaultdict
import json
import os
import re
import sys
import unicodedata

DB_URL = os.environ.get("DB_URL", "")

CONCENTRATIONS = [
    ("extrait", r"extrait(?: de parfum)?|parfum extrait"),
    ("elixir", r"elixir"),
    ("edp-intense", r"(?:eau de parfum|edp)[ -]+intense|intense (?:eau de parfum|edp)"),
    ("edp", r"eau de parfum|edp(?:-s)?|e\.d\.p"),
    ("edt-intense", r"(?:eau de toilette|edt)[ -]+intense|intense (?:eau de toilette|edt)"),
    ("edt", r"eau de toilette|edt(?:-s)?|e\.d\.t"),
    ("edc", r"eau de cologne|edc|cologne"),
    ("aftershave-balm", r"after ?shave balm"),
    ("aftershave", r"after ?shave(?: lotion| splash)?"),
    ("parfum", r"\bparfum\b|perfume oil|attar"),
]
CONC_RES = [(k, re.compile(rf"\b(?:{rx})\b", re.I)) for k, rx in CONCENTRATIONS]
SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s?(ml|g|gr|grams?|oz|fl\.? ?oz)\b", re.I)
# Words that never distinguish two products (packaging/marketing noise).
NOISE = {
    "spray", "sprays", "vapo", "vaporisateur", "natural", "for", "men", "women", "him", "her",
    "man", "woman", "mens", "womens", "ladies", "unisex", "pour", "homme", "femme", "the",
    "and", "by", "of", "de", "la", "le", "with", "new", "edition", "perfume", "fragrance",
    "eau", "parfum", "toilette", "cologne", "edp", "edt", "edc", "s", "l", "m", "ml", "g",
    "a", "in", "x", "pack", "bottle", "uk",
}
# UK/US spellings and shop-specific filler ("- Korean Skincare", "Fragranced
# Candle", "Purito Skincare …") → same token. "fl"/"oz" and bare decimals are
# leftovers of "200ml / 6.7 fl.oz." and cut-off names. 2026-12-25.
SPELLING = {
    "moisturizer": "moisturiser", "moisturizers": "moisturisers", "moisturizing": "moisturising",
    "color": "colour", "colors": "colours", "volumizing": "volumising", "volumizer": "volumiser",
    "fragranced": "", "korean": "", "skincare": "", "fl": "", "oz": "",
}
FLOZ_LEFTOVER_RE = re.compile(r"0|\d\.\d+")
SELF_NAMED_GENERIC = {"spray", "sprays", "vapo", "vaporisateur", "natural", "for", "pour", "the", "by",
                      "of", "de", "and", "ml", "edition", "new"}
SET_RE = re.compile(r"\b(gift set|giftset|set|coffret|collection|kit|duo|trio|pieces?|pcs)\b|\+", re.I)
TESTER_RE = re.compile(r"\b(tester|unboxed|damaged box|refill)\b", re.I)
BRAND_SUFFIX_RE = re.compile(r"\b(perfumes?|parfums?|paris|london|cosmetics|beauty|professional|"
                             r"skincare|fragrances?|uk|ltd)\b")


def fold(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = s.replace("&", " and ").replace("’", "'")
    return s


def _norm_brand_raw(b):
    b = fold(b)
    b = re.sub(r"[^a-z0-9 ]", " ", b)
    b = re.sub(r"\band\b", " ", b)  # "Dolce & Gabbana" = "Dolce Gabbana"
    b = BRAND_SUFFIX_RE.sub(" ", b)
    return re.sub(r"\s+", "", b)


# Shops spell some houses differently ("YSL" vs "Yves Saint Laurent"). Each
# group = one house; its spellings map to one brand key, and every spelling's
# words are stripped from the name so the rest of the name lines up. Only
# add true synonyms — sub-lines with their own products (Emporio Armani,
# HUGO vs BOSS, L'Oréal Professionnel) stay separate. 2026-12-21.
BRAND_ALIAS_GROUPS = [
    ["Yves Saint Laurent", "YSL"],
    ["Dolce & Gabbana", "Dolce", "D&G"],
    ["Kilian", "By Kilian"],
    ["Viktor & Rolf", "Viktor"],
    ["Victorinox Swiss Army", "Swiss Army", "Victorinox"],
    ["Giorgio Armani", "Armani"],
    ["Mugler", "Thierry Mugler"],
    ["Tiffany & Co", "Tiffany"],
    ["Roger & Gallet"],
    ["Aigner", "Etienne Aigner"],
    ["Calvin Klein", "CK"],
    ["Jean Paul Gaultier", "JPG"],
    ["Rabanne", "Paco Rabanne"],
    ["Wella Professionals", "Wella"],
]
BRAND_CANON, BRAND_WORDS = {}, {}
for _grp in BRAND_ALIAS_GROUPS:
    _canon = _norm_brand_raw(_grp[0])
    _words = {w for g in _grp for w in re.findall(r"[a-z0-9]+", fold(g)) if w != "and"}
    for _g in _grp:
        BRAND_CANON[_norm_brand_raw(_g)] = _canon
    BRAND_WORDS[_canon] = _words


def norm_brand(b):
    b = _norm_brand_raw(b)
    return BRAND_CANON.get(b, b)


# One display spelling per house for true synonyms the site's own
# normalization (brand_key: case, accents, &/and) can't merge — otherwise
# the brand filter and brand pages show "Paco Rabanne" and "Rabanne" as two
# brands. Keys are products.brand_key values. Runs nightly after every
# scraper (they write their shop's spelling back each night). 2026-12-27.
DISPLAY_BRAND = {
    "Paco Rabanne": ["pacorabanne", "rabanne"],
    "Mugler": ["mugler", "thierrymugler"],
    "Bvlgari": ["bvlgari", "bulgari"],
    "Giorgio Armani": ["giorgioarmani", "armani"],
    "MAC": ["mac", "maccosmetics"],
    "Benefit": ["benefit", "benefitcosmetics"],
    "Dolce & Gabbana": ["dolceandgabbana", "dolcegabbana", "dolce", "dandg", "dg"],
}


def canonicalize_brands(cur):
    total = 0
    for canon, keys in DISPLAY_BRAND.items():
        cur.execute("UPDATE products SET brand = %s WHERE brand_key = ANY(%s) AND brand IS DISTINCT FROM %s",
                    (canon, keys, canon))
        if cur.rowcount:
            print(f"  бренд → {canon}: {cur.rowcount}")
        total += cur.rowcount
    print(f"Бренды-синонимы приведены к одному написанию: {total}")


def norm_ean(e):
    e = re.sub(r"\D", "", e or "")
    e = e.lstrip("0")
    return e if len(e) >= 7 else ""


def size_of(name, subtitle):
    for text in (name, subtitle or ""):
        m = SIZE_RE.search(text or "")
        if m:
            v = float(m.group(1).replace(",", "."))
            unit = m.group(2).lower()
            if "oz" in unit:
                continue  # metric preferred; oz-only listings don't name-match
            unit = "g" if unit.startswith("g") else "ml"
            return f"{v:g}{unit}"
    return None


def name_key(brand, name, subtitle, category):
    """→ key string or None when the listing is too vague to match by name."""
    if not brand or TESTER_RE.search(name):
        return None
    size = size_of(name, subtitle)
    if not size:
        return None
    n = fold(name)
    conc = next((k for k, rx in CONC_RES if rx.search(n)), None)
    if category == "Fragrance" and not conc and not re.search(r"\b(body mist|mist|deodorant|candle)\b", n):
        return None
    is_set = bool(SET_RE.search(n))
    b = norm_brand(brand)
    # drop the brand (and "by <brand>") wherever it appears in the name
    nb = fold(brand)
    n = n.replace(nb, " ")
    parts = {p for p in re.findall(r"[a-z0-9]+", nb) if len(p) > 2} | BRAND_WORDS.get(b, set())
    for part in parts:
        n = re.sub(rf"\b{re.escape(part)}\b", " ", n)
    n = SIZE_RE.sub(" ", n)
    for _, rx in CONC_RES:
        n = rx.sub(" ", n)
    n = re.sub(r"\(.*?\)", lambda m: m.group(0) if re.search(r"[a-z]{3}", m.group(0)) else " ", n)
    toks = [SPELLING.get(t, t) for t in re.findall(r"[a-z0-9]+", n) if t not in NOISE]
    toks = [t for t in toks if t and not FLOZ_LEFTOVER_RE.fullmatch(t)]
    if not toks:
        return self_named_key(brand, b, name, size, conc, is_set, parts)
    return f"n:{b}|{' '.join(sorted(set(toks)))}|{size}|{conc or '-'}|{'set' if is_set else ''}"


def self_named_key(brand, b, name, size, conc, is_set, brand_parts):
    """A product named after its house ("Tommy Hilfiger Tommy EDT", "Ralph Lauren
    Ralph", "Eau de Givenchy"): stripping the brand leaves no name at all. Only
    when the brand word appears a second time in the name; every other word is
    kept here (gender, "le", "l'eau" …), so "Nina" ≠ "Nina Le Parfum" and
    "Hugo" ≠ "Hugo Man". 2026-12-25."""
    if is_set:
        return None
    n = fold(name)
    words = re.findall(r"[a-z0-9]+", SIZE_RE.sub(" ", n))
    bw = set(re.findall(r"[a-z0-9]+", fold(brand))) | brand_parts
    if sum(w in bw for w in words) <= len(set(re.findall(r"[a-z0-9]+", fold(brand)))):
        return None
    n = SIZE_RE.sub(" ", n)
    for _, rx in CONC_RES:
        n = rx.sub(" ", n)
    rest = sorted({w for w in re.findall(r"[a-z0-9]+", n) if w not in bw and w not in SELF_NAMED_GENERIC})
    return f"n:{b}|=self {' '.join(rest)}|{size}|{conc or '-'}|"


MEN_RE = re.compile(r"\b(men|mens|man|homme|him|uomo|hombre|masculin)\b", re.I)
WOMEN_RE = re.compile(r"\b(women|womens|woman|femme|her|ladies|donna|mujer|feminin)\b", re.I)


def gender(r):
    """Explicit gender of a fragrance listing: from the name, else from the
    subcategory the importer set (Perfume Click's is reliable). None = unknown."""
    n = fold(r["name"])
    m, w = bool(MEN_RE.search(n)), bool(WOMEN_RE.search(n))
    if m != w:
        return "m" if m else "w"
    sub = r.get("subcategory") or ""
    return {"Men's Fragrance": "m", "Women's Perfume": "w"}.get(sub)


def price(r):
    try:
        return float(str(r.get("price_current") or "").replace("£", "").replace(",", ""))
    except ValueError:
        return None


# A name-only match whose prices differ more than this is far more likely a
# set vs a single bottle, or two different products, than a real offer.
MAX_NAME_PRICE_RATIO = 6.0


class DSU:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def build_groups(rows):
    """rows: dicts with id, source_store, market, brand, name, subtitle, barcode,
    category, price_current. → {id: group_key} for rows in a 2+ store group."""
    dsu = DSU()
    ean_of = {}
    for r in rows:
        e = norm_ean(r.get("barcode"))
        if e:
            ean_of[r["id"]] = f"{r['market']}:ean:{e}"
            dsu.union(ean_of[r["id"]], r["id"])
    # name pass
    by_name = defaultdict(list)
    for r in rows:
        k = name_key(r["brand"], r["name"], r.get("subtitle"), r.get("category"))
        if k:
            by_name[f"{r['market']}:{k}"].append(r)
    skipped_bridge = skipped_gender = skipped_price = 0
    for k, members in by_name.items():
        if len({m["source_store"] for m in members}) < 2:
            continue
        eans = {ean_of[m["id"]] for m in members if m["id"] in ean_of}
        if len(eans) > 1:
            skipped_bridge += 1
            continue
        if len({g for g in map(gender, members) if g}) > 1:
            skipped_gender += 1
            continue
        ps = [p for p in map(price, members) if p]
        if ps and max(ps) / min(ps) > MAX_NAME_PRICE_RATIO:
            skipped_price += 1
            continue
        for m in members[1:]:
            dsu.union(members[0]["id"], m["id"])
    # collect
    groups = defaultdict(list)
    for r in rows:
        groups[dsu.find(r["id"])].append(r)
    out, conflicts = {}, 0
    for members in groups.values():
        # 2026-12-27: a shop listing the very same product twice (identical
        # name, two pages/prices) keeps its cheaper row instead of the whole
        # shop being dropped from the comparison. Different names under one
        # key (shades, variants) still exclude the shop, as before.
        by_store = defaultdict(list)
        for m in members:
            by_store[m["source_store"]].append(m)
        for s_, ms in by_store.items():
            if len(ms) > 1 and len({re.sub(r"\s+", " ", (m["name"] or "").lower()).strip() for m in ms}) == 1:
                keep = min(ms, key=lambda m: price(m) or float("inf"))
                members = [m for m in members if m["source_store"] != s_ or m is keep]
        per_store = Counter(m["source_store"] for m in members)
        bad = {s for s, n in per_store.items() if n > 1}
        if bad:
            conflicts += 1
        clean = [m for m in members if m["source_store"] not in bad]
        if len({m["source_store"] for m in clean}) < 2:
            continue
        eans = sorted({ean_of[m["id"]] for m in clean if m["id"] in ean_of})
        key = eans[0] if eans else f"{clean[0]['market']}:" + (
            name_key(clean[0]["brand"], clean[0]["name"], clean[0].get("subtitle"), clean[0].get("category")) or "")
        for m in clean:
            out[m["id"]] = key
    stats = {"groups": len(set(out.values())), "rows": len(out),
             "store_conflicts": conflicts, "name_bridges_skipped": skipped_bridge,
             "name_gender_conflicts": skipped_gender, "name_price_outliers": skipped_price}
    return out, stats


def main():
    if not DB_URL:
        rows = json.load(open(os.environ["PRODUCTS_JSON"]))
        out, stats = build_groups(rows)
        print(stats)
        return out, rows
    import psycopg2
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    canonicalize_brands(cur)
    cur.execute("SELECT id, source_store, market, brand, name, subtitle, barcode, category, subcategory, price_current "
                "FROM products WHERE in_stock = true")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    print(f"Товаров в наличии: {len(rows)}")
    out, stats = build_groups(rows)
    print(f"Групп: {stats['groups']}, товаров в группах: {stats['rows']}, "
          f"групп с дублем внутри магазина (магазин исключён): {stats['store_conflicts']}, "
          f"по названию пропущено: неоднозначных {stats['name_bridges_skipped']}, "
          f"муж/жен {stats['name_gender_conflicts']}, разница в цене >{MAX_NAME_PRICE_RATIO:g}× "
          f"{stats['name_price_outliers']}")
    print("По магазинам:", dict(Counter(r["source_store"] for r in rows if r["id"] in out)))
    # Guard: a broken run must not wipe every comparison on the site.
    cur.execute("SELECT count(*) FROM products WHERE product_group_key IS NOT NULL")
    before = cur.fetchone()[0]
    if before > 500 and len(out) < before * 0.5:
        print(f"⚠️  Было {before} товаров в группах, стало бы {len(out)} — подозрительно, ничего не пишем.")
        sys.exit(1)
    by_key = defaultdict(list)
    for id_, key in out.items():
        by_key[key].append(id_)
    cur.execute("UPDATE products SET product_group_key = NULL WHERE product_group_key IS NOT NULL "
                "AND NOT (id = ANY(%s))", (list(out),))
    print(f"Сброшено устаревших групп: {cur.rowcount}")
    n = 0
    for key, ids in by_key.items():
        cur.execute("UPDATE products SET product_group_key = %s WHERE id = ANY(%s) "
                    "AND product_group_key IS DISTINCT FROM %s", (key, ids, key))
        n += cur.rowcount
    conn.commit()
    conn.close()
    print(f"Записано/изменено групп у товаров: {n}")
    print("Готово.")


if __name__ == "__main__":
    main()
