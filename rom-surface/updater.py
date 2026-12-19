"""Surface code updates (cc.srf).

Two halves in one file, so the same code runs on every machine:
  feed   serve this install's COMMITTED code (git HEAD) at /__code/info and /__code/bundle.tar.gz,
         behind a passphrase lock (HMAC-signed request, the passphrase never travels). Off unless UPDATE_PASS is set.
  pull   fetch code from a source (surface-feed, zip-url or folder) and write it over this install.

Code only: the tracked Surface + ROM files (Maker_*/..., .mypi/libs). Never data, stores, user data,
local config, credentials, run-surface.sh, _hostdata. Nothing is ever deleted. Replaced files are zipped first.
Settings: update.cfg (committed defaults, flat YAML) then update.local (git-ignored KEY=value, per machine).
The passphrase is never printed, logged or returned.
"""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import io
import ipaddress
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Iterator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # rom-surface -> ROM_DECK -> Maker_CC -> repo root / install root
CFG = HERE / "update.cfg"
LOCAL = Path(os.environ.get("SURFACE_UPDATE_LOCAL") or (HERE / "update.local"))
SKEW = 300  # seconds a signed request stays good
LOCK = threading.Lock()

# ---- what counts as code -------------------------------------------------------------------------------------
DENY_DIRS = {
    "data", "store", "stores", "decks", "accounts", "connectors", "users", "logs", "log", "paper", "saves", "base",
    "cache", ".cache", "__pycache__", "_hostdata", "_scratch", "_update_bak", "bot-memories", "blotters", "sketchbook",
    "story-silo", "dictation", ".git", "node_modules", ".webview_profiles", "dist", "build", "out", "coverage", "target",
}
DENY_FILES = (
    "*.local", "config.local.json", "lan.local", "update.local", "dictation.local.yaml", "run-surface.sh", "active.json", "layout.json",
    "tints.json", "favorites.json", "decks.yaml", "usage.json", "links.json", "bins.yaml", "*.log", "*.sqlite",
    "*.sqlite3", "*.db", "*.db-*", "*.pyc", "*.pyo", "accounts*", "connectors*", "desktop.ini", "*.env", ".env",
    ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*secret*", "*credential*", "*password*", "*.token", "*savekey*",
    "id_rsa*", "Thumbs.db",
)


def code_path_ok(rel: str) -> bool:
    """True for a tracked Surface/ROM code file. Refuses anything unsafe or data-shaped."""
    if not rel or "\\" in rel or ":" in rel or rel.startswith("/"):
        return False
    parts = PurePosixPath(rel).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        return False
    if parts[0].startswith("Maker_") and len(parts) >= 3:
        pass
    elif parts[:2] == (".mypi", "libs") and len(parts) >= 3:
        pass
    else:
        return False
    dirs = parts[:-1]
    if parts[:2] == (".mypi", "libs") and len(parts) >= 4 and parts[-1].lower().endswith(".py"):
        dirs = parts[3:-1]  # python code in a lib folder (.mypi/libs/accounts/...) is code: the lib's own name is not a data folder; folders inside it still count
    if any(p.lower() in DENY_DIRS for p in dirs):
        return False
    name = parts[-1].lower()
    return not any(fnmatch.fnmatch(name, g.lower()) for g in DENY_FILES)


def _local_target(rel: str, root: Path) -> Path | None:
    """Where an update file lands, only inside a rom folder (or the shared libs) that already exists here."""
    parts = PurePosixPath(rel).parts
    if parts[0].startswith("Maker_"):
        top = root / parts[0] / parts[1]
        if not top.is_dir():
            return None
    elif not (root / ".mypi" / "libs").is_dir():
        return None
    dest = (root / rel).resolve()
    try:
        dest.relative_to(root.resolve())
    except ValueError:
        return None
    return dest


# ---- settings ------------------------------------------------------------------------------------------------
def _kv_lines(path: Path, sep: str) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if sep == ":":
                line = line.split(" #", 1)[0]
            line = line.strip()
            if not line or line.startswith("#") or sep not in line:
                continue
            k, v = line.split(sep, 1)
            out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def settings(local: Path | None = None) -> dict[str, str]:
    cfg = _kv_lines(CFG, ":")
    loc = _kv_lines(local or LOCAL, "=")
    s = {
        "source_type": cfg.get("source_type", "surface-feed") or "surface-feed",
        "source_url": cfg.get("source_url", ""),
        "restart_cmd": cfg.get("restart_cmd", ""),
        "feed": cfg.get("feed", "off"),
        "pass": "",
    }
    for key, k in (("UPDATE_SOURCE_TYPE", "source_type"), ("UPDATE_SOURCE_URL", "source_url"),
                   ("UPDATE_RESTART_CMD", "restart_cmd"), ("UPDATE_FEED", "feed"), ("UPDATE_PASS", "pass")):
        if loc.get(key):
            s[k] = loc[key]
    return s


