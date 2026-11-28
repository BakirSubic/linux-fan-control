#!/usr/bin/env bash
# Builds and installs the Fan Control desktop app + KDE Plasma widget for the current user.
# No root needed: the fan-control daemon (install.sh) is what touches the hardware.
# Build deps: Rust, Node.js + npm, WebKitGTK 4.1, libappindicator (see README).
set -euo pipefail
cd "$(dirname "$0")"
[ "$EUID" -ne 0 ] || { echo "Run this as your normal user, not root."; exit 1; }

BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor"

if [ "${1:-}" != "--no-build" ]; then
  echo ">> Building the app (first build takes a few minutes)"
  (cd app && npm install --no-fund --no-audit && npx tauri build --no-bundle)
fi

echo ">> Installing app"
install -Dm755 app/src-tauri/target/release/fan-control "$BIN/fan-control"
install -Dm644 app/src-tauri/icons/icon.png "$ICONS/512x512/apps/fan-control.png"
install -Dm644 app/src-tauri/icons/128x128.png "$ICONS/128x128/apps/fan-control.png"
install -Dm644 app/src-tauri/icons/icon.svg "$ICONS/scalable/apps/fan-control.svg"
mkdir -p "$APPS"
cat > "$APPS/fan-control.desktop" <<EOF
[Desktop Entry]
Name=Fan Control
GenericName=Fan curves
Comment=Fan curves, temperatures and profiles
Exec=$BIN/fan-control
Icon=fan-control
Terminal=false
Type=Application
Categories=System;Monitor;Settings;
Keywords=fan;temperature;cooling;pwm;
StartupWMClass=fan-control
EOF
rm -f "$APPS/fan-control-ui.desktop"   # old browser launcher
update-desktop-database "$APPS" 2>/dev/null || true
gtk-update-icon-cache -q "$ICONS" 2>/dev/null || true

echo ">> Installing Plasma widget"
if kpackagetool6 -t Plasma/Applet -s dev.fancontrol.temps >/dev/null 2>&1; then
  kpackagetool6 -t Plasma/Applet -u plasmoid/dev.fancontrol.temps
else
  kpackagetool6 -t Plasma/Applet -i plasmoid/dev.fancontrol.temps
fi

echo
echo ">> Done."
echo "   App:    'Fan Control' in the launcher (or run: fan-control)"
echo "   Widget: right-click desktop/panel → Add or Manage Widgets → 'Fan Control'"
