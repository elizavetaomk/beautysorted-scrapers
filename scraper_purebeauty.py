"""Pure Beauty (pure-beauty.co.uk) — Awin advertiser 27882, BeautySorted
publisher 2737650. Source: the advertiser's Awin "Extended" product feed
(fid 110045, ~720 rows, GBP) — one download a night, no crawling.

Feed facts (checked 2026-12-09):
- Two feeds exist. "Default" (fid 67149) has ~245 extra rows, mostly
  Dermalogica/SkinCeuticals "packages" with no brand and no EAN; "Extended"
  has brand_name + ean + description on every row → we use Extended only.
- merchant_category is the shop's own menu label (Moisturisers, Cleansers,
  Brows, GHD Haircare Products, CND…), so classification is name-first via
  scraper_scentsational's rules, with the category text as a hint.
- Advanced Nutrition Programme supplements (capsules, powders) are skipped.

Env: AWIN_FEED_KEY, DB_URL (dry run without it). FEED_FILE = local csv for tests.
"""

from collections import Counter
from datetime import datetime, timezone
import os
import re
import sys

import scraper_scentsational as sc
import scraper_perfumeclick as pc

FEED_ID = "110045"
SOURCE_STORE = "Pure Beauty"
pc.FEED_ID = FEED_ID
pc.SOURCE_STORE = SOURCE_STORE

SKIP_RE = re.compile(r"\b(capsules?|supplement|powder \(\d|pods?\)|tablets?|nutrition programme|"
                     r"gift card|gift voucher|tester|sample|membership|toothbrush)\b|advanced nutrition", re.I)
SKIP_BRANDS = {"cnd", "orly", "voesh"}  # nail brands — not price-compared (user rule)
# Shop menu labels → our top category hint for classify_store().
CAT_HINT = [
    (re.compile(r"hair|ghd|olaplex|moroccanoil|color wow|curl wow|nine yards|refinery|shampoo|conditioner", re.I), "Haircare"),
    (re.compile(r"make ?up|brows?|lash|foundation", re.I), "Cosmetics"),
    (re.compile(r"body|bath|hand|tan", re.I), "Bath & Body"),
    (re.compile(r"fragrance|perfume", re.I), "Fragrance"),
]


def process(r, stats, today):
    name = sc.clean_text(r["product_name"])
    if r.get("currency") != "GBP":
        stats["не GBP"] += 1
        return None
    if r.get("in_stock") not in ("1", "yes", "true"):
        stats["нет в наличии"] += 1
        return None
    if SKIP_RE.search(name):
        stats["БАДы / тестеры / подарочные карты"] += 1
        return None
    price = sc.money(r.get("search_price"))
    if not price:
        stats["нет цены"] += 1
        return None
    if (r.get("brand_name") or "").strip().lower() in SKIP_BRANDS:
        stats["ногти (CND, Orly, Voesh)"] += 1
        return None
    mcat = f'{r.get("merchant_category", "")} {r.get("brand_name", "")}'
    hint = next((c for rx, c in CAT_HINT if rx.search(mcat)), "Skincare")
    cls = sc.classify_store(name, [hint], "")
    if not cls:
        stats["не подходит (ногти, мелочь, не косметика)"] += 1
        return None
    category, subcategory, ptype = cls
    rrp = sc.money(r.get("rrp_price")) or sc.money(r.get("product_price_old"))
    price_original = f"£{rrp:.2f}" if rrp and rrp > price + 0.009 else None
    img = r.get("large_image") or r.get("merchant_image_url") or None
    alt = r.get("alternate_image") or None
    size = re.search(r"(\d+(?:\.\d+)?)\s?(ml|g)\b", name, re.I)
    ean = (r.get("ean") or r.get("product_GTIN") or "").strip()
    ean = ean if re.fullmatch(r"\d{8,14}", ean) and set(ean) != {"0"} else ""
    return {
        "external_id": f"purebeauty-{r['merchant_product_id'] or r['aw_product_id']}",
        "name": name[:250],
        "brand": sc.clean_text(r.get("brand_name")) or None,
        "source_store": SOURCE_STORE,
        "subtitle": f"{size.group(1)}{size.group(2).lower()}" if size else None,
        "image_url": img,
        "images": [i for i in (img, alt) if i],
        "image_hover_url": alt,
        "product_url": r.get("merchant_deep_link") or "",
        "category_url": "https://www.pure-beauty.co.uk/",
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


def main():
    print("=" * 50)
    print(f"PURE BEAUTY (Awin feed {FEED_ID})")
    print("=" * 50)
    raw = pc.load_feed()
    print(f"Строк в фиде: {len(raw)}")
    stats, today = Counter(), datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen, rows = set(), []
    for r in raw:
        p = process(r, stats, today)
        if not p or p["external_id"] in seen:
            continue
        seen.add(p["external_id"])
        rows.append(p)
    print(f"Принято: {len(rows)}, со скидкой: {sum(1 for p in rows if p['price_original'])}, "
          f"со штрихкодом: {sum(1 for p in rows if p['barcode'])}")
    for k, n in stats.most_common():
        print(f"  отброшено — {k}: {n}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in rows).most_common():
        print(f"  {c} / {s}: {n}")
    if not os.environ.get("DB_URL"):
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return
    pc.save(rows)
    print("Готово!")


if __name__ == "__main__":
    main()
