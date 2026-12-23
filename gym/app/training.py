"""Training logic shared by the routers: last session, prefill, progression, records, workout view."""

from fastapi import HTTPException

from .core import VOLUME_SQL, e1rm, eff_reps, ex, exo, q, q1


def done_sets(user, exercise_id, exclude_workout=None, variant=None):
    """Completed working sets, oldest first. With a variant (machine), only sets done on that machine:
    weights on a big and a small cable tower are not comparable."""
    return q("""SELECT s.weight, s.reps, s.reps_r, s.workout_id, w.started_at, we.variant FROM sets s
                JOIN workouts w ON w.id = s.workout_id
                LEFT JOIN workout_exercises we ON we.workout_id = s.workout_id AND we.exercise_id = s.exercise_id
                WHERE w.user = ? AND s.exercise_id = ? AND s.done = 1 AND s.kind = 'normal' AND w.id IS NOT ?
                  AND (? IS NULL OR COALESCE(we.variant, '') = ?)
                ORDER BY w.started_at, s.position""", (user, exercise_id, exclude_workout, variant, variant))


def parse_plan(plan):
    vals = [int(x) for x in plan.replace(",", " ").split() if x.strip().isdigit()]
    return [min(v, 10) for v in vals]


def plan_for(plan, i):
    vals = parse_plan(plan or "")
    return (vals[i] if i < len(vals) else vals[-1]) if vals else None


def routine_full(rid):
    r = q1("SELECT * FROM routines WHERE id = ?", (rid,))
    if not r:
        raise HTTPException(404)
    r["items"] = q("""SELECT ri.exercise_id, ri.sets, ri.reps, ri.rep_min, ri.rest_s, ri.rir_plan, e.name FROM routine_items ri
                      JOIN exercises e ON e.id = ri.exercise_id WHERE routine_id = ? ORDER BY position""", (rid,))
    return r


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
                          e.name, e.muscle, e.equipment, e.weight_mode, e.unilateral, e.unit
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


def next_set(w):
    """The set to do next in a workout, in the same order the app marks it (supersets go round by round).
    Returns {"e": exercise, "s": set, "i": index} or None when every set is done."""
    exs = w["exercises"]
    k = 0
    while k < len(exs):
        g = exs[k]["superset"]
        if not g:
            for i, s in enumerate(exs[k]["sets"]):
                if not s["done"]:
                    return {"e": exs[k], "s": s, "i": i}
            k += 1
            continue
        group = []
        while k < len(exs) and exs[k]["superset"] == g:
            group.append(exs[k])
            k += 1
        for i in range(max(len(e["sets"]) for e in group)):
            for e in group:
                if i < len(e["sets"]) and not e["sets"][i]["done"]:
                    return {"e": e, "s": e["sets"][i], "i": i}
    return None


def set_label(n, cur=None):
    """What the app shows for the next set: "Bench Press, set 2, 80 kg × 8, RIR 2" (no name for the same exercise)."""
    if not n:
        return "All sets done: open the app to finish"
    e, s = n["e"], n["s"]
    what = {"warmup": "warm-up", "drop": "drop set"}.get(s["kind"]) or \
        f"set {sum(1 for x in e['sets'][:n['i'] + 1] if x['kind'] == 'normal')}"
    w = f"{s['weight']:g} kg{' each' if e.get('weight_mode') == 'each' else ''}"
    reps = f"{s['reps']}/{s['reps_r']}" if e.get("unilateral") and s.get("reps_r") is not None else f"{s['reps']}"
    if e.get("unit") == "seconds":
        reps = f"{s['reps']} s"
    rir = f", RIR {s['target_rir']}" if s.get("target_rir") is not None else ""
    name = "" if cur is not None and e["exercise_id"] == cur["exercise_id"] else f"{e['name']}, "
    return f"{name}{what}, {w} × {reps}{rir}"


def set_push_text(n):
    """Notification text for the next set: a title you can read at a glance and the numbers on their own line.
    ("Lateral Raise, set 2 of 3", "6 kg for 12 reps, RIR 2")."""
    e, s = n["e"], n["s"]
    w = f"{s['weight']:g} kg"
    if e.get("unit") == "seconds":
        hold = f"{s['reps']} s" + (f" with {w}" if s["weight"] > 0 else "")
        k = sum(1 for x in e["sets"][:n["i"] + 1] if x["kind"] == "normal")
        return f"{e['name']}, set {k} of {sum(1 for x in e['sets'] if x['kind'] == 'normal')}", hold
    if s["kind"] == "drop":
        return f"{e['name']}, drop set", f"{w} to failure"
    if s["kind"] == "warmup":
        return f"{e['name']}, warm-up", f"{w} for {s['reps']} reps"
    normal = [x for x in e["sets"] if x["kind"] == "normal"]
    k = sum(1 for x in e["sets"][:n["i"] + 1] if x["kind"] == "normal")
    reps = f"{s['reps']}+{s['reps_r']}" if e.get("unilateral") and s.get("reps_r") is not None else f"{s['reps']}"
    rir = f", RIR {s['target_rir']}" if s.get("target_rir") is not None else ""
    return f"{e['name']}, set {k} of {len(normal)}", f"{w} for {reps} reps{rir}"
