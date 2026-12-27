"""Food search: the catalogue that ships with the app (products of Portugal and Spain) and one ranking for everything.

The pipeline, as search engines do it: understand the words (accents, plurals, typos, joined words, Portuguese,
Spanish and English names of the same food), fetch candidates from a full-text index, relax the query when it finds
too little, then rank by how well the words match, what this household eats, and what people really scan.

The catalogue is Open Food Facts data ((c) contributors, ODbL), built by tools/build_catalog.py as catalog.tsv.gz.
`python -m app.foodsearch build <db>` turns it into the SQLite file the app reads (done when the image is built).
"""
import csv
import gzip
import io
import math
import os
import sqlite3
import sys
import threading
from functools import lru_cache
from pathlib import Path

from .text import norm

SOURCE = Path(__file__).resolve().parent / "catalog.tsv.gz"
NUMBERS = ("kcal", "protein", "carbs", "fat", "fiber", "sugar", "salt", "serving_g")

# The same food in Portuguese, Spanish and English (and what French and German labels say). One group per line.
SYNONYMS = [set(line.split()) for line in """
iogurte iogurtes yogurt yogur yoghurt yogurte yaourt joghurt jogurt
proteina proteinas proteico proteica proteicos proteicas protein proteine proteines protéico proteinado
natural naturais nature natur naturel plain naturale
leite leche milk lait milch latte
queijo queijos queso quesos cheese fromage kase
fresco fresca fresh frais
manteiga mantequilla butter beurre
natas nata cream creme crema
ovo ovos huevo huevos egg eggs oeufs
clara claras egg-white albumen
pao paes pan bread pain brot
tosta tostas tostada tostadas toast toasts
torradas tostadas toasted
bolacha bolachas biscoito biscoitos galleta galletas cookie cookies biscuit biscuits
bolo bolos bizcocho cake cakes gateau
aveia avena oat oats haferflocken avoine
flocos copos flakes flocken
cereais cereales cereal cereals
arroz rice riz reis
massa pasta esparguete espaguete spaghetti macarrao macarron noodles
batata batatas patata patatas potato potatoes
frango pollo chicken poulet
peru pavo turkey dinde
porco cerdo pork
vaca vacuno ternera beef boeuf carne
fiambre jamon ham jambon
presunto serrano
salsicha salsichas salchicha salchichas sausage sausages
atum atun tuna thon
salmao salmon saumon
bacalhau bacalao cod
sardinha sardinhas sardina sardinas sardines
camarao camaroes gamba gambas shrimp prawns
pescada merluza hake
feijao alubia alubias judias beans
grao garbanzo garbanzos chickpea chickpeas
lentilha lentilhas lenteja lentejas lentils
ervilha ervilhas guisante guisantes peas
milho maiz corn
tomate tomates tomato tomatoes
cebola cebolla onion
espinafre espinafres espinaca espinacas spinach
brocolo brocolos brocoli broccoli
cenoura cenouras zanahoria zanahorias carrot carrots
abacate aguacate avocado
banana bananas platano banane
maca macas manzana manzanas apple apples pomme
morango morangos fresa fresas strawberry strawberries fraise fraises erdbeere
mirtilo mirtilos arandano arandanos blueberry blueberries myrtille
framboesa framboesas frambuesa frambuesas raspberry raspberries framboise
pessego melocoton peach peche
manga mango
ananas pina pineapple
coco coconut kokos
laranja naranja orange
limao limon lemon citron
baunilha vainilla vanilla vanille
chocolate chocolat choco schoko cioccolato
cacau cacao cocoa
cafe coffee
cha te tea
sumo zumo juice jus nectar
agua water
refrigerante refresco soda
cerveja cerveza beer
vinho vino wine
bebida bebidas drink drinks boisson
batido batidos shake smoothie
barra barras barrita barritas bar bars barre barres
gelado gelados helado helados ice-cream glace
sobremesa sobremesas postre postres dessert desserts
pudim pudin pudding natillas flan
mousse musse
amendoim amendoins cacahuete cacahuetes peanut peanuts
amendoa amendoas almendra almendras almond almonds amandes
avela avelas avellana avellanas hazelnut hazelnuts noisette
noz nozes nuez nueces walnut walnuts noix
caju cajus anacardo anacardos cashew cashews
pistacio pistacios pistacho pistachos pistachio pistachios
sementes semillas seeds
mel miel honey
compota doce mermelada jam confiture
acucar acucares azucar azucares sugar sucre
sal salt
azeite aceite oil huile
vinagre vinegar
molho salsa sauce sauces
soja soy soya
tofu tofou
espelta spelt
trigo wheat
centeio centeno rye
integral integrais wholemeal wholegrain wholewheat complet vollkorn
magro magra magros magras desnatado desnatada skimmed lean light
gordo gorda entero whole entier
sem sin without free sans
lactose lactosa
gluten
picante spicy hot
fumado fumada ahumado ahumada smoked
congelado congelada congelados frozen
caramelo caramel
canela cinnamon
pimenta pimienta pepper
alho ajo garlic
legumes verduras vegetais vegetables
fruta frutas fruit fruits
grego griego greek grec
bolinhos bolitas balls
almondegas albondigas meatballs
hamburguer hamburguesa burger burgers
sopa soup caldo
""".strip().splitlines()]
_SYN: dict[str, set[str]] = {}
for _g in SYNONYMS:
    _g = {norm(x) for x in _g}
    for _w in _g:
        _SYN.setdefault(_w, set()).update(_g - {_w})
