"""HTTP API + TUI smoke test against a simulated machine (no root, no hardware)."""
import importlib.util
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from test_amdgpu import make_amdgpu
from test_engine import ROOT, load_daemon


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(cls.tmp.name)
        cpu, chip = t / "hwmon0", t / "hwmon1"
        cpu.mkdir(); chip.mkdir()
        (cpu / "name").write_text("k10temp")
        (cpu / "temp1_label").write_text("Tctl")
        (cpu / "temp1_input").write_text("45000")
        (chip / "name").write_text("nct6799")
        (chip / "pwm1_enable").write_text("5"); (chip / "pwm1").write_text("90"); (chip / "fan1_input").write_text("800")
        make_amdgpu(t, 2, "0000:03:00.0")
        fc = load_daemon(str(t))
        cls.engine = fc.Engine(str(t / "config.json"), dry=True)
        cls.engine.tick()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), fc.make_handler(cls.engine))
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def req(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=3) as f:
                return f.status, json.load(f)
        except urllib.error.HTTPError as e:
            return e.code, None

    def test_state_shape(self):
        code, s = self.req("/api/state")
        self.assertEqual(code, 200)
        for key in ("sensors", "fans", "controls", "config", "curve_state", "primary", "power", "panic", "rev"):
            self.assertIn(key, s)
        self.assertEqual({c["kind"] for c in s["controls"]}, {"hwmon", "amdgpu"})
        self.assertTrue(s["primary"]["gpu"].startswith("amdgpu@"))

    def test_rejects_foreign_host_and_form_posts(self):
        self.assertEqual(self.req("/api/state", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.req("/api/config", b"x=1", {"Content-Type": "application/x-www-form-urlencoded"})[0], 403)
        self.assertEqual(self.req("/api/profile", {"name": "nope"})[0], 400)

    def test_profile_switch_bumps_rev(self):
        rev = self.req("/api/state")[1]["rev"]
        self.assertEqual(self.req("/api/profile", {"name": "silent"}, {"X-Client": "test"})[0], 200)
        s = self.req("/api/state")[1]
        self.assertEqual(s["config"]["active_profile"], "silent")
        self.assertEqual((s["rev"], s["writer"]), (rev + 1, "test"))

    def test_tui_draws_every_view(self):
        spec = importlib.util.spec_from_file_location("fanctl", ROOT / "tui" / "fanctl.py")
        tui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tui)
        app = tui.App(self.port)
        app.poll()
        self.assertIsNone(app.err)
        for view in app.VIEWS:
            app.view = view
            for size in ((120, 34), (80, 24), (60, 20)):
                app.draw(*size).render()
        app.key("ctrl+p")
        app.draw(120, 34).render()


if __name__ == "__main__":
    unittest.main()
