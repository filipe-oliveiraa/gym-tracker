# Agent notes: gym-tracker

Owner Filipe (chat in European Portuguese, direct answers, no em dashes in docs or UI). UI text is English, sentence case.
Users: Filipe and Sofia, on iPhones, opened as a home-screen web app over Tailscale.

Rules:
- Keep it dependency-light: no frontend framework, no CDN, no build step. Relative URLs only (must work under HA ingress).
- Every API change gets a test in `tests/test_api.py`. Run `pytest -q`, `ruff check gym tests`, `node --check gym/app/static/app.js`.
- A release is a version bump in `gym/config.yaml` plus a CHANGELOG line. Without the bump nothing is published.
- Never commit data (`*.db`). Data lives only in the add-on's `/data` on the Pi.
- Schema changes must be additive (`ALTER TABLE ... ADD COLUMN` guarded in `db.connect`); the DB on the Pi holds real history.
- Design tokens are in `style.css` (bumper-plate colours: blue act, green done, yellow record, red destructive). Touch targets 44 px minimum.
- Home Assistant side (install, ports, backups) is documented in the `ha-config` repo, `docs/architecture.md`.
