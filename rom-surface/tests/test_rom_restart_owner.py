"""rom_restart.listeners_known: lsof, then ss, then /proc; a plain message when none can run (Linux only)."""
import os, shutil, socket, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shell"))
import rom_restart  # noqa: E402


@unittest.skipIf(sys.platform == "win32", "Linux fallbacks")
class PortOwner(unittest.TestCase):
    def setUp(self):
        self.srv = socket.socket(); self.srv.bind(("127.0.0.1", 0)); self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.path = os.environ["PATH"]
        self.empty = tempfile.mkdtemp()

    def tearDown(self):
        os.environ["PATH"] = self.path
        self.srv.close(); shutil.rmtree(self.empty, ignore_errors=True)

    def only(self, *tools):
        d = tempfile.mkdtemp()
        for t in tools:
            src = shutil.which(t, path=self.path)
            if src: os.symlink(src, os.path.join(d, t))
        os.environ["PATH"] = d
        self.addCleanup(shutil.rmtree, d, True)

    def test_lsof_hidden_ss_finds_it(self):
        if not shutil.which("ss"): self.skipTest("no ss on this computer")
        self.only("ss")
        self.assertIsNone(rom_restart._owners_lsof(self.port))
        self.assertEqual(rom_restart.listeners_known(self.port), ({os.getpid()}, True))

    def test_lsof_and_ss_hidden_proc_finds_it(self):
        os.environ["PATH"] = self.empty
        self.assertIsNone(rom_restart._owners_lsof(self.port))
        self.assertIsNone(rom_restart._owners_ss(self.port))
        self.assertEqual(rom_restart.listeners_known(self.port), ({os.getpid()}, True))

    def test_free_port_is_known_and_empty(self):
        os.environ["PATH"] = self.empty
        self.srv.close()
        self.assertEqual(rom_restart.listeners_known(self.port), (set(), True))

    def test_nothing_can_look_gives_a_plain_message(self):
        os.environ["PATH"] = self.empty
        real = rom_restart._owners_proc
        rom_restart._owners_proc = lambda port, proc="/proc": None
        try:
            self.assertEqual(rom_restart.listeners_known(self.port), (set(), False))
            res = rom_restart.restart(self.port, [sys.executable, "-c", "pass"], Path(self.empty), f"http://127.0.0.1:{self.port}/", title="T")
        finally:
            rom_restart._owners_proc = real
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "no-port-owner")
        self.assertEqual(res["message"], f"Couldn't find which program owns port {self.port} on this computer")
        self.assertEqual(res["old_pids"], [])


if __name__ == "__main__":
    unittest.main()
