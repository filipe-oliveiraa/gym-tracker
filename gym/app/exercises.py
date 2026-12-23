"""Exercise catalogue (shared) and per-person statistics."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .core import WeightMode, check_user, clean_variants, e1rm, eff_reps, ex, exo, q, q1, set_volume
from .training import default_variant, done_sets

router = APIRouter()


class ExerciseIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    muscle: str = "Other"
    equipment: str = "Other"
    weight_mode: WeightMode = Field("total", description="'total' (bar + plates, machine) or 'each' (per dumbbell/side)")
    unilateral: bool = Field(False, description="One side at a time: sets record left and right reps")
    variants: list[str] = Field([], max_length=6, description="Stations or machines, e.g. ['Big cables', 'Small cables']")
    unit: Literal["reps", "seconds"] = Field("reps", description="'seconds' for holds (plank): sets keep seconds in `reps`")
    user: str | None = None


class ExercisePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    muscle: str | None = None
    equipment: str | None = None
    weight_mode: WeightMode | None = None
    unilateral: bool | None = None
    variants: list[str] | None = Field(None, max_length=6, description="Stations or machines; [] removes them")
    unit: Literal["reps", "seconds"] | None = None


@router.get("/api/exercises", tags=["Exercises"])
def list_exercises(user: str | None = None):
    rows = q("""SELECT e.*, (SELECT MAX(w.started_at) FROM sets s JOIN workouts w ON w.id = s.workout_id
                             WHERE s.exercise_id = e.id AND s.done = 1 AND w.user = ?) AS last_used
                FROM exercises e ORDER BY e.name COLLATE NOCASE""", (user,))
    return [exo(r) for r in rows]


@router.post("/api/exercises", tags=["Exercises"])
def create_exercise(body: ExerciseIn):
    name = body.name.strip()
    found = q1("SELECT * FROM exercises WHERE name = ? COLLATE NOCASE", (name,))
    if found:
        return exo(found)
    eid = ex("""INSERT INTO exercises(name, muscle, equipment, weight_mode, unilateral, variants, created_by, unit)
                VALUES (?,?,?,?,?,?,?,?)""",
             (name, body.muscle, body.equipment, body.weight_mode, int(body.unilateral), clean_variants(body.variants),
              body.user, body.unit))
    return exo(q1("SELECT * FROM exercises WHERE id = ?", (eid,)))


@router.patch("/api/exercises/{exercise_id}", tags=["Exercises"], summary="Edit an exercise")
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


@router.get("/api/exercises/{exercise_id}/stats", tags=["Exercises"])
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
