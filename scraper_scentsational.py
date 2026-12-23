"""Scentsational (UK discount fragrance & beauty retailer, scentsational.com)
— Awin advertiser 22373, joined 2026-12-08 on BeautySorted's publisher
2737650. The programme has NO Awin product feed, so we read the store itself.

Fast nightly mode (since 2026-12-08, ~4-6 min instead of ~80):
1. Category listings (?show=60, ~80 pages) give pid, url, brand, title,
   price, RRP and image for ~99.8% of the catalogue. Listings only show
   in-stock products (no OOS markers, every card has a buy button).
2. Product pages (JSON-LD) are opened ONLY for products not yet in the DB
   (need category/brand), for sitemap products missing from every listing,
   and for DB products that dropped off the listings (to confirm they're
   gone before deleting).
FULL=1 forces the old mode (every product page, ~80 min) — e.g. to
re-classify everything after changing classify_store().

Notes found while building this (2026-12-08):
- scentsational.co.uk is a parked domain for sale — the store is
  www.scentsational.com.
- The site localises the *currency label* by visitor country (JSON-LD said
  USD from a non-UK IP) but the numeric price is the same GBP base price in
  every currency. We pin the session to GBP via /currency/GBP/ and refuse
  product pages whose priceCurrency isn't GBP / listing cards whose price
  isn't inside a <span class="GBP">.
- robots.txt asks for Crawl-delay 2 → strictly sequential, 2s between
  requests. The server sometimes drops a connection → retries.
- Old price comes from the visible "RRP: £X" line.

Env: DB_URL (BeautySorted Supabase) — without it this is a dry run.
LIMIT=N → only N sitemap products per sitemap / N listing pages (testing; never writes).
"""

from datetime import datetime, timezone
from collections import Counter
import html
import json
import os
import re
import sys
import time

import requests

DB_URL = os.environ.get("DB_URL", "")
LIMIT = int(os.environ.get("LIMIT", "0") or 0)
FULL = os.environ.get("FULL", "") == "1"
# Fast mode also re-opens up to this many existing products a night whose
# barcode was never checked (column added 2026-12-08) — backfills the
# catalogue over ~a week without one long run.
BACKFILL_MAX = int(os.environ.get("BACKFILL_MAX", "250"))

SOURCE_STORE = "Scentsational"
MARKET = "UK"
BASE = "https://www.scentsational.com"
DELAY = 2.0
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
           "Accept-Language": "en-GB,en;q=0.9"}

session = requests.Session()
session.headers.update(HEADERS)
_last = [0.0]


def polite_get(url, timeout=30):
    wait = DELAY - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    r = None
    for attempt in range(3):
        try:
            r = session.get(url, timeout=timeout)
            break
        except requests.RequestException as e:
            print(f"  ! {url}: {e} (попытка {attempt + 1})")
            time.sleep(DELAY * (attempt + 2))
    _last[0] = time.time()
    return r


def product_urls():
    r = polite_get(f"{BASE}/sitemap-index.xml")
    if r is None or r.status_code != 200:
        raise SystemExit("sitemap-index недоступен — выходим, базу не трогаем")
    maps = sorted(set(re.findall(r"<loc>([^<]*sitemap-products_[^<]*)</loc>", r.text)))
    urls = {}
    for m in maps:
        rr = polite_get(m)
        if not rr or rr.status_code != 200:
            print(f"  ! sitemap {m}: {rr.status_code if rr else 'error'}")
            continue
        locs = re.findall(r"<loc>([^<]+)</loc>", rr.text)
        if LIMIT:
            locs = locs[:LIMIT]
        for u in locs:
            mid = re.search(r"-p(\d+)/?$", u)
            if mid:
                urls.setdefault(mid.group(1), u)
        print(f"  {m.rsplit('/', 1)[-1]}: {len(locs)}")
    return urls

LISTING_EXTRA = ["arabic-c1324", "k-beauty-c1325"]
CARD_PRICE_RE = re.compile(r'product__details__prices__price[^"]*"[^>]*>(?:\s|<[^>]+>)*?<span\s+class="GBP"\s*>\s*(?:£|&pound;)\s*([\d,]+\.?\d*)')
CARD_RRP_RE = re.compile(r'product__details__prices__rrp[^"]*"[^>]*>\s*RRP:(?:\s|<[^>]+>)*?<span\s+class="GBP"\s*>\s*(?:£|&pound;)\s*([\d,]+\.?\d*)')
CARD_LINK_RE = re.compile(r'product__details__title[^>]*>\s*<a\s[^>]*?href="(/[^"]*-p(\d+))"[^>]*>(.*?)</a>', re.S)
CARD_BRAND_RE = re.compile(r'^\s*<span>\s*(.*?)\s*</span>(.*)$', re.S)
CARD_IMG_RE = re.compile(r'data-src="(/images/[^"]+?)_(?:thumb|medium|image)\.(jpg|jpeg|png|webp)"')


def category_paths():
    r = polite_get(f"{BASE}/sitemap-categories.xml")
    if r is None or r.status_code != 200:
        raise SystemExit("sitemap-categories недоступен — выходим, базу не трогаем")
    cats = re.findall(r"<loc>https://www\.scentsational\.com/([^<]+)</loc>", r.text)
    return list(dict.fromkeys([c for c in cats if re.search(r"-c\d+$", c)] + LISTING_EXTRA))


