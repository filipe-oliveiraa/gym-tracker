"""Rest timer push through the Home Assistant companion app."""
import json
import os
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .core import check_user, notify_service

router = APIRouter()


# ---------- rest timer push (through the Home Assistant companion app) ----------
# Web apps cannot ring on a locked iPhone. When the app goes to the background during a rest, it asks the Pi
# to send an HA push at the end of the rest; coming back to the app cancels it. Needs `homeassistant_api` and
# the add-on option `notify`.
_rest_tasks: dict = {}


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


@router.post("/api/rest/push", tags=["Workouts"], summary="Push when the rest ends")
async def schedule_rest_push(body: RestPush):
    """Replaces any pending rest push for this person. Ignored (`scheduled: false`) without a notify service."""
    import asyncio
    check_user(body.user)
    svc = notify_service(body.user)
    old = _rest_tasks.pop(body.user, None)
    if old:
        old.cancel()
    delay = body.end_ms / 1000 - datetime.now(UTC).timestamp()
    if not svc or delay < 1 or delay > 900:
        return {"scheduled": False}
    payload = {"title": "Rest over", "message": body.label or "Next set",
               "data": {"tag": "gym-rest", "push": {
                   # Critical alert: plays through silent mode and Focus and over music, at a moderate volume.
                   # Needs "Critical Alerts" allowed for the Home Assistant app on the iPhone; without it iOS
                   # delivers it as a normal notification.
                   "sound": {"name": "default", "critical": 1, "volume": REST_VOLUME},
                   "interruption-level": "critical"}}}

    async def fire():
        await asyncio.sleep(delay)
        _rest_tasks.pop(body.user, None)
        try:
            await asyncio.to_thread(ha_notify, svc, payload)
        except Exception as e:  # noqa: BLE001
            print(f"rest push failed: {e}")
    _rest_tasks[body.user] = asyncio.create_task(fire())
    return {"scheduled": True, "in_s": round(delay)}


@router.delete("/api/rest/push", tags=["Workouts"], summary="Cancel the pending rest push")
async def cancel_rest_push(user: str):
    t = _rest_tasks.pop(user, None)
    if t:
        t.cancel()
    return {"cancelled": bool(t)}
