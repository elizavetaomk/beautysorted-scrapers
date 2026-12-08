# BeautySorted scrapers

Nightly (21:00 UTC) GitHub Actions jobs that load store catalogues into the
BeautySorted Supabase DB. Secret: `DB_URL`. Without `DB_URL` a scraper is a dry run.

| Store | Source | Awin mid |
|---|---|---|
| Scentsational (scentsational.com) | category listings nightly (~5 min) + product pages for new items; `full` dispatch input = every page (~80 min) | 22373 |