# Two words that mean something else together
PHRASES = [({"manteiga", "amendoim"}, "peanut butter"), ({"manteiga", "amendoim"}, "crema cacahuete"),
           ({"peanut", "butter"}, "manteiga amendoim"), ({"batatas", "fritas"}, "potato crisps"),
           ({"queijo", "quark"}, "quark"), ({"clara", "ovo"}, "claras"), ({"claras", "ovo"}, "claras"),
           *(({"leite", x}, f"bebida {x}") for x in ("amendoa", "soja", "aveia", "coco", "arroz", "avela")),
           *(({"bebida", x}, f"leite {x}") for x in ("amendoa", "soja", "aveia", "coco"))]
STOP = {"de", "da", "do", "das", "dos", "com", "e", "a", "o", "em", "para", "the", "with", "and", "of", "con", "y", "del", "la",
        "el", "al", "au", "aux", "le", "les", "du", "et", "mit", "und"}


def words_of(text):
    return "".join(c if c.isalnum() else " " for c in norm(text)).split()


def stem(w):
    """Plural and gender off, enough for Portuguese and Spanish: 'proteica' and 'proteicos' share 'proteic'."""
    if len(w) < 5:
        return w[:-1] if len(w) == 4 and w.endswith("s") else w
    s = w[:-1] if w.endswith("s") else w
    return s[:-1] if len(s) >= 5 and s[-1] in "aeo" else s


