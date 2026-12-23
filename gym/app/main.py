"""Gym Tracker: FastAPI app. Wires the routers (one module per area), the network guard, static files and pages.

Modules: core (database and shared helpers), training (prefill, progression, records), and the routers exercises,
routines, workouts, progress, data, nutrition, cardio, rest and system. See docs/architecture.md.
"""
import asyncio
import contextlib
import json
import os

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from . import body, cardio, data, db, exercises, nutrition, progress, rest, routines, system, workouts
from .core import API_VERSION, STATIC, VERSION, notify_service, users

TAGS = [
    {"name": "Workouts", "description": "Logging: workouts, their exercises and sets. Used by the app."},
    {"name": "Exercises", "description": "Shared exercise catalogue and per-person statistics."},
    {"name": "Routines", "description": "Per-person workout templates, with rep ranges for progression hints."},
    {"name": "Cardio", "description": "Cardio sessions per person and a weekly goal."},
    {"name": "Body", "description": "Body weight, its trend, and maintenance calories worked out from intake and trend."},
    {"name": "Progress", "description": "Summaries and CSV export."},
    {"name": "Nutrition", "description": "Foods (Open Food Facts cache and hand-made), what each person ate, goals."},
    {"name": "Data", "description": "Bulk export and import for scripts and agents. Import is dry-run by default, "
                                    "idempotent per (user, key), snapshots the database before writing and can be "
                                    "undone per batch."},
    {"name": "System", "description": "App config and health."},
]


@contextlib.asynccontextmanager
async def lifespan(_app):
    # Notification buttons ("Done ✓" on the rest-over push) arrive as HA events; only as an add-on with a notify service
    task = None
    if os.environ.get("SUPERVISOR_TOKEN") and any(notify_service(u) for u in users()):
        task = asyncio.create_task(rest.listen_actions())
    yield
    if task:
        task.cancel()


app = FastAPI(
    lifespan=lifespan,
    title="Gym Tracker API",
    version=API_VERSION,
    description="Local gym log for the household. No authentication: reachable only on the home LAN, the tailnet "
                "and through Home Assistant ingress. Times are ISO 8601; stored in UTC. Weights in kg.",
    openapi_tags=TAGS,
    openapi_url=None,  # served below with ingress-aware servers
    docs_url=None,     # Swagger UI below, with assets bundled in the image (no CDN)
    redoc_url=None,
)


app.add_middleware(GZipMiddleware, minimum_size=800)


def lan_access():
    """Add-on option `lan_access`: false blocks the plain port for devices on the home network. Allowed then:
    localhost (Tailscale HTTPS proxy, healthcheck) and the Supervisor network (HA ingress, the Terminal add-on)."""
    raw = os.environ.get("GYM_LAN_ACCESS")
    if raw is not None:
        return raw.lower() != "false"
    opts = db.DATA_DIR / "options.json"
    return json.loads(opts.read_text()).get("lan_access", True) if opts.exists() else True


@app.middleware("http")
async def only_trusted_networks(request: Request, call_next):
    import ipaddress
    if not lan_access():
        host = request.client.host if request.client else ""
        try:
            ip = ipaddress.ip_address(host)
            nets = ("172.30.32.0/23", "100.64.0.0/10")  # Supervisor network, Tailscale addresses
            trusted = ip.is_loopback or any(ip in ipaddress.ip_network(n) for n in nets)
        except ValueError:
            trusted = host in ("testclient", "testserver")
        if not trusted:
            return Response("Not available on the home network. Open https://gym.<tailnet>.ts.net with Tailscale on.",
                            status_code=403, media_type="text/plain")
    return await call_next(request)


class CachedStatic(StaticFiles):
    """Assets are referenced with ?v=<version>, so the browser may keep them for a long time."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


app.mount("/static", CachedStatic(directory=STATIC), name="static")


# ---------- pages ----------
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    html = (STATIC / "index.html").read_text().replace("?v=1", f"?v={VERSION}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/api/openapi.json", include_in_schema=False)
def openapi_schema(request: Request):
    schema = app.openapi()
    prefix = request.headers.get("X-Ingress-Path")
    if prefix:  # under HA ingress "Try it out" must call through the ingress prefix
        schema = {**schema, "servers": [{"url": prefix}]}
    return schema


@app.get("/api/docs", include_in_schema=False)
def swagger_ui():
    # Relative URLs: works on the direct port and below the ingress prefix
    return get_swagger_ui_html(openapi_url="openapi.json", title="Gym Tracker API",
                               swagger_js_url="../static/vendor/swagger-ui/swagger-ui-bundle.js?v=5.36.0",
                               swagger_css_url="../static/vendor/swagger-ui/swagger-ui.css?v=5.36.0",
                               swagger_favicon_url="../static/icons/icon-192.png",
                               swagger_ui_parameters={"defaultModelsExpandDepth": 0, "tryItOutEnabled": False,
                                                      "displayRequestDuration": True, "docExpansion": "list"})



# Routers, in the order the API documentation lists them
for _r in (system, exercises, routines, workouts, progress, data, nutrition, body, cardio, rest):
    app.include_router(_r.router)
