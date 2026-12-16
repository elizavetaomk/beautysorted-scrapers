"""The Ayurveda Experience UK (theayurvedaexperience.co.uk, Shopify) —
Awin advertiser 32005, joined 2026-12-08 on BeautySorted's publisher 2737650.

Source: the storefront "Shop all" collection —
/collections/all-products/products.json (~160 items, 1 request). The global
/products.json is NOT used: it holds ~650 rows, most of them ad landing-page
copies of the same products, free gifts and hidden bundles.

Store quirks found while building this (2026-12-08):
- products.json also lists free-gift SKUs ("🎁 Blavana Face Cleanser
  (100% off)", price £0) and promo duplicates of real products marked with
  emoji ("Golden Years Face Serum ⏰" = flash-deal page, "… ✔️" = bundle
  page). Gifts and £0 items are dropped; emoji duplicates collapse onto the
  plain product (keyed by the emoji-stripped title), keeping the plain
  listing's price — the ⏰ deal page is not linked from the shop itself.
- "pack of 2/3" multipacks are skipped (same product, different quantity).
- Many products have an empty product_type or a wrong one ("TONE 'N' TAUT
  BODY CREAM" is typed "Neck Mask"), so the title is checked first and
  product_type only as a fallback.
- Brands live in `vendor` with spelling variants ("A Modernica Naturalis"
  vs "A. Modernica Naturalis") → normalised.
- The shop rate-limits hard (429 "local_rate_limited") → 5s between pages,
  long back-off on 429.

Env: DB_URL (BeautySorted Supabase). Without it this is a dry run.
"""

from datetime import datetime, timezone
from collections import Counter
import html as htmlmod
import os
import re
import sys
import time

import requests

DB_URL = os.environ.get("DB_URL", "")

STORE_URL = "https://theayurvedaexperience.co.uk"
SOURCE_STORE = "The Ayurveda Experience UK"
MARKET = "UK"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"}

BRAND_MAP = {
    "a modernica naturalis": "A. Modernica Naturalis",
    "a. modernica naturalis": "A. Modernica Naturalis",
    "the ayurveda experience uk": "The Ayurveda Experience",
    "the ayurveda experience": "The Ayurveda Experience",
    "iyura": "iYURA",
    "herbius": "Herbius",
    "ajara": "AJARA",
}

EMOJI_RE = re.compile(r"[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍]+")
GIFT_RE = re.compile(r"\(\s*100%\s*off\s*\)|\bfree\b.*\bgift\b|\bgift card\b|\be-?gift\b|\bsample\b|\be-?book\b|\bguide\b|\bpass\b|\btest\b", re.I)
SKIP_TYPES = {"singleton_gift", "gift", "ebook"}
SUPPLEMENT_RE = re.compile(r"\b(shilajit|ashwa ?resin|ashwagandha|capsules?|supplement)\b", re.I)
# Landing-page copies: "A modernica - Blavana Body Lotion", "Blavana Face Pommade G",
# "Golden Years Face Serum - Iyura", "… new"
LANDING_PREFIX_RE = re.compile(r"^(a\.? ?modernica|iyura|ajara|the ayurveda experience)\s*[-–|:]\s*", re.I)
LANDING_SUFFIX_RE = re.compile(r"\s*[-–]?\s*\b(g|new|a\.? ?modernica|iyura)\s*$", re.I)
PACK_RE = re.compile(r"\bpack of \d+\b|\b\d+\s*-?\s*pack\b|\bx\s?[23]\b|\bpo\d\b", re.I)

