"""Full restart of the Rosewood Surface process after an update."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

RESTART_EXIT = 75
BOOT_ID = uuid.uuid4().hex
LOCK = threading.Lock()
STATE = {"pending": False, "error": "", "active": False}
HTTPD: Any = None
NOWIN = 0x08000000 if sys.platform == "win32" else 0
SHELL_FILES = ("main.js", "preload.js", "guest-preload.js", "icon.png")


def read_git_version(root: Path) -> str:
    """Read HEAD without starting git: health checks call this often."""
    try:
        git = root / ".git"
        if git.is_file():
            line = git.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir:"):
                return ""
            git = Path(line.split(":", 1)[1].strip())
            if not git.is_absolute():
                git = (root / git).resolve()
        common = git
        if (git / "commondir").is_file():
            common = Path((git / "commondir").read_text(encoding="utf-8").strip())
            if not common.is_absolute():
                common = (git / common).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head[:12]
        ref = head.split(":", 1)[1].strip()
        for base in (git, common):
            p = base / ref
            if p.is_file():
                return p.read_text(encoding="utf-8").strip()[:12]
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                if line.endswith(" " + ref):
                    return line.split(" ", 1)[0][:12]
    except OSError:
        pass
    return ""


def atomic_write(path: Path, data: bytes) -> None:
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(prefix=".rosewood-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def owned_pidfile(root: Path) -> str:
    """Return the launcher's pidfile only when it names this process."""
    candidates = []
    if os.environ.get("SURFACE_PIDFILE"):
        candidates.append(Path(os.environ["SURFACE_PIDFILE"]))
    candidates.append(root / "surface-official.pid")
    for p in candidates:
        try:
            if p.read_text(encoding="utf-8").strip() == str(os.getpid()):
                return str(p)
        except OSError:
            pass
    return ""


def write_pidfile(pidfile: str, old: int, new: int) -> None:
    if not pidfile:
        return
    p = Path(pidfile)
    try:
        current = p.read_text(encoding="utf-8").strip() if p.exists() else ""
        if current in ("", str(old), str(new)):
            atomic_write(p, (str(new) + "\n").encode("ascii"))
    except OSError as exc:
        print("Could not update Rosewood pidfile: " + type(exc).__name__, file=sys.stderr, flush=True)


def finish_handoff(data: Path, port: int) -> None:
    """The replacement process takes over only the pidfile belonging to the previous server."""
    p = Path(data) / "restart-handoff.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    try:
        if int(doc.get("port") or 0) == int(port):
            if time.time() - float(doc.get("time") or 0) < 120:
                write_pidfile(str(doc.get("pidfile") or ""), int(doc["old_pid"]), os.getpid())
            p.unlink()
    except (OSError, ValueError, KeyError, TypeError):
        pass


def wait_for_exit(pid: int, timeout: float = 30.0) -> bool:
    if os.name == "nt":
        # os.kill(pid, 0) terminates a Windows process; use the waiting API instead.
        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return True
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), int(timeout * 1000)) == 0
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        time.sleep(0.1)
    return False


def relaunch_helper(spec: dict[str, Any]) -> int:
    old = int(spec["pid"])
    if not wait_for_exit(old):
        print("Rosewood restart stopped: the previous server did not exit.", file=sys.stderr, flush=True)
        return 1
    child = subprocess.Popen([sys.executable, spec["server"], *spec.get("args", [])],
                             cwd=spec["cwd"], env=dict(os.environ), stdin=subprocess.DEVNULL,
                             creationflags=NOWIN)
    write_pidfile(spec.get("pidfile", ""), old, child.pid)
    return 0


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.15):
            return True
    except OSError:
        return False


