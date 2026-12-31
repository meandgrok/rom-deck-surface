"""Mira Terminal ROM CLI bridge (sandboxed).

Mira (~) can run command-line tools that installed ROMs ship, starting with DATBOX's ``dbx``.
It is NOT a shell and never opens one:

* Only registered ROM CLIs run. A CLI is registered by a ROM's ``rom.manifest`` ``cli`` entry
  (or the built-in DATBOX fallback) and must be a ``.py`` file that resolves inside that ROM's
  own folder.
* The process is always ``[sys.executable, <registered script>, *args]`` with ``shell=False``.
  The typed command name only selects a registry entry; it never becomes a program path.
* Shell operators (; && || | ` $( > <), null bytes and unbalanced quotes are refused before
  anything is spawned. Unknown names are refused without spawning anything.
* Only this computer (loopback) may call it, and only from the desk's own page (same origin).
* 15 s timeout, 64 KB output cap, ANSI escapes stripped, stdin closed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import os
import re
import shlex
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

TIMEOUT_S = 15.0
MAX_OUTPUT = 64 * 1024
MAX_LINE = 4000
MAX_ARGS = 64

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
# Words Mira itself owns; a ROM cannot claim them.
RESERVED = {
    "help", "?", "clear", "quit", "session", "log", "papers", "dress", "open", "cli", "clis", "lock", "unlock",
}
# Things people might type expecting a real terminal. Always refused, never spawned.
SHELL_WORDS = {
    "rm", "del", "erase", "rmdir", "rd", "bash", "sh", "zsh", "fish", "cmd", "cmd.exe",
    "powershell", "powershell.exe", "pwsh", "python", "python3", "py", "node", "perl", "ruby",
    "curl", "wget", "sudo", "su", "chmod", "chown", "mv", "cp", "kill", "taskkill", "format",
    "mkfs", "dd", "exec", "eval", "ssh", "nc", "git", "pip", "npm",
}
SHELL_TOKENS = (";", "&&", "||", "|", "`", "$", ">", "<", "\n", "\r")
ANSI_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]|[\x00-\x08\x0b\x0c\x0e-\x1f]")

DATBOX_IDS = {"cc.dbx", "datbox", "datbox-tool"}
DATBOX_DATA_NAMES = ("datBOX", "datbox-tool", "DATBOX", "cc.dbx", "datbox")

_SLOTS = threading.BoundedSemaphore(4)


def _inside(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
        return True
    except ValueError:
        return False


def _safe_script(root: Path, rel: Any) -> Path | None:
    """Resolve a manifest script path strictly inside the ROM folder; None if it escapes."""
    if not isinstance(rel, str) or not rel.strip():
        return None
    rel = rel.strip().replace("\\", "/")
    if "\x00" in rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        return None
    if any(part == ".." for part in rel.split("/")):
        return None
    if not rel.lower().endswith(".py"):
        return None
    try:
        root_r = root.resolve(strict=True)
        script = (root_r / rel).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    # resolve() follows symlinks, so a link pointing outside the ROM lands outside root_r.
    if not _inside(script, root_r) or script == root_r or not script.is_file():
        return None
    return script


def _looks_like_store(p: Path) -> bool:
    try:
        return p.is_dir() and ((p / "decks.yaml").is_file() or (p / "decks").is_dir())
    except OSError:
        return False


def datbox_store(rom_root: Path, app_data: Path | None) -> Path:
    """Where DATBOX keeps its decks: app-data/datBOX (Model 2) when it holds decks, else the ROM's store/."""
    if app_data is not None:
        for name in DATBOX_DATA_NAMES:
            for cand in (app_data / name, app_data / name / "store"):
                if _looks_like_store(cand):
                    return cand
    return rom_root / "store"


def _entries_from_manifest(man: dict[str, Any]) -> list[dict[str, Any]]:
    raw = man.get("cli")
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    return []


