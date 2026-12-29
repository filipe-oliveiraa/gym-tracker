import importlib
import sys
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient


def fresh_app():
    """Import the app from scratch, so module state (database connection, caches) follows this test's env."""
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]
    return importlib.import_module("app.main")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GYM_USERS", "Alex,Sam")
    monkeypatch.setenv("CATALOG_DB", str(tmp_path / "no-catalogue.db"))
    return TestClient(fresh_app().app)


@pytest.fixture(scope="session")
def catalog_file(tmp_path_factory):
    """The real food catalogue, built once like the image does."""
    from app import foodsearch
    path = tmp_path_factory.mktemp("catalog") / "catalog.db"
    assert foodsearch.build(path) > 50000
    return path


@pytest.fixture()
def shop(tmp_path, monkeypatch, catalog_file):
    """The app with the real catalogue, and no internet."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GYM_USERS", "Alex,Sam")
    monkeypatch.setenv("CATALOG_DB", str(catalog_file))
    c = TestClient(fresh_app().app)
    from app import nutrition

    def offline(url):
        raise OSError("offline")
    monkeypatch.setattr(nutrition, "off_get_json", offline)
    return c


def ex_id(c, name):
    return next(e["id"] for e in c.get("/api/exercises").json() if e["name"] == name)


def log(c, user, exercise, sets):
    w = c.post("/api/workouts", json={"user": user}).json()
    w = c.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": exercise}).json()
    for i, (kg, reps) in enumerate(sets):
        if i >= len(w["exercises"][0]["sets"]):
            w = c.post("/api/sets", json={"workout_id": w["id"], "exercise_id": exercise}).json()
        sid = w["exercises"][0]["sets"][i]["id"]
        r = c.patch(f"/api/sets/{sid}", json={"weight": kg, "reps": reps, "done": True}).json()
    c.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    return w["id"], r


def test_index_and_health(client):
    assert client.get("/healthz").json() == {"ok": True}
    html = client.get("/").text
    assert "static/app.js?v=" in html and "?v=1" not in html
    assert client.get("/manifest.webmanifest").status_code == 200
    assert "immutable" in client.get("/static/app.js").headers["cache-control"]


def test_config_ingress_user(client):
    assert client.get("/api/config").json()["ingress_user"] is None
    r = client.get("/api/config", headers={"X-Remote-User-Display-Name": "Sam Goncalves"}).json()
    assert r["ingress_user"] == "Sam"


def test_prefill_records_and_stats(client):
    bench = ex_id(client, "Bench Press")
    _, r1 = log(client, "Alex", bench, [(80, 8), (80, 7)])
    assert r1["prs"] == []  # first time is not a record
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bench}).json()
    sets = w["exercises"][0]["sets"]
    assert [(s["weight"], s["reps"]) for s in sets] == [(80, 8), (80, 7)]  # pre-filled from last time
    r = client.patch(f"/api/sets/{sets[0]['id']}", json={"weight": 85, "reps": 8, "done": True}).json()
    assert r["prs"] == ["weight", "e1rm"]
    fin = client.patch(f"/api/workouts/{w['id']}", json={"finish": True}).json()
    assert len(fin["exercises"][0]["sets"]) == 1  # unticked set dropped
    st = client.get(f"/api/exercises/{bench}/stats", params={"user": "Alex"}).json()
    assert st["prs"]["weight"]["value"] == 85 and len(st["sessions"]) == 2
    # Sam's data is separate
    assert client.get(f"/api/exercises/{bench}/stats", params={"user": "Sam"}).json()["sessions"] == []
    summ = client.get("/api/summary", params={"user": "Alex"}).json()
    assert summ["total"] == 2 and summ["recent_prs"][0]["name"] == "Bench Press"
    assert "Bench Press,1,85.0,8" in client.get("/api/export.csv", params={"user": "Alex"}).text


def test_routine_start_and_empty_finish(client):
    squat = ex_id(client, "Squat")
    r = client.post("/api/routines", json={"user": "Sam", "name": "Legs",
                                           "items": [{"exercise_id": squat, "sets": 4, "reps": 6, "rest_s": 180}]}).json()
    w = client.post("/api/workouts", json={"user": "Sam", "routine_id": r["id"]}).json()
    assert w["name"] == "Legs" and len(w["exercises"][0]["sets"]) == 4
    assert w["exercises"][0]["sets"][0]["reps"] == 6 and w["exercises"][0]["rest_s"] == 180
    # starting again returns the active one instead of a second workout
    assert client.post("/api/workouts", json={"user": "Sam"}).json()["id"] == w["id"]
    assert client.patch(f"/api/workouts/{w['id']}", json={"finish": True}).json() == {"deleted": True}


def test_validation(client):
    assert client.post("/api/workouts", json={"user": "Mallory"}).status_code == 400
    assert client.post("/api/exercises", json={"name": "bench press"}).json()["name"] == "Bench Press"


def test_bodyweight_rep_records(client):
    pull = ex_id(client, "Pull-up")
    _, r = log(client, "Alex", pull, [(0, 8)])
    assert r["prs"] == []
    _, r = log(client, "Alex", pull, [(0, 10)])
    assert r["prs"] == ["reps"]
    _, r = log(client, "Alex", pull, [(10, 5)])  # first weighted set is not a record
    assert r["prs"] == []
    st = client.get(f"/api/exercises/{pull}/stats", params={"user": "Alex"}).json()
    assert st["prs"]["reps"]["value"] == 10 and st["prs"]["weight"]["value"] == 10
    assert st["sessions"][1]["best_reps"] == 10
    rec = client.get("/api/summary", params={"user": "Alex"}).json()["recent_prs"]
    assert any(p["kind"] == "reps" and p["value"] == 10 for p in rec)


def test_notes_saved(client):
    w = client.post("/api/workouts", json={"user": "Sam"}).json()
    r = client.patch(f"/api/workouts/{w['id']}", json={"notes": "Shoulder felt tight"}).json()
    assert r["notes"] == "Shoulder felt tight"


def test_migrations_and_backup_snapshot(client, tmp_path):
    import sqlite3

    from app import backup, db
    bench = ex_id(client, "Bench Press")
    log(client, "Alex", bench, [(60, 5)])
    conn = sqlite3.connect(tmp_path / "gym.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.MIGRATIONS[-1][0]
    assert backup.main() == 0
    snap = sqlite3.connect(tmp_path / "gym-snapshot.db")
    assert snap.execute("SELECT COUNT(*) FROM sets WHERE done = 1").fetchone()[0] == 1


# ---------- bulk data ----------

def notes_payload(dry_run=True, batch="notes-2026"):
    return {"batch": batch, "dry_run": dry_run, "workouts": [
        {"user": "Alex", "key": "2026-03-02", "started_at": "2026-03-02T19:00:00", "duration_min": 70, "name": "Push",
         "notes": "from notes", "exercises": [
             {"name": "bench press", "sets": [{"weight": 70, "reps": 8}, {"weight": 70, "reps": 7}]},
             {"name": "Cable Fly Low", "muscle": "Chest", "equipment": "Cable", "sets": [{"weight": 15, "reps": 12}]},
             {"name": "Bench Press", "sets": [{"weight": 60, "reps": 10}]}]},
        {"user": "Alex", "key": "2026-03-05", "started_at": "2026-03-05T19:00:00+00:00",
         "exercises": [{"name": "Pull-up", "sets": [{"weight": 0, "reps": 9}]}]},
    ]}


def test_import_dry_run_writes_nothing(client, tmp_path):
    r = client.post("/api/import", json=notes_payload()).json()
    assert r["dry_run"] and r["workouts_created"] == 2 and r["sets_created"] == 5
    assert r["new_exercises"] == ["Cable Fly Low"] and r["snapshot"] is None
    assert client.get("/api/workouts", params={"user": "Alex"}).json() == []
    assert not list(tmp_path.glob("pre-*.db"))


def test_import_write_idempotent_and_visible(client, tmp_path):
    r = client.post("/api/import", json=notes_payload(dry_run=False)).json()
    assert r["workouts_created"] == 2 and r["snapshot"] and (tmp_path / r["snapshot"]).exists()
    hist = client.get("/api/workouts", params={"user": "Alex"}).json()
    assert [w["source"] for w in hist] == ["import", "import"]
    push = next(w for w in hist if w["name"] == "Push")
    assert push["sets"] == 4 and push["exercise_names"] == ["Bench Press", "Cable Fly Low"]  # same exercise merged
    assert push["ended_at"] > push["started_at"]
    again = client.post("/api/import", json=notes_payload(dry_run=False)).json()
    assert again["workouts_created"] == 0 and sorted(again["skipped_existing_keys"]) == ["2026-03-02", "2026-03-05"]
    bench = ex_id(client, "Bench Press")
    st = client.get(f"/api/exercises/{bench}/stats", params={"user": "Alex"}).json()
    assert st["prs"]["weight"]["value"] == 70
    # a set logged in the app afterwards pre-fills from the imported history and can beat it
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bench}).json()
    assert w["exercises"][0]["previous"][0] == {"weight": 70, "reps": 8, "reps_r": None, "kind": "normal", "target_rir": None,
                                                "rir": None}


def test_import_validation(client):
    bad = notes_payload()
    bad["workouts"][1]["key"] = "2026-03-02"
    assert client.post("/api/import", json=bad).status_code == 422
    bad = notes_payload()
    bad["workouts"][0]["user"] = "Mallory"
    assert client.post("/api/import", json=bad).status_code == 400
    bad = notes_payload(batch="has spaces")
    assert client.post("/api/import", json=bad).status_code == 422
    bad = notes_payload()
    bad["workouts"][0]["exercises"][0]["sets"][0]["reps"] = 0
    assert client.post("/api/import", json=bad).status_code == 422


def test_batches_and_undo(client):
    bench = ex_id(client, "Bench Press")
    log(client, "Alex", bench, [(80, 5)])  # logged in the app, must survive the undo
    client.post("/api/import", json=notes_payload(dry_run=False))
    b = client.get("/api/import/batches").json()
    assert len(b) == 1 and b[0]["batch"] == "notes-2026" and b[0]["workouts"] == 2
    assert b[0]["imported_users"] == ["Alex"] and b[0]["last"] == "2026-03-05T19:00:00+00:00"
    dry = client.post("/api/import/undo", json={"batch": "notes-2026"}).json()
    assert dry["dry_run"] and dry["workouts_deleted"] == 2 and dry["sets_deleted"] == 5
    assert dry["exercises_deleted"] == ["Cable Fly Low"]
    assert len(client.get("/api/workouts", params={"user": "Alex"}).json()) == 3
    done = client.post("/api/import/undo", json={"batch": "notes-2026", "dry_run": False}).json()
    assert done["snapshot"].startswith("pre-undo-notes-2026")
    left = client.get("/api/workouts", params={"user": "Alex"}).json()
    assert [w["source"] for w in left] == ["app"]
    assert all(e["name"] != "Cable Fly Low" for e in client.get("/api/exercises").json())
    assert client.post("/api/import/undo", json={"batch": "notes-2026"}).status_code == 404


def test_export_json(client):
    bench = ex_id(client, "Bench Press")
    log(client, "Alex", bench, [(80, 5), (80, 4)])
    log(client, "Sam", bench, [(40, 10)])
    client.post("/api/import", json=notes_payload(dry_run=False))
    allx = client.get("/api/export.json").json()
    assert allx["users"] == ["Alex", "Sam"] and len(allx["workouts"]) == 4
    f = client.get("/api/export.json", params={"user": "Alex", "since": "2026-03-04T00:00:00Z"}).json()
    assert {w["source"] for w in f["workouts"]} == {"import", "app"} and len(f["workouts"]) == 2
    app_w = next(w for w in f["workouts"] if w["source"] == "app")
    sets = [{"weight": 80, "reps": r, "reps_r": None, "kind": "normal", "rir": None} for r in (5, 4)]
    assert app_w["exercises"] == [{"name": "Bench Press", "variant": "", "note": "", "sets": sets}]
    assert client.get("/api/export.json", params={"user": "Mallory"}).status_code == 400


def test_migration_from_v2_keeps_data(tmp_path):
    import sqlite3

    from app import db
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA)
    old.execute("PRAGMA user_version = 2")
    old.execute("INSERT INTO workouts(user, name, started_at, ended_at) VALUES ('Alex', 'Old', '2026-01-01', '2026-01-01')")
    old.commit()
    old.close()
    conn = db.connect(path)
    row = conn.execute("SELECT name, source, import_key FROM workouts").fetchone()
    assert tuple(row) == ("Old", "app", None)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.MIGRATIONS[-1][0]


def test_openapi_schema_is_committed(client):
    """docs/openapi.json must match the code. Regenerate with: python tools/gen_openapi.py"""
    import json
    from pathlib import Path
    committed = json.loads((Path(__file__).parent.parent / "docs" / "openapi.json").read_text())
    live = client.get("/api/openapi.json").json()
    assert live == committed, "API changed: run python tools/gen_openapi.py and commit docs/openapi.json"
    assert {"/api/import", "/api/import/undo", "/api/import/batches", "/api/export.json"} <= set(live["paths"])


def test_swagger_ui_is_local_and_ingress_aware(client):
    html = client.get("/api/docs").text
    assert '../static/vendor/swagger-ui/swagger-ui-bundle.js' in html and "cdn" not in html.lower()
    assert "url: 'openapi.json'" in html
    assert client.get("/static/vendor/swagger-ui/swagger-ui-bundle.js").status_code == 200
    assert "servers" not in client.get("/api/openapi.json").json()
    ing = client.get("/api/openapi.json", headers={"X-Ingress-Path": "/api/hassio_ingress/abc"}).json()
    assert ing["servers"] == [{"url": "/api/hassio_ingress/abc"}]



# ---------- load semantics: per dumbbell / per side, unilateral ----------

def test_seed_load_semantics(client):
    ex = {e["name"]: e for e in client.get("/api/exercises").json()}
    assert ex["Dumbbell Curl"]["weight_mode"] == "each" and ex["Dumbbell Curl"]["unilateral"] == 0
    assert ex["Bench Press"]["weight_mode"] == "total"
    assert ex["Bulgarian Split Squat"]["unilateral"] == 1 and ex["Bulgarian Split Squat"]["weight_mode"] == "each"
    assert ex["Single-Leg Press"]["unilateral"] == 1 and ex["Single-Leg Press"]["weight_mode"] == "total"


def test_unilateral_sets_left_right_records_and_volume(client):
    bss = ex_id(client, "Bulgarian Split Squat")
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bss}).json()
    e = w["exercises"][0]
    assert e["unilateral"] == 1 and e["weight_mode"] == "each" and e["sets"][0]["reps_r"] == 0
    sid = e["sets"][0]["id"]
    client.patch(f"/api/sets/{sid}", json={"weight": 20, "reps": 10, "reps_r": 8, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    hist = client.get("/api/workouts", params={"user": "Alex"}).json()
    assert hist[0]["volume"] == 20 * (10 + 8)
    # next time both sides are pre-filled; the weaker side decides records
    _, r = log(client, "Alex", bss, [(20, 9)])  # log() only sends reps, right side keeps the pre-fill (8)
    assert r["prs"] == []
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bss}).json()
    s = w["exercises"][0]["sets"][0]
    assert (s["reps"], s["reps_r"]) == (9, 8)
    r = client.patch(f"/api/sets/{s['id']}", json={"weight": 20, "reps": 10, "reps_r": 10, "done": True}).json()
    assert r["prs"] == ["e1rm"]
    st = client.get(f"/api/exercises/{bss}/stats", params={"user": "Alex"}).json()
    assert st["sessions"][0]["reps_left"] == 10 and st["sessions"][0]["reps_right"] == 8
    assert "reps_right" in client.get("/api/export.csv", params={"user": "Alex"}).text.splitlines()[0]


def test_each_mode_counts_twice_in_volume(client):
    curl = ex_id(client, "Dumbbell Curl")
    log(client, "Sam", curl, [(10, 12)])
    assert client.get("/api/workouts", params={"user": "Sam"}).json()[0]["volume"] == 240


def test_patch_exercise(client):
    leg = ex_id(client, "Leg Press")
    r = client.patch(f"/api/exercises/{leg}", json={"unilateral": True}).json()
    assert r["unilateral"] == 1 and r["weight_mode"] == "total"
    assert client.patch(f"/api/exercises/{leg}", json={"weight_mode": "both"}).status_code == 422
    assert client.patch(f"/api/exercises/{leg}", json={"name": "squat"}).status_code == 409
    assert client.patch("/api/exercises/99999", json={"unilateral": True}).status_code == 404


def test_import_unilateral(client):
    body = {"batch": "uni", "dry_run": False, "workouts": [{"user": "Alex", "key": "u1", "started_at": "2026-01-02T18:00:00",
             "exercises": [{"name": "Cossack Squat", "weight_mode": "each", "unilateral": True,
                            "sets": [{"weight": 8, "reps": 6, "reps_r": 5}]}]}]}
    assert client.post("/api/import", json=body).json()["new_exercises"] == ["Cossack Squat"]
    exp = client.get("/api/export.json", params={"user": "Alex"}).json()
    info = next(e for e in exp["exercises"] if e["name"] == "Cossack Squat")
    assert info["unilateral"] is True and info["weight_mode"] == "each"
    assert exp["workouts"][0]["exercises"][0]["sets"] == [{"weight": 8, "reps": 6, "reps_r": 5, "kind": "normal", "rir": None}]


# ---------- nutrition ----------

OFF_YOGURT = {"status": 1, "product": {"code": "5601234567890", "product_name_pt": "Iogurte grego natural",
              "brands": "Marca X, Outra", "product_quantity_unit": "g", "serving_quantity": "125",
              "serving_size": "1 pot (125 g)",
              "nutriments": {"energy-kcal_100g": 97, "proteins_100g": 9, "carbohydrates_100g": 4,
                             "fat_100g": 5, "sugars_100g": 4, "salt_100g": 0.1}}}


@pytest.fixture()
def off(client, monkeypatch):
    from app import nutrition
    calls = []

    def fake(url):
        calls.append(url)
        if "product/5601234567890" in url:
            return OFF_YOGURT
        if "search.openfoodfacts.org/search" in url:
            return {"hits": [{**OFF_YOGURT["product"], "brands": ["xx:marca-x"]},
                                 {"code": "123456789", "product_name": "No nutrition", "nutriments": {}},
                                 {"code": "5609999999999", "product_name": "Leite meio gordo", "brands": ["xx:marca-y"],
                                  "product_quantity_unit": "ml",
                                  "nutriments": {"energy_100g": 196.6, "proteins_100g": 3.2, "carbohydrates_100g": 4.8,
                                                 "fat_100g": 1.6}}]}
        if "product/" in url:
            return {"status": 0}
        raise OSError("offline")
    monkeypatch.setattr(nutrition, "off_get_json", fake)
    return calls


def test_barcode_lookup_caches(client, off):
    f = client.get("/api/foods/barcode/5601234567890").json()
    assert f["name"] == "Iogurte grego natural" and f["brand"] == "Marca X" and f["kcal"] == 97 and f["serving_g"] == 125
    assert client.get("/api/foods/barcode/5601234567890").json()["id"] == f["id"]
    assert len(off) == 1  # second time from the local cache
    assert client.get("/api/foods/barcode/4000000000000").status_code == 404
    assert client.get("/api/foods/barcode/12ab").status_code == 422


def test_online_search_and_kj_conversion(client, off):
    hits = client.get("/api/foods", params={"q": "leite", "online": True, "user": "Alex"}).json()
    milk = next(h for h in hits if h["name"] == "Leite meio gordo")
    assert milk["unit"] == "ml" and milk["kcal"] == 47.0
    assert all(h["name"] != "No nutrition" for h in hits)
    local = client.get("/api/foods", params={"q": "iogurte grego natural"}).json()  # cached by the online search
    assert any(f["barcode"] == "5601234567890" for f in local)


def test_log_day_totals_goals_copy(client, off):
    yog = client.get("/api/foods/barcode/5601234567890").json()
    own = client.post("/api/foods", json={"name": "Marmita frango e arroz", "kcal": 150, "protein": 14, "carbs": 18,
                                          "fat": 2, "serving_g": 400, "user": "Alex"}).json()
    d = "2026-12-20"
    client.post("/api/nutrition/entries", json={"user": "Alex", "day": d, "meal": "breakfast", "food_id": yog["id"],
                                                "grams": 250})
    day = client.post("/api/nutrition/entries", json={"user": "Alex", "day": d, "meal": "lunch", "food_id": own["id"],
                                                     "grams": 400}).json()
    assert day["meals"]["breakfast"][0]["kcal"] == 242.5 and day["meals"]["lunch"][0]["protein"] == 56
    assert day["totals"]["kcal"] == 842.5 and day["totals"]["protein"] == 78.5
    assert client.get("/api/nutrition/day", params={"user": "Sam", "day": d}).json()["totals"]["kcal"] == 0
    client.put("/api/nutrition/goals", params={"user": "Alex"}, json={"kcal": 2600, "protein": 160, "carbs": 300, "fat": 80})
    assert client.get("/api/nutrition/day", params={"user": "Alex", "day": d}).json()["goals"]["protein"] == 160
    eid = day["meals"]["lunch"][0]["id"]
    day = client.patch(f"/api/nutrition/entries/{eid}", json={"grams": 200, "meal": "dinner"}).json()
    assert day["meals"]["lunch"] == [] and day["meals"]["dinner"][0]["kcal"] == 300
    nxt = client.post("/api/nutrition/copy", json={"user": "Alex", "from_day": d, "to_day": "2026-12-21",
                                                   "meal": "breakfast"}).json()
    assert len(nxt["meals"]["breakfast"]) == 1 and nxt["meals"]["dinner"] == []
    recent = client.get("/api/foods", params={"user": "Alex"}).json()
    assert recent[0]["id"] in (yog["id"], own["id"]) and recent[0]["times"] >= 1 and recent[0]["last_grams"]
    client.delete(f"/api/nutrition/entries/{eid}")
    assert client.get("/api/nutrition/day", params={"user": "Alex", "day": d}).json()["meals"]["dinner"] == []


def test_food_validation_and_hand_made_wins(client, off):
    assert client.post("/api/foods", json={"name": "X", "kcal": 1000}).status_code == 422
    own = client.post("/api/foods", json={"name": "My yogurt", "kcal": 90, "barcode": "5601234567890"}).json()
    assert client.post("/api/foods", json={"name": "Dup", "kcal": 1, "barcode": "5601234567890"}).status_code == 409
    # a refresh from Open Food Facts never overwrites a food made by hand
    assert client.get("/api/foods/barcode/5601234567890", params={"refresh": True}).json()["name"] == "My yogurt"
    assert client.patch(f"/api/foods/{own['id']}", json={"kcal": 95}).json()["kcal"] == 95
    assert client.post("/api/nutrition/entries", json={"user": "Alex", "day": "2026-1-1", "food_id": own["id"],
                                                       "grams": 10}).status_code == 422


def test_offline_barcode_is_a_clear_error(client, off):
    assert client.get("/api/foods/barcode/7000000000000").status_code == 404
    from app import nutrition

    def down(url):
        raise OSError("offline")
    nutrition.off_get_json = down
    r = client.get("/api/foods/barcode/7000000000001")
    assert r.status_code == 502 and "Open Food Facts" in r.json()["detail"]


# ---------- rest push and exports ----------

def test_done_button_ticks_sets_from_the_lock_screen(tmp_path, monkeypatch):
    import asyncio
    import time

    from fastapi.testclient import TestClient
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GYM_USERS", "Alex,Sam")
    monkeypatch.setenv("GYM_NOTIFY", "Alex=notify.mobile_app_alex_iphone")
    main = fresh_app()
    from app import rest
    sent = []
    monkeypatch.setattr(rest, "ha_notify", lambda svc, payload: sent.append(payload))
    with TestClient(main.app) as c:
        exs = {e["name"]: e["id"] for e in c.get("/api/exercises").json()}
        bench, squat = exs["Bench Press"], exs["Squat"]
        assert c.post("/api/rest/done", json={"user": "Alex"}).json()["status"] == "no_workout"
        r = c.post("/api/routines", json={"user": "Alex", "name": "Push", "items": [
            {"exercise_id": bench, "sets": 2, "reps": 8, "rest_s": 1, "rir_plan": "2"},
            {"exercise_id": squat, "sets": 1, "reps": 5, "rest_s": 1}]}).json()
        w = c.post("/api/workouts", json={"user": "Alex", "routine_id": r["id"]}).json()
        sid = w["exercises"][0]["sets"][0]["id"]
        c.patch(f"/api/sets/{sid}", json={"weight": 80})
        c.patch(f"/api/sets/{w['exercises'][0]['sets'][1]['id']}", json={"weight": 80})
        # The rest-over push the app schedules carries the button while sets are left
        c.post("/api/rest/push", json={"user": "Alex", "end_ms": int(time.time() * 1000) + 1200, "label": "Next"})
        time.sleep(1.6)
        assert sent[-1]["data"]["actions"][0]["action"] == "GYM_DONE:Alex"
        assert sent[-1]["title"] == "Bench Press, set 1 of 2" and sent[-1]["message"] == "80 kg for 8 reps, RIR 2"
        assert sent[-1]["data"]["subtitle"] == "Rest over"
        assert sent[-1]["data"]["actions"][0]["activationMode"] == "background"
        # Done: set 1 ticked with its values and RIR = target, quiet confirmation, button push after the rest
        d = c.post("/api/rest/done", json={"user": "Alex"}).json()
        assert d["status"] == "rest" and d["rest_s"] == 1 and d["ticked"]["id"] == sid
        assert d["label"] == "set 2, 80 kg × 8, RIR 2"
        st = c.get("/api/rest/state", params={"user": "Alex"}).json()
        assert st["end_ms"] > time.time() * 1000 and st["label"] == "Next: set 2, 80 kg × 8, RIR 2"
        s1 = c.get(f"/api/workouts/{w['id']}").json()["exercises"][0]["sets"][0]
        assert s1["done"] == 1 and s1["rir"] == 2 and s1["weight"] == 80
        assert sent[-1]["title"] == "✓ Bench Press, set 1 of 2"
        assert sent[-1]["message"] == "Rest 0:01, then Bench Press, set 2 of 2: 80 kg for 8 reps, RIR 2"
        assert sent[-1]["data"]["push"] == {"interruption-level": "passive"}
        assert "actions" not in sent[-1]["data"]
        time.sleep(1.5)
        assert sent[-1]["title"] == "Bench Press, set 2 of 2" and sent[-1]["message"] == "80 kg for 8 reps, RIR 2"
        assert sent[-1]["data"]["actions"] and sent[-1]["data"]["push"]["interruption-level"] == "critical"
        assert c.get("/api/rest/state", params={"user": "Alex"}).json()["end_ms"] == 0
        # The HA event path: same thing; other buttons and unknown people are ignored
        assert asyncio.run(rest.handle_event({"action": "SOMETHING_ELSE"})) is None
        assert asyncio.run(rest.handle_event({"action": "GYM_DONE:Mallory"})) is None
        d = c.post("/api/rest/done", json={"user": "Alex"}).json()
        assert d["label"] == "Squat, set 1, 0 kg × 5"
        d = c.post("/api/rest/done", json={"user": "Alex"}).json()
        assert d["status"] == "finished" and d["ticked"]["exercise"] == "Squat"
        assert "open the app to finish" in sent[-1]["message"] and "actions" not in sent[-1]["data"]
        assert c.post("/api/rest/done", json={"user": "Alex"}).json()["status"] == "finished"   # nothing left
        assert c.post("/api/rest/done", json={"user": "Mallory"}).status_code == 400
        # Without a notify service it still ticks, it just sends nothing
        n = len(sent)
        w2 = c.post("/api/workouts", json={"user": "Sam", "routine_id": None}).json()
        c.post(f"/api/workouts/{w2['id']}/exercises", json={"exercise_id": bench})
        assert c.post("/api/rest/done", json={"user": "Sam"}).json()["status"] == "finished"
        assert len(sent) == n


def test_listener_speaks_the_ha_websocket_protocol(tmp_path, monkeypatch):
    """A fake HA: the listener authenticates, subscribes to button events and hands them to handle_event."""
    import asyncio
    import json as _json

    import websockets
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0k")
    fresh_app()
    from app import rest
    got, seen = [], []

    async def handle(data):
        got.append(data)
    monkeypatch.setattr(rest, "handle_event", handle)

    async def fake_ha(ws):
        await ws.send(_json.dumps({"type": "auth_required"}))
        seen.append(_json.loads(await ws.recv()))
        await ws.send(_json.dumps({"type": "auth_ok"}))
        seen.append(_json.loads(await ws.recv()))
        await ws.send(_json.dumps({"id": 1, "type": "result", "success": True, "result": None}))
        await ws.send(_json.dumps({"id": 1, "type": "event", "event": {"data": {"action": "GYM_DONE:Alex"}}}))
        await asyncio.sleep(0.5)

    async def run():
        async with websockets.serve(fake_ha, "127.0.0.1", 0) as srv:
            monkeypatch.setattr(rest, "HA_WS", f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}")
            task = asyncio.create_task(rest.listen_actions())
            for _ in range(50):
                if got:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
    asyncio.run(run())
    assert seen[0] == {"type": "auth", "access_token": "t0k"}
    assert seen[1]["type"] == "subscribe_events" and seen[1]["event_type"] == "mobile_app_notification_action"
    assert got == [{"action": "GYM_DONE:Alex"}]


def test_rest_push_schedules_and_cancels(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GYM_USERS", "Alex,Sam")
    monkeypatch.setenv("GYM_NOTIFY", "Alex=notify.mobile_app_alex_iphone")
    main = fresh_app()
    from app import rest
    sent = []
    monkeypatch.setattr(rest, "ha_notify", lambda svc, payload: sent.append((svc, payload)))
    with TestClient(main.app) as c:  # keeps the event loop alive for the scheduled task
        assert c.get("/api/config").json()["push_users"] == ["Alex"]
        soon = int(time.time() * 1000) + 1500
        r = c.post("/api/rest/push", json={"user": "Alex", "end_ms": soon, "label": "Next: Squat, set 2"}).json()
        assert r["scheduled"] is True
        time.sleep(2.2)
        assert sent and sent[0][0] == "mobile_app_alex_iphone" and sent[0][1]["message"] == "Next: Squat, set 2"
        assert sent[0][1]["data"]["push"]["interruption-level"] == "critical"
        assert sent[0][1]["data"]["push"]["sound"] == {"name": "default", "critical": 1, "volume": 0.4}
        c.post("/api/rest/push", json={"user": "Alex", "end_ms": int(time.time() * 1000) + 1500})
        assert c.delete("/api/rest/push", params={"user": "Alex"}).json() == {"cancelled": True}
        time.sleep(2)
        assert len(sent) == 1
        assert c.post("/api/rest/push", json={"user": "Sam", "end_ms": soon + 5000}).json() == {"scheduled": False}
        assert c.post("/api/rest/push", json={"user": "Mallory", "end_ms": soon}).status_code == 400


def test_exports_include_food(client, off):
    yog = client.get("/api/foods/barcode/5601234567890").json()
    client.post("/api/nutrition/entries", json={"user": "Sam", "day": "2026-12-20", "meal": "lunch", "food_id": yog["id"],
                                                "grams": 125})
    client.put("/api/nutrition/goals", params={"user": "Sam"}, json={"kcal": 2000})
    x = client.get("/api/export.json", params={"user": "Sam"}).json()
    assert x["food_logs"] == [{"user": "Sam", "day": "2026-12-20", "meal": "lunch", "food_id": yog["id"], "grams": 125}]
    assert x["foods"][0]["barcode"] == "5601234567890" and x["nutrition_goals"][0]["kcal"] == 2000
    assert client.get("/api/export.json", params={"user": "Alex"}).json()["food_logs"] == []
    csv_text = client.get("/api/export/food.csv", params={"user": "Sam"}).text
    assert csv_text.splitlines()[1].startswith("2026-12-20,lunch,Iogurte grego natural,Marca X,125.0,g,121.3")



# ---------- warm-ups, notes, supersets ----------

def test_warmups_excluded_from_records_and_volume(client):
    bench = ex_id(client, "Bench Press")
    log(client, "Alex", bench, [(60, 5)])
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bench}).json()
    w = client.post("/api/sets", json={"workout_id": w["id"], "exercise_id": bench}).json()
    s1, s2 = w["exercises"][0]["sets"]
    assert w["exercises"][0]["best_weight"] == 60
    r = client.patch(f"/api/sets/{s1['id']}", json={"weight": 100, "reps": 3, "kind": "warmup", "done": True}).json()
    assert r["prs"] == [] and r["set"]["kind"] == "warmup"           # heavier but a warm-up: no record
    client.patch(f"/api/sets/{s2['id']}", json={"weight": 62.5, "reps": 5, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    hist = client.get("/api/workouts", params={"user": "Alex"}).json()
    assert hist[0]["volume"] == 62.5 * 5 and hist[0]["sets"] == 1
    st = client.get(f"/api/exercises/{bench}/stats", params={"user": "Alex"}).json()
    assert st["prs"]["weight"]["value"] == 62.5
    # next time the warm-up comes back pre-filled as a warm-up
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bench}).json()
    assert [s["kind"] for s in w["exercises"][0]["sets"]] == ["warmup", "normal"]
    assert ",warmup" in client.get("/api/export.csv", params={"user": "Alex"}).text


def test_exercise_note_shows_next_time(client):
    leg = ex_id(client, "Leg Press")
    w = client.post("/api/workouts", json={"user": "Sam"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": leg}).json()
    w = client.patch(f"/api/workouts/{w['id']}/exercises/{leg}", json={"note": "Seat 4, feet high"}).json()
    assert w["exercises"][0]["note"] == "Seat 4, feet high"
    sid = w["exercises"][0]["sets"][0]["id"]
    client.patch(f"/api/sets/{sid}", json={"weight": 100, "reps": 10, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    w2 = client.post("/api/workouts", json={"user": "Sam"}).json()
    w2 = client.post(f"/api/workouts/{w2['id']}/exercises", json={"exercise_id": leg}).json()
    assert w2["exercises"][0]["last_note"] == "Seat 4, feet high" and w2["exercises"][0]["note"] == ""


def test_supersets(client):
    curl, push = ex_id(client, "Dumbbell Curl"), ex_id(client, "Triceps Pushdown")
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    for e in (curl, push):
        w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": e}).json()
    assert client.patch(f"/api/workouts/{w['id']}/exercises/{push}", json={"superset_next": True}).status_code == 409
    w = client.patch(f"/api/workouts/{w['id']}/exercises/{curl}", json={"superset_next": True}).json()
    assert [e["superset"] for e in w["exercises"]] == [curl, curl]
    w = client.patch(f"/api/workouts/{w['id']}/exercises/{curl}", json={"superset_next": False}).json()
    assert [e["superset"] for e in w["exercises"]] == [None, None]



# ---------- RIR and drop sets ----------

def test_rir_plan_from_routine_and_carry_over(client):
    squat = ex_id(client, "Squat")
    r = client.post("/api/routines", json={"user": "Alex", "name": "Legs", "items": [
        {"exercise_id": squat, "sets": 5, "reps": 6, "rir_plan": "2 2 0"}]}).json()
    assert r["items"][0]["rir_plan"] == "2,2,0"
    w = client.post("/api/workouts", json={"user": "Alex", "routine_id": r["id"]}).json()
    sets = w["exercises"][0]["sets"]
    assert [x["target_rir"] for x in sets] == [2, 2, 0, 0, 0]   # the last value repeats
    for x in sets:
        client.patch(f"/api/sets/{x['id']}", json={"weight": 100, "reps": 6, "done": True})
    r1 = client.patch(f"/api/sets/{sets[0]['id']}", json={"rir": 3}).json()["set"]
    assert r1["rir"] == 3 and r1["target_rir"] == 2
    w = client.get(f"/api/workouts/{w['id']}").json()
    assert [x["rir"] for x in w["exercises"][0]["sets"]] == [3, 2, 0, 0, 0]  # ticked without RIR = target hit
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    # Without a routine, next time keeps the same plan
    w2 = client.post("/api/workouts", json={"user": "Alex"}).json()
    w2 = client.post(f"/api/workouts/{w2['id']}/exercises", json={"exercise_id": squat}).json()
    assert [x["target_rir"] for x in w2["exercises"][0]["sets"]] == [2, 2, 0, 0, 0]
    sid = w2["exercises"][0]["sets"][0]["id"]
    assert client.patch(f"/api/sets/{sid}", json={"target_rir": -1}).json()["set"]["target_rir"] is None
    assert client.post("/api/routines", json={"user": "Alex", "name": "Bad", "items": [
        {"exercise_id": squat, "rir_plan": "2;x"}]}).status_code == 422


def test_drop_sets(client):
    curl = ex_id(client, "Dumbbell Curl")
    w = client.post("/api/workouts", json={"user": "Sam"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": curl}).json()
    w = client.post("/api/sets", json={"workout_id": w["id"], "exercise_id": curl}).json()
    s1, s2 = w["exercises"][0]["sets"]
    client.patch(f"/api/sets/{s1['id']}", json={"weight": 14, "reps": 10, "done": True, "rir": 0})
    w = client.post("/api/sets", json={"workout_id": w["id"], "exercise_id": curl, "drop_after": s1["id"]}).json()
    w = client.post("/api/sets", json={"workout_id": w["id"], "exercise_id": curl, "drop_after": s1["id"]}).json()
    sets = w["exercises"][0]["sets"]
    assert [(x["kind"], x["weight"]) for x in sets] == [("normal", 14), ("drop", 11), ("drop", 9), ("normal", 0)]
    assert sets[1]["target_rir"] == 0 and sets[3]["id"] == s2["id"]       # drops sit between set 1 and set 2
    r = client.patch(f"/api/sets/{sets[1]['id']}", json={"weight": 30, "reps": 20, "done": True}).json()
    assert r["prs"] == [] and r["set"]["rir"] == 0                        # drops never make records
    client.patch(f"/api/sets/{sets[2]['id']}", json={"reps": 6, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    hist = client.get("/api/workouts", params={"user": "Sam"}).json()[0]
    assert hist["volume"] == 2 * (14 * 10 + 30 * 20 + 9 * 6)              # drops count for volume (x2: per dumbbell)
    w2 = client.post("/api/workouts", json={"user": "Sam"}).json()
    w2 = client.post(f"/api/workouts/{w2['id']}/exercises", json={"exercise_id": curl}).json()
    assert [x["kind"] for x in w2["exercises"][0]["sets"]] == ["normal", "drop", "drop"]


def test_lan_access_off_blocks_home_network(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GYM_LAN_ACCESS", "false")
    main = fresh_app()
    lan = TestClient(main.app, client=("192.168.1.50", 5000))
    assert lan.get("/healthz").status_code == 403
    for ok in ("127.0.0.1", "172.30.32.2", "172.30.33.5", "100.101.1.2"):
        assert TestClient(main.app, client=(ok, 5000)).get("/healthz").status_code == 200
    monkeypatch.setenv("GYM_LAN_ACCESS", "true")
    assert lan.get("/healthz").status_code == 200



def test_food_search_relevance(client, off):
    def names(q, user=None):
        return [f["name"] for f in client.get("/api/foods", params={"q": q, **({"user": user} if user else {})}).json()]
    # products that merely contain the word come after the plain food
    client.get("/api/foods", params={"q": "banana", "online": True})
    client.post("/api/foods", json={"name": "Iogurte Banana Morango", "kcal": 80})
    assert names("banana")[0] == "Banana"
    assert names("maca")[0] == "Maçã" and names("apple")[0] == "Maçã"       # accents and English aliases
    assert names("frango")[0].startswith("Peito de frango")
    assert "Arroz branco cozido" in names("arroz")[:3]
    # what you eat most wins over the generic one
    own = client.post("/api/foods", json={"name": "Banana da Madeira", "kcal": 92, "carbs": 23, "protein": 1.1,
                                          "fat": 0.3}).json()
    for _ in range(3):
        client.post("/api/nutrition/entries", json={"user": "Alex", "day": "2026-12-20", "food_id": own["id"],
                                                    "grams": 120})
    assert names("banana", "Alex")[0] == "Banana da Madeira"
    assert names("banana", "Sam")[0] == "Banana"
    generic = next(f for f in client.get("/api/foods", params={"q": "banana"}).json() if f["name"] == "Banana")
    assert generic["source"] == "generic" and generic["kcal"] == 89 and generic["serving_g"] == 120



def test_stations_keep_separate_last_values(client):
    imp = {"batch": "st", "dry_run": False, "workouts": [
        {"user": "Alex", "key": "a", "started_at": "2026-12-01T19:00:00", "name": "Push", "exercises": [
            {"name": "Rope Pushdown", "variant": "Big cables", "variants": ["Big cables", "Small cables"],
             "note": "Pin 3", "sets": [{"weight": 32, "reps": 12, "rir": 2}, {"weight": 32, "reps": 8, "rir": 0},
                                       {"weight": 23, "reps": 5, "rir": 0, "kind": "drop"}]}]},
        {"user": "Alex", "key": "b", "started_at": "2026-11-28T19:00:00", "name": "Push", "exercises": [
            {"name": "Rope Pushdown", "variant": "Small cables", "sets": [{"weight": 15.9, "reps": 11}]}]}]}
    r = client.post("/api/import", json=imp).json()
    assert r["new_exercises"] == ["Rope Pushdown"]
    exs = {e["name"]: e for e in client.get("/api/exercises").json()}
    rope = exs["Rope Pushdown"]
    assert rope["variants"] == ["Big cables", "Small cables"]
    rid = client.post("/api/routines", json={"user": "Alex", "name": "Push", "items": [
        {"exercise_id": rope["id"], "sets": 3, "rir_plan": "2,0,0"}]}).json()["id"]
    w = client.post("/api/workouts", json={"user": "Alex", "routine_id": rid}).json()
    e = w["exercises"][0]
    assert e["variant"] == "Big cables" and e["variants"] == ["Big cables", "Small cables"]   # last used
    assert [s["weight"] for s in e["sets"]] == [32, 32, 23] and e["sets"][2]["kind"] == "drop"
    assert e["last_note"] == "Pin 3"
    # Big tower is busy: switch, untouched sets take the small tower's last values, ticked ones stay
    client.patch(f"/api/sets/{e['sets'][0]['id']}", json={"done": True})
    w = client.patch(f"/api/workouts/{w['id']}/exercises/{rope['id']}", json={"variant": "Small cables"}).json()
    e = w["exercises"][0]
    assert e["variant"] == "Small cables" and [s["weight"] for s in e["sets"]] == [32, 15.9, 15.9]
    assert [p["weight"] for p in e["previous"]] == [15.9]
    assert client.patch(f"/api/workouts/{w['id']}/exercises/{rope['id']}", json={"variant": "Nope"}).status_code == 422
    # edit the list
    assert client.patch(f"/api/exercises/{rope['id']}", json={"variants": [" Big | tower ", "big | TOWER", ""]}).json()[
        "variants"] == ["Big / tower"]
    exported = client.get("/api/export.json?user=Alex").json()
    assert any(x["variant"] == "Big cables" and x["note"] == "Pin 3" for wk in exported["workouts"] for x in wk["exercises"])



def test_food_search_forgives_typos_and_spacing(client):
    for name, brand in (("YoPro Manga", "Danone"), ("Iogurte Proteico Morango", "Continente"), ("Peito Frango", "Continente")):
        client.post("/api/foods", json={"name": name, "brand": brand, "kcal": 60, "protein": 10})

    def names(q):
        return [f["name"] for f in client.get("/api/foods", params={"q": q}).json()]
    assert names("yo pro manga")[0] == "YoPro Manga"        # split words
    assert names("yopro mango")[0] == "YoPro Manga"         # one typo
    assert names("yo pro")[0] == "YoPro Manga"
    assert names("peitofrango")[0] == "Peito Frango"        # joined words
    assert "Peito Frango" in names("peito frnago")[:3]      # swapped letters
    assert "Peito Frango" in names("peito frango continente")   # brand words count too
    assert names("danone manga")[0] == "YoPro Manga"
    assert "YoPro Manga" not in names("arroz")              # still relevant, not everything


def test_favorites_with_categories(client):
    chicken = client.post("/api/foods", json={"name": "Peito Frango", "brand": "Continente", "kcal": 94, "protein": 15}).json()
    yo = client.post("/api/foods", json={"name": "YoPro Manga", "kcal": 60, "protein": 10}).json()
    r = client.put(f"/api/foods/{chicken['id']}/favorite", json={"user": "Alex", "category": " Protein "}).json()
    assert r["favorite"] is True and r["category"] == "Protein"
    client.put(f"/api/foods/{yo['id']}/favorite", json={"user": "Alex", "category": "Snacks"})
    favs = client.get("/api/foods/favorites", params={"user": "Alex"}).json()
    assert favs["categories"] == ["Protein", "Snacks"] and [f["name"] for f in favs["foods"]] == ["Peito Frango", "YoPro Manga"]
    assert client.get("/api/foods/favorites", params={"user": "Sam"}).json()["foods"] == []   # per person
    # favourites rank first in search
    assert client.get("/api/foods", params={"q": "frango", "user": "Alex"}).json()[0]["name"] == "Peito Frango"
    client.delete(f"/api/foods/{yo['id']}/favorite", params={"user": "Alex"})
    assert [f["name"] for f in client.get("/api/foods/favorites", params={"user": "Alex"}).json()["foods"]] == ["Peito Frango"]


def test_meal_suggestions(client):
    oats = client.post("/api/foods", json={"name": "Aveia", "kcal": 370, "carbs": 60}).json()
    milk = client.post("/api/foods", json={"name": "Leite", "unit": "ml", "kcal": 46}).json()
    rice = client.post("/api/foods", json={"name": "Arroz", "kcal": 130}).json()
    today = date.today().isoformat()
    for d in range(1, 5):
        day = (date.today() - timedelta(days=d)).isoformat()
        client.post("/api/nutrition/entries", json={"user": "Alex", "day": day, "meal": "breakfast", "food_id": oats["id"],
                                                    "grams": 60 if d != 4 else 80})
        if d < 3:
            client.post("/api/nutrition/entries", json={"user": "Alex", "day": day, "meal": "breakfast",
                                                        "food_id": milk["id"], "grams": 250})
        client.post("/api/nutrition/entries", json={"user": "Alex", "day": day, "meal": "lunch", "food_id": rice["id"],
                                                    "grams": 200})
    s = client.get("/api/nutrition/suggestions", params={"user": "Alex", "meal": "breakfast", "day": today}).json()
    assert [x["name"] for x in s] == ["Aveia", "Leite"] and s[0]["usual_grams"] == 60 and s[0]["times_at_meal"] == 4
    client.post("/api/nutrition/entries", json={"user": "Alex", "day": today, "meal": "breakfast", "food_id": oats["id"],
                                                "grams": 60})
    s = client.get("/api/nutrition/suggestions", params={"user": "Alex", "meal": "breakfast", "day": today}).json()
    assert [x["name"] for x in s] == ["Leite"]                  # already eaten today: not suggested again
    assert [x["name"] for x in client.get("/api/nutrition/suggestions",
                                          params={"user": "Alex", "meal": "lunch"}).json()] == ["Arroz"]
    assert client.get("/api/nutrition/suggestions", params={"user": "Sam", "meal": "lunch"}).json() == []


def test_recipes(client):
    rice = client.post("/api/foods", json={"name": "Arroz cru", "kcal": 360, "protein": 7, "carbs": 79, "fat": 1}).json()
    chicken = client.post("/api/foods", json={"name": "Frango cru", "kcal": 110, "protein": 23, "fat": 2}).json()
    body = {"user": "Alex", "name": "Arroz de frango", "serving_g": 350, "cooked_g": 1000,
            "items": [{"food_id": rice["id"], "grams": 300}, {"food_id": chicken["id"], "grams": 500}]}
    r = client.post("/api/recipes", json=body).json()
    # (300*3.6 + 500*1.1) kcal over 1000 g cooked = 163 kcal per 100 g
    assert r["source"] == "recipe" and r["kcal"] == 163 and r["protein"] == 13.6 and r["serving_g"] == 350
    assert [i["name"] for i in r["items"]] == ["Arroz cru", "Frango cru"]
    assert client.get("/api/foods", params={"q": "arroz frango"}).json()[0]["name"] == "Arroz de frango"
    e = client.post("/api/nutrition/entries", json={"user": "Alex", "day": "2026-12-20", "meal": "lunch", "food_id": r["id"],
                                                    "grams": 350}).json()
    day = client.get("/api/nutrition/day", params={"user": "Alex", "day": "2026-12-20"}).json()
    assert round(day["totals"]["kcal"]) == round(163 * 3.5) and e
    # without cooked weight the raw sum is used; editing recomputes
    body.pop("cooked_g")
    r2 = client.put(f"/api/recipes/{r['id']}", json=body).json()
    assert r2["kcal"] == round((1080 + 550) / 8, 2)
    assert client.put(f"/api/recipes/{r['id']}", json={**body, "items": [{"food_id": r["id"], "grams": 10}]}).status_code == 422
    assert client.get(f"/api/recipes/{rice['id']}").status_code == 404


def test_online_search_budget_and_cache(client, off):
    for _ in range(3):
        client.get("/api/foods", params={"q": "iogurte", "online": True})
    assert len(off) == 1                                       # same term within the hour: cached
    for i in range(12):
        r = client.get("/api/foods", params={"q": f"term{i}", "online": True})
        assert r.status_code == 200                            # past the budget: local results, no error
    assert len([u for u in off if "/search?" in u]) == 8      # at most 8 searches a minute reach Open Food Facts



def test_log_a_workout_on_a_past_day(client):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    w = client.post("/api/workouts", json={"user": "Alex", "day": yesterday}).json()
    assert w["started_at"].startswith(yesterday) or w["started_at"][:10] == yesterday
    bench = ex_id(client, "Bench Press")
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bench}).json()
    s = w["exercises"][0]["sets"][0]
    client.patch(f"/api/sets/{s['id']}", json={"weight": 60, "reps": 8, "done": True})
    done = client.patch(f"/api/workouts/{w['id']}", json={"finish": True}).json()
    start, end = (datetime.fromisoformat(done[k]) for k in ("started_at", "ended_at"))
    assert end - start == timedelta(minutes=75)                    # not "26 hours"
    # also right after midnight, when the past day started only about 6 h ago
    from app import workouts
    real = workouts.datetime

    class SixHoursLater(real):
        @classmethod
        def now(cls, tz=None):
            return start + timedelta(hours=6, minutes=10)
    w2 = client.post("/api/workouts", json={"user": "Alex", "day": yesterday}).json()
    w2 = client.post(f"/api/workouts/{w2['id']}/exercises", json={"exercise_id": bench}).json()
    client.patch(f"/api/sets/{w2['exercises'][0]['sets'][0]['id']}", json={"weight": 60, "reps": 8, "done": True})
    workouts.datetime = SixHoursLater
    try:
        d2 = client.patch(f"/api/workouts/{w2['id']}", json={"finish": True}).json()
    finally:
        workouts.datetime = real
    assert datetime.fromisoformat(d2["ended_at"]) - datetime.fromisoformat(d2["started_at"]) == timedelta(minutes=75)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert client.post("/api/workouts", json={"user": "Alex", "day": tomorrow}).status_code == 422



def test_reorder_routines_sets_rotation(client):
    ids = [client.post("/api/routines", json={"user": "Alex", "name": n}).json()["id"] for n in ("Push", "Pull", "Legs")]
    assert [r["name"] for r in client.get("/api/routines", params={"user": "Alex"}).json()] == ["Push", "Pull", "Legs"]
    r = client.put("/api/routines/order", json={"user": "Alex", "ids": [ids[2], ids[0], ids[1]]}).json()
    assert [x["name"] for x in r] == ["Legs", "Push", "Pull"]
    assert client.put("/api/routines/order", json={"user": "Alex", "ids": ids[:2]}).status_code == 422
    assert client.put("/api/routines/order", json={"user": "Sam", "ids": ids}).status_code == 422


def test_records_are_per_machine(client):
    imp = {"batch": "m", "dry_run": False, "workouts": [
        {"user": "Alex", "key": "big", "started_at": "2026-12-01T19:00:00", "exercises": [
            {"name": "Rope Pushdown", "variant": "Big cables", "variants": ["Big cables", "Small cables"],
             "sets": [{"weight": 32, "reps": 12}]}]},
        {"user": "Alex", "key": "small", "started_at": "2026-12-03T19:00:00", "exercises": [
            {"name": "Rope Pushdown", "variant": "Small cables", "sets": [{"weight": 15.9, "reps": 11}]}]}]}
    client.post("/api/import", json=imp)
    rope = next(e for e in client.get("/api/exercises").json() if e["name"] == "Rope Pushdown")
    st = client.get(f"/api/exercises/{rope['id']}/stats", params={"user": "Alex"}).json()
    assert st["variant"] == "Small cables" and st["prs"]["weight"]["value"] == 15.9     # default: machine used last
    st = client.get(f"/api/exercises/{rope['id']}/stats", params={"user": "Alex", "variant": "Big cables"}).json()
    assert st["prs"]["weight"]["value"] == 32 and len(st["sessions"]) == 1
    assert len(client.get(f"/api/exercises/{rope['id']}/stats", params={"user": "Alex", "variant": ""}).json()["sessions"]) == 2
    # a heavier set on the small tower is a record there, not compared with the big tower
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": rope["id"]}).json()
    assert w["exercises"][0]["variant"] == "Small cables"
    s = w["exercises"][0]["sets"][0]
    r = client.patch(f"/api/sets/{s['id']}", json={"weight": 18, "reps": 11, "done": True}).json()
    assert "weight" in r["prs"]


def test_nutrition_history_window(client):
    f = client.post("/api/foods", json={"name": "Arroz", "kcal": 130, "protein": 2.7}).json()
    for d in ("2026-12-01", "2026-12-07", "2026-12-08", "2026-12-14"):
        client.post("/api/nutrition/entries", json={"user": "Alex", "day": d, "food_id": f["id"], "grams": 200})
    h = client.get("/api/nutrition/history", params={"user": "Alex", "days": 7, "until": "2026-12-14"}).json()
    assert [x["day"] for x in h] == ["2026-12-08", "2026-12-14"] and h[0]["kcal"] == 260
    h = client.get("/api/nutrition/history", params={"user": "Alex", "days": 7, "until": "2026-12-07"}).json()
    assert [x["day"] for x in h] == ["2026-12-01", "2026-12-07"]



def test_double_progression_hints(client):
    bench = ex_id(client, "Bench Press")
    rid = client.post("/api/routines", json={"user": "Alex", "name": "Push", "items": [
        {"exercise_id": bench, "sets": 3, "reps": 12, "rep_min": 10, "rir_plan": "2,2,0"}]}).json()["id"]
    assert client.get("/api/routines", params={"user": "Alex"}).json()[0]["items"][0]["rep_min"] == 10
    w = client.post("/api/workouts", json={"user": "Alex", "routine_id": rid}).json()
    e = w["exercises"][0]
    assert (e["rep_min"], e["rep_max"]) == (10, 12) and e["progress"] == []   # nothing to compare with yet
    # set 1: 12 reps at RIR 2 (top of range, on plan); set 2: 12 reps but RIR 1 (harder than planned); set 3: 10 reps
    for s, (wt, reps, rir) in zip(e["sets"], [(60, 12, 2), (60, 12, 1), (60, 10, 0)], strict=True):
        client.patch(f"/api/sets/{s['id']}", json={"weight": wt, "reps": reps, "rir": rir, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    w2 = client.post("/api/workouts", json={"user": "Alex", "routine_id": rid}).json()
    p = w2["exercises"][0]["progress"]
    assert [(x["position"], x["from"], x["to"]) for x in p] == [(0, 60, 62.5)]      # barbell total: +2.5 kg
    # with a heavier weight already used, the step follows your own weights
    client.patch(f"/api/sets/{w2['exercises'][0]['sets'][1]['id']}", json={"weight": 65, "reps": 8, "done": True})
    client.patch(f"/api/workouts/{w2['id']}", json={"finish": True})
    from app import training
    e3 = {"exercise_id": bench, "equipment": "Barbell", "weight_mode": "total", "variant": ""}
    assert training.next_weight("Alex", e3, 60) == 65 and training.next_weight("Alex", e3, 65) == 67.5


def test_cardio_log_and_goal(client):
    today = date.today()
    r = client.post("/api/cardio", json={"user": "Alex", "day": today.isoformat(), "kind": "Bike", "minutes": 35,
                                         "avg_bpm": 135})
    assert r.status_code == 200 and r.json()["kind"] == "Bike"
    old = client.post("/api/cardio", json={"user": "Alex", "day": (today - timedelta(days=10)).isoformat(),
                                           "minutes": 30}).json()
    c = client.get("/api/cardio", params={"user": "Alex"}).json()
    assert c["goal_per_week"] == 2 and c["this_week"] == 1 and c["this_week_minutes"] == 35 and len(c["sessions"]) == 1
    assert client.put("/api/cardio/goal", json={"user": "Alex", "per_week": 3}).json() == {"per_week": 3}
    assert client.get("/api/cardio", params={"user": "Alex", "days": 30}).json()["goal_per_week"] == 3
    assert len(client.get("/api/cardio", params={"user": "Alex", "days": 30}).json()["sessions"]) == 2
    assert client.get("/api/cardio", params={"user": "Sam"}).json()["this_week"] == 0
    client.delete(f"/api/cardio/{old['id']}")
    assert len(client.get("/api/cardio", params={"user": "Alex", "days": 30}).json()["sessions"]) == 1
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert client.post("/api/cardio", json={"user": "Alex", "day": tomorrow, "minutes": 30}).status_code == 422


def test_module_dependencies_point_down():
    """main > routers > training > core > db. Keeps the split from turning back into one tangle."""
    import ast
    from pathlib import Path
    app_dir = Path(__file__).resolve().parent.parent / "gym" / "app"
    layer = {"generic_foods": -1, "text": -1, "foodsearch": 0, "db": 0, "core": 1, "training": 2, "main": 4}
    routers = {"exercises", "routines", "workouts", "progress", "data", "nutrition", "body", "cardio", "rest", "system"}
    allowed_router_links = {("data", "routines")}
    for path in app_dir.glob("*.py"):
        mod = path.stem
        if mod in ("__init__", "backup"):
            continue
        level = layer.get(mod, 3 if mod in routers else None)
        assert level is not None, f"{mod}.py is not placed in a layer: add it to this test and docs/architecture.md"
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                targets = [node.module] if node.module else [a.name for a in node.names]
                for t in targets:
                    tl = layer.get(t, 3 if t in routers else None)
                    if tl == 3 and level == 3:
                        assert (mod, t) in allowed_router_links, f"router {mod} imports router {t}"
                    else:
                        assert tl is not None and tl < level, f"{mod} (layer {level}) imports {t} (layer {tl})"



def test_search_quality(shop):
    """Real searches against the real catalogue: tests/search_golden.tsv."""
    from pathlib import Path

    from app.text import norm
    bad, cases = [], 0
    for line in Path(__file__).with_name("search_golden.tsv").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        cases += 1
        term, top, *wants = line.split("\t")
        hits = shop.get("/api/foods", params={"q": term, "user": "Alex", "limit": int(top)}).json()
        texts = [norm(f"{h['name']} {h['brand']}").replace("-", " ") for h in hits]
        if not any(all(any(w in x for w in want.split("|")) for want in wants) for x in texts):
            bad.append(f"{term}: {texts}")
    assert cases > 60 and not bad, "\n".join(bad)


def test_search_as_you_type_is_fast(shop):
    import time
    for term in ("iogurte grego", "chocolate", "high protein"):
        for end in range(3, len(term) + 1):
            start = time.perf_counter()
            assert shop.get("/api/foods", params={"q": term[:end], "user": "Alex"}).json(), term[:end]
            assert time.perf_counter() - start < 0.6, term[:end]  # a slow CI machine; about 0.02 s in practice


def test_catalogue_product_becomes_ours_when_used(shop):
    hit = shop.get("/api/foods", params={"q": "milbona high protein natural", "user": "Alex"}).json()[0]
    assert hit["id"] is None and hit["source"] == "catalog" and hit["barcode"] == "4335619076464" and hit["match"] == 1
    assert hit["serving_g"] == 125 and shop.get("/api/foods", params={"user": "Alex"}).json() == []
    f = shop.get("/api/foods/barcode/4335619076464", params={"user": "Alex"}).json()  # works offline
    assert f["id"] and f["kcal"] == 53 and f["protein"] == 10
    assert shop.post("/api/nutrition/entries", json={"user": "Alex", "day": date.today().isoformat(), "meal": "snack",
                                                    "food_id": f["id"], "grams": 125}).status_code == 200
    again = shop.get("/api/foods", params={"q": "high protein", "user": "Alex"}).json()
    assert again[0]["id"] == f["id"] and again[0]["times"] == 1 and again[0]["quantity"] == "125 g"  # what you eat goes first
    assert sum(h["barcode"] == "4335619076464" for h in again) == 1  # and shows once


def test_own_foods_win_and_their_words_are_never_corrected(shop):
    shop.post("/api/foods", json={"name": "Bolo da Tixa", "kcal": 350, "user": "Alex"})
    for term in ("tixa", "bolo tixa", "bolo tixq"):
        assert shop.get("/api/foods", params={"q": term, "user": "Alex"}).json()[0]["name"] == "Bolo da Tixa", term


REF = {"version": "7.1 (2026)", "credit": "Fonte: Tabela da Composição de Alimentos. INSA. v 7.1 - 2026", "foods": [
    {"code": "IS001", "name": "Arroz de pato", "kcal": 180, "protein": 9, "carbs": 20, "fat": 7, "categories": "pratos"},
    {"code": "IS002", "name": "Banana", "kcal": 95, "protein": 1.6, "carbs": 21.8, "fat": 0.4},
    {"code": "IS003", "name": "Caldo verde com chouriço", "kcal": 45, "protein": 1.5, "carbs": 5, "fat": 2},
    *({"code": f"IS1{i:02}", "name": f"Arroz tipo {i}", "kcal": 130, "protein": 2.5, "carbs": 28, "fat": 0} for i in range(20))]}


def test_reference_table_never_touches_our_data(shop):
    """Loaded in its own file: our foods and logs stay the same, a food is copied on first use, removing it undoes it."""
    from app.core import q
    def ours():
        return [q(f"SELECT * FROM {t}") for t in ("foods", "food_logs", "food_favorites", "exercises")]
    def names(term):
        return [h["name"] for h in shop.get("/api/foods", params={"q": term, "user": "Alex"}).json()]
    before, found = ours(), {t: names(t) for t in ("arroz", "banana", "arroz de pato", "iogurte grego")}
    assert shop.post("/api/import/reference", json=REF).json()["loaded"] is False  # dry run by default
    assert ours() == before and shop.get("/api/foods/reference").json()["loaded"] is False
    r = shop.post("/api/import/reference", json={**REF, "dry_run": False}).json()
    assert r["loaded"] and r["foods"] == 23 and ours() == before
    assert names("arroz de pato")[0] == "Arroz de pato" and names("caldo verd chourico")[0] == "Caldo verde com chouriço"
    assert names("arroz")[0] == found["arroz"][0] and names("banana").count("Banana") == found["banana"].count("Banana")
    assert sum(n.startswith("Arroz tipo") for n in names("arroz")[:12]) <= 4  # products keep their place on the first screen
    assert names("iogurte grego") == found["iogurte grego"]
    hit = shop.get("/api/foods", params={"q": "arroz de pato", "user": "Alex"}).json()[0]
    assert hit["id"] is None and hit["ref"] == "IS001" and hit["source"] == "insa"
    f = shop.get("/api/foods/reference/IS001", params={"user": "Alex"}).json()
    assert f["id"] and "INSA" in f["credit"] and shop.get("/api/foods/reference/IS001").json()["id"] == f["id"]
    again = shop.get("/api/foods", params={"q": "arroz de pato", "user": "Alex"}).json()
    assert [h["id"] for h in again if h["source"] == "insa"] == [f["id"]]  # ours now, and only once
    shop.post("/api/nutrition/entries", json={"user": "Alex", "day": date.today().isoformat(), "meal": "lunch",
                                              "food_id": f["id"], "grams": 300})
    assert shop.patch(f"/api/foods/{f['id']}", json={"kcal": 200}).json()["source"] == "custom"  # not INSA's values any more
    assert shop.delete("/api/foods/reference").json()["loaded"] is False
    assert names("arroz") != [] and "Arroz tipo 1" not in names("arroz") and names("iogurte grego") == found["iogurte grego"]
    day = shop.get("/api/nutrition/day", params={"user": "Alex", "day": date.today().isoformat()}).json()
    assert day["totals"]["kcal"] == 600  # the log stays
    assert shop.get("/api/foods/reference/IS002").status_code == 404
    twice = {**REF, "foods": REF["foods"][:1] * 2}
    assert shop.post("/api/import/reference", json=twice).status_code == 422


def test_search_survives_anything_typed(shop):
    for term in ('"', "a AND", "NOT", "(", "*", "%", "'; DROP", "iogurte:", "0%", "🍕", "x" * 80, "a b c d e f g h i j", "de"):
        assert shop.get("/api/foods", params={"q": term, "user": "Alex"}).status_code == 200, term


def test_online_search_matches_brand_and_name(client, monkeypatch):
    """'milbona high protein natural' found nothing: plain text only searches product names, never the brand."""
    from urllib.parse import unquote

    from app import nutrition
    yogurt = {"code": "4335619076464", "product_name": "High Protein Natural", "brands": ["xx:milbona"],
              "nutriments": {"energy-kcal_100g": 53, "proteins_100g": 10, "carbohydrates_100g": 2.8, "fat_100g": 0.2}}
    asked = []

    def fake(url):
        asked.append(unquote(url.split("?q=")[1].split("&")[0]))
        return {"hits": [yogurt] if ") OR (" in asked[-1] or "iogurte" not in asked[-1] else []}
    monkeypatch.setattr(nutrition, "off_get_json", fake)
    monkeypatch.setattr(nutrition, "_off_calls", [])
    hits = client.get("/api/foods", params={"q": "Milbona high protein natural", "online": True, "user": "Alex"}).json()
    assert hits[0]["name"] == "High Protein Natural" and hits[0]["brand"] == "Milbona"
    assert asked[0].startswith("(milbona OR brands:*milbona* OR brands:*Milbona*) (high OR ")
    # One word that fits nothing must not empty the search: any of the words, and only foods matching most of them show
    hits = client.get("/api/foods", params={"q": "iogurte milbona protein", "online": True, "user": "Alex"}).json()
    assert ") OR (" in asked[-1] and any(h["barcode"] == "4335619076464" for h in hits)
    # Never more than the budget, fallback included
    for i in range(12):
        client.get("/api/foods", params={"q": f"iogurte nada{i}", "online": True})
    assert len(nutrition._off_calls) == 8


def test_online_query_is_safe_and_minds_accents(client):
    from app import nutrition
    client.post("/api/foods", json={"name": "Pão de forma", "kcal": 250})
    assert nutrition.off_query("pao").startswith("(pao OR pão")
    assert nutrition.off_query('0% "x') == "(0) (x)" and nutrition.off_query("%:*") == ""
    assert nutrition.off_query("leite 0% mimosa").count("(") == 2  # single characters only narrow it for nothing


def test_search_brand_tags_are_readable():
    from app import nutrition
    assert nutrition.clean_brand("xx:kirkland-signature") == "Kirkland Signature"
    assert nutrition.clean_brand("xx:Vizzy") == "Vizzy" and nutrition.clean_brand("Continente") == "Continente"
    hits = nutrition.search_products({"hits": [{"code": "1", "brands": ["xx:pingo-doce", "xx:other"]}, {"code": "2"}]})
    assert hits[0]["brands"] == "Pingo Doce" and hits[1].get("brands") is None



def test_empty_workout_takes_the_routine_name(client):
    ids = [ex_id(client, n) for n in ("Bench Press", "Pec Deck", "Lateral Raise")]
    rid = client.post("/api/routines", json={"user": "Alex", "name": "Push", "items": [
        {"exercise_id": i} for i in ids]}).json()["id"]

    def empty_workout(exercises, rename=None):
        w = client.post("/api/workouts", json={"user": "Alex"}).json()
        if rename:
            client.patch(f"/api/workouts/{w['id']}", json={"name": rename})
        for e in exercises:
            w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": e}).json()
        for e in w["exercises"]:
            client.patch(f"/api/sets/{e['sets'][0]['id']}", json={"weight": 20, "reps": 10, "done": True})
        return client.patch(f"/api/workouts/{w['id']}", json={"finish": True}).json()
    done = empty_workout(ids[:2])                                  # 2 of 3: close enough
    assert done["name"] == "Push" and done["routine_id"] == rid
    assert empty_workout([ids[0]])["name"].endswith("orkout")      # 1 of 3: not the routine
    assert empty_workout(ids, rename="Treino com a Sam")["name"] == "Treino com a Sam"   # your own name stays


def test_body_weight_trend_and_maintenance(client):
    today = date.today()
    day = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    r = client.put("/api/body/weight", json={"user": "Alex", "day": day(0), "kg": 80.4}).json()
    assert r["latest"]["kg"] == 80.4 and r["logged_today"] and r["change_7d"] is None
    assert client.put("/api/body/weight", json={"user": "Alex", "day": (today + timedelta(days=1)).isoformat(),
                                                "kg": 80}).status_code == 422
    e = client.get("/api/body/energy", params={"user": "Alex"}).json()
    assert e["status"] == "collecting" and e["have"]["weigh_ins"] == 1
    # 4 weeks losing 0.05 kg a day (0.35 kg a week) while eating 2200 kcal: maintenance about 2200 + 0.05 x 7700
    food = client.post("/api/foods", json={"name": "Dieta", "kcal": 100}).json()
    for n in range(27, 0, -1):
        client.put("/api/body/weight", json={"user": "Alex", "day": day(n), "kg": round(80 + 0.05 * n, 2)})
        client.post("/api/nutrition/entries", json={"user": "Alex", "day": day(n), "food_id": food["id"], "grams": 2200})
    client.post("/api/nutrition/entries", json={"user": "Alex", "day": day(3), "food_id": food["id"], "grams": 300})
    client.put("/api/body/weight", json={"user": "Alex", "day": day(0), "kg": 80.0})       # a correction
    w = client.get("/api/body/weight", params={"user": "Alex"}).json()
    assert len(w["entries"]) == 28 and w["latest"]["kg"] == 80.0 and w["change_7d"] < 0
    client.put("/api/nutrition/goals?user=Alex", json={"kcal": 2500, "protein": 170, "carbs": 300, "fat": 60})
    e = client.get("/api/body/energy", params={"user": "Alex"}).json()
    assert e["status"] == "ready" and e["current_goal"] == 2500
    assert abs(e["rate_kg_week"] + 0.35) < 0.08
    assert 2500 <= e["maintenance"] <= 2700                     # 2200 eaten + about 385 burned from the body
    assert "target" not in e                                    # goals are the person's own, never suggested
    assert client.get("/api/nutrition/goals", params={"user": "Alex"}).json()["kcal"] == 2500
    assert client.get("/api/body/weight", params={"user": "Sam"}).json()["latest"] is None
    client.delete("/api/body/weight", params={"user": "Alex", "day": day(0)})
    assert not client.get("/api/body/weight", params={"user": "Alex"}).json()["logged_today"]



def test_sets_per_muscle_per_week(client):
    bench, curl, squat = (ex_id(client, n) for n in ("Bench Press", "Dumbbell Curl", "Squat"))
    w = client.post("/api/workouts", json={"user": "Alex"}).json()
    for eid, n in ((bench, 3), (curl, 2), (squat, 1)):
        w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": eid}).json()
        sets = next(e for e in w["exercises"] if e["exercise_id"] == eid)["sets"]
        for _ in range(n - len(sets)):
            client.post("/api/sets", json={"workout_id": w["id"], "exercise_id": eid})
    w = client.get(f"/api/workouts/{w['id']}").json()
    for e in w["exercises"]:
        for s in e["sets"]:
            client.patch(f"/api/sets/{s['id']}", json={"weight": 20, "reps": 10, "done": True})
    w = client.post("/api/sets", json={"workout_id": w["id"], "exercise_id": bench}).json()
    warm = next(e for e in w["exercises"] if e["exercise_id"] == bench)["sets"][-1]
    client.patch(f"/api/sets/{warm['id']}", json={"kind": "warmup", "weight": 20, "reps": 10, "done": True})  # not counted
    m = client.get("/api/progress/muscles", params={"user": "Alex"}).json()
    by = {x["muscle"]: x["sets"] for x in m["muscles"]}
    assert by == {"Chest": 3, "Biceps": 2, "Quads": 1} and m["total_sets"] == 6 and m["range"] == [10, 20]
    assert m["muscles"][0]["exercises"] == [{"name": "Bench Press", "sets": 3}]
    last_week = (date.today() - timedelta(days=7)).isoformat()
    assert client.get("/api/progress/muscles", params={"user": "Alex", "week": last_week}).json()["muscles"] == []
    assert client.get("/api/progress/muscles", params={"user": "Sam"}).json()["muscles"] == []



def test_cardio_plan(client):
    c = client.get("/api/cardio", params={"user": "Alex"}).json()
    assert c["plan"] == {"per_week": 2, "minutes": 35, "kind": "Treadmill", "bpm_min": None, "bpm_max": None}
    p = client.put("/api/cardio/plan", json={"user": "Alex", "per_week": 3, "minutes": 40, "kind": "Bike",
                                             "bpm_min": 120, "bpm_max": 150}).json()
    assert p == {"per_week": 3, "minutes": 40, "kind": "Bike", "bpm_min": 120, "bpm_max": 150}
    assert client.get("/api/cardio", params={"user": "Alex"}).json()["goal_per_week"] == 3
    assert client.put("/api/cardio/plan", json={"user": "Alex", "bpm_min": 160, "bpm_max": 120}).status_code == 422
    assert client.put("/api/cardio/plan", json={"user": "Alex"}).json()["bpm_min"] is None   # zone cleared
    assert client.get("/api/cardio", params={"user": "Sam"}).json()["plan"]["per_week"] == 2


def test_saved_meals_shared_and_copied_to_the_other_person(client):
    rice = client.post("/api/foods", json={"name": "Arroz", "kcal": 130, "carbs": 28}).json()
    chicken = client.post("/api/foods", json={"name": "Frango", "kcal": 120, "protein": 22}).json()
    for f, g in ((rice, 250), (chicken, 200)):
        client.post("/api/nutrition/entries", json={"user": "Alex", "day": "2026-12-20", "meal": "dinner",
                                                    "food_id": f["id"], "grams": g})
    # what we ate together goes to Sam's log too, at their portion
    d = client.post("/api/nutrition/copy", json={"user": "Alex", "from_day": "2026-12-20", "to_day": "2026-12-20",
                                                 "meal": "dinner", "to_user": "Sam", "factor": 0.8}).json()
    assert d["user"] == "Sam" and [x["grams"] for x in d["meals"]["dinner"]] == [200, 160]
    # save it as a meal straight from the log; shared by default
    m = client.post("/api/meals", json={"user": "Alex", "name": "Arroz de frango", "from_day": "2026-12-20",
                                        "from_meal": "dinner"}).json()
    assert m["shared"] and [i["grams"] for i in m["items"]] == [250, 200] and m["totals"]["kcal"] == 565
    private = client.post("/api/meals", json={"user": "Alex", "name": "Batido", "shared": False,
                                              "items": [{"food_id": rice["id"], "grams": 50}]}).json()
    assert [x["name"] for x in client.get("/api/meals", params={"user": "Sam"}).json()] == ["Arroz de frango"]
    assert len(client.get("/api/meals", params={"user": "Alex"}).json()) == 2
    # Sam logs it with one tap, at 80%
    d = client.post(f"/api/meals/{m['id']}/log", json={"user": "Sam", "day": "2026-12-21", "meal": "lunch",
                                                        "factor": 0.8}).json()
    assert [x["grams"] for x in d["meals"]["lunch"]] == [200, 160]
    assert client.get("/api/meals", params={"user": "Sam"}).json()[0]["uses"] == 2
    upd = client.put(f"/api/meals/{private['id']}", json={"user": "Alex", "name": "Batido", "shared": True,
                                                          "items": [{"food_id": chicken["id"], "grams": 100}]}).json()
    assert upd["shared"] and upd["items"][0]["name"] == "Frango"
    assert client.post("/api/meals", json={"user": "Alex", "name": "Vazio"}).status_code == 422
    assert len(client.get("/api/meals", params={"user": "Alex"}).json()) == 2            # nothing half-created
    client.delete(f"/api/meals/{private['id']}")
    assert client.post(f"/api/meals/{private['id']}/log", json={"user": "Alex", "day": "2026-12-21",
                                                                 "meal": "lunch"}).status_code == 404


def test_strength_up_and_stalled(client):
    from app.core import ex
    bench, squat, row = ex_id(client, "Bench Press"), ex_id(client, "Squat"), ex_id(client, "Barbell Row")
    for kg, reps in [(80, 8), (80, 9), (82.5, 8)]:            # going up: weight added last time
        log(client, "Alex", bench, [(kg, reps), (kg, reps - 1)])
    for kg, reps in [(100, 5), (100, 6), (100, 6), (100, 5), (100, 6)]:   # best 100 x 6, then 3 without beating it
        log(client, "Alex", squat, [(kg, reps)])
    for kg, reps in [(60, 15), (60, 16)]:                     # past 12 reps still counts as progress
        log(client, "Alex", row, [(kg, reps)])
    # spread the sessions over the last weeks, oldest first
    ex("UPDATE workouts SET started_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', printf('-%d days', 20 - id))")
    r = client.get("/api/progress/strength", params={"user": "Alex"}).json()
    by = {x["name"]: x for x in r["exercises"]}
    assert by["Bench Press"]["status"] == "up" and by["Bench Press"]["note"] == "+2.5 kg"
    assert by["Bench Press"]["best"] == "82.5 kg × 8"
    assert by["Squat"]["status"] == "stalled" and by["Squat"]["note"] == "3 sessions without beating 100 kg × 6"
    assert by["Barbell Row"]["status"] == "up" and by["Barbell Row"]["note"] == "+1 rep"
    assert {x["name"] for x in r["up"]} == {"Bench Press", "Barbell Row"} and [x["name"] for x in r["stalled"]] == ["Squat"]
    # not done for more than 3 weeks: left out
    ex("UPDATE workouts SET started_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '-40 days')")
    assert client.get("/api/progress/strength", params={"user": "Alex"}).json()["exercises"] == []
    assert client.get("/api/progress/strength", params={"user": "Sam"}).json() == {"up": [], "stalled": [], "exercises": []}


def test_week_checklist_and_plans(client):
    bench, squat = ex_id(client, "Bench Press"), ex_id(client, "Squat")
    it = lambda e: [{"exercise_id": e, "sets": 1, "reps": 5}]  # noqa: E731
    push = client.post("/api/routines", json={"user": "Alex", "name": "Push", "items": it(bench)}).json()
    pull = client.post("/api/routines", json={"user": "Alex", "name": "Pull", "items": it(bench)}).json()
    legs = client.post("/api/routines", json={"user": "Alex", "name": "Legs", "items": it(squat)}).json()
    wk = client.get("/api/week", params={"user": "Alex"}).json()
    assert wk["plan"] == "" and wk["plans"] == [] and wk["total"] == 3 and wk["next_id"] == push["id"]
    # Pull done first: ticked; the next is still the first one not done
    w = client.post("/api/workouts", json={"user": "Alex", "routine_id": pull["id"]}).json()
    client.patch(f"/api/sets/{w['exercises'][0]['sets'][0]['id']}", json={"weight": 60, "reps": 5, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    wk = client.get("/api/week", params={"user": "Alex"}).json()
    assert [r["done_day"] is not None for r in wk["routines"]] == [False, True, False]
    assert wk["done"] == 1 and wk["next_id"] == push["id"]
    # Last week's workout does not count
    from app.core import ex
    ex("UPDATE workouts SET started_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', '-8 days')")
    assert client.get("/api/week", params={"user": "Alex"}).json()["done"] == 0
    assert legs["plan"] == ""

    # Sam: two plans; the active one is the plan of the last workout until one is picked
    def mk(name, plan):
        return client.post("/api/routines", json={"user": "Sam", "name": name, "plan": plan, "items": it(squat)}).json()
    lis = [mk("Gym 1", "Gym"), mk("Gym 2", "Gym")]
    ale = mk("Home 1", "Home")
    wk = client.get("/api/week", params={"user": "Sam"}).json()
    assert wk["plans"] == ["Gym", "Home"] and wk["plan"] == "Gym" and wk["total"] == 2 and wk["next_id"] == lis[0]["id"]
    w = client.post("/api/workouts", json={"user": "Sam", "routine_id": ale["id"]}).json()
    client.patch(f"/api/sets/{w['exercises'][0]['sets'][0]['id']}", json={"weight": 0, "reps": 15, "done": True})
    client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
    wk = client.get("/api/week", params={"user": "Sam"}).json()
    assert wk["plan"] == "Home" and wk["done"] == 1 and wk["next_id"] is None
    wk = client.put("/api/week/plan", json={"user": "Sam", "plan": "Gym"}).json()
    assert wk["plan"] == "Gym" and wk["done"] == 0 and [r["name"] for r in wk["routines"]] == ["Gym 1", "Gym 2"]
    assert client.get("/api/week", params={"user": "Sam"}).json()["plan"] == "Gym"   # the choice sticks
    assert client.put("/api/week/plan", json={"user": "Sam", "plan": "Nope"}).status_code == 422
    # Moving a routine to another plan through the editor
    body = {"user": "Sam", "name": "Gym 2", "plan": "Home", "items": it(squat)}
    r = client.put(f"/api/routines/{lis[1]['id']}", json=body).json()
    assert r["plan"] == "Home"


def test_timed_exercise(client):
    e = client.post("/api/exercises", json={"name": "Plank hold", "muscle": "Core", "equipment": "Bodyweight",
                                            "unit": "seconds"}).json()
    assert e["unit"] == "seconds"
    assert client.patch(f"/api/exercises/{e['id']}", json={"unit": "reps"}).json()["unit"] == "reps"
    client.patch(f"/api/exercises/{e['id']}", json={"unit": "seconds"})
    w = client.post("/api/workouts", json={"user": "Sam"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": e["id"]}).json()
    assert w["exercises"][0]["unit"] == "seconds"
    from app.training import next_set, set_label, set_push_text, workout_full
    client.patch(f"/api/sets/{w['exercises'][0]['sets'][0]['id']}", json={"reps": 45})
    n = next_set(workout_full(w["id"]))
    assert set_label(n) == "Plank hold, set 1, 0 kg × 45 s" and set_push_text(n) == ("Plank hold, set 1 of 1", "45 s")


def test_replace_exercise_keeps_place_and_history(client):
    bench, incline, squat = ex_id(client, "Bench Press"), ex_id(client, "Incline Bench Press"), ex_id(client, "Squat")
    log(client, "Alex", incline, [(50, 10), (50, 9)])                  # incline's own history
    r = client.post("/api/routines", json={"user": "Alex", "name": "Push", "items": [
        {"exercise_id": bench, "sets": 3, "reps": 8, "rep_min": 6, "rir_plan": "2,1,0", "rest_s": 150},
        {"exercise_id": squat, "sets": 1, "reps": 5}]}).json()
    w = client.post("/api/workouts", json={"user": "Alex", "routine_id": r["id"]}).json()
    # Nothing done yet: swapped in place, weights from incline's last session, targets kept
    w = client.post(f"/api/workouts/{w['id']}/exercises/{bench}/replace", json={"exercise_id": incline}).json()
    assert [e["name"] for e in w["exercises"]] == ["Incline Bench Press", "Squat"]
    e = w["exercises"][0]
    assert [s["weight"] for s in e["sets"]] == [50, 50, 50] and [s["target_rir"] for s in e["sets"]] == [2, 1, 0]
    assert e["rest_s"] == 150 and e["rep_min"] == 6 and e["rep_max"] == 8
    # One set done, then the machine is taken: the done set stays with incline, the rest moves to bench below it
    client.patch(f"/api/sets/{e['sets'][0]['id']}", json={"done": True})
    w = client.post(f"/api/workouts/{w['id']}/exercises/{incline}/replace", json={"exercise_id": bench}).json()
    assert [e["name"] for e in w["exercises"]] == ["Incline Bench Press", "Bench Press", "Squat"]
    assert len(w["exercises"][0]["sets"]) == 1 and w["exercises"][0]["sets"][0]["done"] == 1
    assert [s["target_rir"] for s in w["exercises"][1]["sets"]] == [1, 0]
    assert client.post(f"/api/workouts/{w['id']}/exercises/{bench}/replace", json={"exercise_id": squat}).status_code == 409
    assert client.post(f"/api/workouts/{w['id']}/exercises/9999/replace", json={"exercise_id": squat}).status_code == 404


def test_week_streak(client):
    from app.core import ex
    bench = ex_id(client, "Bench Press")
    a = client.post("/api/routines", json={"user": "Alex", "name": "A", "items": [{"exercise_id": bench, "sets": 1}]}).json()
    b = client.post("/api/routines", json={"user": "Alex", "name": "B", "items": [{"exercise_id": bench, "sets": 1}]}).json()

    def do(rid, days_ago):
        w = client.post("/api/workouts", json={"user": "Alex", "routine_id": rid}).json()
        client.patch(f"/api/sets/{w['exercises'][0]['sets'][0]['id']}", json={"weight": 50, "reps": 5, "done": True})
        client.patch(f"/api/workouts/{w['id']}", json={"finish": True})
        from datetime import timedelta

        from app.core import local_today, week_start
        day = week_start(local_today()) - timedelta(days=days_ago)
        ex("UPDATE workouts SET started_at = ? WHERE id = ?", (f"{day.isoformat()}T12:00:00+00:00", w["id"]))
    for weeks_back in (1, 2):           # Mondays one and two weeks back: both routines
        do(a["id"], 7 * weeks_back)
        do(b["id"], 7 * weeks_back)
    do(a["id"], 21)                      # three weeks back: incomplete
    wk = client.get("/api/week", params={"user": "Alex"}).json()
    assert wk["streak"] == 2 and wk["done"] == 0


# ---------- people and phones without options ----------

def test_people_come_from_the_database_without_the_users_option(client, monkeypatch):
    client.post("/api/workouts", json={"user": "Alex"})
    monkeypatch.delenv("GYM_USERS")
    # A new install starts with the example names, and logging as one of them does not hide the other
    assert client.get("/api/config").json()["users"] == ["Alex", "Sam"]
    monkeypatch.setenv("GYM_USERS", "Rita,Rui")
    for who in ("Rui", "Rita"):
        client.post("/api/workouts", json={"user": who})
    monkeypatch.delenv("GYM_USERS")
    assert {"Rita", "Rui"} <= set(client.get("/api/config").json()["users"])


def test_the_phone_is_found_by_name(client, monkeypatch):
    from app import core
    services = ["mobile_app_alex_iphone", "mobile_app_iphone_de_sam", "mobile_app_samsung_tv"]
    monkeypatch.setattr(core, "ha_phones", lambda: services)
    assert core.notify_service("Alex") == "mobile_app_alex_iphone"
    assert core.notify_service("Sam") == "mobile_app_iphone_de_sam"      # whole words only: not the Samsung
    assert client.get("/api/config").json()["push_users"] == ["Alex", "Sam"]
    services.append("mobile_app_alex_ipad")
    assert core.notify_service("Alex") is None                           # two phones: the option has to say which
    monkeypatch.setenv("GYM_NOTIFY", "Alex=notify.mobile_app_alex_ipad")
    assert core.notify_service("Alex") == "mobile_app_alex_ipad"


def test_phones_are_asked_once_and_errors_are_quiet(client, monkeypatch):
    import io
    import json

    from app import core
    assert core.ha_phones() == []                                        # not an add-on: nothing to ask
    monkeypatch.setenv("SUPERVISOR_TOKEN", "x")
    calls = []

    def answer(req, timeout):
        calls.append(req.full_url)
        if len(calls) == 1:
            raise OSError("HA is still starting")
        return io.BytesIO(json.dumps([{"domain": "light", "services": {"turn_on": {}}},
                                      {"domain": "notify", "services": {"notify": {}, "mobile_app_alex": {}}}]).encode())
    monkeypatch.setattr(core.urllib.request, "urlopen", answer)
    assert core.ha_phones() == [] and core.ha_phones() == [] and len(calls) == 1
    core._phones.clear()
    assert core.ha_phones() == ["mobile_app_alex"] and core.ha_phones() == ["mobile_app_alex"] and len(calls) == 2
