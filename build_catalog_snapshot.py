"""Build the catalogue snapshot (site-data/catalog-data.json in Supabase Storage).

Runs nightly as the last step of the `match` job in .github/workflows/scraper.yml,
right after the product data is final. Replaces the Netlify scheduled function
netlify/functions/catalog-snapshot.mjs in the site repo, which can't finish
inside Netlify's ~30 s limit since the catalogue passed ~40k rows (2026-12-16).

Output must stay identical to that function / the /catalog-data-live.json edge
function: same columns, hidden-category filter and order (newest-seen first).
Reads straight from Postgres in one query (no PostgREST paging, no timeouts).

Env: DB_URL, SUPABASE_SERVICE_ROLE_KEY. --dry-run builds and reports only.
Safety: refuses to overwrite the live file with a suspiciously small result.
"""
import json
import os
import sys
import time
import urllib.request

SUPABASE_URL = "https://whneoiuyzszeiomioazq.supabase.co"
BUCKET, OBJECT = "site-data", "catalog-data.json"
# 2026-12-16 slimmed: the BabySorted-only fields (is_isofix … age_min_months)
# and the eco_* fields are NULL on every beauty product, and NULL values are
# stripped per row (json_strip_nulls) — the site's checks treat a missing key
# like null (`!= null`, `=== true`). 33 MB → ~20 MB. Add a field back here if
# beauty data ever fills it.
COLUMNS = ("external_id,name,brand,source_store,image_url,image_hover_url,category,subcategory,"
           "product_type,price_current,price_original,availability,in_stock,last_seen_at,discount_type,"
           "product_group_key,market,currency")
HIDDEN_CATEGORIES = ("Pushchair Accessories", "High Chair Accessories", "Outdoor & Active Accessories")
HIDDEN_SUBCATEGORIES = ("Car Seats|Accessories", "Play & Development|LEGO Displays")
MIN_ROWS, MIN_SHARE = 50, 0.6


def build():
    import psycopg2
    conn = psycopg2.connect(os.environ["DB_URL"])
    cur = conn.cursor()
    cur.execute("SET statement_timeout = '300s'")
    # json_agg serialises exactly like PostgREST (same Postgres JSON output).
    cur.execute(f"""
        SELECT coalesce(json_agg(json_strip_nulls(row_to_json(t)) ORDER BY t.last_seen_at DESC NULLS LAST, t.external_id), '[]')::text
        FROM (SELECT {COLUMNS} FROM products
              WHERE (category IS NULL OR category <> ALL(%s))
                AND (category || '|' || coalesce(subcategory, '')) <> ALL(%s)) t
    """, (list(HIDDEN_CATEGORIES), list(HIDDEN_SUBCATEGORIES)))
    body = cur.fetchone()[0]
    conn.close()
    return body


def live_size():
    try:
        with urllib.request.urlopen(f"{SUPABASE_URL}/storage/v1/object/public/{BUCKET}/{OBJECT}", timeout=120) as r:
            data = json.load(r)
            return len(data) if isinstance(data, list) else 0
    except Exception:
        return 0


def upload(body, key):
    req = urllib.request.Request(
        f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{OBJECT}", data=body.encode(), method="POST",
        headers={"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "x-upsert": "true", "cache-control": "max-age=600"})
    with urllib.request.urlopen(req, timeout=300) as r:
        r.read()


def main():
    t0 = time.time()
    body = build()
    n = len(json.loads(body))
    print(f"Built {n} rows, {len(body) / 1e6:.1f} MB in {time.time() - t0:.1f}s")
    if n < MIN_ROWS:
        sys.exit(f"only {n} rows — refusing to overwrite the live snapshot")
    live = live_size()
    if live and n < live * MIN_SHARE:
        sys.exit(f"only {n} rows vs {live} live — refusing to overwrite the live snapshot")
    if "--dry-run" in sys.argv:
        print("Dry run — not uploaded."); return
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not key:
        sys.exit("SUPABASE_SERVICE_ROLE_KEY not set")
    upload(body, key)
    print(f"Uploaded {n} rows in {time.time() - t0:.1f}s total")


if __name__ == "__main__":
    main()
