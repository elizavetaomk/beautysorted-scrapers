"""UK beauty shops read from their public Shopify products.json (no Awin
feed access yet — programmes applied for / not joined → plain shop links).
Usage: python scraper_shopify_shops.py <key>   (see STORES)

Checked 2026-12-09 from GitHub Actions: all return GBP prices on page 1,
none exposes barcodes → cross-store matching is by brand+name+size.
When a programme approves us, switch that store to its Awin feed
(awin_feed.py) and add it to site/awin-merchants.js.
"""
import sys

import shopify_store

STORES = {
    # key: (source_store, external_id prefix, base URL, Awin advertiser id, default category hint)
    "escentual":      ("Escentual",          "escentual",  "https://www.escentual.com",     2991, None),
    "allbeauty":      ("allbeauty",          "allbeauty",  "https://www.allbeauty.com",     911, None),
    "hairbeautyshop": ("Hair Beauty Shop",   "hairbeauty", "https://hairbeautyshop.co.uk",  132142, None),
    "ltlshop":        ("The LTL Shop",       "ltl",        "https://theltlshop.com",        59025, "Haircare"),
    "skincupid":      ("Skin Cupid",         "skincupid",  "https://www.skincupid.co.uk",   131331, None),
    "lloyds":         ("LloydsPharmacy",     "lloyds",     "https://lloydspharmacy.com",    119417, None),
    "beautystore":    ("The Beauty Store",   "beautystore","https://www.thebeautystore.com",116255, None),
}

if __name__ == "__main__":
    key = sys.argv[1]
    store, prefix, base, _awin, hint = STORES[key]
    shopify_store.run(store=store, prefix=prefix, base=base, default_cats=[hint] if hint else None)
