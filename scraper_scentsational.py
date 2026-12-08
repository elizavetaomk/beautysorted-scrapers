"""Scentsational (UK discount fragrance & beauty retailer, scentsational.com)
— Awin advertiser 22373, joined 2026-12-08 on BeautySorted's publisher
2737650. The programme has NO Awin product feed, so products come from the
store's own product sitemaps + each product page's schema.org JSON-LD.

Notes found while building this (2026-12-08):
- scentsational.co.uk is a parked domain for sale — the store is
  www.scentsational.com.
- The site localises the *currency label* by visitor country (JSON-LD said
  USD from a non-UK IP) but the numeric price is the same GBP base price in
  every currency. We still pin the session to GBP via /currency/GBP/<path>
  and refuse any page whose priceCurrency isn't GBP, so a future change to
  real conversion can never store "$" numbers as "£".
- robots.txt asks for Crawl-delay 2 → strictly sequential, 2s between
  requests (~75 min for ~2,200 products; workflow timeout set accordingly).
- Old price comes from the visible "RRP: £X" line, not the JSON-LD.

Env: DB_URL (BeautySorted Supabase). Without it this is a dry run.
LIMIT=N (optional) → only the first N products per sitemap, for testing.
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
    r.raise_for_status()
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

# ── classification ─────────────────────────────────────────────────────
SKIP_RE = re.compile(r"\b(sample|tester|vial|gift card|gift voucher|carrier bag|gift wrap|refill pump)\b", re.I)
SET_RE = re.compile(r"\b(gift set|giftset|set\b|coffret|collection\b|duo\b|trio\b|discovery)", re.I)
MIST_RE = re.compile(r"\b(body mist|hair mist|body spray|fragrance mist|scented mist)\b", re.I)
FRAGRANCE_RE = re.compile(
    r"\b(eau de parfum|eau de toilette|eau de cologne|edp|edt|parfum|perfume|cologne|extrait|"
    r"fragrance|aftershave|after shave|attar|elixir|perfumes|fragrances)\b", re.I)
MEN_RE = re.compile(r"\b(men|mens|men's|man|homme|for him|uomo|hombre|masculin)\b", re.I)
WOMEN_RE = re.compile(r"\b(women|womens|women's|woman|ladies|femme|for her|donna|mujer|feminin)\b", re.I)
UNISEX_RE = re.compile(r"\bunisex\b", re.I)

OTHER_CATS = [
    # (regex, category, subcategory)
    (re.compile(r"\b(shower gel|body wash|bath|soap)\b", re.I), "Bath & Body", "Body Wash"),
    (re.compile(r"\b(body lotion|body cream|body milk|body butter|deodorant|deo stick|antiperspirant)\b", re.I), "Bath & Body", "Body Moisturisers"),
    (re.compile(r"\b(hand cream|hand wash)\b", re.I), "Bath & Body", "Hand Care"),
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


def classify_store(name, store_cats, section):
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
    s = html.unescape(s or "")
    s = re.sub(r"<\s*br\s*/?>|</p>|</li>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "• ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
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
    }


def save_to_supabase(products):
    import psycopg2
    import psycopg2.extras
    in_stock_list = [p for p in products if p["in_stock"]]
    valid_ids = [p["external_id"] for p in in_stock_list]
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()

    cur.execute("SELECT count(*) FROM products WHERE source_store = %s", (SOURCE_STORE,))
    existing = cur.fetchone()[0]
    # Mass-delete guard: a broken/partial feed must not wipe the store.
    if existing > 50 and len(valid_ids) < existing * 0.5:
        print(f"⚠️  Фид дал {len(valid_ids)} при {existing} в базе — меньше половины, ничего не удаляем и не пишем.")
        conn.close()
        sys.exit(1)

    cur.execute(
        "DELETE FROM products WHERE source_store = %s AND external_id != ALL(%s)",
        (SOURCE_STORE, valid_ids),
    )
    print(f"Удалено устаревших: {cur.rowcount}")

    upsert = """
        INSERT INTO products (
            external_id, name, brand, source_store, subtitle,
            image_url, images, image_hover_url, product_url, category_url,
            last_seen_at, category, subcategory, product_type, discount_type,
            price_current, price_original, currency, market,
            availability, in_stock, description, updated_at
        ) VALUES (
            %(external_id)s, %(name)s, %(brand)s, %(source_store)s, %(subtitle)s,
            %(image_url)s, %(images)s, %(image_hover_url)s, %(product_url)s, %(category_url)s,
            %(last_seen_at)s, %(category)s, %(subcategory)s, %(product_type)s, %(discount_type)s,
            %(price_current)s, %(price_original)s, %(currency)s, %(market)s,
            %(availability)s, %(in_stock)s, %(description)s, NOW()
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
            updated_at      = NOW()
    """
    psycopg2.extras.execute_batch(cur, upsert, in_stock_list, page_size=200)
    conn.commit()
    print(f"Сохранено/обновлено: {len(in_stock_list)}")
    conn.close()


def main():
    print("=" * 50)
    print("SCENTSATIONAL (scentsational.com, UK)")
    print("=" * 50)
    t0 = time.time()
    polite_get(f"{BASE}/currency/GBP/")  # pin session currency
    urls = product_urls()
    print(f"Уникальных товаров в sitemap: {len(urls)}")
    stats, products = Counter(), []
    for i, (pid, url) in enumerate(urls.items(), 1):
        p = parse_product(pid, url, stats)
        if p:
            products.append(p)
        if i % 200 == 0:
            print(f"  … {i}/{len(urls)} ({int(time.time() - t0)}s)")
    print(f"Принято: {len(products)} (в наличии {sum(p['in_stock'] for p in products)}), "
          f"за {int(time.time() - t0)}s")
    for k, v in stats.most_common():
        print(f"  отброшено — {k}: {v}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in products).most_common():
        print(f"  {c} / {s}: {n}")
    for p in products[:40]:
        print(f"  [{p['category']} / {p['subcategory']} / {p['product_type']}] {p['brand']} | {p['name']} | "
              f"{p['price_current']} (RRP {p['price_original']}) {'' if p['in_stock'] else 'OOS'}")
    if not DB_URL:
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return
    if LIMIT:
        print("LIMIT задан — тестовый прогон, в базу не пишем (иначе удалится всё остальное).")
        return
    save_to_supabase(products)
    print("Готово!")


if __name__ == "__main__":
    main()