def parse_cards(page_html):
    out = []
    chunks = page_html.split('data-infid')[1:]
    for ch in chunks:
        m = CARD_LINK_RE.search(ch)
        if not m:
            continue
        path, pid, title_html = m.group(1), m.group(2), m.group(3)
        bm = CARD_BRAND_RE.match(title_html)
        brand = clean_text(bm.group(1)) if bm else None
        rest = clean_text(bm.group(2) if bm else title_html)
        pm = CARD_PRICE_RE.search(ch)
        if not pm:
            continue
        rm = CARD_RRP_RE.search(ch)
        im = CARD_IMG_RE.search(ch)
        out.append({
            "pid": pid,
            "path": path.lstrip("/"),
            "brand": brand,
            "name": f"{brand} {rest}".strip() if brand else rest,
            "price": money(pm.group(1)),
            "rrp": money(rm.group(1)) if rm else None,
            "image": f"{BASE}{im.group(1)}_image.{im.group(2)}" if im else None,
        })
    return out


def crawl_listings(stats):
    found = {}
    cats = category_paths()
    pages = 0
    for c in cats:
        page = 1
        while True:
            r = polite_get(f"{BASE}/{c}?show=60&page={page}")
            pages += 1
            if r is None or r.status_code != 200:
                stats[f"listing http {r.status_code if r is not None else 'error'}"] += 1
                raise SystemExit(f"Листинг {c} p{page} недоступен — выходим, базу не трогаем")
            cards = parse_cards(r.text)
            for cd in cards:
                found.setdefault(cd["pid"], cd)
            tot = re.findall(r"(\d[\d,]*)\s*(?:products|items|results)", r.text, re.I)
            total = int(tot[0].replace(",", "")) if tot else 0
            if not cards or page * 60 >= total or (LIMIT and pages >= LIMIT):
                break
            page += 1
        if LIMIT and pages >= LIMIT:
            break
    print(f"Листинги: {len(cats)} категорий, {pages} страниц, {len(found)} товаров")
    return found


def db_existing():
    """external_id → (category, subcategory, product_type, brand, name, product_url, barcode, description)."""
    if not DB_URL:
        return {}
    import psycopg2
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("SELECT external_id, category, subcategory, product_type, brand, name, product_url, barcode, description "
                "FROM products WHERE source_store = %s", (SOURCE_STORE,))
    rows = {r[0]: r[1:] for r in cur.fetchall()}
    conn.close()
    return rows


# ── classification ─────────────────────────────────────────────────────
SKIP_RE = re.compile(r"\b(sample|tester|vial|gift card|gift voucher|carrier bag|gift wrap|refill pump)\b", re.I)
SET_RE = re.compile(r"\b(gift set|giftset|set\b|coffret|collection\b|duo\b|trio\b|discovery)", re.I)
MIST_RE = re.compile(r"\b(body mist|hair mist|body spray|fragrance mist|scented mist)\b", re.I)
FRAGRANCE_RE = re.compile(
    r"\b(eau de parfum|eau de toilette|eau de cologne|edp|edt|parfum|perfume|cologne|extrait|"
    r"fragrance|aftershave|after shave|attar|elixir|perfumes|fragrances|eau fraiche|eau fraîche|fragrant water)\b", re.I)
MEN_RE = re.compile(r"\b(men|mens|men's|man|homme|for him|uomo|hombre|masculin)\b", re.I)
WOMEN_RE = re.compile(r"\b(women|womens|women's|woman|ladies|femme|for her|donna|mujer|feminin)\b", re.I)
UNISEX_RE = re.compile(r"\bunisex\b", re.I)

OTHER_CATS = [
    # (regex, category, subcategory)
    (re.compile(r"\b(shower gel|body wash|bath|soap)\b", re.I), "Bath & Body", "Body Wash"),
    (re.compile(r"\b(body lotion|body cream|body milk|body butter|deodorant|deo stick|antiperspirant)\b", re.I), "Bath & Body", "Body Moisturisers"),
    (re.compile(r"\b(hand cream|hand wash)\b", re.I), "Bath & Body", "Hand & Foot Care"),
    (re.compile(r"\b(body oil|dry oil)\b", re.I), "Bath & Body", "Body Oils"),
    (re.compile(r"\b(shampoo)\b", re.I), "Haircare", "Shampoo"),
    (re.compile(r"\b(conditioner)\b", re.I), "Haircare", "Conditioner"),
    (re.compile(r"\b(serum)\b", re.I), "Skincare", "Serums"),
    (re.compile(r"\b(eye cream|eye gel|eye contour)\b", re.I), "Skincare", "Eye Care"),
    (re.compile(r"\b(cleanser|cleansing|micellar|face wash)\b", re.I), "Skincare", "Cleansers"),
    (re.compile(r"\b(toner|essence|lotion tonique)\b", re.I), "Skincare", "Toners & Essences"),
    (re.compile(r"\b(spf\s?\d*|sunscreen|sun cream)\b", re.I), "Skincare", "SPF"),
    (re.compile(r"\b(face mask|sheet mask|mask)\b", re.I), "Skincare", "Face Masks"),
    (re.compile(r"\b(moisturi[sz]er|day cream|night cream|face cream|cream)\b", re.I), "Skincare", "Moisturisers"),
    (re.compile(r"\b(lipstick|lip gloss|lip liner)\b", re.I), "Makeup", "Lips"),
    (re.compile(r"\b(mascara|eyeliner|eyeshadow|eye shadow|brow)\b", re.I), "Makeup", "Eyes"),
    (re.compile(r"\b(foundation|concealer|powder|blush|bronzer|primer|highlighter)\b", re.I), "Makeup", "Face"),
    (re.compile(r"\b(shaving|shave)\b", re.I), "Bath & Body", "Body Wash"),
]