def distance(a, b, limit):
    """Edits between two words (swapped letters count as one), or limit + 1 when there are more."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, prev = [], list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            d = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                d = min(d, before[j - 2] + 1)
            cur.append(d)
        if min(cur) > limit:
            return limit + 1
        before, prev = prev, cur
    return min(prev[-1], limit + 1)


def typo_limit(w):
    return 0 if len(w) < 4 else 1 if len(w) < 8 else 2


# ---------- the catalogue ----------
def shipped(source=SOURCE):
    text = io.StringIO(gzip.decompress(Path(source).read_bytes()).decode())
    return csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE)


def build(db_path, rows=None, min_docs=2):
    """Catalogue rows -> SQLite with a full-text index and the vocabulary used to correct typos."""
    Path(db_path).unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript("""
        PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;
        CREATE TABLE products(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, names TEXT, brand TEXT, brands TEXT,
          quantity TEXT, unit TEXT, kcal REAL, protein REAL, carbs REAL, fat REAL, fiber REAL, sugar REAL, salt REAL,
          serving_g REAL, serving_label TEXT, categories TEXT, scans INTEGER, pt INTEGER, pop REAL);
        CREATE VIRTUAL TABLE idx USING fts5(name, names, brand, categories, content='', tokenize='unicode61 remove_diacritics 2');
        CREATE VIRTUAL TABLE vocab USING fts5vocab(idx, 'row');""")
    for i, r in enumerate(shipped() if rows is None else rows, 1):
        nums = [float(r[k]) if r[k] else None for k in NUMBERS]
        scans, pt = int(r["scans"]), int(r["pt"])
        con.execute(f"INSERT INTO products VALUES ({','.join('?' * 21)})", (
            i, r["code"], r["name"], r["names"], r["brand"], r["brands"], r["quantity"], r["unit"], *nums, r["serving_label"],
            r["categories"], scans, pt, popularity(scans, pt)))
        con.execute("INSERT INTO idx(rowid, name, names, brand, categories) VALUES (?,?,?,?,?)",
                    (i, r["name"], r["names"], f"{r['brand']} {r['brands']}", r["categories"]))
    con.execute(f"CREATE TABLE terms AS SELECT term, doc AS n FROM vocab WHERE doc >= {int(min_docs)} AND length(term) >= 3")
    con.execute("CREATE INDEX terms_first ON terms(substr(term, 1, 1), length(term))")
    con.execute("CREATE UNIQUE INDEX terms_term ON terms(term)")
    con.execute("INSERT INTO idx(idx) VALUES ('optimize')")
    con.commit()
    con.execute("VACUUM")
    count = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    con.close()
    return count


def popularity(scans, pt):
    """0 to about 45: how often people scan it (each doubling adds the same), plus being sold in Portugal."""
    return round(min(4 * math.log2(1 + scans), 33) + (12 if pt else 0), 1)


_local = threading.local()


def _open(path):
    """Read-only connection, one per thread and per version of the file; None when it does not exist."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    have = _local.__dict__.setdefault("cons", {})
    version = (s.st_mtime_ns, s.st_ino)
    if have.get(path, (None,))[0] != version:
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        con.row_factory = sqlite3.Row
        have[path] = (version, con)
    return have[path][1]


def reference_path():
    """An official food table loaded on this Pi only (INSA), next to the household database."""
    return str(Path(os.environ.get("DATA_DIR", "/data")) / "reference.db")


def sources():
    """What can be searched besides the household's own foods: the shipped catalogue and, if loaded, the reference table."""
    found = {"catalog": _open(os.environ.get("CATALOG_DB", "/srv/catalog.db")), "insa": _open(reference_path())}
    return {k: con for k, con in found.items() if con}


def as_food(r, source="catalog"):
    """A catalogue row shaped like a row of `foods`; `id` is None until somebody logs it (then it is copied there).
    Reference foods have no barcode: `ref` identifies them."""
    keep = ("name", "names", "brand", "brands", "quantity", "unit", *NUMBERS, "serving_label", "categories", "pop")
    barcode, ref = (r["code"], None) if source == "catalog" else (None, r["code"])
    return {"id": None, "source": source, "barcode": barcode, "ref": ref, "aliases": "", **{k: r[k] for k in keep}}


@lru_cache(maxsize=4000)
def by_barcode(code):
    con = sources().get("catalog")
    r = con and con.execute("SELECT * FROM products WHERE code IN (?, ?)", (code, code.zfill(13))).fetchone()
    return as_food(r) if r else None


def by_ref(code):
    con = sources().get("insa")
    r = con and con.execute("SELECT * FROM products WHERE code = ?", (code,)).fetchone()
    return as_food(r, "insa") if r else None


