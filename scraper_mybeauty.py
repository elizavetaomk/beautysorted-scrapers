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

import re

import awin_feed

SKIP_RE = re.compile(r"\b(luggage|toiletry bag|wash bag)\b", re.I)


def store_cats(r):
    last = (r.get("merchant_category") or "").split(">")[-1].strip()
    if re.search(r"luggage|bags?$", r.get("merchant_category") or "", re.I):
        return None
    return [] if last.lower() in ("personal care", "health & beauty", "") else [last]


if __name__ == "__main__":
    awin_feed.run(store="MyBeauty.Boutique", prefix="mybeauty", feed_id="98142",
                  site="https://mybeauty.boutique/", store_cats=store_cats, skip_re=SKIP_RE)
