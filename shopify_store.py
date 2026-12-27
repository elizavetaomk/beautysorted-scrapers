"""Shared importer for Shopify shops (public /products.json), for stores we
don't have an Awin feed for yet (programme not joined → plain links).

Each Shopify *variant* becomes one product row (sizes/shades are different
offers: 50ml ≠ 100ml). Rows are mapped to the Awin-feed row shape and pushed
through awin_feed.build_row(), so classification, junk filters and the guarded
save are the same for every store.

Polite: one page (250 products) per DELAY seconds, long back-off on HTTP 429.
Shopify rate-limits per IP across the whole platform, so this runs from
GitHub Actions, one store per job.

    import shopify_store
    shopify_store.run(store="Escentual", prefix="escentual", base="https://www.escentual.com")

Env: DB_URL (dry run without it), MAX_PAGES (test limit).
"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import os
import re
import sys
import time

import requests

import awin_feed
import scraper_perfumeclick as pc

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36", "Accept": "application/json"}
DELAY = float(os.environ.get("DELAY", "6"))
MAX_PAGES = int(os.environ.get("MAX_PAGES", "400"))
SKIP_VENDOR_RE = re.compile(r"free gift|gift card|sample", re.I)
SKIP_TITLE_RE = re.compile(r"\b(free gift|gift card|e-?gift|mystery|sample|samples|tester|sachet)\b", re.I)
# Pharmacy / general-store lines that aren't beauty (LloydsPharmacy etc.).
NON_BEAUTY_RE = re.compile(r"\b(toothbrush|tooth ?paste|brush heads?|oral-b|denture|mouthwash|floss|condoms?|"
                           r"lubricant|pregnancy|ovulation|test kit|multivitamins?|vitamins|supplements?|tablets|capsules|"
                           r"gummies|plasters?|thermometer|incontinence|nappies|baby (?:wipes|food|milk)|razor blades?|"
                           r"blood pressure|hearing|contact lens|first aid|painkiller|paracetamol|ibuprofen|"
                           r"creatine|protein powder|snack|weight management|digestive health|nicotine|essential aids|"
                           r"formula milk|breast pump|tincture|insect repellent|repellent|mosquito|pain relief|anhydrol)\b", re.I)


def fetch_all(base):
    products, page = [], 1
    while page <= MAX_PAGES:
        url = f"{base}/products.json?limit=250&page={page}"
        for attempt in range(6):
            r = requests.get(url, headers=UA, timeout=60)
            if r.status_code == 429:
                wait = 60 * (attempt + 1)
                print(f"  429 на странице {page}, ждём {wait}s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            break
        else:
            sys.exit(f"Слишком много 429 подряд на странице {page} — прерываем, в базу не пишем.")
        batch = r.json().get("products", [])
        if not batch:
            break
        products += batch
        if page % 10 == 0:
            print(f"  … страница {page}, товаров {len(products)}")
        page += 1
        time.sleep(DELAY)
    return products


WOMEN_TAG_RE = re.compile(r"^(?:gender[:_ -]*)?(?:women|womens|women's|female|ladies|her|for her|femme)$", re.I)
MEN_TAG_RE = re.compile(r"^(?:gender[:_ -]*)?(?:men|mens|men's|male|him|for him|homme)$", re.I)
UNISEX_TAG_RE = re.compile(r"^(?:gender[:_ -]*)?unisex$", re.I)


def tag_gender(p):
    """Shopify shops keep fragrance gender in tags ('Women', 'Gender_Male'),
    not in the description — turn it into a phrase gender_from_text() reads."""
    tags = p.get("tags") or []
    if isinstance(tags, str):
        tags = tags.split(",")
    tags = [t.strip() for t in tags]
    if any(UNISEX_TAG_RE.match(t) for t in tags):
        return " unisex"
    w = any(WOMEN_TAG_RE.match(t) for t in tags)
    m = any(MEN_TAG_RE.match(t) for t in tags) or re.search(r"aftershave", p.get("product_type") or "", re.I)
    if w and m:
        return " unisex"
    return " for women" if w else " for men" if m else ""


def to_rows(p, base):
    """Shopify product → Awin-feed-shaped dicts, one per available variant."""
    vendor = (p.get("vendor") or "").strip()
    title = re.sub(r"\s+", " ", p.get("title") or "").strip()
    if SKIP_VENDOR_RE.search(vendor) or SKIP_TITLE_RE.search(title):
        DROPPED["подарки / пробники / подарочные карты"].append(title)
        return []
    if NON_BEAUTY_RE.search(f"{title} {p.get('product_type') or ''}"):
        DROPPED["не косметика (аптека и пр.)"].append(title)
        return []
    imgs = [i.get("src") for i in p.get("images") or [] if i.get("src")]
    img_by_id = {i.get("id"): i.get("src") for i in p.get("images") or []}
    variants = p.get("variants") or []
    gender_hint = tag_gender(p)
    out = []
    for v in variants:
        if not v.get("available", True):
            continue
        # Never store another market's prices as £ (GitHub runners are in the US).
        if v.get("price_currency") and v["price_currency"] != "GBP":
            DROPPED["цена не в GBP"].append(title)
            continue
        vt = (v.get("title") or "").strip()
        name = title
        if vt and vt.lower() not in ("default title", "default") and vt.lower() not in title.lower():
            name = f"{title} {vt}"
        vimg = img_by_id.get(v.get("image_id")) or (imgs[0] if imgs else None)
        out.append({
            "product_name": name,
            "currency": "GBP",
            "in_stock": "1",
            "search_price": v.get("price"),
            "rrp_price": v.get("compare_at_price") or "",
            "product_price_old": "",
            "large_image": vimg or "",
            "merchant_image_url": vimg or "",
            "alternate_image": next((i for i in imgs if i != vimg), "") if len(imgs) > 1 else "",
            "merchant_deep_link": f"{base}/products/{p.get('handle')}" + (f"?variant={v['id']}" if len(variants) > 1 else ""),
            "brand_name": vendor,
            "description": p.get("body_html") or "",
            "keywords": (" ".join(p.get("tags") or []) if isinstance(p.get("tags"), list) else (p.get("tags") or ""))
                        + gender_hint,
            "ean": v.get("barcode") or "",
            "merchant_product_id": str(v["id"]),
            "aw_product_id": str(v["id"]),
            "_product_type": p.get("product_type") or "",
        })
    return out


DROPPED = defaultdict(list)

# Some shops leave Shopify's "vendor" set to their own name for part of the
# range (The Beauty Store: ~210 rows, 2026-12-27) — those rows then showed
# up under brand "The Beauty Store" and never matched other stores. Infer
# the real brand as the longest known brand the title starts with: brands
# seen elsewhere in the same feed, plus a few dupe/niche houses that only
# ever appear under the shop's own name.
EXTRA_BRANDS = [
    "Cavalier", "Rayhaan", "Khadlaj", "Auraa Desire", "Montana", "Giardini Di Toscana",
    "Serge Lutens", "Nicole Miller", "Van Gils", "Sergio Tacchini", "Aquolina", "Nylaa",
    "Atralia", "Mercedes Benz", "Christian Siriano", "Ellen Tracy", "Rachel Couture",
]
_norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def infer_brand(title, known):
    t = _norm(title) + " "
    best = None
    for nv, v in known.items():
        if nv and t.startswith(nv + " ") and (best is None or len(nv) > len(_norm(best))):
            best = v
    return best


def run(store, prefix, base, skip_re=None, brand_fix=None, default_cats=None, only_cats=None):
    print("=" * 50)
    print(f"{store.upper()} (Shopify {base})")
    print("=" * 50)
    raw = fetch_all(base)
    print(f"Товаров в products.json: {len(raw)}")
    store_n = _norm(store)
    known = {_norm(b): b for b in EXTRA_BRANDS}
    for p in raw:
        v = (p.get("vendor") or "").strip()
        if v and _norm(v) != store_n:
            known.setdefault(_norm(v), v)
    fixed_brand = 0
    stats, today = Counter(), datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen, rows = set(), []
    for p in raw:
        variants = to_rows(p, base)
        if not variants:
            stats["подарки / подарочные карты / наборы-сюрпризы"] += 1
        for r in variants:
            if _norm(r["brand_name"]) in ("", store_n):
                guess = infer_brand(r["product_name"], known)
                if guess:
                    r["brand_name"] = guess
                    fixed_brand += 1
            if brand_fix:
                r["brand_name"] = brand_fix(r["brand_name"], r["product_name"])
            pt = r.pop("_product_type", "")
            cats = ([pt] if pt else []) + list(default_cats or [])
            row = awin_feed.build_row(r, store, prefix, base + "/", cats, today, stats, skip_re)
            if not row:
                DROPPED["правила (ногти, мелочь, не косметика)"].append(r["product_name"])
            if row and only_cats and (row["category"] not in only_cats or not row["subcategory"]):
                DROPPED[f"вне категорий {sorted(only_cats)}"].append(r["product_name"])
                stats[f"вне категорий {sorted(only_cats)}"] += 1
                continue
            if not row or row["external_id"] in seen:
                continue
            seen.add(row["external_id"])
            rows.append(row)
    if fixed_brand:
        print(f"Бренд восстановлен из названия (vendor = название магазина): {fixed_brand}")
    print(f"Принято: {len(rows)}, со скидкой: {sum(1 for p in rows if p['price_original'])}, "
          f"без подкатегории: {sum(1 for p in rows if not p['subcategory'])}")
    for k, n in stats.most_common():
        print(f"  отброшено — {k}: {n}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in rows).most_common(25):
        print(f"  {c} / {s}: {n}")
    if os.environ.get("MAX_PAGES"):   # diagnostics in dry runs
        print("  типы товаров магазина:", Counter(p.get("product_type") for p in raw).most_common(25))
        for k, v in DROPPED.items():
            print(f"  примеры «{k}»: {v[:12]}")
        print("  без подкатегории:", [p["name"][:60] for p in rows if not p["subcategory"]][:15])
        nos = {p["name"] for p in rows if not p["subcategory"]}
        print("  теги у товаров без подкатегории:", [(x["title"][:40], (x.get("tags") or [])[:12]) for x in raw if x.get("title") in nos][:6])
    for p in rows[:8]:
        print(f"  [{p['category']} / {p['subcategory']}] {p['brand']} | {p['name'][:70]} | {p['price_current']} "
              f"(RRP {p['price_original']})")
    if not os.environ.get("DB_URL") or os.environ.get("MAX_PAGES"):
        print("Сухой прогон (нет DB_URL или задан MAX_PAGES) — в базу ничего не пишем.")
        return rows
    pc.SOURCE_STORE = store
    pc.save(rows)
    print("Готово!")
    return rows
