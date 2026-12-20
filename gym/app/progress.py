"""Dashboard summary and CSV exports."""
import csv
import io
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from fastapi.responses import Response

from .core import check_user, e1rm, eff_reps, q, q1
from .training import done_sets

router = APIRouter()


# ---------- dashboard ----------
@router.get("/api/summary", tags=["Progress"])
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


@router.get("/api/export.csv", tags=["Progress"])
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


# ---------- food export ----------
@router.get("/api/export/food.csv", tags=["Progress"], summary="Every logged food as CSV")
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
