# Features

What the app does today, from the user's side. Keep this in sync with every release.

## Access
- Over Tailscale with HTTPS at `https://gym.<tailnet>.ts.net` once the add-on has a Tailscale key (runbook), otherwise `http://<pi>:8099`. When HTTPS exists, the plain address forwards to it automatically (not inside the HA panel).

## Navigation
Five tabs at the bottom:
- **Tabs keep their place**, like iPhone apps: each tab reopens on the page and scroll position you left it. Tapping the tab you are already on goes to its start. With a workout open, Train always takes you back into the workout, where you were. Other tabs start over after 30 minutes away (today's food, this week).
- **Home**: a summary of today. The next workout of the week (the first routine of the plan not done yet this week) with one big Start button, or "Continue" while one is open, or "Week done ✓". Below it "Workouts this week" with a dot per routine and "3 of 5", and "3 complete weeks in a row" once there is a streak. Food today as one calories bar plus protein, carbs and fat in a row. This week and recent records.
- **Train**: where training happens. Today shows **this week's checklist**: every routine of the plan, ticked ✓ with the day once a workout of it is finished (in any order), the next one (first not done) highlighted with a blue Start, the others with their own Start. Monday starts clean: a missed workout does not carry over. With more than one plan (one for the gym, one for home), a switch on top picks the plan being followed; until picked, it is the plan of the last workout. Routines of other plans are folded under "Other routines". Or an empty workout. ‹ › moves through days, like Food (not into the future): every day shows what was done ("Rest day" when nothing), and a past day lets you add a workout you forgot to log (routine or empty; it is dated that day at 18:00 and saved with 75 minutes, also when you add it after midnight). "Edit routines" opens the routines manager: reorder them (the order is the checklist's order), open one to edit it, including its plan (optional; e.g. "Lisboa", "Alentejo"). In the editor each exercise is one line (sets, RIR plan, rest) that opens to change it.
- **Food**: the food log (below).
- **Progress**: one short page that answers "am I getting stronger, and where not?". Strength: up to 3 exercises going up (last session's best set beats every earlier one: "62.5 kg × 11, +1 rep") and up to 3 stalled (3 sessions without beating the best before them), with one line on what to try. This week: how many muscles are in the 10 to 20 sets range and which are below, opening Sets per muscle. Then Exercises (each with ↑ or → and its last best set; records and charts inside) and History (past workouts, to look back or fix one). A rep gained past 12 reps counts as progress too.
- **Me**: switch person, goals, routines, exports, API docs.

## People
- Profiles from the add-on option `users` (empty: the people already in the database). Each person only sees their own workouts, routines and records. Exercises are shared.
- On the direct port you pick a profile once per phone ("Switch person" in Me). Under the HA "Gym" panel the profile is taken from the logged-in HA user.

## Logging a workout
- Start the next routine from Home, or any routine or an empty workout from Train. Only one workout can be open per person; Home and Train show "Continue" while one is open, and it survives closing the app or the phone dying.
- Every set is pre-filled with the same set from the last session of that exercise. The "Last" column shows it; tap it to copy it back.
- Weight accepts a comma or a dot (iOS Portuguese keypad). Bodyweight sets use 0 kg and show as "BW".
- Tap the circle to complete a set. That starts the rest timer and checks for records. Sets that are never ticked are dropped when the workout is finished.
- The next set to do has a blue ring. After a tick the page scrolls to it when it is in the next exercise or off screen. When every set is ticked, Finish pulses.
- Changing a set's weight or reps also changes the later unticked sets that still had the old value (80 to 82.5 on set 1 moves sets 2 and 3). Sets you already changed keep their value.
- **RIR (reps in reserve)**: each set has an RIR column. It shows the set's target in grey (from the routine's "RIR per set" plan, else what was planned last time). Ticking a set without touching it records the target as done; tap the RIR to open a picker (0 to 5+, or none) for what was actually left, and for the target. Plans can differ per set: "2 2 0 0 0" means two sets at RIR 2 and three to failure. Past sets show as "80×8 @2".
- **Swap an exercise** (machine taken): ⋯ on the exercise > Swap exercise, then pick one. With nothing typed, exercises for the same muscle come first, the ones you have done before on top. The new one takes the same place, sets, rep range, RIR plan and rest, with weights from its own last time; sets already ticked stay with the original. Each keeps its own history.
- **Holds** (plank, side plank, mountain climbers): an exercise can count seconds instead of reps (exercise page > How it is logged > Seconds). The column says "Sec", and "⏱ Start 45 s hold" under the sets counts the next set down on the timer bar; tick the set when it ends.
- **Drop sets**: after a set to failure, "Drop set" adds a smaller, indented "↳ drop" row right under it (one level down from the set it continues) with about 20% less weight (2.5 kg steps; 1 kg per dumbbell), RIR 0, reps to fill in. There is no rest before a drop ("Drop: 60 kg to failure"); the rest starts after the last drop. Chain several. Drops count for volume, never for records, and come back next time in the same place.
- **Exercise menu** (⋯): superset with the next exercise or unlink, remove the last set, history and records, remove from the workout.
- **Warm-up sets**: tap a set's number to mark it W (yellow); tap again to undo. Warm-ups never count for records or volume, and they come back as warm-ups next time.
- **Supersets**: "Superset with ..." in the exercise menu links an exercise to the one below (a blue rail and "Superset" label). The next-set ring then goes round by round (set 1 of each, then set 2 of each); there is no rest between exercises of a round ("Now Triceps Pushdown"), the rest starts after the round. "Unlink superset" undoes it.
- **Go up in weight (double progression)**: give a routine exercise a rep range ("Reps from 10 to 12" in the editor). When a set reached the top of the range last time with the planned RIR left (or no RIR recorded), the workout shows "↑ Go up on sets 1, 2" with the new weight; Apply raises those sets and sets their reps to the bottom of the range; "Not now" hides it for this workout. The next weight is the next one you have used on that exercise and machine (machine stacks: 27, 32, 36), else +1.25 kg per side (barbell plates per side), +2.5 kg (barbell or machine total), +2 kg (dumbbells).
- **Cardio** (Train > Cardio): log a session (treadmill, bike, elliptical, stairs, outdoor, other), minutes and optional average heart rate, today or on a past day. The **cardio plan** (sessions a week, minutes, usual type, heart-rate zone, e.g. 2 x 35 min at 120 to 150 bpm) is in Routines > Cardio; logging starts from it. Train and Home show "1 of 2 this week" (Monday to Sunday).
- The rest bar shows what comes next ("Next: set 2, 16.25 × 11, RIR 2"); the exercise name only when the next set is in another exercise.
- An empty workout that turns out to be one of your routines (most exercises in common) takes the routine's name when you finish it, so History and the week's checklist see "Push", not "Evening workout". A name you typed is kept.
- Accessibility: every control is at least 44 px except the narrow set table cells (still above the 24 px minimum), and all text meets WCAG AA contrast. Checked by the e2e test on every run (`tests/ux_audit.js`, `docs/ux-review.md`).
- **Sets per muscle** (Progress > Muscles): working sets per muscle in a week (Monday to Sunday, ‹ › for other weeks) against the usual 10 to 20 hard sets for growth: grey below, green inside, blue above. Tap a muscle to see which exercises gave the sets. Warm-ups and drop sets do not count; each exercise counts for its main muscle.
- **Finished exercises fold**: during a workout, once every set of an exercise is ticked and you tick a set somewhere else, it folds to one line ("✓ 4 sets, top 16.25 × 11"). Tap it to open again. Superset partners never fold while you alternate.
- **Machines** (exercise page > Machines): name the stations you do an exercise on, for example "Big cables" and "Small cables". In the workout a switch under the exercise name picks one; each machine keeps its own "Last time" values and its own records and charts (the exercise page has a machine switch, "All" mixes them), and switching refills the sets you have not ticked yet. A new workout starts on the machine you used last.
- **Plates** on barbell exercises logged per side: the calculator takes the plates on each side and shows the total with the bar.
- **Note per exercise** (under the sets): seat height, grip, how it felt, up to 500 characters. It grows with the text, so it is always readable whole; the return key finishes it. Next time it shows as "Last note". While you write, the rest bar steps aside; the countdown goes on.
- **Typo warning**: a weight more than 1.5× (and 10 kg above) your best for that exercise shows "82 kg is 3× your best (27.5). Typo?" without stopping you.
- Rest over while the phone is locked or you are in another app: a Home Assistant notification ("Rest over. Next: Bench Press, set 2, 82.5 × 8"), sent as a critical alert at 40% volume, so it sounds even in silent mode or a Focus and plays over music in your headphones. The iPhone must allow "Critical Alerts" for the Home Assistant app (Settings > Notifications > Home Assistant); otherwise it arrives as a normal notification. Coming back to the app cancels it.
- **Tick sets from the lock screen**: the rest-over notification names the next set ("Bench Press, set 2 of 4", then "80 kg for 8 reps, RIR 2") and has a "Done ✓" button (press and hold the notification, or swipe it left and tap View). Tap it after the set: the set is ticked with the values shown, a quiet "✓ Bench Press, set 2 of 4" confirms it with the rest time, and when the rest is over the next notification comes, again with the button. Drop sets and superset partners come straight away. When everything is done it says so; open the app to finish. Different reps or weight: fix it in the app afterwards. Opening the app shows the sets ticked meanwhile and the running rest. Only for people with a notify service in the add-on options.
- Rest timer: starts on every tick, shows what comes next ("Next: Bench Press, set 2, 82.5 × 8"), a bar to drag the time left (up to 5 min, 5 s steps) and −30, −15, +15, +30 and Skip under the time, beeps when it ends (and vibrates where the browser allows), survives reloads. Its length per exercise is the routine's value (Routines > exercise > Rest; 120 s for exercises added by hand). The bar and the −/+ buttons change only the rest that is running; the next one starts from the routine's value again.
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
- Me: "Download workouts (CSV)" and "Download food (CSV)". `export.json` includes foods, food logs and goals.
- Bulk export and import through the API (`docs/api.md`), used to bring in old history and for analysis. Imported workouts are marked "Imported" in History and on the workout page, and every import can be undone as a batch.

