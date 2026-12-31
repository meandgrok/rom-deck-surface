"""Linux discovery of older desktop shells during a Rosewood update."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import surface_restart as sr


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux /proc scanner")
class LegacyShellDetection(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="srf-legacy-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.proc = self.tmp / "proc"
        self.proc.mkdir()
        self.shell = self.make_shell(self.tmp / "legacy shell")
        self.elsewhere = self.tmp / "elsewhere"
        self.elsewhere.mkdir()
        self.profile = self.tmp / "saved profile"
        self.exe = self.shell / "node_modules" / "electron" / "dist" / "electron"
        self.exe.parent.mkdir(parents=True)
        self.exe.write_text("")
        self.port = 45231
        self.url = f"http://127.0.0.1:{self.port}/"
        env = mock.patch.dict(os.environ, {"DISPLAY": ":137", "HOME": str(self.tmp)})
        env.start()
        self.addCleanup(env.stop)

    def make_shell(self, folder):
        (folder / "inject").mkdir(parents=True)
        (folder / "main.js").write_text("// shell")
        (folder / "inject" / "canvas-shell.js").write_text("// canvas")
        (folder / "package.json").write_text(json.dumps({"name": "rosewood-electron-shell"}))
        return folder

    def process(self, pid, args, mode="nul", cwd=None, exe=None, env=None, parent=1):
        p = self.proc / str(pid)
        p.mkdir()
        args = [str(a) for a in args]
        if mode == "nul":
            data = os.fsencode("\0".join(args) + "\0")
        elif mode == "rewritten":
            # Electron on Linux writes switches first, followed by positional arguments.
            rest = args[1:]
            ordered = [args[0]] + [a for a in rest if a.startswith("--")] + [
                a for a in rest if not a.startswith("--")]
            data = os.fsencode(" ".join(ordered) + "\0")
        else:
            data = os.fsencode(" ".join(args) + "\0")
        (p / "cmdline").write_bytes(data)
        (p / "stat").write_text(f"{pid} (electron) S {parent} " + "0 " * 20)
        environment = {"DISPLAY": ":150", "HOME": str(self.tmp)} if env is None else env
        (p / "environ").write_bytes(b"".join(os.fsencode(f"{k}={v}\0") for k, v in environment.items()))
        (p / "exe").symlink_to(exe or self.exe)
        (p / "cwd").symlink_to(cwd or self.elsewhere)
        (p / "fd").mkdir()
        return p

    def renderer(self, parent=100, pid=101, shell=None, profile=None):
        shell = shell or self.shell
        profile = profile or self.profile
        self.process(pid, [self.exe, "--type=renderer", f"--user-data-dir={profile}",
                           f"--app-path={shell}", "--enable-sandbox"],
                     mode="joined", cwd=self.elsewhere, env={}, parent=parent)

    def find(self, port=None):
        return sr.running_legacy_shells(self.port if port is None else port, proc=self.proc)

    def assert_shell(self, found, profile=None):
        self.assertEqual(len(found), 1, found)
        item = found[0]
        self.assertEqual(item["pid"], 100)
        self.assertEqual(item["folder"], self.shell.resolve())
        self.assertEqual(item["profile"], str(profile or self.profile))
        self.assertIn("--url=" + self.url, item["argv"])
        self.assertIn("--user-data=" + str(profile or self.profile), item["argv"])
        self.assertEqual(item["argv"][1], str(self.shell.resolve()))

    def test_nul_separated_arguments(self):
        self.process(100, [self.exe, self.shell, "--url", self.url, "--user-data", self.profile,
                           "--grok-url", "https://grok.com/", "--fullscreen"])
        found = self.find()
        self.assert_shell(found)
        self.assertIn("--grok-url=https://grok.com/", found[0]["argv"])
        self.assertIn("--fullscreen", found[0]["argv"])

    def test_nul_separated_inline_arguments(self):
        self.process(100, [self.exe, str(self.shell), "--url=" + self.url,
                           "--user-data=" + str(self.profile)])
        self.assert_shell(self.find())

    def test_space_joined_arguments(self):
        self.process(100, [self.exe, self.shell, "--url", self.url, "--user-data", self.profile],
                     mode="joined", cwd=self.shell)
        self.renderer()
        self.assert_shell(self.find())

    def test_electron_rewritten_and_reordered_arguments(self):
        self.process(100, [self.exe, self.shell, "--no-sandbox", "--url", self.url,
                           "--user-data", self.profile, "--fullscreen",
                           "--grok-url", "https://grok.com/"], mode="rewritten")
        self.renderer()
        found = self.find()
        self.assert_shell(found)
        self.assertIn("--no-sandbox", found[0]["argv"])
        self.assertIn("--fullscreen", found[0]["argv"])
        self.assertIn("--grok-url=https://grok.com/", found[0]["argv"])

    def test_rewritten_arguments_without_renderer(self):
        shell = self.make_shell(self.tmp / "plain")
        profile = self.tmp / "profile"
        self.process(100, [self.exe, "--url", self.url, shell, "--user-data", profile],
                     mode="rewritten")
        found = self.find()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["folder"], shell.resolve())
        self.assertEqual(found[0]["profile"], str(profile))

    def test_rewritten_inline_arguments(self):
        self.process(100, [self.exe, self.shell, "--url=" + self.url,
                           "--user-data=" + str(self.profile)], mode="rewritten")
        self.renderer()
        self.assert_shell(self.find())

    def test_environment_url_and_default_profile(self):
        for mode in ("nul", "joined"):
            with self.subTest(mode=mode):
                p = self.proc / "100"
                if p.exists():
                    shutil.rmtree(p)
                self.process(100, [self.exe, "."], mode=mode, cwd=self.shell,
                             env={"ROSEWOOD_URL": self.url})
                self.assert_shell(self.find(), self.shell / ".rosewood-shell-profile")

    def test_identifies_shell_from_working_directory(self):
        self.process(100, [self.exe, "--url=" + self.url, "--user-data=" + str(self.profile)],
                     mode="joined", cwd=self.shell,
                     exe=self.external_exe())
        (self.proc / '100' / 'fd' / '7').symlink_to(str(self.profile) + '/Partitions/rosewood/Local Storage/LOCK')
        self.assert_shell(self.find())

    def external_exe(self):
        p = self.tmp / "bin" / "electron"
        p.parent.mkdir(exist_ok=True)
        p.write_text("")
        return p

    def test_identifies_shell_from_executable(self):
        self.process(100, [self.exe, "--url=" + self.url, "--user-data=" + str(self.profile)],
                     mode="joined", cwd=self.elsewhere)
        (self.proc / '100' / 'fd' / '7').symlink_to(str(self.profile) + '/Partitions/rosewood/Local Storage/LOCK')
        self.assert_shell(self.find())

    def test_identifies_renamed_electron_from_renderer_app_path(self):
        renamed = self.tmp / "custom-browser"
        renamed.write_text("")
        self.process(100, [renamed, "--url=" + self.url], mode="joined", exe=renamed)
        self.renderer()
        child = self.proc / "101" / "exe"
        child.unlink()
        child.symlink_to(renamed)
        self.assert_shell(self.find())

    def test_relative_profile_is_relative_to_shell_launch_directory(self):
        self.process(100, [self.exe, self.shell, "--url", self.url, "--user-data", "relative-profile"])
        self.assert_shell(self.find(), self.elsewhere / "relative-profile")

    def test_uses_server_environment_when_electron_erased_its_own(self):
        self.process(100, [self.exe, self.shell, "--url", self.url], mode="rewritten", env={})
        self.renderer()
        found = self.find()
        self.assert_shell(found)
        self.assertEqual(found[0]["env"]["DISPLAY"], ":137")
        self.assertEqual(found[0]["env"]["HOME"], str(self.tmp))

    def test_preserves_shell_environment(self):
        self.process(100, [self.exe, self.shell, "--url=" + self.url])
        self.renderer()
        self.assertEqual(self.find()[0]["env"]["DISPLAY"], ":150")

    def test_leaves_other_ports_remote_urls_and_child_processes(self):
        self.process(100, [self.exe, self.shell, "--url", self.url], mode="rewritten")
        self.renderer()
        self.assertEqual(self.find(self.port + 1), [])
        (self.proc / "100" / "cmdline").write_bytes(
            os.fsencode(f"{self.exe} --url=http://example.com:{self.port}/ {self.shell}\0"))
        self.assertEqual(self.find(), [])
        (self.proc / "100" / "cmdline").write_bytes(
            os.fsencode(f"{self.exe} --type=renderer --url={self.url} {self.shell}\0"))
        self.assertEqual(self.find(), [])

    def test_ignores_unrelated_application_in_shell_directory(self):
        other = self.tmp / "other-app"
        other.mkdir()
        (other / "main.js").write_text("")
        self.process(100, [self.exe, other, "--url=" + self.url], cwd=self.shell)
        self.assertEqual(self.find(), [])
        self.renderer(shell=other)
        self.assertEqual(self.find(), [])

    def test_does_not_migrate_shell_that_owns_the_server(self):
        self.process(100, [self.exe, self.shell, "--url=" + self.url])
        self.process(os.getpid(), ["python3", "server.py"], parent=100,
                     exe=Path(sys.executable))
        self.assertEqual(self.find(), [])

    def test_connection_fallback_without_url(self):
        p = self.process(100, [self.exe], mode="nul", cwd=self.shell, env={})
        (p / "fd" / "5").symlink_to("socket:[12345]")
        (p / "net").mkdir()
        (p / "net" / "tcp").write_text(
            "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
            f"   0: 0100007F:C000 0100007F:{self.port:04X} 01 00000000:00000000 00:00000000 00000000 1000 0 12345\n")
        # The loopback address is written as little-endian bytes in /proc.
        self.assert_shell(self.find(), self.shell / ".rosewood-shell-profile")
        self.assertEqual(self.find(self.port + 1), [])


    def migration_fixture(self):
        from types import SimpleNamespace
        source = self.tmp / "repo" / "desktop-shell"
        host = self.tmp / "repo" / "rom-surface"
        source.mkdir(parents=True)
        host.mkdir()
        (source / "main.js").write_text("// new shell")
        data = self.tmp / "data"
        logs = []
        server = SimpleNamespace(__file__=str(host / "server.py"), DESK_PORT=self.port,
                                 DATA=data, _log=logs.append)
        item = {"pid": 100, "folder": self.shell, "exe": str(self.exe),
                "argv": [str(self.exe), str(self.shell)], "env": dict(os.environ),
                "profile": str(self.profile)}
        legacy = {"main.js": {sr.file_hash(self.shell / "main.js")}}
        for patcher in (
            mock.patch.object(sr, "running_legacy_shells", return_value=[item]),
            mock.patch.object(sr, "LEGACY_SHELL", legacy),
            mock.patch.dict(sr.STATE, sr.STATE.copy()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        popen = mock.patch.object(sr.subprocess, "Popen")
        launched = popen.start()
        self.addCleanup(popen.stop)
        return server, logs, launched

    def health(self, server):
        # Exercise the actual health function without starting a second host.
        import ast
        tree = ast.parse((HERE.parent / "server.py").read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "surface_health")
        from typing import Any
        scope = {"Any": Any, "surface_restart": sr, "_DECK": self.tmp,
                 "BOOT_VERSION": "", "SKU": "cc.srf"}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "server.py", "exec"), scope)
        return scope["surface_health"](owner=True)

    def test_no_display_keeps_legacy_shell_and_requests_full_restart(self):
        server, logs, launched = self.migration_fixture()
        for values in ({}, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            with self.subTest(environment=values), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("DISPLAY", None)
                os.environ.pop("WAYLAND_DISPLAY", None)
                os.environ.update(values)
                logs.clear()
                with mock.patch.object(sr.os, "kill") as kill:
                    sr.migrate_legacy_shells(server, already_listening=True)
                kill.assert_not_called()
                launched.assert_not_called()
                self.assertEqual((self.shell / "main.js").read_text(), "// shell")
                self.assertFalse((self.shell / ".rosewood-shell-backup").exists())
                self.assertFalse(sr.registry_path(server).exists())
                self.assertEqual(logs, ["shell migration skipped: no display"])
                health = self.health(server)
                self.assertTrue(health["shell_restart_required"])
                # The new server is up, so the desk can finish reconnecting and then show the notice.
                self.assertFalse(health["restart_required"])

    def test_display_or_wayland_allows_legacy_migration(self):
        for key, value in (("DISPLAY", ":137"), ("WAYLAND_DISPLAY", "wayland-0")):
            with self.subTest(display=key):
                (self.shell / "main.js").write_text("// shell")
                if (self.tmp / "repo").exists():
                    shutil.rmtree(self.tmp / "repo")
                server, logs, launched = self.migration_fixture()
                os.environ.pop("DISPLAY", None)
                os.environ.pop("WAYLAND_DISPLAY", None)
                os.environ[key] = value
                sr.STATE["shell_migration_skipped"] = True
                sr.migrate_legacy_shells(server, already_listening=True)
                launched.assert_called_once()
                self.assertEqual((self.shell / "main.js").read_text(), "// new shell")
                self.assertNotIn("shell migration skipped: no display", logs)
                self.assertFalse(self.health(server).get("shell_restart_required", False))

    def test_no_display_without_legacy_shell_needs_no_notice(self):
        server, logs, launched = self.migration_fixture()
        os.environ.pop("DISPLAY", None)
        os.environ.pop("WAYLAND_DISPLAY", None)
        with mock.patch.object(sr, "running_legacy_shells", return_value=[]):
            sr.migrate_legacy_shells(server, already_listening=True)
        launched.assert_not_called()
        self.assertEqual(logs, [])
        self.assertFalse(self.health(server).get("shell_restart_required", False))

class LegacyShellPlatforms(unittest.TestCase):
    def test_non_linux_does_not_scan_proc(self):
        with mock.patch.object(sr.sys, "platform", "win32"):
            self.assertEqual(sr.running_legacy_shells(45231), [])
            sr.start_legacy_migration(object())

    def test_parse_preserves_nul_delimited_spaces(self):
        args, joined = sr.parse_linux_cmdline(b"/opt/electron\0/home/a b\0--url\0http://localhost:1/\0",
                                              "/opt/electron")
        self.assertFalse(joined)
        self.assertEqual(args, ["/opt/electron", "/home/a b", "--url", "http://localhost:1/"])

    def test_parse_space_joined_executable_with_spaces(self):
        args, joined = sr.parse_linux_cmdline(b"/opt/my apps/electron --url=http://localhost:1/ /home/a b\0",
                                              "/opt/my apps/electron", ["/home/a b"])
        self.assertTrue(joined)
        self.assertEqual(args, ["/opt/my apps/electron", "--url=http://localhost:1/", "/home/a b"])


if __name__ == "__main__":
    unittest.main()