PRODUCT_TYPES = [
    (re.compile(r"\bextrait\b", re.I), "Extrait de Parfum"),
    (re.compile(r"\b(eau de parfum|edp)\b", re.I), "Eau de Parfum"),
    (re.compile(r"\b(eau de toilette|edt)\b", re.I), "Eau de Toilette"),
    (re.compile(r"\b(eau de cologne|cologne)\b", re.I), "Eau de Cologne"),
    (re.compile(r"\b(aftershave|after shave)\b", re.I), "Aftershave"),
    (re.compile(r"\bparfum\b", re.I), "Parfum"),
]
SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s?ml\b", re.I)


STORE_CATS = [
    # (regex on the store's own category names, our category, default subcategory)
    (re.compile(r"\b(sundries|waxing|healthy living)\b", re.I), None, None),
    (re.compile(r"\bgift sets?\b", re.I), "GIFT", None),
    (re.compile(r"\bcosmetics\b", re.I), "Makeup", None),
    (re.compile(r"\b(hair ?care|hair products)\b", re.I), "Haircare", None),
    (re.compile(r"\bbath (and|&) body\b|\bbath-body\b", re.I), "Bath & Body", None),
    (re.compile(r"\btanning\b", re.I), "Bath & Body", "Body Moisturisers"),
    (re.compile(r"\b(skin ?care|k-beauty)\b", re.I), "Skincare", None),
    (re.compile(r"\b(perfumes?|fragrances?|miniatures?|arabic)\b", re.I), "Fragrance", None),
]
HAIR_SUBS = [
    (re.compile(r"\bshampoo", re.I), "Shampoo"),
    (re.compile(r"\bconditioner", re.I), "Conditioner"),
    (re.compile(r"\b(mask|treatment|oil|serum|repair)\b", re.I), "Treatments & Masks"),
    (re.compile(r"\b(spray|wax|gel|clay|paste|pomade|mousse|powder|cream|styl)", re.I), "Styling"),
]
MAKEUP_SUBS = [
    (re.compile(r"\b(lip|lipstick|gloss)", re.I), "Lips"),
    (re.compile(r"\b(mascara|eyeliner|eye ?shadow|brow|lash|kohl)", re.I), "Eyes"),
    (re.compile(r"\b(brush|sponge|sharpener|tweezer)", re.I), "Brushes & Tools"),
    (re.compile(r"\b(foundation|concealer|powder|blush|bronzer|primer|highlighter|bb cream|cc cream)", re.I), "Face"),
]


def gender_sub(text):
    if UNISEX_RE.search(text):
        return "Unisex Fragrance"
    m, w = bool(MEN_RE.search(text)), bool(WOMEN_RE.search(text))
    if m and not w:
        return "Men's Fragrance"
    if w and not m:
        return "Women's Perfume"
    return None


def _classify_store_raw(name, store_cats, section):
    """Store's own category names first, name-based rules as fallback.
    section = 'women' | 'men' | '' (from the URL's top-level segment)."""
    cats = " / ".join(store_cats)
    ptype = next((label for rx, label in PRODUCT_TYPES if rx.search(name)), None)
    target = sub = None
    for rx, cat, dsub in STORE_CATS:
        if rx.search(cats):
            if cat is None:
                return None
            target, sub = cat, dsub
            break
    if target is None:
        return classify(name, cats)
    gtext = f"{name} {section}"
    if target == "GIFT":
        if FRAGRANCE_RE.search(name) or not any(rx.search(name) for rx, _, _ in OTHER_CATS):
            return "Fragrance", "Gift Sets", ptype
        c = classify(name, "")
        return (c[0], "Gift Sets" if c[0] == "Skincare" else c[1], None) if c else ("Fragrance", "Gift Sets", ptype)
    if target == "Fragrance":
        if MIST_RE.search(name):
            return "Fragrance", "Body Mists", "Body Mist"
        if SET_RE.search(name):
            return "Fragrance", "Gift Sets", ptype
        nonfrag = next(((c, s) for rx, c, s in OTHER_CATS if rx.search(name)), None)
        if nonfrag and not FRAGRANCE_RE.search(name):
            return nonfrag[0], nonfrag[1], None
        return "Fragrance", gender_sub(gtext), ptype
    if target == "Haircare":
        return "Haircare", next((s for rx, s in HAIR_SUBS if rx.search(name)), None), None
    if target == "Makeup":
        return "Makeup", next((s for rx, s in MAKEUP_SUBS if rx.search(name)), None), None
    if target == "Skincare":
        c = classify(name, "")
        if c and c[0] == "Skincare":
            return c
        return "Skincare", None, None
    if target == "Bath & Body":
        c = classify(name, "")
        if c and c[0] == "Bath & Body":
            return c
        return "Bath & Body", sub, None
    return target, sub, ptype


# Cheap hair/nail bits nobody price-compares (user decision 2026-12-09):
# clips, grips, pins, bands, scrunchies, rollers, perm rods, combs, nail files…
SMALL_ACCESSORY_RE = re.compile(
    r"\b(clips?|clamps?|grips|wavey grips?|kirby|bobby pins?|hair ?pins?|strong pins?|pins|hair ?bands?|headbands?|"
    r"scrunchies?|scrunchie|elastics?|hair ?ties?|bobbles?|snoods?|hair ?nets?|rollers|"
    r"curlers? (?:pack|set)|perm rods?|rods|combs?|tail comb|sectioning|nail files?|"
    r"emery boards?|toe separators?|cotton (?:pads|buds|wool)|tissues|wipes|shower caps?|"
    r"klipz|hair grips?|slides|claw)\b", re.I)
