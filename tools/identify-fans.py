#!/usr/bin/env python3
"""Work out which fan each motherboard PWM header drives.

For every header it briefly forces 100 % and then 30 % and records which fan
inputs react. With --floor it also steps down to 0 % to find each fan's real
minimum speed. Your previous settings are always restored, even on Ctrl-C.

    python3 tools/identify-fans.py            # ~15 s per header
    python3 tools/identify-fans.py --floor    # + minimum-speed sweep
    python3 tools/identify-fans.py --json     # machine-readable output

Runs as a normal user; it talks to the fan-control daemon API.
"""
import argparse
import copy
import json
import sys
import time
import urllib.request

SETTLE = 7  # seconds for a fan to reach a new speed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--floor", action="store_true", help="also measure each fan's minimum RPM (0-25 %%)")
    ap.add_argument("--json", action="store_true", help="print results as JSON")
    a = ap.parse_args()
    api = f"http://127.0.0.1:{a.port}"

    def get():
        with urllib.request.urlopen(api + "/api/state", timeout=3) as f:
            return json.load(f)

    def post(cfg):
        req = urllib.request.Request(api + "/api/config", json.dumps(cfg).encode(),
                                     {"Content-Type": "application/json", "X-Client": "identify-fans"})
        urllib.request.urlopen(req, timeout=3).read()

    try:
        s = get()
    except OSError as e:
        sys.exit(f"Can't reach the fan-control daemon on {api}: {e}")
    if s["dry"]:
        sys.exit("The daemon is in read-only mode (not root), so it can't change fan speeds.")
    cfg = s["config"]
    orig = copy.deepcopy(cfg["controls"])
    headers = [c for c in s["controls"] if c["kind"] == "hwmon"]
    if not headers:
        sys.exit("No motherboard PWM headers found. Is the Super I/O driver loaded? See README → Troubleshooting.")

    rpm = lambda st: {f["id"]: f["rpm"] for f in st["fans"] if f["chip"] != "nvidia"}
    short = lambda i: i.rsplit("/", 1)[-1]

    def hold(cid, pct, secs=SETTLE):
        cfg["controls"] = copy.deepcopy(orig)
        cfg["controls"][cid] = {"mode": "manual", "manual": pct, "min": 0, "max": 100}
        post(cfg)
        time.sleep(secs)
        return rpm(get())

    results = []
    try:
        for i, c in enumerate(headers, 1):
            if not a.json:
                print(f"[{i}/{len(headers)}] testing {short(c['id'])} …", file=sys.stderr)
            base = rpm(get())
            hi, lo = hold(c["id"], 100), hold(c["id"], 30)
            fans = [fid for fid in hi if hi[fid] and lo[fid] is not None and hi[fid] - (lo[fid] or 0) > max(150, 0.15 * hi[fid])]
            r = {"header": c["id"], "fans": [], "bios_percent": c["percent"]}
            for fid in fans:
                ratio = (lo[fid] or 0) / hi[fid] if hi[fid] else 0
                r["fans"].append({"fan": fid, "rpm_idle": base.get(fid), "rpm_100": hi[fid], "rpm_30": lo[fid],
                                  "pump_like": ratio > 0.5 and hi[fid] > 2200})
            if a.floor and fans:
                r["floor"] = {}
                for pct in (25, 20, 15, 10, 5, 0):
                    st = hold(c["id"], pct, 5)
                    r["floor"][pct] = {fid: st[fid] for fid in fans}
            results.append(r)
            cfg["controls"] = copy.deepcopy(orig)
            post(cfg)
            time.sleep(4)
    finally:
        cfg["controls"] = orig
        post(cfg)

    if a.json:
        print(json.dumps(results, indent=2))
        return
    print()
    for r in results:
        h = short(r["header"])
        if not r["fans"]:
            print(f"{h:<6} → nothing reacts (empty header)")
            continue
        for f in r["fans"]:
            tag = "  ← pump? (barely slows down, high RPM)" if f["pump_like"] else ""
            print(f"{h:<6} → {short(f['fan']):<6} max {f['rpm_100']:>5} rpm · at 30 %: {f['rpm_30']:>5} rpm{tag}")
        if r.get("floor"):
            row = "  ".join(f"{p}%:{'/'.join(str(v) for v in d.values())}" for p, d in r["floor"].items())
            print(f"        floor: {row}")
    print("\nSettings restored. Name the fans and pick curves in the app (or ask Claude).")


if __name__ == "__main__":
    main()