# Title rules first (most specific → least), product_type fallback below.
TITLE_RULES = [
    (re.compile(r"\b(layuna|massager|gua sha|roller|wand|comb)\b", re.I), "Tools & Devices", None),
    (re.compile(r"\b(pochette|set|kit|collection|duo|trio|bundle|vault|treasure box)\b", re.I), "Skincare", "Gift Sets"),
    (re.compile(r"\bhair\b|\bscalp\b|\bshampoo\b", re.I), "Haircare", None),
    (re.compile(r"\b(eye|eyes|periorbital|under-?eye|lash|brow)\b", re.I), "Skincare", "Eye Care"),
    (re.compile(r"\blip\b|\blips\b", re.I), "Skincare", "Lip Care"),
    (re.compile(r"\b(cleanser|cleansing|face wash|ubtan|face pack)\b", re.I), "Skincare", "Cleansers"),
    (re.compile(r"\b(scrub|exfoliat|polish|peel)\b", re.I), "Skincare", "Exfoliators"),
    (re.compile(r"\b(mask|masque)\b", re.I), "Skincare", "Face Masks"),
    (re.compile(r"\b(spf|sunscreen|sun shield)\b", re.I), "Skincare", "SPF"),
    (re.compile(r"\b(toner|mist|essence)\b", re.I), "Skincare", "Toners & Essences"),
    (re.compile(r"\bbody\b.*\b(oil|elixir)\b|\b(massage|abhyanga)\b.*\boil\b", re.I), "Bath & Body", "Body Oils"),
    (re.compile(r"\bbody\b.*\b(cream|lotion|butter|soother|balm)\b|\b(cream|lotion|butter)\b.*\bbody\b", re.I), "Bath & Body", "Body Moisturisers"),
    (re.compile(r"\bbody\b.*\b(wash|cleanser|soap)\b|\bsoap\b|\bbath\b", re.I), "Bath & Body", "Body Wash"),
    (re.compile(r"\bhand\b|\bfoot\b|\bfeet\b", re.I), "Bath & Body", "Hand & Foot Care"),
    (re.compile(r"\boil-free\b", re.I), "Skincare", "Moisturisers"),
    (re.compile(r"\bserum\b", re.I), "Skincare", "Serums"),
    (re.compile(r"\b(face oil|facial oil|kumkumadi|kesaradi|elixir|tailam|thailam|oil)\b", re.I), "Skincare", "Face Oils"),
    (re.compile(r"\b(cream|crème|creme|moisturi[sz]er|gel|lotion|butter|jelly|balm|emulsion)\b", re.I), "Skincare", "Moisturisers"),
]
TYPE_RULES = {
    "massage tool": ("Tools & Devices", None),
    "lip balm": ("Skincare", "Lip Care"),
    "toner": ("Skincare", "Toners & Essences"),
    "trail kit": ("Skincare", "Gift Sets"),
    "body oil": ("Bath & Body", "Body Oils"),
    "face oil": ("Skincare", "Face Oils"),
    "night-time face oil": ("Skincare", "Face Oils"),
    "face & body oil": ("Skincare", "Face Oils"),
    "face serum": ("Skincare", "Serums"),
    "serum": ("Skincare", "Serums"),
    "lotion & moisturizer": ("Skincare", "Moisturisers"),
    "face cream": ("Skincare", "Moisturisers"),
    "face care": ("Skincare", "Moisturisers"),
    "natural jelly": ("Skincare", "Moisturisers"),
    "skincare": ("Skincare", None),
    "beauty set": ("Skincare", "Gift Sets"),
    "hair oil": ("Haircare", "Treatments & Masks"),
    "neck mask": ("Skincare", "Face Masks"),
    "eye care": ("Skincare", "Eye Care"),
    "eye cream": ("Skincare", "Eye Care"),
    "body cleanser": ("Bath & Body", "Body Wash"),
    "body cream": ("Bath & Body", "Body Moisturisers"),
    "face scrub": ("Skincare", "Exfoliators"),
    "facial cleanser": ("Skincare", "Cleansers"),
}
HAIR_SUBS = [
    (re.compile(r"\bshampoo|cleanser|wash\b", re.I), "Shampoo"),
    (re.compile(r"\bconditioner\b", re.I), "Conditioner"),
]
SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(ml|g)\b", re.I)


