# Architecture

## Context and goals
Filipe and Sofia train at a gym with Wi-Fi and wanted their own log instead of a commercial app: fast to use between sets, their data on their own hardware, and something Claude can read and extend. Constraints: the only always-on machine is the Raspberry Pi 5 running Home Assistant OS, the ISP uses CGNAT (nothing reachable from the internet; remote access is Tailscale), and the household must not have to maintain it.

Goals, in order: logging speed on an iPhone, never losing data, zero maintenance (updates are one tap), simple enough to change safely.


```
iPhone (home-screen web app)            Home Assistant OS on the Pi 5 (SD card today)
  Safari, Tailscale on    ──http:8099──▶  Add-on "Gym Tracker" (container from ghcr.io)
  HA app / browser        ──ingress────▶    uvicorn + FastAPI ─ SQLite /data/gym.db (WAL)
                                              └ static/ (index.html, core/train/food/app.js, style.css)
GitHub: filipe-oliveiraa/gym-tracker ── CI ──▶ ghcr.io/filipe-oliveiraa/gym-tracker-aarch64:<version>
                                                  ▲ Supervisor pulls on install/update
```

## Pieces
| Path | What |
|---|---|
| `repository.yaml` | Makes the repo an HA add-on repository |
| `gym/config.yaml` | Add-on definition: version, image, ingress, port 8099, options, backup hooks |
| `gym/Dockerfile` | `python:3.12-alpine`, tzdata, jq, tailscale, FastAPI, uvicorn; healthcheck `/healthz` |
| `gym/run.sh` | Entrypoint: optional Tailscale node + HTTPS, then uvicorn |
| `gym/app/main.py` | Wires everything: FastAPI app, network guard (`lan_access`), gzip, `/static` with long cache, pages (`/`, version stamped into asset URLs), OpenAPI and Swagger UI, then the routers below |
| `gym/app/core.py` | Shared helpers, no routes: database access (`conn`, `q`, `q1`, `ex`, `_lock`), `API_VERSION`, `now`, `local_today`, `week_start`, per-person settings (`setting`, `put_setting` on `user_settings`), users and notify services, e1RM and volume, snapshots, exercise row formatting |
| `gym/app/training.py` | Training logic shared by routers, no routes: last session per machine, prefill (`add_exercise_to`), RIR plans, double progression (`progression`, `next_weight`), records, the workout view (`workout_full`) |
| `gym/app/exercises.py` | Router: exercise catalogue, machines, per-person stats and records |
| `gym/app/routines.py` | Router: routines, rep ranges, order, plans, and the week's checklist (`/api/week`) |
| `gym/app/workouts.py` | Router: workouts, their exercises (machine, note, superset) and sets |
| `gym/app/progress.py` | Router: Home summary, CSV exports |
| `gym/app/data.py` | Router: `export.json`, bulk import and undo (dry run, snapshot, batches) |
| `gym/app/foodsearch.py` | The food search engine: builds and reads the catalogue index, understands the query, ranks. No access to the household database: `nutrition.py` passes the rows in |
| `gym/app/catalog.tsv.gz`, `tools/build_catalog.py` | The food catalogue (Open Food Facts, ODbL) and its builder, run monthly by `.github/workflows/catalog.yaml`. The Docker build turns it into `/srv/catalog.db` (`CATALOG_DB`) |
| `gym/app/text.py` | Text normalising, no dependencies |
| `gym/app/nutrition.py` | Router: foods, Open Food Facts (budget and cache), favourites, recipes, daily log, goals, suggestions, history |
| `gym/app/cardio.py` | Router: cardio sessions, the cardio plan (sessions a week, minutes, type, zone) |
| `gym/app/body.py` | Router: weigh-ins, trend (EMA, alpha 0.1), maintenance estimate from intake and a straight-line fit of the weigh-ins (information only; goals are set by hand) |
| `gym/app/rest.py` | Router: rest-over push through the HA companion app |
| `gym/app/system.py` | Router: `/api/config`, `/healthz`, HTTPS address discovery |
| `gym/app/db.py` | Schema, seed exercises, versioned migrations (`PRAGMA user_version`) |
| `gym/app/backup.py` | Pre-backup checkpoint and snapshot |
| `gym/app/static/` | The whole frontend: one HTML, one CSS, icons, manifest and four classic scripts loaded in order, sharing one global scope (no modules, no build step): `core.js` (helpers, API client, outbox, sheets, rest timer, plate calculator), `train.js` (Home, Train, workout, routines, cardio, Progress, Me), `food.js` (Food day and week, search, scanner, favourites, recipes, saved and shared meals, body weight and maintenance calories), `app.js` (router and start, loaded last) |
| `gym/app/static/vendor/zxing-wasm/` | zxing-wasm 3.1 (zxing-cpp in WebAssembly; MIT/Apache-2.0) for barcodes, loaded only when scanning |
| `gym/app/static/vendor/swagger-ui/` | Swagger UI 5 (vendored from npm `swagger-ui-dist`, Apache-2.0) for `/api/docs` |
| `tests/test_api.py` | API tests (pytest, TestClient, temp data dir) |
| `docs/openapi.json`, `tools/gen_openapi.py` | Committed API contract and its generator (a test checks they match) |
| `tests/e2e.py` | Headless phone browser runs a full workout, including going offline, then the accessibility floor on the main screens |
| `tests/ux_audit.js` | Screen audit used by e2e: target sizes, contrast, text size, overflow, names (`docs/ux-review.md`) |

