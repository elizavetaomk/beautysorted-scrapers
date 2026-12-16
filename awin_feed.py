"""Shared importer for stores that come from an Awin product feed.

A store script only says which feed, how to name the rows and how to read the
shop's own category text; download, filtering, classification (the shared
rules in scraper_scentsational), row building and the guarded save live here.

    import awin_feed
    awin_feed.run(store="X", prefix="x", feed_id="123", site="https://x.co.uk/",
                  store_cats=lambda r: [r["merchant_category"]])

store_cats(row) → list of category strings passed to classify_store() as the
hint, or None to drop the row.

Env: AWIN_FEED_KEY, DB_URL (dry run without it), FEED_FILE (local csv test).
"""

from collections import Counter
from datetime import datetime, timezone
import os
import re

import scraper_scentsational as sc
import scraper_perfumeclick as pc

BASE_SKIP_RE = re.compile(r"\b(tester|sample|vial|gift card|gift voucher|gift wrap|carrier bag|"
                          r"capsules?|supplement|tablets?|membership|toothbrush)\b", re.I)


def gender_from_text(t):
    """Fragrance gender from the feed's description ('… for women', 'pour homme')."""
    if re.search(r"\bunisex\b|for (men and women|women and men|him and her|her and him)", t, re.I):
        return "Unisex Fragrance"
    m = re.search(r"\b(for men|for him|men's|masculine|pour homme|homme)\b", t, re.I)
    w = re.search(r"\b(for women|for her|women's|feminine|pour femme|femme)\b", t, re.I)
    if m and not w:
        return "Men's Fragrance"
    if w and not m:
        return "Women's Perfume"
    return None


def build_row(r, store, prefix, site, cats, today, stats, skip_re=None):
    name = sc.clean_text(r["product_name"])
    if r.get("currency") != "GBP":
        stats["не GBP"] += 1
        return None
    if r.get("in_stock") not in ("1", "yes", "true"):
        stats["нет в наличии"] += 1
        return None
    if BASE_SKIP_RE.search(name) or (skip_re and skip_re.search(name)):
        stats["тестеры / БАДы / не косметика"] += 1
        return None
    price = sc.money(r.get("search_price"))
    if not price:
        stats["нет цены"] += 1
        return None
    cls = sc.classify_store(name, cats, "")
    if not cls and not sc.is_unwanted(name):
        g = sc.guess_by_name(name)
        cls = (g[0], g[1], None) if g else None
    if not cls:
        stats["не подходит (ногти, мелочь, не косметика)"] += 1
        return None
    category, subcategory, ptype = cls
    if category == "Fragrance" and subcategory is None:
        subcategory = gender_from_text(f"{r.get('description', '')} {r.get('keywords', '')}")
    rrp = sc.money(r.get("rrp_price")) or sc.money(r.get("product_price_old"))
    price_original = f"£{rrp:.2f}" if rrp and rrp > price + 0.009 else None
    img = r.get("large_image") or r.get("merchant_image_url") or None
    alt = r.get("alternate_image") or None
    size = re.search(r"(\d+(?:\.\d+)?)\s?(ml|g)\b", name, re.I)
    ean = (r.get("ean") or r.get("product_GTIN") or "").strip()
    ean = ean if re.fullmatch(r"\d{8,14}", ean) and set(ean) != {"0"} else ""
    return {
        "external_id": f"{prefix}-{r['merchant_product_id'] or r['aw_product_id']}",
        "name": name[:250],
        "brand": sc.clean_text(r.get("brand_name")) or None,
        "source_store": store,
        "subtitle": f"{size.group(1)}{size.group(2).lower()}" if size else None,
        "image_url": img,
        "images": [i for i in (img, alt) if i],
        "image_hover_url": alt,
        # Plain shop URL: the site wraps it in an Awin link only for stores
        # listed in awin-merchants.js (i.e. programmes we've joined).
        "product_url": r.get("merchant_deep_link") or "",
        "category_url": site,
        "last_seen_at": today,
        "category": category,
        "subcategory": subcategory,
        "product_type": ptype,
        "discount_type": "sale" if price_original else "none",
        "price_current": f"£{price:.2f}",
        "price_original": price_original,
        "currency": "GBP",
        "market": "UK",
        "availability": "in_stock",
        "in_stock": True,
        "description": sc.clean_text(r.get("description"))[:4000],
        "barcode": ean,
    }


def run(store, prefix, feed_id, site, store_cats, skip_re=None, row_fix=None):
    print("=" * 50)
    print(f"{store.upper()} (Awin feed {feed_id})")
    print("=" * 50)
    pc.FEED_ID, pc.SOURCE_STORE = feed_id, store
    raw = pc.load_feed()
    print(f"Строк в фиде: {len(raw)}")
    stats, today = Counter(), datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen, rows = set(), []
    for r in raw:
        # row_fix(r) may correct a feed row in place (e.g. live prices) or
        # return False to drop it.
        if row_fix and row_fix(r, stats) is False:
            continue
        cats = store_cats(r)
        if cats is None:
            stats["не косметика (категория магазина)"] += 1
            continue
        p = build_row(r, store, prefix, site, cats, today, stats, skip_re)
        if not p or p["external_id"] in seen:
            continue
        seen.add(p["external_id"])
        rows.append(p)
    print(f"Принято: {len(rows)}, со скидкой: {sum(1 for p in rows if p['price_original'])}, "
          f"со штрихкодом: {sum(1 for p in rows if p['barcode'])}, "
          f"без подкатегории: {sum(1 for p in rows if not p['subcategory'])}")
    for k, n in stats.most_common():
        print(f"  отброшено — {k}: {n}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in rows).most_common():
        print(f"  {c} / {s}: {n}")
    if not os.environ.get("DB_URL"):
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return rows
    pc.save(rows)
    print("Готово!")
    return rows
