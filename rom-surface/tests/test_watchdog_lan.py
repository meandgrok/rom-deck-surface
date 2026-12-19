"""Desk watchdog: with LAN on the desk server stays up with no desk page; with LAN off it still stops (150 s idle, 4 s after bye, 300 s with no page after boot)."""
import os, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]

# Runs the real _watchdog loop with a fake clock: time.sleep advances time, shutdown records the reason and stops the loop.
DRIVER = textwrap.dedent("""
    import os, sys, time
    sys.path.insert(0, os.environ["SRV"])
    import server
    clock = [1000.0]
    server.time.time = lambda: clock[0]
    limit = float(os.environ["RUN_S"])
    def fake_sleep(s):
        clock[0] += s
        if clock[0] - 1000.0 > limit:
            raise SystemExit("ran")
    server.time.sleep = fake_sleep
    def fake_shutdown(why):
        print("SHUTDOWN " + why, flush=True)
        raise SystemExit("down")
    server.shutdown = fake_shutdown
    case = os.environ["CASE"]
    server.ALIVE.update(ping=0.0, bye=0.0, boot=1000.0)
    if case == "idle":      # a desk page pinged once, then went quiet
        server.ALIVE["ping"] = 1000.0
    elif case == "bye":     # the desk page said goodbye
        server.ALIVE["ping"] = 1000.0
        server.ALIVE["bye"] = 1001.0
    print("LAN_ON", server.LAN_ON, flush=True)
    server._watchdog()
""")


class WatchdogLan(unittest.TestCase):
    def run_case(self, lan: bool, case: str, run_s: int = 600) -> str:
        d = tempfile.mkdtemp()
        lan_file = Path(d) / "lan.local"
        lan_file.write_text("SURFACE_LAN=on\nSURFACE_LAN_PASS=test-only-not-secret\n" if lan else "SURFACE_LAN=off\n", encoding="utf-8")
        env = dict(os.environ, SRV=str(SERVER_DIR), SURFACE_DATA_DIR=str(Path(d) / "data"),
                   SURFACE_LAN_FILE=str(lan_file), CASE=case, RUN_S=str(run_s))
        for k in ("SURFACE_LAN", "SURFACE_LAN_PASS", "SURFACE_ACCOUNTS"):
            env.pop(k, None)
        r = subprocess.run([sys.executable, "-c", DRIVER], env=env, capture_output=True, text=True, timeout=120)
        return r.stdout + r.stderr

    def test_lan_on_stays_up_in_every_case(self):
        for case in ("idle", "bye", "boot"):
            out = self.run_case(True, case)
            self.assertIn("LAN_ON True", out, out)
            self.assertNotIn("SHUTDOWN", out, f"{case}: {out}")

    def test_lan_off_idle_stops(self):
        out = self.run_case(False, "idle")
        self.assertIn("LAN_ON False", out, out)
        self.assertIn("SHUTDOWN no desk page for a while", out, out)

    def test_lan_off_bye_stops(self):
        out = self.run_case(False, "bye")
        self.assertIn("SHUTDOWN desk page closed", out, out)

    def test_lan_off_boot_stops(self):
        out = self.run_case(False, "boot")
        self.assertIn("SHUTDOWN no desk page ever opened", out, out)


if __name__ == "__main__":
    unittest.main()
