#!/usr/bin/env python3
"""fan-control daemon: fan curves for Linux (hwmon PWM headers + NVIDIA GPUs via NVML).

Serves a small JSON API on 127.0.0.1 that the desktop app, the Plasma widget and
the `fanctl` TUI talk to.

Run as root:   sudo python3 fancontrol.py          -> API on http://127.0.0.1:8765
Read-only:     python3 fancontrol.py --dry-run      (never writes to hardware)
"""
import argparse
import ctypes
import json
import re
import os
import signal
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
HWMON = os.environ.get("FANCONTROL_HWMON", "/sys/class/hwmon")  # override only for testing


def rd(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def rd_int(path):
    v = rd(path)
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def wr(path, value):
    with open(path, "w") as f:
        f.write(str(value))


def parse_od_fan_curve(text):
    """Parse amdgpu gpu_od/fan_ctrl/fan_curve (RDNA3+).

    Returns (n_points, (tmin, tmax), (pmin, pmax)); falls back to kernel defaults.
    Example:  OD_FAN_CURVE:\n0: 25C 15%\n...\nOD_RANGE:\nFAN_CURVE(hotspot temp): 25C 100C\nFAN_CURVE(fan speed): 15% 100%
    """
    points = len(re.findall(r"^\s*\d+:\s*\d+C\s+\d+%", text, re.M)) or 5
    t = re.search(r"FAN_CURVE\(hotspot temp\):\s*(\d+)C\s+(\d+)C", text)
    p = re.search(r"FAN_CURVE\(fan speed\):\s*(\d+)%\s+(\d+)%", text)
    return (points, (int(t[1]), int(t[2])) if t else (25, 100), (int(p[1]), int(p[2])) if p else (15, 100))


# ---------------------------------------------------------------- hwmon ----
class HwmonChip:
    def __init__(self, path):
        self.path = path
        self.name = rd(os.path.join(path, "name"), "unknown")
        dev = os.path.realpath(os.path.join(path, "device")) if os.path.exists(os.path.join(path, "device")) else path
        # Stable id across reboots (hwmonN numbering is not stable).
        self.key = f"{self.name}@{os.path.basename(dev)}"


def discover_hwmon():
    """Returns (temps, fans, pwms, gpu_power) from /sys/class/hwmon.

    AMD graphics cards are hwmon chips named "amdgpu" that have a fan; integrated
    Radeon GPUs share the driver name but expose no fan, so they are ignored as GPUs.
    """
    temps, fans, pwms, gpu_power = [], [], [], []
    if not os.path.isdir(HWMON):
        return temps, fans, pwms, gpu_power
    amd_index = 0
    for entry in sorted(os.listdir(HWMON), key=lambda s: int(s[5:]) if s[5:].isdigit() else 0):
        chip = HwmonChip(os.path.join(HWMON, entry))
        files = os.listdir(chip.path)
        amd = chip.name == "amdgpu" and any(re.fullmatch(r"(pwm\d+|fan\d+_input)", f) for f in files)
        if amd:
            od = os.path.join(chip.path, "device", "gpu_od", "fan_ctrl", "fan_curve")
            for pw in ("power1_average", "power1_input"):
                if pw in files:
                    gpu_power.append(os.path.join(chip.path, pw))
                    break
        for f in sorted(files):
            if f.startswith("temp") and f.endswith("_input"):
                n = f[4:-6]
                label = rd(os.path.join(chip.path, f"temp{n}_label")) or f"temp{n}"
                t = {"id": f"{chip.key}/temp{n}", "chip": chip.name, "label": label, "path": os.path.join(chip.path, f)}
                if amd and label == "edge":   # core temp: comparable to NVIDIA's GPU temp
                    t["gpu_primary"] = True
                temps.append(t)
            elif f.startswith("fan") and f.endswith("_input"):
                n = f[3:-6]
                label = rd(os.path.join(chip.path, f"fan{n}_label")) or f"Fan {n}"
                fans.append({"id": f"{chip.key}/fan{n}", "chip": chip.name, "label": label,
                             "path": os.path.join(chip.path, f)})
            elif f.startswith("pwm") and f[3:].isdigit():
                n = f[3:]
                enable = os.path.join(chip.path, f"pwm{n}_enable")
                pwms.append({"id": f"{chip.key}/pwm{n}", "chip": chip.name,
                             "label": f"AMD GPU {amd_index + 1} Fan" if amd else f"{chip.name} PWM {n}",
                             "path": os.path.join(chip.path, f),
                             "enable": enable if os.path.exists(enable) else None,
                             "fan_guess": f"{chip.key}/fan{n}",
                             "amd": amd, "od": od if amd and os.path.exists(od) else None})
        amd_index += amd
    return temps, fans, pwms, gpu_power


# --------------------------------------------------------------- NVIDIA ----
class NVML:
    def __init__(self):
        self.lib = None
        self.gpus = []  # [(index, handle, name, fan_count, (min,max))]
        for name in ("libnvidia-ml.so.1", "libnvidia-ml.so"):
            try:
                self.lib = ctypes.CDLL(name)
                break
            except OSError:
                pass
        if not self.lib or self.lib.nvmlInit_v2() != 0:
            self.lib = None
            return
        count = ctypes.c_uint()
        self.lib.nvmlDeviceGetCount_v2(ctypes.byref(count))
        for i in range(count.value):
            h = ctypes.c_void_p()
            if self.lib.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(h)) != 0:
                continue
            buf = ctypes.create_string_buffer(96)
            self.lib.nvmlDeviceGetName(h, buf, 96)
            nf = ctypes.c_uint(0)
            if self.lib.nvmlDeviceGetNumFans(h, ctypes.byref(nf)) != 0:
                nf.value = 0
            mn, mx = ctypes.c_uint(0), ctypes.c_uint(100)
            self.lib.nvmlDeviceGetMinMaxFanSpeed(h, ctypes.byref(mn), ctypes.byref(mx))
            self.gpus.append((i, h, buf.value.decode(errors="replace"), nf.value, (mn.value, mx.value)))

    def temp(self, h):
        t = ctypes.c_uint()
        return float(t.value) if self.lib.nvmlDeviceGetTemperature(h, 0, ctypes.byref(t)) == 0 else None

    def fan_pct(self, h, fan):
        s = ctypes.c_uint()
        return s.value if self.lib.nvmlDeviceGetFanSpeed_v2(h, fan, ctypes.byref(s)) == 0 else None

    def fan_rpm(self, h, fan):
        class Info(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint), ("fan", ctypes.c_uint), ("speed", ctypes.c_uint)]
        info = Info(ctypes.sizeof(Info) | (1 << 24), fan, 0)
        try:
            return info.speed if self.lib.nvmlDeviceGetFanSpeedRPM(h, ctypes.byref(info)) == 0 else None
        except AttributeError:
            return None

    def power_w(self, h):
        mw = ctypes.c_uint()
        return mw.value / 1000 if self.lib.nvmlDeviceGetPowerUsage(h, ctypes.byref(mw)) == 0 else None

    def set_fan(self, h, fan, pct):
        return self.lib.nvmlDeviceSetFanSpeed_v2(h, fan, int(pct))

    def set_default(self, h, fan):
        return self.lib.nvmlDeviceSetDefaultFanSpeed_v2(h, fan)


