"""Drop low-value products nobody price-compares (user decision 2026-12-15).

Runs nightly after every store has loaded (first step of the `match` job in
.github/workflows/scraper.yml), so one rule covers all scrapers. A store's
own scraper may re-insert these rows; this step removes them again before
matching and before the catalogue snapshot is built.

Rules (any one is enough):
  * price under £5
  * hair colour (salon dye tubes, one row per shade)
  * cheap toiletries under £10: deodorants, body sprays, shower gel, soap,
    hand wash, hand & foot care, nails
  * salon supplies and small accessories (foils, tint bowls, gloves, capes,
    grips, sunbed tanning lotions …), never applied to Fragrance
  * pharmacy hygiene (liners, sanitary towels, toothpaste …)
  * fragrance from budget / no-name houses (NO_NAME_FRAGRANCE_BRANDS)

Env: DB_URL. Without DB_URL, or with --dry-run, nothing is deleted.
"""
import os
import re
import sys

DB_URL = os.environ.get("DB_URL", "")

SALON_RE = re.compile(
    r"\b(couch roll|spatulas?|trolley|tent cards?|foils?|disposable gloves|gloves?|tint bowls?|mixing bowls?|"
    r"tint brush(es)?|hairdressing capes?|gowns?|neck strips?|sectioning clips?|perm rods?|hair rollers?|"
    r"velcro rollers?|hair clips?|claw clips?|kirby grips?|bobby pins?|hair ?pins?|bobbles?|scrunchies?|"
    r"hair elastics?|headbands?|empty (spray )?bottles?|spray bottles?|applicator bottles?|"
    r"cotton (pads|buds|wool)|make-?up sponges?|tissues?|disposable|wax strips?|wax heater|wax pot|"
    r"razors?|razor blades|tweezers?|nail files?|emery boards?|individual lashes|cluster lashes|lash glue|"
    r"sunbed|tanning intensifier)\b", re.I)
# Words above that also appear inside real product names.
SALON_FALSE_RE = re.compile(r"\b(cape town|grip cream|brow blade)\b", re.I)
HYGIENE_RE = re.compile(
    r"\b(panty ?liners?|discreet liners|sanitary|tampons?|incontinence|towels with wings|night towels|"
    r"maternity pads|plasters?|condoms?|toothpaste|toothbrush|mouthwash|denture)\b", re.I)
TOILETRY_RE = re.compile(r"body spray|deodorant|shower gel|hand wash|\bsoap\b", re.I)
CHEAP_SUBCATS = {"Deodorants", "Body Wash", "Hand & Foot Care", "Nails"}