## Data model
`exercises` (shared) · `routines` (per user; optional `plan`) + `routine_items` · `workouts` (per user; `ended_at` null = open) · `workout_exercises` (order and rest per workout) · `sets` (weight, reps, done). Exercises carry `weight_mode` (`total`/`each`) and `unilateral`; sets carry `reps_r` (right side) since migration 4. Volume = weight × reps, ×2 for `each`, left + right reps for unilateral (`set_volume` in Python, `VOLUME_SQL` in SQL: keep them equal). Migration 15: `foods.ref` (code in the reference table, `/data/reference.db`). Migration 12: `body_weights` (user, local day, kg), `meals` (name, created_by, shared) and `meal_items` (meal, food, grams). Logged meal entries carry `source` `meal:<id>`, which orders the meals list by use. Migration 11: `routine_items.rep_min`, `workout_exercises.rep_min`/`rep_max` (copied from the routine when a workout starts; `progression()` compares them with the last session on the same machine), `cardio` (user, local day, kind, minutes, avg_bpm) and `user_settings` (user, key, value; `cardio_per_week`). Migration 10: `food_favorites` (user, food, category), `recipe_items` (recipe food, ingredient food, grams) and `foods.cooked_g`; a recipe is a `foods` row with `source` `recipe` whose values per 100 g are recomputed from its ingredients on every save. Migration 9: `exercises.variants` (machines, `|` separated) and `workout_exercises.variant`; `last_session` filters by machine so prefill and "Last time" never mix a big and a small cable tower. Migration 8: `foods.aliases` and built-in generic foods (`source` `generic`, from `gym/app/generic_foods.py`, seeded after migrations when missing by name). Food search: `foodsearch.py`, see `decisions.md`. Migration 7: `sets.target_rir`, `sets.rir`, `routine_items.rir_plan`; `sets.kind` may also be `drop`. Migration 6: `sets.kind` (`normal`/`warmup`), `workout_exercises.note` and `.superset` (exercises sharing a value form a superset). Nutrition (migration 5): `foods` (per 100 g/ml; `source` `off` for Open Food Facts cache or `custom`; unique `barcode`), `food_logs` (user, local `day`, `meal`, `food_id`, `grams`), `nutrition_goals` (per user). Workouts carry `source` (`app` or `import`), `import_batch` and `import_key` (unique per user) since migration 3.
Users are plain names from the add-on options, stored as text on rows. Renaming a person in the options would orphan their rows: don't.

