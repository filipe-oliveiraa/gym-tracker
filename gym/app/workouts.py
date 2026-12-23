"""Logging: workouts, their exercises and sets."""
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .core import _lock, check_user, eff_reps, ex, now, q, q1
from .training import (
    add_exercise_to,
    default_variant,
    done_sets,
    last_session,
    records_for,
    routine_full,
    summary,
    switch_variant,
    workout_full,
)

router = APIRouter()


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


@router.get("/api/workouts", tags=["Workouts"])
def list_workouts(user: str, limit: int = 50, offset: int = 0):
    rows = q("""SELECT * FROM workouts WHERE user = ? AND ended_at IS NOT NULL ORDER BY started_at DESC
                LIMIT ? OFFSET ?""", (user, limit, offset))
    return [summary(w) for w in rows]


@router.get("/api/workouts/active", tags=["Workouts"])
def active_workout(user: str):
    w = q1("SELECT id FROM workouts WHERE user = ? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1", (user,))
    return workout_full(w["id"]) if w else None


@router.post("/api/workouts", tags=["Workouts"])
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


@router.get("/api/workouts/{wid}", tags=["Workouts"])
def get_workout(wid: int):
    return workout_full(wid)


@router.patch("/api/workouts/{wid}", tags=["Workouts"])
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
            # Logged afterwards for a past day (dated 18:00 that day, so at least 6 h ago): a normal length instead of
            # "26 hours". No real session lasts 5 h.
            end = start + timedelta(minutes=75) if datetime.now(UTC) - start > timedelta(hours=5) else datetime.now(UTC)
            ex("UPDATE workouts SET ended_at = COALESCE(ended_at, ?) WHERE id = ?", (end.isoformat(timespec="seconds"), wid))
            name_after_routine(wid)
    return workout_full(wid)


AUTO_NAMES = ("Workout", "Morning workout", "Afternoon workout", "Evening workout")


def name_after_routine(wid):
    """An empty workout that turned out to be one of your routines takes its name (and link), so History and the
    rotation see "Push" instead of "Evening workout". Needs most exercises in common both ways (60%)."""
    w = q1("SELECT user, name, routine_id FROM workouts WHERE id = ?", (wid,))
    if w["routine_id"] or w["name"] not in AUTO_NAMES:
        return
    done = {r["exercise_id"] for r in q("SELECT DISTINCT exercise_id FROM sets WHERE workout_id = ? AND done = 1", (wid,))}
    best, score = None, 0.0
    for r in q("SELECT id, name FROM routines WHERE user = ?", (w["user"],)):
        items = {x["exercise_id"] for x in q("SELECT exercise_id FROM routine_items WHERE routine_id = ?", (r["id"],))}
        if not items or not done:
            continue
        s = len(done & items) / max(len(done), len(items))
        if s > score:
            best, score = r, s
    if best and score >= 0.6:
        ex("UPDATE workouts SET name = ?, routine_id = ? WHERE id = ?", (best["name"], best["id"], wid))


@router.delete("/api/workouts/{wid}", tags=["Workouts"])
def delete_workout(wid: int):
    ex("DELETE FROM workouts WHERE id = ?", (wid,))
    return {"ok": True}


@router.post("/api/workouts/{wid}/exercises", tags=["Workouts"])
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


@router.patch("/api/workouts/{wid}/exercises/{exercise_id}", tags=["Workouts"],
               summary="Note, superset or station for an exercise")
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


class ReplaceIn(BaseModel):
    exercise_id: int = Field(description="The exercise to do instead")


@router.post("/api/workouts/{wid}/exercises/{exercise_id}/replace", tags=["Workouts"],
             summary="Swap an exercise (machine taken)")
def replace_exercise(wid: int, exercise_id: int, body: ReplaceIn):
    """Puts another exercise in this one's place. Sets not ticked yet move to the new exercise, prefilled from its
    own last session and keeping their targets (reps, RIR); ticked sets stay with the original, which then stays
    just above. Each exercise keeps its own history."""
    w = workout_full(wid)
    old = next((e for e in w["exercises"] if e["exercise_id"] == exercise_id), None)
    if not old:
        raise HTTPException(404, "Exercise not in workout")
    if any(e["exercise_id"] == body.exercise_id for e in w["exercises"]):
        raise HTTPException(409, "That exercise is already in this workout")
    new = q1("SELECT id, unilateral FROM exercises WHERE id = ?", (body.exercise_id,))
    if not new:
        raise HTTPException(404, "Unknown exercise")
    pos = q1("SELECT position FROM workout_exercises WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))["position"]
    todo = [s for s in old["sets"] if not s["done"]]
    keep_old = any(s["done"] for s in old["sets"])
    with _lock:
        if keep_old:
            ex("UPDATE workout_exercises SET position = position + 1 WHERE workout_id = ? AND position > ?", (wid, pos))
        variant = default_variant(w["user"], body.exercise_id, wid)
        ex("""INSERT INTO workout_exercises(workout_id, exercise_id, position, rest_s, variant, rep_min, rep_max, superset)
              VALUES (?,?,?,?,?,?,?,?)""", (wid, body.exercise_id, pos + 1 if keep_old else pos, old["rest_s"], variant,
                                            old["rep_min"], old["rep_max"], None if keep_old else old["superset"]))
        prev = last_session(w["user"], body.exercise_id, wid, variant or None)
        normal = [p for p in prev if p.get("kind", "normal") == "normal"] or prev
        for i, s in enumerate(todo or [{"reps": old["rep_max"] or 10, "target_rir": None, "kind": "normal"}]):
            p = normal[min(i, len(normal) - 1)] if normal else None
            weight = p["weight"] if p else 0
            reps = s["reps"] if s["kind"] != "normal" or not p or old["rep_max"] else p["reps"]
            right = reps if new["unilateral"] else None
            ex("""INSERT INTO sets(workout_id, exercise_id, position, weight, reps, reps_r, kind, target_rir)
                  VALUES (?,?,?,?,?,?,?,?)""", (wid, body.exercise_id, i, weight, reps, right, s["kind"], s["target_rir"]))
        ex("DELETE FROM sets WHERE workout_id = ? AND exercise_id = ? AND done = 0", (wid, exercise_id))
        if not keep_old:
            ex("DELETE FROM workout_exercises WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
    return workout_full(wid)


@router.delete("/api/workouts/{wid}/exercises/{exercise_id}", tags=["Workouts"])
def remove_exercise(wid: int, exercise_id: int):
    with _lock:
        ex("DELETE FROM sets WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
        ex("DELETE FROM workout_exercises WHERE workout_id = ? AND exercise_id = ?", (wid, exercise_id))
    return workout_full(wid)


@router.post("/api/sets", tags=["Workouts"])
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


@router.patch("/api/sets/{sid}", tags=["Workouts"])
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


@router.delete("/api/sets/{sid}", tags=["Workouts"])
def delete_set(sid: int):
    s = q1("SELECT workout_id FROM sets WHERE id = ?", (sid,))
    if not s:
        raise HTTPException(404)
    ex("DELETE FROM sets WHERE id = ?", (sid,))
    return workout_full(s["workout_id"])
