#!/usr/bin/env python3
"""fanctl — terminal UI for the fan control daemon (no dependencies).

    fanctl            connect to http://127.0.0.1:8765
    fanctl --port N
Runs as your normal user; the daemon (root) does the hardware writes.
"""
import argparse
import json
import os
import random
import select
import signal
import subprocess
import sys
import termios
import time
import tty
import urllib.request
from collections import deque

# ── palette ──────────────────────────────────────────────────────────────
BG, PANEL, ELEM, BORDER = "#0a0a0a", "#141414", "#1e1e1e", "#2c2c2c"
TEXT, MUTED, DIM = "#eeeeee", "#808080", "#4a4a4a"
PRIMARY, BLUE, PURPLE = "#fab283", "#5c9cf5", "#9d7cd8"
GREEN, YELLOW, RED, CYAN = "#7fd88f", "#f5a742", "#e06c75", "#56b6c2"
AREA = "#1d1712"


def rgb(h):
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def mix(a, b, t):
    a, b = rgb(a), rgb(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def heat(p):  # 0..100 -> blue → peach → red
    p = max(0, min(100, p)) / 100
    return mix(BLUE, PRIMARY, p / .6) if p < .6 else mix(PRIMARY, RED, (p - .6) / .4)


def tcol(v):
    return MUTED if v is None else TEXT if v < 60 else YELLOW if v < 85 else RED


# ── canvas ───────────────────────────────────────────────────────────────
class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.c = [[[" ", TEXT, BG, False] for _ in range(w)] for _ in range(h)]

    def put(self, x, y, s, fg=None, bg=None, bold=False):
        if not 0 <= y < self.h:
            return
        for i, ch in enumerate(s):
            if 0 <= x + i < self.w:
                cell = self.c[y][x + i]
                cell[0] = ch
                if fg: cell[1] = fg
                if bg: cell[2] = bg
                cell[3] = bold

    def fill(self, x, y, w, h, bg):
        for yy in range(max(0, y), min(self.h, y + h)):
            for xx in range(max(0, x), min(self.w, x + w)):
                self.c[yy][xx] = [" ", TEXT, bg, False]

    def tint(self, x, y, bg):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.c[y][x][2] = bg

    def render(self):
        out, last = ["\x1b[?2026h\x1b[H"], None
        for y, row in enumerate(self.c):
            out.append(f"\x1b[{y + 1};1H")
            for ch, fg, bg, b in row:
                k = (fg, bg, b)
                if k != last:
                    out.append("\x1b[0;%s38;2;%d;%d;%d;48;2;%d;%d;%dm" % (("1;" if b else ""), *rgb(fg), *rgb(bg)))
                    last = k
                out.append(ch)
        out.append("\x1b[0m\x1b[?2026l")
        return "".join(out)


LOGO = [("█▀▀ ▄▀█ █▄ █", "█▀▀ ▀█▀ █  "), ("█▀  █▀█ █ ▀█", "█▄▄  █  █▄▄")]
DIGITS = {"0": ["█▀█", "█ █", "█▄█"], "1": ["▄█ ", " █ ", "▄█▄"], "2": ["▀▀█", "█▀▀", "█▄▄"],
          "3": ["▀▀█", " ▀█", "▄▄█"], "4": ["█ █", "▀▀█", "  █"], "5": ["█▀▀", "▀▀█", "▄▄█"],
          "6": ["█▀▀", "█▀█", "█▄█"], "7": ["▀▀█", "  █", "  █"], "8": ["█▀█", "█▀█", "█▄█"],
          "9": ["█▀█", "▀▀█", "▄▄█"], "-": ["   ", "▀▀▀", "   "]}
SPARK = "▁▂▃▄▅▆▇█"
BRAILLE = [[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]]
X0, X1 = 20, 100
GPU_KINDS = ("nvidia", "amdgpu")


def big(cv, x, y, s, fg, bg):
    for ch in s:
        g = DIGITS.get(ch)
        if g:
            for i in range(3):
                cv.put(x, y + i, g[i], fg, bg)
            x += 4


def spark(vals, n):
    vals = [v for v in list(vals)[-n:] if v is not None]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    if hi - lo < 5:
        lo, hi = (lo + hi) / 2 - 2.5, (lo + hi) / 2 + 2.5
    return "".join(SPARK[min(7, int((v - lo) / (hi - lo) * 7.99))] for v in vals)


def interp(points, x):
    pts = sorted(points)
    if not pts:
        return 100.0
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 != x0 else y1
    return pts[-1][1]


def graph(cv, x, y, w, h, points, live=None, sel=None, bg=PANEL):
    """Braille curve plot with axis labels, area tint, points and live marker."""
    pw, ph = w - 5, h - 1
    if pw < 10 or ph < 3:
        return
    for i, p in enumerate((100, 50, 0)):
        cv.put(x, y + round(i * (ph - 1) / 2), f"{p:>3}", DIM, bg)
    for t in range(X0, X1 + 1, 20):
        lx = x + 5 + round((t - X0) / (X1 - X0) * (pw - 1))
        cv.put(min(lx, x + w - 4), y + ph, f"{t}°", DIM, bg)
    DW, DH = pw * 2, ph * 4
    bits = [[0] * pw for _ in range(ph)]
    prev = None
    for dx in range(DW):
        t = X0 + dx / (DW - 1) * (X1 - X0)
        dy = round((1 - interp(points, t) / 100) * (DH - 1))
        for yy in (range(min(prev, dy), max(prev, dy) + 1) if prev is not None else [dy]):
            bits[yy // 4][dx // 2] |= BRAILLE[yy % 4][dx % 2]
        prev = dy
    for cx in range(pw):
        t = X0 + (cx * 2 + 1) / (DW - 1) * (X1 - X0)
        top = (1 - interp(points, t) / 100) * (DH - 1) / 4
        for cy in range(ph):
            if cy > top:
                cv.tint(x + 5 + cx, y + cy, AREA)
            if bits[cy][cx]:
                cv.put(x + 5 + cx, y + cy, chr(0x2800 + bits[cy][cx]), PRIMARY)
    col = lambda t: x + 5 + round((max(X0, min(X1, t)) - X0) / (X1 - X0) * (pw - 1))
    row = lambda p: y + round((1 - p / 100) * (ph - 1))
    if live and live[0] is not None and live[1] is not None:
        lx = col(live[0])
        for cy in range(ph):
            if cv.c[y + cy][lx][0] == " ":
                cv.put(lx, y + cy, "┊", mix(BLUE, BG, .45))
        cv.put(lx, row(live[1]), "◆", BLUE)
    for i, (t, p) in enumerate(sorted(points)):
        if i == sel:
            cv.put(col(t), row(p), "◉", BG, PRIMARY, True)
            lbl = f" {t}° → {p}% "
            cv.put(max(x + 5, min(col(t) - len(lbl) // 2, x + w - len(lbl))), max(y, row(p) - 1), lbl, BG, PRIMARY, True)
        else:
            cv.put(col(t), row(p), "●", PRIMARY)


# ── app ──────────────────────────────────────────────────────────────────
class App:
    VIEWS = ("controls", "curves", "sensors")

    def __init__(self, port):
        self.api = f"http://127.0.0.1:{port}"
        self.client = "tui-" + "%08x" % random.getrandbits(32)
        self.S, self.cfg, self.last_rev, self.err = None, None, -1, None
        self.view, self.sel = "controls", {"controls": 0, "curves": 0}
        self.edit, self.pt = False, 0
        self.palette, self.pq, self.psel = False, "", 0
        self.toast, self.toast_t = "", 0
        self.save_at, self.next_poll = 0, 0
        self.hist = {}
        self.running = True

    # ---- http ----
    def req(self, path, body=None, client=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.api + path, data=data, headers={
            "Content-Type": "application/json", "X-Client": client or self.client})
        with urllib.request.urlopen(r, timeout=2) as f:
            return json.load(f)

    def poll(self):
        try:
            self.S, self.err = self.req("/api/state"), None
        except Exception as e:
            self.err = str(getattr(e, "reason", e))
            return
        S = self.S
        if self.cfg is None or (S["rev"] != self.last_rev and S["writer"] != self.client and not self.edit
                                and not self.save_at):
            self.cfg = S["config"]
        self.last_rev = S["rev"]
        for s in S["sensors"]:
            self.hist.setdefault(s["id"], deque(maxlen=60)).append(s["value"])
        for f in S["fans"]:
            self.hist.setdefault(f["id"], deque(maxlen=60)).append(f["rpm"])

    def save(self):
        self.save_at = time.time() + .3

    def flush(self):
        if self.save_at:
            self.save_at = 0
            try:
                self.req("/api/config", self.cfg)
                self.note("applied")
            except Exception as e:
                self.note(f"save failed: {e}")

    def note(self, s):
        self.toast, self.toast_t = s, time.time() + 1.8

    # ---- model helpers ----
    def nm(self, id_, fb):
        return self.cfg["names"].get(id_) or fb

    def visible(self, items):
        return [i for i in items if i["id"] not in self.cfg["hidden"]]

    def ctl_cfg(self, c):
        cc = self.cfg["controls"].setdefault(c["id"], {"mode": "auto", "manual": 50, "min": 0, "max": 100})
        cc.setdefault("manual", 50)
        return cc

    def default_curve(self, c):
        cur = self.cfg["curves"]
        want = "gpu" if c["kind"] in GPU_KINDS else "case"
        return want if want in cur else next(iter(cur), "")

    def sensor(self, sid):
        return next((s for s in self.S["sensors"] if s["id"] == sid), None)

    def fan(self, fid):
        return next((f for f in self.S["fans"] if f["id"] == fid), None)

    # ---- commands ----
    def commands(self):
        cmds = [(f"Profile: {p['name']}", lambda k=k: self.set_profile(k)) for k, p in self.cfg["profiles"].items()]
        cmds += [("Reset active profile to defaults", lambda: self.set_profile(self.cfg["active_profile"], True))]
        cmds += [(f"View: {v.title()}", lambda v=v: self.go(v)) for v in self.VIEWS]
        if self.view == "controls" and self.cur_ctl():
            cmds += [(f"Selected fan → {m}", lambda m=m: self.set_mode(m)) for m in ("auto", "manual", "curve")]
        cmds += [("All fans → Auto (firmware / driver)", self.all_auto),
                 ("All fans → Curve (smart defaults)", self.all_curve),
                 ("Open web UI in browser", lambda: subprocess.Popen(["xdg-open", self.api], stdout=subprocess.DEVNULL,
                                                                      stderr=subprocess.DEVNULL)),
                 ("Quit", self.quit)]
        q = self.pq.lower()
        return [c for c in cmds if all(w in c[0].lower() for w in q.split())]

    def set_profile(self, key, reset=False):
        self.flush()
        try:
            self.req("/api/profile", {"name": key, "reset": reset}, client="tui-switch")
            self.note(f"profile → {self.cfg['profiles'][key]['name']}" + (" (reset)" if reset else ""))
            self.last_rev = -1
            self.cfg = None
            self.poll()
        except Exception as e:
            self.note(f"switch failed: {e}")

    def go(self, v):
        self.view, self.edit = v, False

    def quit(self):
        self.running = False

    def set_mode(self, m, c=None):
        c = c or self.cur_ctl()
        cc = self.ctl_cfg(c)
        cc["mode"] = m
        if m == "curve" and cc.get("curve") not in self.cfg["curves"]:
            cc["curve"] = self.default_curve(c)
        self.save()

    def all_auto(self):
        for c in self.S["controls"]:
            self.ctl_cfg(c)["mode"] = "auto"
        self.save()

    def all_curve(self):
        for c in self.S["controls"]:
            self.set_mode("curve", c)

    def cur_ctl(self):
        items = self.visible(self.S["controls"])
        return items[min(self.sel["controls"], len(items) - 1)] if items else None

    def cur_curve(self):
        ks = list(self.cfg["curves"])
        return ks[min(self.sel["curves"], len(ks) - 1)] if ks else None

    # ---- keys ----
    def key(self, k):
        if self.palette:
            cmds = self.commands()
            if k == "esc":
                self.palette = False
            elif k == "up":
                self.psel = max(0, self.psel - 1)
            elif k == "down":
                self.psel = min(len(cmds) - 1, self.psel + 1)
            elif k == "enter":
                self.palette = False
                if cmds:
                    cmds[min(self.psel, len(cmds) - 1)][1]()
            elif k == "bs":
                self.pq, self.psel = self.pq[:-1], 0
            elif len(k) == 1 and k.isprintable():
                self.pq, self.psel = self.pq + k, 0
            return
        if k in ("ctrl+p", ":"):
            self.palette, self.pq, self.psel = True, "", 0
            return
        if k in ("q", "ctrl+c") and not self.edit:
            return self.quit()
        if k in ("tab", "btab") and not self.edit:
            i = self.VIEWS.index(self.view) + (1 if k == "tab" else -1)
            return self.go(self.VIEWS[i % 3])
        if k in ("1", "2", "3") and not self.edit:
            return self.go(self.VIEWS[int(k) - 1])
        if k == "p" and not self.edit:
            ks = list(self.cfg["profiles"])
            cur = ks.index(self.cfg["active_profile"]) if self.cfg["active_profile"] in ks else -1
            return self.set_profile(ks[(cur + 1) % len(ks)])
        getattr(self, f"key_{self.view}")(k)

    def key_controls(self, k):
        items = self.visible(self.S["controls"])
        if not items:
            return
        if k in ("up", "k"):
            self.sel["controls"] = max(0, self.sel["controls"] - 1)
        elif k in ("down", "j"):
            self.sel["controls"] = min(len(items) - 1, self.sel["controls"] + 1)
        c = self.cur_ctl()
        cc = self.ctl_cfg(c)
        if k == "m":
            modes = ["auto", "manual", "curve"]
            self.set_mode(modes[(modes.index(cc.get("mode", "auto")) + 1) % 3])
        elif k == "a":
            self.set_mode("auto")
        elif cc["mode"] == "manual" and k in ("left", "right", "sleft", "sright", "h", "l"):
            d = {"left": -1, "right": 1, "h": -1, "l": 1, "sleft": -10, "sright": 10}[k]
            cc["manual"] = max(0, min(100, round(cc["manual"] + d)))
            self.save()
        elif cc["mode"] == "curve" and k in ("[", "]", "left", "right"):
            ks = list(self.cfg["curves"])
            if ks:
                i = ks.index(cc["curve"]) if cc.get("curve") in ks else 0
                cc["curve"] = ks[(i + (1 if k in ("]", "right") else -1)) % len(ks)]
                self.save()
        elif k == "f":
            fans = [f["id"] for f in self.S["fans"]]
            cur = self.cfg["pairs"].get(c["id"], c["fan_guess"])
            self.cfg["pairs"][c["id"]] = fans[(fans.index(cur) + 1) % len(fans)] if cur in fans and fans else (fans[0] if fans else "")
            self.save()

    def key_curves(self, k):
        cid = self.cur_curve()
        if cid is None:
            return
        c = self.cfg["curves"][cid]
        if not self.edit:
            if k in ("up", "k"):
                self.sel["curves"] = max(0, self.sel["curves"] - 1)
            elif k in ("down", "j"):
                self.sel["curves"] = min(len(self.cfg["curves"]) - 1, self.sel["curves"] + 1)
            elif k in ("e", "enter") and c["type"] == "graph":
                self.edit, self.pt = True, 0
                c["points"].sort()
            elif k in ("h", "H") and c["type"] == "graph":
                c["hysteresis"] = max(0, c.get("hysteresis", 0) + (.5 if k == "H" else -.5))
                self.save()
            elif k in ("s", "S") and c["type"] == "graph":
                c["smoothing"] = max(0, c.get("smoothing", 0) + (1 if k == "S" else -1))
                self.save()
            elif k == "c" and c["type"] in ("graph", "mix"):
                f = ["max", "avg", "min"]
                c["func"] = f[(f.index(c.get("func", "max")) + 1) % 3] if c.get("func") in f else "max"
                self.save()
            elif c["type"] == "flat" and k in ("left", "right", "sleft", "sright"):
                d = {"left": -1, "right": 1, "sleft": -10, "sright": 10}[k]
                c["value"] = max(0, min(100, c.get("value", 50) + d))
                self.save()
            return
        pts = c["points"]
        if k in ("esc", "enter", "e"):
            self.edit = False
            return self.flush_now()
        if k in ("tab", "btab"):
            self.pt = (self.pt + (1 if k == "tab" else -1)) % len(pts)
        elif k == "a":
            t, p = pts[self.pt]
            nt = t + 5 if self.pt == len(pts) - 1 else (t + pts[self.pt + 1][0]) // 2
            if nt <= X1 and all(q[0] != nt for q in pts):
                pts.append([nt, round(interp(pts, nt))])
                pts.sort()
                self.pt = [q[0] for q in pts].index(nt)
        elif k in ("x", "bs") and len(pts) > 2:
            pts.pop(self.pt)
            self.pt = min(self.pt, len(pts) - 1)
        else:
            dt = {"left": -1, "right": 1, "sleft": -5, "sright": 5}.get(k, 0)
            dp = {"up": 1, "down": -1, "sup": 5, "sdown": -5}.get(k, 0)
            t, p = pts[self.pt]
            lo = pts[self.pt - 1][0] + 1 if self.pt > 0 else X0
            hi = pts[self.pt + 1][0] - 1 if self.pt < len(pts) - 1 else X1
            pts[self.pt] = [max(lo, min(hi, t + dt)), max(0, min(100, p + dp))]
        self.save()

    def flush_now(self):
        self.save_at = time.time()

    def key_sensors(self, k):
        pass

    # ---- drawing ----
    def draw(self, W, H):
        cv = Canvas(W, H)
        if W < 80 or H < 24:
            cv.put(2, 1, f"fanctl needs at least 80×24 (now {W}×{H})", YELLOW)
            return cv
        # header
        for i, (a, b) in enumerate(LOGO):
            cv.put(2, 1 + i, a, MUTED, bold=True)
            cv.put(2 + len(a) + 1, 1 + i, b, TEXT, bold=True)
        if not self.S or not self.cfg:
            cv.put(2, 4, f"connecting to {self.api} …", MUTED)
            if self.err:
                cv.put(2, 5, f"┃ {self.err}", RED)
                cv.put(2, 6, "┃ is the daemon running?  sudo systemctl start fan-control-ui", MUTED)
            return cv
        S, cfg = self.S, self.cfg
        x = W - 2
        for k, p in reversed(list(cfg["profiles"].items())):
            lbl = f" {p['name'].lower()} "
            x -= len(lbl)
            on = k == cfg["active_profile"]
            cv.put(x, 1, lbl, BG if on else MUTED, PRIMARY if on else ELEM, on)
            x -= 1
        cv.put(x - 8, 1, "profile", DIM)
        tabs_x = 30
        for i, v in enumerate(self.VIEWS):
            on = v == self.view
            cv.put(tabs_x, 2, v, TEXT if on else MUTED, bold=on)
            if on:
                cv.put(tabs_x, 3, "━" * len(v), PRIMARY)
            tabs_x += len(v) + 3
        if S["panic"]:
            st, sc = f"▲ PANIC {S.get('panic_why', '')}", RED
        elif self.err:
            st, sc = "◌ disconnected", RED
        elif S["dry"]:
            st, sc = "◌ read-only", YELLOW
        else:
            st, sc = "● controlling", GREEN
        cv.put(W - 2 - len(st), 2, st, sc, bold=S["panic"])
        top, bottom = 5, H - 4
        getattr(self, f"draw_{self.view}")(cv, 2, top, W - 4, bottom - top)
        self.draw_strip(cv, W, H - 3)
        self.draw_status(cv, W, H - 1)
        if self.palette:
            self.draw_palette(cv, W, H)
        if self.toast and time.time() < self.toast_t:
            t = f" {self.toast} "
            cv.put(W - 2 - len(t), H - 3, t, BG, GREEN if "fail" not in t else RED, True)
        return cv

    def item(self, cv, x, y, w, sel, l1, r1, l2, r2, rcol=TEXT):
        bg = PANEL if sel else BG
        cv.fill(x, y, w, 2, bg)
        for i in (0, 1):
            cv.put(x, y + i, "┃", PRIMARY if sel else BORDER, bg)
        cv.put(x + 2, y, l1[:w - len(r1) - 4], TEXT, bg, sel)
        cv.put(x + w - len(r1) - 1, y, r1, rcol, bg, True)
        cv.put(x + 2, y + 1, l2[:w - len(r2) - 4], MUTED, bg)
        cv.put(x + w - len(r2) - 1, y + 1, r2, MUTED, bg)

    def draw_controls(self, cv, x, y, w, h):
        S, cfg = self.S, self.cfg
        items = self.visible(S["controls"])
        sw = 36
        cv.put(x, y, "CONTROLS", DIM, bold=True)
        if not items:
            cv.put(x, y + 2, "┃ no controllable fans found", YELLOW)
            return
        self.sel["controls"] = min(self.sel["controls"], len(items) - 1)
        per = 3
        first = max(0, self.sel["controls"] - (h - 2) // per + 1)
        for i, c in enumerate(items[first:first + (h - 2) // per]):
            idx = first + i
            cc = self.ctl_cfg(c)
            pair = self.fan(cfg["pairs"].get(c["id"], c["fan_guess"]))
            pct = c["percent"]
            mode = cc["mode"] if cc["mode"] != "curve" else "curve · " + cfg["curves"].get(cc.get("curve"), {}).get("name", "?")
            self.item(cv, x, y + 2 + i * per, sw, idx == self.sel["controls"], self.nm(c["id"], c["label"]),
                      "—" if pct is None else f"{round(pct)}%", mode,
                      f"{pair['rpm']} rpm" if pair and pair["rpm"] is not None else "",
                      heat(pct or 0) if cc["mode"] != "auto" else MUTED)
        # detail panel
        c = self.cur_ctl()
        cc = self.ctl_cfg(c)
        px, pw = x + sw + 2, w - sw - 2
        cv.fill(px, y, pw, h, PANEL)
        ix, iw = px + 2, pw - 4
        cv.put(ix, y + 1, self.nm(c["id"], c["label"]), TEXT, PANEL, True)
        cv.put(ix, y + 2, c["id"] + ("  ·  " + c["error"] if c["error"] else ""), RED if c["error"] else DIM, PANEL)
        pct = c["percent"]
        s = "-" if pct is None else str(round(pct))
        big(cv, ix, y + 4, s, heat(pct or 0) if cc["mode"] != "auto" else TEXT, PANEL)
        cv.put(ix + len(s) * 4, y + 6, "%", MUTED, PANEL)
        pair = self.fan(cfg["pairs"].get(c["id"], c["fan_guess"]))
        if pair:
            cv.put(ix + len(s) * 4 + 3, y + 5, f"{pair['rpm'] if pair['rpm'] is not None else '—'} rpm", TEXT, PANEL, True)
            sp = spark(self.hist.get(pair["id"], []), 24)
            cv.put(ix + len(s) * 4 + 3, y + 6, sp, mix(PRIMARY, PANEL, .3), PANEL)
        # mode tabs
        tx = ix + iw - 26
        for m in ("auto", "manual", "curve"):
            on = cc["mode"] == m
            cv.put(tx, y + 4, f" {m} ", BG if on else MUTED, (PRIMARY if m == "curve" else BLUE if m == "manual" else MUTED) if on else ELEM, on)
            tx += len(m) + 3
        # gauge
        filled = round((pct or 0) / 100 * iw)
        for i in range(iw):
            cv.put(ix + i, y + 8, "━", heat(i / iw * 100) if i < filled else BORDER, PANEL)
        yy = y + 10
        if cc["mode"] == "auto":
            cv.put(ix, yy, "┃ " + ("GPU driver" if c["kind"] in GPU_KINDS else "BIOS / firmware") + " controls this fan.", MUTED, PANEL)
            cv.put(ix, yy + 1, "┃ press m to take over", DIM, PANEL)
        elif cc["mode"] == "manual":
            cv.put(ix, yy, f"┃ fixed at {cc['manual']}%", TEXT, PANEL)
            cv.put(ix, yy + 1, "┃ ←/→ ±1   shift+←/→ ±10", DIM, PANEL)
        else:
            cur = cfg["curves"].get(cc.get("curve"))
            st = S["curve_state"].get(cc.get("curve"), {})
            cv.put(ix, yy, "┃ curve  ", MUTED, PANEL)
            cv.put(ix + 9, yy, f"‹ {cur['name'] if cur else '—'} ›", PRIMARY, PANEL, True)
            if st.get("live") is not None:
                cv.put(ix + 15 + len(cur["name"] if cur else "—"), yy, f"{st['live']:.1f}°C → {st.get('out', 0):.0f}%", MUTED, PANEL)
            if cur and cur["type"] == "graph" and h - (yy - y) > 8:
                graph(cv, ix, yy + 2, iw, h - (yy - y) - 4, cur["points"], (st.get("input"), st.get("out")))
            elif cur and cur["type"] == "mix":
                parts = [f"{cfg['curves'][k]['name']} {S['curve_state'].get(k, {}).get('out', 0) or 0:.0f}%"
                         for k in cur.get("curves", []) if k in cfg["curves"]]
                cv.put(ix, yy + 2, f"┃ {cur.get('func', 'max')} of: " + "   ".join(parts), MUTED, PANEL)
        lim = f"min {cc.get('min', 0)}  max {cc.get('max', 100)}  offset {cc.get('offset', 0)}"
        if c["kind"] in GPU_KINDS:
            lim += f"  · driver min {c['minmax'][0]}% · 0% = zero-rpm"
        cv.put(ix, y + h - 2, lim, DIM, PANEL)
        pl = f"f pair fan: {self.nm(pair['id'], pair['label']) if pair else 'none'}"
        cv.put(ix + iw - len(pl), y + h - 2, pl, DIM, PANEL)

    def draw_curves(self, cv, x, y, w, h):
        S, cfg = self.S, self.cfg
        ks = list(cfg["curves"])
        sw = 36
        cv.put(x, y, "CURVES", DIM, bold=True)
        prof = cfg["profiles"].get(cfg["active_profile"], {})
        cv.put(x + 8, y, f"· {prof.get('name', '')} profile", DIM)
        if not ks:
            cv.put(x, y + 2, "┃ no curves", YELLOW)
            return
        self.sel["curves"] = min(self.sel["curves"], len(ks) - 1)
        for i, k in enumerate(ks[:(h - 2) // 3]):
            c, st = cfg["curves"][k], S["curve_state"].get(k, {})
            out = st.get("out")
            src = f"{st['live']:.1f}°C" if st.get("live") is not None else c["type"]
            users = sum(1 for v in cfg["controls"].values() if v.get("mode") == "curve" and v.get("curve") == k)
            self.item(cv, x, y + 2 + i * 3, sw, i == self.sel["curves"], c["name"],
                      "—" if out is None else f"{out:.0f}%", src, f"{users} fan{'s' if users != 1 else ''}",
                      heat(out or 0))
        k = self.cur_curve()
        c, st = cfg["curves"][k], S["curve_state"].get(k, {})
        px, pw = x + sw + 2, w - sw - 2
        cv.fill(px, y, pw, h, PANEL)
        ix, iw = px + 2, pw - 4
        cv.put(ix, y + 1, c["name"], TEXT, PANEL, True)
        cv.put(ix + len(c["name"]) + 2, y + 1, f" {c['type']} ", BG, PURPLE, True)
        if self.edit:
            cv.put(ix + iw - 9, y + 1, " EDITING ", BG, PRIMARY, True)
        if c["type"] == "graph":
            names = ", ".join(self.nm(s, (self.sensor(s) or {}).get("label", s)) for s in c.get("sensors", []))
            cv.put(ix, y + 2, f"{c.get('func', 'max')}({names})"[:iw], MUTED, PANEL)
            graph(cv, ix, y + 4, iw, h - 9, c["points"], (st.get("input"), st.get("out")),
                  self.pt if self.edit else None)
            info = [("hysteresis", f"{c.get('hysteresis', 0)}°C", "h/H"), ("smoothing", f"{c.get('smoothing', 0)}s", "s/S"),
                    ("combine", c.get("func", "max"), "c")]
            xx = ix
            for lbl, val, key in info:
                cv.put(xx, y + h - 3, lbl + " ", MUTED, PANEL)
                cv.put(xx + len(lbl) + 1, y + h - 3, val, TEXT, PANEL, True)
                cv.put(xx + len(lbl) + 2 + len(val), y + h - 3, key, DIM, PANEL)
                xx += len(lbl) + len(val) + len(key) + 6
            if st.get("live") is not None and st.get("input") is not None and abs(st["live"] - st["input"]) > .05:
                cv.put(ix, y + h - 2, f"holding at {st['input']:.1f}°C (hysteresis) · live {st['live']:.1f}°C", YELLOW, PANEL)
        elif c["type"] == "mix":
            cv.put(ix, y + 3, f"┃ {c.get('func', 'max')} of", MUTED, PANEL)
            for i, sub in enumerate(c.get("curves", [])):
                if sub in cfg["curves"]:
                    o = S["curve_state"].get(sub, {}).get("out")
                    cv.put(ix, y + 4 + i, f"┃   {cfg['curves'][sub]['name']:<20} {'—' if o is None else f'{o:.0f}%'}", TEXT, PANEL)
            cv.put(ix, y + h - 3, "c  cycle max / avg / min", DIM, PANEL)
        else:
            big(cv, ix, y + 3, str(c.get("value", 50)), PRIMARY, PANEL)
            cv.put(ix, y + h - 3, "←/→ adjust", DIM, PANEL)

    def draw_sensors(self, cv, x, y, w, h):
        S = self.S
        cv.put(x, y, "TEMPERATURES", DIM, bold=True)
        cw, ch = 30, 4
        cols = max(1, (w + 2) // (cw + 2))
        temps = self.visible(S["sensors"])
        for i, s in enumerate(temps):
            cx, cy = x + (i % cols) * (cw + 2), y + 2 + (i // cols) * ch
            if cy + 3 > y + h - 6:
                break
            cv.fill(cx, cy, cw, 3, PANEL)
            v = s["value"]
            cv.put(cx, cy, "┃", tcol(v) if v is not None else BORDER, PANEL)
            cv.put(cx, cy + 1, "┃", tcol(v) if v is not None else BORDER, PANEL)
            cv.put(cx, cy + 2, "┃", tcol(v) if v is not None else BORDER, PANEL)
            cv.put(cx + 2, cy, self.nm(s["id"], f"{s['chip']} · {s['label']}")[:cw - 3], MUTED, PANEL)
            cv.put(cx + 2, cy + 1, "—" if v is None else f"{v:.1f}°C", tcol(v), PANEL, True)
            cv.put(cx + 2, cy + 2, spark(self.hist.get(s["id"], []), cw - 4), mix(tcol(v), PANEL, .35), PANEL)
        fy = y + h - 4
        cv.put(x, fy, "FANS", DIM, bold=True)
        xx = x
        for f in self.visible(S["fans"]):
            lbl = f"{self.nm(f['id'], f['label'])} "
            val = f"{f['rpm'] if f['rpm'] is not None else '—'} rpm"
            if xx + len(lbl) + len(val) > x + w:
                break
            cv.put(xx, fy + 1, lbl, MUTED)
            cv.put(xx + len(lbl), fy + 1, val, TEXT, bold=True)
            xx += len(lbl) + len(val) + 4

    def draw_strip(self, cv, W, y):
        S = self.S
        by = lambda pred: [s for s in S["sensors"] if pred(s) and s["value"] is not None]
        groups = [("CPU", by(lambda s: s["chip"] in ("k10temp", "coretemp", "zenpower") and s["label"] in ("Tctl", "Package id 0"))
                   or by(lambda s: s["chip"] in ("k10temp", "coretemp", "zenpower"))),
                  ("GPU", by(lambda s: s["id"] == (S.get("primary") or {}).get("gpu")) or by(lambda s: s["chip"] == "nvidia")), ("RAM", by(lambda s: s["chip"] == "spd5118")),
                  ("NVMe", by(lambda s: s["chip"] == "nvme" and s["label"] == "Composite"))]
        x = 2
        for name, ss in groups:
            if not ss:
                continue
            s = max(ss, key=lambda s: s["value"])
            cv.put(x, y, name, MUTED)
            val = f"{s['value']:.0f}°"
            cv.put(x + len(name) + 1, y, val, tcol(s["value"]), bold=True)
            sp = spark(self.hist.get(s["id"], []), 8)
            cv.put(x + len(name) + len(val) + 2, y, sp, mix(tcol(s["value"]), BG, .4))
            x += len(name) + len(val) + len(sp) + 5
        pw = S.get("power", {})
        for k, lbl in (("cpu", "CPU"), ("gpu0", "GPU")):
            if pw.get(k) is not None:
                v = f"{pw[k]:.0f}W"
                cv.put(x, y, lbl, MUTED)
                cv.put(x + len(lbl) + 1, y, v, CYAN, bold=True)
                x += len(lbl) + len(v) + 4

    def draw_status(self, cv, W, y):
        cv.fill(0, y, W, 1, PANEL)
        if self.palette:
            keys = [("↑↓", "select"), ("enter", "run"), ("esc", "close")]
        elif self.edit:
            keys = [("tab", "next point"), ("←→", "temp"), ("↑↓", "speed"), ("shift", "×5"), ("a", "add"),
                    ("x", "delete"), ("esc", "done")]
        elif self.view == "controls":
            keys = [("ctrl+p", "commands"), ("tab", "view"), ("↑↓", "select"), ("m", "mode"), ("←→", "adjust"),
                    ("p", "profile"), ("q", "quit")]
        elif self.view == "curves":
            keys = [("ctrl+p", "commands"), ("tab", "view"), ("↑↓", "select"), ("e", "edit points"),
                    ("p", "profile"), ("q", "quit")]
        else:
            keys = [("ctrl+p", "commands"), ("tab", "view"), ("p", "profile"), ("q", "quit")]
        x = 2
        for k, d in keys:
            cv.put(x, y, k, TEXT, PANEL, True)
            cv.put(x + len(k) + 1, y, d, MUTED, PANEL)
            x += len(k) + len(d) + 3
        tag = "fanctl"
        cv.put(W - len(tag) - 2, y, tag, DIM, PANEL)

    def draw_palette(self, cv, W, H):
        cmds = self.commands()
        pw = min(64, W - 8)
        ph = min(len(cmds), 12) + 5
        px, py = (W - pw) // 2, max(2, (H - ph) // 3)
        cv.fill(px, py, pw, ph, ELEM)
        cv.put(px + 2, py + 1, "Commands", TEXT, ELEM, True)
        cv.put(px + pw - 5, py + 1, "esc", MUTED, ELEM)
        cv.put(px + 2, py + 2, "› " + self.pq + "▏", PRIMARY if self.pq else MUTED, ELEM)
        if not self.pq:
            cv.put(px + 4, py + 2, "type to search", DIM, ELEM)
            cv.put(px + 2, py + 2, "› ", PRIMARY, ELEM)
        self.psel = min(self.psel, max(0, len(cmds) - 1))
        first = max(0, self.psel - 11)
        for i, (lbl, _) in enumerate(cmds[first:first + 12]):
            on = first + i == self.psel
            cv.fill(px + 1, py + 4 + i, pw - 2, 1, PRIMARY if on else ELEM)
            cv.put(px + 2, py + 4 + i, lbl[:pw - 4], BG if on else TEXT, PRIMARY if on else ELEM, on)
        if not cmds:
            cv.put(px + 2, py + 4, "no matches", MUTED, ELEM)


# ── terminal loop ────────────────────────────────────────────────────────
SEQ = {"\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right", "\x1b[D": "left", "\x1b[Z": "btab",
       "\x1b[1;2A": "sup", "\x1b[1;2B": "sdown", "\x1b[1;2C": "sright", "\x1b[1;2D": "sleft",
       "\x1bOA": "up", "\x1bOB": "down", "\x1bOC": "right", "\x1bOD": "left"}
CTRL = {"\t": "tab", "\r": "enter", "\n": "enter", "\x7f": "bs", "\x08": "bs", "\x10": "ctrl+p", "\x03": "ctrl+c"}


def parse(buf):
    keys, i = [], 0
    while i < len(buf):
        if buf[i] == "\x1b":
            if i + 1 >= len(buf):
                keys.append("esc"); i += 1; continue
            if buf[i + 1] in "[O":
                j = i + 2
                while j < len(buf) and not ("@" <= buf[j] <= "~"):
                    j += 1
                seq = buf[i:j + 1]
                keys.append(SEQ.get(seq, "?"))
                i = j + 1
                continue
            keys.append("esc"); i += 1; continue
        keys.append(CTRL.get(buf[i], buf[i]))
        i += 1
    return keys


def main():
    ap = argparse.ArgumentParser(description="terminal UI for fan control")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if not sys.stdin.isatty():
        sys.exit("fanctl needs an interactive terminal")
    app = App(a.port)
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    out = sys.stdout
    dirty = [True]
    signal.signal(signal.SIGWINCH, lambda *_: dirty.__setitem__(0, True))
    try:
        tty.setraw(fd)
        out.write("\x1b[?1049h\x1b[?25l\x1b[2J")
        out.flush()
        while app.running:
            now = time.time()
            if now >= app.next_poll:
                app.poll()
                app.next_poll = now + 1
                dirty[0] = True
            if app.save_at and now >= app.save_at:
                app.flush()
                dirty[0] = True
            if dirty[0]:
                W, H = os.get_terminal_size()
                out.write(app.draw(W, H).render())
                out.flush()
                dirty[0] = False
            wait = min(app.next_poll, app.save_at or 1e18, app.toast_t if app.toast_t > now else 1e18) - time.time()
            r, _, _ = select.select([fd], [], [], max(0.02, min(wait, 1)))
            if r:
                buf = os.read(fd, 1024).decode(errors="ignore")
                # lone ESC: wait briefly in case an escape sequence is still arriving
                if buf == "\x1b" and select.select([fd], [], [], 0.03)[0]:
                    buf += os.read(fd, 1024).decode(errors="ignore")
                for k in parse(buf):
                    if app.S and app.cfg:
                        app.key(k)
                    elif k in ("q", "ctrl+c", "esc"):
                        app.quit()
                dirty[0] = True
            elif app.toast_t and time.time() >= app.toast_t:
                app.toast_t = 0
                dirty[0] = True
        app.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        out.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        out.flush()


if __name__ == "__main__":
    main()
