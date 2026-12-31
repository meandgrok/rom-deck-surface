"""ROM updates change ports safely, and the desk never opens a different ROM's server."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

class PortMigrationTests(unittest.TestCase):
    def scenario(self, name):
        with tempfile.TemporaryDirectory(prefix="rom-port-test-") as d:
            tmp = Path(d)
            lib = tmp / "roms"
            lib.mkdir()
            (tmp / "home").mkdir()
            lan = tmp / "lan.local"
            lan.write_text("SURFACE_LAN=off" + chr(10))
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(("SURFACE_", "ROSEWOOD_", "DECK_", "MYPI_"))}
            env.update(TEST_ROOT=str(ROOT), TEST_TMP=str(tmp), DECK_HOST_ROMS=str(lib),
                       SURFACE_DATA_DIR=str(tmp / "data"), SURFACE_USERS_DIR=str(tmp / "users"),
                       SURFACE_LAN_FILE=str(lan), SURFACE_NO_WATCHDOG="1",
                       MYPI_ROOT=str(tmp / "mypi"), PYTHONDONTWRITEBYTECODE="1")
            p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scenario=" + name],
                               cwd=str(tmp), env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("TEST OK", p.stdout)

    def test_update_moves_diary_to_new_port_and_keeps_data(self):
        self.scenario("migration")

    def test_old_diary_launch_refuses_find_on_same_port(self):
        self.scenario("launch_exact")

    def test_running_rom_restarts_on_migrated_port(self):
        self.scenario("running")

    def test_duplicate_install_warns_and_update_leaves_other_rom_running(self):
        self.scenario("preserve_other")

    def test_automatically_assigned_port_is_kept_only_when_undeclared(self):
        self.scenario("automatic")

    def test_mismatched_install_is_repaired_on_launch_and_update(self):
        self.scenario("repair")

    def test_proxies_and_reopening_check_health_identity(self):
        self.scenario("live")

    def test_process_ownership_when_health_has_no_identity(self):
        self.scenario("fallback")

def child():

    import hashlib, http.client, json, os, socket, subprocess, sys, time, zipfile
    from pathlib import Path
    from unittest import mock

    root = Path(os.environ["TEST_ROOT"])
    tmp = Path(os.environ["TEST_TMP"])
    sys.path[:0] = [str(root / "rom-surface"), str(root / "tools")]
    import server as S
    import rom_install as R

    lib = Path(os.environ["DECK_HOST_ROMS"])
    procs = []
    FORBIDDEN = {43175, 43179, 43188, 43189}

    def free():
        while True:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                p = s.getsockname()[1]
            if p not in FORBIDDEN:
                return p

    def package(rid, port, version="0.1.0", server_port="same", anonymous=False):
        man = {"id": rid, "sku": rid, "title": rid, "version": version,
               "spawn": ["python", "server.py"], "width": 800, "height": 600}
        if port is not None:
            man["port"] = port
        actual = (port or 0) if server_port == "same" else server_port
        health = {"ok": True} if anonymous else {"ok": True, "rom": rid}
        code = (
            "import json\n"
            "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n"
            f"PORT = {actual}\n"
            "class H(BaseHTTPRequestHandler):\n"
            " def log_message(self,*a): pass\n"
            " def do_GET(self):\n"
            f"  body=json.dumps({health!r}).encode() if self.path=='/api/health' else {('window:'+rid).encode()!r}\n"
            "  self.send_response(200); self.send_header('Content-Type','application/json' if self.path=='/api/health' else 'text/plain')\n"
            "  self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)\n"
            " do_POST=do_GET\n"
            "ThreadingHTTPServer(('127.0.0.1',PORT),H).serve_forever()\n"
        )
        files = {"rom.manifest": json.dumps(man).encode(), "server.py": code.encode()}
        meta = {"rom_format": 1, "id": rid, "version": version, "data_paths": ["store/"],
                "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
        path = tmp / f"{rid}-{version}-{time.time_ns()}.rom"
        with zipfile.ZipFile(path, "w") as z:
            for k, v in files.items():
                z.writestr(k, v)
            z.writestr("rom-package.json", json.dumps(meta))
        return path

    def manifest(rid):
        return json.loads((lib / rid / "rom.manifest").read_text())

    def listening(port):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.2):
                return True
        except OSError:
            return False

    def start(rid, port):
        p = subprocess.Popen([sys.executable, str(lib / rid / "server.py")], cwd=lib / rid,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        procs.append(p)
        for _ in range(100):
            if listening(port):
                return p
            if p.poll() is not None:
                raise RuntimeError(f"{rid} exited")
            time.sleep(.03)
        raise RuntimeError(f"{rid} did not start")

    def get(port, path="/"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", path)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, data

    def wait_port(port):
        for _ in range(100):
            if listening(port):
                return
            time.sleep(.03)
        raise AssertionError(f"port {port} not listening")

    def run(name):
        if name == "migration":
            # Preserve the exact published numbers without touching those ports on this computer.
            touched = []
            real = R._port_open
            def safe_open(port, *args, **kwargs):
                touched.append(int(port))
                return False
            with mock.patch.object(R, "_port_open", side_effect=safe_open):
                R.install_rom(package("cc.dry", 43188), lib, require_sha256=False, auto_restart=False)
                data = lib / "cc.dry" / "store" / "night.txt"
                data.parent.mkdir(exist_ok=True)
                data.write_text("keep this night")
                res = R.install_rom(package("cc.dry", 43196, "0.1.1"), lib, require_sha256=False, auto_restart=False)
            assert res["ok"] and res["action"] == "update", res
            assert res["port"] == 43196 and manifest("cc.dry")["port"] == 43196, res
            assert json.loads((lib / "cc.dry" / ".rom-installed.json").read_text())["port"] == 43196
            assert data.read_text() == "keep this night"
            return

        if name == "running":
            old, new = free(), free()
            R.install_rom(package("cc.dry", old), lib, require_sha256=False)
            diary = start("cc.dry", old)
            res = S._with_install_warnings(R.install_rom(package("cc.dry", new, "0.1.1"), lib, require_sha256=False))
            if res.get("restarted_pid"):
                extra_pids.append(res["restarted_pid"])
            assert res["restarted"], res
            diary.wait(timeout=5)
            wait_port(new)
            assert not listening(old)
            assert get(new, "/api/health")[0] == 200
            assert manifest("cc.dry")["port"] == new
            return

        if name == "preserve_other":
            old, new = free(), free()
            R.install_rom(package("cc.dry", old), lib, require_sha256=False)
            warn = R.install_rom(package("cc.fnd", old), lib, require_sha256=False)
            assert "roseDIARY" in warn.get("warning", ""), warn
            find = start("cc.fnd", old)
            same = R.install_rom(package("cc.dry", old, "0.1.0b"), lib, require_sha256=False)
            assert find.poll() is None, "updating roseDIARY stopped fileFIND"
            assert same.get("warning"), same
            res = R.install_rom(package("cc.dry", new, "0.1.1"), lib, require_sha256=False)
            assert find.poll() is None
            assert not res.get("warning"), res
            return

        if name == "automatic":
            auto = free()
            target = lib / "cc.auto"
            target.mkdir()
            (target / "rom.manifest").write_text(json.dumps({"id": "cc.auto", "port": auto}))
            res = R.install_rom(package("cc.auto", None, server_port=0), lib, require_sha256=False)
            assert res["port"] == auto and manifest("cc.auto")["port"] == auto, res
            R.repair_installed_port(target)
            assert manifest("cc.auto")["port"] == auto
            new = free()
            res = R.install_rom(package("cc.auto", new, "0.2.0"), lib, require_sha256=False)
            assert res["port"] == new and manifest("cc.auto")["port"] == new
            return

        if name == "repair":
            old, new = free(), free()
            R.install_rom(package("cc.dry", new, "0.1.1"), lib, require_sha256=False)
            target = lib / "cc.dry"
            data = target / "store" / "night.txt"
            data.parent.mkdir(exist_ok=True)
            data.write_text("keep")
            def mismatch():
                m = manifest("cc.dry"); m["port"] = old
                (target / "rom.manifest").write_text(json.dumps(m))
                recp = target / ".rom-installed.json"
                rec = json.loads(recp.read_text()); rec["port"] = old
                recp.write_text(json.dumps(rec))
            mismatch()
            S.FIND_PORT = old
            R.install_rom(package("cc.fnd", old), lib, require_sha256=False)
            start("cc.fnd", old)
            # Inspect without starting: the repaired address must be the diary's own.
            spec = S.open_spec("cc.dry", start=False)
            assert spec["ok"] and spec["port"] == new, spec
            assert manifest("cc.dry")["port"] == new
            assert json.loads((target / ".rom-installed.json").read_text())["port"] == new
            mismatch()
            R.install_rom(package("cc.dry", new, "0.1.1"), lib, require_sha256=False)
            assert manifest("cc.dry")["port"] == new
            assert data.read_text() == "keep"
            return

        if name == "launch_exact":
            with mock.patch.object(R, "_port_open", return_value=False):
                R.install_rom(package("cc.fnd", 43188), lib, require_sha256=False)
                warn = R.install_rom(package("cc.dry", 43188), lib, require_sha256=False)
            assert "fileFIND" in warn.get("warning", ""), warn
            S.FIND_PORT = 43188
            with mock.patch.object(S, "_port_is_listening", side_effect=lambda p: int(p) == 43188), \
                 mock.patch.object(S, "_health_identity", side_effect=lambda p: ({"cc.fnd"}, {"ok": True, "sku": "cc.fnd"})), \
                 mock.patch.object(S, "_start_quiet") as spawn:
                res = S.open_spec("cc.dry")
                assert not res["ok"] and res.get("conflict"), res
                assert res["error"] == "roseDIARY can't open because fileFIND is using the same port.", res
                assert "url" not in res and "cc.dry" not in S.OPEN, res
                spawn.assert_not_called()
                # FIND itself is allowed to reuse its own server.
                find = S.open_spec("cc.fnd")
                assert find["ok"], find
                dp = S.proxy_for(43188, "cc.dry")
                fp = S.proxy_for(43188, "cc.fnd")
                assert dp != fp
                code, body = get(dp)
                assert code == 409 and "fileFIND" in body, (code, body)
            return

        if name in ("live", "fallback"):
            shared = free()
            anon = name == "fallback"
            R.install_rom(package("cc.fnd", shared, anonymous=anon), lib, require_sha256=False)
            R.install_rom(package("cc.dry", shared, anonymous=anon), lib, require_sha256=False)
            S.FIND_PORT = shared
            start("cc.fnd", shared)
            f1 = S.open_spec("cc.fnd")
            f2 = S.open_spec("cc.fnd")
            assert f1["ok"] and f2["ok"] and f1["url"] == f2["url"], (f1, f2)
            fp = int(f1["url"].split(":")[2].split("/")[0])
            assert get(fp) == (200, "window:cc.fnd")
            res = S.open_spec("cc.dry")
            assert not res["ok"] and res["error"] == "roseDIARY can't open because fileFIND is using the same port.", res
            dp = S.proxy_for(shared, "cc.dry")
            assert dp != fp
            code, body = get(dp)
            assert code == 409 and "window:cc.fnd" not in body, (code, body)
            assert S.rom_ready("cc.dry")["ready"] is False
            return

        raise AssertionError(name)

    extra_pids = []
    try:
        run(sys.argv[1])
        print("TEST OK")
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
        for pid in list(extra_pids) + list(S.STARTED.values()):
            try:
                os.kill(pid, 9)
            except OSError:
                pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].startswith("--scenario="):
        sys.argv[1] = sys.argv[1].split("=", 1)[1]
        child()
    else:
        unittest.main()