# Real devices that may share those words — never dropped as accessories.
# A size ("250ml", "75g") or a "+" (gift set listing its contents) means the
# accessory word is just a freebie inside a real product → keep it.
REAL_PRODUCT_RE = re.compile(r"\d\s?(ml|g|oz)\b|\+", re.I)
HOME_FRAGRANCE_RE = re.compile(r"\b(candles?|reed diffusers?|diffusers?|room sprays?|room mists?|room scent|wax melts?|home fragrance|scent atomiser)\b", re.I)
DEVICE_RE = re.compile(r"\b(clipper|trimmer|dryer|straightener|styler|curling (?:iron|wand|tong)|"
                       r"hot brush|air ?wrap|shaver)", re.I)

# Second pass for products the first pass left without a subcategory (or
# filed in the store's wrong top category). Order matters: first match wins.
REFINE_RULES = [
    (r"\b(led (?:mask|panel|device|light)|light therapy|microcurrent|toning device|facial device|ipl|hair removal device|cleansing device|gua sha device)", "Tools & Devices", None),
    (r"\b(bodyspray|perfumed spray|perfume mist|hair & body perfume|body mist|body spray|hair mist|body & hair mist|body and hair mist|fragrance mist|all over body spray|perfumed body mist)\b", "Fragrance", "Body Mists"),
    (r"\b(deodorant|deo\b|anti ?-?perspirant)", "Bath & Body", "Deodorants"),  # not bare "roll-on": SPF, eye, massager roll-ons (2026-12-16)
    (r"\b(gradual tan|self[- ]?tan|tanning|tan mousse|tan remover|tanning mitt|bronzing drops|self tanning)", "Bath & Body", "Self Tan"),
    (r"\b(bath bombs?|bath fizzers?|shower gel|shower foam|shower whip|shower cream|shower oil|body wash|bath foam|bath oil|bath salts?|bath soak|soap|3 in 1 shower)", "Bath & Body", "Body Wash"),
    (r"\b(hand cream|hand wash|hand sanitiser|handrub|hand balm|foot cream|foot treatment|pedicure)", "Bath & Body", "Hand & Foot Care"),
    (r"\b(body cream|body lotion|body butter|body milk|bum bum|body moisturi[sz]er|body souffl|body balm|body gel)", "Bath & Body", "Body Moisturisers"),
    (r"\b(body oil|glow oil|massage oil|dry oil)\b", "Bath & Body", "Body Oils"),
    (r"\b(body scrub|body polish|body exfoliat)", "Bath & Body", "Body Scrubs"),
    (r"\b(nail polish|nail lacquer|nail colou?r|lacquer|manicure|top coat|base coat|nail)", "Makeup", "Nails"),
    (r"\b(mascara|eyeliner|eye ?shadow|eye pencil|eyelash|lashes|kohl|brow|lash|liner|pencil|eye colou?r|eye stylo)", "Makeup", "Eyes"),
    (r"\b(lipstick|lip gloss|lip liner|lip pencil|lip stain|lip tint|lip lacquer)", "Makeup", "Lips"),
    (r"\b(palette|makeup stick|make-up stick|cushion|cc cream|bb cream|cc\+|setting spray|make-?up fixer|fixing spray|illuminat|contour|bronz|blush|highlight|foundation|concealer|powder|primer|click stick|touche eclat|panstick|makeup\\b|tint|glitter|base)", "Makeup", "Face"),
    (r"\b(brush|sponge|vanity|make-?up bag|cosmetic bag|sharpener|tweezer)", "Makeup", "Brushes & Tools"),
    (r"\b(hair colou?r|colorsmetique|permanent|semi[- ]permanent|developer|welloxon|oxidant|peroxide|colou?r filters|cromatone|voil[aà]|bleach|lightener|root touch|hair dye|toner\b.*hair|precision blend|colour set|color set|cromatics|headpaint|direct colou?r|touch up|colou?r)", "Haircare", "Hair Colour"),
    (r"(clipper|trimmer|dryer|straightener|straigtener|styler|curling|hot brush|blade|paddle|brush|scissors|cutting guides)", "Haircare", "Hair Tools"),
    (r"\b(shampoo)", "Haircare", "Shampoo"),
    (r"\b(conditioner|conditoner|condtioner|detangl)", "Haircare", "Conditioner"),
    (r"\b(mask|treatment|oil|serum|repair|scalp|dermabrasion|elixir|leave[- ]in|balm|curlixir|masque|bond|plex|filler|enhancer|amino|detox|protein|protector)", "Haircare", "Treatments & Masks"),
    (r"\b(fibre|fiber|foam|mousse|root lifter|lifter|curl|setting lotion|brilliantine|crafter|texture|spray|wax|gel|clay|paste|pomade|cream|putty|hold|volum|hairspray|gum|mud|mist|lotion|creme)", "Haircare", "Styling"),
    (r"\b(gift set|set|kit|pieces|bundle|duo|trio|collection|travel)", None, "Gift Sets"),
    (r"\b(eye)\b", "Skincare", "Eye Care"),
    (r"(foliant)", "Skincare", "Exfoliators"),
    (r"\b(ampoule|concentrate|booster|serum|drops|complex|corrector|treatment|matrix|aquagel|retinol|retinal|retinoate|peptides?|vitamin c|niacinamide|glycolic|c-tetra|ferulic|hyaluronic|b5|activator|intensifier|catalyst|interrupter|resveratrol|p-tiox|bakuchiol|pdrn)", "Skincare", "Serums"),
    (r"\b(eye cream|eye gel|eye patch|eye pad|eye contour|eye balm)", "Skincare", "Eye Care"),
    (r"\b(sleeping pack|sleeping mask|mask|masque|patch)", "Skincare", "Face Masks"),
    (r"\b(pad|pads|toner|tonic|essence|mist|spray|lotion|softener)", "Skincare", "Toners & Essences"),
    (r"\b(lip balm|lip care|lip mask|lip oil)", "Skincare", "Lip Care"),
    (r"\b(face oil|facial oil|night oil|oil)\b", "Skincare", "Face Oils"),
    (r"\b(exfoliat|peel|scrub|aha|bha)", "Skincare", "Exfoliators"),
    (r"\b(cleans|micellar|wash|foam|remover|polisher|precleanse|simply clean)", "Skincare", "Cleansers"),
    (r"\b(spf|sunscreen|sun ?(cream|screen|lotion|block|care|protection|milk|spray))", "Skincare", "SPF"),
    (r"\b(cream|moistur|hydrat|gel|balm|emulsion|fluid|lotion|creme|crème|repair|restore|recovery|ointment|emollience|cocoon|nectar|jelly|lipid|moist|night|protect)", "Skincare", "Moisturisers"),
]
REFINE_RULES = [(re.compile(rx, re.I), c, s) for rx, c, s in REFINE_RULES]
# Which categories a store-filed product may be moved into by REFINE_RULES.
# Hair/skin/makeup rules only apply inside their own category (a "hair mask"
# must not become a face mask); body-care and fragrance-mist rules may pull
# products out of any category (PC files shower gels and deodorants under
# Skincare).
CROSS_CATS = {"Bath & Body", "Fragrance", "Tools & Devices"}


