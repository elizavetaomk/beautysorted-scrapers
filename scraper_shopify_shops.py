"""UK beauty shops read from their public Shopify products.json (no Awin
feed access yet — programmes applied for / not joined → plain shop links).
Usage: python scraper_shopify_shops.py <key>   (see STORES)

Checked 2026-12-09 from GitHub Actions: all return GBP prices on page 1,
none exposes barcodes → cross-store matching is by brand+name+size.
When a programme approves us, switch that store to its Awin feed
(awin_feed.py) and add it to site/awin-merchants.js.
"""
import re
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
    # Trade salon supplier (~13.5k products: furniture, wax, gel polish, pro
    # colour). Only its haircare overlaps our catalogue → keep rows that classify
# as Haircare WITH a subcategory on their own (no category hint: a hint pulled
# foot scrubs, derma rollers and nail gel into Haircare in the probe).
    # Not in the nightly matrix until a probe run looks right. 2026-12-25.
    "salonsdirect":   ("Salons Direct",      "salonsdirect","https://www.salonsdirect.com", 20418, None),
}
ONLY_CATS = {"salonsdirect": {"Haircare"}}
# Salon kit that a "Haircare" hint would otherwise let through.
SKIP_RE = {"salonsdirect": re.compile(r"\b(chair|stool|trolley|basin|wash unit|backwash|couch|bed|mirror|station|"
                                      r"cape|gown|towel|apron|foil|bowl|tint brush|developer|peroxide|bleach|"
                                      r"lightener|clipper|trimmer|shaver|neck strip|wax|spatula|gloves?|"
                                      r"mannequin|training head|x \d+|pack of \d+|\d+ ?x ?\d+ ?ml|nsi|nails?|"
                                      r"gel polish|builder gel|brush on|acrylic|cuticle|pedicure|manicure|"
                                      r"shade chart|applicator bottle|pliers|scales)\b", re.I)}

if __name__ == "__main__":
    key = sys.argv[1]
    store, prefix, base, _awin, hint = STORES[key]
    shopify_store.run(store=store, prefix=prefix, base=base, default_cats=[hint] if hint else None,
                      skip_re=SKIP_RE.get(key), only_cats=ONLY_CATS.get(key))
