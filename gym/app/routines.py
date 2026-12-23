"""Per-person routines (workout templates), their order and plans, and the week's checklist."""

from datetime import UTC, datetime, time, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .core import _lock, check_user, ex, local_today, put_setting, q, q1, setting, week_start
from .training import parse_plan, routine_full

router = APIRouter()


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


class RoutineIn(BaseModel):
    user: str
    name: str = Field(min_length=1, max_length=60)
    plan: str = Field("", max_length=40, description="Plan this routine belongs to (\"Lisboa\", \"Home\"); empty = no plan")
    items: list[RoutineItem] = []


@router.get("/api/routines", tags=["Routines"])
def list_routines(user: str):
    return [routine_full(r["id"]) for r in q("SELECT id FROM routines WHERE user = ? ORDER BY position, id", (user,))]


def save_items(rid, items):
    ex("DELETE FROM routine_items WHERE routine_id = ?", (rid,))
    for i, it in enumerate(items):
        plan = ",".join(str(v) for v in parse_plan(it.rir_plan))
        rep_min = it.rep_min if it.rep_min and it.rep_min < it.reps else None
        ex("""INSERT INTO routine_items(routine_id, exercise_id, position, sets, reps, rep_min, rest_s, rir_plan)
              VALUES (?,?,?,?,?,?,?,?)""", (rid, it.exercise_id, i, it.sets, it.reps, rep_min, it.rest_s, plan))


@router.post("/api/routines", tags=["Routines"])
def create_routine(body: RoutineIn):
    check_user(body.user)
    with _lock:
        last = q1("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM routines WHERE user = ?", (body.user,))["p"]
        rid = ex("INSERT INTO routines(user, name, position, plan) VALUES (?,?,?,?)",
                 (body.user, body.name.strip(), last, body.plan.strip()))
        save_items(rid, body.items)
    return routine_full(rid)


class RoutineOrder(BaseModel):
    user: str
    ids: list[int] = Field(description="All of this person's routine ids, in the new order (= the week's order)")


@router.put("/api/routines/order", tags=["Routines"], summary="Reorder routines (the week's checklist follows this order)")
def order_routines(body: RoutineOrder):
    check_user(body.user)
    mine = {r["id"] for r in q("SELECT id FROM routines WHERE user = ?", (body.user,))}
    if set(body.ids) != mine or len(body.ids) != len(mine):
        raise HTTPException(422, "Send every routine of this person exactly once")
    with _lock:
        for pos, rid in enumerate(body.ids):
            ex("UPDATE routines SET position = ? WHERE id = ?", (pos, rid))
    return list_routines(body.user)


@router.put("/api/routines/{rid}", tags=["Routines"])
def update_routine(rid: int, body: RoutineIn):
    routine_full(rid)
    with _lock:
        ex("UPDATE routines SET name = ?, plan = ? WHERE id = ?", (body.name.strip(), body.plan.strip(), rid))
        save_items(rid, body.items)
    return routine_full(rid)


@router.delete("/api/routines/{rid}", tags=["Routines"])
def delete_routine(rid: int):
    ex("DELETE FROM routines WHERE id = ?", (rid,))
    return {"ok": True}


# ---------- the week: a checklist of the active plan ----------
# Each routine of the plan is ticked once a workout of it is finished this week (Monday to Sunday, local time), in
# any order. The next is the first one not done yet. Nothing carries over: every Monday starts clean.
def _utc(d):
    return datetime.combine(d, time()).astimezone().astimezone(UTC).isoformat()


def plans_of(user):
    return [r["plan"] for r in q("""SELECT plan, MIN(position) AS p FROM routines WHERE user = ? AND plan != ''
                                    GROUP BY plan ORDER BY p""", (user,))]


def active_plan(user):
    """The chosen plan; without a choice, the plan of the last finished workout's routine, else the first plan."""
    plans = plans_of(user)
    chosen = setting(user, "plan")
    if chosen in plans:
        return chosen
    last = q1("""SELECT r.plan FROM workouts w JOIN routines r ON r.id = w.routine_id
                 WHERE w.user = ? AND w.ended_at IS NOT NULL AND r.plan != '' ORDER BY w.started_at DESC LIMIT 1""", (user,))
    return last["plan"] if last else (plans[0] if plans else "")


class WeekRoutine(BaseModel):
    id: int
    name: str
    plan: str
    exercises: int
    done_day: str | None = Field(None, description="Local day it was done this week, or null")


class Week(BaseModel):
    plan: str = Field(description="Active plan (empty: the person has no plans, all routines count)")
    plans: list[str]
    start: str = Field(description="Monday of this week")
    routines: list[WeekRoutine] = Field(description="The active plan's routines, in order")
    next_id: int | None = Field(None, description="First routine not done this week; null when all are done")
    done: int
    total: int
    streak: int = Field(0, description="Weeks in a row with every routine of the plan done (this week counts once complete)")


@router.get("/api/week", tags=["Routines"], summary="This week's checklist of the active plan", response_model=Week)
def week(user: str):
    check_user(user)
    plan = active_plan(user)
    rs = q("SELECT id, name, plan FROM routines WHERE user = ? AND (? = '' OR plan = ?) ORDER BY position, id",
           (user, plan, plan))
    start = week_start(local_today())
    done = q("""SELECT routine_id, name, started_at FROM workouts WHERE user = ? AND ended_at IS NOT NULL
                AND started_at >= ? AND started_at < ? ORDER BY started_at""",
             (user, _utc(start), _utc(start + timedelta(days=7))))
    out = []
    for r in rs:
        hit = next((w for w in done if w["routine_id"] == r["id"] or (not w["routine_id"] and w["name"] == r["name"])), None)
        n = q1("SELECT COUNT(*) AS n FROM routine_items WHERE routine_id = ?", (r["id"],))["n"]
        day = datetime.fromisoformat(hit["started_at"]).astimezone().date().isoformat() if hit else None
        out.append(WeekRoutine(id=r["id"], name=r["name"], plan=r["plan"], exercises=n, done_day=day))
    nxt = next((r.id for r in out if not r.done_day), None)
    return Week(plan=plan, plans=plans_of(user), start=start.isoformat(), routines=out, next_id=nxt,
                done=sum(1 for r in out if r.done_day), total=len(out), streak=_streak(user, rs, start, nxt is None))


def _streak(user, rs, start, this_week_done):
    """Complete weeks in a row, counting back from last week (plus this one once it is complete)."""
    if not rs:
        return 0
    ids, names = {r["id"] for r in rs}, {r["name"]: r["id"] for r in rs}
    n = 1 if this_week_done else 0
    for k in range(1, 105):
        a = start - timedelta(days=7 * k)
        got = {w["routine_id"] if w["routine_id"] in ids else names.get(w["name"])
               for w in q("""SELECT routine_id, name FROM workouts WHERE user = ? AND ended_at IS NOT NULL
                             AND started_at >= ? AND started_at < ?""", (user, _utc(a), _utc(a + timedelta(days=7))))}
        if not ids <= got:
            break
        n += 1
    return n


class PlanIn(BaseModel):
    user: str
    plan: str = Field(description="One of this person's plans")


@router.put("/api/week/plan", tags=["Routines"], summary="Choose the plan you are following", response_model=Week)
def choose_plan(body: PlanIn):
    check_user(body.user)
    if body.plan not in plans_of(body.user):
        raise HTTPException(422, "Not one of this person's plans")
    put_setting(body.user, "plan", body.plan)
    return week(body.user)
