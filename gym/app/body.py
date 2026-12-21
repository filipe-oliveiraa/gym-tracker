"""Body weight: daily weigh-ins, a smoothed trend, and the maintenance calories worked out from what you ate and
how the trend moved (an adaptive calorie target, in the spirit of MacroFactor and The Hacker's Diet)."""
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .core import _lock, check_user, ex, local_today, now, put_setting, q, q1, setting

router = APIRouter()

KCAL_PER_KG = 7700          # energy in a kilo of body mass change (fat and the rest), the usual working figure
ALPHA = 0.1                 # trend smoothing per day (The Hacker's Diet uses 0.1)
WINDOW_DAYS = 28            # intake and trend are compared over the last 4 weeks
NEED = {"weigh_ins": 8, "span_days": 14, "food_days": 10}
FULL_DAY_KCAL = 1000        # days logged below this are treated as incomplete and left out of the average


class WeightIn(BaseModel):
    user: str
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Local date of the weigh-in")
    kg: float = Field(gt=20, lt=400)


class GoalRate(BaseModel):
    user: str
    kg_per_week: float = Field(ge=-1.0, le=1.0, description="Wanted change: negative to lose, positive to gain")


def trend(entries):
    """Exponentially smoothed weight. Gaps between weigh-ins count as several days of smoothing."""
    out, t, last = [], None, None
    for e in entries:
        d = date.fromisoformat(e["day"])
        if t is None:
            t = e["kg"]
        else:
            a = 1 - (1 - ALPHA) ** max(1, (d - last).days)
            t = t + a * (e["kg"] - t)
        out.append({**e, "trend": round(t, 2)})
        last = d
    return out


