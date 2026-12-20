# Decisions

- **Own app instead of wger** (2026-12-20): wger exists as a community add-on but is heavy and generic; we want a fast logger shaped to how Filipe and Sofia train, and to own it.
- **HA add-on, not a separate container or server**: the Supervisor runs and restarts it, HA backups (Google Drive) include its data, and it is reachable via Tailscale like HA.
- **Public repo, prebuilt image on GHCR**: the add-on store can read a public repo without credentials and the Pi only pulls an image; building on the Pi would be slow and need SSH deploys. No secrets or data live in the repo.
- **Plain HTTP on port 8099 + ingress**: the iPhone home-screen app needs a stable URL; ingress gives HA login when that matters. HTTPS via Tailscale Serve would enable a service worker but the HA Tailscale add-on config is off limits for automation; revisit if offline use becomes a real need.
- **Vanilla JS, no framework, no CDN, no build**: instant load on a phone over Tailscale, nothing external to break, trivial to change.
- **SQLite with WAL + pre-backup snapshot**: simplest durable store; the snapshot avoids copying a database mid-write.
- **Outbox for set edits instead of full offline mode**: the gym has Wi-Fi; the realistic failure is a short drop, not a whole workout offline.
- **Records**: Epley capped at 12 reps (estimates above that are noise); first session never counts; bodyweight tracked as reps.
- **Design**: dark iron/steel surfaces, chalk text, accents only from the competition plate colours (blue act, green done, yellow record, red destructive). System rounded font. 44 px touch targets.
- **Agent access through HA ops, no extra user or token** (2026-12-20): Claude reaches the API by SSH from the existing CI/ops path (`gym()` helper in `ha-config`), so the Tailscale ACL stays at 22/8123 for `tag:ci` and every call is traced (PR, ops-log, HA notification). Bulk writes are dry-run by default, idempotent, snapshotted and undoable per batch.
- **OpenAPI as the contract**: FastAPI generates it; `docs/openapi.json` is committed and a test fails on drift, so API changes show up in review. Swagger UI at `/api/docs` with its assets vendored in the repo (FastAPI's default loads them from a CDN, which breaks offline and leaks requests).
- **Versions from Conventional Commits** (2026-12-20): no manual bumps; CI computes semver from commit types, builds first and only then commits the bump and tags, so a failed build never leaves a tag without an image. Changelog entries are the commit subjects, so they are written for the reader.