## Food
A "Food" tab per person, like MyFitnessPal but on the Pi.
- The day: calories, protein, carbs and fat, each with a bar, the percentage of the goal, what you ate ("67 of 163 g") and what is left ("95 g left", or "over"), then the four meals (breakfast, lunch, snacks, dinner). Arrows move between days.
- **Scan or add food** picks the meal from the time of day. Each meal also has its own "Add".
- **Adding food, like MyFitnessPal**: with nothing typed you see, in this order: "Usual for lunch" (up to 5: what you log most at that meal, with the usual amount), your saved Meals, Recent (5, "Show more" for the rest) and, last, Favourites folded into one line ("Favourites (6) ›", tap to open, with the category filter inside; the app remembers if you leave it open). Recent skips what is already in Usual; Favourites always shows all of them, also the ones higher up. Every row has a "+ 150 g" button that logs the usual amount in one tap; tap the row to change the amount first.
- **Search** answers as you type, with no internet: about 89,000 products from Portugal and Spain (Continente, Pingo Doce, Lidl, Mercadona, Auchan, Prozis...) ship with the app, next to your own foods and the plain ones (banana, rice, eggs). Type the food, the brand or both, in any order: "milbona high protein", "skyr continente", "atum bom petisco".
- It understands accents, plurals, typos ("iogrute"), joined or split words ("peitofrango", "yo pro") and the same food in Portuguese, Spanish or English. What you have logged comes first, then plain foods and what most people scan. Each result shows brand and pack size, and a small pack is one tap ("+ 125 g").
- When the catalogue has little that fits, Open Food Facts is searched online by itself. At the end of the list: search more online, scan the barcode, or create the food. A product you use is saved in your foods.
- **Home cooking and plain foods**: when the official Portuguese food table (INSA) is loaded, its dishes and raw or cooked foods show in the search as "Plain food, INSA table", with the source on the food itself. It lives in its own file on the Pi and can be removed without touching your foods or logs.
- The catalogue refreshes itself once a month and arrives as an add-on update.
- Tabs narrow the results: All, Favourites, Recipes, My foods.
- **Favourites**: "☆ Add to favourites" on any food, with a category (Protein, Snacks, your own). Favourites rank first in search. Per person.
- **Recipes**: "New recipe", add the ingredients with their raw grams, optionally the cooked weight of the dish and your portion. The app works out the values per 100 g and per portion while you type; the recipe is then logged like any food and can be edited ("Edit recipe").
- **Week** (Food > Week): daily averages over the days you logged (protein, carbs, fat and calories against your goals), how many days protein was on goal and calories within 10%, one calorie bar per day with the goal as a line (tap a day to open it), and each day's totals. ‹ › moves by weeks.
- Macro colours: protein orange, carbs cyan, fat purple, calories blue, on the bars and the P C F letters.
- Finding a food: search forgives typos and spacing ("yo pro manga", "yopro mango" and "peitofrango" all find the food; a food matching most of the words still shows). Results are ranked by relevance, so "banana" shows Banana first and not every product that contains the word. About 95 built-in generic foods (USDA reference values, Portuguese names, English aliases such as "apple") cover the basics; accents are optional ("maca" finds Maçã); foods you log often move to the top for you. When nothing local matches, a big "Search Open Food Facts for ..." button; the keyboard's Search key always searches Open Food Facts; your foods first (most used, with the last amount you ate), search as you type, "Search online" (Open Food Facts search, Portuguese products first among equal matches), **Scan** a barcode, or "Create food" from the label (per 100 g or ml, optional sugar, fiber, salt and usual portion).
- Barcode: the camera scans live inside a blue aiming box and reads by itself, also tilted and on curved packs (zxing-cpp in WebAssembly, Full HD stream, a little zoom so you can hold the pack about 15 cm away where the lens focuses). A code is accepted only after two identical reads with a valid check digit. On the plain address the scanner says the camera needs the secure address; a photo of the barcode and typing the number remain as fallbacks.
- Amount: pre-filled with what you ate last time, else the portion on the label, else 100 g. Change it with the chips, the minus/plus buttons (10 g steps, 5 g under 100 g, 25 ml for liquids), the slider or by typing. Under the slider, one line says what this portion has ("80 g: 304 kcal, P 7.3 C 41.1 F 12.6"). While you change it, the four bars show where you are now (solid) and what this food adds (light), with "11 + 57 = 69 of 163 g, 94 g left" and the percentage. Bars turn yellow over a macro goal and red over the calorie goal.
- "Repeat yesterday" on an empty meal copies yesterday's version of that meal.
- Tap a logged food to change the amount or the meal, or remove it.
- Each food shows where it comes from (Open Food Facts or your own) and can be edited ("Edit food"). A label check warns when the kcal do not match the macros (protein and carbs 4 kcal/g, fat 9 kcal/g), the classic "banana with 27 kcal" error; the edit form checks it while you type. Edits to Open Food Facts products are never overwritten.
- Without goals, the Food tab starts with "Set your daily goals to see what is left". Going over a goal is shown as information ("120 kcal over"), with no red and no streaks.
- Home shows "Food today" as the same macro bars as Food.
- Daily goals per person ("Set daily goals"): calories, then macros in grams or as a percentage of the calories (protein and carbs 4 kcal/g, fat 9 kcal/g). The sheet shows each macro in grams and percent and what the macros add up to.
- Every product looked up or found online is saved on the Pi, so the foods you eat work offline and instantly afterwards.

