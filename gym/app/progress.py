"""Dashboard summary and CSV exports."""
import csv
import io
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, Query
from fastapi.responses import Response

from .core import check_user, e1rm, eff_reps, local_today, q, q1, week_start
from .training import done_sets

router = APIRouter()


# ---------- sets per muscle ----------
# The hypertrophy literature counts hard sets per muscle per week; about 10 to 20 is the usual productive range.
MUSCLE_RANGE = (10, 20)


def local_midnight_utc(d):
    """Start of a local day as a UTC timestamp string, to compare with workouts.started_at."""
    return datetime.combine(d, time()).astimezone().astimezone(UTC).isoformat()


@router.get("/api/progress/muscles", tags=["Progress"], summary="Working sets per muscle in a week")
def muscles_week(user: str, week: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$",
                                                       description="Any day of the week (Monday to Sunday); default this week")):
    """Done working sets (warm-ups and drop sets not counted) per primary muscle of each exercise, Monday to
    Sunday in local time, with the exercises behind each count. `range` is the usual productive weekly range."""
    check_user(user)
    start = week_start(date.fromisoformat(week) if week else local_today())
    end = start + timedelta(days=7)
    rows = q("""SELECT e.muscle, e.name, w.started_at FROM sets s JOIN workouts w ON w.id = s.workout_id
                JOIN exercises e ON e.id = s.exercise_id
                WHERE w.user = ? AND s.done = 1 AND s.kind = 'normal'
                  AND w.started_at >= ? AND w.started_at < ?""",
             (user, local_midnight_utc(start), local_midnight_utc(end)))
    per = {}
    for r in rows:
        m = per.setdefault(r["muscle"], {"muscle": r["muscle"], "sets": 0, "exercises": {}})
        m["sets"] += 1
        m["exercises"][r["name"]] = m["exercises"].get(r["name"], 0) + 1
    out = sorted(per.values(), key=lambda m: (-m["sets"], m["muscle"]))
    for m in out:
        m["exercises"] = [{"name": n, "sets": c} for n, c in sorted(m["exercises"].items(), key=lambda x: -x[1])]
    return {"from": start.isoformat(), "to": (end - timedelta(days=1)).isoformat(), "range": list(MUSCLE_RANGE),
            "muscles": out, "total_sets": sum(m["sets"] for m in out)}


# ---------- strength: what is going up, what has stalled ----------
# Compares each session's best working set. Epley without the 12-rep cap, so a rep gained at 15 reps counts too
# (only the order matters here, not the estimate itself). Only the station used last time, recent exercises only.
STALL_SESSIONS = 3      # this many sessions in a row without beating the best before them
RECENT_DAYS = 21        # exercises not done for longer are left out
WINDOW_DAYS = 84


def _score(w, reps):
    return w * (1 + reps / 30) if w > 0 else reps


def _best_text(b):
    return f"{b['weight']:g} kg × {b['reps']}" if b["weight"] > 0 else f"{b['reps']} reps"


def strength_trends(user):
    since = (datetime.now(UTC) - timedelta(days=WINDOW_DAYS)).isoformat()
    rows = q("""SELECT s.exercise_id, e.name, COALESCE(we.variant, '') AS variant, w.id AS wid, w.started_at,
                       s.weight, s.reps, s.reps_r
                FROM sets s JOIN workouts w ON w.id = s.workout_id JOIN exercises e ON e.id = s.exercise_id
                LEFT JOIN workout_exercises we ON we.workout_id = s.workout_id AND we.exercise_id = s.exercise_id
                WHERE w.user = ? AND w.ended_at IS NOT NULL AND s.done = 1 AND s.kind = 'normal' AND w.started_at >= ?
                ORDER BY w.started_at""", (user, since))
    per = {}
    for r in rows:
        ex_ = per.setdefault(r["exercise_id"], {"name": r["name"], "sessions": {}})
        reps = eff_reps(r)
        sess = ex_["sessions"].setdefault(r["wid"], {"at": r["started_at"], "variant": r["variant"], "best": None})
        sc = _score(r["weight"], reps)
        if sess["best"] is None or sc > sess["best"]["score"]:
            sess["best"] = {"score": sc, "weight": r["weight"], "reps": reps}
    recent = (datetime.now(UTC) - timedelta(days=RECENT_DAYS)).isoformat()
    out = []
    for eid, ex_ in per.items():
        sessions = list(ex_["sessions"].values())
        last_variant = sessions[-1]["variant"]
        sessions = [x for x in sessions if x["variant"] == last_variant]
        if sessions[-1]["at"] < recent or len(sessions) < 2:
            continue
        best = [x["best"] for x in sessions]
        status, note = "steady", ""
        before = max(best[:-1], key=lambda b: b["score"])
        if best[-1]["score"] > before["score"] + 1e-9:
            status = "up"
            dw, dr = best[-1]["weight"] - before["weight"], best[-1]["reps"] - before["reps"]
            note = f"+{dw:g} kg" if dw > 0 else f"+{dr} rep{'s' if dr != 1 else ''}" if dr > 0 else "new best"
        elif len(best) > STALL_SESSIONS:
            old = max(best[:-STALL_SESSIONS], key=lambda b: b["score"])
            if max(b["score"] for b in best[-STALL_SESSIONS:]) <= old["score"] + 1e-9:
                status, note = "stalled", f"{STALL_SESSIONS} sessions without beating {_best_text(old)}"
        out.append({"exercise_id": eid, "name": ex_["name"], "variant": last_variant or None, "status": status,
                    "best": _best_text(best[-1]), "note": note, "sessions": len(best), "last": sessions[-1]["at"]})
    out.sort(key=lambda x: x["last"], reverse=True)
    return out


@router.get("/api/progress/strength", tags=["Progress"], summary="Exercises going up and stalled")
def strength(user: str):
    """Per exercise done in the last 3 weeks (12 weeks of history, the station used last time): `up` when the
    last session's best set beats every earlier one, `stalled` after 3 sessions in a row without beating the best
    before them, else `steady`. `best` is the last session's best set, `note` says what changed."""
    check_user(user)
    ex_ = strength_trends(user)
    return {"up": [x for x in ex_ if x["status"] == "up"][:3],
            "stalled": [x for x in ex_ if x["status"] == "stalled"][:3],
            "exercises": ex_}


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
