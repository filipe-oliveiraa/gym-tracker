# Runbook

What to do, step by step. "HA" means Home Assistant on the Pi (`http://192.168.1.173:8123`, or `100.115.220.48` over Tailscale).

## First install (once)
Needs: GitHub login, HA admin.
1. Wait for the first green `release` job in Actions (it pushes the image).
2. GitHub > your profile > Packages > `gym-tracker-aarch64` > Package settings > Change visibility > Public. The Pi pulls without credentials.
3. HA > Settings > Add-ons > Add-on store > ⋮ > Repositories > add `https://github.com/filipe-oliveiraa/gym-tracker` > Close.
4. Find "Gym Tracker" (scroll to the repository's section) > Install. Turn on "Start on boot", "Watchdog" and "Show in sidebar". Start.
5. Log tab shows `Uvicorn running on http://0.0.0.0:8099`. Open `http://100.115.220.48:8099` on the phone > Share > Add to Home Screen. Same on Sofia's phone.

## Turn on HTTPS (needed for the camera barcode scanner)
The add-on can join the tailnet as its own small node (`gym`) and serve **only this app** over HTTPS with a real Tailscale certificate, at `https://gym.<tailnet>.ts.net`. Nothing is exposed to the internet (no Funnel), Home Assistant is not involved, and the node can be limited to the two of you.
1. Tailscale admin > DNS: MagicDNS on, **HTTPS Certificates** on (once per tailnet).
2. Tailscale admin > Access controls: add the tag and a rule so only household members reach it on 443, and the node itself reaches nothing:
   ```jsonc
   "tagOwners": { "tag:gym": ["autogroup:admin"] },
   "grants": [ { "src": ["autogroup:member"], "dst": ["tag:gym"], "ip": ["tcp:443"] } ]
   ```
   If the policy already gives members access to everything, the grant is implied; keep it anyway so the intent is explicit. Add a test: `{"src": "autogroup:member", "accept": ["tag:gym:443"]}` and `{"src": "tag:ci", "deny": ["tag:gym:443"]}`.
3. Tailscale admin > Settings > Keys > Generate auth key: **one-off**, **pre-approved**, tag `tag:gym`, expiry 1 day.
4. HA > Add-ons > Gym Tracker > Configuration: paste it into `tailscale_authkey` (leave `tailscale_hostname` as `gym`) > Save > Restart.
5. Log tab shows the node; Tailscale admin shows machine `gym` (tagged nodes do not expire). Clear `tailscale_authkey` and save: the login is stored in the add-on's data and survives restarts and restores.
6. On each phone open `https://gym.<tailnet>.ts.net` > Share > Add to Home Screen, and delete the old `http://...:8099` shortcut (Home also shows a link to the secure version). Pick your name once more: each address keeps its own settings.
7. Optional, tighter: Add-on > Configuration > Network > clear port 8099 so the app is no longer on the home LAN at all (only the tailnet HTTPS address and the HA panel remain).

Note: the certificate name (`gym.<tailnet>.ts.net`) is public in Certificate Transparency logs, like every Tailscale HTTPS name. The tailnet name is random; nothing is reachable from outside the tailnet.

## Update to a new version
HA > Settings > Add-ons > Gym Tracker > Update (the changelog is shown). If "Update" does not appear: Add-on store > ⋮ > Check for updates. Data is kept; migrations run on start.

## Roll back a bad version
The Supervisor cannot install an older image directly. Use the backup HA takes before updating:
1. HA > Settings > System > Backups > pick the backup from just before the update (partial "addon_gym_tracker" or a full one).
2. Restore > select only "Gym Tracker" > Restore. That brings back the previous version and its data as of the backup.
3. Fix forward in the repo (`fix:` commit) so the next release is good. Sets logged after that backup are lost, so export first if they matter: `http://<pi>:8099/api/export.json`.

## App does not open
| Symptom | Check |
|---|---|
| "Can't reach the Pi" in the app | Tailscale on in the phone? `http://100.115.220.48:8123` opens? |
| HA works, app does not | Add-on > Info: running? Log tab errors? Start it; Watchdog restarts it on crashes |
| `https://gym...` does not load | Add-on log: Tailscale login failed (new key, step 3) or `serve failed` (HTTPS Certificates off, step 1). The app still works on port 8099 meanwhile |
| Install fails "pull access denied" | The GHCR package is still private (First install, step 2) |
| Old UI after an update | Pull to refresh; the page itself is never cached, assets are versioned |
| Yellow "changes waiting" badge stays | Phone has no route to the Pi. Changes are kept on the phone and sent when it is back; do not clear Safari data meanwhile |

## Import old history
Claude does it through HA ops (see [api.md](api.md)): it converts the notes, runs a dry run, shows the summary (workouts, sets, new exercise names, date range) and writes only after you agree. Each import has a batch name.

## Undo an import
Ask Claude, or `POST /api/import/undo {"batch": "<name>", "dry_run": false}` (list batches with `GET /api/import/batches`). Only imported rows of that batch go; workouts logged in the app stay. A copy of the database is taken first (`pre-undo-*.db`).

## Restore the data
- Normal path: HA backup restore of the add-on (as in "Roll back").
- Every HA backup also holds `gym-snapshot.db`, a consistent copy made right before the backup. Bulk writes leave `pre-import-*.db` / `pre-undo-*.db` in the add-on's data. Putting one of these back needs access to the add-on's `/data` (not exposed today; an in-app restore is in the backlog). Ask Claude to plan it.

## Add or rename a person
Add-on > Configuration > `users` > add a name > Save > Restart. Do not rename someone who has data: rows are stored under the name. To merge or rename, ask Claude (export, rewrite, import).

## Force a release
Actions > CI > Run workflow > branch `main` > bump `patch`/`minor`/`major`. Normally not needed: `feat:` and `fix:` commits release on their own.

## Close the direct port
Add-on > Configuration > Network > clear the 8099 field > Save > Restart. Then only the HA "Gym" panel works (needs HA login). The home-screen shortcut stops working.