## API docs
- "API docs" in Me opens Swagger UI (`/api/docs`): every endpoint, its fields and examples, and "Try it out". Served from the Pi, no internet needed.

## Body weight and calories
- **Log weight** on Home (one tap, starts from your last weight, ±0.1 kg steps, accepts "78,4"). Home shows the trend and the change in a week, with ✓ once you weighed in today.
- **Weight page** (Home card, or Me > Weight): weigh-ins as dots and the smoothed trend as a line over 90 days, and the list of weigh-ins (remove one if it was wrong).
- **Maintenance calories, worked out from you**: after about 2 weeks of data in the last 4 weeks (8 weigh-ins, 14 days apart, 10 full days of food), the app compares what you ate with how your weight moved and estimates the calories that keep your weight. It also says what your current goal means against it ("2250 kcal is −630 on maintenance: about −0.57 kg a week on days you hit it"). Information only, to show your nutritionist: the app never suggests or changes the goals, which are theirs. Until there is enough data it says what is missing. Also shown in Food > Week.

## Saved and shared meals
- **Save as meal** under any meal of the day that has food: name it ("Arroz de frango") and choose "Shared with <the other person>" (default) or "Only me".
- When adding food, **Meals** come first: "+ Add" logs every food at once; tap a meal to see its foods and pick a portion (50% to 150%) before adding. Meals also show in search by name. Shared meals show who made them; you can delete your own.
- **Copy to the other person** under a meal you ate together: pick the portion (50% to 150%) and it lands in their same meal on the same day.
