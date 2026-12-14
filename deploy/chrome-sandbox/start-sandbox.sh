#!/usr/bin/env bash
set -euo pipefail

export DISPLAY=:99
PROFILE_DIR="${SANDBOX_PROFILE_DIR:-/data/chrome-profile}"
EXT_SRC="/app/chrome_sidepanel"
EXT_DST="/tmp/ext_xeon"
START_URL="${SANDBOX_START_URL:-https://www.threads.com/}"

mkdir -p "$PROFILE_DIR"
rm -f "$PROFILE_DIR/SingletonLock" "$PROFILE_DIR/SingletonSocket" "$PROFILE_DIR/SingletonCookie"

rm -rf "$EXT_DST"
cp -r "$EXT_SRC" "$EXT_DST"

python3 - <<'PY'
import json, os
cfg = {
    "auth_token": os.environ.get("SANDBOX_AUTH_TOKEN", "ch_sess_DRg5JrQmZy1fePIi1gJYhBuTT9xKqB4u97QB2Vq9KJ0"),
    "device_id": os.environ.get("SANDBOX_DEVICE_ID", "xeon_worker_1"),
    "bound_profile_id": os.environ.get("SANDBOX_PROFILE_ID", "khai_hoan"),
    "staff_name": os.environ.get("SANDBOX_STAFF_NAME", "Quản trị viên"),
    "machine_label": os.environ.get("SANDBOX_MACHINE_LABEL", "Xeon Docker Sandbox 24/7 (Ẩn)"),
    "hub_url": os.environ.get("SANDBOX_HUB_URL", "http://content-hub:8896"),
    "machine_name": os.environ.get("SANDBOX_MACHINE_NAME", "Xeon Docker Sandbox"),
    "device_role": os.environ.get("SANDBOX_DEVICE_ROLE", "standby"),
}
with open("/tmp/ext_xeon/worker_defaults.json", "w", encoding="utf-8") as f:
    json.dump(cfg, f, ensure_ascii=False)
PY

rm -f /tmp/.X99-lock
Xvfb :99 -screen 0 1366x900x24 -nolisten tcp &
sleep 1

fluxbox >/tmp/fluxbox.log 2>&1 &

if [ -n "${SANDBOX_VNC_PASSWORD:-}" ]; then
  mkdir -p /root/.vnc
  x11vnc -storepasswd "$SANDBOX_VNC_PASSWORD" /root/.vnc/passwd
  VNC_AUTH_ARGS="-rfbauth /root/.vnc/passwd"
else
  VNC_AUTH_ARGS="-nopw"
fi

x11vnc -display :99 -forever -shared -rfbport 5900 $VNC_AUTH_ARGS >/tmp/x11vnc.log 2>&1 &
websockify --web=/usr/share/novnc 6080 localhost:5900 >/tmp/novnc.log 2>&1 &

echo "[chrome-sandbox] Starting Chromium (device_id=${SANDBOX_DEVICE_ID:-xeon_worker_1}, hub=${SANDBOX_HUB_URL:-http://content-hub:8896})..."

while true; do
  rm -f "$PROFILE_DIR/SingletonLock" "$PROFILE_DIR/SingletonSocket" "$PROFILE_DIR/SingletonCookie"
  chromium \
    --no-sandbox \
    --disable-dev-shm-usage \
    --user-data-dir="$PROFILE_DIR" \
    --load-extension="$EXT_DST" \
    --no-first-run \
    --no-default-browser-check \
    --disable-background-timer-throttling \
    --disable-backgrounding-occluded-windows \
    --disable-renderer-backgrounding \
    --disable-features=CalculateNativeWinOcclusion \
    --window-position=0,0 \
    --window-size=1366,900 \
    "$START_URL" || true
  echo "[chrome-sandbox] Chromium exited, restarting in 3s..."
  sleep 3
done