def discover(roms: list[tuple[str, Path]], app_data: Path | None = None,
             host_root: Path | None = None) -> list[dict[str, Any]]:
    """Registered ROM CLIs from seated / dev-linked ROMs: [{name, script, root, rom, description, usage, kind}]."""
    found: dict[str, dict[str, Any]] = {}
    for title, root in roms:
        try:
            root = Path(root)
            man_path = root / "rom.manifest"
            man = json.loads(man_path.read_text(encoding="utf-8-sig")) if man_path.is_file() else {}
            if not isinstance(man, dict):
                man = {}
        except (OSError, ValueError):
            man = {}
        declared = _entries_from_manifest(man)
        for ent in declared:
            name = str(ent.get("name") or "").strip().lower()
            if not NAME_RE.match(name) or name in RESERVED or name in SHELL_WORDS or name in found:
                continue
            script = _safe_script(root, ent.get("script"))
            if script is None:
                continue
            found[name] = {
                "name": name, "script": script, "root": root.resolve(), "rom": str(title),
                "description": str(ent.get("description") or f"{title} command line")[:160],
                "usage": str(ent.get("usage") or f"{name} --help")[:120],
                "kind": "datbox" if name == "dbx" else "rom",
            }
        # Built-in fallback: DATBOX ships dbx.py at its root even before its manifest declares it.
        rid = str(man.get("id") or man.get("sku") or "").strip().lower()
        is_datbox = rid in DATBOX_IDS or root.name.lower() in DATBOX_IDS
        if is_datbox and "dbx" not in found and not any(str(e.get("name") or "").lower() == "dbx" for e in declared):
            script = _safe_script(root, "dbx.py")
            if script is not None:
                found["dbx"] = {
                    "name": "dbx", "script": script, "root": root.resolve(), "rom": str(title),
                    "description": "DATBOX decks, bins, cards and notes",
                    "usage": "dbx decks · dbx find <text> · dbx show <card>",
                    "kind": "datbox",
                }
    # Built-in host driver: Rosewood OS Drive-with-Grok CLI (tools/drive.py).
    if host_root is not None and "drive" not in found:
        try:
            hroot = Path(host_root).resolve()
            dscript = _safe_script(hroot, "tools/drive.py")
            if dscript is not None:
                found["drive"] = {
                    "name": "drive", "script": dscript, "root": hroot, "rom": "Rosewood OS",
                    "description": "Drive Rosewood OS windows, ROMs, layout, and manuals",
                    "usage": "drive status · drive roms · drive fullscreen <rom> · drive tile <a> <b>",
                    "kind": "host",
                    "reads": ["status", "roms", "manual", "grokchat", "help"],
                }
        except OSError:
            pass
    return [found[k] for k in sorted(found)]


