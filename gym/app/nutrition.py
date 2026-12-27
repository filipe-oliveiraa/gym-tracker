"""Food: Open Food Facts cache, own foods, recipes, favourites, the daily log, goals, search."""
import json
import os
import time
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .core import VERSION, _lock, check_user, ex, now, q, q1
from .text import norm

router = APIRouter()


# ---------- nutrition ----------
# Foods come from Open Food Facts (barcode or online search, cached here) or are created by hand.
# Open Food Facts data: (c) Open Food Facts contributors, ODbL. Kept for private use in this household.
MEALS = ("breakfast", "lunch", "dinner", "snack")
Meal = Literal["breakfast", "lunch", "dinner", "snack"]
NUTRIENTS = ("kcal", "protein", "carbs", "fat", "fiber", "sugar", "salt")
OFF_FIELDS = ("code,product_name,product_name_pt,product_name_en,brands,nutriments,serving_quantity,serving_size,"
              "product_quantity_unit")


OFF_PRODUCT = os.environ.get("OFF_PRODUCT_URL", "https://world.openfoodfacts.org/api/v2/product/{code}.json?fields=" + OFF_FIELDS)
# Full-text search: Search-a-licious. The legacy /cgi/search.pl now answers 503 "Page accessible to users with an
# Open Food Facts account" to anonymous clients (seen from the Pi in Dec 2026).
OFF_SEARCH = os.environ.get("OFF_SEARCH_URL", "https://search.openfoodfacts.org/search?q={q}&langs=pt,en&page_size=24"
                            "&fields=code,product_name,brands,nutriments,serving_quantity,serving_size,product_quantity_unit")


def clean_brand(b):
    """Search-a-licious returns taxonomy tags like 'xx:kirkland-signature'; make them readable."""
    b = str(b or "").strip()
    if ":" in b[:4]:
        b = b.split(":", 1)[1]
        if b == b.lower():
            b = b.replace("-", " ").title()
    return b


def search_products(data):
    """Products from a search answer: Search-a-licious (`hits`, brands as a list) or the legacy format."""
    out = []
    for p in data.get("hits") or data.get("products") or []:
        brands = p.get("brands")
        if isinstance(brands, list):
            p = {**p, "brands": clean_brand(brands[0]) if brands else ""}
        out.append(p)
    return out


def off_get_json(url):
    """GET a JSON document from Open Food Facts (tests replace this function)."""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": f"GymTracker/{VERSION} (self-hosted, household use)"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read())


def off_to_food(p):
    """Open Food Facts product -> foods row, or None if it has no usable nutrition data."""
    n = p.get("nutriments") or {}
    kcal = n.get("energy-kcal_100g")
    if kcal is None and n.get("energy_100g") is not None:
        kcal = float(n["energy_100g"]) / 4.184
    name = (p.get("product_name_pt") or p.get("product_name") or p.get("product_name_en") or "").strip()
    if kcal is None or not name or not p.get("code"):
        return None

    def num(key):
        v = n.get(key)
        try:
            return round(float(v), 2) if v not in (None, "") else None
        except (TypeError, ValueError):
            return None
    serving = p.get("serving_quantity")
    try:
        serving = float(serving) if serving not in (None, "") else None
    except (TypeError, ValueError):
        serving = None
    return {"source": "off", "barcode": str(p["code"]), "name": name[:120],
            "brand": (p.get("brands") or "").split(",")[0].strip()[:60],
            "unit": "ml" if (p.get("product_quantity_unit") or "").lower() == "ml" else "g",
            "kcal": round(float(kcal), 1), "protein": num("proteins_100g") or 0, "carbs": num("carbohydrates_100g") or 0,
            "fat": num("fat_100g") or 0, "fiber": num("fiber_100g"), "sugar": num("sugars_100g"), "salt": num("salt_100g"),
            "serving_g": serving if serving and serving > 0 else None, "serving_label": (p.get("serving_size") or None)}


