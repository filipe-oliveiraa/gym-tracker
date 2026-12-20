import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GYM_USERS", "Filipe,Sofia")
    from app import db, main
    importlib.reload(db)
    importlib.reload(main)
    return TestClient(main.app)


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
    r = client.get("/api/config", headers={"X-Remote-User-Display-Name": "Sofia Goncalves"}).json()
    assert r["ingress_user"] == "Sofia"


def test_prefill_records_and_stats(client):
    bench = ex_id(client, "Bench Press")
    _, r1 = log(client, "Filipe", bench, [(80, 8), (80, 7)])
    assert r1["prs"] == []  # first time is not a record
    w = client.post("/api/workouts", json={"user": "Filipe"}).json()
    w = client.post(f"/api/workouts/{w['id']}/exercises", json={"exercise_id": bench}).json()
    sets = w["exercises"][0]["sets"]
    assert [(s["weight"], s["reps"]) for s in sets] == [(80, 8), (80, 7)]  # pre-filled from last time
    r = client.patch(f"/api/sets/{sets[0]['id']}", json={"weight": 85, "reps": 8, "done": True}).json()
    assert r["prs"] == ["weight", "e1rm"]
    fin = client.patch(f"/api/workouts/{w['id']}", json={"finish": True}).json()
    assert len(fin["exercises"][0]["sets"]) == 1  # unticked set dropped
    st = client.get(f"/api/exercises/{bench}/stats", params={"user": "Filipe"}).json()
    assert st["prs"]["weight"]["value"] == 85 and len(st["sessions"]) == 2
    # Sofia's data is separate
    assert client.get(f"/api/exercises/{bench}/stats", params={"user": "Sofia"}).json()["sessions"] == []
    summ = client.get("/api/summary", params={"user": "Filipe"}).json()
    assert summ["total"] == 2 and summ["recent_prs"][0]["name"] == "Bench Press"
    assert "Bench Press,1,85.0,8" in client.get("/api/export.csv", params={"user": "Filipe"}).text


def test_routine_start_and_empty_finish(client):
    squat = ex_id(client, "Squat")
    r = client.post("/api/routines", json={"user": "Sofia", "name": "Legs",
                                           "items": [{"exercise_id": squat, "sets": 4, "reps": 6, "rest_s": 180}]}).json()
    w = client.post("/api/workouts", json={"user": "Sofia", "routine_id": r["id"]}).json()
    assert w["name"] == "Legs" and len(w["exercises"][0]["sets"]) == 4
    assert w["exercises"][0]["sets"][0]["reps"] == 6 and w["exercises"][0]["rest_s"] == 180
    # starting again returns the active one instead of a second workout
    assert client.post("/api/workouts", json={"user": "Sofia"}).json()["id"] == w["id"]
    assert client.patch(f"/api/workouts/{w['id']}", json={"finish": True}).json() == {"deleted": True}


def test_validation(client):
    assert client.post("/api/workouts", json={"user": "Mallory"}).status_code == 400
    assert client.post("/api/exercises", json={"name": "bench press"}).json()["name"] == "Bench Press"
