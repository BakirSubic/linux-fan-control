#!/usr/bin/env bash
# Installs the fan-control daemon (root) + the fanctl TUI.
#   - loads a motherboard fan-controller driver if no PWM outputs are visible yet
#   - installs /opt/fan-control and the fan-control.service systemd unit
# Your config (/opt/fan-control/config.json) is kept on re-install.
set -euo pipefail
cd "$(dirname "$0")"
[ "$EUID" -eq 0 ] || exec sudo "$0" "$@"

have_pwm() { compgen -G "/sys/class/hwmon/hwmon*/pwm[0-9]" >/dev/null; }

echo ">> Checking for motherboard fan controllers"
if have_pwm; then
  echo "   PWM outputs already visible: $(grep -l . /sys/class/hwmon/hwmon*/name | xargs -I{} sh -c 'ls $(dirname {})/pwm[0-9] >/dev/null 2>&1 && cat {}' | sort -u | tr '\n' ' ')"
else
  # Common Super I/O chips: Nuvoton (most ASUS/MSI/ASRock), ITE (Gigabyte), Fintek.
  for mod in nct6775 nct6683 it87 f71882fg w83627ehf; do
    if modprobe "$mod" 2>/dev/null && sleep 1 && have_pwm; then
      echo "   loaded $mod"
      echo "$mod" > /etc/modules-load.d/fan-control.conf
      break
    fi
    modprobe -r "$mod" 2>/dev/null || true
  done
  if ! have_pwm; then
    echo "!! No motherboard PWM outputs found. GPU fans (NVIDIA) will still work."
    echo "   Next steps: run 'sudo sensors-detect' (lm_sensors) to find your chip's driver,"
    echo "   check 'dmesg | grep -i -e nct -e it87 -e \"resource conflict\"', and see README → Troubleshooting."
  fi
fi

echo ">> Installing daemon to /opt/fan-control"
install -d /opt/fan-control
install -m 755 daemon/fancontrol.py /opt/fan-control/
install -m 755 tui/fanctl.py /opt/fan-control/
ln -sf /opt/fan-control/fanctl.py /usr/local/bin/fanctl
rm -f /opt/fan-control/index.html            # old built-in web UI (replaced by the app)

# migrate from the old unit name
if systemctl list-unit-files fan-control-ui.service >/dev/null 2>&1 && [ -f /etc/systemd/system/fan-control-ui.service ]; then
  systemctl disable --now fan-control-ui.service 2>/dev/null || true
  rm -f /etc/systemd/system/fan-control-ui.service
fi
install -m 644 daemon/fan-control.service /etc/systemd/system/fan-control.service
systemctl daemon-reload
systemctl enable fan-control.service >/dev/null
systemctl restart fan-control.service

if [ -n "${SUDO_USER:-}" ]; then
  APPS="$(getent passwd "$SUDO_USER" | cut -d: -f6)/.local/share/applications"
  sudo -u "$SUDO_USER" mkdir -p "$APPS"
  rm -f "$APPS/fan-control-ui.desktop"
  sudo -u "$SUDO_USER" tee "$APPS/fanctl.desktop" >/dev/null <<'EOF'
[Desktop Entry]
Name=fanctl
Comment=Fan control in the terminal
Exec=fanctl
Terminal=true
Icon=utilities-terminal
Type=Application
Categories=System;Monitor;
EOF
fi

sleep 2
systemctl --no-pager --lines=3 status fan-control.service || true
echo
echo ">> Daemon installed. Every fan starts on Auto (firmware control) until you change it."
echo "   Terminal UI: fanctl      Desktop app + widget: ./install-app.sh (as your user)"
