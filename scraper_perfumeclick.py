"""Perfume Click (perfume-click.co.uk) — Awin advertiser 6561, BeautySorted
publisher 2737650. Source: the advertiser's Awin product feed (fid 12281,
~11.7k rows, GBP), NOT the shop's website — one download a night, no crawling.

Feed facts (checked 2026-12-09):
- currency GBP for every row; aw_deep_link already carries our publisher id.
- merchant_category is one of Fragrance / Skincare / Cosmetics / Haircare
  Products; product_type and description are empty.
- Fragrance gender is only in `keywords` ("… Him Mens", "… Her Womens",
  "… Him Mens Her Womens Unisex") — names rarely say it.
- rrp_price is set for ~65% of rows (used as price_original when > price).
- ean on ~99% of rows → products.barcode (exact cross-store matching).
- ~220 home-fragrance rows (candles, diffusers, room sprays) → Fragrance / Home Fragrance.

Classification reuses scraper_scentsational's rules (same categories).

Env: AWIN_FEED_KEY (Awin product-feed API key, GitHub secret), DB_URL.
Without DB_URL this is a dry run.
"""

from collections import Counter
from datetime import datetime, timezone
import csv
import gzip
import io
import os
import re
import sys

import requests

import scraper_scentsational as sc

DB_URL = os.environ.get("DB_URL", "")
FEED_KEY = os.environ.get("AWIN_FEED_KEY", "")
FEED_FILE = os.environ.get("FEED_FILE", "")  # local test: path to an already-downloaded .csv
FEED_ID = "12281"
SOURCE_STORE = "Perfume Click"
MARKET = "UK"
COLUMNS = ("aw_deep_link,product_name,aw_product_id,merchant_product_id,merchant_image_url,"
           "description,merchant_category,search_price,merchant_name,merchant_id,currency,"
           "store_price,merchant_deep_link,brand_name,product_type,rrp_price,product_price_old,"
           "in_stock,stock_status,large_image,alternate_image,ean,product_GTIN,keywords")

SKIP_RE = re.compile(r"\b(tester|sample|vial|gift card|gift voucher|gift wrap|carrier bag)\b", re.I)
STORE_CAT = {"Fragrance": "Fragrance", "Skincare": "Skincare", "Cosmetics": "Cosmetics",
             "Haircare Products": "Haircare"}


def load_feed():
    if FEED_FILE:
        text = open(FEED_FILE, encoding="utf-8", errors="replace").read()
    else:
        if not FEED_KEY:
            sys.exit("AWIN_FEED_KEY не задан")
        url = (f"https://productdata.awin.com/datafeed/download/apikey/{FEED_KEY}/language/en/"
               f"fid/{FEED_ID}/columns/{COLUMNS}/format/csv/delimiter/%7C/compression/gzip/adultcontent/1/")
        r = requests.get(url, timeout=300)
        r.raise_for_status()
        text = gzip.decompress(r.content).decode("utf-8", errors="replace")
    csv.field_size_limit(10 ** 9)
    return list(csv.DictReader(io.StringIO(text), delimiter="|"))


def gender(keywords):
    m = bool(re.search(r"\b(him|mens)\b", keywords, re.I))
    w = bool(re.search(r"\b(her|womens)\b", keywords, re.I))
    if re.search(r"\bunisex\b", keywords, re.I) or (m and w):
        return "Unisex Fragrance"
    return "Men's Fragrance" if m else "Women's Perfume" if w else None


