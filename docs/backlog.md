# Backlog

## Next
- RIR trends per exercise (average RIR at a given weight over time) and an RIR-based suggestion for the next weight.
- Import Filipe's old notes as history (needs the notes; write a one-off parser and import through the API).
- Warm-up sets: mark a set as warm-up so it never counts for records or volume.
- Supersets: group two exercises and alternate, with one rest timer.
- Edit or archive exercises (rename, change muscle, hide unused seeds).

- Lock-screen "Failed" button next to "Done ✓" (ticks with fewer reps and RIR 0).

## Later
- Replace an exercise inside a workout (machine taken, do a similar one).
- Nutrition: bulk import of food history; weekly averages; INSA food composition table as generic foods (check reuse terms); recipe portions counted in servings instead of grams; copy a recipe from the other person.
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

## From the UX review (docs/ux-review.md)
- Per-exercise "first set is a ramp set" option instead of "Not now" on the go-up hint.
- Home: a single "this week" line (workouts, cardio, protein days) once there is enough data.
- Light mode for daylight.

## Next (prioritised, December 2026)
1. Stagnation: flag an exercise whose estimated 1RM has not moved in 3 to 4 weeks and suggest a change (reps, machine, deload).
2. Replace an exercise inside a workout (machine taken), keeping its place in the routine and each exercise's history.
3. Sunday summary through the HA app: workouts, cardio, protein days, weight trend.
4. HA sensors (calories today, protein left): lock screen gauge widget and evening reminders.
5. Data safety: move the Pi to an SSD, test one restore of a backup, check the `gym` Tailscale node key does not expire.
6. Native iOS wrapper (needs an Apple Developer account): Food widget that opens the app, native notifications.
7. Sofia's profile (routines, goals) when she has a plan; a PIN per person if wanted.
8. Secondary muscles per exercise for the weekly sets count.
