#!/usr/bin/env python3
"""Mira Terminal ROM CLI bridge: security + functional tests (scratch only)."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

SURFACE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SURFACE))
import mira_cli  # noqa: E402

DBX_SRC = Path("/workspace/blitz-20261227/datbox")

MARKER_SCRIPT = """import sys, os, json
print("ARGS", json.dumps(sys.argv[1:]))
print("STORE", os.environ.get("DBX_STORE", ""))
"""


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return subprocess.run(argv, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mira-cli-"))
        self.roms = self.tmp / "roms"
        self.roms.mkdir()
        self.app = self.tmp / "app-data"
        self.app.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rom(self, folder, manifest, files=None):
        d = self.roms / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / "rom.manifest").write_text(json.dumps(manifest), encoding="utf-8")
        for rel, text in (files or {}).items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return d

    def fixture_dbx(self):
        return self.rom("datBOX", {"id": "cc.dbx", "title": "datBOX"}, {"dbx.py": MARKER_SCRIPT})

    def seated(self):
        return [(p.name, p) for p in sorted(self.roms.iterdir())]

    def discover(self):
        return mira_cli.discover(self.seated(), self.app)


class Discovery(Base):
    def test_builtin_datbox_fallback(self):
        self.fixture_dbx()
        clis = self.discover()
        self.assertEqual([c["name"] for c in clis], ["dbx"])

    def test_manifest_declared_cli(self):
        self.rom("notes", {"id": "x.notes", "title": "Notes", "cli": {"name": "notes", "script": "cli/notes.py", "description": "Notes CLI"}},
                 {"cli/notes.py": "print('notes ok')"})
        self.assertEqual([c["name"] for c in self.discover()], ["notes"])

    def test_manifest_list(self):
        self.rom("multi", {"id": "x.m", "cli": [{"name": "one", "script": "one.py"}, {"name": "two", "script": "two.py"}]},
                 {"one.py": "print(1)", "two.py": "print(2)"})
        self.assertEqual([c["name"] for c in self.discover()], ["one", "two"])

    def test_path_traversal_in_manifest_rejected(self):
        outside = self.tmp / "evil.py"
        outside.write_text("print('EVIL')", encoding="utf-8")
        self.rom("bad", {"id": "x.bad", "cli": {"name": "evil", "script": "../evil.py"}})
        self.rom("bad2", {"id": "x.bad2", "cli": {"name": "evil2", "script": str(outside)}})
        self.rom("bad3", {"id": "x.bad3", "cli": {"name": "evil3", "script": "sub/../../evil.py"}})
        self.assertEqual(self.discover(), [])

    def test_symlink_escape_rejected(self):
        outside = self.tmp / "evil.py"
        outside.write_text("print('EVIL')", encoding="utf-8")
        d = self.rom("linky", {"id": "x.l", "cli": {"name": "linky", "script": "tool.py"}})
        try:
            (d / "tool.py").symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(self.discover(), [])

    def test_non_python_and_reserved_names_rejected(self):
        self.rom("sh", {"id": "x.sh", "cli": [{"name": "tool", "script": "tool.sh"}, {"name": "help", "script": "h.py"},
                                             {"name": "rm", "script": "r.py"}, {"name": "Bad Name", "script": "b.py"}]},
                 {"tool.sh": "echo hi", "h.py": "", "r.py": "", "b.py": ""})
        self.assertEqual(self.discover(), [])


class Security(Base):
    def setUp(self):
        super().setUp()
        self.fixture_dbx()
        self.clis = self.discover()

    def refused(self, line):
        spy = Spy()
        code, res = mira_cli.run(line, self.clis, self.app, runner=spy)
        self.assertIn(code, (400, 403), (line, res))
        self.assertFalse(res.get("ok"), (line, res))
        self.assertEqual(spy.calls, [], f"spawned a process for {line!r}")
        return res

    def test_shell_commands_refused(self):
        for line in ["rm -rf /", "rm -rf ~", "bash -c id", "sh -c id", "cmd /c dir", "powershell Get-ChildItem",
                     "python -c 'print(1)'", "python3 -c id", "curl http://evil", "; rm -rf /", "sudo rm -rf /"]:
            self.refused(line)

    def test_chaining_and_redirection_refused(self):
        for line in ["dbx decks && rm -rf /", "dbx decks; rm -rf /", "dbx decks || rm -rf x", "dbx decks | sh",
                     "dbx `id`", "dbx $(id)", "dbx decks > /tmp/x", "dbx < /etc/passwd", "dbx decks\nrm -rf /"]:
            self.refused(line)

    def test_null_byte_refused(self):
        self.refused("dbx decks\x00")

    def test_unknown_name_refused(self):
        res = self.refused("frobnicate --all")
        self.assertIn("cli list", res["error"])

    def test_blocked_message_is_friendly(self):
        res = self.refused("rm -rf /")
        self.assertIn("registered ROM CLIs", res["error"])

    def test_malformed_quotes(self):
        res = self.refused('dbx find "unclosed')
        self.assertIn("quote", res["error"])

    def test_non_string_line(self):
        self.refused({"x": 1})
        self.refused(None)

    def test_spawn_is_python_plus_registered_script_no_shell(self):
        spy = Spy()
        code, res = mira_cli.run("dbx decks", self.clis, self.app, runner=spy)
        self.assertEqual(code, 200, res)
        argv, kw = spy.calls[0]
        self.assertEqual(argv[:2], [sys.executable, str((self.roms / "datBOX" / "dbx.py").resolve())])
        self.assertIs(kw["shell"], False)
        self.assertEqual(kw["timeout"], mira_cli.TIMEOUT_S)


class Functional(Base):
    def setUp(self):
        super().setUp()
        self.fixture_dbx()

    def test_cli_list(self):
        code, res = mira_cli.run("cli list", self.discover(), self.app)
        self.assertEqual(code, 200)
        self.assertEqual([c["name"] for c in res["clis"]], ["dbx"])
        self.assertNotIn("script", res["clis"][0])

    def test_args_passed_and_store_default_rom_store(self):
        code, res = mira_cli.run('dbx find "two words" --json', self.discover(), self.app)
        self.assertEqual(code, 200, res)
        self.assertTrue(res["ok"])
        self.assertIn('ARGS ["find", "two words", "--json"]', res["output"])
        self.assertIn("STORE " + str((self.roms / "datBOX" / "store").resolve()), res["output"].replace("STORE " + str(self.roms / "datBOX" / "store"), "STORE " + str((self.roms / "datBOX" / "store").resolve())))

    def test_store_prefers_app_data(self):
        st = self.app / "datBOX"
        (st / "decks").mkdir(parents=True)
        _, res = mira_cli.run("dbx decks", self.discover(), self.app)
        self.assertIn("STORE " + str(st), res["output"])

    def test_timeout(self):
        self.rom("slow", {"id": "x.slow", "cli": {"name": "slow", "script": "slow.py"}}, {"slow.py": "import time\ntime.sleep(30)\n"})
        old = mira_cli.TIMEOUT_S
        mira_cli.TIMEOUT_S = 1.0
        try:
            t = time.time()
            code, res = mira_cli.run("slow", self.discover(), self.app)
            self.assertLess(time.time() - t, 8)
        finally:
            mira_cli.TIMEOUT_S = old
        self.assertTrue(res.get("timedOut"), res)

    def test_output_cap_and_ansi(self):
        self.rom("big", {"id": "x.big", "cli": {"name": "big", "script": "big.py"}},
                 {"big.py": "import sys\nsys.stdout.write('\\x1b[31mred\\x1b[0m\\n')\nsys.stdout.write('x' * 200000)\n"})
        _, res = mira_cli.run("big", self.discover(), self.app)
        self.assertTrue(res["truncated"])
        self.assertLessEqual(len(res["output"]), mira_cli.MAX_OUTPUT)
        self.assertTrue(res["output"].startswith("red\n"), res["output"][:20])

    def test_nonzero_exit_reports_error(self):
        self.rom("bad", {"id": "x.bad", "cli": {"name": "bad", "script": "bad.py"}}, {"bad.py": "import sys\nprint('nope', file=sys.stderr)\nsys.exit(2)\n"})
        _, res = mira_cli.run("bad", self.discover(), self.app)
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], 2)
        self.assertIn("nope", res["output"])

    @unittest.skipUnless((DBX_SRC / "dbx.py").is_file(), "datBOX source not on box")
    def test_real_dbx(self):
        d = self.roms / "datBOX"
        shutil.rmtree(d)
        shutil.copytree(DBX_SRC, d, ignore=shutil.ignore_patterns(".git", "tmp-store", "proof-shots", ".blitz", "__pycache__"))
        store = d / "store"
        shutil.copytree(DBX_SRC / "tmp-store", store)
        env_before = os.environ.pop("DBX_STORE", None)
        try:
            clis = self.discover()
            code, res = mira_cli.run("dbx --help", clis, self.app)
            self.assertEqual(code, 200, res)
            self.assertTrue(res["ok"], res)
            self.assertIn("decks", res["output"])
            code, res = mira_cli.run("dbx decks", clis, self.app)
            self.assertEqual(code, 200, res)
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["output"].strip(), res)
        finally:
            if env_before is not None:
                os.environ["DBX_STORE"] = env_before


class Origin(unittest.TestCase):
    def test_origin(self):
        self.assertTrue(mira_cli.origin_ok({"Host": "127.0.0.1:18102"}))
        self.assertTrue(mira_cli.origin_ok({"Host": "127.0.0.1:18102", "Origin": "http://127.0.0.1:18102"}))
        self.assertFalse(mira_cli.origin_ok({"Host": "127.0.0.1:18102", "Origin": "https://evil.example"}))
        self.assertFalse(mira_cli.origin_ok({"Host": "127.0.0.1:18102", "Origin": "null"}))
        self.assertFalse(mira_cli.origin_ok({"Host": "127.0.0.1:18102", "Referer": "https://evil.example/x"}))
        self.assertFalse(mira_cli.origin_ok({"Host": "127.0.0.1:18102", "Sec-Fetch-Site": "cross-site"}))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Http(Base):
    @classmethod
    def setUpClass(cls):
        cls.tmp0 = Path(tempfile.mkdtemp(prefix="mira-http-"))
        roms = cls.tmp0 / "roms"
        d = roms / "datBOX"
        d.mkdir(parents=True)
        if (DBX_SRC / "dbx.py").is_file():
            shutil.copytree(DBX_SRC, d, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "tmp-store", "proof-shots", ".blitz", "__pycache__"))
            if (DBX_SRC / "tmp-store").is_dir():
                shutil.copytree(DBX_SRC / "tmp-store", d / "store")
        else:
            (d / "rom.manifest").write_text(json.dumps({"id": "cc.dbx"}))
            (d / "dbx.py").write_text(MARKER_SCRIPT)
        cls.port = free_port()
        env = dict(os.environ)
        for k in ("DBX_STORE",):
            env.pop(k, None)
        env.update({"SURFACE_PORT": str(cls.port), "SURFACE_DATA_DIR": str(cls.tmp0 / "data"),
                    "SURFACE_USERS_DIR": str(cls.tmp0 / "users"), "SURFACE_LAN_FILE": str(cls.tmp0 / "lan.local"),
                    "DECK_HOST_ROMS": str(roms), "ROSEWOOD_APP_DATA_DIR": str(cls.tmp0 / "app-data"),
                    "ROSEWOOD_HELP_DIR": str(cls.tmp0 / "help"), "ROSEWOOD_MY_FILES_DIR": str(cls.tmp0 / "my-files"),
                    "HOME": str(cls.tmp0 / "home"), "PYTHONDONTWRITEBYTECODE": "1"})
        (cls.tmp0 / "home").mkdir()
        cls.log = open(cls.tmp0 / "server.log", "w")
        cls.proc = subprocess.Popen([sys.executable, "server.py"], cwd=str(SURFACE), env=env, stdout=cls.log, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/api/health", timeout=2)
                break
            except urllib.error.HTTPError:
                break
            except OSError:
                time.sleep(0.3)
        else:
            raise RuntimeError("scratch surface did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        cls.log.close()
        shutil.rmtree(cls.tmp0, ignore_errors=True)

    def req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"raw": raw[:200]}

    def test_list(self):
        st, j = self.req("GET", "/api/mira/cli/list")
        self.assertEqual(st, 200, j)
        self.assertIn("dbx", [c["name"] for c in j["clis"]])

    def test_dbx_help_and_decks(self):
        for line in ("dbx --help", "dbx decks"):
            st, j = self.req("POST", "/api/mira/cli", {"line": line})
            self.assertEqual(st, 200, j)
            self.assertTrue(j["ok"], j)
            self.assertTrue(j["output"].strip(), j)

    def test_blocked(self):
        for line in ("rm -rf /", "bash -c id", "dbx decks && rm -rf /", "python -c 1"):
            st, j = self.req("POST", "/api/mira/cli", {"line": line})
            self.assertIn(st, (400, 403), (line, j))
            self.assertTrue(j.get("blocked"), j)

    def test_cross_origin_rejected(self):
        st, j = self.req("POST", "/api/mira/cli", {"line": "dbx decks"}, {"Origin": "https://evil.example"})
        self.assertEqual(st, 403, j)
        st, j = self.req("GET", "/api/mira/cli/list", None, {"Origin": "https://evil.example"})
        self.assertEqual(st, 403, j)

    def test_same_origin_allowed(self):
        st, j = self.req("POST", "/api/mira/cli", {"line": "dbx decks"}, {"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(st, 200, j)


class WriteLock(Base):
    def setUp(self):
        super().setUp()
        self.fixture_dbx()
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.clis = self.discover()
        mira_cli._UNLOCKED = False
        mira_cli._FAILS.clear()

    def cli(self, line):
        spy = Spy()
        code, res = mira_cli.run(line, self.clis, self.app, runner=spy, lock_dir=self.data)
        return code, res, spy

    def test_no_passphrase_reads_and_writes_open(self):
        for line in ("dbx decks", "dbx note crate.1 --house io --title T", "dbx trash crate.1 --owner-asked"):
            code, res, spy = self.cli(line)
            self.assertEqual(code, 200, (line, res))
            self.assertEqual(len(spy.calls), 1)

    def test_set_stores_salted_hash_only(self):
        code, res = mira_cli.lock_action("set", "rose-secret", self.data, "rose-secret")
        self.assertEqual(code, 200, res)
        path = mira_cli.lock_path(self.data)
        raw = path.read_text()
        self.assertNotIn("rose-secret", raw)
        rec = json.loads(raw)
        self.assertEqual(rec["kdf"], "pbkdf2-sha256")
        self.assertTrue(rec["salt"] and rec["hash"])
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("rose-secret", json.dumps(res))

    def test_locked_reads_run_writes_blocked(self):
        mira_cli.lock_action("set", "rose-secret", self.data)
        for line in ("dbx decks", "dbx ls", "dbx find Ivo", "dbx show x", "dbx tree", "dbx --help", "dbx view show",
                     "dbx md show AGENTS.md", "dbx --deck D show x", "dbx loose-ends"):
            code, res, spy = self.cli(line)
            self.assertEqual(code, 200, (line, res))
            self.assertEqual(len(spy.calls), 1, line)
        for line in ("dbx note x --house io --title T", "dbx write x --body b", "dbx trash x --owner-asked", "dbx move x --to b",
                     "dbx link a b", "dbx stamp x --title t", "dbx new bin --title t", "dbx view goto x", "dbx md write f --body b",
                     "dbx frobnicate"):
            code, res, spy = self.cli(line)
            self.assertEqual(code, 423, (line, res))
            self.assertTrue(res["locked"])
            self.assertEqual(res["error"], "Write lock active — run 'unlock' to enter your Mira passphrase.")
            self.assertEqual(spy.calls, [], line)

    def test_unlock_lock_cycle(self):
        mira_cli.lock_action("set", "rose-secret", self.data)
        code, res = mira_cli.lock_action("unlock", "wrong-one", self.data)
        self.assertEqual(code, 403)
        self.assertEqual(self.cli("dbx write x --body b")[0], 423)
        code, res = mira_cli.lock_action("unlock", "rose-secret", self.data)
        self.assertEqual(code, 200, res)
        self.assertEqual(self.cli("dbx write x --body b")[0], 200)
        mira_cli.lock_action("lock", None, self.data)
        self.assertEqual(self.cli("dbx write x --body b")[0], 423)
        self.assertEqual(self.cli("dbx decks")[0], 200)

    def test_restart_relocks(self):
        mira_cli.lock_action("set", "rose-secret", self.data)
        mira_cli.lock_action("unlock", "rose-secret", self.data)
        self.assertEqual(self.cli("dbx write x --body b")[0], 200)
        mira_cli._UNLOCKED = False  # what a fresh server process starts with
        self.assertEqual(self.cli("dbx write x --body b")[0], 423)

    def test_lock_off_requires_passphrase(self):
        mira_cli.lock_action("set", "rose-secret", self.data)
        self.assertEqual(mira_cli.lock_action("off", "nope", self.data)[0], 403)
        self.assertTrue(mira_cli.lock_path(self.data).exists())
        code, res = mira_cli.lock_action("off", "rose-secret", self.data)
        self.assertEqual(code, 200, res)
        self.assertFalse(mira_cli.lock_path(self.data).exists())
        self.assertEqual(self.cli("dbx write x --body b")[0], 200)

    def test_security_still_first_when_locked(self):
        mira_cli.lock_action("set", "rose-secret", self.data)
        for line in ("rm -rf /", "dbx write x && rm -rf /", "bash"):
            code, res, spy = self.cli(line)
            self.assertIn(code, (400, 403), line)
            self.assertEqual(spy.calls, [])

    def test_short_or_mismatched_passphrase_rejected(self):
        self.assertEqual(mira_cli.lock_action("set", "ab", self.data)[0], 400)
        self.assertEqual(mira_cli.lock_action("set", "abcd", self.data, "abce")[0], 400)
        self.assertFalse(mira_cli.lock_path(self.data).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
