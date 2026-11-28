<div align="center">

<img src="app/src-tauri/icons/icon.png" width="96" alt="Fan Control icon">

# Fan Control for Linux

**Fan curves for your motherboard, NVIDIA and AMD GPU fans, with a desktop app, a KDE Plasma widget and a terminal UI.**

[![CI](https://github.com/BakirSubic/linux-fan-control/actions/workflows/ci.yml/badge.svg)](https://github.com/BakirSubic/linux-fan-control/actions/workflows/ci.yml)

Silent / Balanced / Performance profiles · drag-to-edit curves · hysteresis & smoothing · panic protection

</div>

![Dashboard](docs/screenshots/dashboard.png)

---

## Features

- **Controls every fan it can find, with no vendor tools needed:**
  - motherboard headers through the kernel's hwmon drivers (Nuvoton `nct6775`, ITE `it87`, …)
  - NVIDIA GPU fans through NVML
  - AMD GPU fans through `amdgpu`
- **Curves, not just fixed speeds.** Each fan follows a graph curve driven by one or more sensors (max / average / min), or a *mix* curve such as "whichever of CPU, GPU or RAM needs the most airflow".
- **Profiles.** Silent, Balanced and Performance each keep their own curves. Switch them from the app, the tray, the widget or the TUI.
- **Calm fans.** Hysteresis (don't slow down for small drops), smoothing (average out spiky sensors like Ryzen `Tctl`) and ramp limits (no sudden jumps).
- **GPU zero-RPM is kept.** Below the GPU curve's first step, control goes back to the GPU driver (NVIDIA or AMD), so the fans still stop at idle.
- **Safe by default.**
  - Every fan starts on **Auto** (firmware control) until you change it.
  - **Panic mode** puts all fans at 100% if the CPU or GPU stays over its limit for 3 seconds.
  - Stopping the service hands every fan back to the BIOS or driver.
- **Three front-ends, always in sync:**
  - a desktop app (Tauri + React + [shadcn/ui](https://ui.shadcn.com)) with a tray icon
  - a KDE Plasma 6 widget for your desktop or panel
  - `fanctl`, a keyboard-driven terminal UI

| Curves | Sensors |
|---|---|
| ![Curve editor](docs/screenshots/curves.png) | ![Sensors](docs/screenshots/sensors.png) |
| **Light theme** | **`fanctl` terminal UI** |
| ![Light theme](docs/screenshots/dashboard-light.png) | ![fanctl](docs/screenshots/tui-controls.png) |

**Desktop widget (KDE Plasma 6):**
- **On the desktop:** a card with CPU and GPU temperature gauges, fan speed bars and profile buttons, or a compact temperature tile.
- **In a panel:** `CPU 46° GPU 41°`, with a popup to switch profiles.

---

## How it works

```
 motherboard fans (hwmon) ──┐                                       ┌── Desktop app + tray
                            ├──▶ fan-control daemon (root) ◀── API ──┼── Plasma widget
 NVIDIA GPU fans (NVML) ────┘    127.0.0.1:8765                     └── fanctl (TUI)
```

- **The daemon** is a single Python file with no dependencies. It runs as a systemd service, reads sensors every second, applies the curves and writes the PWM values.
- **Everything else** is a normal unprivileged client of its local API.
- **Security:** the API only listens on `127.0.0.1`, rejects other `Host` headers, and only accepts JSON `POST`s, so websites can't drive your fans.

---

## Requirements

| | |
|---|---|
| **OS** | Linux with systemd |
| **Daemon** | Python ≥ 3.10 (standard library only) |
| **Motherboard fans** | A Super I/O chip with a hwmon PWM driver: `nct6775` (most ASUS / MSI / ASRock boards), `it87` (Gigabyte), `nct6683`, `f71882fg`, … |
| **NVIDIA GPU fans** | Proprietary NVIDIA driver (uses `libnvidia-ml.so`) |
| **AMD GPU fans** | `amdgpu` driver. RX 400 – RX 6000 use `pwm1`. RX 7000+ use the card's fan curve and need overdrive enabled (see Troubleshooting). Integrated Radeon GPUs have no fan and are ignored. *Covered by tests on simulated hardware, not yet on a real card; reports welcome.* |
| **Desktop app (build)** | Rust, Node.js + npm, WebKitGTK 4.1, libappindicator |
| **Widget** | KDE Plasma 6 |

Tested on CachyOS (Arch) with an ASUS TUF B850 board (`nct6799`), a Ryzen 9 7900X with an AIO, and an RTX 4070 Ti SUPER.

---

## Quick start

```bash
git clone https://github.com/BakirSubic/linux-fan-control.git
cd linux-fan-control
sudo ./install.sh        # daemon + fanctl, loads your fan chip driver
fanctl                   # terminal UI, works right away
```

### Desktop app + widget

Install the build dependencies:

```bash
# Arch / CachyOS / Manjaro
sudo pacman -S --needed rust nodejs npm webkit2gtk-4.1 libappindicator-gtk3
# Fedora
sudo dnf install rust cargo nodejs npm webkit2gtk4.1-devel libappindicator-gtk3-devel openssl-devel
# Debian / Ubuntu (24.04+)
sudo apt install rustc cargo nodejs npm libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev build-essential
```

Then build and install. No root is needed for this step:

```bash
./install-app.sh
```

- **App:** "Fan Control" in your launcher, or run `fan-control`.
- **Widget:** right-click the desktop or a panel → **Add or Manage Widgets** → search **Fan Control**.

Node.js is only needed to build the app. The installed app is one native binary that doesn't use Node.

### Let Claude set it up for you

This repo includes a [`CLAUDE.md`](CLAUDE.md) setup guide for [Claude Code](https://claude.com/claude-code). Open the folder in Claude Code and say:

> set up fan control on my PC

Claude will:
- check your hardware and load the right driver
- install the daemon
- find out which header drives which fan (and spot an AIO pump)
- ask whether you want silent or performance
- name your fans and set sensible curves
- install the app and widget

It asks before every step that needs `sudo`.

---

## Configuring your fans

1. **Find out which header is which fan:**
   ```bash
   python3 tools/identify-fans.py           # ~15 s per header
   python3 tools/identify-fans.py --floor   # also measure each fan's minimum RPM
   ```
   For each PWM header this briefly runs the fan at 100% and then 30%, and reports which RPM readings react. It also flags pump-like behavior (high RPM that barely slows down). Your previous settings are always restored.
2. **Name the fans and pair each header with its RPM reading:** open a fan on the Dashboard → *Name, pairing & limits*.
3. **Pick a mode** for each fan: **Auto** (firmware), **Manual** (fixed %) or **Curve**. Typical setup:

   | Fan | Curve |
   |---|---|
   | CPU cooler / radiator fans | `CPU` |
   | Case fans | `Case (hottest part)`: max of CPU, GPU and RAM |
   | GPU fans | `GPU` |
   | AIO pump | Its own curve with **Min 50%** or higher. Never let a pump stop or crawl. |

4. **Choose a profile.** Edits to curves apply to the active profile only. *Reset profile* restores its defaults.

### About CPU temperatures

AMD Ryzen 7000/9000 and recent Intel CPUs **boost until they reach about 95–100°C** under heavy all-core load. That's by design, not a cooling problem.
- **More fan speed** buys a little more clock speed, not much lower temperatures.
- **Silent** accepts 95°C with quiet fans. **Performance** maxes out airflow for the highest sustained clocks.
- **If you want lower temperatures and less noise,** BIOS options such as AMD *Eco Mode* or a PBO temperature limit help far more than any fan curve.

The default panic limits are **CPU 100°C, GPU 90°C**, measured as a 3-second average. Change them in Settings.

---

## `fanctl` keys

| Key | Action |
|---|---|
| `tab` / `1` `2` `3` | Switch view: controls, curves, sensors |
| `↑` `↓` | Select |
| `m` | Cycle mode: auto → manual → curve |
| `←` `→` (`shift` for ×10) | Change manual speed, or pick the curve a fan follows |
| `e` | Edit curve points: `tab` next point, arrows move it, `a` add, `x` delete, `esc` done |
| `h`/`H` `s`/`S` `c` | Hysteresis, smoothing, combine function |
| `p` | Next profile |
| `ctrl+p` | Command palette |
| `q` | Quit |

![fanctl curves](docs/screenshots/tui-curves.png)

---

## Troubleshooting

<details>
<summary><b>No motherboard fans show up</b></summary>

- **Find the right driver:** run `sudo sensors-detect` (from `lm_sensors`), then load the driver it suggests: `sudo modprobe <driver>`.
- **Check the kernel log:** `dmesg | grep -i -e nct -e it87 -e "resource conflict"`.
  - If you see an **ACPI resource conflict**, add `acpi_enforce_resources=lax` to your kernel command line and reboot.
- **Newer Gigabyte boards** often need the out-of-tree [`it87`](https://github.com/frankcrawford/it87) driver.
- **Make the driver load at boot:** `echo <driver> | sudo tee /etc/modules-load.d/fan-control.conf`.
- **Laptops** usually don't expose PWM. Look at `thinkpad_acpi fan_control=1`, `dell-smm-hwmon` or NBFC instead.

</details>

<details>
<summary><b>AMD RX 7000 / RX 9000 GPU fans don't show up or don't react</b></summary>

- **Why:** RDNA3 and newer cards ignore the classic `pwm1` control. Fan Control instead writes the card's own fan curve (`gpu_od/fan_ctrl/fan_curve`), which only exists when the amdgpu **overdrive** feature is enabled.
- **Enable overdrive:** add `amdgpu.ppfeaturemask=0xfff7ffff` to your kernel command line, reboot, then restart the service: `sudo systemctl restart fan-control`.
- **Check it worked:** `ls /sys/class/drm/card*/device/gpu_od/fan_ctrl/fan_curve` should list the file.
- **Handing control back:** on *Auto* (or when the GPU curve reaches 0%) the card's default curve is restored, including zero-RPM.

</details>

<details>
<summary><b>A fan won't go slower than ~700 RPM, or stops completely</b></summary>

- **It won't go slower:** many fans have a hardware minimum speed. `tools/identify-fans.py --floor` shows each fan's real range.
- **It stops at 0%:** set a **Min %** so it always keeps spinning. This is essential for pumps.

</details>

<details>
<summary><b>GPU fans never go below ~30%</b></summary>

- **Why:** NVIDIA cards, and AMD's fan curve, enforce a minimum speed while software controls them.
- **What the app does:** the GPU curves return 0% at idle temperatures, which hands control back to the driver so its zero-RPM mode still works.

</details>

<details>
<summary><b>Service status, logs, uninstall</b></summary>

Status and logs:

```bash
systemctl status fan-control
journalctl -u fan-control -f
```

Uninstall:

```bash
sudo systemctl disable --now fan-control
sudo rm -rf /opt/fan-control /etc/systemd/system/fan-control.service /usr/local/bin/fanctl /etc/modules-load.d/fan-control.conf
rm -f ~/.local/bin/fan-control ~/.local/share/applications/fan-control.desktop
kpackagetool6 -t Plasma/Applet -r dev.fancontrol.temps
```

Stopping the service returns all fans to firmware control.

</details>

---

## Development

Every push and pull request runs [CI](.github/workflows/ci.yml):
- Python tests on 3.10, 3.12 and 3.13: engine, AMD and NVIDIA paths, HTTP API and TUI, all against simulated hardware
- a check that the daemon, TUI and tools only use the standard library
- `shellcheck` on the install scripts
- validation of the widget package
- the app's TypeScript type check, Vite build and `cargo clippy -D warnings`

```bash
python3 -m unittest discover -s tests                  # same tests CI runs, no root or hardware needed

# Read-only daemon for UI work: reads real sensors, never writes to hardware
python3 daemon/fancontrol.py --dry-run --port 8799 --config /tmp/dev.json

cd app && npm install
FANCTL_DEV_API=http://127.0.0.1:8799 npm run dev       # UI in the browser at http://127.0.0.1:1420
npx tauri dev                                          # or as the native app
```

| Path | What's there |
|---|---|
| `daemon/fancontrol.py` | Daemon: hwmon/NVML discovery, curve engine, JSON API |
| `app/` | Tauri 2 + React + Tailwind v4 + shadcn/ui desktop app |
| `plasmoid/` | KDE Plasma 6 widget (QML) |
| `tui/fanctl.py` | Terminal UI (no dependencies, truecolor ANSI) |
| `tools/identify-fans.py` | Header → fan mapping and minimum-speed sweep |

API: `GET /api/state` · `POST /api/config` (full config) · `POST /api/profile {"name": "silent", "reset": false}`

### Contributing

Pull requests are welcome.
- **Changing `main`:** it's protected. Every change lands through a pull request with a green `CI` check, and pull requests are squash-merged.
- **CI on pull requests from forks:** it doesn't run automatically. The maintainer starts it by commenting **`/ci`** on the pull request.

## Disclaimer

This software controls cooling hardware. Panic protection and safe defaults are built in, but you are responsible for your configuration, especially pumps and CPU fans. Use at your own risk.

## License

[MIT](LICENSE)
