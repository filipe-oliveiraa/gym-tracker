# Agent playbook: gym-tracker

Gym and food log web app for two people, shipped as a Home Assistant add-on running on a Raspberry Pi 5. Read `docs/architecture.md` and `docs/decisions.md` before changing anything; `docs/features.md` is the user-facing truth.

## 1. Assume this
- **Owner**: technical. Chat in European Portuguese, direct and honest. No em dashes anywhere (docs, UI, commits).
- **Users**: two people on iPhones, one hand, between sets; and logging food (the Food tab). Speed and big targets beat features. UI text in English, sentence case, plain verbs.
- **Data is real**: the SQLite file on the Pi holds their history. It is not in git and there is no staging copy.
- **This repo is public.** Never commit people's names, where they live, train or shop, health details, home or Tailscale addresses, device names, access rules of the house, data files, tokens, or screenshots with real data. In docs, tests and examples the people are Alex and Sam, and a decision says why, not who asked. Private context belongs in the owner's private Home Assistant repo.
- **You probably run in a Claude cloud session**: you can push to this repo and read Actions runs/logs through the GitHub API proxy (`curl https://api.github.com/repos/filipe-oliveiraa/gym-tracker/...`, logs at `/actions/jobs/<id>/logs`). You cannot install or update the add-on on the Pi, change package visibility or read secrets.
- The Home Assistant side (ports, Tailscale, backups, the rest of the house) lives in the owner's private `ha-config` repo; its `docs/architecture.md` has a "Gym Tracker" section. Update it when install, port or data location changes.

