# API

The app's HTTP API. The browser app uses it, and so can scripts and Claude. The machine-readable contract is [`openapi.json`](openapi.json) (OpenAPI 3.1, generated from the code; a test fails if it is stale). The running app serves it at `/api/openapi.json`, and an interactive Swagger UI at **`/api/docs`** (`http://100.115.220.48:8099/api/docs`, also linked at the bottom of Home). Swagger UI is bundled in the image, so it works without internet; under HA ingress "Try it out" goes through the ingress path automatically.

| | |
|---|---|
| Base URL | `http://<pi>:8099` on the LAN or tailnet; under HA ingress the same paths sit below the ingress prefix |
| Auth | None. The network is the boundary (see [decisions.md](decisions.md)) |
| Format | JSON in and out, except `/api/export.csv` |
| Times | ISO 8601. Stored and returned in UTC. Input without a timezone is read as the Pi's local time (Europe/Lisbon) |
| Units | kg, as the exercise's `weight_mode` says (`total`, or `each` = per dumbbell/side). `weight: 0` means bodyweight. Unilateral exercises (`unilateral: 1`) use `reps` for the left side and `reps_r` for the right |
| Versioning | `info.version` in the schema (now 2.4.0): minor for additive changes, major for breaking ones. Independent of the add-on version |
| Rate limits, pagination | None, except `limit`/`offset` on `GET /api/workouts` |

## Errors
| Status | When | Body |
|---|---|---|
| 400 | Unknown person (`user` not in the add-on option `users`) | `{"detail": "Unknown user 'X'"}` |
| 404 | Workout, set, routine, exercise or import batch not found | `{"detail": "..."}` |
| 409 | Adding an exercise that is already in the workout | `{"detail": "Exercise already in this workout"}` |
| 422 | Validation failed (missing field, out of range, bad batch name, duplicate key in an import) | FastAPI format: `{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}` or a string |

## Endpoints