def public_list(clis: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [{"name": c["name"], "rom": c["rom"], "description": c["description"], "usage": c["usage"]} for c in clis]


def split_line(line: Any) -> tuple[list[str] | None, str]:
    """(tokens, error). Refuses non-strings, null bytes, shell operators, oversize lines, bad quotes."""
    if not isinstance(line, str):
        return None, "type a ROM CLI command, for example: dbx decks"
    if "\x00" in line:
        return None, "that command contains a character Mira will not pass on"
    s = line.strip()
    if not s:
        return None, "type a ROM CLI command, for example: dbx decks"
    if len(s) > MAX_LINE:
        return None, "that command is too long for Mira"
    for tok in SHELL_TOKENS:
        if tok in s:
            shown = {"\n": "a line break", "\r": "a line break"}.get(tok, tok)
            return None, f"Mira does not use a shell, so {shown} is not allowed here"
    try:
        toks = shlex.split(s, posix=True)
    except ValueError:
        return None, "a quote is left open · close it and try again"
    if not toks:
        return None, "type a ROM CLI command, for example: dbx decks"
    if len(toks) > MAX_ARGS:
        return None, "too many arguments for one command"
    return toks, ""


def _clean_output(data: bytes) -> tuple[str, bool]:
    cut = len(data) > MAX_OUTPUT
    text = data[:MAX_OUTPUT].decode("utf-8", errors="replace")
    text = ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    return text.rstrip("\n"), cut


def run(line: Any, clis: list[dict[str, Any]], app_data: Path | None = None,
        runner: Callable[..., subprocess.CompletedProcess] | None = None,
        lock_dir: Path | None = None,
        extra_env: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
    """Run one typed Mira line against the registered ROM CLIs. Returns (http status, payload)."""
    toks, err = split_line(line)
    if toks is None:
        return 400, {"ok": False, "blocked": True, "error": err}
    name = toks[0].lower()
    args = toks[1:]
    if name in ("cli", "clis"):
        if not args or args == ["list"]:
            return 200, {"ok": True, "list": True, "clis": public_list(clis)}
        return 400, {"ok": False, "error": "try: cli list"}
    cli = next((c for c in clis if c["name"] == name), None)
    if cli is None or name in SHELL_WORDS:
        if name in SHELL_WORDS or name in RESERVED:
            msg = f"{toks[0]} is not something Mira runs · Mira only runs registered ROM CLIs, never your system shell · try cli list"
        else:
            msg = f"{toks[0]} is not a registered ROM CLI · Mira only runs registered ROM CLIs, never your system shell · try cli list"
        return 403, {"ok": False, "blocked": True, "error": msg}
    # Re-check at run time: the script must still resolve inside its ROM folder.
    script = _safe_script(cli["root"], os.path.relpath(cli["script"], cli["root"]))
    if script is None or script != cli["script"]:
        return 403, {"ok": False, "blocked": True, "error": f"{name} is not available right now"}
    if is_write(cli, args) and writes_locked(lock_dir):
        return 423, {"ok": False, "locked": True, "name": name, "error": LOCKED_MSG}
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["NO_COLOR"] = "1"
    env.pop("DBX_LAN_FILE", None)
    if extra_env:
        for ek, ev in extra_env.items():
            if ev is not None:
                env[str(ek)] = str(ev)
    if cli["kind"] == "datbox" and not env.get("DBX_STORE"):
        env["DBX_STORE"] = str(datbox_store(cli["root"], app_data))
    argv = [sys.executable, str(script), *args]
    run_fn = runner or subprocess.run
    if not _SLOTS.acquire(timeout=2):
        return 429, {"ok": False, "error": "Mira is still busy with other ROM CLI commands · try again in a moment"}
    try:
        proc = run_fn(
            argv, shell=False, cwd=str(cli["root"]), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as e:
        partial, _ = _clean_output(e.output or b"")
        return 200, {"ok": False, "name": name, "code": None, "output": partial, "timedOut": True,
                     "error": f"{name} took longer than {int(TIMEOUT_S)} seconds and was stopped"}
    except OSError as e:
        return 500, {"ok": False, "name": name, "error": f"{name} could not start ({type(e).__name__})"}
    finally:
        _SLOTS.release()
    out, cut = _clean_output(proc.stdout or b"")
    return 200, {"ok": proc.returncode == 0, "name": name, "code": proc.returncode, "output": out,
                 "truncated": cut, "error": "" if proc.returncode == 0 else f"{name} finished with code {proc.returncode}"}


# ---------- optional write lock ----------
# An optional passphrase that gates *mutating* ROM CLI commands. Reads always run.
# Only a salted PBKDF2-SHA256 hash is stored, in <data dir>/mira-lock.local (chmod 600).
# The unlocked state lives in memory only, so a server restart locks writes again.

LOCK_FILE_NAME = "mira-lock.local"
PBKDF2_ITER = 310_000
MIN_PASS = 4
MAX_PASS = 256
LOCKED_MSG = "Write lock active — run 'unlock' to enter your Mira passphrase."

DBX_READ = {"decks", "ls", "tree", "find", "show", "backlinks", "here", "loose-ends", "list", "bins", "houses",
            "search", "status", "stats", "help"}
_GLOBAL_VALUE_FLAGS = {"--deck", "--by", "--as", "--url"}
GENERIC_READ = {"list", "ls", "show", "find", "search", "status", "stats", "decks", "bins", "houses", "help",
                "tree", "here", "backlinks", "get", "read", "info"}

_LOCK = threading.Lock()
_UNLOCKED = False
_FAILS: list[float] = []


def lock_path(data_dir: Path) -> Path:
    return Path(data_dir) / LOCK_FILE_NAME


def _read_lock(data_dir: Path) -> dict[str, Any] | None:
    try:
        rec = json.loads(lock_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(rec, dict) and rec.get("salt") and rec.get("hash"):
        return rec
    return None


def lock_configured(data_dir: Path) -> bool:
    return _read_lock(data_dir) is not None


def lock_status(data_dir: Path) -> dict[str, Any]:
    configured = lock_configured(data_dir)
    with _LOCK:
        unlocked = _UNLOCKED
    return {"ok": True, "configured": configured, "locked": configured and not unlocked}


def _hash(passphrase: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iterations).hex()


def _verify(data_dir: Path, passphrase: Any) -> bool:
    rec = _read_lock(data_dir)
    if rec is None or not isinstance(passphrase, str):
        return False
    try:
        salt = bytes.fromhex(str(rec["salt"]))
        iterations = int(rec.get("iterations") or PBKDF2_ITER)
    except ValueError:
        return False
    return hmac.compare_digest(_hash(passphrase, salt, iterations), str(rec["hash"]))


def _throttled() -> bool:
    now = time.time()
    with _LOCK:
        _FAILS[:] = [t for t in _FAILS if now - t < 60]
        return len(_FAILS) >= 8


def _note_fail() -> None:
    with _LOCK:
        _FAILS.append(time.time())


def _check(data_dir: Path, passphrase: Any) -> tuple[int, dict[str, Any]] | None:
    if _throttled():
        return 429, {"ok": False, "error": "too many wrong tries · wait a minute and try again"}
    if not _verify(data_dir, passphrase):
        _note_fail()
        return 403, {"ok": False, "wrong": True, "error": "that passphrase did not match"}
    return None


def lock_action(action: Any, passphrase: Any, data_dir: Path, confirm: Any = None) -> tuple[int, dict[str, Any]]:
    """lock set / unlock / lock / lock off. Never returns or logs the passphrase."""
    global _UNLOCKED
    action = str(action or "").strip().lower()
    configured = lock_configured(data_dir)
    if action == "status":
        return 200, lock_status(data_dir)
    if action == "set":
        if configured:
            return 409, {"ok": False, "error": "a Mira write passphrase is already set · use lock off to remove it"}
        if not isinstance(passphrase, str) or len(passphrase) < MIN_PASS or len(passphrase) > MAX_PASS:
            return 400, {"ok": False, "error": f"use a passphrase of {MIN_PASS} to {MAX_PASS} characters"}
        if confirm is not None and confirm != passphrase:
            return 400, {"ok": False, "error": "the two passphrases did not match"}
        salt = secrets.token_bytes(16)
        rec = {"v": 1, "kdf": "pbkdf2-sha256", "iterations": PBKDF2_ITER, "salt": salt.hex(),
               "hash": _hash(passphrase, salt, PBKDF2_ITER)}
        path = lock_path(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        with _LOCK:
            _UNLOCKED = False
        return 200, {"ok": True, "configured": True, "locked": True,
                     "message": "write passphrase set · ROM CLI writes are locked until you run unlock"}
    if action == "unlock":
        if not configured:
            return 200, {"ok": True, "configured": False, "locked": False,
                         "message": "no write passphrase is set · writes are open · run lock set to add one"}
        bad = _check(data_dir, passphrase)
        if bad:
            return bad
        with _LOCK:
            _UNLOCKED = True
        return 200, {"ok": True, "configured": True, "locked": False,
                     "message": "unlocked · ROM CLI writes are open for this session"}
    if action == "lock":
        with _LOCK:
            _UNLOCKED = False
        if not configured:
            return 200, {"ok": True, "configured": False, "locked": False,
                         "message": "no write passphrase is set · run lock set to add one"}
        return 200, {"ok": True, "configured": True, "locked": True, "message": "locked · ROM CLI writes need unlock"}
    if action == "off":
        if not configured:
            return 200, {"ok": True, "configured": False, "locked": False, "message": "no write passphrase is set"}
        bad = _check(data_dir, passphrase)
        if bad:
            return bad
        try:
            lock_path(data_dir).unlink()
        except OSError:
            return 500, {"ok": False, "error": "could not remove the write passphrase"}
        with _LOCK:
            _UNLOCKED = False
        return 200, {"ok": True, "configured": False, "locked": False,
                     "message": "write passphrase removed · writes work without unlocking"}
    return 400, {"ok": False, "error": "try: lock set · unlock · lock · lock off"}


def _positionals(args: list[str]) -> list[str]:
    out: list[str] = []
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in _GLOBAL_VALUE_FLAGS:
            skip = True
            continue
        if a.startswith("-") and a != "-":
            continue
        out.append(a)
    return out


def is_write(cli: dict[str, Any], args: list[str]) -> bool:
    """True when this ROM CLI invocation may change data. Unknown subcommands count as writes."""
    if any(a in ("-h", "--help") for a in args):
        return False
    pos = _positionals(args)
    if not pos:
        return False
    sub = pos[0].lower()
    if cli.get("kind") == "datbox":
        if sub in DBX_READ:
            return False
        if sub == "view":
            return len(pos) > 1 and pos[1].lower() != "show"
        if sub == "md":
            return len(pos) > 1 and pos[1].lower() != "show"
        return True
    reads = cli.get("reads")
    if isinstance(reads, (list, tuple, set)):
        return sub not in {str(x).lower() for x in reads}
    return sub not in GENERIC_READ


def writes_locked(data_dir: Path | None) -> bool:
    if data_dir is None or not lock_configured(data_dir):
        return False
    with _LOCK:
        return not _UNLOCKED


def origin_ok(headers: Any) -> bool:
    """Same-origin check: a browser Origin / Referer, when present, must match this desk's Host."""
    host = str(headers.get("Host") or "").strip().lower()
    site = str(headers.get("Sec-Fetch-Site") or "").strip().lower()
    if site and site not in ("same-origin", "none"):
        return False
    for key in ("Origin", "Referer"):
        val = str(headers.get(key) or "").strip()
        if not val:
            continue
        if val.lower() == "null":
            return False
        try:
            parts = urlsplit(val)
        except ValueError:
            return False
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.netloc.lower() != host:
            return False
    return True