BODY_FALLBACK = [
    (re.compile(r"(exfoliat|salt glow|scrub|polish)", re.I), "Body Scrubs"),
    (re.compile(r"(soak|bath|cleansing)", re.I), "Body Wash"),
    (re.compile(r"(massage|muscle|oil)", re.I), "Body Oils"),
    (re.compile(r"(cream|lotion|balm|gel|butter)", re.I), "Body Moisturisers"),
]
HAIR_WORD_RE = re.compile(r"\b(shampoo|conditioner|condtioner|hair|hairspray|detangler|leave[- ]in|curl|styling|heat protect)", re.I)


def refine(name, category, subcategory):
    if subcategory:
        return category, subcategory
    if category == "Fragrance" and MEN_RE.search(name) and WOMEN_RE.search(name):
        return category, "Unisex Fragrance"
    for rx, cat, sub in REFINE_RULES:
        if not rx.search(name):
            continue
        if cat is None:                       # gift-set rule keeps the category
            if category in ("Skincare", "Fragrance", "Haircare", "Makeup", "Bath & Body"):
                return category, sub
            continue
        if cat == "Haircare" and category != "Haircare" and not HAIR_WORD_RE.search(name):
            continue
        if cat == category or cat in CROSS_CATS or cat == "Haircare" or (cat == "Makeup" and category == "Skincare"):
            return cat, sub
    if category == "Bath & Body":           # body-care fallbacks by product form
        for rx, sub in BODY_FALLBACK:
            if rx.search(name):
                return category, sub
    return category, subcategory


# Nail polish & nail bits: cheap, nobody price-compares them — dropped
# entirely (user decision 2026-12-09), like SMALL_ACCESSORY_RE above.
NAIL_RE = re.compile(r"\b(nail|nails|manicure|pedicure kit|cuticle|top coat|base coat|gel polish|varnish|vernis|nail enamel|vinylux|shellac|mani in a box|pedi in a box)\b", re.I)


HAND_NAIL_CREAM_RE = re.compile(r"\bhand (and|&) nail|nail (and|&) cuticle oil|nail cream", re.I)


def is_unwanted(name):
    """Name-only drop rules (nails, cheap hair/nail bits)."""
    if NAIL_RE.search(name) and not HAND_NAIL_CREAM_RE.search(name):
        return True
    return bool( (SMALL_ACCESSORY_RE.search(name) and not DEVICE_RE.search(name)
                                         and not REAL_PRODUCT_RE.search(name)))


def is_home_fragrance(name):
    # Candles/diffusers are kept (Tom Ford, Jo Malone… are real price
    # comparisons), just in their own subcategory — user 2026-12-09.
    return bool(HOME_FRAGRANCE_RE.search(name) and not re.search(r"\bhair", name, re.I))


def reclassify_name_only(name, category, subcategory):
    """Re-apply the name-based rules to an already-stored product, without
    opening its page. → None (drop it) or (category, subcategory)."""
    if is_unwanted(name):
        return None
    if is_home_fragrance(name):
        return "Fragrance", "Home Fragrance"
    return refine(name, category, subcategory)


def guess_by_name(name):
    """Last resort when neither the shop's category nor the first-pass rules
    place a product (feeds with no usable category, e.g. MyBeauty.Boutique).
    → (category, subcategory) or None."""
    hairy = bool(HAIR_WORD_RE.search(name))
    for rx, cat, sub in REFINE_RULES:
        if cat is None or not rx.search(name):
            continue
        if (cat == "Haircare") != hairy and cat not in CROSS_CATS:
            continue
        return cat, sub
    return None


def classify_store(name, store_cats, section):
    if is_unwanted(name):
        return None
    if is_home_fragrance(name):
        return "Fragrance", "Home Fragrance", None
    c = _classify_store_raw(name, store_cats, section)
    if not c:
        return None
    cat, sub = refine(name, c[0], c[1])
    return cat, sub, c[2] if cat == "Fragrance" else None


