"""AMD GPU support against simulated amdgpu hwmon trees.

Covers: RX 400-6000 cards (pwm1), RX 7000+ cards (gpu_od fan_curve), and
integrated Radeon GPUs (same driver name, no fan) which must be ignored.
"""
import json
import os
import pathlib
import tempfile
import unittest

from test_engine import load_daemon

OD_TEXT = """OD_FAN_CURVE:
0: 25C 15%
1: 45C 30%
2: 65C 50%
3: 85C 75%
4: 100C 100%
OD_RANGE:
FAN_CURVE(hotspot temp): 25C 100C
FAN_CURVE(fan speed): 15% 100%
"""


def make_amdgpu(root, n, pci, *, fan=True, od=False, edge=45, junction=60):
    pci_dir = root / "pci" / pci
    pci_dir.mkdir(parents=True)
    h = root / f"hwmon{n}"
    h.mkdir()
    (h / "device").symlink_to(pci_dir)
    (h / "name").write_text("amdgpu")
    (h / "temp1_label").write_text("edge")
    (h / "temp1_input").write_text(str(edge * 1000))
    if fan:
        (h / "temp2_label").write_text("junction")
        (h / "temp2_input").write_text(str(junction * 1000))
        (h / "pwm1").write_text("80")
        (h / "pwm1_enable").write_text("2")
        (h / "fan1_input").write_text("0")
        (h / "power1_average").write_text("150000000")   # 150 W in µW
    if od:
        d = pci_dir / "gpu_od" / "fan_ctrl"
        d.mkdir(parents=True)
        (d / "fan_curve").write_text(OD_TEXT)
    return h


class AmdGpuTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.root = pathlib.Path(self.tmp.name)
        cpu = t / "hwmon0"
        cpu.mkdir()
        (cpu / "name").write_text("k10temp")
        (cpu / "temp1_label").write_text("Tctl")
        (cpu / "temp1_input").write_text("40000")
        self.igpu = make_amdgpu(t, 1, "0000:0c:00.0", fan=False, edge=95)   # iGPU: hot, but no fan
        self.rx6800 = make_amdgpu(t, 2, "0000:03:00.0", edge=45)
        self.rx7900 = make_amdgpu(t, 3, "0000:04:00.0", od=True, edge=50)
        self.fc = load_daemon(str(t))
        self.writes = []
        real_wr = self.fc.wr

        def spy(path, value):           # record writes, still write the file
            self.writes.append((pathlib.Path(path).name, str(value)))
            real_wr(path, value)
        self.fc.wr = spy
        self.eng = self.fc.Engine(str(t / "config.json"), dry=False)
        self.ids = {c.label: c.id for c in self.eng.controls.values()}

    def tearDown(self):
        self.tmp.cleanup()

    def set_mode(self, label, **cc):
        cfg = json.loads(json.dumps(self.eng.cfg))
        cfg["controls"][self.ids[label]] = cc
        self.eng.set_config(cfg)

    def test_detects_cards_and_ignores_igpu(self):
        kinds = {c.label: (c.kind, type(c).__name__) for c in self.eng.controls.values()}
        self.assertEqual(kinds, {"AMD GPU 1 Fan": ("amdgpu", "HwmonControl"),
                                 "AMD GPU 2 Fan": ("amdgpu", "AmdOdControl")})
        self.assertEqual(len(self.eng.gpu_temps), 2)
        self.assertTrue(all("0000:0c" not in t for t in self.eng.gpu_temps), "iGPU must not be a GPU sensor")
        self.assertTrue(self.eng.cfg["curves"]["gpu"]["sensors"][0].endswith("/temp1"))  # edge, not junction
        self.assertEqual(self.eng.state()["primary"]["gpu"], self.eng.gpu_temps[0])

    def test_igpu_heat_does_not_panic_but_card_heat_does(self):
        for _ in range(4):
            self.eng.tick()
        self.assertFalse(self.eng.panic)    # iGPU edge is 95 °C, but it isn't a fan GPU
        (self.rx6800 / "temp2_input").write_text("105000")   # junction runs hot by design
        for _ in range(4):
            self.eng.tick()
        self.assertFalse(self.eng.panic)
        (self.rx6800 / "temp1_input").write_text("95000")    # edge over the 90 °C GPU limit
        for _ in range(4):
            self.eng.tick()
        self.assertTrue(self.eng.panic)

    def test_pwm_card_curve_and_zero_rpm_handoff(self):
        self.set_mode("AMD GPU 1 Fan", mode="curve", curve="gpu")
        self.eng.tick()                                       # 45 °C: GPU curve says 0 %
        self.assertEqual((self.rx6800 / "pwm1_enable").read_text(), "2")   # left to the driver
        (self.rx6800 / "temp1_input").write_text("75000")
        for _ in range(4):
            self.eng.tick()
        self.assertEqual((self.rx6800 / "pwm1_enable").read_text(), "1")
        self.assertGreater(int((self.rx6800 / "pwm1").read_text()), 100)
        (self.rx6800 / "temp1_input").write_text("40000")
        for _ in range(12):
            self.eng.tick()
        self.assertEqual((self.rx6800 / "pwm1_enable").read_text(), "2")   # back to zero-RPM

    def test_od_card_writes_flat_curve_and_resets(self):
        self.set_mode("AMD GPU 2 Fan", mode="manual", manual=60)
        self.eng.tick()
        od = [v for f, v in self.writes if f == "fan_curve"]
        self.assertEqual(od, ["0 25 60", "1 44 60", "2 62 60", "3 81 60", "4 100 60", "c"])
        self.writes.clear()
        self.set_mode("AMD GPU 2 Fan", mode="manual", manual=61)   # < 2 % change: no rewrite
        self.eng.tick()
        self.assertEqual([v for f, v in self.writes if f == "fan_curve"], [])
        self.set_mode("AMD GPU 2 Fan", mode="manual", manual=5)    # clamped to the card's 15 % minimum
        self.eng.tick()
        self.assertIn("4 100 15", [v for f, v in self.writes if f == "fan_curve"])
        self.writes.clear()
        self.set_mode("AMD GPU 2 Fan", mode="auto")
        self.eng.tick()
        self.assertEqual([v for f, v in self.writes if f == "fan_curve"], ["r", "c"])

    def test_power_and_parse(self):
        self.eng.tick()
        self.assertEqual(self.eng.power.get("gpu0"), 150.0)
        self.assertEqual(self.fc.parse_od_fan_curve(OD_TEXT), (5, (25, 100), (15, 100)))
        self.assertEqual(self.fc.parse_od_fan_curve(""), (5, (25, 100), (15, 100)))


if __name__ == "__main__":
    unittest.main()