# ---------- the reference table ----------
REFERENCE_POP = 35  # like a well known product; the built-in plain foods still come first
MAX_REFERENCE_ON_TOP = 4  # 'arroz' has dozens of entries: the first screen keeps room for products


def load_reference(foods, version, credit):
    """Replaces the whole table in one step: searches see the old one or the new one, never half of it."""
    path = Path(reference_path())
    tmp = path.with_suffix(".new")
    count = build(tmp, ({"names": "", "brand": "", "brands": "", "quantity": "", "serving_label": "", "scans": 0, "pt": 1,
                         **{k: "" for k in NUMBERS}, **{k: "" if v is None else v for k, v in f.items()}} for f in foods), 1)
    con = sqlite3.connect(tmp)
    con.execute("UPDATE products SET pop = ?", (REFERENCE_POP,))
    con.execute("CREATE TABLE info(version TEXT, credit TEXT)")
    con.execute("INSERT INTO info VALUES (?, ?)", (version, credit))
    con.commit()
    con.close()
    os.replace(tmp, path)
    forget()
    return count


def remove_reference():
    Path(reference_path()).unlink(missing_ok=True)
    forget()


def reference_info():
    con = sources().get("insa")
    if not con:
        return None
    r = con.execute("SELECT version, credit, (SELECT COUNT(*) FROM products) AS foods FROM info").fetchone()
    return dict(r)


def forget():
    for f in (by_barcode, known, correct):
        f.cache_clear()


# ---------- understanding the query ----------
@lru_cache(maxsize=2000)
def known(prefix):
    """How many products have a word that starts like this."""
    span = (prefix, prefix + "\U0010ffff")
    return sum(con.execute("SELECT COALESCE(SUM(n), 0) FROM terms WHERE term >= ? AND term < ?", span).fetchone()[0]
               for con in sources().values())


def term_count(w):
    rows = [con.execute("SELECT n FROM terms WHERE term = ?", (w,)).fetchone() for con in sources().values()]
    return sum(r["n"] for r in rows if r)


@lru_cache(maxsize=2000)
def correct(w):
    """The most common word within a typo or two of an unknown one ('iogrute' -> 'iogurte'), or None."""
    limit = typo_limit(w)
    if not limit:
        return None
    rows = [r for con in sources().values()
            for r in con.execute("SELECT term, n FROM terms WHERE substr(term, 1, 1) = ? AND length(term) BETWEEN ? AND ?",
                                 (w[0], len(w) - limit, len(w) + limit))]
    near = [(distance(w, r["term"], limit), -r["n"], r["term"]) for r in rows]
    near = [x for x in near if x[0] <= limit]
    return min(near)[2] if near else None


def split_word(w):
    """'peitofrango' -> ['peito', 'frango'] when both halves are common words."""
    if len(w) < 7:
        return None
    best = None
    for i in range(3, len(w) - 2):
        n = min(term_count(w[:i]), term_count(w[i:]))
        if n >= 5:
            best = max(best or (0,), (n, w[:i], w[i:]))
    return list(best[1:]) if best else None


def understand(term, ours=frozenset()):
    """Search words, typos fixed and joined words split. `ours` are the words of the household's own foods, which are
    right by definition. Short filler words ('de', '0') are kept apart: they help ranking but never exclude a food."""
    words, filler = [], []
    for w in words_of(term)[:8]:
        if w in STOP or len(w) == 1:
            filler.append(w)
        elif not sources() or w in _SYN or known(stem(w)) or any(t.startswith(stem(w)) for t in ours):
            words.append(w)
        else:
            near = min(((distance(w, t, typo_limit(w)), t) for t in ours), default=(9, ""))
            words += [near[1]] if near[0] <= typo_limit(w) else split_word(w) or [correct(w) or w]
    return words, filler


