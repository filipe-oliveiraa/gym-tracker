# Backlog

## Next
- RIR trends per exercise (average RIR at a given weight over time) and an RIR-based suggestion for the next weight.
- Import Filipe's old notes as history (needs the notes; write a one-off parser and import through the API).
- Warm-up sets: mark a set as warm-up so it never counts for records or volume.
- Supersets: group two exercises and alternate, with one rest timer.
- Edit or archive exercises (rename, change muscle, hide unused seeds).

## Later
- Records and progress chart per machine (today they mix machines).
- Replace an exercise inside a workout (machine taken, do a similar one).
- Food: favourites with categories (e.g. Protein) and suggestions per meal based on what is logged most at breakfast, lunch, dinner, snacks.
- Nutrition: bulk import of food history; weekly averages; INSA food composition table as generic foods (check reuse terms); recipes made of several foods (next: Filipe logs a recipe as a new food today).
- Live barcode scanning on iOS without HTTPS is impossible; keep the photo path.
- In-app restore from `gym-snapshot.db` (today it needs host access).
- HTTPS via Tailscale Serve, then a service worker for full offline use and faster cold start.
- Body weight log and chart.
- Weekly volume per muscle group.
- Expose "last workout" and "workouts this week" as HA sensors (for a dashboard tile or a reminder automation).
- Reorder exercises inside a workout.

## Done
- RIR per set (target and actual, routine plans like 2 2 0 0 0), drop sets, exercise menu.
- Warm-up sets, supersets, notes per exercise, typo warning on weights.
- Rest push through HA; HTTPS as default address; label check and edit food; food exports; no red over goals.
- Food tracking: Open Food Facts barcodes and search, hand-made foods, meals, goals, repeat yesterday.
- HTTPS through the add-on's own Tailscale node.
- Per dumbbell/side weights and unilateral exercises with left/right reps.
- 0.4.0: Swagger UI.
- CI: automatic versioning, tags and GitHub releases from Conventional Commits.
- 0.3.0: data API (export, import with dry run, batches, undo), OpenAPI contract.
- 0.2.0: outbox, bodyweight records, plate calculator, notes, consistent backups, migrations, e2e in CI.
- 0.1.0: first version.