NO_NAME_FRAGRANCE_BRANDS = {
    "100 bon",
    "101 dalmatians",
    "7th heaven",
    "accessorize",
    "acqua di pino",
    "adyan",
    "aeropostale",
    "ahmed al maghribi",
    "air-val",
    "ajyad",
    "al absar",
    "al fares",
    "al wataniah",
    "al-rehab",
    "alqvimia",
    "andrew hilfiger",
    "anfar",
    "antonio puig",
    "aqua kenzo",
    "aquolina",
    "ard al zaafaran",
    "ard al-zaafaran",
    "arkive",
    "armor london",
    "asdaaf",
    "athoor al alam",
    "aubusson",
    "axis-y",
    "b.u.m. equipment",
    "bait al bakhoor",
    "bali mantra",
    "bamboo",
    "banderas",
    "barry m",
    "baylis & harding",
    "bcbg max azria",
    "bcbgmaxazria",
    "beckham",
    "beverly hills polo club",
    "blue stratos",
    "body collection",
    "brand",
    "brut",
    "bugatti",
    "bum equipment",
    "byblos",
    "candie's",
    "candies",
    "captivating essence",
    "caribbean joe",
    "carroll shelby",
    "cavalier",
    "charles jourdan",
    "charlie",
    "cheryl cole",
    "cheryl cole fragrances",
    "chit chat",
    "cinderella castle",
    "cny",
    "cofinluxe",
    "collection prestige",
    "collistar",
    "colour me",
    "cuba",
    "cuba paris",
    "dana",
    "daniel hechter",
    "danielle creations",
    "day dreams",
    "dc",
    "dermalogica",
    "designer collection",
    "designer french collection",
    "dodge",
    "drakkar",
    "eau jeune",
    "eden classics",
    "elemental",
    "ellen tracy",
    "embark",
    "emily in paris",
    "emper",
    "ensure",
    "evaflor",
    "evo",
    "f1 parfums",
    "fila",
    "firetrap",
    "flavia",
    "fogg",
    "ford",
    "fragrance world",
    "franck olivier",
    "french connection uk",
    "gabriela sabatini",
    "gem",
    "genny",
    "geparlys",
    "geparlys parfums",
    "gillette",
    "gloria vanderbilt",
    "golden delicious",
    "grandeur elite",
    "gres",
    "gulf orchid",
    "hamidi",
    "harajuku lovers",
    "hawaiian tropic",
    "hawkins & brimble",
    "head",
    "health pharm",
    "hearts desire",
    "hive of beauty",
    "home lights",
    "hrx",
    "hâttric",
    "ice",
    "impulse",
    "indulgent moments",
    "israel philip",
    "izod",
    "izzi",
    "izzy",
    "j lo",
    "jacques saint pres",
    "jade goody",
    "janet reger",
    "jawhara",
    "jazzab",
    "jean louis scherrer",
    "jean philippe",
    "jeanne arthes",
    "jeanne en provence",
    "jenny glow",
    "jo milano paris",
    "jovan",
    "jovan musk",
    "kaloo",
    "kanon",
    "kanã¸n",
    "kanøn",
    "kappa",
    "kesha",
    "keys soulcare",
    "khadlaj",
    "khadlaj perfumes",
    "khalis",
    "khloe and lamar",
    "kim kardashian",
    "krizia",
    "kundal",
    "l'aimant",
    "la chinata",
    "lamborghini",
    "lambretta",
    "laurelle",
    "laurelle london",
    "le chameau",
    "le couvent",
    "le falcone",
    "le falconé",
    "le jardin",
    "lee cooper",
    "legacy",
    "lentheric",
    "leonard paris",
    "liquid brazil",
    "little mix",
    "lomani",
    "lorenay",
    "lotto",
    "louis cardin",
    "louis feraud",
    "lulu castagnette",
    "lumene",
    "m urer & wirtz",
    "maahir",
    "made by coopers",
    "madonna",
    "man'stuff",
    "mandarina duck",
    "mandate",
    "manos de fuego",
    "marina de bourbon",
    "marvel",
    "masquerade",
    "masquerade designer fragrances",
    "max azria",
    "max factor",
    "mayar",
    "mayfair",
    "medicube",
    "mexx",
    "michael buffer",
    "milk shake",
    "millefiori milano",
    "milton lloyd",
    "ministry of oud",
    "miss sporty",
    "modrush",
    "monotheme",
    "montana",
    "montibello",
    "mousuf",
    "mr wonderful",
    "mr. wonderful",
    "mustang",
    "mustela",
    "naj-oleari",
    "nazareno gabrielli",
    "new brand",
    "new brand parfums",
    "new brand prestige",
    "nicce",
    "no7",
    "noyz",
    "oh my glam",
    "oh so heavenly",
    "orchid",
    "oud and cashmere",
    "outer banks",
    "paediasure",
    "page parfums paris",
    "parfums bleu limited",
    "parfums des champs",
    "parfums grès",
    "paris corner",
    "parisis parfums",
    "pascal morabito",
    "pashana",
    "pendora scents",
    "perfumer's choice",
    "pino silvestre",
    "powerful player",
    "pressit",
    "pride",
    "prime collection",
    "princesse marina de bourbon",
    "prism parfums",
    "proclere",
    "proenza schouler",
    "proraso",
    "puig",
    "puma",
    "pump'd up",
    "rachel couture",
    "rapport",
    "rare beauty",
    "rasasi hawas",
    "rayhaan",
    "redlight-st",
    "reebok",
    "repetto",
    "reporter",
    "reuzel",
    "revitalise",
    "riiffs",
    "roberto capucci",
    "rocco barocco",
    "rocco barroco",
    "rue broca",
    "s. oliver",
    "s.t dupont",
    "saint hilaire",
    "samourai",
    "sapil",
    "scent organix",
    "scotch and soda",
    "serendipity",
    "sergio tacchini",
    "si",
    "sjp",
    "skinny dip",
    "skybottle",
    "so poudree",
    "so...?",
    "sofia vergara",
    "some by mi",
    "sophie la girafe",
    "sophie la giraffe",
    "spiderman",
    "street origins",
    "summer beach",
    "sundae",
    "sunkissed",
    "surrati",
    "surrati perfumes",
    "svr",
    "tabac",
    "taylor of london",
    "technic",
    "the kind edit co.",
    "the luxury bathing company",
    "the olphactory",
    "the phluid project",
    "the retreat",
    "the savile row company",
    "tom prune",
    "top gun",
    "tova beverly hills",
    "tracy",
    "turab al dhahab",
    "tyson fury",
    "ulric de varens",
    "umbro",
    "v italia",
    "van gils",
    "vaseline",
    "victoria green",
    "victorinox",
    "vitesse paris",
    "voi",
    "voi jeans",
    "volante",
    "vurv",
    "warner bros",
    "warner bros.",
    "wax lyrical",
    "wednesday",
    "wella",
    "whatever it takes",
    "whisky",
    "whitney houston",
    "wicked the movie",
    "wild vanille",
    "women'secret",
    "woods of windsor",
    "worth",
    "worth paris",
    "yardley london",
    "zimaya"
}


