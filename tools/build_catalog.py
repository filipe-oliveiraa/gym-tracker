"""Build the food catalogue shipped with the app: products sold in Portugal, and the popular ones of Spain.

Reads the Open Food Facts database (Parquet export, licence ODbL) and writes gym/app/data/catalog.tsv.gz.
Runs in GitHub Actions (.github/workflows/catalog.yaml), monthly: python tools/build_catalog.py food.parquet
"""
import gzip
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import duckdb

OUT = Path(__file__).resolve().parent.parent / "gym" / "app" / "data" / "catalog.tsv.gz"
COLUMNS = ("code", "name", "names", "brand", "brands", "quantity", "unit", "kcal", "protein", "carbs", "fat", "fiber", "sugar",
           "salt", "serving_g", "serving_label", "categories", "scans", "pt")
MIN_SCANS_ES = 2  # Spain has ten times more products: only those people really scan
NUTRIENTS = {"energy-kcal": "kcal", "energy-kj": "kj", "energy": "energy", "proteins": "protein", "carbohydrates": "carbs", "fat": "fat",
             "fiber": "fiber", "sugars": "sugar", "salt": "salt"}


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


def clean(s, limit):
    return " ".join(str(s or "").replace("&quot;", '"').replace("&amp;", "&").split())[:limit]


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
    first = by.get("pt") or by.get("main") or by.get(lang) or by.get("en") or by.get("es")
    if not first:
        return None, ""
    others, seen = [], {norm(first)}
    for k in ("pt", "main", "es", "en"):
        if by.get(k) and norm(by[k]) not in seen:
            seen.add(norm(by[k]))
            others.append(by[k])
    return first, " | ".join(others)


def main(path):
    con = duckdb.connect()
    con.execute("SET memory_limit='5GB'; SET preserve_insertion_order=false")
    cur = con.execute(f"""
        SELECT code, lang, product_name, brands, quantity, product_quantity_unit, nutriments, serving_quantity, serving_size,
               categories_tags, coalesce(unique_scans_n, 0) AS scans,
               list_contains(countries_tags, 'en:portugal') OR code LIKE '560%' AS pt, countries_tags
        FROM read_parquet('{path}')
        WHERE NOT coalesce(obsolete, false) AND length(code) BETWEEN 8 AND 14
          AND (list_contains(countries_tags, 'en:portugal') OR code LIKE '560%'
               OR (list_contains(countries_tags, 'en:spain') AND coalesce(unique_scans_n, 0) >= {MIN_SCANS_ES}))""")
    cols = [d[0] for d in cur.description]
    out, stats = [], Counter()
    while batch := cur.fetchmany(5000):
        for raw in batch:
            r = dict(zip(cols, raw, strict=True))
            stats["seen"] += 1
            n = nutrition(r["nutriments"])
            name, others = names_of(r["product_name"], r["lang"])
            if not n or not name or len(name) < 2:
                stats["no nutrition" if not n else "no name"] += 1
                continue
            brands = [clean(b, 60) for b in (r["brands"] or "").split(",") if b.strip()]
            cats = [c.split(":", 1)[1].replace("-", " ") for c in (r["categories_tags"] or []) if c.startswith(("en:", "pt:"))][-4:]
            try:
                serving = float(r["serving_quantity"] or 0)
            except ValueError:
                serving = 0
            f = lambda k: "" if n.get(k) is None else f"{round(n[k], 2):g}"  # noqa: E731
            stats["pt" if r["pt"] else "es"] += 1
            for m in (1, 2, 3, 5, 10):
                stats[f"{'pt' if r['pt'] else 'es'} scans>={m}"] += r["scans"] >= m
            out.append((r["code"], name, others, brands[0] if brands else "", ", ".join(brands[1:4]), clean(r["quantity"], 24),
                        "ml" if (r["product_quantity_unit"] or "").lower() == "ml" else "g", f"{round(n['kcal'], 1):g}", f("protein"),
                        f("carbs"), f("fat"), f("fiber"), f("sugar"), f("salt"), f"{serving:g}" if 0 < serving <= 2000 else "",
                        clean(r["serving_size"], 40) if serving else "", ", ".join(cats), r["scans"], int(r["pt"])))
    out.sort(key=lambda r: r[0])
    OUT.parent.mkdir(exist_ok=True)
    text = "\n".join("\t".join(str(v).replace("\t", " ") for v in r) for r in [COLUMNS, *out]) + "\n"
    OUT.write_bytes(gzip.compress(text.encode(), 9, mtime=0))  # mtime=0: the same data gives the same file
    print(dict(stats), f"-> {len(out)} products, {OUT.stat().st_size / 1e6:.1f} MB")
    print("brands", Counter(r[3].lower() for r in out).most_common(40))


if __name__ == "__main__":
    main(sys.argv[1])
