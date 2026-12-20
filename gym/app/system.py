"""App config and health."""
import json
import os
import time

from fastapi import APIRouter, Request

from .core import notify_service, q1, users

router = APIRouter()


@router.get("/api/config", tags=["System"])
def config(request: Request):
    # Under HA ingress, HA tells us who is logged in.
    ha_user = request.headers.get("X-Remote-User-Display-Name") or request.headers.get("X-Remote-User-Name")
    match = next((u for u in users() if ha_user and u.lower() in ha_user.lower()), None)
    return {"users": users(), "ingress_user": match, "https_url": https_url(),
            "push_users": [u for u in users() if notify_service(u)]}


_https = {"at": 0.0, "url": None}


def https_url():
    """https://<host>.<tailnet>.ts.net/ when the add-on runs its own Tailscale node with HTTPS (cached 60 s)."""
    import subprocess
    if time.time() - _https["at"] < 60:
        return _https["url"]
    url = None
    sock = os.environ.get("TS_SOCK", "/tmp/tailscaled.sock")
    if os.path.exists(sock):
        try:
            out = subprocess.run(["tailscale", f"--socket={sock}", "status", "--json", "--self", "--peers=false"],
                                 capture_output=True, text=True, timeout=3)
            name = json.loads(out.stdout).get("Self", {}).get("DNSName", "").rstrip(".")
            url = f"https://{name}/" if name else None
        except (OSError, ValueError, subprocess.SubprocessError):
            url = None
    _https.update(at=time.time(), url=url)
    return url


@router.get("/healthz", tags=["System"])
def healthz():
    q1("SELECT 1 AS ok")
    return {"ok": True}