# ------------------------------------------------------------- controls ----
class Control:
    """Something whose speed we can set (0-100 %)."""
    kind = "base"

    def __init__(self, cid, label, fan_guess=None, minmax=(0, 100)):
        self.id, self.label, self.fan_guess, self.minmax = cid, label, fan_guess, minmax
        self.owned = False
        self.percent = None   # last value we applied
        self.last_write = 0.0
        self.error = None

    def read_percent(self):
        return None

    def apply(self, pct, dry):
        raise NotImplementedError

    def release(self, dry):
        raise NotImplementedError


class HwmonControl(Control):
    kind = "hwmon"

    def __init__(self, p, saved_auto):
        super().__init__(p["id"], p["label"], p["fan_guess"])
        if p.get("amd"):
            self.kind = "amdgpu"   # RX 400-6000: plain pwm1 + pwm1_enable (2 = automatic)
        self.path, self.enable = p["path"], p["enable"]
        cur = rd_int(self.enable) if self.enable else None
        # Remember the firmware's automatic mode so we can give control back.
        if cur not in (None, 0, 1):
            self.auto_enable = cur
        else:
            self.auto_enable = saved_auto if saved_auto is not None else 2

    def read_percent(self):
        v = rd_int(self.path)
        return None if v is None else round(v * 100 / 255)

    def mode_now(self):
        return rd_int(self.enable) if self.enable else None

    def apply(self, pct, dry):
        raw = max(0, min(255, round(pct * 255 / 100)))
        now = time.time()
        if dry:
            self.percent = pct
            return
        if not self.owned or self.mode_now() != 1:
            if self.enable:
                wr(self.enable, 1)
            self.owned = True
        if self.percent != pct or now - self.last_write > 10:
            wr(self.path, raw)
            self.last_write = now
        self.percent = pct

    def release(self, dry):
        if self.owned and not dry and self.enable:
            try:
                wr(self.enable, self.auto_enable)
            except OSError as e:
                self.error = str(e)
        self.owned = False
        self.percent = None