def classify(name, cat_text):
    """→ (category, subcategory, product_type) or None to skip."""
    text = f"{name} {cat_text}"
    ptype = next((label for rx, label in PRODUCT_TYPES if rx.search(name)), None)
    if MIST_RE.search(text):
        return "Fragrance", "Body Mists", "Body Mist"
    is_frag = bool(FRAGRANCE_RE.search(text))
    if is_frag and SET_RE.search(name):
        return "Fragrance", "Gift Sets", ptype
    if is_frag and not any(rx.search(name) for rx, _, _ in OTHER_CATS):
        if UNISEX_RE.search(text):
            sub = "Unisex Fragrance"
        elif MEN_RE.search(text) and not WOMEN_RE.search(text):
            sub = "Men's Fragrance"
        elif WOMEN_RE.search(text) and not MEN_RE.search(text):
            sub = "Women's Perfume"
        else:
            sub = None
        return "Fragrance", sub, ptype
    for rx, cat, sub in OTHER_CATS:
        if rx.search(name):
            if SET_RE.search(name):
                return cat, "Gift Sets" if cat in ("Skincare", "Fragrance") else sub, None
            return cat, sub, None
    if is_frag:
        return "Fragrance", None, ptype
    return None


def money(v):
    try:
        x = float(str(v).replace(",", "").replace("£", "").strip())
        return x if x > 0 else None
    except (TypeError, ValueError):
        return None


