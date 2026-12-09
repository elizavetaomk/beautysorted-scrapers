"""One-off probe (no DB): can we read each candidate shop's Shopify
products.json from GitHub Actions, and what's in it? Polite: 1 request per
shop + 10 s pause."""
import collections, json, sys, time
import requests

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36", "Accept": "application/json"}
SHOPS = sys.argv[1:] or ["https://www.escentual.com", "https://www.allbeauty.com", "https://hairbeautyshop.co.uk",
                         "https://theltlshop.com", "https://www.skincupid.co.uk", "https://lloydspharmacy.com",
                         "https://www.thebeautystore.com"]
for shop in SHOPS:
    try:
        r = requests.get(f"{shop}/products.json?limit=250", headers=UA, timeout=40)
        if r.status_code != 200:
            print(f"{shop} | HTTP {r.status_code}")
        else:
            p = r.json().get("products", [])
            v = [x["variants"][0] for x in p if x.get("variants")]
            cur = r.headers.get("x-shopify-stage") or ""
            print(f"{shop} | {len(p)} on page 1 | barcode {sum(1 for x in v if x.get('barcode'))}/{len(v)} | "
                  f"compare_at {sum(1 for x in v if x.get('compare_at_price'))} | "
                  f"vendors {collections.Counter(x['vendor'] for x in p).most_common(6)} | "
                  f"ex: {p[0]['title'][:50] if p else '-'} £{v[0]['price'] if v else '-'}")
    except Exception as e:
        print(f"{shop} | error {e}")
    time.sleep(10)