def variants(words):
    """Other ways to say the whole query: two words written together ('yo pro' -> 'yopro'), known phrases."""
    out = [words]
    for i in range(len(words) - 1):
        joined = words[i] + words[i + 1]
        if known(joined):
            together = [*words[:i], joined, *words[i + 2:]]
            if min(len(words[i]), len(words[i + 1])) <= 3 and term_count(joined) > 5:
                return [together]  # 'yo pro' means YoPro, not every yogurt with protein
            out.append(together)
    have = set(words)
    for need, instead in PHRASES:
        if need <= have:
            out.append(instead.split() + [w for w in words if w not in need])
    return out


def group(w):
    """One word as an index query: itself, its other endings and its translations. In quotes, so nothing is syntax."""
    ways = [f'"{stem(w)}"*'] + [f'"{s}"' for s in sorted(_SYN.get(w, ()))]
    return "(" + " OR ".join(ways) + ")"


def candidates(con, source, words, limit=250):
    """Products worth ranking: every word first; when that finds little, all but one of them."""
    if not words:
        return []
    found: dict[int, sqlite3.Row] = {}

    def fetch(match):
        for order in ("p.pop DESC", "bm25(idx, 6, 3, 5, 1)"):
            for r in con.execute(f"""SELECT p.* FROM idx JOIN products p ON p.id = idx.rowid
                                     WHERE idx MATCH ? ORDER BY {order} LIMIT ?""", (match, limit)):
                found.setdefault(r["id"], r)
    for v in variants(words):
        fetch(" AND ".join(group(w) for w in v))
    if len(found) < 8 and len(words) > 1:
        fetch(" OR ".join("(" + " AND ".join(group(w) for j, w in enumerate(words) if j != i) + ")" for i in range(len(words))))
    return [as_food(r, source) for r in found.values()]


# ---------- ranking ----------
def word_match(w, fields):
    """How well one typed word fits a food, 0 to 1. fields: (words of the names, of the brand, of the categories, all text)."""
    names, brand, cats, hay = fields
    if w in names or w in brand:
        return 1.0
    if any(t.startswith(w) for t in names) or any(t.startswith(w) for t in brand):
        return 0.92
    st = stem(w)
    if len(st) >= 4 and any(t.startswith(st) and len(t) <= len(w) + 2 for t in names):
        return 0.93
    syn = _SYN.get(w, ())
    if any(s in names for s in syn):
        return 0.87
    if w in cats or any(s in cats for s in syn) or (len(st) >= 4 and any(t.startswith(st) for t in cats | names)):
        return 0.7
    if len(w) >= 3 and w in hay:
        return 0.75
    limit = 0 if sources() else typo_limit(w)  # with the catalogue, `understand` has already fixed the typos
    if limit and any(distance(w, t, limit) <= limit or distance(w, t[:len(w)], limit) <= limit for t in names | brand):
        return 0.6
    return 0.0


@lru_cache(maxsize=8000)
def fields_of(name, other_names, brands, categories):
    name_words, brand = words_of(name), frozenset(words_of(brands))
    names = frozenset([*name_words, *words_of(other_names)])
    return name_words, (names, brand, frozenset(words_of(categories)), "".join(name_words) + " " + "".join(sorted(brand)))


