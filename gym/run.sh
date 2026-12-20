#!/bin/sh
# Add-on entrypoint. Optionally joins the tailnet as its own node and serves the app over HTTPS
# (Tailscale certificate), which the camera barcode scanner needs. Without a key it just runs the app.
set -eu
OPTS=/data/options.json
opt() { [ -f "$OPTS" ] && jq -r --arg k "$1" '.[$k] // empty' "$OPTS" || true; }

KEY="$(opt tailscale_authkey)"
HOST="$(opt tailscale_hostname)"; HOST="${HOST:-gym}"
TS_SOCK=/tmp/tailscaled.sock
export TS_SOCK

if [ -n "$KEY" ] || [ -f /data/tailscale/tailscaled.state ]; then
  mkdir -p /data/tailscale
  # Userspace networking: no TUN device or extra privileges needed. State persists in /data (in HA backups).
  tailscaled --tun=userspace-networking --statedir=/data/tailscale --socket="$TS_SOCK" >/tmp/tailscaled.log 2>&1 &
  i=0; while [ ! -S "$TS_SOCK" ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done
  if tailscale --socket="$TS_SOCK" up ${KEY:+--authkey="$KEY"} --hostname="$HOST" --accept-dns=false --timeout=60s; then
    # HTTPS on 443 with a real certificate for <host>.<tailnet>.ts.net, proxied to the app. Tailnet only (no Funnel).
    tailscale --socket="$TS_SOCK" serve --bg --https=443 http://127.0.0.1:8099 || echo "tailscale serve failed (HTTPS certificates enabled in the tailnet?)"
    tailscale --socket="$TS_SOCK" status --self --peers=false || true
  else
    echo "Tailscale login failed; the app still runs on port 8099. See /tmp/tailscaled.log"
  fi
fi

exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8099 --proxy-headers --forwarded-allow-ips '*'
