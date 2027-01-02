# Changelog

## 0.38.0
### Features
- Notes grow with their text, so you can always read them whole

## 0.37.0
### Features
- The amount screen says what your portion has, calories and macros

## 0.36.4
### Fixes
- Favourites show all of them in their category, and no empty strip at the bottom of the screen

## 0.36.3
### Fixes
- Dragging a sheet closes the keyboard and no longer leaves a blank strip

## 0.36.2
### Fixes
- Rest timer and tabs stay at the bottom after coming back from another app

## 0.36.1
### Fixes
- People and phones come from your data and Home Assistant, no names built in

## 0.36.0
### Features
- Room for the official Portuguese food table (INSA) in the food search

## 0.35.0
### Features
- Instant food search over 89,000 products from Portugal and Spain, by brand and name, forgiving typos

## 0.34.1
### Fixes
- Food search finds products by brand and name together, like "milbona high protein"

## 0.34.0
### Features
- New app icon, a white dumbbell on the app blue

## 0.33.0
### Features
- Swap an exercise in two taps when a machine is taken, same-muscle alternatives first
- Holds counted in seconds with a countdown, and a streak of complete weeks
- This week's checklist of the active plan replaces the rotation; routines can belong to plans (breaking)

## 0.32.0
### Features
- Progress overview with exercises going up and stalled, and a one-line week

## 0.31.0
### Features
- Progress opens on Muscles; History moves last

## 0.30.0
### Features
- Tabs keep their page and scroll, Train returns to an open workout; clearer rest notifications

## 0.29.0
### Features
- Rest bar with a drag slider and -30, -15, +15, +30 buttons

## 0.28.2
### Fixes
- Rest +15/-15 changes only the running rest; the routine sets the default

## 0.28.1
### Fixes
- Drop sets show as an indented sub-row, and a changed routine rest applies again over old phone adjustments

## 0.28.0
### Features
- Tick sets from the lock screen with a Done button on the rest notification

## 0.27.0
### Features
- Rest-over push is a critical alert that sounds over music and in silent mode

## 0.26.0
### Features
- Favourites move below recent in the add-food list

## 0.25.0
### Features
- Shorter add-food list: usual first, favourites folded, five recents, no food twice

## 0.24.0
### Features
- Goals stay as the nutritionist sets them; the weight page only reports maintenance (breaking)

## 0.23.0
### Features
- Body weight with adaptive calorie target, sets per muscle per week, saved meals shared with the other person, cardio plan in Routines

## 0.22.1
### Fixes
- A workout added to yesterday after midnight is saved with 75 minutes, not 7 hours
- The add-on stops cleanly on updates (exit 0 on SIGTERM, Tailscale stopped too)

## 0.22.0
### Features
- UX review fixes: readable contrast, 44 px targets, clearer workout screen, empty workouts named after the routine

## 0.21.1
### Fixes
- Online food search works again (Open Food Facts moved full-text search to Search-a-licious)

## 0.21.0
### Features
- Go-up hints from rep ranges (double progression) and a cardio log with a weekly goal

## 0.20.0
### Features
- Finished exercises fold to one line, records per machine, weekly food view

## 0.19.0
### Features
- Compact Train and Home; routines manager with rotation order

## 0.18.0
### Features
- Start the next routine from Home after a workout; add a forgotten workout to a past day

## 0.17.0
### Features
- Favourites with categories, usual foods per meal with one-tap add, recipes, MyFitnessPal-style search

## 0.16.1
### Fixes
- Food search forgives typos and split or joined words

## 0.16.0
### Features
- Train tab with day navigation; Home becomes a summary with the next routine

## 0.15.0
### Features
- Machines per exercise (big vs small cable tower keep their own last weights)

## 0.14.0
### Features
- Food search shows the plain food first and the keyboard Search key searches online

## 0.13.0
### Features
- Lan_access option to keep the app off the home network (HTTPS over Tailscale only)
### Fixes
- Barcode scanner reads tilted and curved packs (zxing-cpp WebAssembly, Full HD camera, aiming box, double read with check digit)

## 0.12.0
### Features
- RIR per set (target and actual, routine plans like 2 2 0 0 0), drop sets to failure, exercise menu

## 0.11.0
### Features
- Warm-up sets, supersets done in rounds, a note per exercise, and a typo warning on weights

## 0.10.0
### Features
- Live barcode camera by default (plain address forwards to HTTPS), label check and edit food, Open Food Facts search when nothing matches, food summary on Home, food CSV and JSON export, no red over goals
- Rest over notification on a locked phone through the Home Assistant app

## 0.9.0
### Features
- Live macro bars while adding food (now, plus this food, what is left), minus/plus and slider for the amount, goals in grams or % of calories

## 0.8.0
### Features
- Food tracking with barcode scanning (Open Food Facts), search, hand-made foods, meals and daily kcal and macro goals

## 0.7.0
### Features
- Optional HTTPS on the tailnet through the add-on's own Tailscale node (only this app is exposed)

## 0.6.0
### Features
- Faster logging: next-set ring and auto-scroll, edits carry to later sets, rest timer shows what is next, beeps and remembers your rest per exercise

## 0.5.0
### Features
- Weight per dumbbell or per side, and unilateral exercises with left and right reps

## 0.4.0
### Features
- add-on watchdog restarts the app if it stops answering
- API docs with Swagger UI at /api/docs, served from the Pi (no internet needed)
### Fixes
- watchdog uses the image healthcheck (add-on linter rejects the old watchdog key)

## 0.3.0
- Data API for scripts and agents, documented in OpenAPI (`/api/openapi.json`, also in `docs/openapi.json`):
  - `GET /api/export.json`: everything as JSON, filter by person and date.
  - `POST /api/import`: bulk import of past workouts. Dry run by default, idempotent per workout key, database snapshot before writing.
  - `GET /api/import/batches` and `POST /api/import/undo`: list and undo an import.
- Imported workouts are marked "Imported" in History.

## 0.2.0
- Sets ticked without a connection are kept on the phone and sent when it comes back (badge shows what is waiting).
- Bodyweight exercises (pull-ups, dips...) get a most-reps record and rep charts; "BW" instead of 0 kg.
- Plate calculator on barbell exercises (20, 15 or 10 kg bar; competition plate colours).
- Workout notes.
- Consistent backups: a SQLite snapshot is written before every Home Assistant backup; WAL files are excluded.
- Versioned database migrations.
- Fix: finishing a workout now shows the saved workout instead of staying in edit mode.
- CI: end-to-end test in a headless phone browser before every release.

## 0.1.0
- First version: log sets (pre-filled from last session), rest timer, records (heaviest, estimated 1RM), routines, history, progress charts, CSV export. Profiles for two people.
