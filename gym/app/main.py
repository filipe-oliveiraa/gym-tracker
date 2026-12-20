"""Gym Tracker API + static PWA. Runs as a Home Assistant add-on (ingress + direct port)."""
import csv
import io
import json
import os
import sqlite3
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db

STATIC = Path(__file__).parent / "static"
API_VERSION = "1.13.0"  # bump on API changes (minor: additive, major: breaking); independent of the add-on version
TAGS = [
    {"name": "Workouts", "description": "Logging: workouts, their exercises and sets. Used by the app."},
    {"name": "Exercises", "description": "Shared exercise catalogue and per-person statistics."},
    {"name": "Routines", "description": "Per-person workout templates, with rep ranges for progression hints."},
    {"name": "Cardio", "description": "Cardio sessions per person and a weekly goal."},
    {"name": "Progress", "description": "Summaries and CSV export."},
    {"name": "Nutrition", "description": "Foods (Open Food Facts cache and hand-made), what each person ate, goals."},
    {"name": "Data", "description": "Bulk export and import for scripts and agents. Import is dry-run by default, "
                                    "idempotent per (user, key), snapshots the database before writing and can be "
                                    "undone per batch."},
    {"name": "System", "description": "App config and health."},
]
app = FastAPI(
    title="Gym Tracker API",
    version=API_VERSION,
    description="Local gym log for the household. No authentication: reachable only on the home LAN, the tailnet "
                "and through Home Assistant ingress. Times are ISO 8601; stored in UTC. Weights in kg.",
    openapi_tags=TAGS,
    openapi_url=None,  # served below with ingress-aware servers
    docs_url=None,     # Swagger UI below, with assets bundled in the image (no CDN)
    redoc_url=None,
)
app.add_middleware(GZipMiddleware, minimum_size=800)


def lan_access():
    """Add-on option `lan_access`: false blocks the plain port for devices on the home network. Allowed then:
    localhost (Tailscale HTTPS proxy, healthcheck) and the Supervisor network (HA ingress, the Terminal add-on)."""
    raw = os.environ.get("GYM_LAN_ACCESS")
    if raw is not None:
        return raw.lower() != "false"
    opts = db.DATA_DIR / "options.json"
    return json.loads(opts.read_text()).get("lan_access", True) if opts.exists() else True


@app.middleware("http")
async def only_trusted_networks(request: Request, call_next):
    import ipaddress
    if not lan_access():
        host = request.client.host if request.client else ""
        try:
            ip = ipaddress.ip_address(host)
            nets = ("172.30.32.0/23", "100.64.0.0/10")  # Supervisor network, Tailscale addresses
            trusted = ip.is_loopback or any(ip in ipaddress.ip_network(n) for n in nets)
        except ValueError:
            trusted = host in ("testclient", "testserver")
        if not trusted:
            return Response("Not available on the home network. Open https://gym.<tailnet>.ts.net with Tailscale on.",
                            status_code=403, media_type="text/plain")
    return await call_next(request)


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


def eff_reps(st):
    """Reps that count for records: a unilateral set is as good as its weaker side."""
    rr = st.get("reps_r")
    return min(st["reps"], rr) if rr is not None else st["reps"]


def set_volume(st, exercise):
    """kg moved: 'each' loads count twice; unilateral sets add both sides."""
    w = st["weight"]
    if exercise.get("unilateral"):
        return w * (st["reps"] + (st.get("reps_r") if st.get("reps_r") is not None else st["reps"]))
    return w * st["reps"] * (2 if exercise.get("weight_mode") == "each" else 1)


# Same rule in SQL (needs the sets table as s and exercises as e)
VOLUME_SQL = """s.weight * (CASE WHEN e.unilateral = 1 THEN s.reps + COALESCE(s.reps_r, s.reps)
                               WHEN e.weight_mode = 'each' THEN 2 * s.reps ELSE s.reps END)"""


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


def notify_service(user):
    """HA notify service for a person, from the add-on option `notify` ("Filipe=mobile_app_iphone_de_filipe")."""
    raw = os.environ.get("GYM_NOTIFY")
    entries = raw.split(",") if raw else []
    opts = db.DATA_DIR / "options.json"
    if not raw and opts.exists():
        entries = json.loads(opts.read_text()).get("notify") or []
    for e in entries:
        name, _, svc = e.partition("=")
        if name.strip().lower() == (user or "").lower() and svc.strip():
            return svc.strip().removeprefix("notify.")
    return None


def check_user(user):
    if user not in users():
        raise HTTPException(400, f"Unknown user {user!r}")
    return user


# ---------- pages ----------

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    html = (STATIC / "index.html").read_text().replace("?v=1", f"?v={VERSION}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/api/openapi.json", include_in_schema=False)
def openapi_schema(request: Request):
    schema = app.openapi()
    prefix = request.headers.get("X-Ingress-Path")
    if prefix:  # under HA ingress "Try it out" must call through the ingress prefix
        schema = {**schema, "servers": [{"url": prefix}]}
    return schema


@app.get("/api/docs", include_in_schema=False)
def swagger_ui():
    # Relative URLs: works on the direct port and below the ingress prefix
    return get_swagger_ui_html(openapi_url="openapi.json", title="Gym Tracker API",
                               swagger_js_url="../static/vendor/swagger-ui/swagger-ui-bundle.js?v=5.36.0",
                               swagger_css_url="../static/vendor/swagger-ui/swagger-ui.css?v=5.36.0",
                               swagger_favicon_url="../static/icons/icon-192.png",
                               swagger_ui_parameters={"defaultModelsExpandDepth": 0, "tryItOutEnabled": False,
                                                      "displayRequestDuration": True, "docExpansion": "list"})


@app.get("/api/config", tags=["System"])
def config(request: Request):
    # Under HA ingress, HA tells us who is logged in.
    ha_user = request.headers.get("X-Remote-User-Display-Name") or request.headers.get("X-Remote-User-Name")
    match = next((u for u in users() if ha_user and u.lower() in ha_user.lower()), None)
    return {"users": users(), "ingress_user": match, "https_url": https_url(),
            "push_users": [u for u in users() if notify_service(u)]}


_https = {"at": 0.0, "url": None}


def https_url():
    """https://<host>.<tailnet>.ts.net/ when the add-on runs its own Tailscale node with HTTPS (cached 60 s)."""
    import subprocess
    import time
    if time.time() - _https["at"] < 60:
        return _https["url"]
    url = None
    sock = os.environ.get("TS_SOCK", "/tmp/tailscaled.sock")
    if os.path.exists(sock):
        try:
            out = subprocess.run(["tailscale", f"--socket={sock}", "status", "--json", "--self", "--peers=false"],
                                 capture_output=True, text=True, timeout=3)
            name = json.loads(out.stdout).get("Self", {}).get("DNSName", "").rstrip(".")
            url = f"https://{name}/" if name else None
        except (OSError, ValueError, subprocess.SubprocessError):
            url = None
    _https.update(at=time.time(), url=url)
    return url


# ---------- exercises ----------

WeightMode = Literal["total", "each"]


class ExerciseIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    muscle: str = "Other"
    equipment: str = "Other"
    weight_mode: WeightMode = Field("total", description="'total' (bar + plates, machine) or 'each' (per dumbbell/side)")
    unilateral: bool = Field(False, description="One side at a time: sets record left and right reps")
    variants: list[str] = Field([], max_length=6, description="Stations or machines, e.g. ['Big cables', 'Small cables']")
    user: str | None = None


class ExercisePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    muscle: str | None = None
    equipment: str | None = None
    weight_mode: WeightMode | None = None
    unilateral: bool | None = None
    variants: list[str] | None = Field(None, max_length=6, description="Stations or machines; [] removes them")


def clean_variants(vs):
    out = []
    for v in vs:
        v = v.replace("|", "/").strip()[:30]
        if v and v.lower() not in (o.lower() for o in out):
            out.append(v)
    return "|".join(out)


def exo(row):
    """Exercise row for the API: variants as a list."""
    if row is not None:
        row["variants"] = [v for v in (row.get("variants") or "").split("|") if v]
    return row


@app.get("/api/exercises", tags=["Exercises"])
def list_exercises(user: str | None = None):
    rows = q("""SELECT e.*, (SELECT MAX(w.started_at) FROM sets s JOIN workouts w ON w.id = s.workout_id
                             WHERE s.exercise_id = e.id AND s.done = 1 AND w.user = ?) AS last_used
                FROM exercises e ORDER BY e.name COLLATE NOCASE""", (user,))
    return [exo(r) for r in rows]


