# Decisions

- **Own app instead of wger** (2026-12-20): wger exists as a community add-on but is heavy and generic; we want a fast logger shaped to how we train, and to own it.
- **HA add-on, not a separate container or server**: the Supervisor runs and restarts it, HA backups include its data, and it is reachable via Tailscale like HA.
- **Public repo, prebuilt image on GHCR**: the add-on store can read a public repo without credentials and the Pi only pulls an image; building on the Pi would be slow and need SSH deploys. No secrets or data live in the repo.
- **Plain HTTP on port 8099 + ingress**: the iPhone home-screen app needs a stable URL; ingress gives HA login when that matters. HTTPS now comes from the add-on's own Tailscale node (see below).
- **Vanilla JS, no framework, no CDN, no build**: instant load on a phone over Tailscale, nothing external to break, trivial to change.
- **SQLite with WAL + pre-backup snapshot**: simplest durable store; the snapshot avoids copying a database mid-write.
- **Outbox for set edits instead of full offline mode**: the gym has Wi-Fi; the realistic failure is a short drop, not a whole workout offline.
- **Records**: Epley capped at 12 reps (estimates above that are noise); first session never counts; bodyweight tracked as reps.
- **Design**: dark iron/steel surfaces, chalk text, accents only from the competition plate colours (blue act, green done, yellow record, red destructive). System rounded font. 44 px touch targets.
- **Bulk writes are safe by default** (2026-12-20): dry run unless told otherwise, idempotent, snapshotted and undoable per batch. Scripts use the same API as the app; there is no extra user or token.
- **OpenAPI as the contract**: FastAPI generates it; `docs/openapi.json` is committed and a test fails on drift, so API changes show up in review. Swagger UI at `/api/docs` with its assets vendored in the repo (FastAPI's default loads them from a CDN, which breaks offline and leaks requests).
- **Versions from Conventional Commits** (2026-12-20): no manual bumps; CI computes semver from commit types, builds first and only then commits the bump and tags, so a failed build never leaves a tag without an image. Changelog entries are the commit subjects, so they are written for the reader.
- **Per-side weight and unilateral as exercise settings, not per set** (2026-12-20): how weight is read is a property of the exercise; per-set flags would make every set row heavier to fill in. Unilateral sets keep left and right reps in one row (one tick per round) instead of two rows, and records use the weaker side so they reward balance. Seeded dumbbell exercises default to per dumbbell, which matches how people say it ("12s").
- **Logging speed rules** (2026-12-20): one tap per set in the normal case; the app moves your eyes (next-set ring, scroll) instead of asking you to find the next row; edits cascade to later unticked sets; the rest timer says what is next and learns your rest length per exercise. Anything that adds a tap or a dialog to the per-set loop needs a strong reason.
- **HTTPS through the add-on's own Tailscale node, not the HA Tailscale add-on** (2026-12-20): the camera (barcode scanning) and a service worker need a secure context. A dedicated node `gym` serves only this app, so nothing else on the Pi is exposed, the HA Tailscale add-on stays untouched, and the tailnet policy can scope access to `tag:gym:443` for members. No Funnel, nothing on the internet. One app with one set of profiles for training and nutrition, instead of separate apps.
- **Nutrition in the same app** (2026-12-20): one app, one set of profiles, one backup, and training can be related to food. Food data comes from Open Food Facts on demand and is cached locally (licence ODbL: fine for private use; sharing the database publicly would require attribution and share-alike). Generic Portuguese dishes come from hand-made foods for now; the INSA food composition table is a candidate source once its reuse terms are checked.
- **Barcode scanning with a photo fallback**: live camera needs HTTPS (the add-on's Tailscale node). On plain HTTP the app reads the barcode from a photo (`capture="environment"`), so scanning works before HTTPS is set up. ZXing is vendored and lazy-loaded; iOS Safari has no BarcodeDetector.
- **Macro preview while adding food** (2026-12-20): the amount step shows the day's bars with the food's contribution as a lighter segment, so the decision (how much) is made against what is left, not against raw numbers. Over a goal is shown as plain information, without red or other alarm colours: reviews of calorie apps show colour-coded judgment and streaks drive people away (changed the same day from red).
- **Live camera only on HTTPS, and HTTPS becomes the default address** (2026-12-20): Scanning by photo is too slow to be used. Safari allows the camera only in a secure context, so the plain address forwards to the HTTPS one as soon as it exists; the photo stays as a hidden fallback.
- **Rest alerts through the HA companion app** (2026-12-20): the most common complaint about workout apps is a rest timer that stays silent on a locked phone; a web app cannot fix that alone. The add-on (`homeassistant_api`) sends an HA push, scheduled with `sendBeacon` when the page goes to the background and cancelled when it returns, so it never doubles the in-app beep.
- **Review of competitor complaints** (2026-12-20, MyFitnessPal, Cronometer, MacroFactor, Strong, Hevy): addressed paywalls/ads (none), wrong crowd data (label check, edit food, source badge), logging speed (one big online-search button, Go key), shame mechanics (no red, no streaks), data export (food CSV and JSON), lost workouts (server + outbox + backups), locked-screen rest timer (HA push). Open: warm-up sets, supersets, per-set notes, outlier warning on weights.
- **RIR per set, target and actual** (2026-12-20): People train with different RIR per set (e.g. 2 sets at RIR 2, 3 to failure). Each set stores `target_rir` (from the routine plan, or carried from last time) and `rir` (actual). Ticking without choosing records the target, so the per-set loop stays one tap; changing it is an optional picker.
- **Drop sets as rows of kind `drop`** placed right after the set they continue, not a separate table: they reuse the same inputs, prefill next time in place, count for volume but not records, and suppress the rest timer between the set and its drops.
- **zxing-cpp (WebAssembly) instead of the ZXing JavaScript port** (2026-12-20): the first real scan on an iPhone (curved, tilted yoghurt pot) failed with ZXing-js. Now: zxing-wasm reader, Full HD stream with continuous focus and 1.6x zoom where supported, decoding the aiming box at full resolution every 80 ms, two identical reads plus the EAN check digit before accepting. CI feeds a fake camera with a tilted, blurred barcode to keep it working.
- **`lan_access` option instead of closing port 8099** (2026-12-20): closing the port would also cut scripts that use the API from the Pi; filtering by source address keeps those, ingress and Tailscale HTTPS, and shuts out the home LAN.

## Food search ranks in Python, with built-in generic foods
Searching "banana" listed branded products containing the word before plain banana, and often no plain banana existed at all. Now about 95 generic foods ship with the app (USDA reference values, which are public domain) and search scores every food in Python (exact, prefix, alias, word match, plus personal usage). SQLite FTS would be faster but the table has hundreds of rows, not millions, and Python gives accent-insensitive matching without extensions. The keyboard Search key submits a form, because a keydown listener on iOS was unreliable with predictive text.

## Machines are a property of the exercise, not separate exercises
Some cable exercises are done on a big tower or, when it is busy, on a small one where the same effort is about half the weight. Separate exercises would split the history and the routine would need both. Instead an exercise has a list of machines and each workout exercise records which one was used; prefill and "Last time" come from the last session on the same machine. Records and charts are per machine too (`done_sets(variant=...)`); the exercise page defaults to the machine used last and offers "All". Barbell exercises logged as plates per side use `weight_mode` `each`; volume doubles and the plate calculator adds the bar.

## Home is a summary, Train is where you train
The first layout put starting workouts, routines and food on Home, with History, Exercises and Routines as tabs. It was unclear where to log a workout. Now: Home (today at a glance, next routine one tap away), Train (start, and days with ‹ › like Food), Food, Progress (History and Exercises), Me. Routines live under Train. The next routine is derived from the last workout (by routine id, or by name for imported ones), so there is no extra state to keep.

## Food search searches Open Food Facts by itself, within a budget
Search should behave like MyFitnessPal: type and see everything, no extra button. Open Food Facts allows 10 searches a minute per IP and the Pi is one IP for the household, so the client searches online only after a 0.9 s pause and once per term, and the server enforces 8 per minute and caches each term for an hour. Over budget the answer is local results, never an error. This reverses the earlier "explicit action only" rule.

## Recipes are foods
A recipe is a `foods` row (`source` `recipe`) with its ingredients in `recipe_items`; its values per 100 g are computed when it is saved, from the raw ingredients and the cooked weight if given. Logging, search, favourites and exports need no special case. Editing a recipe changes past entries, like editing a food.

## Week averages count logged days only
An empty day in the food log almost always means "did not log", not "ate nothing". Averaging over 7 days would understate intake, so the week view averages over the days with at least one entry and says how many that was.

## Progression is a hint, never automatic
The app could raise weights by itself when a set hits the top of its rep range, but a bad day, a different machine or a deload would then fight the prefill. It shows the suggestion with the exact new weight and one Apply button instead; prefill keeps showing what was actually done last time.

## Cardio is logged by hand
Many plans ask for cardio every week. Apple Health is not reachable from a web app, so sessions are logged by hand (type, minutes, average heart rate), with a weekly count against a goal stored per person in `user_settings`.

## One module per area, plain scripts in the frontend
`main.py` and `app.js` had grown to about 1900 and 1700 lines. The backend is now one FastAPI router per area plus two shared modules (`core`, `training`), split mechanically by top-level definition, so the behaviour could not drift: the generated OpenAPI document was identical before and after, path order included. The frontend became four classic scripts sharing one global scope instead of ES modules: no imports to maintain, no build step, and the split is a straight cut of the old file (every line kept). ES modules would be cleaner but every helper would need explicit imports and exports, a much larger and riskier change for no user benefit.

## Online food search uses Search-a-licious
In December 2026 the legacy `/cgi/search.pl` started answering every anonymous request with 503 and a "Page accessible to users with an Open Food Facts account" page (checked from the Pi). Open Food Facts points full-text search to Search-a-licious (`search.openfoodfacts.org/search`), which answered in about 0.2 s. It has no country filter in its index, so products with the Portuguese barcode prefix 560 get a small bonus in our ranking instead. Barcode lookups still use the product API v2, which is unaffected.

### Every word matches the name or the brand (2026-12-27)
A Lidl yogurt that is in the database could not be found: free text in Search-a-licious only looks at product names, and all words must match, so adding the brand gave 0 results. Each typed word is now sent as `(word OR brands:*word* OR brands:*Word*)`. Checked from the network: "milbona high protein natural" went from 0 to 5 results with the right one first, "skyr continente" from 0 to 17. The index also minds accents ("pao" 0, "pão" 8), so the accented spellings seen in our own foods are added. With fewer than 3 results a second search accepts any of the words (it counts in the budget) and our own ranking keeps only foods that match most of them.

## A food catalogue on the Pi, and our own search engine (2026-12-27)
Searching online was slow (a pause, then a request), limited to 8 a minute, blind to brands and to what is sold here. Now the products of Portugal, those of Spain that people scan or that come from chains present in both countries, and Lidl's own brands ship in the image: 89,000 rows, 3.5 MB compressed, a 23 MB SQLite file with an FTS5 index built in the Docker build. On the Pi a search takes milliseconds and works offline.
- **Pipeline** (`gym/app/foodsearch.py`): understand the words (accents, stems, typos against the vocabulary, joined words, about 100 synonym groups in PT/ES/EN), fetch candidates twice (most popular, best text match), relax to "all words but one" when little is found, then one ranking for household foods and products: how well each word matches, the name against what was typed without the brand, habits, popularity (log of scans), sold in Portugal. Twins (same name, brand and calories) show once.
- **Why not** a search server (Meilisearch, Typesense): another process and 100+ MB of memory for two people. SQLite is already there.
- **Two exports**: the Parquet one has names in every language but drops about 2% of the products, popular ones included (the Milbona yogurt that started this). The CSV export fills the gaps.
- **Quality is a test**: `tests/search_golden.tsv` lists real searches and what must come first, run against the real catalogue in CI. When a search disappoints, add a line, then fix it.
- **Refresh**: `.github/workflows/catalog.yaml`, monthly, commits and releases by itself. The Pi downloads nothing new. Data is Open Food Facts, ODbL: the catalogue file in this public repo stays under that licence, with attribution.

## INSA food table as a separate, private reference (2026-12-27)
Open Food Facts stays the base for packaged products: FatSecret only gives US data for free, MyFitnessPal has no public API, USDA has little for Portuguese shops. Its gap is home cooking, which the INSA table (1,376 raw, cooked and processed foods) covers.
- **Not in this repo**: the download terms invoke copyright and ask for a visible source, and this repo is public. Each household loads it with `POST /api/import/reference`.
- **Its own file** (`/data/reference.db`, same format as the catalogue), replaced in one step. Our foods and logs are never touched, `DELETE /api/foods/reference` removes it, and without it the search is exactly what it was. A food is copied to `foods` on first use (`ref` is its code there).
- **Ranking**: like a well known product, after the built-in plain foods, and at most 4 on the first screen, because "arroz" alone has dozens of entries.
- Editing an INSA food makes it a custom one: the values are no longer theirs, so neither is the credit.

## Accessibility floor in the e2e test
A UX review (docs/ux-review.md) found 43 text colours below WCAG AA and 75 controls under 44 px, mostly from two tokens (blue and red used as text) and a 36 px small-button size. Fixing the tokens fixed most of it. To keep it that way, `tests/e2e.py` measures the main screens with `tests/ux_audit.js` and fails on targets under 24 px, text under AA contrast, text under 12 px, sideways scroll or unnamed controls. Colour fills (blue, red, green) stay as they were; `--blue-text` and `--red-text` exist for text on dark surfaces.

## run.sh waits for the app instead of exec'ing it
With `exec uvicorn`, a clean shutdown still ended with exit code 143, because uvicorn re-raises SIGTERM after shutting down. The Supervisor logged "did not handle SIGTERM" on every update. The script now traps SIGTERM, stops the app and tailscaled, and exits 0.

## Maintenance calories are information, the goals are the person's own
People set their own goals, with their nutritionist if they have one. The app estimates maintenance as average intake minus the weight change in energy (7700 kcal per kg) over the last 28 days, and shows what the current goal means against it (expected change per week). It does not suggest targets or change goals: a first version did (a goal rate and "Use as my goal"), and it was removed the same day (API 2.0.0 dropped `PUT /api/body/goal-rate` and `POST /api/body/energy/apply`).
The change is a least-squares line through the raw weigh-ins, not the smoothed trend, because the trend lags about 9 days behind a steady change and would understate it over 4 weeks (a test with a known 0.35 kg a week loss caught this). Days logged under 1000 kcal count as incomplete and are left out. It only answers with enough data (8 weigh-ins, 14 days apart, 10 full food days).

## Meals are shared by default
People who live together often eat the same thing. A saved meal is visible to both unless saved as "Only me". "Copy to" copies a logged meal into the other person's log with a portion factor, because the amounts differ.

## The cardio plan lives with the routines
Cardio is part of the training plan, so its plan (sessions a week, minutes, type, heart-rate zone) is edited in Routines and the log sheet starts from it. It is stored per person in `user_settings`.

## Sets per muscle count the main muscle only
Exercises have one muscle. Counting secondary muscles (triceps in bench press) would need a muscle map per exercise; the simple count already shows the big gaps. Warm-ups and drop sets are left out.

## The add-food sheet shows little by default
With usual foods, meals, favourites and recents all open, the sheet listed 10 or more rows and repeated foods (Banana as usual and favourite). Usual (most predictive) comes first, capped at 5; recents show 5; favourites fold into one line at the bottom (recents are used more than favourites). Recent skips foods already in Usual. Favourites did too until Jan 2027: the Protein filter then missed a favourite that was higher up, and the count did not match, so now it is always complete. Search still shows everything.

## Rest-over push is a critical alert (Dec 2026)
A time-sensitive notification plays a short sound that is easy to miss with music on, and none in silent mode. The end of a rest should be noticed without looking at the phone, so the push is a critical alert at 40% volume: it sounds through silent mode and Focus and over music. It only fires during a workout, so it never rings at other times. Volume is `REST_VOLUME` in `rest.py`.

## Ticking sets from the lock screen (Dec 2026)
Logging a set should not need unlocking the phone. The rest-over push gets a "Done ✓" action; the add-on itself listens to HA's `mobile_app_notification_action` events over the Supervisor websocket and ticks the next set. Chosen over an HA automation plus `rest_command` because that would add a new top-level integration (needs an HA restart) and split the feature across two repos. The button uses the pre-filled values only; a "Failed" button (fewer reps, RIR 0) is a possible follow-up. Siri and Back Tap were considered: Siri via HomeKit would need a switch per person and odd phrasing; Back Tap needs the phone unlocked.

## Rest +15/−15 is one-off (Dec 2026)
The app used to remember a +15/−15 adjustment per exercise on the phone, which silently overrode the routine (2:00 showed after setting 1:30 in the routines). +15/−15 is expected to change only the running rest. The default lives in one place: the routine's rest per exercise.

## Tabs keep their place (Dec 2026)
Leaving an open workout for Food or Home and tapping Train showed the Train page with "Continue", then a scroll back to the set. iOS tab bars keep each tab's page and scroll, and tapping the current tab goes to its root (Apple HIG); the app now does the same (`Tabs` in `app.js`, saved in localStorage). With an open workout Train always returns to it. Other tabs reset after 30 minutes, because Food and Progress show "now" and an old day or week would mislead.

## Notification text (Dec 2026)
"Next: Lateral Raise, set 1, 6 × 15, RIR 2" read as noise on the lock screen. The push now uses the title for what to do ("Lateral Raise, set 2 of 3"), the body for the numbers in words ("6 kg for 12 reps, RIR 2") and the subtitle for the state ("Rest over", "Done"). The server builds it from the open workout instead of reusing the app's short label.

## Progress is one overview page (Dec 2026)
History is a log, not progress, and it was odd as the first thing in Progress. Progress is now one short page with only what is worth acting on: exercises going up and stalled (3 sessions without a better best set; Epley without the 12-rep cap so high-rep work counts), one line about this week's sets per muscle, and links to Exercises and History (`#/progress/history`). Weight and recent records stay on Home, not repeated here.

## The week's checklist replaces the rotation (Dec 2026)
"The routine after the last one done" hid what the week looked like and mixed up two plans of the same person (gym and home). Plans are weekly, so the app now shows the active plan as a checklist for the week (Monday to Sunday, local): a routine is ticked when a workout of it is finished, in any order; the next is the first not done; nothing carries over. Routines get an optional `plan`; a person with several plans picks the active one (stored in `user_settings` as `plan`), defaulting to the plan of the last workout. Chosen because it matches how people think about a plan ("3 of 5 this week, Legs left") and needs no catch-up logic.

## From the big workout apps: what we took and what we left (Dec 2026)
Looked at what lifters praise and complain about in Strong, Hevy and Fitbod. Already covered here (often better): fast logging with last values, lock-screen rest alerts (a common complaint there), double progression with RIR, machines per exercise, plans by week. Added: holds counted in seconds with a countdown (planks) and a streak of complete weeks. Dropped: automatic warm-up sets. Swapping an exercise mid-workout was dropped and then brought back (busy machines), made quick: first item in the exercise menu, same-muscle alternatives listed first. Left out on purpose: social feed, generated workouts, watch apps.

## App icon (Dec 2026)
The icon should be instantly recognisable: flat, one strong colour, a white symbol. The icon is a white dumbbell on the app blue (light-to-dark diagonal), drawn with cairo at each size (`apple-touch-icon` 180, 192, 512 maskable, add-on `icon.png` 128 and `logo.png` 250); the dumbbell stays inside the maskable safe zone. Icon links carry `?v=<version>` so phones fetch the new one.

## No names in the code (Dec 2026)
The repo is public, so the add-on options start empty instead of listing the people of one home. Without the option `users` the app uses the people already in its database, so an update never hides somebody's data; a new install shows Alex and Sam until names are set. The rest push finds each person's phone the same way: the one HA notify service with their name in it, unless the option `notify` says otherwise.

## Only the content scrolls, never the page (Dec 2026)
iOS 26 can come back from another app with fixed elements glued to the document (WebKit bug 297779), so the tabs and the rest timer scrolled away with the page. The document no longer scrolls at all: `#page` does, in `style.css`. The bars have nothing to move with, whatever iOS does. A script that nudges the scroll on return was the smaller change, but it repairs the bug after it shows. The e2e test glues the bars to the document on purpose and checks that they stay at the bottom. The page is still as tall as the screen on the Home Screen: when it is shorter, iOS 26 makes the whole app one status bar too short and leaves a strip at the bottom (WebKit 301108).

## Dragging a sheet puts the keyboard away (Dec 2026)
As in iPhone apps: food results and options below the keyboard come into view without typing first. A drag with nothing to scroll is stopped, because iOS then moves the page behind the sheet and reports offsets below zero, which left a blank strip in the sheet. Offsets below zero are ignored too, and the size is checked again while somebody types.