def stop_roms(s: Any) -> None:
    """Stop ROM servers owned by the desk. Reopening the saved windows starts new ones."""
    ports = []
    with s.LOCK:
        items = list(s.STARTED.items())
    for port, pid in items:
        if s._launcher_window_uses(port):
            with s.LOCK:
                s.STARTED.pop(port, None)
            continue
        s._kill_tree(pid)
        ports.append(port)
        with s.LOCK:
            if s.STARTED.get(port) == pid:
                s.STARTED.pop(port, None)
        s._log(f"restart: stopped rom server port={port} pid={pid}")
    engine = getattr(s.dictation, "_PROC", {}).get("p")
    if engine is not None and engine.poll() is None:
        try:
            engine.terminate()
            engine.wait(timeout=2)
        except Exception:
            try:
                engine.kill()
            except Exception:
                pass
    end = time.time() + 3
    while ports and time.time() < end:
        ports = [p for p in ports if port_open(p)]
        if ports:
            time.sleep(0.1)
    for port in ports:
        # Only escalate processes started by this desk; reap them below as well.
        for old_port, pid in items:
            if old_port == port and os.name != "nt":
                try:
                    if os.getpgid(pid) == pid:
                        os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass
    for _, pid in items:
        if os.name != "nt":
            try:
                os.waitpid(pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
    with s.LOCK:
        s.OPEN.clear()


def preflight(s: Any) -> str:
    server = Path(s.__file__).resolve()
    try:
        root = server.parent.parent
        paths = list((root / "rom-surface").glob("*.py"))
        for p in paths:
            compile(p.read_bytes(), str(p), "exec")
    except (OSError, SyntaxError, ValueError) as exc:
        name = Path(getattr(exc, "filename", None) or server).name
        return f"Rosewood could not restart because {name} cannot be loaded ({type(exc).__name__}). The previous server is still running."
    return ""


def schedule(s: Any, delay: float = 0.7) -> tuple[int, dict[str, Any]]:
    with LOCK:
        if STATE["pending"]:
            return 202, {"ok": True, "restarting": True, "boot_id": BOOT_ID}
        if not STATE["active"]:
            return 409, {"ok": False, "restarting": False,
                         "error": "This Rosewood server cannot restart itself. Start Rosewood again from its launcher."}
        err = preflight(s)
        if err:
            STATE["error"] = err
            return 409, {"ok": False, "restarting": False, "error": err}
        STATE["pending"] = True
        STATE["error"] = ""
        t = threading.Thread(target=perform, args=(s, delay), name="rosewood-restart", daemon=True)
        t.start()
    return 202, {"ok": True, "restarting": True, "boot_id": BOOT_ID}


def detached_helper(spec: dict[str, Any], module: Path) -> subprocess.Popen:
    cmd = [sys.executable, str(module), "--relaunch", json.dumps(spec)]
    kw: dict[str, Any] = {"cwd": spec["cwd"], "env": dict(os.environ), "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = (NOWIN | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200))
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(cmd, **kw)


def perform(s: Any, delay: float = 0.7) -> None:
    time.sleep(delay)
    server = Path(s.__file__).resolve()
    root = server.parent.parent
    pidfile = owned_pidfile(root)
    supervisor = os.environ.get("ROSEWOOD_SUPERVISOR", "")
    args = list(sys.argv[1:])
    try:
        # Serialize with a download so the next process never starts halfway through a pull.
        with s._OS_UPDATE_LOCK:
            pass
        s._log("desk server restarting for update")
        try:
            sync_registered_shells(s)
        except Exception as exc:
            s._log("desktop shell update failed: " + type(exc).__name__)
        os.environ["SURFACE_PORT"] = str(s.DESK_PORT)
        if pidfile:
            os.environ["SURFACE_PIDFILE"] = pidfile
            handoff = Path(s.DATA) / "restart-handoff.json"
            handoff.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(handoff, json.dumps({"pidfile": pidfile, "old_pid": os.getpid(),
                                              "port": s.DESK_PORT, "time": time.time()}).encode("utf-8"))
        os.environ["ROSEWOOD_RESTARTED"] = "1"
        use_supervisor = supervisor == "standalone" or (supervisor == "desktop" and os.name == "nt")
        if not use_supervisor and os.name == "nt":
            # Start the helper before closing the server, so a launch failure leaves the desk usable.
            spec = {"pid": os.getpid(), "server": str(server), "args": args,
                    "cwd": str(server.parent), "pidfile": pidfile}
            detached_helper(spec, Path(__file__).resolve())
        if HTTPD is not None:
            HTTPD.shutdown()
            HTTPD.server_close()
        stop_roms(s)
        sys.stdout.flush()
        sys.stderr.flush()
        if use_supervisor:
            os._exit(RESTART_EXIT)
        if os.name == "nt":
            os._exit(0)
        os.chdir(str(server.parent))
        write_pidfile(pidfile, os.getpid(), os.getpid())
        os.execv(sys.executable, [sys.executable, str(server), *args])
    except Exception as exc:
        STATE["pending"] = False
        STATE["error"] = f"Rosewood could not restart ({type(exc).__name__})."
        s._log(STATE["error"])
        raise


# ---------- separately installed desktop shells ----------
def desktop_fingerprint(folder: Path) -> str:
    h = hashlib.sha256()
    for name in SHELL_FILES:
        h.update(name.encode() + b"\0")
        try:
            h.update((folder / name).read_bytes())
        except OSError:
            pass
    return h.hexdigest()


def registry_path(s: Any) -> Path:
    return Path(s.DATA) / "desktop-shells.json"


def register_shell(s: Any, folder: str) -> bool:
    try:
        p = Path(folder).resolve()
        pkg = json.loads((p / "package.json").read_text(encoding="utf-8"))
        if pkg.get("name") != "rosewood-electron-shell" or not (p / "main.js").is_file():
            return False
    except (OSError, ValueError, AttributeError):
        return False
    if p == (Path(s.__file__).resolve().parent.parent / "desktop-shell").resolve():
        return True
    reg = registry_path(s)
    try:
        data = json.loads(reg.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    if str(p) not in data:
        data[str(p)] = {"hashes": {n: file_hash(p / n) for n in SHELL_FILES}}
        reg.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(reg, json.dumps(data, indent=2).encode("utf-8"))
    return True


def file_hash(p: Path) -> str:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return ""


def sync_shell(source: Path, target: Path, baseline: dict[str, str] | None = None,
               root: Path | None = None, dry_run: bool = False) -> list[str]:
    """Update a separate shell copy, preserving its launcher and browser profile.
    All files are checked before any are written; local edits block the copy."""
    if source.resolve() == target.resolve():
        return []
    changes = []
    for name in SHELL_FILES:
        src, dst = source / name, target / name
        if not src.is_file():
            continue
        new = src.read_bytes()
        old = dst.read_bytes() if dst.is_file() else None
        if old == new:
            continue
        if old is not None:
            known = False
            digest = hashlib.sha256(old).hexdigest()
            if baseline and baseline.get(name) == digest:
                known = True
            if not known and root is not None:
                known = in_git_history(root, "desktop-shell/" + name, old)
            if not known:
                raise ValueError(f"local edits in {name}")
        changes.append((name, old, new))
    if not changes:
        return []
    if dry_run:
        return [name for name, _, _ in changes]
    backup = target / ".rosewood-shell-backup"
    backup.mkdir(exist_ok=True)
    written = []
    try:
        for name, old, new in changes:
            if old is not None:
                (backup / name).write_bytes(old)
            atomic_write(target / name, new)
            written.append((name, old))
    except OSError:
        for name, old in reversed(written):
            if old is not None:
                atomic_write(target / name, old)
            else:
                (target / name).unlink(missing_ok=True)
        raise
    return [name for name, _, _ in changes]


def in_git_history(root: Path, rel: str, content: bytes) -> bool:
    try:
        head = subprocess.run(["git", "-C", str(root), "hash-object", "--stdin"], input=content,
                              capture_output=True, timeout=5, creationflags=NOWIN)
        if head.returncode:
            return False
        blob = head.stdout.decode().strip()
        log = subprocess.run(["git", "-C", str(root), "log", "--format=", "--raw", "--no-abbrev", "-n", "100", "--", rel],
                             capture_output=True, text=True, timeout=10, creationflags=NOWIN)
        for line in log.stdout.splitlines():
            if line.startswith(":") and "\t" in line:
                fields = line.split("\t", 1)[0].split()
                if blob in fields[2:4]:
                    return True
        # The current working tree is handled by the equality check in sync_shell.
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def sync_registered_shells(s: Any) -> None:
    root = Path(s.__file__).resolve().parent.parent
    reg = registry_path(s)
    try:
        data = json.loads(reg.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}

    for target_s in list(data):
        target = Path(target_s)
        try:
            changed = sync_shell(root / "desktop-shell", target, (data[target_s] or {}).get("hashes"), root)
            if changed:
                data[target_s] = {"hashes": {n: file_hash(target / n) for n in SHELL_FILES}}
                s._log("desktop shell updated: " + ", ".join(changed))
        except (OSError, ValueError) as exc:
            s._log("desktop shell kept as installed: " + str(exc))
    if data:
        atomic_write(reg, json.dumps(data, indent=2).encode("utf-8"))
    migrate_legacy_shells(s)


# Older portable copies shipped before desktop shells registered with the server.
LEGACY_SHELL = {
    "main.js": {"28c4f293b651590964edc68a6ce1d48716d6e6880d32fa860f6ad86008382aa8"},
    "preload.js": {"204bb02b8ca3fc858763a9294016b0ac81cd55c7c2b313e99365a605d1b76326"},
    "guest-preload.js": {"7430fd94e3f35582bc417104ae955ac0665bdda10ac2b5e4405a9880c1931d78"},
}


SHELL_VALUE_OPTIONS = ("url", "rosewood-dir", "port", "grok-url", "browser-home", "user-data", "verify")


def _absolute(value: str, cwd: Path) -> Path:
    p = Path(value).expanduser()
    return (p if p.is_absolute() else cwd / p).resolve()


def _shell_folder(value: str | Path, cwd: Path) -> Path | None:
    """Return the Rosewood desktop shell folder named by a process argument or path."""
    if not value:
        return None
    try:
        text = str(value)
        if "://" in text:
            return None
        p = _absolute(text, cwd)
        if p.name == "main.js" and p.is_file():
            p = p.parent
        if not (p / "main.js").is_file() or not (p / "inject" / "canvas-shell.js").is_file():
            return None
        pkg = json.loads((p / "package.json").read_text(encoding="utf-8"))
        if isinstance(pkg, dict) and pkg.get("name") == "rosewood-electron-shell":
            return p
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def parse_linux_cmdline(data: bytes, exe: str = "", known: list[str] | None = None) -> tuple[list[str], bool]:
    """Read /proc cmdline: normal NUL-separated arguments, or Electron's rewritten single string."""
    parts = [x.decode("utf-8", "surrogateescape") for x in data.split(b"\0") if x]
    if len(parts) != 1:
        return parts, False
    text = parts[0]
    if exe and text == exe:
        return parts, False
    if not any(c.isspace() for c in text):
        return parts, False
    first = ""
    if exe and text.startswith(exe + " "):
        first = exe
        text = text[len(exe):]
    # Preserve paths with spaces when the process itself or its children report them.
    paths = sorted({p for p in (known or []) if p and any(c.isspace() for c in p)},
                   key=len, reverse=True)
    for i, path in enumerate(paths):
        text = re.sub(r"(?<![^ ])" + re.escape(path) + r"(?= |$)",
                      lambda m, i=i: "\ue000" + str(i) + "\ue001", text)
        # Inline values use --option=path.
        text = re.sub(r"(?<==)" + re.escape(path) + r"(?= |$)",
                      lambda m, i=i: "\ue000" + str(i) + "\ue001", text)

    def restore(token: str) -> str:
        return re.sub("\ue000(\\d+)\ue001", lambda m: paths[int(m.group(1))], token)

    tokens = [restore(t) for t in text.split()]
    return ([first] if first else []) + tokens, True


def _sequential_shell_options(args: list[str]) -> tuple[dict[str, Any], list[str]]:
    options: dict[str, Any] = {}
    positional: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            positional.extend(args[i + 1:])
            break
        if a.startswith("--"):
            name, eq, value = a[2:].partition("=")
            if eq:
                options[name] = value
            elif name in SHELL_VALUE_OPTIONS and i + 1 < len(args) and not args[i + 1].startswith("--"):
                i += 1
                options[name] = args[i]
            else:
                options[name] = True
        else:
            positional.append(a)
        i += 1
    return options, positional


def shell_options(argv: list[str], joined: bool, cwd: Path, folder: Path,
                  actual_profile: str = "") -> dict[str, Any]:
    """Recover shell options, including Electron's rewritten switches-before-arguments order."""
    args = argv[1:]
    candidates = [_sequential_shell_options(args)]
    if joined and args and args[0].startswith("--"):
        # Chromium replaces Electron's Linux process title with:
        # executable, all switches, then positional arguments in their original order.
        switches: list[str] = []
        positional: list[str] = []
        grouped = True
        for a in args:
            if a.startswith("--"):
                if positional:
                    grouped = False
                    break
                switches.append(a)
            else:
                positional.append(a)
        if grouped:
            base: dict[str, Any] = {}
            pending: list[str] = []
            for a in switches:
                name, eq, value = a[2:].partition("=")
                if eq:
                    base[name] = value
                elif name in SHELL_VALUE_OPTIONS:
                    pending.append(name)
                else:
                    base[name] = True
            removals: list[int | None] = [None]
            for i, value in enumerate(positional):
                if _shell_folder(value, cwd) == folder:
                    removals.append(i)
            for remove in removals:
                values = [v for i, v in enumerate(positional) if i != remove]
                options = dict(base)
                for i, name in enumerate(pending):
                    options[name] = values[i] if i < len(values) else True
                candidates.append((options, values[len(pending):]))

    def score(candidate: tuple[dict[str, Any], list[str]]) -> int:
        options, positional = candidate
        result = 0
        for name in ("url", "grok-url", "browser-home"):
            if name in options:
                value = options[name]
                result += 6 if isinstance(value, str) and value.startswith(("http://", "https://")) else -12
        for name in SHELL_VALUE_OPTIONS:
            if options.get(name) is True:
                result -= 4
        if "user-data" in options and isinstance(options["user-data"], str):
            value = options["user-data"]
            if actual_profile:
                result += 12 if _absolute(value, cwd) == _absolute(actual_profile, cwd) else -12
            elif _shell_folder(value, cwd) == folder:
                result -= 3
        if "port" in options and not str(options["port"]).isdigit():
            result -= 8
        extras = [p for p in positional if _shell_folder(p, cwd) != folder]
        result -= 3 * len(extras)
        return result

    best = candidates[0]
    best_score = score(best)
    for candidate in candidates[1:]:
        candidate_score = score(candidate)
        if candidate_score > best_score:
            best, best_score = candidate, candidate_score
    return best[0]


def _child_switch(data: bytes, name: str) -> str:
    parts = [x.decode("utf-8", "surrogateescape") for x in data.split(b"\0") if x]
    prefix = "--" + name + "="
    if len(parts) > 1:
        for part in parts[1:]:
            if part.startswith(prefix):
                return part[len(prefix):]
        return ""
    text = parts[0] if parts else ""
    match = re.search(r"(?:^| )" + re.escape(prefix), text)
    if not match:
        return ""
    rest = text[match.end():]
    end = re.search(r" --[A-Za-z0-9_-]+(?:=| |$)", rest)
    return rest[:end.start()] if end else rest


def _valid_env_key(key: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key))


def _read_env(entry: Path) -> dict[str, str]:
    result = {}
    for item in (entry / "environ").read_bytes().split(b"\0"):
        if b"=" in item:
            key, value = item.split(b"=", 1)
            k = key.decode("utf-8", "surrogateescape")
            if _valid_env_key(k):
                result[k] = value.decode("utf-8", "surrogateescape")
    return result


def _connected_ports(proc: Path, pids: list[int]) -> set[int]:
    """Local desktop ports that this process tree is currently connected to."""
    inodes: set[str] = set()
    for pid in pids:
        try:
            for fd in (proc / str(pid) / "fd").iterdir():
                try:
                    link = os.readlink(fd)
                except OSError:
                    continue
                if link.startswith("socket:[") and link.endswith("]"):
                    inodes.add(link[8:-1])
        except OSError:
            continue
    ports: set[int] = set()
    if not inodes or not pids:
        return ports
    for table in ("tcp", "tcp6"):
        try:
            lines = (proc / str(pids[0]) / "net" / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            cols = line.split()
            if len(cols) > 9 and cols[9] in inodes and cols[3] == "01":
                host, _, remote = cols[2].rpartition(":")
                # IPv4 loopback, or IPv6 loopback / IPv4-mapped loopback.
                if host in ("0100007F", "00000000000000000000000001000000",
                            "0000000000000000FFFF00000100007F") or host.endswith("7F") and len(host) == 8:
                    try:
                        ports.add(int(remote, 16))
                    except ValueError:
                        pass
    return ports


def running_legacy_shells(port: int, proc: Path = Path("/proc")) -> list[dict[str, Any]]:
    """Find older portable Electron shells connected to this server (Linux)."""
    found: list[dict[str, Any]] = []
    if not sys.platform.startswith("linux"):
        return found
    try:
        entries = list(proc.iterdir())
    except OSError:
        return found

    commands: dict[int, bytes] = {}
    parents: dict[int, int] = {}
    children: dict[int, list[int]] = {}
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            pid = int(entry.name)
            commands[pid] = (entry / "cmdline").read_bytes()
            try:
                parent = int((entry / "stat").read_text(errors="replace").rsplit(") ", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                parent = 0
            parents[pid] = parent
            children.setdefault(parent, []).append(pid)
        except OSError:
            continue

    from urllib.parse import urlsplit
    for pid, data in commands.items():
        if not data:
            continue
        entry = proc / str(pid)
        try:
            raw_parts = [x for x in data.split(b"\0") if x]
            if any(part.startswith(b"--type=") for part in raw_parts):
                continue
            if len(raw_parts) == 1 and re.search(rb"(?:^| )--type=", raw_parts[0]):
                continue
            exe = os.readlink(str(entry / "exe"))
            exe_path = Path(exe[:-10] if exe.endswith(" (deleted)") else exe)
            name = exe_path.name.lower()

            tree = [pid]
            for current in tree:
                for child in children.get(current, []):
                    if child not in tree:
                        tree.append(child)
            app_path = ""
            actual_profile = ""
            for child in tree[1:]:
                child_cmd = commands.get(child, b"")
                # Only Electron's own renderer/utility processes describe its app and profile.
                is_child = (any(p.startswith(b"--type=") for p in child_cmd.split(b"\0"))
                            or (len([p for p in child_cmd.split(b"\0") if p]) == 1 and b" --type=" in child_cmd))
                if not is_child:
                    continue
                if not app_path:
                    app_path = _child_switch(child_cmd, "app-path")
                if not actual_profile:
                    actual_profile = _child_switch(child_cmd, "user-data-dir")
                if app_path and actual_profile:
                    break

            known_electron = bool(re.fullmatch(r"electron(?:[-.]?\d+)?|rosewoodelectron", name))
            if not known_electron:
                # A renamed Electron binary is still recognizable through its own renderer.
                same_binary = False
                if app_path:
                    for child in tree[1:]:
                        try:
                            if os.readlink(str(proc / str(child) / "exe")) == exe:
                                same_binary = True
                                break
                        except OSError:
                            pass
                if not same_binary:
                    continue
            if not actual_profile:
                # The browser process keeps its persistent partition open.
                try:
                    profiles = set()
                    for fd in (entry / 'fd').iterdir():
                        try:
                            link = os.readlink(fd)
                        except OSError:
                            continue
                        marker = '/Partitions/rosewood/'
                        if marker in link and link.startswith('/'):
                            profiles.add(link.split(marker, 1)[0])
                    if len(profiles) == 1:
                        actual_profile = profiles.pop()
                except OSError:
                    pass
            cwd = (entry / "cwd").resolve()
            env = dict(x.split("=", 1) for x in (entry / "environ").read_bytes()
                       .decode("utf-8", "surrogateescape").split("\0") if "=" in x)
            # Electron can erase its original environment when rewriting its process title.
            # Its renderer processes and surviving launcher may still expose some of it.
            shell_env = {k: v for k, v in env.items() if _valid_env_key(k)}
            for related in tree[1:]:
                child_cmd = commands.get(related, b"")
                if b"--type=" not in child_cmd:
                    continue
                try:
                    for k, v in _read_env(proc / str(related)).items():
                        if k not in shell_env:
                            shell_env[k] = v
                except OSError:
                    pass
            env = dict(os.environ)
            env.pop("ROSEWOOD_URL", None)
            env.update(shell_env)
            if not shell_env.get("ROSEWOOD_URL"):
                # A surviving launcher (for example npm) may retain the launch environment.
                parent = parents.get(pid, 0)
                if parent > 1 and parent in commands:
                    try:
                        launcher_exe = Path(os.readlink(str(proc / str(parent) / "exe"))).name
                        if launcher_exe in ("node", "nodejs", "bash", "sh", "dash", "npm"):
                            launcher_env = _read_env(proc / str(parent))
                            if launcher_env.get("ROSEWOOD_URL"):
                                env["ROSEWOOD_URL"] = launcher_env["ROSEWOOD_URL"]
                    except OSError:
                        pass
            known = [str(cwd), app_path, actual_profile, env.get("ROSEWOOD_SHELL_USER_DATA", ""),
                     env.get("ROSEWOOD_DIR", "")]
            for path in (str(cwd), app_path):
                if path:
                    known.append(str(Path(path) / "main.js"))
            argv, joined = parse_linux_cmdline(data, str(exe_path), known)
            if not argv:
                continue

            folder = None
            if app_path:
                folder = _shell_folder(app_path, cwd)
                if folder is None:
                    continue  # This Electron process is running a different application.
            if folder is None:
                ignored = set()
                rest = argv[1:]
                rewritten = joined and bool(rest) and rest[0].startswith("--")
                if not rewritten:
                    initial, _ = _sequential_shell_options(rest)
                    ignored = {initial.get(k) for k in ("user-data", "rosewood-dir", "verify")
                               if isinstance(initial.get(k), str)}
                else:
                    for a in rest:
                        name, eq, value = a.partition("=")
                        if eq and name in ("--user-data", "--rosewood-dir", "--verify"):
                            ignored.add(value)
                for a in argv[1:]:
                    if a.startswith("--") or a in ignored:
                        continue
                    folder = _shell_folder(a, cwd)
                    if folder is not None:
                        break
            if folder is None and not joined:
                # An explicit different application must not be mistaken for the shell in cwd.
                _, positional = _sequential_shell_options(argv[1:])
                if any(_absolute(p, cwd).exists() for p in positional if "://" not in p):
                    continue
            if folder is None:
                # No usable app argument: the shell may have been started from its own folder.
                folder = _shell_folder(cwd, cwd)
            if folder is None:
                # Portable copies can carry their Electron binary in node_modules.
                # <shell>/node_modules/electron/dist/electron
                if exe_path.parent.name == "dist" and exe_path.parent.parent.name == "electron":
                    modules = exe_path.parent.parent.parent
                    if modules.name == "node_modules":
                        folder = _shell_folder(modules.parent, cwd)
            if folder is None:
                continue

            options = shell_options(argv, joined, cwd, folder, actual_profile)

            # A legacy shell that started this server stops it when the shell exits.
            # Leave that arrangement alone rather than taking both down during migration.
            ancestor = parents.get(os.getpid(), 0)
            seen: set[int] = set()
            owns_server = False
            while ancestor and ancestor not in seen:
                if ancestor == pid:
                    owns_server = True
                    break
                seen.add(ancestor)
                ancestor = parents.get(ancestor, 0)
            if owns_server:
                continue

            url_value = options.get("url")
            url = url_value if isinstance(url_value, str) and url_value else ""
            if not url:
                url = env.get("ROSEWOOD_URL", "")
            if url:
                u = urlsplit(url)
                if u.hostname not in ("127.0.0.1", "localhost", "::1") or u.port != int(port):
                    continue
            else:
                if "--url" in argv or "url" in options:
                    # An explicit but unreadable address is not enough to claim this shell.
                    continue
                if _connected_ports(proc, tree) != {int(port)}:
                    continue
                url = f"http://127.0.0.1:{int(port)}/"

            profile_value = options.get("user-data")
            profile = actual_profile or (profile_value if isinstance(profile_value, str) else "")
            if profile_value is True and not actual_profile:
                continue  # Never replace a shell if its existing profile cannot be recovered.
            profile = profile or env.get("ROSEWOOD_SHELL_USER_DATA", "") or str(folder / ".rosewood-shell-profile")
            profile = str(_absolute(profile, cwd))

            # Relaunch with a canonical argument list. Never pass Electron's rewritten,
            # reordered process title back to it as though it were the original command.
            relaunch = [str(exe_path), str(folder), "--url=" + url]
            for option, value in options.items():
                if option in ("url", "user-data"):
                    continue
                if option in ("rosewood-dir", "verify") and isinstance(value, str) and value:
                    value = str(_absolute(value, cwd))
                relaunch.append("--" + option + ("=" + value if isinstance(value, str) else ""))
            relaunch.append("--user-data=" + profile)

            env["ROSEWOOD_URL"] = url
            found.append({"pid": pid, "folder": folder, "exe": str(exe_path), "argv": relaunch,
                          "env": env, "profile": profile})
        except (OSError, ValueError, RuntimeError):
            continue
    return found


LEGACY_RELAUNCH = r"""
import json, os, signal, subprocess, sys, time
d = json.loads(sys.argv[1])
pid = int(d["pid"])
def alive():
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(") ", 1)[1].split()[0] != "Z"
    except OSError:
        return False
try:
    os.kill(pid, signal.SIGTERM)
except ProcessLookupError:
    pass
end = time.time() + 15
while alive() and time.time() < end:
    time.sleep(.1)
if alive():
    sys.exit(1)
# The replacement shell should open after the updated Surface is listening.
import urllib.request
end = time.time() + 30
while time.time() < end:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % int(d["port"]), timeout=1) as r:
            h = json.loads(r.read().decode())
            if h.get("boot_id") and (d.get("already_listening") or h.get("boot_id") != d["boot"]):
                break
    except Exception:
        pass
    time.sleep(.2)
args = [d["exe"]]
old = d["argv"][1:]
i = 0
while i < len(old):
    a = old[i]
    if a == "--user-data":
        i += 2
        continue
    if not a.startswith("--user-data="):
        args.append(a)
    i += 1
args.append("--user-data=" + d["profile"])
subprocess.Popen(args, cwd=d["folder"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, start_new_session=True)
"""


def migrate_legacy_shells(s: Any, already_listening: bool = False) -> None:
    root = Path(s.__file__).resolve().parent.parent
    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    skipped = False
    for item in running_legacy_shells(s.DESK_PORT):
        target = item["folder"]
        if target.resolve() == (root / "desktop-shell").resolve():
            continue
        try:
            baseline = {}
            for name in SHELL_FILES:
                digest = file_hash(target / name)
                if digest in LEGACY_SHELL.get(name, set()):
                    baseline[name] = digest
            changed = sync_shell(root / "desktop-shell", target, baseline, root, dry_run=not has_display)
            if changed and not has_display:
                # Electron erases its environment, so a replacement needs the server's display.
                skipped = True
                continue
            if not changed:
                continue
            register_shell(s, str(target))
            # Record the installed files as the baseline for subsequent updates.
            reg = registry_path(s)
            data = json.loads(reg.read_text(encoding="utf-8"))
            data[str(target.resolve())] = {"hashes": {n: file_hash(target / n) for n in SHELL_FILES}}
            atomic_write(reg, json.dumps(data, indent=2).encode("utf-8"))
            spec = {"pid": item["pid"], "exe": item["exe"], "argv": item["argv"],
                    "profile": str(Path(item["profile"]).expanduser().resolve()),
                    "folder": str(target), "port": s.DESK_PORT, "boot": BOOT_ID,
                    "already_listening": already_listening}
            subprocess.Popen([sys.executable, "-c", LEGACY_RELAUNCH, json.dumps(spec)],
                             cwd=str(target), env=item["env"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            s._log("older desktop shell updated; restarting it with its existing profile")
        except (OSError, ValueError) as exc:
            s._log("older desktop shell kept as installed: " + str(exc))
    STATE["shell_migration_skipped"] = skipped
    if skipped:
        s._log("shell migration skipped: no display")



def start_legacy_migration(s: Any) -> None:
    """Finish migration when the previous server was too old to replace its desktop shell."""
    if not sys.platform.startswith("linux"):
        return

    def run() -> None:
        try:
            migrate_legacy_shells(s, already_listening=True)
        except Exception as exc:
            s._log("desktop shell update failed: " + type(exc).__name__)

    threading.Thread(target=run, name="rosewood-shell-migration", daemon=True).start()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--relaunch":
        raise SystemExit(relaunch_helper(json.loads(sys.argv[2])))
    raise SystemExit(2)
