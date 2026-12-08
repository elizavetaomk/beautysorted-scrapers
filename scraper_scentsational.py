"""Scentsational (UK fragrance retailer) — imported from its Awin product
datafeed (advertiser 22373, joined 2026-12-08 on BeautySorted's publisher
2737650).

The feed ID is looked up at run time from Awin's datafeed list for this
publisher (by advertiser id), so a re-issued feed doesn't silently break
the import.

Env:
  AWIN_API_KEY  — BeautySorted publisher's datafeed download key (GitHub secret)
  DB_URL        — BeautySorted Supabase Postgres URL (GitHub secret)
Without DB_URL this is a dry run (prints, writes nothing).
Without AWIN_API_KEY it does nothing and leaves DB rows untouched.
"""

from datetime import datetime, timezone
import csv
import gzip
import html
import io
import os
import re
import sys
from collections import Counter

import requests

DB_URL = os.environ.get("DB_URL", "")
AWIN_API_KEY = os.environ.get("AWIN_API_KEY", "")
ADVERTISER_ID = "22373"

SOURCE_STORE = "Scentsational"
MARKET = "UK"
STORE_URL = "https://scentsational.co.uk"

FEED_COLUMNS = (
    "aw_deep_link,product_name,aw_product_id,merchant_product_id,merchant_image_url,"
    "description,merchant_category,search_price,merchant_name,merchant_id,"
    "category_name,currency,merchant_deep_link,brand_name,product_short_description,"
    "keywords,product_type,merchant_product_category_path,rrp_price,product_price_old,"
    "in_stock,large_image,alternate_image,alternate_image_two,alternate_image_three,"
    "colour,ean"
)


def http_get(url, timeout=120):
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return r


def find_feed_id():
    """Awin's per-publisher feed list → feed id for ADVERTISER_ID."""
    r = http_get(f"https://productdata.awin.com/datafeed/list/apikey/{AWIN_API_KEY}", 60)
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    feeds = [x for x in rows if (x.get("Advertiser ID") or "").strip() == ADVERTISER_ID]
    if not feeds:
        print(f"В списке фидов нет рекламодателя {ADVERTISER_ID} — пропускаем.")
        return None
    feeds.sort(key=lambda x: int((x.get("No of products") or "0").replace(",", "") or 0), reverse=True)
    f = feeds[0]
    print(f"Фид: {f.get('Feed ID')} «{f.get('Feed Name')}», {f.get('No of products')} товаров, "
          f"статус {f.get('Membership Status')}")
    return (f.get("Feed ID") or "").strip() or None


def fetch_feed(fid):
    url = (
        f"https://productdata.awin.com/datafeed/download/apikey/{AWIN_API_KEY}/"
        f"language/en/fid/{fid}/rid/0/hasEnhancedFeeds/0/columns/{FEED_COLUMNS}/"
        f"format/csv/delimiter/%7C/compression/gzip/adultcontent/1/"
    )
    text = gzip.decompress(http_get(url).content).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text), delimiter="|"))


# ── classification ─────────────────────────────────────────────────────
SKIP_RE = re.compile(r"\b(sample|tester|vial|gift card|gift voucher|carrier bag|gift wrap|refill pump)\b", re.I)
SET_RE = re.compile(r"\b(gift set|giftset|set\b|coffret|collection\b|duo\b|trio\b|discovery)", re.I)
MIST_RE = re.compile(r"\b(body mist|hair mist|body spray|fragrance mist|scented mist)\b", re.I)
FRAGRANCE_RE = re.compile(
    r"\b(eau de parfum|eau de toilette|eau de cologne|edp|edt|parfum|perfume|cologne|extrait|"
    r"fragrance|aftershave|after shave|attar|elixir)\b", re.I)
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
    (re.compile(r"\b(spf|sunscreen|sun cream)\b", re.I), "Skincare", "SPF"),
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


def process_row(row, stats):
    name = clean_text(row.get("product_name")).strip()
    if not name:
        stats["no name"] += 1
        return None
    if SKIP_RE.search(name):
        stats["skip: sample/tester/etc"] += 1
        return None
    price = money(row.get("search_price"))
    if not price:
        stats["no price"] += 1
        return None
    if (row.get("currency") or "GBP").upper() != "GBP":
        stats["not GBP"] += 1
        return None
    cat_text = " ".join(row.get(k) or "" for k in
                        ("merchant_category", "category_name", "merchant_product_category_path", "product_type"))
    cls = classify(name, cat_text)
    if not cls:
        stats["unclassified"] += 1
        stats.setdefault("_unclassified_examples", []).append(name)
        return None
    category, subcategory, ptype = cls

    old = max(filter(None, [money(row.get("rrp_price")), money(row.get("product_price_old"))]), default=None)
    price_original = f"£{old:.2f}" if old and old > price + 0.009 else None

    images = [u for u in (row.get(k) for k in
              ("large_image", "merchant_image_url", "alternate_image", "alternate_image_two", "alternate_image_three"))
              if u and u.startswith("http")]
    images = list(dict.fromkeys(images))[:8]

    pid = (row.get("merchant_product_id") or row.get("aw_product_id") or "").strip()
    if not pid:
        stats["no id"] += 1
        return None
    in_stock = (row.get("in_stock") or "1").strip().lower() in ("1", "true", "yes", "y")
    size = SIZE_RE.search(name)
    brand = clean_text(row.get("brand_name")) or None
    desc = clean_text(row.get("description") or row.get("product_short_description"))

    return {
        "external_id": f"scentsational-{pid}",
        "name": name[:250],
        "brand": brand,
        "source_store": SOURCE_STORE,
        "subtitle": f"{size.group(1)}ml" if size else None,
        "image_url": images[0] if images else None,
        "images": images,
        "image_hover_url": images[1] if len(images) > 1 else None,
        "product_url": (row.get("merchant_deep_link") or "").strip() or STORE_URL,
        "category_url": STORE_URL,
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
    print("SCENTSATIONAL (Awin feed, UK)")
    print("=" * 50)
    if not AWIN_API_KEY:
        print("AWIN_API_KEY не задан — пропускаем.")
        return
    fid = find_feed_id()
    if not fid:
        return
    rows = fetch_feed(fid)
    print(f"Строк в фиде: {len(rows)}")
    stats = Counter()
    products, seen = [], set()
    for r in rows:
        p = process_row(r, stats)
        if p and p["external_id"] not in seen:
            seen.add(p["external_id"])
            products.append(p)
    examples = stats.pop("_unclassified_examples", [])
    print(f"Принято: {len(products)} (в наличии {sum(p['in_stock'] for p in products)})")
    for k, v in stats.most_common():
        print(f"  отброшено — {k}: {v}")
    for n in examples[:15]:
        print(f"    ? {n}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in products).most_common():
        print(f"  {c} / {s}: {n}")
    for p in products[:10]:
        print(f"  {p['brand']} | {p['name']} | {p['price_current']} (было {p['price_original']}) | {p['product_type']} {p['subtitle']}")
    if not DB_URL:
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return
    save_to_supabase(products)
    print("Готово!")


if __name__ == "__main__":
    main()
