# Gym Tracker

Self-hosted gym log for two people, packaged as a Home Assistant add-on and running on the home Raspberry Pi 5. No cloud, no accounts, data stays on the Pi and goes into the normal Home Assistant backups (Google Drive).

- Log sets: every set is pre-filled with last session's weight and reps; tap the circle to complete it.
- Rest timer starts on every completed set (per-exercise rest from the routine, default 2 min), survives reloads.
- Records: heaviest weight and estimated 1RM (Epley, up to 12 reps), flagged the moment they happen.
- Routines (Push, Pull, Legs...), history, per-exercise progress chart, CSV export.
- Profiles: Filipe and Sofia (add-on option `users`). Under HA ingress the profile is picked from the logged-in HA user.

## Use it
| Where | URL |
|---|---|
| Phone, anywhere (Tailscale on) | `http://100.115.220.48:8099` then Share > Add to Home Screen |
| Home Wi-Fi | `http://192.168.1.173:8099` |
| Home Assistant sidebar / app | "Gym" panel (ingress) |

## How it is built
| Piece | Choice | Why |
|---|---|---|
| Backend | FastAPI + SQLite (`/data/gym.db`, WAL) | One small process, file in add-on data, backed up with HA |
| Frontend | Vanilla JS, one HTML/CSS/JS file each, no build, no CDN | Loads instantly over Tailscale, nothing external to break |
| Packaging | HA add-on, image `ghcr.io/filipe-oliveiraa/gym-tracker-aarch64` | Supervisor runs, restarts and backs it up; the Pi only pulls |
| CI | `.github/workflows/ci.yaml`: ruff, JS syntax, pytest, add-on lint; on `main` builds arm64 and pushes if the version is new | |

Layout: `repository.yaml` (add-on repository), `gym/` (add-on: `config.yaml`, `Dockerfile`, `app/`), `tests/`.

## Release
1. Change code, run `pytest -q` and `ruff check gym tests`.
2. Bump `version` in `gym/config.yaml` and add a line to `gym/CHANGELOG.md`.
3. Push to `main`. CI publishes the image; Home Assistant shows "Update" on the add-on.

Pushing without a version bump runs the tests but publishes nothing (HA would not notice a changed image under the same version).

## First install (once)
1. After the first CI publish: GitHub > Packages > `gym-tracker-aarch64` > Package settings > Change visibility > Public (the Pi pulls without credentials).
2. HA: Settings > Add-ons > Add-on store > ⋮ > Repositories > add `https://github.com/filipe-oliveiraa/gym-tracker`.
3. Install "Gym Tracker", turn on "Start on boot" and "Show in sidebar", Start.

## Security
The direct port has no login: anyone on the tailnet or the home LAN can open it. Acceptable for gym logs; to close the LAN side, remove the port in the add-on's Network settings and use only ingress.