@app.post("/api/exercises", tags=["Exercises"])
def create_exercise(body: ExerciseIn):
    name = body.name.strip()
    found = q1("SELECT * FROM exercises WHERE name = ? COLLATE NOCASE", (name,))
    if found:
        return exo(found)
    eid = ex("""INSERT INTO exercises(name, muscle, equipment, weight_mode, unilateral, variants, created_by)
                VALUES (?,?,?,?,?,?,?)""",
             (name, body.muscle, body.equipment, body.weight_mode, int(body.unilateral), clean_variants(body.variants),
              body.user))
    return exo(q1("SELECT * FROM exercises WHERE id = ?", (eid,)))


@app.patch("/api/exercises/{exercise_id}", tags=["Exercises"], summary="Edit an exercise")
def patch_exercise(exercise_id: int, body: ExercisePatch):
    """Changes name, muscle, equipment or how weight and sides are logged. Applies to past sets too
    (volume is computed from these settings)."""
    if not q1("SELECT id FROM exercises WHERE id = ?", (exercise_id,)):
        raise HTTPException(404)
    fields = body.model_dump(exclude_none=True)
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        clash = q1("SELECT id FROM exercises WHERE name = ? COLLATE NOCASE AND id != ?", (fields["name"], exercise_id))
        if clash:
            raise HTTPException(409, "Another exercise already has that name")
    if "unilateral" in fields:
        fields["unilateral"] = int(fields["unilateral"])
    if "variants" in fields:
        fields["variants"] = clean_variants(fields["variants"])
    for k, v in fields.items():
        ex(f"UPDATE exercises SET {k} = ? WHERE id = ?", (v, exercise_id))
    return exo(q1("SELECT * FROM exercises WHERE id = ?", (exercise_id,)))


def done_sets(user, exercise_id, exclude_workout=None, variant=None):
    """Completed working sets, oldest first. With a variant (machine), only sets done on that machine:
    weights on a big and a small cable tower are not comparable."""
    return q("""SELECT s.weight, s.reps, s.reps_r, s.workout_id, w.started_at, we.variant FROM sets s
                JOIN workouts w ON w.id = s.workout_id
                LEFT JOIN workout_exercises we ON we.workout_id = s.workout_id AND we.exercise_id = s.exercise_id
                WHERE w.user = ? AND s.exercise_id = ? AND s.done = 1 AND s.kind = 'normal' AND w.id IS NOT ?
                  AND (? IS NULL OR COALESCE(we.variant, '') = ?)
                ORDER BY w.started_at, s.position""", (user, exercise_id, exclude_workout, variant, variant))


@app.get("/api/exercises/{exercise_id}/stats", tags=["Exercises"])
def exercise_stats(exercise_id: int, user: str, variant: str | None = None):
    """Sessions and records. For an exercise with machines, records and charts are per machine: pass
    `variant` (default: the machine used last); `variant=` (empty) mixes them."""
    check_user(user)
    exercise = exo(q1("SELECT * FROM exercises WHERE id = ?", (exercise_id,)))
    if not exercise:
        raise HTTPException(404)
    if variant is None and exercise["variants"]:
        variant = default_variant(user, exercise_id, -1)
    variant = variant or None
    sessions, prs = {}, {"weight": None, "e1rm": None, "volume": None, "reps": None}
    for s in done_sets(user, exercise_id, variant=variant):
        ses = sessions.setdefault(s["workout_id"], {"workout_id": s["workout_id"], "date": s["started_at"],
                                                     "sets": [], "top_weight": 0, "best_e1rm": 0, "volume": 0,
                                                     "best_reps": 0, "total_reps": 0})
        r = eff_reps(s)
        ses["sets"].append({"weight": s["weight"], "reps": s["reps"], "reps_r": s["reps_r"]})
        ses["top_weight"] = max(ses["top_weight"], s["weight"])
        ses["best_e1rm"] = max(ses["best_e1rm"], e1rm(s["weight"], r))
        ses["volume"] += set_volume(s, exercise)
        ses["best_reps"] = max(ses["best_reps"], r)
        ses["total_reps"] += s["reps"] + (s["reps_r"] or 0)
        if s["reps_r"] is not None:
            ses["reps_left"] = ses.get("reps_left", 0) + s["reps"]
            ses["reps_right"] = ses.get("reps_right", 0) + s["reps_r"]
        if s["weight"] <= 0:
            if not prs["reps"] or r > prs["reps"]["value"]:
                prs["reps"] = {"value": r, "date": s["started_at"]}
            continue
        if not prs["weight"] or s["weight"] > prs["weight"]["value"]:
            prs["weight"] = {"value": s["weight"], "reps": r, "date": s["started_at"]}
        if not prs["e1rm"] or e1rm(s["weight"], r) > prs["e1rm"]["value"]:
            prs["e1rm"] = {"value": e1rm(s["weight"], r), "weight": s["weight"], "reps": r,
                           "date": s["started_at"]}
    for ses in sessions.values():
        if not prs["volume"] or ses["volume"] > prs["volume"]["value"]:
            prs["volume"] = {"value": ses["volume"], "date": ses["date"]}
    return {"exercise": exercise, "variant": variant or "", "sessions": list(sessions.values()), "prs": prs}


# ---------- routines ----------

class RoutineItem(BaseModel):
    exercise_id: int
    sets: int = Field(3, ge=1, le=20)
    reps: int = Field(10, ge=1, le=100)
    rest_s: int = Field(120, ge=0, le=900)
    rep_min: int | None = Field(None, ge=1, le=100,
                                description="Bottom of the rep range; `reps` is the top. Set both for progression hints")
    rir_plan: str = Field("", max_length=60, pattern=r"^[0-9 ,]*$",
                          description="Target RIR per set, e.g. '2,2,0,0,0'; one value applies to every set; empty = none")


def parse_plan(plan):
    vals = [int(x) for x in plan.replace(",", " ").split() if x.strip().isdigit()]
    return [min(v, 10) for v in vals]


def plan_for(plan, i):
    vals = parse_plan(plan or "")
    return (vals[i] if i < len(vals) else vals[-1]) if vals else None


class RoutineIn(BaseModel):
    user: str
    name: str = Field(min_length=1, max_length=60)
    items: list[RoutineItem] = []


def routine_full(rid):
    r = q1("SELECT * FROM routines WHERE id = ?", (rid,))
    if not r:
        raise HTTPException(404)
    r["items"] = q("""SELECT ri.exercise_id, ri.sets, ri.reps, ri.rep_min, ri.rest_s, ri.rir_plan, e.name FROM routine_items ri
                      JOIN exercises e ON e.id = ri.exercise_id WHERE routine_id = ? ORDER BY position""", (rid,))
    return r


@app.get("/api/routines", tags=["Routines"])
def list_routines(user: str):
    return [routine_full(r["id"]) for r in q("SELECT id FROM routines WHERE user = ? ORDER BY position, id", (user,))]


def save_items(rid, items):
    ex("DELETE FROM routine_items WHERE routine_id = ?", (rid,))
    for i, it in enumerate(items):
        plan = ",".join(str(v) for v in parse_plan(it.rir_plan))
        rep_min = it.rep_min if it.rep_min and it.rep_min < it.reps else None
        ex("""INSERT INTO routine_items(routine_id, exercise_id, position, sets, reps, rep_min, rest_s, rir_plan)
              VALUES (?,?,?,?,?,?,?,?)""", (rid, it.exercise_id, i, it.sets, it.reps, rep_min, it.rest_s, plan))


@app.post("/api/routines", tags=["Routines"])
def create_routine(body: RoutineIn):
    check_user(body.user)
    with _lock:
        last = q1("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM routines WHERE user = ?", (body.user,))["p"]
        rid = ex("INSERT INTO routines(user, name, position) VALUES (?,?,?)", (body.user, body.name.strip(), last))
        save_items(rid, body.items)
    return routine_full(rid)


class RoutineOrder(BaseModel):
    user: str
    ids: list[int] = Field(description="All of this person's routine ids, in the new order (= rotation order)")


@app.put("/api/routines/order", tags=["Routines"], summary="Reorder routines (the rotation follows this order)")
def order_routines(body: RoutineOrder):
    check_user(body.user)
    mine = {r["id"] for r in q("SELECT id FROM routines WHERE user = ?", (body.user,))}
    if set(body.ids) != mine or len(body.ids) != len(mine):
        raise HTTPException(422, "Send every routine of this person exactly once")
    with _lock:
        for pos, rid in enumerate(body.ids):
            ex("UPDATE routines SET position = ? WHERE id = ?", (pos, rid))
    return list_routines(body.user)


@app.put("/api/routines/{rid}", tags=["Routines"])
def update_routine(rid: int, body: RoutineIn):
    routine_full(rid)
    with _lock:
        ex("UPDATE routines SET name = ? WHERE id = ?", (body.name.strip(), rid))
        save_items(rid, body.items)
    return routine_full(rid)