def price_num(v):
    m = re.search(r"\d+(?:\.\d+)?", (v or "").replace(",", ""))
    return float(m.group(0)) if m else None


def drop_reason(name, brand, category, subcategory, price):
    name = name or ""
    p = price_num(price)
    if p is not None and p < 5:
        return "under £5"
    if subcategory == "Hair Colour":
        return "hair colour"
    if p is not None and p < 10 and (subcategory in CHEAP_SUBCATS or TOILETRY_RE.search(name)):
        return "cheap toiletry"
    if category != "Fragrance" and SALON_RE.search(name) and not SALON_FALSE_RE.search(name):
        return "salon supplies"
    if HYGIENE_RE.search(name):
        return "hygiene"
    if category == "Fragrance" and (brand or "").strip().lower() in NO_NAME_FRAGRANCE_BRANDS:
        return "no-name fragrance"
    return None


def main():
    dry = "--dry-run" in sys.argv or not DB_URL
    import psycopg2
    from collections import Counter
    conn = psycopg2.connect(DB_URL) if DB_URL else None
    if not conn:
        print("DB_URL not set — nothing to do"); return
    cur = conn.cursor()
    cur.execute("SELECT id, name, brand, category, subcategory, price_current FROM products")
    drop, why = [], Counter()
    for pid, name, brand, cat, sub, price in cur.fetchall():
        r = drop_reason(name, brand, cat, sub, price)
        if r:
            drop.append(pid); why[r] += 1
    print(f"Low-value rows: {len(drop)}")
    for k, n in why.most_common():
        print(f"  {k}: {n}")
    if dry:
        print("Dry run — nothing deleted."); return
    for i in range(0, len(drop), 2000):
        cur.execute("DELETE FROM products WHERE id = ANY(%s)", (drop[i:i + 2000],))
    conn.commit()
    print(f"Deleted: {len(drop)}")


if __name__ == "__main__":
    main()
