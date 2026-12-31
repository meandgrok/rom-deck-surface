"""Full restart of the Rosewood Surface process after an update."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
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
               root: Path | None = None) -> list[str]:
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


def running_legacy_shells(port: int) -> list[dict[str, Any]]:
    """Find older portable Electron shells connected to this server (Linux)."""
    found = []
    if not sys.platform.startswith("linux"):
        return found
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            argv = [x.decode("utf-8", "surrogateescape") for x in (entry / "cmdline").read_bytes().split(b"\0") if x]
            if not argv or any(a.startswith("--type=") for a in argv):
                continue
            exe = os.readlink(str(entry / "exe"))
            if Path(exe).name.lower() not in ("electron", "electron3", "rosewoodelectron"):
                continue
            cwd = (entry / "cwd").resolve()
            if not (cwd / "inject" / "canvas-shell.js").is_file():
                continue
            pkg = json.loads((cwd / "package.json").read_text(encoding="utf-8"))
            if pkg.get("name") != "rosewood-electron-shell":
                continue
            url = ""
            for i, a in enumerate(argv[1:], 1):
                if a == "--url" and i + 1 < len(argv):
                    url = argv[i + 1]
                elif a.startswith("--url="):
                    url = a.split("=", 1)[1]
            env = dict(x.split("=", 1) for x in (entry / "environ").read_bytes().decode("utf-8", "surrogateescape").split("\0") if "=" in x)
            url = url or env.get("ROSEWOOD_URL", "")
            from urllib.parse import urlsplit
            u = urlsplit(url)
            if u.hostname not in ("127.0.0.1", "localhost", "::1") or u.port != int(port):
                continue
            profile = ""
            for i, a in enumerate(argv[1:], 1):
                if a == "--user-data" and i + 1 < len(argv):
                    profile = argv[i + 1]
                elif a.startswith("--user-data="):
                    profile = a.split("=", 1)[1]
            profile = profile or env.get("ROSEWOOD_SHELL_USER_DATA", "") or str(cwd / ".rosewood-shell-profile")
            found.append({"pid": int(entry.name), "folder": cwd, "exe": exe, "argv": argv,
                          "env": env, "profile": profile})
        except (OSError, ValueError):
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
            if h.get("boot_id") and h.get("boot_id") != d["boot"]:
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


def migrate_legacy_shells(s: Any) -> None:
    root = Path(s.__file__).resolve().parent.parent
    for item in running_legacy_shells(s.DESK_PORT):
        target = item["folder"]
        try:
            baseline = {}
            for name in SHELL_FILES:
                digest = file_hash(target / name)
                if digest in LEGACY_SHELL.get(name, set()):
                    baseline[name] = digest
            changed = sync_shell(root / "desktop-shell", target, baseline, root)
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
                    "folder": str(target), "port": s.DESK_PORT, "boot": BOOT_ID}
            subprocess.Popen([sys.executable, "-c", LEGACY_RELAUNCH, json.dumps(spec)],
                             cwd=str(target), env=item["env"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            s._log("older desktop shell updated; restarting it with its existing profile")
        except (OSError, ValueError) as exc:
            s._log("older desktop shell kept as installed: " + str(exc))



if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--relaunch":
        raise SystemExit(relaunch_helper(json.loads(sys.argv[2])))
    raise SystemExit(2)
