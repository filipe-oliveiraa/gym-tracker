"""Cardio sessions and the weekly goal."""
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .core import check_user, ex, now, q, q1

router = APIRouter()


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


@router.get("/api/cardio", tags=["Cardio"], summary="Cardio sessions and this week's count")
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


@router.post("/api/cardio", tags=["Cardio"], summary="Log a cardio session")
def add_cardio(body: CardioIn):
    check_user(body.user)
    if date.fromisoformat(body.day) > datetime.now(UTC).astimezone().date():
        raise HTTPException(422, "That day has not happened yet")
    cid = ex("INSERT INTO cardio(user, day, kind, minutes, avg_bpm, notes, created_at) VALUES (?,?,?,?,?,?,?)",
             (body.user, body.day, body.kind, body.minutes, body.avg_bpm, body.notes.strip(), now()))
    return q1("SELECT * FROM cardio WHERE id = ?", (cid,))


@router.delete("/api/cardio/{cid}", tags=["Cardio"], summary="Remove a cardio session")
def delete_cardio(cid: int):
    ex("DELETE FROM cardio WHERE id = ?", (cid,))
    return {"ok": True}


@router.put("/api/cardio/goal", tags=["Cardio"], summary="Sessions per week to aim for")
def set_cardio_goal(body: CardioGoal):
    check_user(body.user)
    ex("""INSERT INTO user_settings(user, key, value) VALUES (?, 'cardio_per_week', ?)
          ON CONFLICT(user, key) DO UPDATE SET value = excluded.value""", (body.user, str(body.per_week)))
    return {"per_week": body.per_week}