### System
| Method and path | Does |
|---|---|
| `GET /healthz` | `{"ok": true}` when the app and database answer. Used by the container healthcheck |
| `GET /api/config` | `users`, `ingress_user` (person matched from the HA login under ingress), `https_url` (when the add-on's Tailscale node serves HTTPS), `push_users` (people with a notify service) |

### Workouts (used by the app)
| Method and path | Does |
|---|---|
| `GET /api/workouts?user=&limit=50&offset=0` | Finished workouts, newest first, with `sets`, `volume`, `exercise_names`, `source` |
| `GET /api/workouts/active?user=` | The open workout with exercises and sets, or `null` |
| `POST /api/workouts` `{"user", "routine_id"?}` | Starts a workout (from a routine: sets pre-created and pre-filled). Returns the open one if there already is one |
| `GET /api/workouts/{id}` | One workout: exercises (each with `previous` = last session's sets) and sets |
| `PATCH /api/workouts/{id}` `{"name"?, "notes"?, "finish"?}` | Rename, notes, or finish (drops unticked sets; an empty workout is deleted and returns `{"deleted": true}`) |
| `DELETE /api/workouts/{id}` | Deletes the workout and its sets |
| `POST /api/workouts/{id}/exercises` `{"exercise_id"}` | Adds an exercise with as many sets as last time, pre-filled |
| `PATCH /api/workouts/{id}/exercises/{exercise_id}` `{"note"?, "superset_next"?}` | Note for this exercise in this workout (shown next time as `last_note`); `superset_next: true` links it with the next exercise (same `superset` value), `false` unlinks |
| `DELETE /api/workouts/{id}/exercises/{exercise_id}` | Removes the exercise and its sets from the workout |
| `POST /api/sets` `{"workout_id", "exercise_id", "drop_after"?}` | Adds a set copied from the last one; with `drop_after` (a set id) adds a drop set right after that set and its existing drops, about 20% lighter, target RIR 0 |
| `PATCH /api/sets/{id}` `{"weight"?, "reps"?, "reps_r"?, "kind"?, "rir"?, "target_rir"?, "done"?}` (`kind`: `normal`, `warmup` or `drop`; warm-ups and drops never count for records, warm-ups not for volume; `rir`/`target_rir` 0 to 10, -1 clears; ticking without `rir` records the target) | Updates a set. Idempotent (the app re-sends it after a dropped connection). Returns `{"set", "prs"}` where `prs` lists records beaten: `weight`, `e1rm`, `reps` |
| `DELETE /api/sets/{id}` | Deletes a set |
| `POST /api/rest/push` `{"user", "end_ms", "label"}` / `DELETE /api/rest/push?user=` | Schedule or cancel the HA push for the end of a rest (one per person; `scheduled: false` without a notify service in the add-on options). While the open workout has a set left, the push has a "Done ✓" button |
| `POST /api/rest/done` `{"user"}` | Ticks the next set of the open workout with its pre-filled values (RIR = target), as the notification's "Done ✓" button does. Returns `ticked`, `label` (next set), `rest_s`, `status` (`rest`, `now`, `finished`, `no_workout`). With a notify service it confirms quietly and schedules the next rest-over push. Each call ticks one more set |
| `GET /api/rest/state?user=` | `{"end_ms", "label"}` of a rest started from the button (`end_ms` 0 when none or over); the app picks it up when opened |

### Exercises
| Method and path | Does |
|---|---|
| `GET /api/exercises?user=` | Catalogue (shared), with `last_used` for that person |
| `POST /api/exercises` `{"name", "muscle"?, "equipment"?, "weight_mode"?, "unilateral"?}` | Creates one, or returns the existing one with the same name (case-insensitive) |
| `PATCH /api/exercises/{id}` `{"name"?, "muscle"?, "equipment"?, "weight_mode"?, "unilateral"?, "unit"?}` | Edits it. 409 if the new name is taken. Affects volume of past sets too |
| `GET /api/exercises/{id}/stats?user=` | Sessions (top weight, best e1RM, volume, best and total reps, `reps_left`/`reps_right` for unilateral) and records |

### Routines
| Method and path | Does |
|---|---|
| `GET /api/routines?user=` | That person's routines with items |
| `POST /api/routines` `{"user", "name", "plan"?, "items": [{"exercise_id", "sets", "reps", "rest_s", "rir_plan"}]}` | Creates. `rir_plan`: target RIR per set, "2,2,0,0,0" (the last value repeats; one value for all) |
| `PUT /api/routines/{id}` | Replaces name, plan and items |
| `GET /api/week?user=` | This week's checklist (Monday to Sunday, local time) of the active plan: `plan`, `plans`, `routines` (`done_day` when a finished workout of it started this week, any order), `next_id` (first not done; null when all are), `done`, `total`, `streak` (weeks in a row with the whole plan done; this week counts once complete). Without plans every routine counts |
| `PUT /api/week/plan` `{"user", "plan"}` | Choose the plan being followed (one of `plans`); until chosen, it is the plan of the last finished workout |
| `DELETE /api/routines/{id}` | Deletes (past workouts stay) |

### Progress
| Method and path | Does |
|---|---|
| `GET /api/progress/strength?user=` | Exercises done in the last 3 weeks (12 weeks of history, the station used last): `status` `up` (last session's best set beats every earlier one), `stalled` (3 sessions without beating the best before them) or `steady`, with `best` ("82.5 kg × 8") and `note` ("+2.5 kg", "3 sessions without beating 100 kg × 6"). `up` and `stalled` hold the 3 most recent of each |
| `GET /api/summary?user=` | Workouts in the last 7 days, total, last 12 weeks, records of the last 30 days |
| `GET /api/export.csv?user=` | Every completed set as CSV (`reps_right` filled for unilateral sets) |
| `GET /api/export/food.csv?user=` | Every logged food: day, meal, name, brand, grams, kcal and macros, barcode |

### Nutrition
| Method and path | Does |
|---|---|
| `GET /api/foods?q=&user=&online=false&limit=30` | No `q`: that person's foods, most recent first, with `times`, `last_grams`. With `q`: your foods and the built-in catalogue in one ranking (accents, plurals, typos, brand and name in any order, PT/ES/EN). `match` (0 to 1) says how much of the search fits. A catalogue product has `id` null, `source` `catalog` and a `barcode`: fetch it by barcode to get an `id` before logging it. `online=true` also searches Open Food Facts and caches the hits (upstream limit 10 searches/minute; the Pi keeps to 8 and remembers a term for an hour) |
| `GET /api/foods/barcode/{code}?user=&refresh=false` | Your foods, then the built-in catalogue, then Open Food Facts. The product is saved in your foods. 404 unknown or without nutrition data, 502 when Open Food Facts cannot be reached and nothing is known |
| `GET /api/foods/reference` | The reference table in use (INSA): `loaded`, `version`, `credit`, `foods`. `DELETE` removes it: foods already used stay |
| `POST /api/import/reference` | Load or replace it: `version`, `credit`, `foods` (`code`, `name`, `categories`, per 100 g values). Dry run by default. Kept in its own file, never touches foods or logs |
| `GET /api/foods/reference/{code}?user=` | Use one of its foods (search results with `source` `insa` have a `ref`): copied to your foods the first time |
| `POST /api/foods` | Hand-made food (per 100 g or ml): `name`, `kcal` required; `protein`, `carbs`, `fat`, `fiber`, `sugar`, `salt`, `serving_g`, `serving_label`, `unit`, `barcode` optional. 409 if the barcode exists |
| `PATCH /api/foods/{id}` | Edit a food (Open Food Facts refreshes never overwrite hand-made foods) |
| `GET /api/nutrition/day?user=&day=YYYY-MM-DD` | Entries by meal with scaled nutrients, totals, goals |
| `POST /api/nutrition/entries` `{"user", "day", "meal", "food_id", "grams"}` | Log a food; returns the day |
| `PATCH /api/nutrition/entries/{id}` `{"grams"?, "meal"?}` / `DELETE` | Change or remove; returns the day |
| `POST /api/nutrition/copy` `{"user", "from_day", "to_day", "meal"?}` | Repeat a meal or a whole day |
| `GET` / `PUT /api/nutrition/goals?user=` | Daily goals: `kcal`, `protein`, `carbs`, `fat` (null = none) |
| `GET /api/nutrition/history?user=&days=30` | Totals per logged day |
`day` is the local date the food is logged for. `meal` is `breakfast`, `lunch`, `snack` or `dinner`.

### Data (stable, for scripts and agents)
| Method and path | Does |
|---|---|
| `GET /api/export.json?user=&since=` | Finished workouts (completed sets only, oldest first), routines, the exercise catalogue, and nutrition: `food_logs`, the `foods` they use, `nutrition_goals`. Both filters optional |
| `POST /api/import` | Creates finished workouts in bulk. **Dry run unless `"dry_run": false`** |
| `GET /api/import/batches` | Imports done so far, with counts, people and date range |
| `POST /api/import/undo` `{"batch", "dry_run"?}` | Removes one batch. **Dry run unless `"dry_run": false`** |

## Importing
Rules:
- Each workout needs `user`, a stable `key` from the source, `started_at` and at least one exercise with sets (`reps` at least 1). Optional: `duration_min` (default 60), `name`, `notes`, per set `reps_r` (right side, unilateral), and per exercise `muscle`/`equipment`/`weight_mode`/`unilateral` used only when it has to be created, `variant` (machine it was done on) plus `variants` (added to the exercise's machines if missing) and `note` (shown next time).
- `(user, key)` already in the database is skipped and listed in `skipped_existing_keys`, never overwritten. Re-running an import is safe.
- Exercise names match the catalogue case-insensitively. Unknown ones are created and listed in `new_exercises`; use catalogue names (`GET /api/exercises`) where possible so history lines up.
- The same exercise twice in one workout is merged in order.
- Writing (not dry run) first copies the database to `/data/pre-import-<batch>-<time>.db`; the 10 most recent copies are kept. Undo does the same as `pre-undo-...`.
- Imported rows carry `source: "import"` and `import_batch`; the app shows "Imported".
- Undo deletes only imported rows of that batch, plus exercises that batch created and nothing else uses.

Dry run:
```bash
curl -s -X POST http://100.115.220.48:8099/api/import -H 'Content-Type: application/json' -d '{
  "batch": "notes-2025",
  "workouts": [
    {"user": "Filipe", "key": "notes-2025-03-02", "started_at": "2025-03-02T19:00:00", "duration_min": 70,
     "name": "Push", "notes": "From Apple Notes",
     "exercises": [
       {"name": "Bench Press", "sets": [{"weight": 70, "reps": 8}, {"weight": 70, "reps": 7}]},
       {"name": "Dips", "sets": [{"weight": 0, "reps": 12}]}]}]}'
```
```json
{"dry_run": true, "batch": "notes-2025", "workouts_created": 1, "sets_created": 3,
 "skipped_existing_keys": [], "new_exercises": [], "snapshot": null}
```
Write: the same body with `"dry_run": false` returns `"snapshot": "pre-import-notes-2025-20261220T143123Z.db"`.

Undo:
```bash
curl -s -X POST http://100.115.220.48:8099/api/import/undo -H 'Content-Type: application/json' \
  -d '{"batch": "notes-2025", "dry_run": false}'
```

## From Claude (cloud session)
The cloud session cannot reach the Pi directly. It uses an HA ops task in the `ha-config` repo with the `gym()` helper (SSH from CI to the Pi, then curl to port 8099; the body travels on stdin):
```python
from ha import gym
summary = gym("POST", "/api/import", payload)          # dry run, show Filipe
gym("POST", "/api/import", {**payload, "dry_run": False})  # only after he agrees
data = gym("GET", "/api/export.json?user=Filipe&since=2026-01-01")
```
Always dry-run first, show Filipe the summary, then write. Put the batch name in the ops PR.

Exercises have `unit`: `reps` (default) or `seconds` for holds (plank); a set of a `seconds` exercise keeps its seconds in `reps`.