## Runtime facts
- Data folder: `/data` inside the add-on (`/addon_configs` is not used). On disk it is under the HA OS data partition, today on the SD card; it moves with HA OS if the Pi boots from an SSD later.
- Time: stored in UTC; the container gets `TZ` from the Supervisor (used only to name "Morning/Afternoon/Evening workout").
- One uvicorn worker, one SQLite connection behind a lock. Plenty for two people.
- Backups: `backup_pre` runs `python -m app.backup` (WAL checkpoint, then `gym-snapshot.db` via the SQLite backup API). `*.db-wal`, `*.db-shm`, `*.tmp` are excluded. If a restored `gym.db` is ever damaged, the same backup also holds `gym-snapshot.db`; copying it over `gym.db` needs access to the add-on's data folder (Advanced SSH with protection mode off, or a small restore option added to the app). Not built yet: see backlog.
- Container: the Supervisor runs the image as an add-on container (`python:3.12-alpine`, one uvicorn process). The image HEALTHCHECK calls `/healthz` every 60 s; with "Watchdog" on, the Supervisor restarts the add-on when it turns unhealthy. Only `/data` persists; replacing the image keeps it.
- HTTPS (optional, needs a Tailscale auth key in the add-on options): `run.sh` starts `tailscaled` in userspace mode (no TUN, no extra privileges, state in `/data/tailscale`), logs in as node `gym` with `tag:gym`, and `tailscale serve` proxies `https://gym.<tailnet>.ts.net` (443, Tailscale certificate) to the app. No Funnel. The tailnet policy limits `tag:gym` to members on 443. `/api/config` returns `https_url` and Home and Me link to it when opened over HTTP. Without a key the add-on behaves as before.
- `lan_access: false` (add-on option): a middleware answers 403 to anything not from loopback (Tailscale serve, healthcheck), the Supervisor network 172.30.32.0/23 (ingress, other add-ons such as Terminal used by Claude's ops) or Tailscale addresses.
- Network: no auth on port 8099 (tailnet and home LAN). Ingress is protected by HA login.
- No service worker: it needs HTTPS and the app is served over plain HTTP on the tailnet. Offline tolerance comes from the outbox in `core.js` instead.

## Rest push
`homeassistant_api: true` gives the add-on `SUPERVISOR_TOKEN`; `POST /api/rest/push` schedules an asyncio task that calls `notify.<service>` through `http://supervisor/core/api/services/notify/...` at the end of the rest (`DELETE` cancels). The page schedules it with `navigator.sendBeacon` on `visibilitychange`/`pagehide` and cancels it when visible again. Pending pushes live in memory: an add-on restart drops them (acceptable for a 2 minute timer).

The push carries a "Done ✓" button (`actions`, `activationMode: background`, so it works from the lock screen without unlocking). Tapping it fires the HA event `mobile_app_notification_action` with `action: GYM_DONE:<user>`. At startup (lifespan in `main.py`, only with `SUPERVISOR_TOKEN` and a notify service) the add-on opens HA's websocket through the Supervisor proxy (`ws://supervisor/core/websocket`, `websockets` library), subscribes to that event and calls `rest.tick_next`: next set in app order (`training.next_set`, supersets round by round), ticked with its values and RIR = target, then a quiet confirmation push and the next rest-over push after the exercise's `rest_s` (straight away for a drop set or a superset partner). It reconnects every 30 s on errors. No HA automation or config is involved. Back in the app, the workout view compares its done count with the server's and reloads, picking up the running rest from `GET /api/rest/state`.

## Outbound internet
The only calls leaving the Pi go to Open Food Facts (`world.openfoodfacts.org` for barcodes, `search.openfoodfacts.org` (Search-a-licious) for search), with a `GymTracker/<version>` User-Agent and an 8 s timeout, when someone scans a barcode the catalogue does not have, taps "Search more online", or pauses on a search the catalogue has little for (at most once per term; the Pi caps itself at 8 searches a minute and caches a term for an hour). Results are cached in `foods`; everything else works offline. URLs can be overridden with `OFF_PRODUCT_URL` / `OFF_SEARCH_URL`.

## API
See `api.md`. `/api/openapi.json` adds a `servers` entry with the ingress prefix when called through HA ingress; `/api/docs` uses only relative URLs. Bulk writes snapshot the database first (`pre-import-*.db`, `pre-undo-*.db` in `/data`, last 10 kept).

## CI/CD
`.github/workflows/ci.yaml`, on every push and PR:
1. `test`: ruff (pinned), `node --check`, pytest (API, migrations, OpenAPI drift, release logic), HA add-on linter, warning for non-Conventional commit subjects.
2. `container`: builds the image (amd64) and checks it starts with no Tailscale key and with a bad one (the app must still serve).
3. `e2e`: Playwright Chromium, `tests/e2e.py`, screenshots uploaded as an artifact.
4. `release` (main only, after the others; also manual with a forced bump): `tools/release.py` reads commits since the last `v*` tag and picks the bump (`feat` minor, `fix`/`perf` patch, `!`/`BREAKING CHANGE` major, minor while 0.x). If there is one: build linux/arm64 and push `:<version>` and `:latest` to GHCR, then commit `chore(release): vX.Y.Z [skip ci]` with the new `config.yaml` version and generated CHANGELOG section, tag `vX.Y.Z`, create the GitHub release. The bot's push does not trigger CI again.
Version tags start at v0.1.0; `gym/config.yaml` on `main` is always the released version, which is what Home Assistant reads.

## Code layout rules
- Dependencies only point down: `main` imports the routers, routers import `training` and `core`, `training` imports `core`, `core` imports `db`. `data` also uses `routines.list_routines`. No router imports another router otherwise.
- A new area gets its own router module, listed in the `for _r in (...)` line of `main.py` (that order is the order in the API docs).
- Shared logic goes to `training.py` (workouts) or stays in its router (food); `core.py` only holds what every area needs.
- Tests import the app from scratch for each test (`fresh_app()` in `tests/test_api.py`), because modules keep state (database connection, Open Food Facts cache). Patch functions where they live: `nutrition.off_get_json`, `rest.ha_notify`.
- Frontend files share globals, so a name must be defined in an earlier file or used only inside functions that run after start. `node --check` runs on every file in CI; `tests/e2e.py` fails on any page error.

## Start and stop
`run.sh` starts tailscaled (when configured) and uvicorn as children and waits. On SIGTERM (Supervisor stop or update) it stops uvicorn (which finishes open requests), then tailscaled, and exits 0. If the app dies on its own, the script exits with its code so the Supervisor sees the failure. CI starts the image with `--init` like the Supervisor does and checks `docker stop` gives exit code 0.