class AmdOdControl(Control):
    """AMD RX 7000 (RDNA3) and newer.

    These cards ignore manual pwm1; the fan follows a 5-point curve on the card
    (gpu_od/fan_ctrl/fan_curve, needs the amdgpu overdrive feature bit). We write a
    flat curve at the target speed, so the card holds that speed at any temperature,
    and reset it to the driver default ("r") when handing control back.
    """
    kind = "amdgpu"
    MIN_STEP, REFRESH = 2, 30   # rewrite only on >=2 % change (each commit uploads a table to the SMU)

    def __init__(self, p):
        super().__init__(p["id"], p["label"], p["fan_guess"])
        self.od, self.pwm = p["od"], p["path"]
        self.points, self.trange, self.prange = parse_od_fan_curve(rd(self.od, "") or "")
        self.minmax = self.prange

    def read_percent(self):
        v = rd_int(self.pwm)
        return None if v is None else round(v * 100 / 255)

    def apply(self, pct, dry):
        pct = max(self.prange[0], min(self.prange[1], round(pct)))
        now = time.time()
        if dry:
            self.percent = pct
            return
        if self.percent is None or not self.owned or abs(pct - self.percent) >= self.MIN_STEP or now - self.last_write > self.REFRESH:
            lo, hi = self.trange
            for i in range(self.points):
                wr(self.od, f"{i} {round(lo + (hi - lo) * i / max(1, self.points - 1))} {pct}")
            wr(self.od, "c")
            self.last_write = now
            self.percent = pct
        self.owned = True

    def release(self, dry):
        if self.owned and not dry:
            try:
                wr(self.od, "r")
                wr(self.od, "c")
            except OSError as e:
                self.error = str(e)
        self.owned = False
        self.percent = None


class NvidiaControl(Control):
    kind = "nvidia"

    def __init__(self, nvml, gpu, fan):
        i, h, name, _, minmax = gpu
        super().__init__(f"nvidia@{i}/fan{fan}", f"{name} Fan {fan + 1}", f"nvidia@{i}/fan{fan}", minmax)
        self.nvml, self.h, self.fan = nvml, h, fan

    def read_percent(self):
        return self.nvml.fan_pct(self.h, self.fan)

    def apply(self, pct, dry):
        pct = max(self.minmax[0], min(self.minmax[1], pct)) if pct > 0 else self.minmax[0]
        if not dry and (self.percent != pct or not self.owned or time.time() - self.last_write > 10):
            rc = self.nvml.set_fan(self.h, self.fan, pct)
            if rc != 0:
                raise OSError(f"NVML error {rc} (needs root)")
            self.last_write = time.time()
        self.owned = True
        self.percent = pct

    def release(self, dry):
        if self.owned and not dry:
            self.nvml.set_default(self.h, self.fan)
        self.owned = False
        self.percent = None


