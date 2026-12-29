"""Shared helpers: database access, time, users, small formatters. No routes."""
import json
import os
import sqlite3
import threading
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import HTTPException

from . import db
from .text import norm

STATIC = Path(__file__).parent / "static"
API_VERSION = "2.6.0"  # bump on API changes (minor: additive, major: breaking); independent of the add-on version
VERSION = os.environ.get("GYM_VERSION", "dev")
_conn = None
_lock = threading.RLock()


def conn():
    global _conn
    if _conn is None:
        _conn = db.connect()
    return _conn


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql, args=()):
    with _lock:
        return conn().execute(sql, args).lastrowid


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def e1rm(weight, reps):
    """Epley estimate; unreliable above ~12 reps so those count as their weight only."""
    if reps <= 0 or weight <= 0:
        return 0.0
    if reps == 1 or reps > 12:
        return float(weight)
    return round(weight * (1 + reps / 30), 1)


def eff_reps(st):
    """Reps that count for records: a unilateral set is as good as its weaker side."""
    rr = st.get("reps_r")
    return min(st["reps"], rr) if rr is not None else st["reps"]


def set_volume(st, exercise):
    """kg moved: 'each' loads count twice; unilateral sets add both sides."""
    w = st["weight"]
    if exercise.get("unilateral"):
        return w * (st["reps"] + (st.get("reps_r") if st.get("reps_r") is not None else st["reps"]))
    return w * st["reps"] * (2 if exercise.get("weight_mode") == "each" else 1)


# Same rule in SQL (needs the sets table as s and exercises as e)
VOLUME_SQL = """s.weight * (CASE WHEN e.unilateral = 1 THEN s.reps + COALESCE(s.reps_r, s.reps)
                               WHEN e.weight_mode = 'each' THEN 2 * s.reps ELSE s.reps END)"""


def users():
    raw = os.environ.get("GYM_USERS")
    if raw:
        return [u.strip() for u in raw.split(",") if u.strip()]
    opts = db.DATA_DIR / "options.json"
    if opts.exists():
        found = json.loads(opts.read_text()).get("users") or []
        if found:
            return found
    found, demo = people_with_data(), ["Alex", "Sam"]
    return found if set(found) - set(demo) else demo


def people_with_data():
    """Used without the `users` option: the people already in the database, so nobody loses their profile."""
    tables = ("workouts", "routines", "food_logs", "nutrition_goals", "user_settings", "body_weights")
    return [r["user"] for r in q(" UNION ".join(f"SELECT DISTINCT user FROM {t}" for t in tables) + " ORDER BY 1")]


def notify_service(user):
    """HA notify service for a person: the add-on option `notify` ("Alex=mobile_app_alex_iphone"), or else the one phone
    in Home Assistant with that name in it."""
    raw = os.environ.get("GYM_NOTIFY")
    entries = raw.split(",") if raw else []
    opts = db.DATA_DIR / "options.json"
    if not raw and opts.exists():
        entries = json.loads(opts.read_text()).get("notify") or []
    for e in entries:
        name, _, svc = e.partition("=")
        if name.strip().lower() == (user or "").lower() and svc.strip():
            return svc.strip().removeprefix("notify.")
    return phone_named(user)


_phones: dict[str, tuple[float, list[str]]] = {}


def ha_phones():
    """The `mobile_app_*` notify services Home Assistant has, asked at most once an hour (a minute after an error)."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return []
    until, found = _phones.get("all", (0, []))
    if time.time() < until:
        return found
    try:
        req = urllib.request.Request("http://supervisor/core/api/services", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=4) as r:
            domains = json.load(r)
        found, keep = [s for d in domains if d["domain"] == "notify" for s in d["services"] if s.startswith("mobile_app_")], 3600
    except (OSError, ValueError, KeyError):
        keep = 60
    _phones["all"] = (time.time() + keep, found)
    return found


def phone_named(user):
    name = norm(user or "").replace(" ", "_")
    hits = [s for s in ha_phones() if name and name in s.removeprefix("mobile_app_").split("_")] if name else []
    return hits[0] if len(hits) == 1 else None  # two phones with that name: the option has to say which


def check_user(user):
    if user not in users():
        raise HTTPException(400, f"Unknown user {user!r}")
    return user


# ---------- exercises ----------
WeightMode = Literal["total", "each"]


def clean_variants(vs):
    out = []
    for v in vs:
        v = v.replace("|", "/").strip()[:30]
        if v and v.lower() not in (o.lower() for o in out):
            out.append(v)
    return "|".join(out)


def exo(row):
    """Exercise row for the API: variants as a list."""
    if row is not None:
        row["variants"] = [v for v in (row.get("variants") or "").split("|") if v]
    return row


def as_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive = Pi local time (TZ from the Supervisor)
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def snapshot(label: str) -> str:
    """Consistent copy of the live database before a bulk write. Keeps the 10 most recent."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = db.DATA_DIR / f"pre-{label}-{stamp}.db"
    with _lock:
        dst = sqlite3.connect(path)
        conn().backup(dst)
        dst.close()
    old = sorted(db.DATA_DIR.glob("pre-*.db"), key=lambda p: p.stat().st_mtime)
    for p in old[:-10]:
        p.unlink(missing_ok=True)
    return path.name


def setting(user, key, default=None):
    """A per-person setting from `user_settings` (cardio goal, weight goal rate, ...)."""
    r = q1("SELECT value FROM user_settings WHERE user = ? AND key = ?", (user, key))
    return r["value"] if r else default


def put_setting(user, key, value):
    ex("""INSERT INTO user_settings(user, key, value) VALUES (?, ?, ?)
          ON CONFLICT(user, key) DO UPDATE SET value = excluded.value""", (user, key, str(value)))


def local_today():
    """Today in the Pi's local time zone (the Supervisor sets TZ)."""
    return datetime.now(UTC).astimezone().date()


def week_start(day):
    return day - timedelta(days=day.weekday())  # Monday
