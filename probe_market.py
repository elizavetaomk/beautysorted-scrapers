"""One-off probe (no DB): does a Shopify shop show GitHub Actions (US IP) a
different market — fewer available variants or other prices — than a UK
visitor, and does a GB localization cookie fix it? Pages 1-4 per shop."""
import time
import requests

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36", "Accept": "application/json"}
GB = {"Cookie": "localization=GB; cart_currency=GBP", "Accept-Language": "en-GB"}
# (shop, a variant id with its UK price checked in a UK browser 2026-12-16)
SHOPS = [("https://www.thebeautystore.com", "46880074989719", "15.37"),
         ("https://mybeauty.boutique", "45147060994185", "13.19")]
for shop, vid, uk in SHOPS:
    for label, extra in (("plain", {}), ("GB cookie", GB), ("?country=GB", None)):
        tot = avail = 0
        seen = None
        for page in range(1, 5):
            url = f"{shop}/products.json?limit=250&page={page}" + ("&country=GB&currency=GBP" if extra is None else "")
            r = requests.get(url, headers={**UA, **(extra or {})}, timeout=60)
            if r.status_code != 200:
                print(f"  HTTP {r.status_code}"); break
            for p in r.json().get("products", []):
                tot += 1
                avail += any(v.get("available") for v in p.get("variants", []))
                for v in p.get("variants", []):
                    if str(v["id"]) == vid:
                        seen = (v.get("price"), v.get("compare_at_price"), v.get("available"))
            time.sleep(6)
        print(f"{shop} | {label}: {avail}/{tot} products available | test variant {vid}: {seen} (UK browser £{uk})")
        time.sleep(10)
    # product .js endpoint for the test variant (also market-aware)