def clean_text(s):
    s = s or ""
    # Some shops send HTML escaped twice (&amp;lt;p&amp;gt;) — found 2026-12-09
    # on 1,418 Scentsational descriptions: unescape until it stops changing.
    for _ in range(3):
        u = html.unescape(s)
        if u == s:
            break
        s = u
    s = re.sub(r"<\s*br\s*/?>|</p>|</li>|</div>|</h[1-6]>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "• ", s, flags=re.I)
    # quote-aware: attribute values may contain ">" (Tailwind classes like
    # "[&:has(x)>*]:…" in descriptions pasted from a chat app)
    s = re.sub(r"<(?:\"[^\"]*\"|'[^']*'|[^'\">])*>", "", s)
    s = re.sub(r"</?(?:[a-zA-Z][^<]*)?$", "", s)   # tag cut off by a length limit
    s = re.sub(r"&[#a-zA-Z0-9]*$", "", s)      # half an entity at the very end
    # LloydsPharmacy wraps bullet lists in ##features## … ##end-features## (2026-12-23)
    s = re.sub(r"##[a-z-]+##", "", s, flags=re.I)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()



RRP_RE = re.compile(r'price-info__rrp"[^>]*>(?:\s|<[^>]+>)*RRP:?(?:\s|<[^>]+>)*(?:£|&pound;)\s*([\d,]+\.?\d*)')
DESC_RE = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"', re.I)


def parse_product(pid, url, stats):
    path = url.split(BASE, 1)[-1].lstrip("/")
    r = polite_get(url)
    if r is None or r.status_code != 200:
        stats[f"http {r.status_code if r is not None else 'error'}"] += 1
        return None
    ld = None
    for blob in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', r.text, re.S):
        try:
            d = json.loads(blob)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "Product":
            ld = d
            break
    if not ld:
        stats["no json-ld"] += 1
        return None
    offer = ld.get("Offers") or ld.get("offers") or {}
    if isinstance(offer, list):
        offer = offer[0] if offer else {}
    if offer.get("priceCurrency") != "GBP":
        # pin the session to GBP once, then re-read this page
        r2 = polite_get(f"{BASE}/currency/GBP/{path}")
        m = re.search(r'"priceCurrency"\s*:\s*"([A-Z]{3})"', r2.text if r2 is not None else "")
        if not m or m.group(1) != "GBP":
            stats["not GBP"] += 1
            return None
        r = r2
    price = money(offer.get("price"))
    if not price:
        stats["no price"] += 1
        return None
    name = clean_text(ld.get("name") or "")
    brand_obj = ld.get("Brand") or ld.get("brand") or {}
    brand = clean_text(brand_obj.get("name") if isinstance(brand_obj, dict) else str(brand_obj)) or None
    # JSON-LD name is "Brand Product - 50ml Eau De Parfum Spray"; the page
    # title (og:title) drops the brand → keep the full one for search.
    # JSON-LD name repeats the brand ("Afnan Afnan 9AM …") — drop the dupe.
    if brand:
        dup = re.compile(r"^\s*" + re.escape(brand) + r"\s+(?=" + re.escape(brand) + r"\b)", re.I)
        name = dup.sub("", name)
    if SKIP_RE.search(name):
        stats["skip: sample/tester/etc"] += 1
        return None
    cats = [c for c in dict.fromkeys(ld.get("category") or []) if "/" not in c]
    section = url.split(BASE + "/", 1)[-1].split("/", 1)[0]
    section = "women" if section.startswith("women") else "men" if section.startswith("men") else ""
    cls = classify_store(name, cats, section)
    if not cls:
        stats["skip: store category"] += 1
        return None
    category, subcategory, ptype = cls

    m = RRP_RE.search(r.text)
    rrp = money(m.group(1)) if m else None
    price_original = f"£{rrp:.2f}" if rrp and rrp > price + 0.009 else None
    img = ld.get("image")
    img = img[0] if isinstance(img, list) and img else img
    img = (BASE + img) if img and img.startswith("/") else img
    in_stock = "InStock" in str(offer.get("availability") or "")
    size = SIZE_RE.search(name)
    # GTIN from JSON-LD ("gtin13" here, sometimes a 12-digit UPC). "" means
    # "checked, retailer gives none" so the nightly backfill skips it.
    gtin = next((str(ld.get(k)).strip() for k in ("gtin13", "gtin", "gtin14", "gtin12", "gtin8") if ld.get(k)), "")
    gtin = gtin if re.fullmatch(r"\d{8,14}", gtin) and set(gtin) != {"0"} else ""
    dm = DESC_RE.search(r.text)
    desc = clean_text(dm.group(1)) if dm else ""
    if desc.lower() == name.lower() or len(desc) < 40:
        desc = ""

    return {
        "external_id": f"scentsational-{pid}",
        "name": name[:250],
        "brand": brand,
        "source_store": SOURCE_STORE,
        "subtitle": f"{size.group(1)}ml" if size else None,
        "image_url": img,
        "images": [img] if img else [],
        "image_hover_url": None,
        "product_url": f"{BASE}/{path}",
        "category_url": f"{BASE}/{path.rsplit('/', 1)[0]}" if "/" in path else BASE,
        "last_seen_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "category": category,
        "subcategory": subcategory,
        "product_type": ptype,
        "discount_type": "sale" if price_original else "none",
        "price_current": f"£{price:.2f}",
        "price_original": price_original,
        "currency": "GBP",
        "market": MARKET,
        "availability": "in_stock" if in_stock else "out_of_stock",
        "in_stock": in_stock,
        "description": desc[:4000],
        "barcode": gtin,
    }


UPSERT_SQL = """
        INSERT INTO products (
            external_id, name, brand, source_store, subtitle,
            image_url, images, image_hover_url, product_url, category_url,
            last_seen_at, category, subcategory, product_type, discount_type,
            price_current, price_original, currency, market,
            availability, in_stock, description, barcode, updated_at
        ) VALUES (
            %(external_id)s, %(name)s, %(brand)s, %(source_store)s, %(subtitle)s,
            %(image_url)s, %(images)s, %(image_hover_url)s, %(product_url)s, %(category_url)s,
            %(last_seen_at)s, %(category)s, %(subcategory)s, %(product_type)s, %(discount_type)s,
            %(price_current)s, %(price_original)s, %(currency)s, %(market)s,
            %(availability)s, %(in_stock)s, %(description)s, %(barcode)s, NOW()
        )
        ON CONFLICT (external_id) DO UPDATE SET
            name            = EXCLUDED.name,
            brand           = EXCLUDED.brand,
            subtitle        = EXCLUDED.subtitle,
            image_url       = CASE WHEN products.image_url_override THEN products.image_url ELSE EXCLUDED.image_url END,
            images          = CASE WHEN products.image_url_override THEN products.images ELSE EXCLUDED.images END,
            image_hover_url = CASE WHEN products.image_url_override THEN products.image_hover_url ELSE EXCLUDED.image_hover_url END,
            product_url     = EXCLUDED.product_url,
            category_url    = EXCLUDED.category_url,
            last_seen_at    = EXCLUDED.last_seen_at,
            category        = CASE WHEN products.category_override THEN products.category ELSE EXCLUDED.category END,
            subcategory     = CASE WHEN products.category_override THEN products.subcategory ELSE EXCLUDED.subcategory END,
            product_type    = CASE WHEN products.category_override THEN products.product_type ELSE EXCLUDED.product_type END,
            discount_type   = EXCLUDED.discount_type,
            price_current   = EXCLUDED.price_current,
            price_original  = EXCLUDED.price_original,
            currency        = EXCLUDED.currency,
            market          = EXCLUDED.market,
            availability    = EXCLUDED.availability,
            in_stock        = EXCLUDED.in_stock,
            description     = EXCLUDED.description,
            barcode         = EXCLUDED.barcode,
            updated_at      = NOW()
    """


def save_fast(full_rows, price_updates, delete_ids, existing_count, cat_updates=(), desc_updates=()):
    import psycopg2
    import psycopg2.extras
    # Mass-delete guard: a broken listing crawl must never wipe the store.
    if existing_count and len(delete_ids) > max(50, existing_count * 0.3):
        print(f"⚠️  К удалению {len(delete_ids)} из {existing_count} — подозрительно много, ничего не пишем.")
        sys.exit(1)
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    if delete_ids:
        cur.execute("DELETE FROM products WHERE source_store = %s AND external_id = ANY(%s)",
                    (SOURCE_STORE, list(delete_ids)))
        print(f"Удалено (нет на сайте / нет в наличии): {cur.rowcount}")
    if price_updates:
        psycopg2.extras.execute_batch(cur, """
            UPDATE products SET
                price_current  = %(price_current)s,
                price_original = %(price_original)s,
                discount_type  = %(discount_type)s,
                availability   = 'in_stock',
                in_stock       = true,
                last_seen_at   = %(last_seen_at)s,
                image_url      = CASE WHEN image_url_override OR %(image_url)s IS NULL THEN image_url ELSE %(image_url)s END,
                images         = CASE WHEN image_url_override OR %(image_url)s IS NULL THEN images ELSE ARRAY[%(image_url)s] END,
                updated_at     = NOW()
            WHERE external_id = %(external_id)s
        """, price_updates, page_size=200)
        print(f"Обновлены цены/наличие: {len(price_updates)}")
    if cat_updates:
        psycopg2.extras.execute_batch(cur, """
            UPDATE products SET category = %(category)s, subcategory = %(subcategory)s, updated_at = NOW()
            WHERE external_id = %(external_id)s AND NOT COALESCE(category_override, false)
        """, list(cat_updates), page_size=200)
        print(f"Обновлены категории: {len(cat_updates)}")
    if desc_updates:
        psycopg2.extras.execute_batch(cur, "UPDATE products SET description = %(description)s WHERE external_id = %(external_id)s",
                                      list(desc_updates), page_size=200)
        print(f"Перечищены описания: {len(desc_updates)}")
    conn.commit()
    conn.close()
    if full_rows:
        save_to_supabase_upsert_only(full_rows)


def save_to_supabase_upsert_only(rows):
    """Upsert full product rows (new / re-verified products) — no deletes."""
    import psycopg2
    import psycopg2.extras
    in_stock = [r for r in rows if r["in_stock"]]
    if not in_stock:
        return
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    psycopg2.extras.execute_batch(cur, UPSERT_SQL, in_stock, page_size=200)
    conn.commit()
    conn.close()
    print(f"Добавлено/обновлено полностью: {len(in_stock)}")


def main():
    print("=" * 50)
    print("SCENTSATIONAL (scentsational.com, UK)" + (" — FULL" if FULL else " — fast"))
    print("=" * 50)
    t0 = time.time()
    stats = Counter()
    polite_get(f"{BASE}/currency/GBP/")  # pin session currency
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    listings = {} if FULL else crawl_listings(stats)
    sitemap = product_urls()
    print(f"Sitemap: {len(sitemap)} товаров")
    existing = db_existing()
    ex_pids = {e.split("-", 1)[1] for e in existing}

    if FULL:
        to_fetch = list(sitemap)
    else:
        new = [pid for pid in dict.fromkeys(list(listings) + list(sitemap)) if pid not in ex_pids]
        dropped = [pid for pid in ex_pids if pid not in listings]
        backfill = [e.split("-", 1)[1] for e, v in existing.items()
                    if v[6] is None and e.split("-", 1)[1] in listings][:BACKFILL_MAX]
        to_fetch = list(dict.fromkeys(new + dropped + backfill))
        print(f"Новых: {len(new)}, пропали с листингов (проверим страницу): {len(dropped)}, "
              f"дозаполняем штрихкод: {len(backfill)}")
        if not DB_URL:
            to_fetch = to_fetch[:25]
            print("Сухой прогон без базы — открываем только первые 25 страниц товаров для проверки.")

    full_rows, gone = [], set()
    for i, pid in enumerate(to_fetch, 1):
        url = (f"{BASE}/{listings[pid]['path']}" if pid in listings else
               sitemap.get(pid) or (existing.get(f"scentsational-{pid}") or (None,) * 6)[5])
        row = parse_product(pid, url, stats) if url else None
        if row and row["in_stock"]:
            full_rows.append(row)
        elif f"scentsational-{pid}" in existing:
            gone.add(f"scentsational-{pid}")
        if i % 200 == 0:
            print(f"  … {i}/{len(to_fetch)} страниц товаров ({int(time.time() - t0)}s)")

    fetched = {r["external_id"] for r in full_rows}
    price_updates = []
    for pid, cd in listings.items():
        eid = f"scentsational-{pid}"
        if eid not in existing or eid in fetched or not cd["price"]:
            continue
        orig = f"£{cd['rrp']:.2f}" if cd["rrp"] and cd["rrp"] > cd["price"] + 0.009 else None
        price_updates.append({
            "external_id": eid, "price_current": f"£{cd['price']:.2f}", "price_original": orig,
            "discount_type": "sale" if orig else "none", "last_seen_at": today, "image_url": cd["image"],
        })
    if FULL:
        gone = set(existing) - fetched

    # Rule changes reach already-stored products in the normal ~5-min run:
    # name-based rules are re-applied from the DB copy, no page visits.
    cat_updates, desc_updates = [], []
    for eid, v in existing.items():
        if eid in fetched or eid in gone:
            continue
        cat, sub, name = v[0], v[1], v[4] or ""
        r = reclassify_name_only(name, cat, sub)
        if r is None:
            gone.add(eid)
            stats["убрано по правилам (ногти, мелочь)"] += 1
        elif r != (cat, sub):
            cat_updates.append({"external_id": eid, "category": r[0], "subcategory": r[1]})
        desc = v[7] or ""
        if desc:
            cleaned = clean_text(desc)
            cleaned = "" if len(cleaned) < 40 or cleaned.lower() == name.lower() else cleaned[:4000]
            if cleaned != desc:
                desc_updates.append({"external_id": eid, "description": cleaned})
    print(f"Перекатегоризировано по названию: {len(cat_updates)}, перечищено описаний: {len(desc_updates)}")

    print(f"Итого: полных строк {len(full_rows)}, обновлений цен {len(price_updates)}, "
          f"к удалению {len(gone)}, за {int(time.time() - t0)}s")
    for k, v in stats.most_common():
        print(f"  отброшено — {k}: {v}")
    for (c, sub), n in Counter((p["category"], p["subcategory"]) for p in full_rows).most_common():
        print(f"  {c} / {sub}: {n}")
    for p in full_rows[:15]:
        print(f"  [{p['category']} / {p['subcategory']} / {p['product_type']}] {p['name']} | "
              f"{p['price_current']} (RRP {p['price_original']})")
    for cd in list(listings.values())[:10]:
        print(f"  листинг: {cd['name']} | £{cd['price']} RRP {cd['rrp']} | {cd['image']}")
    if not DB_URL:
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return
    if LIMIT:
        print("LIMIT задан — тестовый прогон, в базу не пишем.")
        return
    save_fast(full_rows, price_updates, gone, len(existing), cat_updates, desc_updates)
    print("Готово!")


if __name__ == "__main__":
    main()
