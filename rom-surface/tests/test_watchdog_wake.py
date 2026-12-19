"""sleep-fix: a laptop's sleep never counts as idle. The real _watchdog loop runs with a fake clock; one step of the
loop jumps 8.5 h (lid shut, s2idle). With LAN off the desk stays up after the wake and gives the page a fresh
IDLE_S (or BOOT_S) to check in; a page that pings again keeps it up; one that never comes back still stops it."""
import os, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]

DRIVER = textwrap.dedent("""
    import os, sys, time
    sys.path.insert(0, os.environ["SRV"])
    import server
    clock = [1000.0]
    server.time.time = lambda: clock[0]
    limit = float(os.environ["RUN_S"])
    jump_at, jump = float(os.environ["JUMP_AT"]), float(os.environ["JUMP"])
    ping_after = float(os.environ.get("PING_AFTER") or -1)
    state = {"jumped": False, "wake": 0.0}
    def fake_sleep(s):
        clock[0] += s
        if not state["jumped"] and clock[0] - 1000.0 >= jump_at:
            clock[0] += jump  # suspended: the wall clock ran on, the loop did not
            state["jumped"], state["wake"] = True, clock[0]
        if state["jumped"] and ping_after >= 0 and clock[0] - state["wake"] >= ping_after:
            server.ALIVE["ping"] = clock[0]  # the page checks in again after the wake
        if clock[0] - 1000.0 - jump > limit:
            raise SystemExit("ran")
    server.time.sleep = fake_sleep
    def fake_shutdown(why):
        print("SHUTDOWN %s AFTER_WAKE %.0f" % (why, clock[0] - state["wake"]), flush=True)
        raise SystemExit("down")
    server.shutdown = fake_shutdown
    server._log = lambda m: print("LOG " + m, flush=True)
    server.ALIVE.update(ping=0.0, bye=0.0, boot=1000.0)
    if os.environ["CASE"] == "idle":
        server.ALIVE["ping"] = 1000.0
    print("LAN_ON", server.LAN_ON, flush=True)
    server._watchdog()
""")


class WatchdogWake(unittest.TestCase):
    def run_case(self, case: str, run_s: int, ping_after: float = -1, jump: float = 30600, lan: bool = False) -> str:
        d = tempfile.mkdtemp()
        lan_file = Path(d) / "lan.local"
        lan_file.write_text("SURFACE_LAN=on\nSURFACE_LAN_PASS=test-only-not-secret\n" if lan else "SURFACE_LAN=off\n", encoding="utf-8")
        env = dict(os.environ, SRV=str(SERVER_DIR), SURFACE_DATA_DIR=str(Path(d) / "data"), SURFACE_LAN_FILE=str(lan_file),
                   CASE=case, RUN_S=str(run_s), JUMP_AT="20", JUMP=str(jump), PING_AFTER=str(ping_after))
        for k in ("SURFACE_LAN", "SURFACE_LAN_PASS", "SURFACE_ACCOUNTS"):
            env.pop(k, None)
        r = subprocess.run([sys.executable, "-c", DRIVER], env=env, capture_output=True, text=True, timeout=120)
        return r.stdout + r.stderr

    def test_woke_gap(self):
        sys.path.insert(0, str(SERVER_DIR))
        # importing server runs the accounts bootstrap, which may write lan.local: keep it in a temp dir
        scratch = tempfile.mkdtemp(prefix="srf-wake-")
        os.environ["SURFACE_LAN_FILE"] = str(Path(scratch) / "lan.local")
        os.environ.setdefault("SURFACE_DATA_DIR", str(Path(scratch) / "data"))
        os.environ.setdefault("SURFACE_USERS_DIR", str(Path(scratch) / "users"))
        import server
        self.assertFalse(server._woke(100.0, 102.0))
        self.assertFalse(server._woke(100.0, 120.0))
        self.assertTrue(server._woke(100.0, 100.0 + 8.5 * 3600))

    def test_sleep_is_not_idle_then_page_comes_back(self):
        out = self.run_case("idle", 900, ping_after=10)
        self.assertIn("LAN_ON False", out, out)
        self.assertIn("LOG desk server: computer woke after", out, out)
        self.assertNotIn("SHUTDOWN", out, out)

    def test_page_never_back_stops_after_grace(self):
        out = self.run_case("idle", 900)
        self.assertIn("SHUTDOWN no desk page for a while", out, out)
        after = float(out.split("AFTER_WAKE ")[1].split()[0])
        self.assertGreater(after, 140, out)  # not on the first step after the wake (the Dec 10 05:01:52 bug)
        self.assertLess(after, 170, out)

    def test_boot_with_no_page_counts_from_wake(self):
        out = self.run_case("boot", 900)
        self.assertIn("SHUTDOWN no desk page ever opened", out, out)
        self.assertGreater(float(out.split("AFTER_WAKE ")[1].split()[0]), 290, out)

    def test_small_stall_is_not_a_wake(self):
        out = self.run_case("idle", 900, jump=10)
        self.assertNotIn("computer woke", out, out)
        self.assertIn("SHUTDOWN no desk page for a while", out, out)

    def test_lan_on_still_stays_up(self):
        out = self.run_case("idle", 900, lan=True)
        self.assertIn("LAN_ON True", out, out)
        self.assertNotIn("SHUTDOWN", out, out)


if __name__ == "__main__":
    unittest.main()