## 2. Procedure: change something
1. Read the relevant doc and code. Ask the owner only if intent is unclear; otherwise act.
2. Edit. Code map: `docs/architecture.md` "Pieces" and "Code layout rules" (backend: `main.py` wires routers, one module per area, shared logic in `training.py`/`core.py`; frontend: `core.js`, `train.js`, `food.js`, `app.js`, loaded in that order). Keep the frontend vanilla (no framework, CDN or build step) and URLs relative (ingress serves the app under a sub-path).
3. API change: add or update a test in `tests/test_api.py`, give new endpoints a tag, summary and response model, run `python tools/gen_openapi.py` and commit `docs/openapi.json` (a test fails otherwise), bump `API_VERSION` in `core.py` (minor additive, major breaking) and update `docs/api.md`. UI flow change: update `tests/e2e.py` if the main workout flow is affected.
4. Schema change: append a `(version, sql)` to `MIGRATIONS` in `gym/app/db.py`. Additive only (new tables, columns with defaults, indexes). Never rewrite or drop data. Test it with a DB created by the previous version.
5. Run all checks:
   ```
   ruff check gym tests tools && for f in gym/app/static/*.js; do node --check $f; done && pytest -q && python tests/e2e.py
   ```
   (In the cloud session add `--chrome /usr/bin/google-chrome` to e2e if Playwright's browser is missing.)
6. Look at the result: run the app (`cd gym && DATA_DIR=/tmp/gym python -m uvicorn app.main:app --port 8099`) and screenshot it at 390x844 (`tests/e2e.py --shots DIR` does it). Check the screenshots, do not ship blind.
7. Update docs in the same commit: `docs/features.md` for anything a user notices, `docs/decisions.md` for a choice made or reversed, `docs/backlog.md` (add new ideas, move done items), `docs/architecture.md` for structure, data or CI.
8. Commit with Conventional Commits, because CI derives the version from them: `feat: ...` (minor), `fix: ...` / `perf: ...` (patch), `feat!: ...` or a `BREAKING CHANGE:` line in the body (major; minor while 0.x). `docs:`, `test:`, `ci:`, `chore:`, `refactor:`, `style:` do not release. Write the subject for the changelog reader (HA shows it): "feat: plate calculator on barbell exercises". Never edit `version` in `gym/config.yaml` or `gym/CHANGELOG.md` by hand.
9. Push to `main` (small, safe) or a branch + PR (risky: schema, data handling). Watch CI until green: `test`, `e2e`, `release` (it builds the image, commits `chore(release): vX.Y.Z`, tags and creates the GitHub release). Pull before your next change: the bot commit is on `main`. Red means read the log, fix, push again.
10. Tell the owner what changed, the new version (from the release job), and that HA will show "Update" on the add-on. Say what to try on the phone.

## 3. Rules
- Bulk writes (import, undo, anything new of that kind): dry run by default, snapshot before writing, marked with a source/batch, undoable. To touch real data use the HA ops `gym()` helper (`docs/api.md`), dry run first and show the owner the summary before writing.
- The per-set loop (see the set, tick, rest, next set) must stay one tap with pre-filled values. Never add a dialog, confirmation or extra field to it; `tests/e2e.py` covers it.
- Open Food Facts allows 10 searches/minute per IP. The food search calls it by itself only after a typing pause, once per term, and the server enforces a budget of 8/minute plus a 1 h cache per term (`off_allowed`, `_off_cache`): never bypass them, never call it in loops. Tests use the `off` fixture that replaces `nutrition.off_get_json`; never hit the network in tests.
- Food search quality lives in `tests/search_golden.tsv` (real searches, real catalogue). When somebody cannot find something, add the line first, see it fail, then fix `foodsearch.py` (a synonym, a weight) or the builder. Never edit `gym/app/catalog.tsv.gz` by hand: push a change of `tools/build_catalog.py` to a branch and the workflow rebuilds it.
- Every set write must be safe to repeat (the outbox re-sends PATCHes): keep set updates idempotent.
- Touch targets at least 44 px; inputs use `inputmode` for numeric keypads; accept "," as decimal separator.
- Colours only from the tokens in `style.css` (plate colours: blue act, green done, yellow record, red destructive). Text on dark surfaces uses `--blue-text` / `--red-text`, never `--blue` / `--red` (contrast). The e2e accessibility floor fails otherwise.
- Never commit data files (`*.db`), screenshots with real data, or tokens.
- Do not add auth, accounts or cloud services without asking: the network boundary is Tailscale + HA login (ingress).
- Keep `gym/config.yaml` minimal: the add-on linter rejects keys that only restate defaults and obsolete ones (`watchdog`: the image HEALTHCHECK is used instead).

## 4. Gotchas
- The page scrolls in `#page`, not in the document: use `scroller` (`core.js`) instead of `window.scrollTo` and `window.scrollY`, and put fixed bars outside `#page` (iOS 26 bug, see decisions).
- `location.hash` set to the current hash does not fire `hashchange`: call `route()` directly.
- iOS Safari only gives a decimal keypad with `inputmode="decimal"`, and it shows a comma in PT locale.
- HTTPS only exists when the add-on has its own Tailscale node (`run.sh`); the plain `http://<pi>:8099` path must keep working, so features that need a secure context (camera, service worker) need a fallback or a clear message there.
- The add-on runs with the default init (tini) because `run.sh` starts `tailscaled` in the background; do not set `init: false`.
- GHCR packages are created private on first push; `gym-tracker-aarch64` was made public once. A new image name would need the same.
- Supervisor caches images by version: a changed image under the same version does nothing on the Pi. Releases always bump.
- Force a release without feat/fix commits: Actions > CI > Run workflow > bump. The release job's push to `main` fails if someone pushed meanwhile; the next run releases both.
- `docs/openapi.json` depends on the exact FastAPI/Pydantic versions: they are pinned in `gym/requirements.txt`; generate it with those installed (a venv), or the drift test fails in CI.
- Barcodes: zxing-wasm (`static/vendor/zxing-wasm/`), not the ZXing JS port (it failed on a real curved pack). `tests/e2e.py` has a live-camera check with a fake camera (needs ffmpeg). The wasm file must be served with `application/wasm` (Starlette does by extension).
- Swagger UI is vendored (`gym/app/static/vendor/swagger-ui/`, version in `VERSION`). It must be v5+ for OpenAPI 3.1; the PyPI `swagger-ui-bundle` package is too old. Bump the `?v=` in `main.py` (`swagger_ui`) when updating it.
- Ruff is pinned with an explicit rule set in `pyproject.toml`; newer ruff defaults differ between machines.