def slope_per_day(points):
    """Least-squares slope (kg per day) through the raw weigh-ins. The smoothed trend lags behind a steady change
    (about 9 days at alpha 0.1), which would understate the rate over a 4-week window; a straight-line fit
    through the raw points has no lag and averages the daily noise out."""
    if len(points) < 2:
        return 0.0
    xs = [(date.fromisoformat(p["day"]) - date.fromisoformat(points[0]["day"])).days for p in points]
    ys = [p["kg"] for p in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den if den else 0.0


def weights(user, since=None):
    rows = q("SELECT day, kg FROM body_weights WHERE user = ? ORDER BY day", (user,))
    tr = trend(rows)
    return [r for r in tr if not since or r["day"] >= since]


@router.get("/api/body/weight", tags=["Body"], summary="Weigh-ins with the trend")
def get_weight(user: str, days: int = Query(90, ge=7, le=1000)):
    """Weigh-ins of the last `days` days, oldest first, each with the smoothed `trend`. `change_7d` is how much
    the trend moved in a week; `goal_rate` the wanted change per week."""
    check_user(user)
    today = local_today()
    rows = weights(user)
    shown = [r for r in rows if r["day"] > (today - timedelta(days=days)).isoformat()]
    week_ago = [r for r in rows if r["day"] <= (today - timedelta(days=7)).isoformat()]
    latest = rows[-1] if rows else None
    return {"entries": shown, "latest": latest,
            "change_7d": round(latest["trend"] - week_ago[-1]["trend"], 2) if latest and week_ago else None,
            "logged_today": bool(latest and latest["day"] == today.isoformat()),
            "goal_rate": float(setting(user, "weight_goal_rate", "0"))}


@router.put("/api/body/weight", tags=["Body"], summary="Log (or correct) a weigh-in")
def put_weight(body: WeightIn):
    check_user(body.user)
    if date.fromisoformat(body.day) > local_today():
        raise HTTPException(422, "That day has not happened yet")
    ex("""INSERT INTO body_weights(user, day, kg, created_at) VALUES (?,?,?,?)
          ON CONFLICT(user, day) DO UPDATE SET kg = excluded.kg""", (body.user, body.day, round(body.kg, 2), now()))
    return get_weight(body.user, 90)


@router.delete("/api/body/weight", tags=["Body"], summary="Remove a weigh-in")
def delete_weight(user: str, day: str):
    check_user(user)
    ex("DELETE FROM body_weights WHERE user = ? AND day = ?", (user, day))
    return {"ok": True}


@router.put("/api/body/goal-rate", tags=["Body"], summary="Wanted weight change per week")
def put_goal_rate(body: GoalRate):
    check_user(body.user)
    put_setting(body.user, "weight_goal_rate", round(body.kg_per_week, 2))
    return energy(body.user)


@router.get("/api/body/energy", tags=["Body"], summary="Maintenance calories and the suggested target")
def energy(user: str):
    """Maintenance = average daily intake - (weight change per day x 7700 kcal), over the last 4 weeks; the change is
    a straight-line fit through the weigh-ins.
    Needs enough data (`need`); until then `status` is `collecting` and `have` says how far along it is.
    `target` = maintenance + goal rate x 7700 / 7, rounded to 10 kcal; `difference` is against the current goal."""
    check_user(user)
    today = local_today()
    since = (today - timedelta(days=WINDOW_DAYS - 1)).isoformat()
    pts = weights(user, since)
    food = q("""SELECT l.day, SUM(f.kcal * l.grams / 100) AS kcal FROM food_logs l JOIN foods f ON f.id = l.food_id
                WHERE l.user = ? AND l.day >= ? AND l.day < ? GROUP BY l.day""", (user, since, today.isoformat()))
    full = [d["kcal"] for d in food if d["kcal"] >= FULL_DAY_KCAL]
    span = (date.fromisoformat(pts[-1]["day"]) - date.fromisoformat(pts[0]["day"])).days if pts else 0
    have = {"weigh_ins": len(pts), "span_days": span, "food_days": len(full)}
    goal_rate = float(setting(user, "weight_goal_rate", "0"))
    goals = q1("SELECT kcal, protein, carbs, fat FROM nutrition_goals WHERE user = ?", (user,)) or {}
    out = {"need": NEED, "have": have, "goal_rate": goal_rate, "current_goal": goals.get("kcal"), "window_days": WINDOW_DAYS}
    if any(have[k] < v for k, v in NEED.items()):
        return {**out, "status": "collecting"}
    intake = sum(full) / len(full)
    rate = slope_per_day(pts)
    maintenance = intake - rate * KCAL_PER_KG
    target = round((maintenance + goal_rate * KCAL_PER_KG / 7) / 10) * 10
    return {**out, "status": "ready", "intake_avg": round(intake), "rate_kg_week": round(rate * 7, 2),
            "maintenance": round(maintenance / 10) * 10, "target": target,
            "difference": round(target - goals["kcal"]) if goals.get("kcal") else None}


@router.post("/api/body/energy/apply", tags=["Body"], summary="Use the suggested calorie target")
def apply_energy(user: str):
    """Sets the calorie goal to the suggested target. Protein and fat goals stay; carbs take the difference
    (4 kcal per gram), so the macros still add up."""
    check_user(user)
    e = energy(user)
    if e["status"] != "ready":
        raise HTTPException(409, "Not enough data yet for a suggestion")
    g = q1("SELECT kcal, protein, carbs, fat FROM nutrition_goals WHERE user = ?", (user,)) or {}
    carbs = g.get("carbs")
    if carbs is not None and g.get("kcal"):
        carbs = max(0, round(carbs + (e["target"] - g["kcal"]) / 4))
    with _lock:
        ex("""INSERT INTO nutrition_goals(user, kcal, protein, carbs, fat) VALUES (?,?,?,?,?)
              ON CONFLICT(user) DO UPDATE SET kcal = excluded.kcal, carbs = excluded.carbs""",
           (user, e["target"], g.get("protein"), carbs, g.get("fat")))
    return q1("SELECT kcal, protein, carbs, fat FROM nutrition_goals WHERE user = ?", (user,))