@app.delete("/api/routines/{rid}", tags=["Routines"])
def delete_routine(rid: int):
    ex("DELETE FROM routines WHERE id = ?", (rid,))
    return {"ok": True}


# ---------- workouts ----------

class WorkoutIn(BaseModel):
    user: str
    routine_id: int | None = None
    day: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$",
                            description="Log a workout you forgot, on a past local day (starts at 18:00 that day)")


class WorkoutPatch(BaseModel):
    name: str | None = None
    notes: str | None = None
    finish: bool = False


class AddExercise(BaseModel):
    exercise_id: int


class SetIn(BaseModel):
    workout_id: int
    exercise_id: int
    drop_after: int | None = Field(None, description="Set id: add a drop set right after it (lower weight, to failure)")


class SetPatch(BaseModel):
    weight: float | None = Field(None, ge=0, le=1000)
    reps: int | None = Field(None, ge=0, le=1000, description="Reps; on unilateral exercises the left side")
    reps_r: int | None = Field(None, ge=0, le=1000, description="Right side reps (unilateral exercises only)")
    kind: Literal["normal", "warmup", "drop"] | None = Field(None, description="Warm-up and drop sets never count for records; "
                                                                             "warm-ups are also left out of volume")
    rir: int | None = Field(None, ge=-1, le=10, description="Reps in reserve actually left; -1 clears it")
    target_rir: int | None = Field(None, ge=-1, le=10, description="Planned RIR for this set; -1 clears it")
    done: bool | None = None


def last_session(user, exercise_id, workout_id, variant=None):
    """Sets of the most recent other workout with this exercise, used to prefill and show 'previous'.
    With a variant (station), only sessions done on that station count: weights differ between machines."""
    last = q1("""SELECT w.id FROM workouts w JOIN sets s ON s.workout_id = w.id
                 JOIN workout_exercises we ON we.workout_id = w.id AND we.exercise_id = s.exercise_id
                 WHERE w.user = ? AND s.exercise_id = ? AND s.done = 1 AND w.id != ? AND (? IS NULL OR we.variant = ?)
                 ORDER BY w.started_at DESC, w.id DESC LIMIT 1""", (user, exercise_id, workout_id, variant, variant))
    if not last:
        return []
    return q("""SELECT weight, reps, reps_r, kind, target_rir, rir FROM sets WHERE workout_id = ? AND exercise_id = ? AND done = 1
                ORDER BY position""", (last["id"], exercise_id))


def last_note(user, exercise_id, workout_id):
    """The most recent non-empty note for this exercise in another workout (machine settings and the like)."""
    r = q1("""SELECT we.note FROM workout_exercises we JOIN workouts w ON w.id = we.workout_id
              WHERE w.user = ? AND we.exercise_id = ? AND we.note != '' AND w.id != ?
              ORDER BY w.started_at DESC, w.id DESC LIMIT 1""", (user, exercise_id, workout_id))
    return r["note"] if r else ""


def default_variant(user, exercise_id, wid):
    """The station used last time, else the first one; '' when the exercise has no stations."""
    vs = exo(q1("SELECT variants FROM exercises WHERE id = ?", (exercise_id,)))["variants"]
    if not vs:
        return ""
    r = q1("""SELECT we.variant FROM workout_exercises we JOIN workouts w ON w.id = we.workout_id
              WHERE w.user = ? AND we.exercise_id = ? AND w.id != ? AND we.variant != ''
              ORDER BY w.started_at DESC, w.id DESC LIMIT 1""", (user, exercise_id, wid))
    return r["variant"] if r and r["variant"] in vs else vs[0]


