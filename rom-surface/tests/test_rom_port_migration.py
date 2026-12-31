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


    def test_foreign_server_without_id_is_refused(self):
        self.scenario("foreign_no_id")

    def test_legacy_rom_without_health_id_opens(self):
        self.scenario("legacy_no_id")

    def test_tracked_rom_without_health_id_survives_host_restart(self):
        self.scenario("tracked_no_id")

    def test_manual_install_upgrades_existing_rom_in_place(self):
        self.scenario("manual_upgrade")

    def test_store_update_adopts_manual_install_folder(self):
        self.scenario("manual_store_upgrade")

    def test_existing_duplicate_install_folders_are_merged(self):
        self.scenario("manual_duplicates")

    def test_legacy_manual_archive_upgrades_in_place(self):
        self.scenario("manual_legacy")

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

        if name in ("foreign_no_id", "legacy_no_id", "tracked_no_id"):
            import shutil
            import threading
            from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

            port = free()
            R.install_rom(package("cc.dry", port, "0.1.1", anonymous=True), lib, require_sha256=False)

            def lan_get():
                class Lan(BaseHTTPRequestHandler):
                    def log_message(self, *args): pass
                    def do_GET(self):
                        S.forward(self, port, "/", "cc.dry")
                srv = ThreadingHTTPServer(("127.0.0.1", 0), Lan)
                t = threading.Thread(target=srv.serve_forever, daemon=True)
                t.start()
                try:
                    return get(srv.server_address[1])
                finally:
                    srv.shutdown()
                    srv.server_close()

            def forget_memory():
                S.STARTED_ROM_PIDS.clear()
                S._ROM_MEMORY_STARTS.clear()
                S.STARTED.clear()
                S.OPEN.clear()
                S.RECIPE.clear()

            proxy = S.proxy_for(port, "cc.dry")
            if name == "foreign_no_id":
                outside = tmp / "outside"
                outside.mkdir()
                src = (lib / "cc.dry" / "server.py").read_text().replace("window:cc.dry", "window:foreign")
                (outside / "server.py").write_text(src)
                env = dict(os.environ)
                env.pop("ROSEWOOD_ROM_OWNER", None)
                foreign = subprocess.Popen([sys.executable, str(outside / "server.py")], cwd=outside, env=env,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                procs.append(foreign)
                wait_port(port)
                expected = "roseDIARY can't open because another program is using its port."
                with mock.patch.object(S, "_start_quiet") as spawn:
                    res = S.open_spec("cc.dry")
                    assert not res["ok"] and res.get("conflict") and res["error"] == expected, res
                    spawn.assert_not_called()
                assert get(proxy)[0] == 409
                assert lan_get()[0] == 409
                assert S.rom_ready("cc.dry")["ready"] is False

                # A pid number saved for an earlier process does not make this server the ROM.
                S._remember_rom_pid(foreign.pid, "cc.dry")
                tracks_path = S.DATA / "rom-processes.json"
                tracks = json.loads(tracks_path.read_text())
                tracks[str(foreign.pid)]["started"] = "an earlier process"
                tracks_path.write_text(json.dumps(tracks))
                S._ROM_MEMORY_STARTS[foreign.pid] = "an earlier process"
                assert S.rom_port_conflict("cc.dry", port)["error"] == expected
                S.STARTED_ROM_PIDS.clear()
                S._ROM_MEMORY_STARTS.clear()

                # A stale pidfile written before this process started is ignored too.
                stale = lib / "cc.dry" / "server.pid"
                stale.write_text(str(foreign.pid))
                os.utime(stale, (time.time() - 3600, time.time() - 3600))
                assert S.rom_port_conflict("cc.dry", port)["error"] == expected
                stale.unlink()

                # Name another installed ROM when its own process, without a health id, owns the port.
                foreign.terminate()
                foreign.wait(timeout=5)
                R.install_rom(package("cc.fnd", port, anonymous=True), lib, require_sha256=False)
                find = start("cc.fnd", port)
                res = S.open_spec("cc.dry")
                assert not res["ok"] and "fileFIND" in res["error"], res
                find.terminate()
                find.wait(timeout=5)

                # Once the port is free, Try again can start the requested ROM.
                res = S.open_spec("cc.dry")
                assert res["ok"] and (res["width"], res["height"]) == (800, 600), res
                wait_port(port)
                assert get(proxy) == (200, "window:cc.dry")
                return

            if name == "legacy_no_id":
                # Started before this host, with no health id and no saved host record.
                p = start("cc.dry", port)
                forget_memory()
                assert not (S.DATA / "rom-processes.json").exists()
                res = S.open_spec("cc.dry")
                assert res["ok"] and not res.get("started_pid"), res
                assert get(proxy) == (200, "window:cc.dry")
                assert lan_get() == (200, "window:cc.dry")
                p.terminate()
                p.wait(timeout=5)

                # Absolute command-line path while the working folder is elsewhere.
                outside = tmp / "outside"
                outside.mkdir()
                p = subprocess.Popen([sys.executable, str(lib / "cc.dry" / "server.py")], cwd=outside,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                procs.append(p)
                wait_port(port)
                assert S.open_spec("cc.dry")["ok"]
                assert get(proxy) == (200, "window:cc.dry")
                p.terminate()
                p.wait(timeout=5)

                # A ROM's own pidfile identifies a running copy outside the visible paths.
                external = outside / "worker.py"
                shutil.copyfile(lib / "cc.dry" / "server.py", external)
                p = subprocess.Popen([sys.executable, str(external)], cwd=outside,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                procs.append(p)
                wait_port(port)
                assert S.rom_port_conflict("cc.dry", port)
                time.sleep(.05)
                (lib / "cc.dry" / "server.pid").write_text(str(p.pid))
                assert S.rom_port_conflict("cc.dry", port) is None
                return

            # The host launches a ROM that changes its working folder and runs outside its install folder.
            target = lib / "cc.dry"
            outside = tmp / "outside"
            outside.mkdir()
            worker = outside / "worker.py"
            code = (target / "server.py").read_text()
            worker.write_text("import os\nos.chdir(" + repr(str(outside)) + ")\n" + code)
            (target / "server.py").write_text(
                "import runpy, sys\nsys.argv[0]=" + repr(str(worker)) + "\n"
                "import os\nos.chdir(" + repr(str(outside)) + ")\n"
                "os.execv(sys.executable, [sys.executable, " + repr(str(worker)) + "])\n")
            res = S.open_spec("cc.dry")
            assert res["ok"] and res.get("started_pid"), res
            pid = res["started_pid"]
            wait_port(port)
            assert S.rom_port_conflict("cc.dry", port) is None
            assert (S.DATA / "rom-processes.json").is_file()

            # Simulate a new host process: only the saved record remains.
            forget_memory()
            assert S.open_spec("cc.dry")["ok"]
            assert get(proxy) == (200, "window:cc.dry")
            assert lan_get() == (200, "window:cc.dry")

            # Windows relies on the persistent pid record without reading Linux environment.
            real_info = S._process_info
            def without_environment(p):
                info = dict(real_info(p))
                info.pop("token", None)
                return info
            with mock.patch.object(S, "_process_info", side_effect=without_environment):
                assert S.rom_port_conflict("cc.dry", port) is None
            os.kill(pid, 15)
            return

        if name in ("manual_upgrade", "manual_store_upgrade", "manual_duplicates", "manual_legacy"):
            old, new = free(), free()

            def named(rid, port, version, filename, anonymous=False):
                p = package(rid, port, version, anonymous=anonymous)
                dest = tmp / filename
                p.replace(dest)
                return dest

            def visible():
                return sorted(p.name for p in lib.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))

            S.FIND_PORT = old
            R.install_rom(package("cc.fnd", old), lib, require_sha256=False)
            first = named("cc.dry", old, "0.1.0", "diary-tool-0.1.0.rom")
            res = S.L.install_cart(first)
            assert res["ok"], res
            original = Path(res["folder"])
            data = original / "store" / "night.txt"
            data.parent.mkdir(exist_ok=True)
            data.write_text("keep this night")
            assert original.name == "diary-tool-0.1.0"

            if name == "manual_legacy":
                legacy = tmp / "diary-legacy.zip"
                with zipfile.ZipFile(legacy, "w") as z:
                    z.writestr("cart/rom.manifest", json.dumps({
                        "id": "cc.dry", "title": "roseDIARY", "version": "0.1.1",
                        "port": new, "spawn": ["python", "server.py"]}))
                    with zipfile.ZipFile(package("cc.dry", new, "0.1.1")) as newer:
                        z.writestr("cart/server.py", newer.read("server.py"))
                res = S.L.install_cart(legacy)
                assert res["ok"] and res.get("action") == "update", res
                assert visible() == ["cc.fnd", "diary-tool-0.1.0"], visible()
                assert json.loads((original / "rom.manifest").read_text())["port"] == new
                assert data.read_text() == "keep this night"
                return

            second = named("cc.dry", new, "0.1.1", "diary-tool-0.1.1.rom")
            if name == "manual_duplicates":
                # Recreate the folders left by the previous manual installer.
                duplicate = lib / "diary-tool-0.1.1"
                with zipfile.ZipFile(second) as z:
                    z.extractall(duplicate)
                extra = duplicate / "store" / "extra.txt"
                extra.parent.mkdir()
                extra.write_text("new version data")
                conflicting = duplicate / "store" / "night.txt"
                conflicting.write_text("another saved night")
                os.utime(conflicting, (time.time() - 100, time.time() - 100))
                old_proc = subprocess.Popen([sys.executable, str(original / "server.py")], cwd=original,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                procs.append(old_proc)
                wait_port(old)

                repaired = S._repair_duplicate_roms()
                assert len(repaired) == 1, repaired
                for r in repaired:
                    if r.get("restarted_pid"):
                        extra_pids.append(r["restarted_pid"])
                old_proc.wait(timeout=5)
                assert visible() == ["cc.fnd", "diary-tool-0.1.1"], visible()
                assert (duplicate / "store" / "night.txt").read_text() == "keep this night"
                assert extra.read_text() == "new version data"
                saved = [p.read_text() for p in (lib / ".retired-duplicates").rglob("night.txt")]
                assert "another saved night" in saved, saved
                wait_port(new)
                spec = S.open_spec("cc.dry")
                assert spec["ok"] and spec["port"] == new, spec
                rec = json.loads((duplicate / ".rom-installed.json").read_text())
                assert rec["version"] == "0.1.1" and rec["port"] == new, rec
                assert S._repair_duplicate_roms() == []
                return

            find = start("cc.fnd", old)
            if name == "manual_store_upgrade":
                res = R.install_rom(second, lib, require_sha256=False)
            else:
                # Start the old diary on another... the old diary shares its old port with FIND,
                # so leave FIND there and verify the manual upgrade does not stop it.
                res = S._with_install_warnings(S.L.install_cart(second))
            assert res["ok"] and res.get("action") == "update", res
            if name == "manual_upgrade" and res.get("restarted_pid"):
                extra_pids.append(res["restarted_pid"])
            assert visible() == ["cc.fnd", "diary-tool-0.1.0"], visible()
            assert Path(res["install_dir"]) == original
            assert data.read_text() == "keep this night"
            assert find.poll() is None, "manual upgrade stopped fileFIND"
            m = json.loads((original / "rom.manifest").read_text())
            rec = json.loads((original / ".rom-installed.json").read_text())
            assert m["version"] == rec["version"] == "0.1.1", (m, rec)
            assert m["port"] == rec["port"] == new, (m, rec)
            spec = S.open_spec("cc.dry")
            assert spec["ok"] and spec["port"] == new, spec
            wait_port(new)
            assert not res.get("warning"), res

            if name == "manual_upgrade":
                # Running manual upgrade restarts on the next version's port and keeps the same folder.
                third_port = free()
                third = named("cc.dry", third_port, "0.1.2", "diary-tool-0.1.2.rom")
                res = S._with_install_warnings(S.L.install_cart(third))
                if res.get("restarted_pid"):
                    extra_pids.append(res["restarted_pid"])
                assert res["ok"] and res.get("restarted"), res
                wait_port(third_port)
                assert not listening(new)
                assert visible() == ["cc.fnd", "diary-tool-0.1.0"], visible()

                # A damaged package fails without creating or changing a folder.
                bad = tmp / "bad.rom"
                with zipfile.ZipFile(third) as src, zipfile.ZipFile(bad, "w") as dst:
                    for item in src.namelist():
                        dst.writestr(item, b"damaged" if item == "server.py" else src.read(item))
                res = S.L.install_cart(bad)
                assert not res["ok"], res
                assert visible() == ["cc.fnd", "diary-tool-0.1.0"], visible()
                assert data.read_text() == "keep this night"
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
