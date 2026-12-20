"""Bulk export and import for scripts and agents (dry run by default, snapshot, undo per batch)."""
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .core import API_VERSION, WeightMode, _lock, as_utc, check_user, clean_variants, conn, exo, now, q, q1, snapshot, users
from .routines import list_routines

router = APIRouter()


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


@router.get("/api/export.json", tags=["Data"], response_model=Export, summary="Export everything as JSON")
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


@router.post("/api/import", tags=["Data"], response_model=ImportResult, summary="Bulk import finished workouts")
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


@router.get("/api/import/batches", tags=["Data"], response_model=list[Batch], summary="List import batches")
def import_batches():
    rows = q("""SELECT import_batch AS batch, COUNT(*) AS workouts, MIN(started_at) AS first, MAX(started_at) AS last,
                       GROUP_CONCAT(DISTINCT user) AS u FROM workouts WHERE source = 'import'
                GROUP BY import_batch ORDER BY MAX(id) DESC""")
    return [{**r, "imported_users": (r.pop("u") or "").split(",")} for r in rows]


@router.post("/api/import/undo", tags=["Data"], response_model=UndoResult, summary="Undo one import batch")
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
