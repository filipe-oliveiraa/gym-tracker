# Gym Tracker

Self-hosted gym log for Filipe and Sofia, packaged as a Home Assistant add-on on the home Raspberry Pi 5. No cloud, no accounts; data stays on the Pi and goes into the normal Home Assistant backups.

Log sets pre-filled from last time, rest timer, records (heaviest, estimated 1RM, most reps), routines, progress charts, plate calculator, works through short connection drops. Full list: [docs/features.md](docs/features.md).

## Open it
| Where | URL |
|---|---|
| Phone, anywhere (Tailscale on) | `http://100.115.220.48:8099`, then Share > Add to Home Screen |
| Home Wi-Fi | `http://192.168.1.173:8099` |
| Home Assistant sidebar or app | "Gym" panel |

## Docs
| File | For |
|---|---|
| [docs/features.md](docs/features.md) | What the app does |
| [docs/architecture.md](docs/architecture.md) | How it is built, data, backups, CI/CD |
| [docs/decisions.md](docs/decisions.md) | Why it is built this way |
| [docs/backlog.md](docs/backlog.md) | What is next |
| [CLAUDE.md](CLAUDE.md) | How to change and release it (for agents and humans) |
| [gym/CHANGELOG.md](gym/CHANGELOG.md) | Release notes (generated from commits, shown in HA) |

## First install (once)
1. After the first CI publish: GitHub > Packages > `gym-tracker-aarch64` > Package settings > Change visibility > Public.
2. HA: Settings > Add-ons > Add-on store > ⋮ > Repositories > add `https://github.com/filipe-oliveiraa/gym-tracker`.
3. Install "Gym Tracker", turn on "Start on boot" and "Show in sidebar", Start.

## Local development
```
pip install -r gym/requirements.txt pytest httpx ruff==0.16.9 playwright
cd gym && DATA_DIR=/tmp/gym python -m uvicorn app.main:app --reload --port 8099
pytest -q && ruff check gym tests tools && node --check gym/app/static/app.js && python tests/e2e.py
```

## Releases
Automatic. Commit with Conventional Commits (`feat:` minor, `fix:` patch, `!` major) and push to `main`; after tests and e2e pass, CI picks the version, builds the arm64 image, updates `gym/config.yaml` and `gym/CHANGELOG.md`, tags `vX.Y.Z` and creates a GitHub release. Home Assistant then shows "Update". Other commit types do not release; a release can be forced from Actions > CI > Run workflow.