def score(food, words, filler, typed):
    """(points, share of the typed words it matches). Same scale for household foods and catalogue products."""
    name_words, fields = fields_of(food["name"], f"{food.get('names') or ''} {food['aliases'] or ''}",
                                   f"{food['brand'] or ''} {food.get('brands') or ''}", food.get("categories") or "")
    brand, hay = fields[1], fields[3]
    marks = [word_match(w, fields) for w in words]
    joined = "".join(words)
    if len(joined) >= 4 and min(marks, default=0) < 0.9 and joined in hay:
        marks = [1.0] * len(words)  # 'yo pro' and 'YoPro'
    matched = sum(marks) / max(len(marks), 1)
    points = 100 * matched
    if marks and min(marks) == 0:
        points -= 25  # a food with every word goes before one that misses a word
    # The name against what was typed without the brand: 'milbona high protein natural' is 'High Protein Natural', by Milbona
    rest = [w for w in words if w not in brand or w in name_words]
    core = [w for w in name_words if w not in STOP and w not in brand] or name_words
    if all(w in brand for w in name_words):
        points -= 0 if rest == name_words and len(brand) == len(name_words) else 15  # 'Milbona' by Milbona says nothing
    elif rest and core == rest or name_words == typed:
        points += 60
    elif rest and [stem(w) for w in core] == [stem(w) for w in rest]:
        points += 48
    elif rest and core[:len(rest)] == rest:
        points += 35
    elif rest and all(w in name_words for w in rest):
        points += 22
    elif not rest and brand:
        points += 22  # only the brand was typed
    points += 3 * sum(1 for f in filler if f in name_words)
    return points - min(len(food["name"]) / 8, 9), matched


def rank(term, household, limit=30):
    """Best foods for a search. `household` are rows of `foods` with `uses`, `favorite` and `online` (just found online)."""
    typed = words_of(term)
    ours = {w for f in household if f["source"] in ("custom", "recipe") or f["uses"]
            for w in (*words_of(f["name"]), *words_of(f["brand"] or "")) if len(w) > 2}
    words, filler = understand(term, ours)
    if not words:
        words, filler = filler, []
    if not words:
        return []
    ways = variants(words)
    scored = []

    def add(f, bonus, floor=0.5):
        points, matched = max(score(f, v, filler, typed) for v in ways)
        if matched >= floor:
            scored.append((points + bonus, {**f, "match": round(matched, 2)}))
    mine, refs = set(), set()
    for f in household:
        info = by_barcode(f["barcode"]) if f["barcode"] and f["source"] == "off" else None
        if info:
            f = {**f, **{k: info[k] for k in ("names", "brands", "quantity", "categories")}}
            if not f["uses"] and not f["favorite"]:
                f["brand"] = info["brand"] or f["brand"]  # the catalogue tidies brand names up
        bonus = info["pop"] if info else 12 if (f["barcode"] or "").startswith("560") else 0
        bonus += {"generic": 75, "custom": 60, "recipe": 70, "insa": REFERENCE_POP}.get(f["source"], 0)
        bonus += (40 if f["favorite"] else 0) + (min(30 + f["uses"] * 20, 110) if f["uses"] else 0)  # habits win
        if f["barcode"]:
            mine.add(f["barcode"].zfill(13))
        if f.get("ref"):
            refs.add(f["ref"])
        add(f, bonus, 0 if f.get("online") else 0.5)
    for source, con in sources().items():
        for f in candidates(con, source, words):
            if f["ref"] not in refs if f["ref"] else f["barcode"].zfill(13) not in mine:
                add(f, f["pop"], 0.75 if source == "insa" else 0.5)  # plain foods must really fit: no 'arroz' for 'arroz de pato'
    scored.sort(key=lambda x: -x[0])
    # The same product in several pack sizes, or typed in twice, shows once: the best placed one
    out, seen, later, shown = [], [], [], 0
    for _, f in scored:
        same = (" ".join(sorted(words_of(f["name"]))), " ".join(words_of(f["brand"] or "")[:1]))
        twins = [k for s, k in seen if s == same]
        if (len(twins) > 1 or any(abs(k - f["kcal"]) < 8 for k in twins)) and not (f.get("uses") or f.get("favorite")) \
                and f["source"] in ("off", "catalog", "insa"):
            continue
        if f["source"] == "insa" and not f["id"]:
            shown += 1
            if shown > MAX_REFERENCE_ON_TOP:
                later.append(f)
                continue
        seen.append((same, f["kcal"]))
        out.append(f)
        if len(out) >= limit:
            break
    at = min(len(out), 12)
    return [*out[:at], *later, *out[at:]][:limit]


if __name__ == "__main__":
    print(build(sys.argv[2]), "products")
