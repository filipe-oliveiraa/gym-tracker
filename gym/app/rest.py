"""Rest timer push through the Home Assistant companion app."""
import json
import os
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .core import _lock, check_user, ex, notify_service, now, q1, users
from .training import next_set, set_label, set_push_text, workout_full

router = APIRouter()


# ---------- rest timer push (through the Home Assistant companion app) ----------
# Web apps cannot ring on a locked iPhone. When the app goes to the background during a rest, it asks the Pi
# to send an HA push at the end of the rest; coming back to the app cancels it. Needs `homeassistant_api` and
# the add-on option `notify`.
_rest_tasks: dict = {}
_rest_state: dict = {}  # user -> {"end_ms", "label"} of a rest started from the notification button


def ha_notify(service, payload):
    """Calls an HA notify service through the Supervisor proxy (tests replace this function)."""
    import urllib.request
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise RuntimeError("no Supervisor token (homeassistant_api off, or not running as an add-on)")
    req = urllib.request.Request(f"http://supervisor/core/api/services/notify/{service}", method="POST",
                                 data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


REST_VOLUME = 0.4  # 0 to 1, volume of the critical rest-over sound


class RestPush(BaseModel):
    user: str
    end_ms: int = Field(description="When the rest ends, Unix time in milliseconds")
    label: str = Field("", max_length=120, description="What comes next, shown in the notification")


def _push(title, message, actions=False, user=None, loud=True, subtitle=None):
    """Notification payload. `actions` adds the "Done ✓" button that ticks the next set from the lock screen."""
    push = {"sound": {"name": "default", "critical": 1, "volume": REST_VOLUME}, "interruption-level": "critical"} \
        if loud else {"interruption-level": "passive"}
    # Critical alert: plays through silent mode and Focus and over music, at a moderate volume. Needs "Critical
    # Alerts" allowed for the Home Assistant app on the iPhone; without it iOS delivers a normal notification.
    data = {"tag": "gym-rest", "push": push}
    if subtitle:
        data["subtitle"] = subtitle
    if actions:
        data["actions"] = [{"action": f"{DONE_ACTION}{user}", "title": "Done ✓",
                            "activationMode": "background", "authenticationRequired": False}]
    return {"title": title, "message": message, "data": data}


def _schedule(user, svc, delay, payload):
    """Send `payload` after `delay` seconds, replacing this person's pending push."""
    import asyncio
    old = _rest_tasks.pop(user, None)
    if old:
        old.cancel()

    async def fire():
        await asyncio.sleep(max(0, delay))
        _rest_tasks.pop(user, None)
        try:
            await asyncio.to_thread(ha_notify, svc, payload)
        except Exception as e:  # noqa: BLE001
            print(f"rest push failed: {e}")
    _rest_tasks[user] = asyncio.create_task(fire())


def _next_text(user):
    """(title, body) for this person's next set, or None without an open workout or with nothing left."""
    w = q1("SELECT id FROM workouts WHERE user = ? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1", (user,))
    n = w and next_set(workout_full(w["id"]))
    return set_push_text(n) if n else None


def _go_push(user, text):
    """The rest-over push: the next set as the title, its numbers below, the button to tick it once done."""
    return _push(text[0], text[1], True, user, subtitle="Rest over")


@router.post("/api/rest/push", tags=["Workouts"], summary="Push when the rest ends")
async def schedule_rest_push(body: RestPush):
    """Replaces any pending rest push for this person. Ignored (`scheduled: false`) without a notify service.
    While the open workout has a set left, the push carries a "Done ✓" button (see `POST /api/rest/done`)."""
    check_user(body.user)
    svc = notify_service(body.user)
    old = _rest_tasks.pop(body.user, None)
    if old:
        old.cancel()
    delay = body.end_ms / 1000 - datetime.now(UTC).timestamp()
    if not svc or delay < 1 or delay > 900:
        return {"scheduled": False}
    text = _next_text(body.user)
    _schedule(body.user, svc, delay, _go_push(body.user, text) if text else _push("Rest over", body.label or "Next set"))
    return {"scheduled": True, "in_s": round(delay)}


@router.delete("/api/rest/push", tags=["Workouts"], summary="Cancel the pending rest push")
async def cancel_rest_push(user: str):
    t = _rest_tasks.pop(user, None)
    if t:
        t.cancel()
    return {"cancelled": bool(t)}


# ---------- "Done ✓" from the lock screen ----------
# The rest-over push has a "Done ✓" button. Tapping it fires the HA event `mobile_app_notification_action`; the
# add-on listens to HA events (`listen_actions`), ticks the next set with its pre-filled values, confirms it
# quietly and schedules the next rest-over push, again with the button. The phone never has to be unlocked.
DONE_ACTION = "GYM_DONE:"
HA_WS = "ws://supervisor/core/websocket"  # HA's websocket API through the Supervisor proxy


class DoneIn(BaseModel):
    user: str


class DoneOut(BaseModel):
    ticked: dict | None = Field(None, description="The set ticked (id, exercise, weight, reps), or null")
    label: str = Field(description="What comes next")
    rest_s: int = Field(0, description="Rest before the next set; 0 when it follows straight away or nothing is left")
    status: str = Field(description="`rest`, `now` (drop set or superset partner next), `finished` (all done) "
                                    "or `no_workout`")


def tick_next(user):
    """Ticks the next set of this person's open workout. Plain function, used by the endpoint and the listener."""
    w = q1("SELECT id FROM workouts WHERE user = ? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1", (user,))
    if not w:
        return {"ticked": None, "label": "No workout open", "rest_s": 0, "status": "no_workout"}
    full = workout_full(w["id"])
    n = next_set(full)
    if not n:
        return {"ticked": None, "label": set_label(None), "rest_s": 0, "status": "finished"}
    s, e = n["s"], n["e"]
    with _lock:
        ex("UPDATE sets SET rir = target_rir WHERE id = ? AND rir IS NULL", (s["id"],))
        ex("UPDATE sets SET done = 1, done_at = ? WHERE id = ? AND done = 0", (now(), s["id"]))
    ticked = {"id": s["id"], "exercise": e["name"], "weight": s["weight"], "reps": s["reps"],
              "what": set_label(n).split(", ", 1)[1], "title": set_push_text(n)[0]}
    n2 = next_set(workout_full(w["id"]))
    if not n2:
        return {"ticked": ticked, "label": set_label(None), "rest_s": 0, "status": "finished"}
    drop_next = n2["e"] is not None and n2["e"]["exercise_id"] == e["exercise_id"] and n2["s"]["kind"] == "drop" \
        and n2["i"] == n["i"] + 1
    same_round = e["superset"] and n2["e"]["superset"] == e["superset"] and \
        n2["e"]["exercise_id"] != e["exercise_id"] and n2["i"] == n["i"]
    nxt = {"next_title": set_push_text(n2)[0], "next_body": set_push_text(n2)[1]}
    if drop_next or same_round:
        return {"ticked": ticked, "label": set_label(n2, e), "rest_s": 0, "status": "now", **nxt}
    return {"ticked": ticked, "label": set_label(n2, e), "rest_s": int(e["rest_s"] or 120), "status": "rest", **nxt}


async def done_and_notify(user):
    """Tick the next set, then confirm it and schedule the next rest-over push."""
    import asyncio
    r = await asyncio.to_thread(tick_next, user)
    svc = notify_service(user)
    if not svc:
        return r
    old = _rest_tasks.pop(user, None)
    if old:
        old.cancel()

    async def send(payload):
        try:
            await asyncio.to_thread(ha_notify, svc, payload)
        except Exception as e:  # noqa: BLE001
            print(f"rest push failed: {e}")
    t = r["ticked"]
    done = f"✓ {t['title']}" if t else ""
    nxt = (r.get("next_title"), r.get("next_body"))
    if r["status"] == "rest":
        m, sec = divmod(r["rest_s"], 60)
        await send(_push(done, f"Rest {m}:{sec:02d}, then {nxt[0]}: {nxt[1]}", loud=False, subtitle="Done"))
        _schedule(user, svc, r["rest_s"], _go_push(user, nxt))
        _rest_state[user] = {"end_ms": int((datetime.now(UTC).timestamp() + r["rest_s"]) * 1000),
                             "label": f"Next: {r['label']}"}
    elif r["status"] == "now":
        await send(_push(nxt[0], nxt[1], True, user, subtitle="Now, no rest"))
    else:
        await send(_push(done or "Gym", r["label"], loud=False))
    return r


class RestState(BaseModel):
    end_ms: int = Field(0, description="When the rest started from the notification ends (0: none)")
    label: str = ""


@router.get("/api/rest/state", tags=["Workouts"], summary="The rest started from the notification button",
            response_model=RestState)
def rest_state(user: str):
    """Lets the app pick up the rest timer when it is opened after sets were ticked from the lock screen."""
    st = _rest_state.get(user) or {}
    if st.get("end_ms", 0) < datetime.now(UTC).timestamp() * 1000:
        return RestState()
    return RestState(**st)


@router.post("/api/rest/done", tags=["Workouts"], summary="Tick the next set (the notification's Done button)",
             response_model=DoneOut)
async def done_next(body: DoneIn):
    """Ticks the next set of the open workout with its pre-filled values (RIR = target), like a tap in the app.
    With a notify service it also confirms quietly and schedules the next rest-over push with the button.
    Safe to repeat only in the sense that each call ticks one more set: call it once per set done."""
    check_user(body.user)
    return await done_and_notify(body.user)


async def handle_event(data):
    """One `mobile_app_notification_action` event from HA. Ignores other buttons and unknown people."""
    action = (data or {}).get("action") or ""
    if not action.startswith(DONE_ACTION):
        return None
    user = action[len(DONE_ACTION):]
    if user not in users():
        return None
    return await done_and_notify(user)


async def listen_actions():
    """Subscribe to HA's notification button events through the Supervisor proxy, reconnecting on errors."""
    import asyncio

    import websockets
    token = os.environ.get("SUPERVISOR_TOKEN")
    while token:
        try:
            async with websockets.connect(HA_WS, max_size=2**22) as ws:
                await ws.recv()  # auth_required
                await ws.send(json.dumps({"type": "auth", "access_token": token}))
                if json.loads(await ws.recv()).get("type") != "auth_ok":
                    raise RuntimeError("HA websocket auth failed")
                await ws.send(json.dumps({"id": 1, "type": "subscribe_events",
                                          "event_type": "mobile_app_notification_action"}))
                res = json.loads(await ws.recv())
                if not res.get("success"):
                    raise RuntimeError(f"HA refused the subscription: {res.get('error')}")
                print("listening for notification buttons")
                async for raw in ws:
                    m = json.loads(raw)
                    if m.get("type") == "event":
                        print(f"notification button: {(m['event'].get('data') or {}).get('action')}")
                        try:
                            await handle_event(m["event"].get("data"))
                        except Exception as e:  # noqa: BLE001
                            print(f"notification button failed: {e}")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            print(f"HA event listener: {e}; retrying in 30 s")
            await asyncio.sleep(30)