def public(s: dict[str, str]) -> dict[str, Any]:
    """Settings safe to show: never the passphrase."""
    return {"source_type": s["source_type"], "source_url": s["source_url"], "restart": bool(s["restart_cmd"]),
            "locked": bool(s["pass"])}


def button_on(s: dict[str, str] | None = None) -> bool:
    s = s or settings()
    return bool(s["source_url"].strip())


# ---- signing -------------------------------------------------------------------------------------------------
def sign(secret: str, ts: str, path: str) -> str:
    return hmac.new(secret.encode("utf-8"), f"surface-update\n{ts}\n{path}".encode("utf-8"), hashlib.sha256).hexdigest()


def _peer_ok(addr: str) -> bool:
    if addr.startswith("::ffff:"):
        addr = addr[7:]
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private  # this PC or the home network, nobody else


# ---- feed (server side) --------------------------------------------------------------------------------------
_CACHE: dict[str, Any] = {}


def _git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], input=data, capture_output=True, check=True, timeout=120).stdout


def head() -> str:
    return _git("rev-parse", "HEAD").decode().strip()


def build_bundle() -> dict[str, Any]:
    """Committed code (git HEAD blobs, raw, no line-ending conversion) as a tar.gz plus a manifest. Cached per HEAD."""
    with LOCK:
        h = head()
        if _CACHE.get("head") == h:
            return _CACHE
        listing = _git("ls-tree", "-r", "-z", "HEAD").split(b"\0")
        items: list[tuple[str, str]] = []
        for rec in listing:
            if not rec:
                continue
            meta, _, path = rec.partition(b"\t")
            mode, typ, sha = meta.decode().split()
            rel = path.decode("utf-8", "replace")
            if typ == "blob" and mode in ("100644", "100755") and code_path_ok(rel):
                items.append((rel, sha))
        blobs = _git("cat-file", "--batch", data=("\n".join(s for _, s in items) + "\n").encode())
        buf = io.BytesIO()
        files: dict[str, str] = {}
        pos = 0
        with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
            for rel, sha in items:
                nl = blobs.index(b"\n", pos)
                size = int(blobs[pos:nl].split()[2])
                body = blobs[nl + 1: nl + 1 + size]
                pos = nl + 1 + size + 1
                ti = tarfile.TarInfo(rel)
                ti.size = len(body)
                ti.mtime = 0
                tf.addfile(ti, io.BytesIO(body))
                files[rel] = hashlib.sha256(body).hexdigest()
        raw = buf.getvalue()
        _CACHE.clear()
        _CACHE.update({"head": h, "raw": raw, "sha": hashlib.sha256(raw).hexdigest(), "files": files,
                       "built": int(time.time())})
        return _CACHE


def serve_feed(h: Any, path: str) -> None:
    """Answer /__code/info and /__code/bundle.tar.gz. Always signed, even from this PC."""
    s = settings()

    def send(code: int, body: bytes, ctype: str = "application/json") -> None:
        h.send_response(code)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(len(body)))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        if h.command != "HEAD":
            h.wfile.write(body)

    addr = str(getattr(h, "client_address", ("",))[0])
    if s["feed"].lower() not in ("on", "1", "yes", "true") or not s["pass"] or not (ROOT / ".git").exists():
        return send(404, b'{"ok": false, "error": "no code feed here"}')
    if not _peer_ok(addr):
        return send(403, b'{"ok": false, "error": "home network only"}')
    ts = str(h.headers.get("X-Update-Ts") or "")
    sig = str(h.headers.get("X-Update-Sig") or "")
    try:
        fresh = abs(time.time() - int(ts)) <= SKEW
    except ValueError:
        fresh = False
    if not (fresh and sig and hmac.compare_digest(sig, sign(s["pass"], ts, path))):
        time.sleep(1.0)  # slow guessing down
        return send(401, b'{"ok": false, "error": "locked"}')
    try:
        b = build_bundle()
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return send(500, json.dumps({"ok": False, "error": f"cannot build the code bundle: {type(e).__name__}"}).encode())
    if path == "/__code/info":
        return send(200, json.dumps({"ok": True, "build": b["head"], "built": b["built"], "bundle_sha256": b["sha"],
                                     "bundle_bytes": len(b["raw"]), "files": b["files"]}).encode())
    if path == "/__code/bundle.tar.gz":
        return send(200, b["raw"], "application/gzip")
    return send(404, b'{"ok": false, "error": "not found"}')


