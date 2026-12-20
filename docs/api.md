# API

The app's own HTTP API, also usable by scripts and agents. The contract is `docs/openapi.json` (OpenAPI 3.1, generated from the code; a test fails if it is stale). The running app serves it at `/api/openapi.json`.

- Base URL: `http://<pi>:8099` (LAN or tailnet). No authentication (see `decisions.md`).
- JSON everywhere; times ISO 8601, stored in UTC; weights in kg (0 = bodyweight).
- API version (`info.version`) is separate from the add-on version: minor bump for additive changes, major for breaking ones.

## Tags
| Tag | Use |
|---|---|
| Workouts, Exercises, Routines, Progress | What the app uses. Fine for scripts, but they follow the UI's needs. |
| Data | Stable bulk endpoints for scripts and agents (below). |
| System | `/api/config`, `/healthz`. |

## Data endpoints
| Endpoint | Does |
|---|---|
| `GET /api/export.json?user=&since=` | Finished workouts (completed sets only, oldest first), routines, exercise catalogue |
| `POST /api/import` | Creates finished workouts from a list. **Dry run unless `"dry_run": false`.** |
| `GET /api/import/batches` | Imports done so far, with counts and date range |
| `POST /api/import/undo` | Removes one batch. **Dry run unless `"dry_run": false`.** |

### Import rules
- Each workout needs `user`, a stable `key` from the source, `started_at` and at least one exercise with sets. `(user, key)` already present is skipped and reported, never overwritten: re-running an import is safe.
- `started_at` without a timezone is read as the Pi's local time (Europe/Lisbon).
- Exercise names match the catalogue case-insensitively; unknown ones are created (with `muscle`/`equipment` if given) and reported in `new_exercises`. Use catalogue names where possible (`GET /api/exercises`) so history lines up.
- The same exercise listed twice in a workout is merged in order.
- Before writing, the database is copied to `/data/pre-import-<batch>-<time>.db` (the 10 most recent copies are kept). The undo does the same as `pre-undo-...`.
- Rows are marked `source = import` and `import_batch = <batch>`; History shows "Imported".
- Undo deletes only `source = import` rows of that batch, plus exercises the batch created that nothing else uses.

### Example
```json
POST /api/import
{"batch": "notes-2025", "dry_run": true, "workouts": [
  {"user": "Filipe", "key": "notes-2025-03-02", "started_at": "2025-03-02T19:00:00", "duration_min": 70,
   "name": "Push", "notes": "imported from Apple Notes",
   "exercises": [{"name": "Bench Press", "sets": [{"weight": 70, "reps": 8}, {"weight": 70, "reps": 7}]}]}]}
```
Response: `{"dry_run": true, "batch": "notes-2025", "workouts_created": 1, "sets_created": 2, "skipped_existing_keys": [], "new_exercises": [], "snapshot": null}`

## Agent procedure (Claude in a cloud session)
The cloud session cannot reach the Pi directly. Use an HA ops task in the `ha-config` repo: `from ha import gym` then `gym("GET", "/api/export.json?user=Filipe")` or `gym("POST", "/api/import", payload)`. It runs over the CI's SSH access and sends the body on stdin (no argv limits). Always dry-run first, show Filipe the summary, then write with the same payload and `"dry_run": false`. Record the batch name in the PR.
