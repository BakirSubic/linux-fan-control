# CLAUDE.md

Guidance for Claude Code when working in this repo, especially when a user asks
to **"set up fan control on my PC"**.

## What this is

- **`daemon/fancontrol.py`:** a root systemd service (`fan-control.service`, installed to `/opt/fan-control`).
  - Discovers hwmon PWM headers, fan RPM inputs, temperature sensors, NVIDIA GPUs (NVML via ctypes) and AMD GPUs (`amdgpu` hwmon).
    - An AMD **graphics card** is an `amdgpu` hwmon chip that has a fan. Integrated Radeon GPUs have no fan and are never treated as GPUs.
    - RX 400–6000 cards → `HwmonControl` with `kind: "amdgpu"` (`pwm1`, and `pwm1_enable=2` gives control back).
    - RX 7000+ (when `device/gpu_od/fan_ctrl/fan_curve` exists) → `AmdOdControl`. It writes a flat 5-point curve plus `c` to commit, and `r` + `c` to reset.
    - GPU temperature = NVIDIA core or AMD `edge` (never `junction`, which runs about 20°C hotter by design).
    - `state.primary.gpu` and the power keys `gpu0…` use the same order: NVIDIA cards first, then AMD.
  - Applies fan curves once per second.
  - Serves a JSON API on `127.0.0.1:8765`.
  - Config lives at `/opt/fan-control/config.json` and is owned by the daemon.
- **Clients** (run as the user, talk only to the API):
  - `app/`: Tauri desktop app
  - `plasmoid/`: KDE Plasma 6 widget
  - `tui/fanctl.py`: terminal UI
  - `tools/identify-fans.py`: header → fan mapping

### API

- **`GET /api/state`:** sensors, fans, controls (`kind`: `hwmon` / `nvidia` / `amdgpu`), `config`, `curve_state`, `panic`, `dry`, `power`, `primary` (`{cpu, gpu}` sensor ids). Clients should use `primary` rather than guessing by chip name.
- **`POST /api/config`:** the **whole** config object. Fetch `state.config`, modify it, then post it back.
  - Required headers: `Content-Type: application/json` and an `X-Client` id.
  - Accepted keys: `interval`, `panic`, `names`, `hidden`, `pairs`, `controls`, `curves`.
  - Posted `curves` are saved into the **active profile**.
- **`POST /api/profile`:** `{"name": "<key>", "reset": false}` switches profile. With `"reset": true` it restores that profile's default curves.

Control config (`config.controls[<control id>]`):

```json
{"mode": "auto|manual|curve", "manual": 50, "curve": "cpu", "min": 0, "max": 100, "offset": 0, "step_up": 0, "step_down": 0}
```

- **Control ids** look like `nct6799@nct6775.656/pwm2` or `nvidia@0/fan0`.
- **Fan inputs** look like `.../fan2`. `config.pairs[control] = fan id` links a header to its RPM reading.
- **Curve types:**
  - `graph`: `sensors[]`, `func` (max/avg/min), `points` `[[°C, %], …]`, `hysteresis` (°C), `smoothing` (s)
  - `mix`: `curves[]` + `func`
  - `flat`: `value`

## Safety rules (always)

- **Never** set a pump below 50%, and never set a CPU or radiator fan to 0%. Use the control's `min`.
- When probing hardware, restore the user's previous `controls` afterwards (in a `finally`).
  - `tools/identify-fans.py` already does this, so prefer it.
- For UI or dev work, run a **read-only daemon**: `python3 daemon/fancontrol.py --dry-run --port 8799 --config /tmp/dev.json`.
  - Point the app at it with `FANCTL_DEV_API=http://127.0.0.1:8799 npm run dev`.
  - Don't experiment against the live daemon on 8765.
- Don't edit `/opt/fan-control/config.json` by hand while the service runs. Use the API.
- Every `sudo` step must be run by the user, who types the password. Run it in a terminal they can see. Never handle their password.
- Keep the panic limits at or above the CPU's normal boost temperature, or the fans will hit 100% under ordinary load.
  - Ryzen 7000/9000: 95°C is normal, so use 100.
  - Intel 12th–14th gen: up to 100°C is normal, so use 100–105.

## Setup playbook ("set up fan control on my PC")

1. **Inspect the hardware** (read-only, no sudo):
   ```bash
   for d in /sys/class/hwmon/hwmon*; do echo "$(cat $d/name): $(ls $d | grep -E '^(pwm[0-9]|fan[0-9]_input)$' | tr '\n' ' ')"; done
   nvidia-smi --query-gpu=name,temperature.gpu,fan.speed --format=csv 2>/dev/null
   cat /sys/class/dmi/id/board_vendor /sys/class/dmi/id/board_name; lscpu | grep "Model name"
   ```
   - **No `pwmN` files:** the Super I/O driver isn't loaded yet. `install.sh` tries `nct6775`, `nct6683`, `it87`, `f71882fg` and `w83627ehf`.
   - **Typical driver by board vendor:** ASUS / MSI / ASRock → Nuvoton `nct6775`; Gigabyte → `it87`, often the out-of-tree version.
