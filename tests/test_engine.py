"""Engine tests against a simulated hwmon tree (no root, no real hardware).

    python3 -m unittest discover tests
"""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_daemon(hwmon_dir):
    os.environ["FANCONTROL_HWMON"] = hwmon_dir
    spec = importlib.util.spec_from_file_location("fancontrol", ROOT / "daemon" / "fancontrol.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class NoGPU:  # keep tests hermetic even on machines with an NVIDIA card
        lib, gpus = None, []
    mod.NVML = NoGPU
    return mod


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(self.tmp.name)
        cpu, chip, ram = t / "hwmon0", t / "hwmon1", t / "hwmon2"
        for d in (cpu, chip, ram):
            d.mkdir()
        (cpu / "name").write_text("k10temp")
        (cpu / "temp1_label").write_text("Tctl")
        self.cpu_temp = cpu / "temp1_input"
        self.set_cpu(40)
        (chip / "name").write_text("nct6799")
        for n in (1, 2):
            (chip / f"pwm{n}_enable").write_text("5")      # firmware "SmartFan" mode
            (chip / f"pwm{n}").write_text("100")
            (chip / f"fan{n}_input").write_text("900")
        (ram / "name").write_text("spd5118")
        (ram / "temp1_input").write_text("40000")
        self.chip = chip
        self.fc = load_daemon(str(t))
        self.cfg_path = str(t / "config.json")
        self.eng = self.fc.Engine(self.cfg_path, dry=False)
        self.pwm1 = next(c for c in self.eng.controls if c.endswith("pwm1"))

    def tearDown(self):
        self.tmp.cleanup()

    def set_cpu(self, c):
        self.cpu_temp.write_text(str(int(c * 1000)))

    def ticks(self, n=1):
        for _ in range(n):
            self.eng.tick()

    def read(self, f):
        return int((self.chip / f).read_text())

    def use_cpu_curve(self, **extra):
        cfg = json.loads(json.dumps(self.eng.cfg))
        cfg["controls"][self.pwm1] = {"mode": "curve", "curve": "cpu", **extra}
        cfg["curves"]["cpu"].update(smoothing=0, hysteresis=3, points=[[40, 20], [80, 100]])
        self.eng.set_config(cfg)

    def test_profiles_are_created(self):
        self.assertEqual(set(self.eng.cfg["profiles"]), {"silent", "balanced", "performance"})
        self.assertEqual(self.eng.cfg["active_profile"], "balanced")
        self.assertIn("case", self.eng.cfg["curves"])

    def test_auto_leaves_firmware_alone(self):
        self.ticks(3)
        self.assertEqual(self.read("pwm1_enable"), 5)
        self.assertEqual(self.read("pwm1"), 100)

    def test_curve_interpolates(self):
        self.use_cpu_curve()
        self.set_cpu(60)
        self.ticks()
        self.assertEqual(self.read("pwm1_enable"), 1)
        self.assertEqual(self.read("pwm1"), round(60 * 255 / 100))  # halfway: 60 %

    def test_hysteresis_holds_on_small_drops(self):
        self.use_cpu_curve()
        self.set_cpu(70); self.ticks()
        high = self.read("pwm1")
        self.set_cpu(68); self.ticks()          # 2 °C drop < 3 °C hysteresis
        self.assertEqual(self.read("pwm1"), high)
        self.set_cpu(60); self.ticks()          # 10 °C drop: follows the curve
        self.assertLess(self.read("pwm1"), high)

    def test_min_clamp(self):
        self.use_cpu_curve(min=50)
        self.set_cpu(30); self.ticks()
        self.assertEqual(self.read("pwm1"), round(50 * 255 / 100))

    def test_panic_ignores_spikes_but_not_sustained_heat(self):
        self.use_cpu_curve()
        self.set_cpu(50); self.ticks(3)
        self.set_cpu(101); self.ticks(1)        # one spike: 3 s average stays below 100
        self.assertFalse(self.eng.panic)
        self.ticks(3)
        self.assertTrue(self.eng.panic)
        self.assertEqual(self.read("pwm1"), 255)
        self.assertEqual(self.read("pwm2"), 255)  # panic also overrides Auto fans

    def test_shutdown_returns_control_to_firmware(self):
        self.use_cpu_curve()
        self.ticks()
        self.assertEqual(self.read("pwm1_enable"), 1)
        self.eng.shutdown()
        self.assertEqual(self.read("pwm1_enable"), 5)

    def test_profile_switch_keeps_edits_per_profile(self):
        cfg = json.loads(json.dumps(self.eng.cfg))
        cfg["curves"]["cpu"]["points"] = [[30, 11], [90, 99]]
        self.eng.set_config(cfg)
        self.eng.switch_profile("silent")
        self.assertNotEqual(self.eng.cfg["curves"]["cpu"]["points"], [[30, 11], [90, 99]])
        self.eng.switch_profile("balanced")
        self.assertEqual(self.eng.cfg["curves"]["cpu"]["points"], [[30, 11], [90, 99]])
        self.eng.switch_profile("balanced", reset=True)
        self.assertNotEqual(self.eng.cfg["curves"]["cpu"]["points"], [[30, 11], [90, 99]])

    def test_config_persists(self):
        self.use_cpu_curve()
        saved = json.loads(pathlib.Path(self.cfg_path).read_text())
        self.assertEqual(saved["controls"][self.pwm1]["mode"], "curve")


if __name__ == "__main__":
    unittest.main()
