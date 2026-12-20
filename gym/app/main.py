"""Gym Tracker API + static PWA. Runs as a Home Assistant add-on (ingress + direct port)."""
import csv
import io
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Gym Tracker", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=800)


class CachedStatic(StaticFiles):
    """Assets are referenced with ?v=<version>, so the browser may keep them for a long time."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


app.mount("/static", CachedStatic(directory=STATIC), name="static")
VERSION = os.environ.get("GYM_VERSION", "dev")

_conn = None
_lock = threading.RLock()


def conn():
    global _conn
    if _conn is None:
        _conn = db.connect()
    return _conn


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql, args=()):
    with _lock:
        return conn().execute(sql, args).lastrowid


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def e1rm(weight, reps):
    """Epley estimate; unreliable above ~12 reps so those count as their weight only."""
    if reps <= 0 or weight <= 0:
        return 0.0
    if reps == 1 or reps > 12:
        return float(weight)
    return round(weight * (1 + reps / 30), 1)


def users():
    raw = os.environ.get("GYM_USERS")
    if raw:
        return [u.strip() for u in raw.split(",") if u.strip()]
    opts = db.DATA_DIR / "options.json"
    if opts.exists():
        found = json.loads(opts.read_text()).get("users") or []
        if found:
            return found
    return ["Filipe", "Sofia"]


def check_user(user):
    if user not in users():
        raise HTTPException(400, f"Unknown user {user!r}")
    return user


# ---------- pages ----------

@app.get("/", response_class=HTMLResponse)
def index():
    html = (STATIC / "index.html").read_text().replace("?v=1", f"?v={VERSION}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/api/config")
def config(request: Request):
    # Under HA ingress, HA tells us who is logged in.
    ha_user = request.headers.get("X-Remote-User-Display-Name") or request.headers.get("X-Remote-User-Name")
    match = next((u for u in users() if ha_user and u.lower() in ha_user.lower()), None)
    return {"users": users(), "ingress_user": match}


# ---------- exercises ----------

class ExerciseIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    muscle: str = "Other"
    equipment: str = "Other"
    user: str | None = None


@app.get("/api/exercises")
def list_exercises(user: str | None = None):
    rows = q("""SELECT e.*, (SELECT MAX(w.started_at) FROM sets s JOIN workouts w ON w.id = s.workout_id
                             WHERE s.exercise_id = e.id AND s.done = 1 AND w.user = ?) AS last_used
                FROM exercises e ORDER BY e.name COLLATE NOCASE""", (user,))
    return rows


@app.post("/api/exercises")
def create_exercise(body: ExerciseIn):
    name = body.name.strip()
    found = q1("SELECT * FROM exercises WHERE name = ? COLLATE NOCASE", (name,))
    if found:
        return found
    eid = ex("INSERT INTO exercises(name, muscle, equipment, created_by) VALUES (?,?,?,?)",
             (name, body.muscle, body.equipment, body.user))
    return q1("SELECT * FROM exercises WHERE id = ?", (eid,))


def done_sets(user, exercise_id, exclude_workout=None):
    return q("""SELECT s.weight, s.reps, s.workout_id, w.started_at FROM sets s JOIN workouts w ON w.id = s.workout_id
                WHERE w.user = ? AND s.exercise_id = ? AND s.done = 1 AND w.id IS NOT ?
                ORDER BY w.started_at, s.position""", (user, exercise_id, exclude_workout))


@app.get("/api/exercises/{exercise_id}/stats")
def exercise_stats(exercise_id: int, user: str):
    check_user(user)
    exercise = q1("SELECT * FROM exercises WHERE id = ?", (exercise_id,))
    if not exercise:
        raise HTTPException(404)
    sessions, prs = {}, {"weight": None, "e1rm": None, "volume": None, "reps": None}
    for s in done_sets(user, exercise_id):
        ses = sessions.setdefault(s["workout_id"], {"workout_id": s["workout_id"], "date": s["started_at"],
                                                     "sets": [], "top_weight": 0, "best_e1rm": 0, "volume": 0,
                                                     "best_reps": 0, "total_reps": 0})
        ses["sets"].append({"weight": s["weight"], "reps": s["reps"]})
        ses["top_weight"] = max(ses["top_weight"], s["weight"])
        ses["best_e1rm"] = max(ses["best_e1rm"], e1rm(s["weight"], s["reps"]))
        ses["volume"] += s["weight"] * s["reps"]
        ses["best_reps"] = max(ses["best_reps"], s["reps"])
        ses["total_reps"] += s["reps"]
        if s["weight"] <= 0:
            if not prs["reps"] or s["reps"] > prs["reps"]["value"]:
                prs["reps"] = {"value": s["reps"], "date": s["started_at"]}
            continue
        if not prs["weight"] or s["weight"] > prs["weight"]["value"]:
            prs["weight"] = {"value": s["weight"], "reps": s["reps"], "date": s["started_at"]}
        if not prs["e1rm"] or e1rm(s["weight"], s["reps"]) > prs["e1rm"]["value"]:
            prs["e1rm"] = {"value": e1rm(s["weight"], s["reps"]), "weight": s["weight"], "reps": s["reps"],
                           "date": s["started_at"]}
    for ses in sessions.values():
        if not prs["volume"] or ses["volume"] > prs["volume"]["value"]:
            prs["volume"] = {"value": ses["volume"], "date": ses["date"]}
    return {"exercise": exercise, "sessions": list(sessions.values()), "prs": prs}


# ---------- routines ----------

class RoutineItem(BaseModel):
    exercise_id: int
    sets: int = Field(3, ge=1, le=20)
    reps: int = Field(10, ge=1, le=100)
    rest_s: int = Field(120, ge=0, le=900)


class RoutineIn(BaseModel):
    user: str
    name: str = Field(min_length=1, max_length=60)
    items: list[RoutineItem] = []


def routine_full(rid):
    r = q1("SELECT * FROM routines WHERE id = ?", (rid,))
    if not r:
        raise HTTPException(404)
    r["items"] = q("""SELECT ri.exercise_id, ri.sets, ri.reps, ri.rest_s, e.name FROM routine_items ri
                      JOIN exercises e ON e.id = ri.exercise_id WHERE routine_id = ? ORDER BY position""", (rid,))
    return r


@app.get("/api/routines")
def list_routines(user: str):
    return [routine_full(r["id"]) for r in q("SELECT id FROM routines WHERE user = ? ORDER BY position, id", (user,))]


def save_items(rid, items):
    ex("DELETE FROM routine_items WHERE routine_id = ?", (rid,))
    for i, it in enumerate(items):
        ex("INSERT INTO routine_items(routine_id, exercise_id, position, sets, reps, rest_s) VALUES (?,?,?,?,?,?)",
           (rid, it.exercise_id, i, it.sets, it.reps, it.rest_s))


@app.post("/api/routines")
def create_routine(body: RoutineIn):
    check_user(body.user)
    with _lock:
        rid = ex("INSERT INTO routines(user, name) VALUES (?,?)", (body.user, body.name.strip()))
        save_items(rid, body.items)
    return routine_full(rid)


@app.put("/api/routines/{rid}")
def update_routine(rid: int, body: RoutineIn):
    routine_full(rid)
    with _lock:
        ex("UPDATE routines SET name = ? WHERE id = ?", (body.name.strip(), rid))
        save_items(rid, body.items)
    return routine_full(rid)


@app.delete("/api/routines/{rid}")
def delete_routine(rid: int):
    ex("DELETE FROM routines WHERE id = ?", (rid,))
    return {"ok": True}


# ---------- workouts ----------

class WorkoutIn(BaseModel):
    user: str
    routine_id: int | None = None


class WorkoutPatch(BaseModel):
    name: str | None = None
    notes: str | None = None
    finish: bool = False


class AddExercise(BaseModel):
    exercise_id: int


class SetIn(BaseModel):
    workout_id: int
    exercise_id: int


class SetPatch(BaseModel):
    weight: float | None = Field(None, ge=0, le=1000)
    reps: int | None = Field(None, ge=0, le=1000)
    done: bool | None = None


def last_session(user, exercise_id, workout_id):
    """Sets of the most recent other workout with this exercise, used to prefill and show 'previous'."""
    last = q1("""SELECT w.id FROM workouts w JOIN sets s ON s.workout_id = w.id
                 WHERE w.user = ? AND s.exercise_id = ? AND s.done = 1 AND w.id != ?
                 ORDER BY w.started_at DESC LIMIT 1""", (user, exercise_id, workout_id))
    if not last:
        return []
    return q("SELECT weight, reps FROM sets WHERE workout_id = ? AND exercise_id = ? AND done = 1 ORDER BY position",
             (last["id"], exercise_id))


def add_exercise_to(workout, exercise_id, n_sets=1, reps=None, rest_s=120):
    wid = workout["id"]
    pos = q1("SELECT COALESCE(MAX(position) + 1, 0) AS p FROM workout_exercises WHERE workout_id = ?", (wid,))["p"]
    ex("INSERT OR IGNORE INTO workout_exercises(workout_id, exercise_id, position, rest_s) VALUES (?,?,?,?)",
       (wid, exercise_id, pos, rest_s))
    prev = last_session(workout["user"], exercise_id, wid)
    start = q1("SELECT COUNT(*) AS c FROM sets WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))["c"]
    for i in range(n_sets):
        p = prev[min(i, len(prev) - 1)] if prev else {"weight": 0, "reps": reps or 0}
        ex("INSERT INTO sets(workout_id, exercise_id, position, weight, reps) VALUES (?,?,?,?,?)",
           (wid, exercise_id, start + i, p["weight"], reps if reps and not prev else p["reps"]))


def workout_full(wid):
    w = q1("SELECT * FROM workouts WHERE id = ?", (wid,))
    if not w:
        raise HTTPException(404)
    w["exercises"] = []
    for we in q("""SELECT we.exercise_id, we.rest_s, e.name, e.muscle, e.equipment FROM workout_exercises we
                   JOIN exercises e ON e.id = we.exercise_id WHERE workout_id = ? ORDER BY we.position""", (wid,)):
        we["sets"] = q("""SELECT id, position, weight, reps, done FROM sets WHERE workout_id = ? AND exercise_id = ?
                          ORDER BY position""", (wid, we["exercise_id"]))
        we["previous"] = last_session(w["user"], we["exercise_id"], wid)
        w["exercises"].append(we)
    return w


def summary(w):
    s = q1("""SELECT COUNT(*) AS sets, COALESCE(SUM(weight * reps), 0) AS volume,
                     COUNT(DISTINCT exercise_id) AS exercises FROM sets WHERE workout_id = ? AND done = 1""", (w["id"],))
    names = q("""SELECT e.name FROM workout_exercises we JOIN exercises e ON e.id = we.exercise_id
                 WHERE workout_id = ? ORDER BY position""", (w["id"],))
    return {**w, **s, "exercise_names": [n["name"] for n in names]}


@app.get("/api/workouts")
def list_workouts(user: str, limit: int = 50, offset: int = 0):
    rows = q("""SELECT * FROM workouts WHERE user = ? AND ended_at IS NOT NULL ORDER BY started_at DESC
                LIMIT ? OFFSET ?""", (user, limit, offset))
    return [summary(w) for w in rows]


@app.get("/api/workouts/active")
def active_workout(user: str):
    w = q1("SELECT id FROM workouts WHERE user = ? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1", (user,))
    return workout_full(w["id"]) if w else None


@app.post("/api/workouts")
def start_workout(body: WorkoutIn):
    check_user(body.user)
    current = active_workout(body.user)
    if current:
        return current
    name = "Workout"
    routine = routine_full(body.routine_id) if body.routine_id else None
    if routine:
        name = routine["name"]
    else:
        hour = datetime.now(UTC).astimezone().hour  # TZ comes from the Supervisor
        name = "Morning workout" if hour < 12 else "Afternoon workout" if hour < 18 else "Evening workout"
    with _lock:
        wid = ex("INSERT INTO workouts(user, name, routine_id, started_at) VALUES (?,?,?,?)",
                 (body.user, name, body.routine_id, now()))
        w = q1("SELECT * FROM workouts WHERE id = ?", (wid,))
        for it in (routine or {}).get("items", []):
            add_exercise_to(w, it["exercise_id"], it["sets"], it["reps"], it["rest_s"])
    return workout_full(wid)


@app.get("/api/workouts/{wid}")
def get_workout(wid: int):
    return workout_full(wid)


@app.patch("/api/workouts/{wid}")
def patch_workout(wid: int, body: WorkoutPatch):
    w = workout_full(wid)
    with _lock:
        if body.name is not None:
            ex("UPDATE workouts SET name = ? WHERE id = ?", (body.name.strip() or w["name"], wid))
        if body.notes is not None:
            ex("UPDATE workouts SET notes = ? WHERE id = ?", (body.notes, wid))
        if body.finish:
            ex("DELETE FROM sets WHERE workout_id = ? AND done = 0", (wid,))
            ex("""DELETE FROM workout_exercises WHERE workout_id = ? AND exercise_id NOT IN
                  (SELECT exercise_id FROM sets WHERE workout_id = ?)""", (wid, wid))
            if not q1("SELECT id FROM sets WHERE workout_id = ?", (wid,)):
                ex("DELETE FROM workouts WHERE id = ?", (wid,))
                return {"deleted": True}
            ex("UPDATE workouts SET ended_at = COALESCE(ended_at, ?) WHERE id = ?", (now(), wid))
    return workout_full(wid)


@app.delete("/api/workouts/{wid}")
def delete_workout(wid: int):
    ex("DELETE FROM workouts WHERE id = ?", (wid,))
    return {"ok": True}


@app.post("/api/workouts/{wid}/exercises")
def add_exercise(wid: int, body: AddExercise):
    w = workout_full(wid)
    if any(e["exercise_id"] == body.exercise_id for e in w["exercises"]):
        raise HTTPException(409, "Exercise already in this workout")
    if not q1("SELECT id FROM exercises WHERE id = ?", (body.exercise_id,)):
        raise HTTPException(404, "Unknown exercise")
    with _lock:
        prev = last_session(w["user"], body.exercise_id, wid)
        add_exercise_to(w, body.exercise_id, max(len(prev), 1))
    return workout_full(wid)


@app.delete("/api/workouts/{wid}/exercises/{exercise_id}")
def remove_exercise(wid: int, exercise_id: int):
    with _lock:
        ex("DELETE FROM sets WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
        ex("DELETE FROM workout_exercises WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
    return workout_full(wid)


@app.post("/api/sets")
def add_set(body: SetIn):
    w = workout_full(body.workout_id)
    we = next((e for e in w["exercises"] if e["exercise_id"] == body.exercise_id), None)
    if not we:
        raise HTTPException(404, "Exercise not in workout")
    last = we["sets"][-1] if we["sets"] else {"weight": 0, "reps": 0, "position": -1}
    ex("INSERT INTO sets(workout_id, exercise_id, position, weight, reps) VALUES (?,?,?,?,?)",
       (body.workout_id, body.exercise_id, last["position"] + 1, last["weight"], last["reps"]))
    return workout_full(body.workout_id)


@app.patch("/api/sets/{sid}")
def patch_set(sid: int, body: SetPatch):
    s = q1("SELECT s.*, w.user FROM sets s JOIN workouts w ON w.id = s.workout_id WHERE s.id = ?", (sid,))
    if not s:
        raise HTTPException(404)
    with _lock:
        if body.weight is not None:
            ex("UPDATE sets SET weight = ? WHERE id = ?", (body.weight, sid))
        if body.reps is not None:
            ex("UPDATE sets SET reps = ? WHERE id = ?", (body.reps, sid))
        if body.done is not None:
            ex("UPDATE sets SET done = ?, done_at = ? WHERE id = ?", (int(body.done), now() if body.done else None, sid))
    s = q1("SELECT * FROM sets WHERE id = ?", (sid,))
    prs = []
    if s["done"]:
        history = done_sets(q1("SELECT user FROM workouts WHERE id = ?", (s["workout_id"],))["user"],
                            s["exercise_id"], exclude_workout=s["workout_id"])
        prs = records_for(s["weight"], s["reps"], history)
    return {"set": s, "prs": prs}


def records_for(weight, reps, history):
    """Which records a completed set beats. The first time an exercise is logged sets no record."""
    if weight <= 0:  # bodyweight: most reps without added weight
        prev = [h["reps"] for h in history if h["weight"] <= 0]
        return ["reps"] if prev and reps > max(prev) else []
    loaded = [h for h in history if h["weight"] > 0]
    if not loaded:
        return []
    out = []
    if weight > max(h["weight"] for h in loaded):
        out.append("weight")
    if e1rm(weight, reps) > max(e1rm(h["weight"], h["reps"]) for h in loaded):
        out.append("e1rm")
    return out


@app.delete("/api/sets/{sid}")
def delete_set(sid: int):
    s = q1("SELECT workout_id FROM sets WHERE id = ?", (sid,))
    if not s:
        raise HTTPException(404)
    ex("DELETE FROM sets WHERE id = ?", (sid,))
    return workout_full(s["workout_id"])


# ---------- dashboard ----------

@app.get("/api/summary")
def get_summary(user: str):
    check_user(user)
    since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    week = q1("SELECT COUNT(*) AS c FROM workouts WHERE user = ? AND ended_at IS NOT NULL AND started_at >= ?",
              (user, since))["c"]
    total = q1("SELECT COUNT(*) AS c FROM workouts WHERE user = ? AND ended_at IS NOT NULL", (user,))["c"]
    # Weekly counts for the last 12 weeks, oldest first
    weeks = []
    start_of_week = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start_of_week -= timedelta(days=start_of_week.weekday())
    for i in range(11, -1, -1):
        a, b = start_of_week - timedelta(weeks=i), start_of_week - timedelta(weeks=i - 1)
        weeks.append(q1("""SELECT COUNT(*) AS c FROM workouts WHERE user = ? AND ended_at IS NOT NULL
                           AND started_at >= ? AND started_at < ?""", (user, a.isoformat(), b.isoformat()))["c"])
    # PRs set in the last 30 days: best e1RM per exercise beating everything before it
    recent = []
    cutoff = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    for e in q("""SELECT DISTINCT s.exercise_id, x.name FROM sets s JOIN workouts w ON w.id = s.workout_id
                  JOIN exercises x ON x.id = s.exercise_id WHERE w.user = ? AND s.done = 1 AND w.started_at >= ?""",
               (user, cutoff)):
        hist = done_sets(user, e["exercise_id"])
        for kind, value in (("e1rm", lambda h: e1rm(h["weight"], h["reps"])), ("reps", lambda h: h["reps"])):
            rows = [h for h in hist if (h["weight"] > 0) == (kind == "e1rm")]
            best, best_set = 0, None
            for h in rows:
                v = value(h)
                if v > best:
                    best_set = {**h, "kind": kind, "value": v, "e1rm": e1rm(h["weight"], h["reps"])} if best else None
                    best = v
            if best_set and best_set["started_at"] >= cutoff:
                recent.append({"exercise_id": e["exercise_id"], "name": e["name"], **best_set})
    recent.sort(key=lambda r: r["started_at"], reverse=True)
    return {"week": week, "total": total, "weeks": weeks, "recent_prs": recent[:8]}


@app.get("/api/export.csv")
def export_csv(user: str):
    rows = q("""SELECT w.started_at, w.name AS workout, e.name AS exercise, s.position + 1 AS set_number,
                       s.weight, s.reps FROM sets s JOIN workouts w ON w.id = s.workout_id
                JOIN exercises e ON e.id = s.exercise_id WHERE w.user = ? AND s.done = 1
                ORDER BY w.started_at, s.exercise_id, s.position""", (user,))
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["started_at", "workout", "exercise", "set_number", "weight", "reps"])
    writer.writeheader()
    writer.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="gym-{user.lower()}.csv"'})


@app.get("/healthz")
def healthz():
    q1("SELECT 1 AS ok")
    return {"ok": True}
