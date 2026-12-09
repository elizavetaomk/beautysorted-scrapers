"""Opulensi Perfumes (opulensi.com) — Awin advertiser 123248, feed 112686
(~660 rows, GBP, EAN on every row). Arabic perfume houses (Lattafa, Ard Al
Zaafaran, Maison Alhambra, Rasasi, Afnan, Armaf…) — direct price comparison
with Scentsational / Perfume Click. NOT joined yet (2026-12-09): plain shop
links until the programme approves us.

merchant_category is a short product type (Perfume, Gift Set, Deodorant…);
the shop also sells jackets, wallets, backpacks, air fresheners → dropped.
"""

import re

import awin_feed

KEEP = {"perfume": ["Fragrance"], "gift set": ["Gift Sets"],
        "deodorant & anti-perspirant": [], "body spray": ["Fragrance"],
        "perfume oil": ["Fragrance"], "attar": ["Fragrance"]}


def store_cats(r):
    cat = (r.get("merchant_category") or "").strip().lower()
    if cat in KEEP:
        return KEEP[cat]
    return None  # jackets, wallets, bags, air fresheners, incense…


if __name__ == "__main__":
    awin_feed.run(store="Opulensi Perfumes", prefix="opulensi", feed_id="112686",
                  site="https://www.opulensi.com/", store_cats=store_cats)
