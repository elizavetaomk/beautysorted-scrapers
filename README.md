# BeautySorted scrapers

Nightly (21:00 UTC) GitHub Actions jobs that load store catalogues into the
BeautySorted Supabase DB. Secrets: `DB_URL`, `AWIN_API_KEY` (BeautySorted
publisher 2737650 datafeed key). Without `DB_URL` a scraper is a dry run.

| Store | Source | Awin mid |
|---|---|---|
| Scentsational | Awin datafeed | 22373 |
