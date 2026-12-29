"""Installing a ROM must only stop a server on its port that belongs to this Rosewood."""
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import rom_install  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_pkg(path: Path, rom_id: str, port: int, version: str = "0.1.0") -> None:
    manifest = json.dumps({"id": rom_id, "title": rom_id, "version": version, "port": port}).encode()
    files = {"rom.manifest": manifest, "index.html": b"<p>hi</p>"}
    meta = {"rom_format": rom_install.ROM_FORMAT, "id": rom_id, "version": version,
            "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    with zipfile.ZipFile(path, "w") as zf:
        for k, v in files.items():
            zf.writestr(k, v)
        zf.writestr("rom-package.json", json.dumps(meta))


def serve(cwd: Path, port: int) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                         cwd=str(cwd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        if rom_install._port_open(port):
            return p
        time.sleep(0.1)
    raise RuntimeError("server did not start")


@unittest.skipIf(os.name == "nt", "working-folder check uses /proc")
class PortOwnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        self.tmp.cleanup()

    def test_other_rosewoods_server_on_same_port_is_left_running(self):
        port = free_port()
        mine = self.root / "mine" / "roms"
        other = self.root / "other" / "roms" / "demo"
        other.mkdir(parents=True)
        mine.mkdir(parents=True)
        self.procs.append(serve(other, port))
        pkg = self.root / "demo.rom"
        make_pkg(pkg, "demo", port)
        res = rom_install.install_rom(pkg, mine, require_sha256=False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["stopped_pids"], [])
        self.assertEqual(res["left_running_pids"], [self.procs[0].pid])
        self.assertIsNone(self.procs[0].poll(), "the other Rosewood's server was stopped")
        self.assertIn("does not belong to this Rosewood", res["note"])
        self.assertIn("left running", res["note"])

    def test_own_server_is_still_stopped(self):
        port = free_port()
        mine = self.root / "mine" / "roms"
        own = mine / "demo"
        own.mkdir(parents=True)
        (own / "rom.manifest").write_text(json.dumps({"id": "demo", "port": port}))
        self.procs.append(serve(own, port))
        pkg = self.root / "demo.rom"
        make_pkg(pkg, "demo", port, "0.2.0")
        res = rom_install.install_rom(pkg, mine, require_sha256=False, auto_restart=False)
        self.assertTrue(res["ok"])
        self.assertIn(self.procs[0].pid, res["stopped_pids"])
        self.assertEqual(res["left_running_pids"], [])
        self.procs[0].wait(timeout=5)

    def test_unknown_owner_is_not_stopped(self):
        port = free_port()
        d = self.root / "somewhere"
        d.mkdir()
        p = serve(d, port)
        self.procs.append(p)
        left = []
        stopped = rom_install.stop_rom_server(port, None, left_running=left)
        self.assertEqual(stopped, [])
        self.assertEqual(left, [p.pid])
        self.assertIsNone(p.poll())


if __name__ == "__main__":
    unittest.main()
