"""Build the food catalogue shipped with the app: products sold in Portugal, those of Spain that people scan or that
come from chains with shops in both countries, and Lidl's own brands (one label for all of Europe).

Reads the Open Food Facts database (Parquet and CSV exports, licence ODbL) and writes gym/app/catalog.tsv.gz.
Runs in GitHub Actions (.github/workflows/catalog.yaml), monthly: python tools/build_catalog.py food.parquet products.csv.gz
"""
import gzip
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import duckdb

OUT = Path(__file__).resolve().parent.parent / "gym" / "app" / "catalog.tsv.gz"
COLUMNS = ("code", "name", "names", "brand", "brands", "quantity", "unit", "kcal", "protein", "carbs", "fat", "fiber", "sugar",
           "salt", "serving_g", "serving_label", "categories", "scans", "pt")
MIN_SCANS_ES = 2  # Spain has ten times more products: only those people really scan...
# ...or these, sold on both sides of the border
SHARED = "lidl|milbona|hacendado|mercadona|auchan|alcampo|aldi|milsani|prozis|crownfield|vemondo|alesto|pilos"
MIN_SCANS_LIDL = 3  # barcodes 4056489 and 4335619, from any country
COMPANY = re.compile(r"\b(s\.?a\.?u?|s\.?l\.?u?|s\.?r\.?l|s\.?p\.?a|gmbh|ltd|limited|n\.?v|belux|b\.?v|ag|lda|inc|services?|"
                     r"technical|trading|retail|espa[nñ]a|france|europe|deutschland|danmark|poland|netherlands|partners|corporation|company|"
                     r"centros comerciales|confectionery|zona franca)\b", re.I)
NUTRIENTS = {"energy-kcal": "kcal", "energy-kj": "kj", "energy": "energy", "proteins": "protein", "carbohydrates": "carbs",
             "fat": "fat", "fiber": "fiber", "sugars": "sugar", "salt": "salt"}


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


def clean(s, limit):
    return " ".join(str(s or "").replace("&quot;", '"').replace("&amp;", "&").split())[:limit]


def tidy(name):
    """No shouting and no lower case start: 'HIGH PROTEIN' -> 'High protein', 'queijo limiano' -> 'Queijo limiano'."""
    if name.isupper() and len(name) > 5:
        return name.capitalize()
    return name[0].upper() + name[1:] if name.islower() else name


def pack_size(s):
    """'200gram' and '200 grams' -> '200 g'; nothing when the unit is unknown."""
    s = re.sub(r"(\d) ?(grams?|gramm|gr|gramls|g)\b\.?", r"\1 g", clean(s, 40), flags=re.I)
    units = {"ml": "ml", "cl": "cl", "l": "L", "kg": "kg"}
    s = re.sub(r"(\d) ?(ml|cl|l|kg)\b", lambda m: f"{m[1]} {units[m[2].lower()]}", s, flags=re.I)
    return "" if "unknown" in s else s[:28].strip()


def nutrition(rows):
    """{kcal, protein...} per 100 g, or None when it is missing or impossible."""
    n = {}
    for r in rows or []:
        key = NUTRIENTS.get(r["name"])
        if key and r["100g"] is not None:
            n[key] = float(r["100g"])
    if "kcal" not in n:
        kj = n.get("kj", n.get("energy"))
        if kj is None:
            return None
        n["kcal"] = kj / 4.184
    macros = [n.get(k) for k in ("protein", "carbs", "fat")]
    if not 0 <= n["kcal"] <= 905 or any(m is None or not 0 <= m <= 100 for m in macros) or sum(macros) > 106:
        return None
    est = 4 * macros[0] + 4 * macros[1] + 9 * macros[2]
    if n["kcal"] > 40 and est > 0 and not 0.55 <= n["kcal"] / est <= 1.8 and "fiber" not in n:
        return None  # kJ typed as kcal and the like (alcohol and polyols stay inside the range)
    return n


def names_of(rows, lang):
    by = {}
    for r in rows or []:
        t = clean(r["text"], 120)
        if t:
            by[r["lang"]] = t
    first = by.get("pt") or by.get("es") or by.get("en") or by.get("main") or by.get(lang)
    if not first:
        return None, ""
    others, seen = [], {norm(first)}
    for k in ("pt", "main", "es", "en"):
        if by.get(k) and norm(by[k]) not in seen:
            seen.add(norm(by[k]))
            others.append(by[k])
    return tidy(first), " | ".join(others)


def brand_of(brands):
    """The name on the pack, not the company behind it: 'Danone' and not 'Danone Belux nv', 'Alpro' before both."""
    plain = [b for b in brands if not COMPANY.search(b)]
    if plain:
        return plain[0]
    if not brands:
        return ""
    short = re.split(r"[(.,]", COMPANY.sub("|", brands[0]))[0].split("|")[0].strip(" -/&")
    return short if len(short) > 2 else brands[0]


def wanted(countries):
    """SQL for the products to keep; `countries` says how each export stores them."""
    return f"""length(code) BETWEEN 8 AND 14 AND ({countries('portugal')} OR code LIKE '560%'
        OR ({countries('spain')} AND (scans >= {MIN_SCANS_ES} OR regexp_matches(lower(coalesce(brands, '')), '{SHARED}')))
        OR ((code LIKE '4056489%' OR code LIKE '4335619%') AND scans >= {MIN_SCANS_LIDL}))"""


