"""Per-person routines (workout templates) and their order, which is the rotation."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .core import _lock, check_user, ex, q, q1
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
        rid = ex("INSERT INTO routines(user, name, position) VALUES (?,?,?)", (body.user, body.name.strip(), last))
        save_items(rid, body.items)
    return routine_full(rid)


class RoutineOrder(BaseModel):
    user: str
    ids: list[int] = Field(description="All of this person's routine ids, in the new order (= rotation order)")


@router.put("/api/routines/order", tags=["Routines"], summary="Reorder routines (the rotation follows this order)")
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
        ex("UPDATE routines SET name = ? WHERE id = ?", (body.name.strip(), rid))
        save_items(rid, body.items)
    return routine_full(rid)


@router.delete("/api/routines/{rid}", tags=["Routines"])
def delete_routine(rid: int):
    ex("DELETE FROM routines WHERE id = ?", (rid,))
    return {"ok": True}