def classify(title, ptype):
    for rx, cat, sub in TITLE_RULES:
        if rx.search(title):
            if cat == "Haircare":
                sub = next((s for r, s in HAIR_SUBS if r.search(title)), "Treatments & Masks")
            return cat, sub
    t = (ptype or "").strip().lower()
    if t in TYPE_RULES:
        return TYPE_RULES[t]
    return None


def resize_shopify_image(url):
    if not url:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}width=600&format=pjpg"


def clean_html(raw):
    if not raw:
        return ""
    text = raw

    def li_repl(m):
        inner = re.sub(r"<[^>]+>", " ", m.group(1))
        inner = re.sub(r"\s+", " ", inner).strip()
        return f"\n• {inner}" if inner else ""
    text = re.sub(r"<li[^>]*>(.*?)</li>", li_repl, text, flags=re.I | re.S)
    text = re.sub(r"<\s*br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p>|</h\d>|</div>", "\n\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = htmlmod.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    cleaned = []
    for i, ln in enumerate(lines):
        if ln == "" and cleaned and cleaned[-1].startswith("• "):
            nxt = next((x for x in lines[i + 1:] if x != ""), None)
            if nxt is not None and nxt.startswith("• "):
                continue
        cleaned.append(ln)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned)).strip()
    return text[:4000]


def get_all_products():
    products, page = [], 1
    while True:
        for attempt in range(6):
            r = requests.get(f"{STORE_URL}/collections/all-products/products.json?limit=250&page={page}", headers=HEADERS, timeout=30)
            if r.status_code == 429:
                wait = 60 * (attempt + 1)
                print(f"  429 rate limit, ждём {wait}с…")
                time.sleep(wait)
                continue
            r.raise_for_status()
            break
        else:
            raise SystemExit("Rate limit не снялся — выходим, базу не трогаем")
        batch = r.json().get("products", [])
        if not batch:
            break
        products.extend(batch)
        print(f"  Страница {page}: {len(batch)}")
        page += 1
        time.sleep(5)
    return products


def base_title(title):
    t = EMOJI_RE.sub("", htmlmod.unescape(title or "")).replace("\u231b", "").replace("\u23f0", "")
    t = re.sub(r"\s+", " ", t).strip(" -|")
    t = LANDING_PREFIX_RE.sub("", t)
    t = LANDING_SUFFIX_RE.sub("", t)
    return t.strip(" -|")


def process(p, stats):
    raw_title = p.get("title") or ""
    title = base_title(raw_title)
    if GIFT_RE.search(raw_title) or (p.get("product_type") or "").strip().lower() in SKIP_TYPES:
        stats["подарок / 100% off / e-book"] += 1
        return None
    if SUPPLEMENT_RE.search(raw_title):
        stats["БАД (шиладжит и т.п.)"] += 1
        return None
    if PACK_RE.search(title):
        stats["pack of N"] += 1
        return None
    variants = p.get("variants") or []
    avail = [v for v in variants if v.get("available")]
    pool = avail or variants
    priced = [v for v in pool if float(v.get("price") or 0) > 0]
    if not priced:
        stats["цена £0"] += 1
        return None
    v = min(priced, key=lambda x: float(x["price"]))
    price = float(v["price"])
    cmp = float(v.get("compare_at_price") or 0)
    price_original = f"£{cmp:.2f}" if cmp > price + 0.009 else None
    cls = classify(title, p.get("product_type"))
    if not cls:
        stats["не классифицирован"] += 1
        stats.setdefault("_examples", []).append(f"{title} [{p.get('product_type')}]")
        return None
    category, sub = cls
    vendor = (p.get("vendor") or "").strip()
    brand = BRAND_MAP.get(vendor.lower(), vendor) or "The Ayurveda Experience"
    images = [resize_shopify_image(i.get("src")) for i in (p.get("images") or []) if i.get("src")][:8]
    size = SIZE_RE.search(f"{title} {v.get('title') or ''}")
    return {
        "external_id": f"ayurveda-uk-{p['id']}",
        "_dedupe": title.lower(),
        "_emoji": raw_title.strip() != title,
        "name": title[:250],
        "brand": brand,
        "source_store": SOURCE_STORE,
        "subtitle": f"{size.group(1)}{size.group(2).lower()}" if size else None,
        "image_url": images[0] if images else None,
        "images": images,
        "image_hover_url": images[1] if len(images) > 1 else None,
        "product_url": f"{STORE_URL}/products/{p['handle']}",
        "category_url": STORE_URL,
        "last_seen_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "category": category,
        "subcategory": sub,
        "product_type": (p.get("product_type") or "").strip() or None,
        "discount_type": "sale" if price_original else "none",
        "price_current": f"£{price:.2f}",
        "price_original": price_original,
        "currency": "GBP",
        "market": MARKET,
        "availability": "in_stock" if avail else "out_of_stock",
        "in_stock": bool(avail),
        "description": clean_html(p.get("body_html")),
    }


