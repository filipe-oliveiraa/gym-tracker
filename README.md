# Gym Tracker

A fast gym and food log for two people, self-hosted on the home Raspberry Pi as a Home Assistant add-on. Open it on the iPhone like an app, log sets in one tap, see records and progress. No cloud, no accounts: the data lives on the Pi and goes into the Home Assistant backups.

![Home, a workout in progress, exercise progress, history](docs/img/screens.png)

## What it does
- **Log fast.** Every set starts with last session's weight and reps. One tap completes it and starts the rest timer.
- **See progress.** Records (heaviest, estimated 1RM, most reps) are flagged when they happen. Each exercise has a progress chart.
- **Train with a plan.** Save routines (Push, Pull, Legs) and start them pre-filled.
- **Gym-proof.** Plate calculator, screen stays on, a dropped connection loses nothing.
- **Track food.** Scan barcodes (Open Food Facts) or search, log meals against kcal and macro goals, repeat yesterday in one tap.
- **Two people.** Filipe and Sofia each have their own workouts, routines and records.
- **Open data.** CSV and JSON export, bulk import with dry run and undo, OpenAPI with Swagger UI at `/api/docs`.

Full list: [docs/features.md](docs/features.md).

## Quick start
**On the phone** (add-on already installed): turn Tailscale on, open `http://100.115.220.48:8099` in Safari, Share > Add to Home Screen, pick your name.

**Install the add-on** (once): see [docs/runbook.md](docs/runbook.md#first-install-once). In short: make the GHCR package public, add this repo in HA's add-on store, install "Gym Tracker", start it.

**Run it locally** (5 minutes):
```bash
git clone https://github.com/filipe-oliveiraa/gym-tracker && cd gym-tracker
python -m venv .venv && . .venv/bin/activate
pip install -r gym/requirements.txt pytest httpx ruff==0.16.9 playwright
cd gym && DATA_DIR=/tmp/gym python -m uvicorn app.main:app --reload --port 8099
# open http://127.0.0.1:8099 and http://127.0.0.1:8099/api/docs
```

## Where to open it
| From | URL |
|---|---|
| Phone, anywhere (Tailscale on) | `http://100.115.220.48:8099` |
| Home Wi-Fi | `http://192.168.1.173:8099` |
| Home Assistant sidebar or app | "Gym" panel (uses your HA login) |
| API docs | `/api/docs` on any of the above |

## How it fits together
```
iPhone (home-screen web app) ──Tailscale──▶ Pi 5, Home Assistant OS
                                             └─ add-on container: FastAPI + SQLite (/data) + static web app
GitHub (this repo) ── CI: tests, e2e, release ──▶ ghcr.io image ──▶ HA shows "Update"
Claude (cloud) ── HA ops (ha-config repo) ── SSH ──▶ API on the Pi (export, import)
```
Details: [docs/architecture.md](docs/architecture.md).

## Releases
Automatic, from [Conventional Commits](https://www.conventionalcommits.org): `feat:` gives a minor version, `fix:`/`perf:` a patch, `feat!:` or `BREAKING CHANGE` a major (minor while 0.x). `docs:`, `test:`, `ci:`, `chore:` do not release. After tests and the end-to-end run pass on `main`, CI builds the arm64 image, updates `gym/config.yaml` and the changelog, tags `vX.Y.Z` and creates a GitHub release. Home Assistant then shows "Update".

## Working on it
```bash
ruff check gym tests tools && for f in gym/app/static/*.js; do node --check $f; done && pytest -q && python tests/e2e.py
```
- Rules for changes (and for Claude): [CLAUDE.md](CLAUDE.md).
- API change: regenerate the contract with `python tools/gen_openapi.py`.
- Schema change: append a migration in `gym/app/db.py`, additive only.

## Docs
| File | For |
|---|---|
| [docs/features.md](docs/features.md) | What the app does, from the user's side |
| [docs/architecture.md](docs/architecture.md) | How it is built: container, data, backups, CI/CD |
| [docs/api.md](docs/api.md) | Endpoint reference, errors, importing, examples |
| [docs/openapi.json](docs/openapi.json) | Machine-readable API contract |
| [docs/runbook.md](docs/runbook.md) | Install, update, roll back, troubleshoot, restore |
| [docs/decisions.md](docs/decisions.md) | Why it is built this way |
| [docs/backlog.md](docs/backlog.md) | What is next |
| [gym/CHANGELOG.md](gym/CHANGELOG.md) | Release notes (generated, shown in HA) |
| [CLAUDE.md](CLAUDE.md) | Playbook for changing and releasing it |

The Home Assistant side (Tailscale, backups, the rest of the house) is in the `ha-config` repo.

## Data
The food catalogue (`gym/app/catalog.tsv.gz`) is made from [Open Food Facts](https://world.openfoodfacts.org), (c) Open Food Facts contributors, under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
