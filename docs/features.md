# Features

What the app does today, from the user's side. Keep this in sync with every release.

## Access
- Over Tailscale with HTTPS at `https://gym.<tailnet>.ts.net` once the add-on has a Tailscale key (runbook), otherwise `http://<pi>:8099`. Home shows a link to the secure address when you open the plain one.

## People
- Profiles from the add-on option `users` (default Filipe, Sofia). Each person only sees their own workouts, routines and records. Exercises are shared.
- On the direct port you pick a profile once per phone ("Switch person" on Home). Under the HA "Gym" panel the profile is taken from the logged-in HA user.

## Logging a workout
- Start an empty workout or a routine from Home. Only one workout can be open per person; Home shows "Continue" while one is open, and it survives closing the app or the phone dying.
- Every set is pre-filled with the same set from the last session of that exercise. The "Last" column shows it; tap it to copy it back.
- Weight accepts a comma or a dot (iOS Portuguese keypad). Bodyweight sets use 0 kg and show as "BW".
- Tap the circle to complete a set. That starts the rest timer and checks for records. Sets that are never ticked are dropped when the workout is finished.
- The next set to do has a blue ring. After a tick the page scrolls to it when it is in the next exercise or off screen. When every set is ticked, Finish pulses.
- Changing a set's weight or reps also changes the later unticked sets that still had the old value (80 to 82.5 on set 1 moves sets 2 and 3). Sets you already changed keep their value.
- Rest timer: starts on every tick, shows what comes next ("Next: Bench Press, set 2, 82.5 × 8"), plus/minus 15 s, skip, beeps when it ends (and vibrates where the browser allows), survives reloads. Its length per exercise is the routine's value (default 120 s) until you adjust it with plus/minus 15: the app then remembers your length for that exercise on that phone.
- Screen stays on while a workout is open (Safari 16.4+).
- Plate calculator on barbell exercises: plates per side for the weight of the next set, 20/15/10 kg bar, plates 25 to 1.25 kg.
- Workout notes at the bottom. Name is editable at the top.
- No connection: ticks and edits of sets are kept on the phone and re-sent automatically (every 10 s and when the network returns). A yellow badge shows how many are waiting. Finishing waits until they are sent.

## Weight per side and one side at a time
Every exercise says how its weight is entered, shown under its name in a workout:
- **Total** (default): bar and plates, machine stack. Bench press 80 = 80 kg on the bar.
- **Per dumbbell or per side**: dumbbell curl 12 = two 12 kg dumbbells. Seeded dumbbell exercises use this. Volume counts it twice.
- **One side at a time** (unilateral): Bulgarian split squat, lunge, one-arm row, single-leg press, step-up... Each set has **Left** and **Right** reps; both are pre-filled from last time. The exercise page shows left vs right reps per session, so an imbalance is visible.
Change both settings on the exercise page ("How it is logged"); they apply to past workouts too and are shared by both people. New exercises ask for them (dumbbell defaults to per dumbbell).

## Records
- Loaded exercises: heaviest weight and best estimated 1RM (Epley, `w × (1 + reps/30)`, only up to 12 reps; above that the weight itself counts).
- Bodyweight sets (0 kg): most reps in a set.
- Unilateral sets count with the weaker side (10 left and 8 right counts as 8 reps), so a record means both sides got stronger.
- The first session of an exercise never counts as a record. Records are announced in a yellow banner when the set is ticked, and listed on Home for 30 days.

## Progress
- Home: workouts in the last 7 days, total, a 12-week bar chart, recent records.
- Exercise page: records, a chart (estimated 1RM, top weight or volume; best set or total reps for bodyweight) with record sessions in yellow, and every session.
- History: all finished workouts with duration, sets and volume; open one to edit or delete it.

## Routines
- Named templates with exercises, sets, reps and rest. Starting one creates the sets, pre-filled from last time (or the target reps the first time).

## Data
- "Download my data (CSV)" on Home: every completed set of the current person.
- Bulk export and import through the API (`docs/api.md`), used to bring in old history and for analysis by Claude. Imported workouts are marked "Imported" in History and on the workout page, and every import can be undone as a batch.

## API docs
- "API docs" link at the bottom of Home opens Swagger UI (`/api/docs`): every endpoint, its fields and examples, and "Try it out". Served from the Pi, no internet needed.