UPSERT_SQL = """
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


def save(products):
    import psycopg2
    import psycopg2.extras
    rows = [p for p in products if p["in_stock"]]
    ids = [p["external_id"] for p in rows]
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM products WHERE source_store = %s", (SOURCE_STORE,))
    existing = cur.fetchone()[0]
    if existing > 20 and len(ids) < existing * 0.5:
        print(f"⚠️  Получили {len(ids)} при {existing} в базе — меньше половины, ничего не пишем.")
        sys.exit(1)
    # NOT IN (unnest) is hashed — "!= ALL(array)" compared every row with every
    # id (~100M comparisons for 11k ids) and hit the statement timeout.
    cur.execute("DELETE FROM products WHERE source_store = %s "
                "AND external_id NOT IN (SELECT unnest(%s::text[]))", (SOURCE_STORE, ids))
    print(f"Удалено устаревших: {cur.rowcount}")
    psycopg2.extras.execute_batch(cur, UPSERT_SQL, rows, page_size=200)
    conn.commit()
    conn.close()
    print(f"Сохранено/обновлено: {len(rows)}")


def main():
    print("=" * 50)
    print("THE AYURVEDA EXPERIENCE UK (Shopify)")
    print("=" * 50)
    raw = get_all_products()
    print(f"Всего в products.json: {len(raw)}")
    stats = Counter()
    items = [x for x in (process(p, stats) for p in raw) if x]
    # Collapse emoji promo duplicates onto the plain product.
    by_title = {}
    for it in sorted(items, key=lambda x: x["_emoji"]):  # plain titles first
        if it["_dedupe"] in by_title:
            stats["дубль (⏰/✔️ промо-страница)"] += 1
            continue
        by_title[it["_dedupe"]] = it
    products = list(by_title.values())
    for p in products:
        p.pop("_dedupe"), p.pop("_emoji")
    examples = stats.pop("_examples", [])
    print(f"Принято: {len(products)} (в наличии {sum(p['in_stock'] for p in products)})")
    for k, n in stats.most_common():
        print(f"  отброшено — {k}: {n}")
    for e in examples[:20]:
        print(f"    ? {e}")
    for (c, s), n in Counter((p["category"], p["subcategory"]) for p in products).most_common():
        print(f"  {c} / {s}: {n}")
    for p in products[:60]:
        print(f"  [{p['category']} / {p['subcategory']}] {p['brand']} | {p['name']} | "
              f"{p['price_current']} (было {p['price_original']}) {p['subtitle'] or ''}")
    if not DB_URL:
        print("DB_URL не задан — сухой прогон, в базу ничего не пишем.")
        return
    save(products)
    print("Готово!")


if __name__ == "__main__":
    main()
