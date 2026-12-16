#!/bin/bash
# 1-Click Installer for macOS Content Hub Local Agent + Chrome Extension v3
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BRIDGE_DIR="$HOME/.contenthub_bridge"
EXT_DIR="$HOME/ContentHub_Chrome_Extension"
PLIST="$HOME/Library/LaunchAgents/com.contenthub.localbridge.plist"
PY_BIN="$(which python3)"

echo "=========================================="
echo "  Content Hub v3 — Mac Local Agent Setup  "
echo "=========================================="
read -p "Nhap IP Server Content Hub (mac dinh 192.168.1.140): " SERVER_IP
SERVER_IP="${SERVER_IP:-192.168.1.140}"

mkdir -p "$BRIDGE_DIR" "$EXT_DIR"
cp "$SCRIPT_DIR/local_bridge_8896.py" "$SCRIPT_DIR/local_replica.py" "$SCRIPT_DIR/mac_inverter.py" "$BRIDGE_DIR/"
cat > "$BRIDGE_DIR/bridge_config.json" <<EOF
{
  "target_host": "$SERVER_IP",
  "target_port": 8896,
  "fallback_url": "https://hub.khaihoanderma.com"
}
EOF

rm -rf "$EXT_DIR/drivers" "$EXT_DIR/icons"
cp -R "$REPO_ROOT/chrome_sidepanel/"* "$EXT_DIR/"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.contenthub.localbridge</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY_BIN</string>
    <string>$BRIDGE_DIR/local_bridge_8896.py</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$BRIDGE_DIR/bridge.log</string>
  <key>StandardErrorPath</key>
  <string>$BRIDGE_DIR/bridge.err.log</string>
</dict>
</plist>
EOF

UID_NUM="$(id -u)"
launchctl bootout "gui/$UID_NUM/com.contenthub.localbridge" 2>/dev/null || true
sleep 1
launchctl bootstrap "gui/$UID_NUM" "$PLIST"
sleep 1

echo ""
echo "✓ Da cai xong Local Agent (8896 + 8897 + Shadow DB) va Extension tai: $EXT_DIR"
echo "-> Mo Chrome -> chrome://extensions/ -> Developer mode -> Load unpacked -> chon: $EXT_DIR"
read -p "Nhan Enter de dong..."
