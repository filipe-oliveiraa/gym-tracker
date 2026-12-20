# Gym Tracker

Gym log for the people in this home: sets pre-filled from last time, rest timer, records, routines and progress charts. Everything is stored in this add-on and included in Home Assistant backups.

## Use on a phone
Open `http://<home-assistant-ip>:8099` (over Tailscale when away), then Share > Add to Home Screen. It opens full screen like an app. Pick your name once.

## Options
- `users`: the people who train. Each gets separate workouts, routines and records. Do not rename someone after they have data (their history is stored under the name).

## Network
Port 8099 has no login: anyone on your LAN or tailnet can open it. To allow only the Home Assistant panel (which needs an HA login), clear the port in the Network section.

## Backups
Before each backup the add-on writes a consistent copy of the database (`gym-snapshot.db`) next to the live one.
