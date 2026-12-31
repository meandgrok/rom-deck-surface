"""Applying a Rosewood OS update replaces the running Surface process."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "rom-surface"))

import surface_restart
from test_host_batch_ui import free_port, scratch_env, scratch_host


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1].split()[0]
        return state != "Z"
    except OSError:
        return True


class RestartProcesses(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="srf-restart-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.host = scratch_host(self.tmp)
        shutil.copy2(ROOT / "run-standalone.py", self.host / "run-standalone.py")
        self.env = scratch_env(self.tmp, self.host)
        self.port = free_port()
        while self.port in (43170, 43175, 43179, 43188, 43189):
            self.port = free_port()
        self.env.update(SURFACE_PORT=str(self.port), ROSEWOOD_UPDATE_REMOTE="origin",
                        ROSEWOOD_UPDATE_BRANCH="main")
        self.env["DECK_BUILTIN_SKINS"] = str(self.host / "skins")
        self.base = f"http://127.0.0.1:{self.port}"
        self.procs = []
        self.addCleanup(self.stop)

    def stop(self):
        for p in reversed(self.procs):
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()
            # A child may outlive its supervisor; only this test's process group is targeted.
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def req(self, path, body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        r = urllib.request.Request(self.base + path, data=data, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def wait(self, fn, timeout=25):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            try:
                last = fn()
                if last:
                    return last
            except (OSError, ValueError):
                pass
            time.sleep(.1)
        log = self.tmp / "server.log"
        self.fail("timed out; last=" + repr(last) + "\n" + (log.read_text(errors="replace")[-4000:] if log.exists() else ""))

    def health(self):
        return self.req("/api/health")[1]

    def prepare_git(self):
        (self.host / ".gitignore").write_text("__pycache__/\n*.pid\nroms/\n.mypi/\n")
        git(self.host, "init", "-q", "-b", "main")
        git(self.host, "add", "-A")
        git(self.host, "commit", "-qm", "initial")
        self.up = self.tmp / "up"
        subprocess.run(["git", "clone", "-q", str(self.host), str(self.up)], check=True, capture_output=True)
        git(self.host, "remote", "add", "origin", str(self.up))

    def publish(self, broken=False):
        up = self.up
        (up / "rom-surface" / "restart_probe.py").write_text("VALUE = 'new module'\n")
        p = up / "rom-surface" / "server.py"
        text = p.read_text()
        if broken:
            text += "\nthis is not valid python !!!\n"
        else:
            needle = '        if path == "/api/ready":'
            self.assertIn(needle, text)
            text = text.replace(needle, '        if path == "/api/restart-probe":\n'
                                '            import restart_probe\n'
                                '            self._json(200, {"value": restart_probe.VALUE, "pid": os.getpid()})\n'
                                '            return\n' + needle, 1)
        p.write_text(text)
        git(up, "add", "-A")
        git(up, "commit", "-qm", "next")

    def start(self, standalone=False):
        if standalone:
            # Never start or touch the shared launcher port during this test.
            p = self.host / "run-standalone.py"
            text = p.read_text()
            p.write_text(text.replace("if LAUNCHER.is_file() and not launcher_up():", "if False:"))
            cmd = [sys.executable, str(p), "--no-open"]
        else:
            cmd = [sys.executable, "server.py"]
        log = open(self.tmp / "server.log", "w")
        self.addCleanup(log.close)
        p = subprocess.Popen(cmd, cwd=str(self.host / "rom-surface"), env=self.env,
                             stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.procs.append(p)
        self.wait(self.health)
        return p

    def changed(self, old):
        return self.wait(lambda: (lambda h: h if h.get("boot_id") != old["boot_id"] else None)(self.health()))

    @unittest.skipIf(os.name == "nt", "Linux process replacement")
    def test_update_loads_new_module_and_preserves_pidfile(self):
        self.prepare_git()
        rom_port = free_port()
        rom = self.host / "roms" / "restart-rom"
        rom.mkdir()
        (rom / "rom.manifest").write_text(json.dumps({
            "id": "cc.rst", "name": "Restart test", "title": "Restart test",
            "port": rom_port, "spawn": "python3 server.py"}))
        (rom / "server.py").write_text(
            "from http.server import HTTPServer, SimpleHTTPRequestHandler\n"
            f"HTTPServer(('127.0.0.1', {rom_port}), SimpleHTTPRequestHandler).serve_forever()\n")
        (rom / "index.html").write_text("<p>rom</p>")
        p = self.start()
        pidfile = self.host / "surface-official.pid"
        pidfile.write_text(str(p.pid) + "\n")
        old = self.health()

        code, same = self.req("/api/surface/update-apply", {})
        self.assertEqual(code, 200, same)
        self.assertFalse(same["changed"])
        self.assertEqual(self.health()["boot_id"], old["boot_id"])

        code, opened = self.req("/api/open", {"id": "cc.rst"})
        self.assertEqual(code, 200, opened)
        rom_pid = opened.get("started_pid")
        self.assertTrue(rom_pid, opened)
        self.addCleanup(lambda: alive(rom_pid) and os.kill(rom_pid, signal.SIGKILL))

        self.publish()
        code, applied = self.req("/api/surface/update-apply", {})
        self.assertEqual(code, 200, applied)
        self.assertTrue(applied["changed"])
        self.assertTrue(applied["restarting"], applied)
        new = self.changed(old)
        self.assertFalse(new["restart_required"])
        self.assertTrue(git(self.host, "rev-parse", "HEAD").startswith(new["version"]))
        code, probe = self.req("/api/restart-probe")
        self.assertEqual(code, 200)
        self.assertEqual(probe, {"value": "new module", "pid": p.pid})
        self.assertEqual(pidfile.read_text().strip(), str(p.pid))
        self.wait(lambda: not alive(rom_pid))

        code, reopened = self.req("/api/open", {"id": "cc.rst"})
        self.assertEqual(code, 200, reopened)
        new_rom = reopened.get("started_pid")
        self.assertTrue(new_rom)
        self.addCleanup(lambda: alive(new_rom) and os.kill(new_rom, signal.SIGKILL))
        self.assertNotEqual(new_rom, rom_pid)

    @unittest.skipIf(os.name == "nt", "process groups")
    def test_standalone_supervisor_starts_replacement(self):
        p = self.start(standalone=True)
        code, before = self.req("/api/settings/grokchat", {"url": "https://grok.com/chat"})
        self.assertEqual(code, 200)
        old = self.health()
        code, res = self.req("/api/surface/restart", {"boot_id": old["boot_id"]})
        self.assertEqual(code, 202, res)
        self.changed(old)
        self.assertIsNone(p.poll(), "the standalone supervisor must keep running")
        self.assertEqual(self.req("/api/settings/grokchat")[1]["url"], "https://grok.com/chat")
        code, stale = self.req("/api/surface/restart", {"boot_id": old["boot_id"]})
        self.assertEqual(code, 409, stale)
        self.assertTrue(stale["already_restarted"])

    def test_restart_rejects_other_origins(self):
        self.start()
        old = self.health()
        code, _ = self.req("/api/surface/restart", {}, {"Origin": "https://example.com"})
        self.assertEqual(code, 403)
        code, _ = self.req("/api/surface/update-apply", {}, {"Origin": "https://example.com"})
        self.assertEqual(code, 403)
        self.assertEqual(self.health()["boot_id"], old["boot_id"])

    def test_broken_update_keeps_previous_server_and_reports_error(self):
        self.prepare_git()
        self.start()
        old = self.health()
        self.publish(broken=True)
        code, res = self.req("/api/surface/update-apply", {})
        self.assertEqual(code, 200, res)
        self.assertFalse(res["restarting"])
        self.assertIn("server.py", res["restart_error"])
        h = self.health()
        self.assertEqual(h["boot_id"], old["boot_id"])
        self.assertTrue(h["restart_required"])


class RestartUnits(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="srf-restart-unit-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_pidfile_handoff_only_updates_owned_file(self):
        pid = self.tmp / "surface.pid"
        pid.write_text("111\n")
        handoff = self.tmp / "restart-handoff.json"
        handoff.write_text(json.dumps({"pidfile": str(pid), "old_pid": 111, "port": 1234, "time": time.time()}))
        surface_restart.finish_handoff(self.tmp, 1234)
        self.assertEqual(pid.read_text().strip(), str(os.getpid()))
        self.assertFalse(handoff.exists())
        pid.write_text("999\n")
        surface_restart.write_pidfile(str(pid), 111, 222)
        self.assertEqual(pid.read_text().strip(), "999")

    def test_windows_uses_supervisor_or_detached_helper(self):
        for supervisor in ("standalone", "desktop", ""):
            with self.subTest(supervisor=supervisor):
                root = self.tmp
                (root / "rom-surface").mkdir(exist_ok=True)
                server = root / "rom-surface" / "server.py"
                server.write_text("")
                import threading
                s = types.SimpleNamespace(__file__=str(server), DATA=root, DESK_PORT=12345,
                                          _OS_UPDATE_LOCK=threading.RLock(), _log=lambda m: None)
                fake_os = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
                fake_os.name = "nt"
                fake_os.environ = {"ROSEWOOD_SUPERVISOR": supervisor}
                exits = []
                class Exit(Exception):
                    pass
                def exit_(code):
                    exits.append(code)
                    raise Exit()
                fake_os._exit = exit_
                with mock.patch.object(surface_restart, "os", fake_os), \
                     mock.patch.object(surface_restart, "HTTPD", None), \
                     mock.patch.object(surface_restart, "stop_roms"), \
                     mock.patch.object(surface_restart, "sync_registered_shells"), \
                     mock.patch.object(surface_restart, "detached_helper") as helper:
                    with self.assertRaises(Exit):
                        surface_restart.perform(s, delay=0)
                    if supervisor:
                        self.assertEqual(exits, [surface_restart.RESTART_EXIT])
                        helper.assert_not_called()
                    else:
                        self.assertEqual(exits, [0])
                        helper.assert_called_once()

    def test_separate_desktop_shell_update_preserves_profile_and_local_edits(self):
        src, dst = self.tmp / "src", self.tmp / "dst"
        src.mkdir(); dst.mkdir()
        (dst / ".rosewood-shell-profile").mkdir()
        (dst / ".rosewood-shell-profile" / "state").write_text("keep")
        (dst / "run.sh").write_text("local launcher")
        for n in surface_restart.SHELL_FILES:
            (src / n).write_text("old " + n)
            (dst / n).write_text("old " + n)
        baseline = {n: surface_restart.file_hash(dst / n) for n in surface_restart.SHELL_FILES}
        (src / "main.js").write_text("new main")
        self.assertEqual(surface_restart.sync_shell(src, dst, baseline), ["main.js"])
        self.assertEqual((dst / "main.js").read_text(), "new main")
        self.assertEqual((dst / ".rosewood-shell-backup" / "main.js").read_text(), "old main.js")
        self.assertEqual((dst / ".rosewood-shell-profile" / "state").read_text(), "keep")
        self.assertEqual((dst / "run.sh").read_text(), "local launcher")
        (dst / "preload.js").write_text("my edit")
        (src / "main.js").write_text("newer main")
        baseline = {n: surface_restart.file_hash(src / n) for n in surface_restart.SHELL_FILES}
        with self.assertRaises(ValueError):
            surface_restart.sync_shell(src, dst, baseline, None)
        self.assertEqual((dst / "main.js").read_text(), "new main")
        self.assertEqual((dst / "preload.js").read_text(), "my edit")


if __name__ == "__main__":
    unittest.main()