def process(r, stats, today):
    name = sc.clean_text(r["product_name"])
    if r.get("currency") != "GBP":
        stats["не GBP"] += 1
        return None
    if r.get("in_stock") not in ("1", "yes", "true"):
        stats["нет в наличии"] += 1
        return None
    if SKIP_RE.search(name):
        stats["тестер / пробник"] += 1
        return None
    price = sc.money(r.get("search_price"))
    if not price:
        stats["нет цены"] += 1
        return None
    store_cat = STORE_CAT.get(r.get("merchant_category", ""), r.get("merchant_category", ""))
    cls = sc.classify_store(name, [store_cat], "")
    if not cls:
        stats["не косметика"] += 1
        return None
    category, subcategory, ptype = cls
    if category == "Fragrance" and subcategory is None:
        subcategory = gender(r.get("keywords", ""))
    rrp = sc.money(r.get("rrp_price")) or sc.money(r.get("product_price_old"))
    price_original = f"£{rrp:.2f}" if rrp and rrp > price + 0.009 else None
    # Feed's "large_image" is the 89x130 "_ml" thumb; the shop's own CDN has
    # the same photo at 376x550 as "_xxl_1" (checked on 40 random products,
    # all present — 2026-12-16).
    big = lambda u: re.sub(r"_ml\.jpg$", "_xxl_1.jpg", u) if u else u
    img = big(r.get("large_image") or r.get("merchant_image_url") or None)
    alt = big(r.get("alternate_image") or None)
    size = sc.SIZE_RE.search(name)
    ean = (r.get("ean") or r.get("product_GTIN") or "").strip()
    ean = ean if re.fullmatch(r"\d{8,14}", ean) and set(ean) != {"0"} else ""
    url = r.get("merchant_deep_link") or ""
    return {
        "external_id": f"perfumeclick-{r['merchant_product_id'] or r['aw_product_id']}",
        "name": name[:250],
        "brand": sc.clean_text(r.get("brand_name")) or None,
        "source_store": SOURCE_STORE,
        "subtitle": f"{size.group(1)}ml" if size else None,
        "image_url": img,
        "images": [i for i in (img, alt) if i],
        "image_hover_url": alt,
        "product_url": url,
        "category_url": "https://www.perfume-click.co.uk/",
        "last_seen_at": today,
        "category": category,
        "subcategory": subcategory,
        "product_type": ptype,
        "discount_type": "sale" if price_original else "none",
        "price_current": f"£{price:.2f}",
        "price_original": price_original,
        "currency": "GBP",
        "market": MARKET,
        "availability": "in_stock",
        "in_stock": True,
        "description": sc.clean_text(r.get("description"))[:4000],
        "barcode": ean,
    }


def save(rows):
    import psycopg2
    import psycopg2.extras
    ids = [p["external_id"] for p in rows]
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM products WHERE source_store = %s", (SOURCE_STORE,))
    existing = cur.fetchone()[0]
    # Mass-delete guard: a truncated/broken feed must never wipe the store.
    # ALLOW_SHRINK=1 (workflow_dispatch input, one run only) lets a store that
    # really did lose stock through — after checking it by hand.
    if existing > 200 and len(ids) < existing * 0.7 and not os.environ.get("ALLOW_SHRINK"):
        print(f"⚠️  В фиде {len(ids)} при {existing} в базе — подозрительно мало, ничего не пишем.")
        sys.exit(1)
    # NOT IN (unnest) is hashed — "!= ALL(array)" compared every row with every
    # id (~100M comparisons for 11k ids) and hit the statement timeout.
    cur.execute("DELETE FROM products WHERE source_store = %s "
                "AND external_id NOT IN (SELECT unnest(%s::text[]))", (SOURCE_STORE, ids))
    print(f"Удалено (нет в фиде): {cur.rowcount}")
    psycopg2.extras.execute_batch(cur, sc.UPSERT_SQL, rows, page_size=500)
    conn.commit()
    conn.close()
    print(f"Сохранено/обновлено: {len(rows)}")


def main():
    print("=" * 50)
    print("PERFUME CLICK (Awin feed 12281)")
    print("=" * 50)
    raw = load_feed()
    print(f"Строк в фиде: {len(raw)}")
    stats, today = Counter(), datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen, rows = set(), []
    for r in raw:
        p = process(r, stats, today)
        if not p:
            continue
        if p["external_id"] in seen:
            stats["дубль id"] += 1
            continue
        seen.add(p["external_id"])
        rows.append(p)
    print(f"Принято: {len(rows)}, со скидкой: {sum(1 for p in rows if p['price_original'])}, "
          f"со штрихкодом: {sum(1 for p in rows if p['barcode'])}")
    for k, n in stats.most_common():
        print(f"  отброшено — {k}: {n}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in rows).most_common():
        print(f"  {c} / {s}: {n}")
    if not DB_URL:
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return
    save(rows)
    print("Готово!")


if __name__ == "__main__":
    main()