def main(parquet, csv):
    """The Parquet export has the names in every language but drops about 2% of the products (popular ones too), so the
    CSV export fills the gaps."""
    con = duckdb.connect()
    con.execute("SET memory_limit='5GB'; SET preserve_insertion_order=false")
    nutrients = ", ".join(f"""{{'name': '{k}', '100g': try_cast("{k}_100g" AS DOUBLE)}}""" for k in NUTRIENTS)
    read = f"""read_csv('{csv}', delim='\\t', header=true, quote='', escape='', all_varchar=true, ignore_errors=true,
                         max_line_size=20000000)"""
    ml = "regexp_matches(lower(coalesce(quantity, '')), '[0-9 ](ml|cl|l)\\b')"
    con.execute(f"""CREATE TABLE extra AS SELECT * FROM (
        SELECT code, 'main' AS lang, [{{'lang': 'main', 'text': product_name}}] AS product_name, brands, quantity,
               CASE WHEN {ml} THEN 'ml' ELSE 'g' END AS product_quantity_unit,
               [{nutrients}] AS nutriments, serving_quantity, serving_size, string_split(categories_tags, ',') AS categories_tags,
               coalesce(try_cast(unique_scans_n AS INT), 0) AS scans, countries_tags
        FROM {read})
        WHERE {wanted(lambda c: f"coalesce(countries_tags, '') LIKE '%en:{c}%'")}
          AND code NOT IN (SELECT code FROM read_parquet('{parquet}'))""")
    cur = con.execute(f"""
        SELECT code, lang, product_name, brands, quantity, product_quantity_unit, nutriments, serving_quantity, serving_size,
               categories_tags, scans, list_contains(countries_tags, 'en:portugal') OR code LIKE '560%' AS pt
        FROM (SELECT *, coalesce(unique_scans_n, 0) AS scans FROM read_parquet('{parquet}') WHERE NOT coalesce(obsolete, false))
        WHERE {wanted(lambda c: f"list_contains(countries_tags, 'en:{c}')")}
        UNION ALL BY NAME
        SELECT * EXCLUDE (countries_tags), coalesce(countries_tags, '') LIKE '%en:portugal%' OR code LIKE '560%' AS pt
        FROM extra""")
    cols = [d[0] for d in cur.description]
    out, stats = [], Counter()
    while batch := cur.fetchmany(5000):
        for raw in batch:
            r = dict(zip(cols, raw, strict=True))
            stats["seen"] += 1
            n = nutrition(r["nutriments"])
            name, others = names_of(r["product_name"], r["lang"])
            if not n or not name or sum(c.isalpha() for c in name) < 2:
                stats["no nutrition" if not n else "no name"] += 1
                continue
            brands = [clean(b, 60) for b in (r["brands"] or "").split(",") if b.strip()]
            cats = [c[3:].replace("-", " ") for c in (r["categories_tags"] or []) if c.startswith(("en:", "pt:"))][-4:]
            try:
                serving = float(r["serving_quantity"] or 0)
            except ValueError:
                serving = 0
            label = clean(r["serving_size"], 40)
            pack = re.fullmatch(r"(\d{2,3}) ?(g|gr|gram|grams|ml)", pack_size(r["quantity"]).lower())
            if not 0 < serving <= 2000:
                serving, label = 0, ""
                if pack and 20 <= int(pack[1]) <= 250:  # one yogurt, one can: people eat the pack
                    serving, label = int(pack[1]), f"1 pack ({pack[1]} {'ml' if pack[2] == 'ml' else 'g'})"
            values = ["" if n.get(k) is None else f"{round(n[k], 2):g}"
                      for k in ("kcal", "protein", "carbs", "fat", "fiber", "sugar", "salt")]
            stats["pt" if r["pt"] else "es"] += 1
            for m in (1, 2, 3, 5, 10):
                stats[f"{'pt' if r['pt'] else 'es'} scans>={m}"] += r["scans"] >= m
            out.append((r["code"], name, others, brand_of(brands), ", ".join(brands[:4]), pack_size(r["quantity"]),
                        "ml" if (r["product_quantity_unit"] or "").lower() == "ml" else "g", *values,
                        f"{serving:g}" if serving else "",
                        label, ", ".join(cats), r["scans"], int(r["pt"])))
    # One spelling per brand, the most used one: Lidl, not LIDL here and lidl there
    spelling = {}
    for b, _ in Counter(r[3] for r in out if r[3]).most_common():
        spelling.setdefault(norm(b), b.title() if b.islower() or b.isupper() and len(b) > 5 else b)
    out = [(*r[:3], spelling.get(norm(r[3]), r[3]), *r[4:]) for r in out]
    out.sort(key=lambda r: r[0])
    OUT.parent.mkdir(exist_ok=True)
    text = "\n".join("\t".join(str(v).replace("\t", " ") for v in r) for r in [COLUMNS, *out]) + "\n"
    OUT.write_bytes(gzip.compress(text.encode(), 9, mtime=0))  # mtime=0: the same data gives the same file
    print(dict(stats), f"-> {len(out)} products, {OUT.stat().st_size / 1e6:.1f} MB")
    print("brands", Counter(r[3].lower() for r in out).most_common(40))


if __name__ == "__main__":
    main(*sys.argv[1:3])