# ---- pull (client side) --------------------------------------------------------------------------------------
Files = dict[str, bytes]


def _http(url: str, headers: dict[str, str] | None = None, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (http/https only, checked by caller)
        return r.read()


def _signed(s: dict[str, str], base: str, path: str, timeout: int = 20) -> bytes:
    ts = str(int(time.time()))
    return _http(base.rstrip("/") + path.removeprefix("/__code"), {"X-Update-Ts": ts, "X-Update-Sig": sign(s["pass"], ts, path)}, timeout)


def _from_tar(raw: bytes) -> Files:
    out: Files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
        for m in tf:
            if m.isfile() and m.size < 64 * 1024 * 1024:
                f = tf.extractfile(m)
                if f:
                    out[m.name.removeprefix("./")] = f.read()
    return out


def _from_zip(raw: bytes) -> Files:
    out: Files = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for i in z.infolist():
            if not i.is_dir() and i.file_size < 64 * 1024 * 1024:
                out[i.filename] = z.read(i)
    return out


def _strip_top(files: Files) -> Files:
    """A release zip often wraps everything in one folder; drop it when the repo layout sits one level down."""
    tops = {p.split("/", 1)[0] for p in files}
    if len(tops) == 1 and not next(iter(tops)).startswith(("Maker_", ".mypi")):
        t = next(iter(tops)) + "/"
        return {p[len(t):]: b for p, b in files.items() if p.startswith(t)}
    return files


def _read_folder(src: Path) -> Files:
    out: Files = {}
    for p in src.rglob("*"):
        if p.is_file() and not p.is_symlink():
            out[p.relative_to(src).as_posix()] = p.read_bytes()
    return out


def fetch(s: dict[str, str]) -> tuple[Files, dict[str, Any]]:
    """Get the source's files plus facts about them. Raises ValueError with a plain message."""
    t, url = s["source_type"].lower(), s["source_url"].strip()
    if not url:
        raise ValueError("no update source set (source_url)")
    try:
        if t == "surface-feed":
            if not url.startswith(("http://", "https://")):
                raise ValueError("source_url must be http(s) for a surface-feed")
            if not s["pass"]:
                raise ValueError("the update passphrase is missing (UPDATE_PASS in update.local)")
            info = json.loads(_signed(s, url, "/__code/info"))
            raw = _signed(s, url, "/__code/bundle.tar.gz", 120)
            if hashlib.sha256(raw).hexdigest() != info.get("bundle_sha256"):
                raise ValueError("the downloaded code did not match its checksum")
            files = _from_tar(raw)
            for p, b in files.items():
                if info["files"].get(p) != hashlib.sha256(b).hexdigest():
                    raise ValueError(f"checksum mismatch for {p}")
            return files, {"build": info.get("build", ""), "built": info.get("built", 0)}
        if t == "zip-url":
            if not url.startswith(("http://", "https://")):
                raise ValueError("source_url must be http(s) for a zip-url")
            raw = _http(url, timeout=120)
            files = _from_zip(raw) if raw[:2] == b"PK" else _from_tar(raw)
            return _strip_top(files), {"build": "zip:" + hashlib.sha256(raw).hexdigest()[:12], "built": 0}
        if t == "folder":
            p = Path(url[7:] if url.startswith("file://") else url)
            if not p.is_dir():
                raise ValueError("source folder not found")
            return _read_folder(p), {"build": "folder:" + p.name, "built": 0}
    except ValueError:
        raise
    except urllib.error.HTTPError as e:
        raise ValueError({401: "the update source refused the passphrase", 404: "the update source has no code feed (is its Surface up to date, with UPDATE_PASS set?)"}.get(
            e.code, f"the update source answered {e.code}")) from None
    except (TimeoutError, OSError) as e:  # nobody home: the source Surface is off, or not on the LAN
        if isinstance(e, TimeoutError) or "timed out" in str(e):
            raise ValueError("no answer from the update source in time (is that Surface running with LAN on?)") from None
        raise ValueError("could not reach the update source (is that Surface running with LAN on?)") from None
    except Exception as e:  # tar, zip, json: say it plainly, never echo the url's secrets
        raise ValueError(f"could not read the update source ({type(e).__name__})") from None
    raise ValueError(f"unknown source_type {t!r}")


# ---- sparse-checkout (pull side) -----------------------------------------------------------------------------
def _git_run(root: Path, *args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes] | None:
    """Run git in root. None when git itself cannot be run (not installed, or it failed to start)."""
    try:
        return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None


def sparse_mode(rels: list[str], root: Path = ROOT) -> tuple[str, set[str]]:
    """Ask git which of rels this install's sparse-checkout includes.
    ("off", _)     not a git work tree, or sparse-checkout is off: no sparse filter (current behavior).
    ("sparse", s)  sparse-checkout is on: s = the paths git says are included.
    ("nogit", _)   git is not available, or could not answer: the fail-safe in plan() applies."""
    probe = _git_run(root, "rev-parse", "--is-inside-work-tree")
    if probe is None:
        return "nogit", set()
    if probe.returncode != 0 or probe.stdout.strip() != b"true":
        return "off", set()
    on = _git_run(root, "config", "--bool", "--get", "core.sparseCheckout")
    if on is None:
        return "nogit", set()
    if on.returncode != 0 or on.stdout.strip() != b"true":
        return "off", set()
    if not rels:
        return "sparse", set()
    r = _git_run(root, "sparse-checkout", "check-rules", "-z", data=b"\0".join(x.encode("utf-8") for x in rels) + b"\0")
    if r is None or r.returncode != 0:
        return "nogit", set()
    return "sparse", {x.decode("utf-8", "surrogateescape") for x in r.stdout.split(b"\0") if x}


def plan(files: Files, root: Path = ROOT) -> list[tuple[str, Path, bytes]]:
    """Files that would change: allowed by the code rules, in a rom folder that exists here, and different."""
    out: list[tuple[str, Path, bytes]] = []
    cands: list[tuple[str, Path]] = []
    for rel in sorted(files):
        if not code_path_ok(rel):
            continue
        dest = _local_target(rel, root)
        if dest is None:
            continue
        cands.append((rel, dest))
    mode, included = sparse_mode([rel for rel, _ in cands], root)
    for rel, dest in cands:
        if mode == "sparse" and rel not in included:
            continue  # sparse-checkout leaves this path out on this machine
        if mode == "nogit" and not dest.exists() and not dest.parent.is_dir():
            continue  # git could not say: no new files outside folders that already exist here
        body = files[rel]
        if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == hashlib.sha256(body).hexdigest():
            continue
        out.append((rel, dest, body))
    return out


def state_path(data: Path) -> Path:
    return data / "update.json"


def current(data: Path) -> dict[str, Any]:
    try:
        return json.loads(state_path(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def check(data: Path, s: dict[str, str] | None = None, root: Path = ROOT) -> dict[str, Any]:
    s = s or settings()
    files, facts = fetch(s)
    todo = plan(files, root)
    return {"ok": True, "current": current(data).get("build", ""), "latest": facts["build"], "changed": len(todo),
            "files": [r for r, _, _ in todo][:25], "source": public(s)}


def apply(data: Path, s: dict[str, str] | None = None, root: Path = ROOT) -> dict[str, Any]:
    s = s or settings()
    with LOCK:
        files, facts = fetch(s)
        todo = plan(files, root)
        bak = ""
        if todo:
            bdir = data / "update-bak"
            bdir.mkdir(parents=True, exist_ok=True)
            bak = str(bdir / f"before-{time.strftime('%Y%m%d-%H%M%S')}.zip")
            with zipfile.ZipFile(bak, "w", zipfile.ZIP_DEFLATED) as z:
                for rel, dest, _ in todo:
                    if dest.is_file():
                        z.write(dest, rel)
            for rel, dest, body in todo:
                dest.parent.mkdir(parents=True, exist_ok=True)
                mode = dest.stat().st_mode & 0o777 if dest.is_file() else 0o644
                fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".upd-")
                with os.fdopen(fd, "wb") as f:
                    f.write(body)
                os.chmod(tmp, mode)
                os.replace(tmp, dest)
        st = {"build": facts["build"], "applied": int(time.time()), "files": len(todo), "source_type": s["source_type"]}
        data.mkdir(parents=True, exist_ok=True)
        state_path(data).write_text(json.dumps(st), encoding="utf-8")
    return {"ok": True, "changed": len(todo), "files": [r for r, _, _ in todo][:25], "build": facts["build"],
            "backup": bak, "source": public(s)}


def restart(s: dict[str, str], delay: float = 1.5) -> None:
    """Re-launch Surface after the reply has gone out: restart_cmd if set, else exec this same process again."""
    def go() -> None:
        time.sleep(delay)
        if s["restart_cmd"].strip():
            subprocess.Popen(s["restart_cmd"], shell=True, start_new_session=True,  # noqa: S602 (her own config)
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        import sys
        os.execv(sys.executable, [sys.executable, *sys.argv])
    threading.Thread(target=go, daemon=True).start()
