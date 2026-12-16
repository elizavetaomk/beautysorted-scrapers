"""MyBeauty.Boutique (mybeauty.boutique) — Awin advertiser 106925, feed 98142
(~8.9k rows, GBP). NOT joined yet (2026-12-09): products are listed with plain
shop links; add the store to site/awin-merchants.js once the programme
approves us.

Feed facts (checked 2026-12-09): no EAN; 608 of its 844 brands are already in
our catalogue (Revlon, MAC, Estée Lauder, Clinique, Tom Ford, Armaf…).
merchant_category is a Google taxonomy path, almost always just
"Health & Beauty > Personal Care" → classification is name-based; only the
last path segment is passed as a hint.
"""

import os
import re

import awin_feed
import shopify_store

SKIP_RE = re.compile(r"\b(luggage|toiletry bag|wash bag)\b", re.I)


def store_cats(r):
    last = (r.get("merchant_category") or "").split(">")[-1].strip()
    if re.search(r"luggage|bags?$", r.get("merchant_category") or "", re.I):
        return None
    return [] if last.lower() in ("personal care", "health & beauty", "") else [last]


# Live prices (2026-12-16): the Awin feed's search_price is the shop's
# compare-at / RRP for discounted items, not what the shop charges — 35 of 44
# sampled products were overstated (Mancera Kumkat Wood: feed £163.99, shop
# £86.99). The feed still drives the product list, names and classification;
# price, RRP and availability come from the shop's public products.json
# (same Shopify variant ids, ~36 pages, ~4 min).
def live_prices():
    try:
        products = shopify_store.fetch_all("https://mybeauty.boutique")
    except BaseException as e:   # fetch_all sys.exit()s on repeated 429
        print(f"⚠️  products.json не загрузился ({e}) — цены из фида")
        return None
    live = {}
    for p in products:
        for v in p.get("variants") or []:
            if v.get("price_currency") and v["price_currency"] != "GBP":
                continue
            live[str(v["id"])] = (v.get("price"), v.get("compare_at_price") or "", v.get("available", True))
    print(f"Живые цены: {len(live)} вариантов")
    return live


def make_row_fix(live):
    def fix(r, stats):
        vid = (r.get("merchant_product_id") or "").rsplit("_", 1)[-1]
        v = live.get(vid)
        if not v:
            stats["нет на сайте магазина (products.json)"] += 1
            return False
        price, compare_at, available = v
        if not available:
            stats["нет в наличии на сайте"] += 1
            return False
        if r.get("search_price") and abs(float(r["search_price"]) - float(price)) > 0.009:
            stats["(цена исправлена по сайту)"] += 1
        r["search_price"], r["rrp_price"], r["product_price_old"] = price, compare_at, ""
    return fix


if __name__ == "__main__":
    live = None if os.environ.get("NO_LIVE_PRICES") else live_prices()
    awin_feed.run(store="MyBeauty.Boutique", prefix="mybeauty", feed_id="98142",
                  site="https://mybeauty.boutique/", store_cats=store_cats, skip_re=SKIP_RE,
                  row_fix=make_row_fix(live) if live else None)
