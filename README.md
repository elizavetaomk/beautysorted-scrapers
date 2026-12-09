# BeautySorted scrapers

Nightly (21:00 UTC) GitHub Actions jobs that load store catalogues into the
BeautySorted Supabase DB. Secret: `DB_URL`. Without `DB_URL` a scraper is a dry run.

| Store | Source | Awin mid |
|---|---|---|
| Scentsational (scentsational.com) | category listings nightly (~5 min) + product pages for new items; `full` dispatch input = every page (~80 min) | 22373 |
| The Ayurveda Experience UK (theayurvedaexperience.co.uk) | Shopify `collections/all-products` (storefront "Shop all"; global products.json is full of ad landing copies) | 32005 |
| Perfume Click (perfume-click.co.uk) | Awin product feed fid 12281 (GBP, ~11.7k rows); needs `AWIN_FEED_KEY` secret | 6561 |
| Pure Beauty (pure-beauty.co.uk) | Awin "Extended" feed fid 110045 (GBP, brand + EAN on every row) | 27882 |
| MyBeauty.Boutique (mybeauty.boutique) | Awin feed 98142 via `awin_feed.py` — programme NOT joined yet, plain links | 106925 |
| Opulensi Perfumes (opulensi.com) | Awin feed 112686 via `awin_feed.py` — programme NOT joined yet, plain links | 123248 |