# ---------------------------------------------------------------- curves ---
def interp(points, x):
    pts = sorted(points)
    if not pts:
        return 100.0
    if x <= pts[0][0]:
        return float(pts[0][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 != x0 else float(y1)
    return float(pts[-1][1])


CPU_CHIPS = ("k10temp", "coretemp", "zenpower")

# Profile templates. Modern CPUs (AMD Ryzen 7000/9000, recent Intel) are *designed* to
# boost until they reach their temperature limit (~95-100 °C) under all-core load,
# so more fan doesn't lower the
# temperature much, it buys clock speed. Silent accepts ~95 °C with quiet fans;
# Performance throws airflow at it for the highest sustained clocks.
# GPU: 0 % => hand back to the NVIDIA driver (keeps zero-RPM idle).
PROFILE_TEMPLATES = {
    "silent": {"name": "Silent", "ramp": {"up": 3, "down": 1.5}, "curves": {
        "cpu": ([[40, 20], [60, 28], [75, 38], [85, 48], [95, 62]], 4, 10),
        "gpu": ([[50, 0], [58, 0], [60, 32], [70, 40], [78, 55], [84, 75], [88, 100]], 4, 4),
        "ram": ([[45, 15], [55, 30], [62, 55], [70, 100]], 2, 10)}},
    "balanced": {"name": "Balanced", "ramp": {"up": 5, "down": 2}, "curves": {
        "cpu": ([[40, 25], [60, 32], [75, 48], [88, 68], [95, 85]], 3, 6),
        "gpu": ([[50, 0], [55, 0], [57, 33], [65, 42], [75, 60], [82, 80], [86, 100]], 3, 3),
        "ram": ([[45, 20], [55, 35], [62, 60], [70, 100]], 2, 8)}},
    "performance": {"name": "Performance", "ramp": {"up": 12, "down": 3}, "curves": {
        "cpu": ([[40, 30], [55, 40], [70, 60], [80, 80], [88, 100]], 2, 3),
        "gpu": ([[35, 35], [50, 45], [62, 65], [70, 85], [76, 100]], 2, 2),
        "ram": ([[40, 30], [50, 45], [58, 70], [65, 100]], 2, 5)}},
}

DEFAULT_CONFIG = {
    "interval": 1.0,
    "panic": {"cpu": 100, "gpu": 90},   # CPUs boost to ~95 °C by design; NVIDIA max operating ≈ 90
    "names": {},
    "hidden": [],
    "pairs": {},
    "auto_enable": {},
    "controls": {},
    "curves": {},
}


class Engine:
    def __init__(self, cfg_path, dry):
        self.cfg_path, self.dry = cfg_path, dry
        self.lock = threading.RLock()
        self.cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        if os.path.exists(cfg_path):
            with open(cfg_path) as f:
                self.cfg.update(json.load(f))
        self.nvml = NVML()
        self.temps, self.fans, pwms, self.amd_power = discover_hwmon()
        self.controls = {}
        for p in pwms:
            if p.get("od"):
                c = AmdOdControl(p)
            else:
                c = HwmonControl(p, self.cfg["auto_enable"].get(p["id"]))
                self.cfg["auto_enable"][c.id] = c.auto_enable
            self.controls[c.id] = c
        for gpu in self.nvml.gpus:
            i, h, name, nf, _ = gpu
            self.temps.append({"id": f"nvidia@{i}/temp", "chip": "nvidia", "label": name, "gpu": h, "gpu_primary": True})
            for fan in range(nf):
                self.fans.append({"id": f"nvidia@{i}/fan{fan}", "chip": "nvidia",
                                  "label": f"{name} Fan {fan + 1}", "gpu": h, "fan": fan})
                c = NvidiaControl(self.nvml, gpu, fan)
                self.controls[c.id] = c
        # GPU temperature sensors (NVIDIA core, AMD edge): GPU curve, panic limit, UI.
        # Same order as the power keys (gpu0 = first NVIDIA card, then AMD cards).
        self.gpu_temps = [t["id"] for t in self.temps if t.get("gpu_primary") and t["chip"] == "nvidia"] + \
                         [t["id"] for t in self.temps if t.get("gpu_primary") and t["chip"] != "nvidia"]
        self.cpu_temp = next((t["id"] for t in self.temps if t["chip"] == "k10temp" and t["label"] == "Tctl"), None) \
            or next((t["id"] for t in self.temps if t["chip"] in CPU_CHIPS), None)
        self.temp_vals, self.fan_vals = {}, {}
        self.history = {}          # sensor id -> deque of recent values (smoothing)
        self.curve_state = {}      # curve id -> {"in": temp used, "out": pct}
        self.panic = False
        self.panic_why = ""
        self.rev, self.writer = 0, ""
        self.power = {}            # name -> watts
        self._rapl = None          # (energy_uj, time)
        self.started = time.time()
        # migrate old single panic threshold
        if "panic_temp" in self.cfg:
            self.cfg.pop("panic_temp")
            self.cfg["panic"] = dict(DEFAULT_CONFIG["panic"])
        if not self.cfg.get("profiles"):
            self.cfg["profiles"] = {k: self.make_profile(k) for k in PROFILE_TEMPLATES}
            if self.cfg.get("curves"):   # keep whatever the user already tuned
                self.cfg["profiles"]["custom"] = {"name": "Custom", "ramp": {"up": 0, "down": 0},
                                                  "curves": self.cfg["curves"]}
                self.cfg["active_profile"] = "custom"
            else:
                self.cfg["active_profile"] = "balanced"
                self.cfg["curves"] = json.loads(json.dumps(self.cfg["profiles"]["balanced"]["curves"]))
        self.save()

    # ---- config ----
    def make_profile(self, key):
        tpl = PROFILE_TEMPLATES[key]
        cpu = self.cpu_temp
        gpu = self.gpu_temps[0] if self.gpu_temps else None
        ram = [t["id"] for t in self.temps if t["chip"] == "spd5118"]
        src = {"cpu": ("CPU", [cpu] if cpu else []), "gpu": ("GPU", [gpu] if gpu else []), "ram": ("RAM", ram)}
        curves = {}
        for cid, (pts, hyst, smooth) in tpl["curves"].items():
            name, sensors = src[cid]
            if sensors:
                curves[cid] = {"name": name, "type": "graph", "sensors": sensors, "func": "max",
                               "points": pts, "hysteresis": hyst, "smoothing": smooth}
        if curves:
            curves["case"] = {"name": "Case (hottest part)", "type": "mix", "curves": list(curves), "func": "max"}
        return {"name": tpl["name"], "ramp": dict(tpl["ramp"]), "curves": curves}

    def switch_profile(self, key, reset=False, writer=""):
        with self.lock:
            profs = self.cfg["profiles"]
            if reset and key in PROFILE_TEMPLATES:
                profs[key] = self.make_profile(key)
            if key not in profs:
                raise ValueError(f"unknown profile {key}")
            self.cfg["active_profile"] = key
            self.cfg["curves"] = json.loads(json.dumps(profs[key]["curves"]))
            self.curve_state.clear()
            self.rev += 1
            self.writer = writer
            self.save()

    def save(self):
        tmp = self.cfg_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.cfg, f, indent=2)
        os.replace(tmp, self.cfg_path)

    def set_config(self, new, writer=""):
        with self.lock:
            for k in ("interval", "panic", "names", "hidden", "pairs", "controls", "curves"):
                if k in new:
                    self.cfg[k] = new[k]
            # edits to curves belong to the active profile
            prof = self.cfg["profiles"].get(self.cfg.get("active_profile"))
            if prof is not None:
                prof["curves"] = json.loads(json.dumps(self.cfg["curves"]))
            self.rev += 1
            self.writer = writer
            for cid in list(self.curve_state):
                if cid not in self.cfg["curves"]:
                    del self.curve_state[cid]
            self.save()

    # ---- sensors ----
    def read_all(self):
        for t in self.temps:
            if "gpu" in t:
                v = self.nvml.temp(t["gpu"])
            else:
                raw = rd_int(t["path"])
                v = None if raw is None else raw / 1000.0
            self.temp_vals[t["id"]] = v
            if v is not None:
                self.history.setdefault(t["id"], deque(maxlen=60)).append(v)
        for f in self.fans:
            if "gpu" in f:
                self.fan_vals[f["id"]] = self.nvml.fan_rpm(f["gpu"], f["fan"])
            else:
                self.fan_vals[f["id"]] = rd_int(f["path"])
        # power draw: CPU package via RAPL energy counter (root only), GPUs via NVML / amdgpu hwmon
        e, now = rd_int("/sys/class/powercap/intel-rapl:0/energy_uj"), time.time()
        if e is not None:
            if self._rapl and e >= self._rapl[0] and now > self._rapl[1]:
                self.power["cpu"] = (e - self._rapl[0]) / 1e6 / (now - self._rapl[1])
            self._rapl = (e, now)
        for i, h, *_ in self.nvml.gpus:
            self.power[f"gpu{i}"] = self.nvml.power_w(h)
        for j, path in enumerate(self.amd_power, start=len(self.nvml.gpus)):
            uw = rd_int(path)
            self.power[f"gpu{j}"] = None if uw is None else uw / 1e6

    def smoothed(self, sid, seconds):
        h = self.history.get(sid)
        if not h:
            return None
        n = max(1, int(round(seconds / max(self.cfg["interval"], 0.1))))
        vals = list(h)[-n:]
        return sum(vals) / len(vals)

    # ---- curves ----
    def eval_curve(self, cid, depth=0):
        c = self.cfg["curves"].get(cid)
        if c is None or depth > 8:
            return None
        st = self.curve_state.setdefault(cid, {})
        if c.get("type") == "mix":
            vals = [self.eval_curve(x, depth + 1) for x in c.get("curves", [])]
            if not vals or any(v is None for v in vals):
                return None
            out = {"max": max, "min": min}.get(c.get("func"), lambda v: sum(v) / len(v))(vals)
            st.update(out=out)
            return out
        if c.get("type") == "flat":
            st.update(out=float(c.get("value", 50)))
            return st["out"]
        vals = [self.smoothed(s, c.get("smoothing", 0)) for s in c.get("sensors", [])]
        if not vals or any(v is None for v in vals):
            st.update(out=None, input=None)
            return None   # sensor missing -> caller goes to 100 %
        t = {"max": max, "min": min}.get(c.get("func"), lambda v: sum(v) / len(v))(vals)
        hyst = float(c.get("hysteresis", 0))
        prev = st.get("input")
        # Rise immediately; only fall once the temperature dropped by `hyst`.
        if prev is None or t >= prev or prev - t >= hyst:
            st["input"] = t
        out = interp(c.get("points", []), st["input"])
        st.update(out=out, live=t)
        return out

    # ---- main loop ----
    def tick(self):
        with self.lock:
            self.read_all()
            # Panic: 3 s average so single Tctl spikes can't trigger it.
            lim = self.cfg.get("panic") or {}
            self.panic, self.panic_why = False, ""
            for t in self.temps:
                kind = "cpu" if t["chip"] in CPU_CHIPS else "gpu" if t["id"] in self.gpu_temps else None
                v = self.smoothed(t["id"], 3) if kind else None
                if v is not None and lim.get(kind) and v >= lim[kind]:
                    self.panic, self.panic_why = True, f"{kind.upper()} {v:.0f}°C ≥ {lim[kind]}°C"
            ramp = (self.cfg["profiles"].get(self.cfg.get("active_profile")) or {}).get("ramp", {})
            dt = max(self.cfg["interval"], 0.1)
            # Evaluate every curve once per tick (also unused ones, for live preview).
            results = {cid: self.eval_curve(cid) for cid in self.cfg["curves"]}
            for cid, ctl in self.controls.items():
                cc = self.cfg["controls"].get(cid, {})
                mode = cc.get("mode", "auto")
                try:
                    if mode == "auto" and not self.panic:
                        ctl.release(self.dry)
                        ctl.error = None
                        continue
                    if self.panic:
                        target = 100.0
                    elif mode == "manual":
                        target = float(cc.get("manual", 50))
                    else:
                        v = results.get(cc.get("curve"))
                        target = 100.0 if v is None else v
                        if ctl.kind in ("nvidia", "amdgpu") and v is not None and v < 1:
                            ctl.release(self.dry)   # GPU driver auto => zero-RPM idle
                            ctl.error = None
                            continue
                        target = target + float(cc.get("offset", 0))
                    lo, hi = float(cc.get("min", 0)), float(cc.get("max", 100))
                    target = max(lo, min(hi, target))
                    if not self.panic and ctl.percent is not None:
                        up = float(cc.get("step_up") or (ramp.get("up", 0) if mode == "curve" else 0))
                        down = float(cc.get("step_down") or (ramp.get("down", 0) if mode == "curve" else 0))
                        if up > 0 and target > ctl.percent:
                            target = min(target, ctl.percent + up * dt)
                        if down > 0 and target < ctl.percent:
                            target = max(target, ctl.percent - down * dt)
                    ctl.apply(round(target, 1), self.dry)
                    ctl.error = None
                except OSError as e:
                    ctl.error = str(e)

    def run(self, stop):
        while not stop.is_set():
            t0 = time.time()
            try:
                self.tick()
            except Exception as e:  # never die silently with fans in manual mode
                print("tick error:", e, file=sys.stderr)
            stop.wait(max(0.05, self.cfg["interval"] - (time.time() - t0)))

    def shutdown(self):
        with self.lock:
            for ctl in self.controls.values():
                try:
                    ctl.release(self.dry)
                except Exception as e:
                    print("restore failed for", ctl.id, e, file=sys.stderr)
            if self.nvml.lib:
                self.nvml.lib.nvmlShutdown()

    # ---- API ----
    def state(self):
        with self.lock:
            return {
                "dry": self.dry, "root": os.geteuid() == 0, "panic": self.panic, "panic_why": self.panic_why,
                "rev": self.rev, "writer": self.writer, "power": self.power,
                "primary": {"cpu": self.cpu_temp, "gpu": self.gpu_temps[0] if self.gpu_temps else None},
                "config": self.cfg,
                "sensors": [{"id": t["id"], "chip": t["chip"], "label": t["label"],
                             "value": self.temp_vals.get(t["id"])} for t in self.temps],
                "fans": [{"id": f["id"], "chip": f["chip"], "label": f["label"],
                          "rpm": self.fan_vals.get(f["id"])} for f in self.fans],
                "controls": [{"id": c.id, "kind": c.kind, "label": c.label, "fan_guess": c.fan_guess,
                              "percent": c.percent if c.percent is not None else c.read_percent(),
                              "owned": c.owned, "error": c.error, "minmax": c.minmax}
                             for c in self.controls.values()],
                "curve_state": self.curve_state,
            }


# ------------------------------------------------------------------ HTTP ---
def make_handler(engine):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _local(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost", "[::1]")

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._local():
                return self._send(403, {"error": "forbidden"})
            if self.path == "/":
                return self._send(200, {"name": "fan-control", "api": ["/api/state", "/api/config", "/api/profile"]})
            if self.path == "/api/state":
                return self._send(200, engine.state())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            # JSON-only + Host check: blocks cross-site form posts / DNS rebinding.
            if not self._local() or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._send(403, {"error": "forbidden"})
            n = int(self.headers.get("Content-Length") or 0)
            writer = (self.headers.get("X-Client") or "")[:64]
            try:
                body = json.loads(self.rfile.read(n))
                if self.path == "/api/config":
                    engine.set_config(body, writer)
                elif self.path == "/api/profile":
                    engine.switch_profile(str(body.get("name")), bool(body.get("reset")), writer)
                else:
                    return self._send(404, {"error": "not found"})
            except (ValueError, TypeError, AttributeError) as e:
                return self._send(400, {"error": str(e)})
            return self._send(200, {"ok": True, "rev": engine.rev})
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--dry-run", action="store_true", help="never write to hardware")
    a = ap.parse_args()
    dry = a.dry_run or (os.geteuid() != 0 and "FANCONTROL_HWMON" not in os.environ)
    if dry and not a.dry_run:
        print("Not root: running read-only (dry run). Use sudo to control fans.", file=sys.stderr)
    engine = Engine(a.config, dry)
    stop = threading.Event()
    loop = threading.Thread(target=engine.run, args=(stop,), daemon=True)
    loop.start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(engine))

    def bye(*_):
        stop.set()
        threading.Thread(target=srv.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    print(f"fan-control API: http://127.0.0.1:{a.port}  ({len(engine.controls)} controls, "
          f"{len(engine.fans)} fans, {len(engine.temps)} sensors)", flush=True)
    try:
        srv.serve_forever()
    finally:
        stop.set()
        loop.join(timeout=3)
        engine.shutdown()
        print("Fans returned to automatic control.", flush=True)


if __name__ == "__main__":
    main()