2. **Install the daemon:** have the user run `sudo ./install.sh`, then check `systemctl is-active fan-control` and `curl -s 127.0.0.1:8765/api/state`.
   - If there are still no hwmon controls, follow README → Troubleshooting (`sensors-detect`, `acpi_enforce_resources=lax`).
3. **Identify fans:** `python3 tools/identify-fans.py --floor`.
   - Empty headers → hide them (`config.hidden`) and leave them on `auto`.
   - A header driving two fans usually means CPU_FAN + CPU_OPT are linked.
   - `pump_like` → probably an AIO pump. **Ask the user what CPU cooler they have** (AIO or air) before treating anything as a pump.
4. **Ask the user** (one question at a time):
   - Silent or performance priority?
   - What cooler, and where are the radiator and case fans?
   - Anything that sounds loud right now?
5. **Configure through the API:** fetch the config, edit it, post it back.
   - `names` for each control and its fan input, plus `pairs`.
   - Radiator / CPU cooler fans → `curve: "cpu"`, `min` 10–20 (above the fan's stall floor from `--floor`).
   - Case fans → `curve: "case"`.
   - GPU fans (NVIDIA or AMD) → `curve: "gpu"` (0% at idle hands control back to the driver, keeping zero-RPM).
     - **AMD RX 7000+:** if `gpu_od/fan_ctrl/fan_curve` is missing, the user needs `amdgpu.ppfeaturemask=0xfff7ffff` on the kernel command line. That's a bootloader change, so ask first.
   - **AIO pump** → add a `pump` graph curve to **every** profile (switch profile, post, repeat) and set `min: 50`:
     - Silent `[[40,50],[80,55],[92,70]]`
     - Balanced `[[40,50],[70,55],[85,75],[95,90]]`
     - Performance `[[40,60],[70,75],[85,100]]`
   - Then switch back to the profile the user wants.
6. **Verify:** read `/api/state` a few times.
   - Every controlled fan should have `owned: true` and `error: null`.
   - RPMs should match expectations, and `panic` should be `false`.
   - Report a before/after RPM table.
7. **Optional app + widget:**
   - Build deps per README. The `pacman` / `dnf` / `apt` installs need the user's sudo.
   - Then `./install-app.sh` as the user (no sudo).
   - To place the widget on the desktop (ask first), run a Plasma script through `qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript '…'`, using `desktops()[0].addWidget("dev.fancontrol.temps", x, y, 340, 440)`.

**If it's too loud at idle,** compare RPMs with what the BIOS used, then:
- lower the low end of the `cpu` curve, and/or its `min`
- check the pump speed
- remember some fans have a hardware floor (about 700 RPM) that no PWM value can go under

## Development

- **Tests:** `python3 -m unittest discover -s tests`. They use simulated hwmon trees via `FANCONTROL_HWMON`, with no root and no hardware.
  - `test_engine.py`: curves, hysteresis, panic, profiles.
  - `test_amdgpu.py`: RX 6000 and RX 7000 paths, iGPU ignored.
  - `test_api.py`: HTTP security, profile switching, and the TUI drawing every view.
- **CI** (`.github/workflows/ci.yml`) runs:
  - those tests on Python 3.10 / 3.12 / 3.13, plus the stdlib-only import check
  - `shellcheck` on the install scripts
  - widget metadata and config validation
  - `tsc` + `vite build` + `cargo clippy -D warnings`
  - Keep it green: run the same commands locally before pushing.
  - The `CI` job combines all the others, and it's the only required check in the `main` ruleset.
- **Repo rules:**
  - `main` only accepts squash-merged pull requests with a green `CI` check. Never push to `main` directly.
  - CI for pull requests from forks needs maintainer approval. The owner comments `/ci` on the pull request (`.github/workflows/ci-command.yml`), which approves or re-runs CI without executing pull request code.
- **App:**
  - `cd app && npm install`, then `npx tsc -b` (type check), `npm run dev` (browser at :1420, `/api` proxied to `FANCTL_DEV_API`), `npx tauri build --no-bundle` (release binary).
  - Inside Tauri, HTTP goes through the Rust `api_request` command (`src-tauri/src/main.rs`). In the browser it uses Vite's proxy, so no CORS is involved.
  - UI components are shadcn/ui (`app/src/components/ui`, added with `npx shadcn@latest add …`). Keep the neutral (zinc) look and the chart colors `--chart-1..5`: cpu blue, gpu green, pump orange, ram purple, case pink.
- **Widget:**
  - Preview: `plasmoidviewer -a plasmoid/dev.fancontrol.temps -f planar` (planar = desktop) or `-f horizontal` (panel).
  - Lint: `/usr/lib/qt6/bin/qmllint`. Warnings about `i18n` and `Plasmoid.configuration.*` are expected.
  - Reinstall: `kpackagetool6 -t Plasma/Applet -u plasmoid/dev.fancontrol.temps`.
- **Python** (daemon, TUI, tools): standard library only, no dependencies.