def upsert_food(f):
    """Insert or refresh a cached Open Food Facts product by barcode; returns the row."""
    cols = list(f) + ["updated_at"]
    vals = [f[k] for k in f] + [now()]
    with _lock:
        existing = q1("SELECT id, source FROM foods WHERE barcode = ?", (f["barcode"],))
        if existing and existing["source"] != "off":
            return q1("SELECT * FROM foods WHERE id = ?", (existing["id"],))  # never overwrite a hand-made food
        if existing:
            ex(f"UPDATE foods SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", (*vals, existing["id"]))
            return q1("SELECT * FROM foods WHERE id = ?", (existing["id"],))
        fid = ex(f"INSERT INTO foods({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
        return q1("SELECT * FROM foods WHERE id = ?", (fid,))


class FoodIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    brand: str = ""
    barcode: str | None = Field(None, pattern=r"^[0-9]{6,14}$")
    unit: Literal["g", "ml"] = "g"
    kcal: float = Field(ge=0, le=900, description="Per 100 g or 100 ml")
    protein: float = Field(0, ge=0, le=100)
    carbs: float = Field(0, ge=0, le=100)
    fat: float = Field(0, ge=0, le=100)
    fiber: float | None = Field(None, ge=0, le=100)
    sugar: float | None = Field(None, ge=0, le=100)
    salt: float | None = Field(None, ge=0, le=100)
    serving_g: float | None = Field(None, gt=0, le=5000)
    serving_label: str | None = Field(None, max_length=40)
    user: str | None = None


class FoodPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    brand: str | None = None
    kcal: float | None = Field(None, ge=0, le=900)
    protein: float | None = Field(None, ge=0, le=100)
    carbs: float | None = Field(None, ge=0, le=100)
    fat: float | None = Field(None, ge=0, le=100)
    fiber: float | None = Field(None, ge=0, le=100)
    sugar: float | None = Field(None, ge=0, le=100)
    salt: float | None = Field(None, ge=0, le=100)
    serving_g: float | None = Field(None, gt=0, le=5000)
    serving_label: str | None = Field(None, max_length=40)


def food_with_usage(f, user):
    if user:
        u = q1("""SELECT COUNT(*) AS times, MAX(logged_at) AS last_at,
                         (SELECT grams FROM food_logs WHERE user = ? AND food_id = ? ORDER BY id DESC LIMIT 1) AS last_grams
                  FROM food_logs WHERE user = ? AND food_id = ?""", (user, f["id"], user, f["id"]))
        fav = q1("SELECT category FROM food_favorites WHERE user = ? AND food_id = ?", (user, f["id"]))
        f = {**f, **u, "favorite": fav is not None, "category": fav["category"] if fav else ""}
    return f


# ---------- favourites, suggestions, recipes ----------
class FavoriteIn(BaseModel):
    user: str
    category: str = Field("", max_length=30, description="Free text, e.g. 'Protein'; empty = no category")


@router.put("/api/foods/{food_id}/favorite", tags=["Nutrition"], summary="Add a food to favourites (or change its category)")
def set_favorite(food_id: int, body: FavoriteIn):
    check_user(body.user)
    if not q1("SELECT id FROM foods WHERE id = ?", (food_id,)):
        raise HTTPException(404)
    ex("""INSERT INTO food_favorites(user, food_id, category, created_at) VALUES (?,?,?,?)
          ON CONFLICT(user, food_id) DO UPDATE SET category = excluded.category""",
       (body.user, food_id, body.category.strip(), now()))
    return food_with_usage(q1("SELECT * FROM foods WHERE id = ?", (food_id,)), body.user)


@router.delete("/api/foods/{food_id}/favorite", tags=["Nutrition"], summary="Remove a food from favourites")
def unset_favorite(food_id: int, user: str):
    check_user(user)
    ex("DELETE FROM food_favorites WHERE user = ? AND food_id = ?", (user, food_id))
    return {"ok": True}


@router.get("/api/foods/favorites", tags=["Nutrition"], summary="Favourite foods, grouped by category")
def list_favorites(user: str):
    """Most used first inside each category. `categories` lists the categories in use, for pickers."""
    check_user(user)
    rows = q("""SELECT f.* FROM food_favorites v JOIN foods f ON f.id = v.food_id WHERE v.user = ?
                ORDER BY v.category COLLATE NOCASE, f.name COLLATE NOCASE""", (user,))
    foods = sorted((food_with_usage(r, user) for r in rows), key=lambda f: (f["category"].lower(), -f["times"]))
    return {"categories": sorted({f["category"] for f in foods if f["category"]}, key=str.lower), "foods": foods}


@router.get("/api/nutrition/suggestions", tags=["Nutrition"], summary="What you usually eat at this meal")
def meal_suggestions(user: str, meal: str, day: str | None = None, limit: int = 8):
    """Foods this person logged most often at this meal in the last 90 days, with the usual amount (the most
    frequent one). Foods already logged in that meal on `day` are left out."""
    check_user(user)
    if meal not in MEALS:
        raise HTTPException(422, f"meal must be one of {', '.join(MEALS)}")
    since = (datetime.now(UTC) - timedelta(days=90)).date().isoformat()
    taken = {r["food_id"] for r in q("SELECT food_id FROM food_logs WHERE user = ? AND day = ? AND meal = ?",
                                     (user, day, meal))} if day else set()
    rows = q("""SELECT food_id, COUNT(*) AS n, MAX(id) AS last FROM food_logs WHERE user = ? AND meal = ? AND day >= ?
                GROUP BY food_id ORDER BY n DESC, last DESC""", (user, meal, since))
    out = []
    for r in rows:
        if r["food_id"] in taken:
            continue
        usual = q1("""SELECT grams FROM food_logs WHERE user = ? AND meal = ? AND food_id = ?
                      GROUP BY grams ORDER BY COUNT(*) DESC, MAX(id) DESC LIMIT 1""", (user, meal, r["food_id"]))
        f = food_with_usage(q1("SELECT * FROM foods WHERE id = ?", (r["food_id"],)), user)
        out.append({**f, "times_at_meal": r["n"], "usual_grams": usual["grams"]})
        if len(out) >= limit:
            break
    return out


class RecipeItem(BaseModel):
    food_id: int
    grams: float = Field(gt=0, le=10000)


class RecipeIn(BaseModel):
    user: str
    name: str = Field(min_length=1, max_length=120)
    items: list[RecipeItem] = Field(min_length=1, max_length=40)
    cooked_g: float | None = Field(None, gt=0, le=20000,
                                   description="Weight of the finished dish; default = sum of the ingredients")
    serving_g: float | None = Field(None, gt=0, le=5000, description="Usual portion")


def save_recipe(rid, body):
    total = sum(i.grams for i in body.items)
    weight = body.cooked_g or total
    sums = dict.fromkeys(NUTRIENTS, 0.0)
    known = dict.fromkeys(NUTRIENTS, True)
    for i in body.items:
        f = q1("SELECT * FROM foods WHERE id = ?", (i.food_id,))
        if not f:
            raise HTTPException(422, f"Unknown food {i.food_id}")
        if f["id"] == rid or q1("SELECT 1 FROM recipe_items WHERE recipe_id = ? AND food_id = ?", (i.food_id, rid)):
            raise HTTPException(422, "A recipe cannot contain itself")
        for n in NUTRIENTS:
            if f[n] is None:
                known[n] = False
            else:
                sums[n] += f[n] * i.grams / 100
    per100 = {n: (round(sums[n] * 100 / weight, 2) if known[n] else None) for n in NUTRIENTS}
    ex("""UPDATE foods SET name = ?, kcal = ?, protein = ?, carbs = ?, fat = ?, fiber = ?, sugar = ?, salt = ?,
                          serving_g = ?, cooked_g = ?, updated_at = ? WHERE id = ?""",
       (body.name.strip(), min(per100["kcal"] or 0, 900), per100["protein"] or 0, per100["carbs"] or 0, per100["fat"] or 0,
        per100["fiber"], per100["sugar"], per100["salt"], body.serving_g, body.cooked_g, now(), rid))
    ex("DELETE FROM recipe_items WHERE recipe_id = ?", (rid,))
    for pos, i in enumerate(body.items):
        ex("INSERT INTO recipe_items(recipe_id, position, food_id, grams) VALUES (?,?,?,?)", (rid, pos, i.food_id, i.grams))
    return recipe_full(rid, body.user)


def recipe_full(rid, user=None):
    f = q1("SELECT * FROM foods WHERE id = ? AND source = 'recipe'", (rid,))
    if not f:
        raise HTTPException(404, "Recipe not found")
    f["items"] = q("""SELECT r.food_id, r.grams, f.name, f.brand, f.unit, f.kcal, f.protein, f.carbs, f.fat
                      FROM recipe_items r JOIN foods f ON f.id = r.food_id WHERE r.recipe_id = ? ORDER BY r.position""", (rid,))
    return food_with_usage(f, user)


@router.post("/api/recipes", tags=["Nutrition"], summary="Create a recipe")
def create_recipe(body: RecipeIn):
    """A recipe is a food (source `recipe`) whose values per 100 g come from its ingredients and the finished
    weight. Log it like any food. Editing it changes past entries too, like editing a food."""
    check_user(body.user)
    with _lock:
        rid = ex("INSERT INTO foods(source, name, unit, created_by, updated_at) VALUES ('recipe', ?, 'g', ?, ?)",
                 (body.name.strip(), body.user, now()))
        return save_recipe(rid, body)


@router.get("/api/recipes/{rid}", tags=["Nutrition"], summary="A recipe with its ingredients")
def get_recipe(rid: int, user: str | None = None):
    return recipe_full(rid, user)


@router.put("/api/recipes/{rid}", tags=["Nutrition"], summary="Change a recipe")
def update_recipe(rid: int, body: RecipeIn):
    check_user(body.user)
    recipe_full(rid)
    with _lock:
        return save_recipe(rid, body)


def close(a, b, limit):
    """Levenshtein distance of a and b is at most `limit` (small strings, early exit)."""
    if abs(len(a) - len(b)) > limit:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return False
        prev = cur
    return prev[-1] <= limit


def word_match(w, tokens, hay):
    """How well one typed word matches a food: 1 exact, 0.9 start of a word, 0.75 inside, 0.6 typo, 0 none."""
    if w in tokens:
        return 1.0
    if any(tk.startswith(w) for tk in tokens):
        return 0.9
    if len(w) >= 3 and w in hay:
        return 0.75
    limit = 1 if len(w) <= 6 else 2
    if len(w) >= 4 and any(close(w, tk[:len(w) + limit], limit) or close(w, tk, limit) for tk in tokens):
        return 0.6
    return 0.0


def rank_foods(term, user, online_ids=()):
    """Forgiving and relevant: every typed word is matched on its own (start of a word, inside a word, one or
    two typos), words may be split or joined ('yo pro' finds 'YoPro'), and foods matching most of the words
    still show. Then: what you eat most, the plain food ('Banana') before products that merely contain the
    word, exact and leading matches first, short names before long ones."""
    t = norm(term.strip())
    words = t.split()
    joined = t.replace(" ", "")
    fav_ids = {r["food_id"] for r in q("SELECT food_id FROM food_favorites WHERE user = ?", (user,))} if user else set()
    uses = {r["food_id"]: r["n"] for r in q("SELECT food_id, COUNT(*) AS n FROM food_logs WHERE user = ? GROUP BY food_id",
                                            (user,))} if user else {}
    scored = []
    for f in q("SELECT * FROM foods"):
        name, hay = norm(f["name"]), norm(f"{f['name']} {f['brand']} {f['aliases']}")
        tokens = [x for x in "".join(c if c.isalnum() else " " for c in hay).split() if x]
        squashed = "".join(tokens)
        if len(joined) >= 4 and joined in squashed:
            coverage = 1.0  # 'yo pro manga' vs 'YoPro Manga', 'peitofrango' vs 'peito frango'
        else:
            coverage = sum(word_match(w, tokens, hay) for w in words) / max(len(words), 1)
        if coverage < 0.5 and f["id"] not in online_ids:
            continue
        first = name.split()[0] if name else ""
        score = coverage * 100
        if name == t:
            score += 100
        elif name.startswith(t + " ") or first == t:
            score += 70
        elif name.startswith(t):
            score += 55
        elif any(w == t for w in norm(f["aliases"]).split()):
            score += 60
        elif f" {t}" in f" {name}":
            score += 30
        score += {"generic": 25, "custom": 15, "recipe": 20}.get(f["source"], 0)
        if (f["barcode"] or "").startswith("560"):  # GS1 prefix of Portugal: what is on the shelf here
            score += 8
        if fav_ids and f["id"] in fav_ids:
            score += 40
        score += min(uses.get(f["id"], 0) * 20, 80)  # habits win after a few uses
        score -= len(name) / 8
        scored.append((score, {**f, "uses": uses.get(f["id"], 0)}))
    scored.sort(key=lambda x: -x[0])
    return [f for _, f in scored]


# Open Food Facts allows 10 searches per minute per IP. The app searches it by itself while you type (after a
# pause), so the Pi keeps a budget of 8 per minute shared by everyone, and remembers each term for an hour.
_off_calls: list[float] = []
_off_cache: dict[str, tuple[float, list[int]]] = {}


def off_query(term, strict=True):
    """The typed words as a query where each one may match the name or the brand: plain text only searches names, so
    'milbona high protein natural' found nothing. Brands are raw tags ('xx:milbona', 'xx:Milbona'), hence wildcards in
    both cases. The index minds accents, so 'pao' also tries the spelling seen in our own foods ('pão').
    `strict` wants every word; otherwise any of them, and our own ranking sorts it out."""
    words = "".join(c if c.isalnum() else " " for c in term.lower()).split()
    words = ([w for w in words if len(w) > 1] or words)[:6]
    if not words:
        return ""
    spellings: dict[str, set[str]] = {}
    for f in q("SELECT name FROM foods"):
        for w in "".join(c if c.isalnum() else " " for c in f["name"].lower()).split():
            if w != norm(w):
                spellings.setdefault(norm(w), set()).add(w)
    parts = []
    for w in words:
        ways = [w, *sorted(spellings.get(w, ()))[:2]]
        if len(w) > 2:
            ways += [f"brands:*{w}*", f"brands:*{w.capitalize()}*"]
        parts.append("(" + " OR ".join(ways) + ")")
    return (" " if strict else " OR ").join(parts)


def off_search(term, strict=True):
    """Foods found online for a term, cached here; their ids."""
    import urllib.parse
    query = off_query(term, strict)
    if not query:
        return []
    foods = [off_to_food(p) for p in search_products(off_get_json(OFF_SEARCH.format(q=urllib.parse.quote(query))))[:24]]
    return [upsert_food(f)["id"] for f in foods if f]


def off_allowed():
    t = time.time()
    _off_calls[:] = [x for x in _off_calls if t - x < 60]
    if len(_off_calls) >= 8:
        return False
    _off_calls.append(t)
    return True


@router.get("/api/foods", tags=["Nutrition"], summary="Search foods (local, optionally Open Food Facts)")
def search_foods(term: str = Query("", alias="q", max_length=80), user: str | None = None, online: bool = False,
                 limit: int = 30):
    """Without `q`: this person's most used foods. With `q`: local matches ranked by relevance (built-in generic
    foods and your own first, accent-insensitive, English names work too).
    `online=true` also searches Open Food Facts, by name and brand, and caches the products. Upstream allows 10
    searches per minute: the Pi keeps itself to 8 per minute and reuses a term's results for an hour; past the
    budget it answers with local results only."""
    if user:
        check_user(user)
    found = []
    key = norm(term.strip())
    if online and key:
        cached = _off_cache.get(key)
        if cached and time.time() - cached[0] < 3600:
            found = cached[1]
        elif off_allowed():
            try:
                found = off_search(term)
                if len(found) < 3 and " " in key and off_allowed():
                    off_search(term, strict=False)  # one odd word emptied it: these show only if most words match
                _off_cache[key] = (time.time(), found)
            except Exception as e:  # noqa: BLE001  network errors must not break local search
                raise HTTPException(502, f"Open Food Facts search is not answering right now ({e})") from e
    if term.strip():
        rows = rank_foods(term, user, found)
    else:
        rows = q("""SELECT f.*, COUNT(l.id) AS uses FROM foods f JOIN food_logs l ON l.food_id = f.id AND l.user = ?
                    GROUP BY f.id ORDER BY MAX(l.id) DESC LIMIT ?""", (user, limit))
    return [food_with_usage(r, user) for r in rows[:limit]]


@router.get("/api/foods/barcode/{code}", tags=["Nutrition"], summary="Look up a barcode")
def food_by_barcode(code: str, user: str | None = None, refresh: bool = False):
    """Local cache first, then Open Food Facts. 404 if nobody knows the product (create it by hand then)."""
    if not code.isdigit() or not 6 <= len(code) <= 14:
        raise HTTPException(422, "A barcode is 6 to 14 digits")
    local = q1("SELECT * FROM foods WHERE barcode = ?", (code,))
    if local and not refresh:
        return food_with_usage(local, user)
    try:
        data = off_get_json(OFF_PRODUCT.format(code=code))
    except Exception as e:  # noqa: BLE001
        if local:
            return food_with_usage(local, user)
        raise HTTPException(502, f"Open Food Facts did not answer: {e}") from e
    f = off_to_food({**(data.get("product") or {}), "code": code}) if data.get("status") in (1, "success") else None
    if not f:
        raise HTTPException(404, "Product not found or without nutrition data")
    return food_with_usage(upsert_food(f), user)


@router.post("/api/foods", tags=["Nutrition"], summary="Create a food by hand")
def create_food(body: FoodIn):
    if body.barcode and q1("SELECT id FROM foods WHERE barcode = ?", (body.barcode,)):
        raise HTTPException(409, "A food with that barcode exists")
    data = body.model_dump(exclude={"user"})
    data.update(source="custom", created_by=body.user, updated_at=now())
    fid = ex(f"INSERT INTO foods({', '.join(data)}) VALUES ({', '.join('?' * len(data))})", list(data.values()))
    return q1("SELECT * FROM foods WHERE id = ?", (fid,))


@router.patch("/api/foods/{food_id}", tags=["Nutrition"], summary="Edit a food")
def patch_food(food_id: int, body: FoodPatch):
    if not q1("SELECT id FROM foods WHERE id = ?", (food_id,)):
        raise HTTPException(404)
    fields = body.model_dump(exclude_none=True)
    if fields:
        fields["updated_at"] = now()
        ex(f"UPDATE foods SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?", (*fields.values(), food_id))
    return q1("SELECT * FROM foods WHERE id = ?", (food_id,))


class EntryIn(BaseModel):
    user: str
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Local date, YYYY-MM-DD")
    meal: Meal = "snack"
    food_id: int
    grams: float = Field(gt=0, le=5000, description="Grams, or ml for liquids")


class EntryPatch(BaseModel):
    grams: float | None = Field(None, gt=0, le=5000)
    meal: Meal | None = None


class CopyIn(BaseModel):
    user: str
    from_day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    to_day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    meal: Meal | None = Field(None, description="Only this meal; all meals if omitted")
    to_user: str | None = Field(None, description="Copy into another person's log (a meal you ate together)")
    factor: float = Field(1.0, gt=0, le=5, description="Portion: 0.8 = they ate 80% of your amounts")


class Goals(BaseModel):
    kcal: float | None = Field(None, ge=0, le=10000)
    protein: float | None = Field(None, ge=0, le=1000)
    carbs: float | None = Field(None, ge=0, le=2000)
    fat: float | None = Field(None, ge=0, le=1000)


def entry_rows(user, day):
    return q("""SELECT l.id, l.meal, l.grams, l.food_id, l.source, f.name, f.brand, f.unit, f.kcal, f.protein, f.carbs,
                       f.fat, f.fiber, f.sugar, f.salt, f.serving_g, f.serving_label
                FROM food_logs l JOIN foods f ON f.id = l.food_id WHERE l.user = ? AND l.day = ? ORDER BY l.id""",
             (user, day))


def scaled(row):
    k = row["grams"] / 100
    return {n: (round(row[n] * k, 1) if row[n] is not None else None) for n in NUTRIENTS}


@router.get("/api/nutrition/day", tags=["Nutrition"], summary="One person's food for one day")
def nutrition_day(user: str, day: str):
    check_user(user)
    meals = {m: [] for m in MEALS}
    totals = dict.fromkeys(NUTRIENTS, 0.0)
    for r in entry_rows(user, day):
        s = scaled(r)
        meals[r["meal"]].append({"id": r["id"], "food_id": r["food_id"], "name": r["name"], "brand": r["brand"],
                                 "unit": r["unit"], "grams": r["grams"], **s})
        for n in NUTRIENTS:
            totals[n] += s[n] or 0
    goals = q1("SELECT kcal, protein, carbs, fat FROM nutrition_goals WHERE user = ?", (user,)) or {}
    return {"user": user, "day": day, "meals": meals, "totals": {k: round(v, 1) for k, v in totals.items()}, "goals": goals}


@router.post("/api/nutrition/entries", tags=["Nutrition"], summary="Log a food")
def add_entry(body: EntryIn):
    check_user(body.user)
    if not q1("SELECT id FROM foods WHERE id = ?", (body.food_id,)):
        raise HTTPException(404, "Unknown food")
    ex("INSERT INTO food_logs(user, day, meal, food_id, grams, logged_at) VALUES (?,?,?,?,?,?)",
       (body.user, body.day, body.meal, body.food_id, body.grams, now()))
    return nutrition_day(body.user, body.day)


@router.patch("/api/nutrition/entries/{eid}", tags=["Nutrition"], summary="Change grams or meal of a logged food")
def patch_entry(eid: int, body: EntryPatch):
    e = q1("SELECT user, day FROM food_logs WHERE id = ?", (eid,))
    if not e:
        raise HTTPException(404)
    for k, v in body.model_dump(exclude_none=True).items():
        ex(f"UPDATE food_logs SET {k} = ? WHERE id = ?", (v, eid))
    return nutrition_day(e["user"], e["day"])


@router.delete("/api/nutrition/entries/{eid}", tags=["Nutrition"], summary="Remove a logged food")
def delete_entry(eid: int):
    e = q1("SELECT user, day FROM food_logs WHERE id = ?", (eid,))
    if not e:
        raise HTTPException(404)
    ex("DELETE FROM food_logs WHERE id = ?", (eid,))
    return nutrition_day(e["user"], e["day"])


@router.post("/api/nutrition/copy", tags=["Nutrition"], summary="Repeat a meal or a whole day")
def copy_entries(body: CopyIn):
    """Repeat a meal or a day, for yourself or for the other person (`to_user`, with `factor` for their portion).
    Returns the target person's day."""
    check_user(body.user)
    target = body.to_user or body.user
    check_user(target)
    where, args = "user = ? AND day = ?", [body.user, body.from_day]
    if body.meal:
        where += " AND meal = ?"
        args.append(body.meal)
    rows = q(f"SELECT meal, food_id, grams FROM food_logs WHERE {where} ORDER BY id", args)
    with _lock:
        for r in rows:
            ex("INSERT INTO food_logs(user, day, meal, food_id, grams, logged_at) VALUES (?,?,?,?,?,?)",
               (target, body.to_day, r["meal"], r["food_id"], round(r["grams"] * body.factor, 1), now()))
    return nutrition_day(target, body.to_day)


# ---------- saved meals ----------
# A meal you eat often (or cooked together): a named list of foods with grams. Shared ones show for everyone.

class MealItem(BaseModel):
    food_id: int
    grams: float = Field(gt=0, le=10000)


class MealIn(BaseModel):
    user: str
    name: str = Field(min_length=1, max_length=80)
    shared: bool = Field(True, description="Everyone in the house sees it; false keeps it to you")
    items: list[MealItem] = Field([], max_length=40)
    from_day: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Take the items from your log")
    from_meal: Meal | None = Field(None, description="With `from_day`: that meal's entries become the items")


class MealLog(BaseModel):
    user: str
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    meal: Meal
    factor: float = Field(1.0, gt=0, le=5, description="Portion of the saved amounts")


def meal_full(mid):
    m = q1("SELECT * FROM meals WHERE id = ?", (mid,))
    if not m:
        raise HTTPException(404, "Meal not found")
    m["shared"] = bool(m["shared"])
    m["items"] = q("""SELECT i.food_id, i.grams, f.name, f.brand, f.unit, f.kcal, f.protein, f.carbs, f.fat
                      FROM meal_items i JOIN foods f ON f.id = i.food_id WHERE i.meal_id = ? ORDER BY i.position""", (mid,))
    m["totals"] = {k: round(sum((i[k] or 0) * i["grams"] / 100 for i in m["items"]), 1)
                   for k in ("kcal", "protein", "carbs", "fat")}
    return m


def meal_items_from(body: MealIn):
    if body.from_day and body.from_meal:
        rows = q("SELECT food_id, grams FROM food_logs WHERE user = ? AND day = ? AND meal = ? ORDER BY id",
                 (body.user, body.from_day, body.from_meal))
        return [MealItem(**r) for r in rows]
    return body.items


def save_meal(mid, body: MealIn):
    items = meal_items_from(body)
    if not items:
        raise HTTPException(422, "A meal needs at least one food")
    ex("DELETE FROM meal_items WHERE meal_id = ?", (mid,))
    for pos, i in enumerate(items):
        if not q1("SELECT id FROM foods WHERE id = ?", (i.food_id,)):
            raise HTTPException(422, f"Unknown food {i.food_id}")
        ex("INSERT INTO meal_items(meal_id, position, food_id, grams) VALUES (?,?,?,?)", (mid, pos, i.food_id, i.grams))
    ex("UPDATE meals SET name = ?, shared = ? WHERE id = ?", (body.name.strip(), int(body.shared), mid))
    return meal_full(mid)


@router.get("/api/meals", tags=["Nutrition"], summary="Saved meals: yours and the shared ones")
def list_meals(user: str):
    """Your meals and everyone's shared meals, the ones you log most first."""
    check_user(user)
    rows = q("""SELECT m.id, (SELECT COUNT(*) FROM food_logs l WHERE l.user = ? AND l.source = 'meal:' || m.id) AS uses
                FROM meals m WHERE m.created_by = ? OR m.shared = 1 ORDER BY uses DESC, m.name COLLATE NOCASE""",
             (user, user))
    return [{**meal_full(r["id"]), "uses": r["uses"]} for r in rows]


@router.post("/api/meals", tags=["Nutrition"], summary="Save a meal (from foods or from a logged meal)")
def create_meal(body: MealIn):
    check_user(body.user)
    with _lock:
        mid = ex("INSERT INTO meals(name, created_by, shared, created_at) VALUES (?,?,?,?)",
                 (body.name.strip(), body.user, int(body.shared), now()))
        try:
            return save_meal(mid, body)
        except HTTPException:
            ex("DELETE FROM meals WHERE id = ?", (mid,))
            raise


@router.put("/api/meals/{mid}", tags=["Nutrition"], summary="Change a saved meal")
def update_meal(mid: int, body: MealIn):
    check_user(body.user)
    meal_full(mid)
    with _lock:
        return save_meal(mid, body)


@router.delete("/api/meals/{mid}", tags=["Nutrition"], summary="Delete a saved meal")
def delete_meal(mid: int):
    ex("DELETE FROM meals WHERE id = ?", (mid,))
    return {"ok": True}


@router.post("/api/meals/{mid}/log", tags=["Nutrition"], summary="Log a saved meal")
def log_meal(mid: int, body: MealLog):
    """Adds every food of the meal to the log (grams x `factor`). Entries keep `source` `meal:<id>`, which
    orders the meal list by use. Returns the day."""
    check_user(body.user)
    m = meal_full(mid)
    with _lock:
        for i in m["items"]:
            ex("INSERT INTO food_logs(user, day, meal, food_id, grams, logged_at, source) VALUES (?,?,?,?,?,?,?)",
               (body.user, body.day, body.meal, i["food_id"], round(i["grams"] * body.factor, 1), now(), f"meal:{mid}"))
    return nutrition_day(body.user, body.day)


@router.get("/api/nutrition/goals", tags=["Nutrition"], response_model=Goals, summary="Daily goals")
def get_goals(user: str):
    check_user(user)
    return q1("SELECT kcal, protein, carbs, fat FROM nutrition_goals WHERE user = ?", (user,)) or {}


@router.put("/api/nutrition/goals", tags=["Nutrition"], response_model=Goals, summary="Set daily goals")
def put_goals(user: str, body: Goals):
    check_user(user)
    ex("""INSERT INTO nutrition_goals(user, kcal, protein, carbs, fat) VALUES (?,?,?,?,?)
          ON CONFLICT(user) DO UPDATE SET kcal = excluded.kcal, protein = excluded.protein,
                                          carbs = excluded.carbs, fat = excluded.fat""",
       (user, body.kcal, body.protein, body.carbs, body.fat))
    return get_goals(user)


@router.get("/api/nutrition/history", tags=["Nutrition"], summary="Daily totals over a period")
def nutrition_history(user: str, days: int = Query(30, ge=1, le=400),
                      until: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """Totals per logged day for the `days` days ending on `until` (default today, local dates), oldest first.
    Days with nothing logged are left out."""
    check_user(user)
    end = date.fromisoformat(until) if until else datetime.now(UTC).astimezone().date()
    since = (end - timedelta(days=days - 1)).isoformat()
    rows = q("""SELECT l.day, SUM(f.kcal * l.grams / 100) AS kcal, SUM(f.protein * l.grams / 100) AS protein,
                       SUM(f.carbs * l.grams / 100) AS carbs, SUM(f.fat * l.grams / 100) AS fat
                FROM food_logs l JOIN foods f ON f.id = l.food_id WHERE l.user = ? AND l.day >= ? AND l.day <= ?
                GROUP BY l.day ORDER BY l.day""", (user, since, end.isoformat()))
    return [{k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items()} for r in rows]