def add_exercise_to(workout, exercise_id, n_sets=1, reps=None, rest_s=120, rir_plan="", rep_min=None):
    wid = workout["id"]
    pos = q1("SELECT COALESCE(MAX(position) + 1, 0) AS p FROM workout_exercises WHERE workout_id = ?", (wid,))["p"]
    variant = default_variant(workout["user"], exercise_id, wid)
    ex("""INSERT OR IGNORE INTO workout_exercises(workout_id, exercise_id, position, rest_s, variant, rep_min, rep_max)
          VALUES (?,?,?,?,?,?,?)""", (wid, exercise_id, pos, rest_s, variant, rep_min, reps if rep_min else None))
    prev = last_session(workout["user"], exercise_id, wid, variant or None)
    start = q1("SELECT COUNT(*) AS c FROM sets WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))["c"]
    uni = q1("SELECT unilateral FROM exercises WHERE id = ?", (exercise_id,))["unilateral"]
    for i in range(n_sets):
        p = prev[min(i, len(prev) - 1)] if prev else {"weight": 0, "reps": reps or 0, "reps_r": None}
        left = reps if reps and not prev else p["reps"]
        right = (p["reps_r"] if p["reps_r"] is not None else left) if uni else None
        kind = p.get("kind", "normal") if prev and i < len(prev) else "normal"
        # Target RIR: the routine's plan wins, else what was planned last time
        target = plan_for(rir_plan, i) if rir_plan else (p.get("target_rir") if prev and i < len(prev) else None)
        ex("""INSERT INTO sets(workout_id, exercise_id, position, weight, reps, reps_r, kind, target_rir)
              VALUES (?,?,?,?,?,?,?,?)""", (wid, exercise_id, start + i, p["weight"], left, right, kind, target))


# ---------- double progression ----------
# Work in a rep range (say 10 to 12). When a set reached the top of the range at the planned RIR last time,
# that set goes up in weight next time and the reps start again from the bottom.

DEFAULT_STEP = {("Barbell", "each"): 1.25, ("Barbell", "total"): 2.5, ("Dumbbell", "each"): 2.0}


def next_weight(user, e, weight):
    """The next weight up: the smallest heavier weight you have used on this exercise and machine (machine stacks
    have uneven steps, 27 > 32 > 36), else a standard step for the equipment."""
    step = DEFAULT_STEP.get((e["equipment"], e["weight_mode"]), 1.0 if e["weight_mode"] == "each" else 2.5)
    used = sorted({h["weight"] for h in done_sets(user, e["exercise_id"], variant=e.get("variant") or None)})
    heavier = [x for x in used if x > weight]
    if heavier and heavier[0] - weight <= step * 3:
        return heavier[0]
    return round(weight + step, 2)


def progression(user, we):
    """Sets ready to go up: last time, on the same machine, the set reached the top of the range with at least the
    planned RIR left (or no RIR recorded). Unilateral sets count the weaker side."""
    out = []
    for i, p in enumerate(we["previous"]):
        if p["kind"] != "normal" or p["weight"] <= 0 or i >= len(we["sets"]):
            continue
        reps = min(p["reps"], p["reps_r"]) if p["reps_r"] is not None else p["reps"]
        on_plan = p["target_rir"] is None or p["rir"] is None or p["rir"] >= p["target_rir"]
        if reps >= we["rep_max"] and on_plan:
            out.append({"position": we["sets"][i]["position"], "set_id": we["sets"][i]["id"], "from": p["weight"],
                        "to": next_weight(user, we, p["weight"])})
    return out


def workout_full(wid):
    w = q1("SELECT * FROM workouts WHERE id = ?", (wid,))
    if not w:
        raise HTTPException(404)
    w["exercises"] = []
    for we in q("""SELECT we.exercise_id, we.rest_s, we.note, we.superset, we.variant, we.rep_min, we.rep_max, e.variants,
                          e.name, e.muscle, e.equipment, e.weight_mode, e.unilateral
                   FROM workout_exercises we
                   JOIN exercises e ON e.id = we.exercise_id WHERE workout_id = ? ORDER BY we.position""", (wid,)):
        we["sets"] = q("""SELECT id, position, weight, reps, reps_r, done, kind, target_rir, rir FROM sets
                          WHERE workout_id = ? AND exercise_id = ? ORDER BY position""", (wid, we["exercise_id"]))
        exo(we)
        we["previous"] = last_session(w["user"], we["exercise_id"], wid, we["variant"] or None)
        we["last_note"] = last_note(w["user"], we["exercise_id"], wid)
        best = q1("""SELECT MAX(s.weight) AS m FROM sets s JOIN workouts x ON x.id = s.workout_id
                     WHERE x.user = ? AND s.exercise_id = ? AND s.done = 1 AND s.kind = 'normal' AND x.id != ?""",
                  (w["user"], we["exercise_id"], wid))
        we["best_weight"] = best["m"] or 0
        we["progress"] = progression(w["user"], we) if we["rep_max"] else []
        w["exercises"].append(we)
    return w


def summary(w):
    s = q1(f"""SELECT COUNT(*) AS sets, COALESCE(SUM({VOLUME_SQL}), 0) AS volume, COUNT(DISTINCT s.exercise_id) AS exercises
               FROM sets s JOIN exercises e ON e.id = s.exercise_id
               WHERE s.workout_id = ? AND s.done = 1 AND s.kind != 'warmup'""", (w["id"],))
    names = q("""SELECT e.name FROM workout_exercises we JOIN exercises e ON e.id = we.exercise_id
                 WHERE workout_id = ? ORDER BY position""", (w["id"],))
    return {**w, **s, "exercise_names": [n["name"] for n in names]}


@app.get("/api/workouts", tags=["Workouts"])
def list_workouts(user: str, limit: int = 50, offset: int = 0):
    rows = q("""SELECT * FROM workouts WHERE user = ? AND ended_at IS NOT NULL ORDER BY started_at DESC
                LIMIT ? OFFSET ?""", (user, limit, offset))
    return [summary(w) for w in rows]


@app.get("/api/workouts/active", tags=["Workouts"])
def active_workout(user: str):
    w = q1("SELECT id FROM workouts WHERE user = ? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1", (user,))
    return workout_full(w["id"]) if w else None


@app.post("/api/workouts", tags=["Workouts"])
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
    started = now()
    if body.day:
        local = datetime.fromisoformat(f"{body.day}T18:00:00").astimezone()  # Pi local time (TZ from the Supervisor)
        today = datetime.now(UTC).astimezone().date()
        if local.date() > today:
            raise HTTPException(422, "That day has not happened yet")
        if local.date() < today:
            started = local.astimezone(UTC).isoformat(timespec="seconds")
    with _lock:
        wid = ex("INSERT INTO workouts(user, name, routine_id, started_at) VALUES (?,?,?,?)",
                 (body.user, name, body.routine_id, started))
        w = q1("SELECT * FROM workouts WHERE id = ?", (wid,))
        for it in (routine or {}).get("items", []):
            add_exercise_to(w, it["exercise_id"], it["sets"], it["reps"], it["rest_s"], it["rir_plan"], it["rep_min"])
    return workout_full(wid)


@app.get("/api/workouts/{wid}", tags=["Workouts"])
def get_workout(wid: int):
    return workout_full(wid)


@app.patch("/api/workouts/{wid}", tags=["Workouts"])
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
            w = q1("SELECT started_at FROM workouts WHERE id = ?", (wid,))
            start = datetime.fromisoformat(w["started_at"])
            # Logged afterwards for a past day: give it a normal length instead of "26 hours"
            end = start + timedelta(minutes=75) if datetime.now(UTC) - start > timedelta(hours=12) else datetime.now(UTC)
            ex("UPDATE workouts SET ended_at = COALESCE(ended_at, ?) WHERE id = ?", (end.isoformat(timespec="seconds"), wid))
    return workout_full(wid)


@app.delete("/api/workouts/{wid}", tags=["Workouts"])
def delete_workout(wid: int):
    ex("DELETE FROM workouts WHERE id = ?", (wid,))
    return {"ok": True}


@app.post("/api/workouts/{wid}/exercises", tags=["Workouts"])
def add_exercise(wid: int, body: AddExercise):
    w = workout_full(wid)
    if any(e["exercise_id"] == body.exercise_id for e in w["exercises"]):
        raise HTTPException(409, "Exercise already in this workout")
    if not q1("SELECT id FROM exercises WHERE id = ?", (body.exercise_id,)):
        raise HTTPException(404, "Unknown exercise")
    with _lock:
        v = default_variant(w["user"], body.exercise_id, wid)
        prev = last_session(w["user"], body.exercise_id, wid, v or None)
        add_exercise_to(w, body.exercise_id, max(len(prev), 1))
    return workout_full(wid)


class WorkoutExercisePatch(BaseModel):
    note: str | None = Field(None, max_length=200, description="Shown next time next to 'Last time'")
    superset_next: bool | None = Field(None, description="true: do this exercise in rounds with the next one; false: leave")
    variant: str | None = Field(None, max_length=30,
                                description="Switch station; sets not ticked yet take that station's last values")


def switch_variant(wid, exercise_id, variant):
    vs = exo(q1("SELECT variants FROM exercises WHERE id = ?", (exercise_id,)))["variants"]
    if variant not in vs:
        raise HTTPException(422, f"Unknown station; this exercise has: {', '.join(vs) or 'none'}")
    w = q1("SELECT user FROM workouts WHERE id = ?", (wid,))
    ex("UPDATE workout_exercises SET variant = ? WHERE workout_id = ? AND exercise_id = ?", (variant, wid, exercise_id))
    prev = last_session(w["user"], exercise_id, wid, variant)
    if not prev:
        return
    for s in q("SELECT id, position FROM sets WHERE workout_id = ? AND exercise_id = ? AND done = 0 ORDER BY position",
               (wid, exercise_id)):
        p = prev[min(s["position"], len(prev) - 1)]
        ex("UPDATE sets SET weight = ?, reps = ?, reps_r = COALESCE(?, reps_r) WHERE id = ?",
           (p["weight"], p["reps"], p["reps_r"], s["id"]))


@app.patch("/api/workouts/{wid}/exercises/{exercise_id}", tags=["Workouts"], summary="Note, superset or station for an exercise")
def patch_workout_exercise(wid: int, exercise_id: int, body: WorkoutExercisePatch):
    rows = q("SELECT exercise_id, position, superset FROM workout_exercises WHERE workout_id = ? ORDER BY position", (wid,))
    me = next((r for r in rows if r["exercise_id"] == exercise_id), None)
    if not me:
        raise HTTPException(404, "Exercise not in workout")
    with _lock:
        if body.variant is not None:
            switch_variant(wid, exercise_id, body.variant)
        if body.note is not None:
            ex("UPDATE workout_exercises SET note = ? WHERE workout_id = ? AND exercise_id = ?",
               (body.note.strip(), wid, exercise_id))
        if body.superset_next is True:
            nxt = next((r for r in rows if r["position"] > me["position"]), None)
            if not nxt:
                raise HTTPException(409, "No exercise after this one to pair with")
            group = me["superset"] or nxt["superset"] or exercise_id
            for r in (me, nxt):
                ex("UPDATE workout_exercises SET superset = ? WHERE workout_id = ? AND exercise_id = ?",
                   (group, wid, r["exercise_id"]))
        elif body.superset_next is False and me["superset"]:
            ex("UPDATE workout_exercises SET superset = NULL WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
            left = [r for r in rows if r["superset"] == me["superset"] and r["exercise_id"] != exercise_id]
            if len(left) == 1:  # a superset of one is not a superset
                ex("UPDATE workout_exercises SET superset = NULL WHERE workout_id = ? AND exercise_id = ?",
                   (wid, left[0]["exercise_id"]))
    return workout_full(wid)


@app.delete("/api/workouts/{wid}/exercises/{exercise_id}", tags=["Workouts"])
def remove_exercise(wid: int, exercise_id: int):
    with _lock:
        ex("DELETE FROM sets WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
        ex("DELETE FROM workout_exercises WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
    return workout_full(wid)


@app.post("/api/sets", tags=["Workouts"])
def add_set(body: SetIn):
    w = workout_full(body.workout_id)
    we = next((e for e in w["exercises"] if e["exercise_id"] == body.exercise_id), None)
    if not we:
        raise HTTPException(404, "Exercise not in workout")
    if body.drop_after is not None:
        parent = next((x for x in we["sets"] if x["id"] == body.drop_after), None)
        if not parent:
            raise HTTPException(404, "Set not in this exercise")
        # After the parent and any drops already chained to it
        after = parent
        for x in we["sets"]:
            if x["position"] > after["position"] and x["kind"] == "drop":
                after = x
            elif x["position"] > after["position"]:
                break
        step = 1 if we["weight_mode"] == "each" else 2.5
        weight = max(0, round(after["weight"] * 0.8 / step) * step)
        right = 0 if we["unilateral"] else None
        with _lock:
            ex("UPDATE sets SET position = position + 1 WHERE workout_id = ? AND exercise_id = ? AND position > ?",
               (body.workout_id, body.exercise_id, after["position"]))
            ex("""INSERT INTO sets(workout_id, exercise_id, position, weight, reps, reps_r, kind, target_rir)
                  VALUES (?,?,?,?,0,?,'drop',0)""", (body.workout_id, body.exercise_id, after["position"] + 1, weight, right))
        return workout_full(body.workout_id)
    last = we["sets"][-1] if we["sets"] else {"weight": 0, "reps": 0, "reps_r": None, "position": -1, "target_rir": None}
    right = (last["reps_r"] if last["reps_r"] is not None else last["reps"]) if we["unilateral"] else None
    ex("INSERT INTO sets(workout_id, exercise_id, position, weight, reps, reps_r, target_rir) VALUES (?,?,?,?,?,?,?)",
       (body.workout_id, body.exercise_id, last["position"] + 1, last["weight"], last["reps"], right,
        last.get("target_rir") if last.get("kind", "normal") == "normal" else None))
    return workout_full(body.workout_id)


@app.patch("/api/sets/{sid}", tags=["Workouts"])
def patch_set(sid: int, body: SetPatch):
    s = q1("SELECT s.*, w.user FROM sets s JOIN workouts w ON w.id = s.workout_id WHERE s.id = ?", (sid,))
    if not s:
        raise HTTPException(404)
    with _lock:
        if body.weight is not None:
            ex("UPDATE sets SET weight = ? WHERE id = ?", (body.weight, sid))
        if body.reps is not None:
            ex("UPDATE sets SET reps = ? WHERE id = ?", (body.reps, sid))
        if body.reps_r is not None:
            ex("UPDATE sets SET reps_r = ? WHERE id = ?", (body.reps_r, sid))
        if body.kind is not None:
            ex("UPDATE sets SET kind = ? WHERE id = ?", (body.kind, sid))
        for col in ("rir", "target_rir"):
            v = getattr(body, col)
            if v is not None:
                ex(f"UPDATE sets SET {col} = ? WHERE id = ?", (None if v < 0 else v, sid))
        # Ticking a set without an RIR means the target was hit
        if body.done and body.rir is None:
            ex("UPDATE sets SET rir = target_rir WHERE id = ? AND rir IS NULL", (sid,))
        if body.done is not None:
            ex("UPDATE sets SET done = ?, done_at = ? WHERE id = ?", (int(body.done), now() if body.done else None, sid))
    s = q1("SELECT * FROM sets WHERE id = ?", (sid,))
    prs = []
    if s["done"] and s["kind"] == "normal":
        we = q1("SELECT variant FROM workout_exercises WHERE workout_id = ? AND exercise_id = ?",
                (s["workout_id"], s["exercise_id"]))
        history = done_sets(q1("SELECT user FROM workouts WHERE id = ?", (s["workout_id"],))["user"],
                            s["exercise_id"], exclude_workout=s["workout_id"], variant=(we or {}).get("variant") or None)
        prs = records_for(s["weight"], eff_reps(s), history)
    return {"set": s, "prs": prs}


def records_for(weight, reps, history):
    """Which records a completed set beats. The first time an exercise is logged sets no record."""
    if weight <= 0:  # bodyweight: most reps without added weight
        prev = [eff_reps(h) for h in history if h["weight"] <= 0]
        return ["reps"] if prev and reps > max(prev) else []
    loaded = [h for h in history if h["weight"] > 0]
    if not loaded:
        return []
    out = []
    if weight > max(h["weight"] for h in loaded):
        out.append("weight")
    if e1rm(weight, reps) > max(e1rm(h["weight"], eff_reps(h)) for h in loaded):
        out.append("e1rm")
    return out


@app.delete("/api/sets/{sid}", tags=["Workouts"])
def delete_set(sid: int):
    s = q1("SELECT workout_id FROM sets WHERE id = ?", (sid,))
    if not s:
        raise HTTPException(404)
    ex("DELETE FROM sets WHERE id = ?", (sid,))
    return workout_full(s["workout_id"])


# ---------- dashboard ----------

@app.get("/api/summary", tags=["Progress"])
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
        all_sets = done_sets(user, e["exercise_id"])
        for machine in sorted({h["variant"] or "" for h in all_sets}):  # records are per machine
            hist = [h for h in all_sets if (h["variant"] or "") == machine]
            for kind, value in (("e1rm", lambda h: e1rm(h["weight"], eff_reps(h))), ("reps", eff_reps)):
                rows = [h for h in hist if (h["weight"] > 0) == (kind == "e1rm")]
                best, best_set = 0, None
                for h in rows:
                    v = value(h)
                    if v > best:
                        best_set = {**h, "kind": kind, "value": v, "e1rm": e1rm(h["weight"], eff_reps(h))} if best else None
                        best = v
                if best_set and best_set["started_at"] >= cutoff:
                    recent.append({"exercise_id": e["exercise_id"], "name": e["name"], **best_set})
    recent.sort(key=lambda r: r["started_at"], reverse=True)
    return {"week": week, "total": total, "weeks": weeks, "recent_prs": recent[:8]}


@app.get("/api/export.csv", tags=["Progress"])
def export_csv(user: str):
    rows = q("""SELECT w.started_at, w.name AS workout, e.name AS exercise, s.position + 1 AS set_number,
                       s.weight, s.reps, s.reps_r AS reps_right, s.kind, s.rir FROM sets s JOIN workouts w ON w.id = s.workout_id
                JOIN exercises e ON e.id = s.exercise_id WHERE w.user = ? AND s.done = 1
                ORDER BY w.started_at, s.exercise_id, s.position""", (user,))
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=["started_at", "workout", "exercise", "set_number", "weight", "reps", "reps_right",
                                             "kind", "rir"])
    writer.writeheader()
    writer.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="gym-{user.lower()}.csv"'})


@app.get("/healthz", tags=["System"])
def healthz():
    q1("SELECT 1 AS ok")
    return {"ok": True}


# ---------- bulk data (scripts and agents) ----------

class ExportSet(BaseModel):
    weight: float = Field(ge=0, le=1000, description="kg, as the exercise's weight_mode says; 0 means bodyweight")
    reps: int = Field(ge=1, le=1000, description="Reps; on unilateral exercises the left side")
    reps_r: int | None = Field(None, ge=1, le=1000, description="Right side reps, unilateral exercises only")
    kind: Literal["normal", "warmup", "drop"] = "normal"
    rir: int | None = Field(None, ge=0, le=10, description="Reps in reserve left")


class ExportExercise(BaseModel):
    name: str
    variant: str = Field("", description="Station it was done on, if the exercise has stations")
    note: str = Field("", description="Note for next time (machine settings and the like)")
    sets: list[ExportSet]


class ExportWorkout(BaseModel):
    id: int
    user: str
    name: str
    started_at: str
    ended_at: str | None
    notes: str
    source: str = Field(description="'app' for workouts logged in the app, 'import' for bulk imports")
    import_batch: str | None
    import_key: str | None
    exercises: list[ExportExercise]


class ExportExerciseInfo(BaseModel):
    id: int
    name: str
    muscle: str
    equipment: str
    weight_mode: str
    unilateral: bool
    variants: list[str]


class ExportRoutineItem(BaseModel):
    name: str
    sets: int
    reps: int
    rep_min: int | None = None
    rest_s: int
    rir_plan: str = ""


class ExportRoutine(BaseModel):
    user: str
    name: str
    items: list[ExportRoutineItem]


class ExportFood(BaseModel):
    id: int
    source: str
    barcode: str | None
    name: str
    brand: str
    unit: str
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None
    sugar: float | None
    salt: float | None
    serving_g: float | None


class ExportFoodLog(BaseModel):
    user: str
    day: str
    meal: str
    food_id: int
    grams: float


class ExportGoals(BaseModel):
    user: str
    kcal: float | None
    protein: float | None
    carbs: float | None
    fat: float | None


class Export(BaseModel):
    api_version: str
    exported_at: str
    users: list[str]
    exercises: list[ExportExerciseInfo]
    routines: list[ExportRoutine]
    workouts: list[ExportWorkout]
    foods: list[ExportFood] = Field(description="Foods referenced by food_logs")
    food_logs: list[ExportFoodLog] = Field(description="What each person ate (day = local date)")
    nutrition_goals: list[ExportGoals]


@app.get("/api/export.json", tags=["Data"], response_model=Export, summary="Export everything as JSON")
def export_json(user: str | None = None, since: datetime | None = None):
    """Finished workouts with their completed sets (oldest first), routines and the exercise catalogue.
    Filter with `user` and/or `since` (ISO 8601, compared with `started_at`)."""
    who = [check_user(user)] if user else users()
    where, args = ["ended_at IS NOT NULL", f"user IN ({','.join('?' * len(who))})"], list(who)
    if since:
        where.append("started_at >= ?")
        args.append(as_utc(since))
    workouts = []
    for w in q(f"SELECT * FROM workouts WHERE {' AND '.join(where)} ORDER BY started_at", args):
        exs = []
        for we in q("""SELECT we.exercise_id, we.variant, we.note, e.name FROM workout_exercises we
                       JOIN exercises e ON e.id = we.exercise_id WHERE workout_id = ? ORDER BY we.position""", (w["id"],)):
            sets = q("""SELECT weight, reps, reps_r, kind, rir FROM sets WHERE workout_id = ? AND exercise_id = ? AND done = 1
                        ORDER BY position""", (w["id"], we["exercise_id"]))
            if sets:
                exs.append({"name": we["name"], "variant": we["variant"], "note": we["note"], "sets": sets})
        workouts.append({**w, "exercises": exs})
    routines = [{"user": r["user"], "name": r["name"], "items": r["items"]}
                for u in who for r in list_routines(u)]
    return {"api_version": API_VERSION, "exported_at": now(), "users": who,
            "exercises": [exo(e) for e in q("""SELECT id, name, muscle, equipment, weight_mode, unilateral, variants
                                               FROM exercises ORDER BY name COLLATE NOCASE""")],
            "routines": routines, "workouts": workouts, **nutrition_export(who, since)}


def nutrition_export(who, since):
    marks = ",".join("?" * len(who))
    args = list(who)
    where = f"user IN ({marks})"
    if since:
        where += " AND day >= ?"
        args.append(as_utc(since)[:10])
    logs = q(f"SELECT user, day, meal, food_id, grams FROM food_logs WHERE {where} ORDER BY day, id", args)
    ids = sorted({x["food_id"] for x in logs})
    foods = q(f"""SELECT id, source, barcode, name, brand, unit, kcal, protein, carbs, fat, fiber, sugar, salt, serving_g
                  FROM foods WHERE id IN ({','.join('?' * len(ids))})""", ids) if ids else []
    goals = q(f"SELECT user, kcal, protein, carbs, fat FROM nutrition_goals WHERE user IN ({marks})", list(who))
    return {"foods": foods, "food_logs": logs, "nutrition_goals": goals}


class ImportExercise(BaseModel):
    name: str = Field(min_length=1, max_length=80, description="Matched case-insensitively to the catalogue")
    muscle: str = Field("Other", description="Used only if the exercise has to be created")
    equipment: str = Field("Other", description="Used only if the exercise has to be created")
    weight_mode: WeightMode = Field("total", description="Used only if the exercise has to be created")
    unilateral: bool = Field(False, description="Used only if the exercise has to be created")
    variants: list[str] = Field([], description="Stations; added to the exercise if missing")
    variant: str = Field("", description="Station this was done on (added to the exercise's stations if new)")
    note: str = Field("", max_length=200, description="Note shown next time (machine settings and the like)")
    sets: list[ExportSet] = Field(min_length=1)


class ImportWorkout(BaseModel):
    user: str
    key: str = Field(min_length=1, max_length=120,
                     description="Stable id from the source (e.g. '2026-03-04-notes'). Re-importing the same key is skipped.")
    started_at: datetime = Field(description="ISO 8601. Without a timezone it is read as the Pi's local time.")
    duration_min: int = Field(60, ge=1, le=600)
    name: str = Field("Workout", max_length=60)
    notes: str = ""
    exercises: list[ImportExercise] = Field(min_length=1)


class ImportRequest(BaseModel):
    batch: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9._-]+$",
                       description="Label for this import; used to list and undo it")
    dry_run: bool = Field(True, description="Default true: validate and report only. Send false to write.")
    workouts: list[ImportWorkout] = Field(min_length=1, max_length=5000)


class ImportResult(BaseModel):
    dry_run: bool
    batch: str
    workouts_created: int
    sets_created: int
    skipped_existing_keys: list[str]
    new_exercises: list[str]
    snapshot: str | None = Field(description="Database copy taken before writing (null on dry run)")


class UndoRequest(BaseModel):
    batch: str
    dry_run: bool = True


class UndoResult(BaseModel):
    dry_run: bool
    batch: str
    workouts_deleted: int
    sets_deleted: int
    exercises_deleted: list[str]
    snapshot: str | None


class Batch(BaseModel):
    batch: str
    workouts: int
    first: str
    last: str
    imported_users: list[str]


def as_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive = Pi local time (TZ from the Supervisor)
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def snapshot(label: str) -> str:
    """Consistent copy of the live database before a bulk write. Keeps the 10 most recent."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = db.DATA_DIR / f"pre-{label}-{stamp}.db"
    with _lock:
        dst = sqlite3.connect(path)
        conn().backup(dst)
        dst.close()
    old = sorted(db.DATA_DIR.glob("pre-*.db"), key=lambda p: p.stat().st_mtime)
    for p in old[:-10]:
        p.unlink(missing_ok=True)
    return path.name


@app.post("/api/import", tags=["Data"], response_model=ImportResult, summary="Bulk import finished workouts")
def import_workouts(body: ImportRequest):
    """Creates finished workouts (marked `source = import`) with completed sets. Unknown exercises are created.
    Dry run by default. Idempotent: a (user, key) that already exists is skipped, never overwritten."""
    keys = [(w.user, w.key) for w in body.workouts]
    if len(set(keys)) != len(keys):
        raise HTTPException(422, "Duplicate (user, key) inside the request")
    for w in body.workouts:
        check_user(w.user)
    catalogue = {e["name"].lower(): e for e in q("SELECT id, name FROM exercises")}
    new_names, skipped, todo = {}, [], []
    for w in body.workouts:
        if q1("SELECT id FROM workouts WHERE user = ? AND import_key = ?", (w.user, w.key)):
            skipped.append(w.key)
            continue
        todo.append(w)
        for e in w.exercises:
            name = e.name.strip()
            if name.lower() not in catalogue and name.lower() not in new_names:
                new_names[name.lower()] = e
    result = {"dry_run": body.dry_run, "batch": body.batch, "workouts_created": len(todo),
              "sets_created": sum(len(e.sets) for w in todo for e in w.exercises),
              "skipped_existing_keys": skipped, "new_exercises": [e.name.strip() for e in new_names.values()],
              "snapshot": None}
    if body.dry_run or not todo:
        return result
    result["snapshot"] = snapshot(f"import-{body.batch}")
    with _lock:
        c = conn()
        c.execute("BEGIN")
        try:
            for e in new_names.values():
                c.execute("""INSERT INTO exercises(name, muscle, equipment, weight_mode, unilateral, created_by)
                             VALUES (?,?,?,?,?,?)""", (e.name.strip(), e.muscle, e.equipment, e.weight_mode,
                                                       int(e.unilateral), f"import:{body.batch}"))
            ids = {r["name"].lower(): r["id"] for r in c.execute("SELECT id, name FROM exercises")}
            for w in todo:  # stations named by the import join the exercise's list
                for e in w.exercises:
                    want = [*e.variants, *([e.variant] if e.variant else [])]
                    if want:
                        eid = ids[e.name.strip().lower()]
                        have = c.execute("SELECT variants FROM exercises WHERE id = ?", (eid,)).fetchone()[0]
                        c.execute("UPDATE exercises SET variants = ? WHERE id = ?",
                                  (clean_variants([*filter(None, have.split("|")), *want]), eid))
            for w in todo:
                start = as_utc(w.started_at)
                end = as_utc(w.started_at + timedelta(minutes=w.duration_min))
                wid = c.execute("""INSERT INTO workouts(user, name, started_at, ended_at, notes, source, import_batch, import_key)
                                   VALUES (?,?,?,?,?, 'import', ?, ?)""",
                                (w.user, w.name, start, end, w.notes, body.batch, w.key)).lastrowid
                merged: dict[int, list] = {}
                meta: dict[int, tuple] = {}
                for e in w.exercises:
                    eid = ids[e.name.strip().lower()]
                    merged.setdefault(eid, []).extend(e.sets)
                    meta.setdefault(eid, (e.variant.replace("|", "/").strip()[:30], e.note.strip()))
                for pos, (eid, sets) in enumerate(merged.items()):
                    c.execute("""INSERT INTO workout_exercises(workout_id, exercise_id, position, variant, note)
                                 VALUES (?,?,?,?,?)""", (wid, eid, pos, *meta[eid]))
                    for i, st in enumerate(sets):
                        c.execute("""INSERT INTO sets(workout_id, exercise_id, position, weight, reps, reps_r, kind, rir,
                                                      done, done_at) VALUES (?,?,?,?,?,?,?,?,1,?)""",
                                  (wid, eid, i, st.weight, st.reps, st.reps_r, st.kind, st.rir, end))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    return result


@app.get("/api/import/batches", tags=["Data"], response_model=list[Batch], summary="List import batches")
def import_batches():
    rows = q("""SELECT import_batch AS batch, COUNT(*) AS workouts, MIN(started_at) AS first, MAX(started_at) AS last,
                       GROUP_CONCAT(DISTINCT user) AS u FROM workouts WHERE source = 'import'
                GROUP BY import_batch ORDER BY MAX(id) DESC""")
    return [{**r, "imported_users": (r.pop("u") or "").split(",")} for r in rows]


@app.post("/api/import/undo", tags=["Data"], response_model=UndoResult, summary="Undo one import batch")
def undo_import(body: UndoRequest):
    """Deletes the workouts of one batch (only `source = import` rows) and exercises that batch created and nothing
    else uses. Dry run by default; snapshots the database before deleting."""
    wids = [r["id"] for r in q("SELECT id FROM workouts WHERE source = 'import' AND import_batch = ?", (body.batch,))]
    if not wids:
        raise HTTPException(404, f"No imported workouts in batch {body.batch!r}")
    marks = ",".join("?" * len(wids))
    n_sets = q1(f"SELECT COUNT(*) AS c FROM sets WHERE workout_id IN ({marks})", wids)["c"]
    created = q("SELECT id, name FROM exercises WHERE created_by = ?", (f"import:{body.batch}",))
    orphan = [e for e in created if not q1(f"""SELECT 1 FROM sets WHERE exercise_id = ? AND workout_id NOT IN ({marks})
                                                UNION SELECT 1 FROM routine_items WHERE exercise_id = ?""",
                                           (e["id"], *wids, e["id"]))]
    result = {"dry_run": body.dry_run, "batch": body.batch, "workouts_deleted": len(wids), "sets_deleted": n_sets,
              "exercises_deleted": [e["name"] for e in orphan], "snapshot": None}
    if body.dry_run:
        return result
    result["snapshot"] = snapshot(f"undo-{body.batch}")
    with _lock:
        c = conn()
        c.execute("BEGIN")
        try:
            c.execute(f"DELETE FROM workouts WHERE id IN ({marks})", wids)  # cascades to sets and workout_exercises
            for e in orphan:
                c.execute("DELETE FROM exercises WHERE id = ?", (e["id"],))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    return result


# ---------- nutrition ----------
# Foods come from Open Food Facts (barcode or online search, cached here) or are created by hand.
# Open Food Facts data: (c) Open Food Facts contributors, ODbL. Kept for private use in this household.

MEALS = ("breakfast", "lunch", "dinner", "snack")
Meal = Literal["breakfast", "lunch", "dinner", "snack"]
NUTRIENTS = ("kcal", "protein", "carbs", "fat", "fiber", "sugar", "salt")
OFF_FIELDS = ("code,product_name,product_name_pt,product_name_en,brands,nutriments,serving_quantity,serving_size,"
              "product_quantity_unit")
OFF_PRODUCT = os.environ.get("OFF_PRODUCT_URL", "https://world.openfoodfacts.org/api/v2/product/{code}.json?fields=" + OFF_FIELDS)
OFF_SEARCH = os.environ.get("OFF_SEARCH_URL", "https://pt.openfoodfacts.org/cgi/search.pl?search_terms={q}&search_simple=1"
                            "&json=1&page_size=20&fields=" + OFF_FIELDS)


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


@app.put("/api/foods/{food_id}/favorite", tags=["Nutrition"], summary="Add a food to favourites (or change its category)")
def set_favorite(food_id: int, body: FavoriteIn):
    check_user(body.user)
    if not q1("SELECT id FROM foods WHERE id = ?", (food_id,)):
        raise HTTPException(404)
    ex("""INSERT INTO food_favorites(user, food_id, category, created_at) VALUES (?,?,?,?)
          ON CONFLICT(user, food_id) DO UPDATE SET category = excluded.category""",
       (body.user, food_id, body.category.strip(), now()))
    return food_with_usage(q1("SELECT * FROM foods WHERE id = ?", (food_id,)), body.user)


@app.delete("/api/foods/{food_id}/favorite", tags=["Nutrition"], summary="Remove a food from favourites")
def unset_favorite(food_id: int, user: str):
    check_user(user)
    ex("DELETE FROM food_favorites WHERE user = ? AND food_id = ?", (user, food_id))
    return {"ok": True}


@app.get("/api/foods/favorites", tags=["Nutrition"], summary="Favourite foods, grouped by category")
def list_favorites(user: str):
    """Most used first inside each category. `categories` lists the categories in use, for pickers."""
    check_user(user)
    rows = q("""SELECT f.* FROM food_favorites v JOIN foods f ON f.id = v.food_id WHERE v.user = ?
                ORDER BY v.category COLLATE NOCASE, f.name COLLATE NOCASE""", (user,))
    foods = sorted((food_with_usage(r, user) for r in rows), key=lambda f: (f["category"].lower(), -f["times"]))
    return {"categories": sorted({f["category"] for f in foods if f["category"]}, key=str.lower), "foods": foods}


@app.get("/api/nutrition/suggestions", tags=["Nutrition"], summary="What you usually eat at this meal")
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


@app.post("/api/recipes", tags=["Nutrition"], summary="Create a recipe")
def create_recipe(body: RecipeIn):
    """A recipe is a food (source `recipe`) whose values per 100 g come from its ingredients and the finished
    weight. Log it like any food. Editing it changes past entries too, like editing a food."""
    check_user(body.user)
    with _lock:
        rid = ex("INSERT INTO foods(source, name, unit, created_by, updated_at) VALUES ('recipe', ?, 'g', ?, ?)",
                 (body.name.strip(), body.user, now()))
        return save_recipe(rid, body)


@app.get("/api/recipes/{rid}", tags=["Nutrition"], summary="A recipe with its ingredients")
def get_recipe(rid: int, user: str | None = None):
    return recipe_full(rid, user)


@app.put("/api/recipes/{rid}", tags=["Nutrition"], summary="Change a recipe")
def update_recipe(rid: int, body: RecipeIn):
    check_user(body.user)
    recipe_full(rid)
    with _lock:
        return save_recipe(rid, body)


def norm(text):
    """Lowercase, accents removed: 'Maçã' and 'maca' match."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if not unicodedata.combining(c))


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


def off_allowed():
    t = time.time()
    _off_calls[:] = [x for x in _off_calls if t - x < 60]
    if len(_off_calls) >= 8:
        return False
    _off_calls.append(t)
    return True


@app.get("/api/foods", tags=["Nutrition"], summary="Search foods (local, optionally Open Food Facts)")
def search_foods(term: str = Query("", alias="q", max_length=80), user: str | None = None, online: bool = False,
                 limit: int = 30):
    """Without `q`: this person's most used foods. With `q`: local matches ranked by relevance (built-in generic
    foods and your own first, accent-insensitive, English names work too).
    `online=true` also searches Open Food Facts (Portugal first) and caches the products. Upstream allows 10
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
            import urllib.parse
            try:
                data = off_get_json(OFF_SEARCH.format(q=urllib.parse.quote(term.strip())))
                for p in data.get("products", [])[:20]:
                    f = off_to_food(p)
                    if f:
                        found.append(upsert_food(f)["id"])
                _off_cache[key] = (time.time(), found)
            except Exception as e:  # noqa: BLE001  network errors must not break local search
                raise HTTPException(502, f"Open Food Facts did not answer: {e}") from e
    if term.strip():
        rows = rank_foods(term, user, found)
    else:
        rows = q("""SELECT f.*, COUNT(l.id) AS uses FROM foods f JOIN food_logs l ON l.food_id = f.id AND l.user = ?
                    GROUP BY f.id ORDER BY MAX(l.id) DESC LIMIT ?""", (user, limit))
    return [food_with_usage(r, user) for r in rows[:limit]]


@app.get("/api/foods/barcode/{code}", tags=["Nutrition"], summary="Look up a barcode")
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


@app.post("/api/foods", tags=["Nutrition"], summary="Create a food by hand")
def create_food(body: FoodIn):
    if body.barcode and q1("SELECT id FROM foods WHERE barcode = ?", (body.barcode,)):
        raise HTTPException(409, "A food with that barcode exists")
    data = body.model_dump(exclude={"user"})
    data.update(source="custom", created_by=body.user, updated_at=now())
    fid = ex(f"INSERT INTO foods({', '.join(data)}) VALUES ({', '.join('?' * len(data))})", list(data.values()))
    return q1("SELECT * FROM foods WHERE id = ?", (fid,))


@app.patch("/api/foods/{food_id}", tags=["Nutrition"], summary="Edit a food")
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


@app.get("/api/nutrition/day", tags=["Nutrition"], summary="One person's food for one day")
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


@app.post("/api/nutrition/entries", tags=["Nutrition"], summary="Log a food")
def add_entry(body: EntryIn):
    check_user(body.user)
    if not q1("SELECT id FROM foods WHERE id = ?", (body.food_id,)):
        raise HTTPException(404, "Unknown food")
    ex("INSERT INTO food_logs(user, day, meal, food_id, grams, logged_at) VALUES (?,?,?,?,?,?)",
       (body.user, body.day, body.meal, body.food_id, body.grams, now()))
    return nutrition_day(body.user, body.day)


@app.patch("/api/nutrition/entries/{eid}", tags=["Nutrition"], summary="Change grams or meal of a logged food")
def patch_entry(eid: int, body: EntryPatch):
    e = q1("SELECT user, day FROM food_logs WHERE id = ?", (eid,))
    if not e:
        raise HTTPException(404)
    for k, v in body.model_dump(exclude_none=True).items():
        ex(f"UPDATE food_logs SET {k} = ? WHERE id = ?", (v, eid))
    return nutrition_day(e["user"], e["day"])


@app.delete("/api/nutrition/entries/{eid}", tags=["Nutrition"], summary="Remove a logged food")
def delete_entry(eid: int):
    e = q1("SELECT user, day FROM food_logs WHERE id = ?", (eid,))
    if not e:
        raise HTTPException(404)
    ex("DELETE FROM food_logs WHERE id = ?", (eid,))
    return nutrition_day(e["user"], e["day"])


@app.post("/api/nutrition/copy", tags=["Nutrition"], summary="Repeat a meal or a whole day")
def copy_entries(body: CopyIn):
    check_user(body.user)
    where, args = "user = ? AND day = ?", [body.user, body.from_day]
    if body.meal:
        where += " AND meal = ?"
        args.append(body.meal)
    rows = q(f"SELECT meal, food_id, grams FROM food_logs WHERE {where} ORDER BY id", args)
    with _lock:
        for r in rows:
            ex("INSERT INTO food_logs(user, day, meal, food_id, grams, logged_at) VALUES (?,?,?,?,?,?)",
               (body.user, body.to_day, r["meal"], r["food_id"], r["grams"], now()))
    return nutrition_day(body.user, body.to_day)


@app.get("/api/nutrition/goals", tags=["Nutrition"], response_model=Goals, summary="Daily goals")
def get_goals(user: str):
    check_user(user)
    return q1("SELECT kcal, protein, carbs, fat FROM nutrition_goals WHERE user = ?", (user,)) or {}


@app.put("/api/nutrition/goals", tags=["Nutrition"], response_model=Goals, summary="Set daily goals")
def put_goals(user: str, body: Goals):
    check_user(user)
    ex("""INSERT INTO nutrition_goals(user, kcal, protein, carbs, fat) VALUES (?,?,?,?,?)
          ON CONFLICT(user) DO UPDATE SET kcal = excluded.kcal, protein = excluded.protein,
                                          carbs = excluded.carbs, fat = excluded.fat""",
       (user, body.kcal, body.protein, body.carbs, body.fat))
    return get_goals(user)


@app.get("/api/nutrition/history", tags=["Nutrition"], summary="Daily totals over a period")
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



# ---------- cardio ----------
# The protocol asks for cardio sessions every week (e.g. 2 x 35 min at 120 to 150 bpm). Logged by hand.

CARDIO_KINDS = ("Treadmill", "Bike", "Elliptical", "Stairs", "Outdoor", "Other")


class CardioIn(BaseModel):
    user: str
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Local date")
    kind: Literal["Treadmill", "Bike", "Elliptical", "Stairs", "Outdoor", "Other"] = "Treadmill"
    minutes: int = Field(ge=1, le=600)
    avg_bpm: int | None = Field(None, ge=40, le=230)
    notes: str = Field("", max_length=200)


class CardioGoal(BaseModel):
    user: str
    per_week: int = Field(ge=0, le=14)


def setting(user, key, default=None):
    r = q1("SELECT value FROM user_settings WHERE user = ? AND key = ?", (user, key))
    return r["value"] if r else default


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())  # Monday


@app.get("/api/cardio", tags=["Cardio"], summary="Cardio sessions and this week's count")
def list_cardio(user: str, days: int = Query(7, ge=1, le=400),
                until: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    """Sessions in the `days` days ending on `until` (default today), newest first, plus the weekly goal and how
    many sessions are logged in the current week (Monday to Sunday)."""
    check_user(user)
    end = date.fromisoformat(until) if until else datetime.now(UTC).astimezone().date()
    rows = q("SELECT * FROM cardio WHERE user = ? AND day > ? AND day <= ? ORDER BY day DESC, id DESC",
             (user, (end - timedelta(days=days)).isoformat(), end.isoformat()))
    today = datetime.now(UTC).astimezone().date()
    week = q1("SELECT COUNT(*) AS n, COALESCE(SUM(minutes), 0) AS m FROM cardio WHERE user = ? AND day >= ? AND day <= ?",
              (user, week_start(today).isoformat(), today.isoformat()))
    return {"sessions": rows, "goal_per_week": int(setting(user, "cardio_per_week", "2")),
            "this_week": week["n"], "this_week_minutes": week["m"]}


@app.post("/api/cardio", tags=["Cardio"], summary="Log a cardio session")
def add_cardio(body: CardioIn):
    check_user(body.user)
    if date.fromisoformat(body.day) > datetime.now(UTC).astimezone().date():
        raise HTTPException(422, "That day has not happened yet")
    cid = ex("INSERT INTO cardio(user, day, kind, minutes, avg_bpm, notes, created_at) VALUES (?,?,?,?,?,?,?)",
             (body.user, body.day, body.kind, body.minutes, body.avg_bpm, body.notes.strip(), now()))
    return q1("SELECT * FROM cardio WHERE id = ?", (cid,))


@app.delete("/api/cardio/{cid}", tags=["Cardio"], summary="Remove a cardio session")
def delete_cardio(cid: int):
    ex("DELETE FROM cardio WHERE id = ?", (cid,))
    return {"ok": True}


@app.put("/api/cardio/goal", tags=["Cardio"], summary="Sessions per week to aim for")
def set_cardio_goal(body: CardioGoal):
    check_user(body.user)
    ex("""INSERT INTO user_settings(user, key, value) VALUES (?, 'cardio_per_week', ?)
          ON CONFLICT(user, key) DO UPDATE SET value = excluded.value""", (body.user, str(body.per_week)))
    return {"per_week": body.per_week}


# ---------- rest timer push (through the Home Assistant companion app) ----------
# Web apps cannot ring on a locked iPhone. When the app goes to the background during a rest, it asks the Pi
# to send an HA push at the end of the rest; coming back to the app cancels it. Needs `homeassistant_api` and
# the add-on option `notify`.

_rest_tasks: dict = {}


def ha_notify(service, payload):
    """Calls an HA notify service through the Supervisor proxy (tests replace this function)."""
    import urllib.request
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise RuntimeError("no Supervisor token (homeassistant_api off, or not running as an add-on)")
    req = urllib.request.Request(f"http://supervisor/core/api/services/notify/{service}", method="POST",
                                 data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


class RestPush(BaseModel):
    user: str
    end_ms: int = Field(description="When the rest ends, Unix time in milliseconds")
    label: str = Field("", max_length=120, description="What comes next, shown in the notification")


@app.post("/api/rest/push", tags=["Workouts"], summary="Push when the rest ends")
async def schedule_rest_push(body: RestPush):
    """Replaces any pending rest push for this person. Ignored (`scheduled: false`) without a notify service."""
    import asyncio
    check_user(body.user)
    svc = notify_service(body.user)
    old = _rest_tasks.pop(body.user, None)
    if old:
        old.cancel()
    delay = body.end_ms / 1000 - datetime.now(UTC).timestamp()
    if not svc or delay < 1 or delay > 900:
        return {"scheduled": False}
    payload = {"title": "Rest over", "message": body.label or "Next set",
               "data": {"tag": "gym-rest", "push": {"sound": "default", "interruption-level": "time-sensitive"}}}

    async def fire():
        await asyncio.sleep(delay)
        _rest_tasks.pop(body.user, None)
        try:
            await asyncio.to_thread(ha_notify, svc, payload)
        except Exception as e:  # noqa: BLE001
            print(f"rest push failed: {e}")
    _rest_tasks[body.user] = asyncio.create_task(fire())
    return {"scheduled": True, "in_s": round(delay)}


@app.delete("/api/rest/push", tags=["Workouts"], summary="Cancel the pending rest push")
async def cancel_rest_push(user: str):
    t = _rest_tasks.pop(user, None)
    if t:
        t.cancel()
    return {"cancelled": bool(t)}


# ---------- food export ----------

@app.get("/api/export/food.csv", tags=["Progress"], summary="Every logged food as CSV")
def export_food_csv(user: str):
    check_user(user)
    rows = q("""SELECT l.day, l.meal, f.name, f.brand, l.grams, f.unit,
                       ROUND(f.kcal * l.grams / 100, 1) AS kcal, ROUND(f.protein * l.grams / 100, 1) AS protein,
                       ROUND(f.carbs * l.grams / 100, 1) AS carbs, ROUND(f.fat * l.grams / 100, 1) AS fat, f.barcode
                FROM food_logs l JOIN foods f ON f.id = l.food_id WHERE l.user = ? ORDER BY l.day, l.id""", (user,))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["day", "meal", "name", "brand", "grams", "unit", "kcal", "protein", "carbs", "fat",
                                        "barcode"])
    w.writeheader()
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="food-{user.lower()}.csv"'})
