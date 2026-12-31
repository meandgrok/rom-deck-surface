#!/usr/bin/env python3
"""
ROM Surface Desk · cc.srf
An infinite canvas for the deck. Roms open as windows on the surface.

Load / install / link / the installed list all come from the ROM Launcher
(cc.lch): this server imports rom-launcher/prod/launch_sys/server.py and
calls its functions (merge_tiles, install_cart, link_cart, find_seated,
shared_glass_spec, health_up ...). Nothing about carts is re-written here.
The one thing the surface adds: start a rom's server quietly and hand back
its local URL + normal window size, so the canvas can seat it in an iframe.

stdlib only.
"""

from __future__ import annotations

import http.client
import importlib.util
import json
import re
import mimetypes
import os
import platform
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
import urllib.error
import urllib.request
from urllib.parse import parse_qs, quote, unquote, urlparse, urlencode, urlsplit, urlunsplit

import dictation  # dictation: local whisper.cpp speech to text (same folder; dictation.local.yaml)
import lan_gate  # lan-p1 (same folder)
import updater  # update button + code feed (same folder; update.cfg / update.local)
import fragments  # frag: right-click desk text blocks (self-contained module)
import deskstyle  # deskstyle-p1: per-mindset design tokens (self-contained module)
import tints  # mindset-tint 20261120: per-mindset colorway overrides (data/tints.json)
import mira_sessions
import mira_cli  # Mira Terminal sandboxed ROM CLI bridge (same folder)
import surface_restart  # full process restart after an update
import grokchat_settings  # per-install grokCHAT opening page
import drive_surface  # Rosewood OS Drive-with-Grok host surface (loopback-only)
import colorpick_favs  # colorpick-s1: read-only CLR CAT favorites for the desk-style picker

# acct-p1: shared accounts helper (.mypi/libs/accounts)
_DECK = Path(__file__).resolve().parent.parent  # rom-surface -> ROM_DECK (the repo root)


def _find_mypi(deck: Path) -> Path:
    """Shared .mypi: a parent .mypi above the repo first (when ROM DECK sits inside a wider
    Pocket ROMs tree), else the repo's own .mypi (a standalone clone)."""
    for p in deck.parents:
        if (p / ".mypi").is_dir():
            return p / ".mypi"
    return deck / ".mypi"


_MYPI = _find_mypi(_DECK)
sys.path.insert(0, str(_MYPI / "libs"))
import accounts  # noqa: E402

HERE = Path(__file__).resolve().parent
ROM = HERE / "rom"
DATA = Path(os.environ.get("SURFACE_DATA_DIR") or (HERE / "data"))  # env override: tests only
CONFIG = HERE / "config.json"
CONFIG_LOCAL = Path(os.environ.get("SURFACE_CONFIG_LOCAL") or (HERE / "config.local.json"))  # this machine only, git-ignored
LAYOUT = DATA / "layout.json"
LOG = DATA / "launch.log"
LAUNCHER_PY = HERE.parent / "rom-launcher" / "prod" / "launch_sys" / "server.py"
HOST = "127.0.0.1"  # where the desk reaches roms and the launcher (always this PC)
SKU = "cc.srf"
LAN_LOCAL = Path(os.environ.get("SURFACE_LAN_FILE") or (HERE / "lan.local"))  # lan-p1: opt-in LAN switch, git-ignored (*.local)
LAUNCHER_PORT = 43170  # skins / fonts relay target (the ROM Deck launcher)
# cc.cab, the cabinet writer in the side dock. Private layout: Maker_CC/CAB beside Maker_CC/ROM_DECK.
# Public layout: the cab-tool repo cloned beside rom-deck-surface. First folder that has CAB's server wins.
CAB_DIRS = (HERE.parent.parent / "CAB", HERE.parent.parent / "cab-tool", HERE.parent / "cab-tool")


def _find_cab_dir() -> Path:
    for d in CAB_DIRS:
        if (d / "prod" / "cab_sys" / "server.py").is_file():
            return d
    return CAB_DIRS[0]


def _cab_seated_dir() -> Path | None:
    """ARS-235: a seated sideCAB cartridge on the deck's rom shelf (Store install or dev link), if any."""
    try:
        for folder, man in L.iter_seated():
            if L.slugify(str(man.get("id") or man.get("sku") or folder.name)) == L.slugify("cc.cab"):
                return folder
    except Exception:
        pass
    return None


def _cab_server() -> Path | None:
    """Folder holding sideCAB's server.py: a sibling cab-tool / CAB checkout first, else the seated cartridge."""
    for d in CAB_DIRS:
        if (d / "prod" / "cab_sys" / "server.py").is_file():
            return d / "prod" / "cab_sys"
    seated = _cab_seated_dir()
    if seated is not None:
        for c in (seated / "prod" / "cab_sys", seated):
            if (c / "server.py").is_file():
                return c
    return None


def cab_installed() -> bool:
    """CAB is on this desk when its folder is found, or when something already answers on CAB's port."""
    return _cab_server() is not None or bool(L.health_up(CAB_PORT))


CAB_DIR = _find_cab_dir()
CAB_PORT = 43189
FIND_DIR = HERE.parent.parent / "FIND"  # cc.fnd (Maker_CC/FIND): one search over everything, the FIND dock button
FIND_PORT = 43188
# ARS-233: FIND may sit beside the deck as FIND or find-tool, or be seated on the rom shelf (roms/<cart>).
FIND_DIRS = (FIND_DIR, HERE.parent.parent / "find-tool", HERE.parent / "find-tool")


def _find_seated_dir() -> Path | None:
    """A seated cc.fnd cartridge on the deck's rom shelf, if any."""
    try:
        for folder, man in L.iter_seated():
            if L.slugify(str(man.get("id") or man.get("sku") or folder.name)) == L.slugify("cc.fnd"):
                return folder
    except Exception:
        pass
    return None


def _find_server() -> Path | None:
    for d in FIND_DIRS:
        if (d / "prod" / "fnd_sys" / "server.py").is_file():
            return d / "prod" / "fnd_sys"
    seated = _find_seated_dir()
    if seated is not None:
        for c in (seated / "prod" / "fnd_sys", seated):
            if (c / "server.py").is_file():
                return c
    return None


def find_installed() -> bool:
    """fileFIND is on this desk when its folder is found, or when something already answers on FIND's port."""
    return _find_server() is not None or bool(L.health_up(FIND_PORT))


def _lan_settings() -> tuple[bool, str]:
    """lan.local KEY=value lines: SURFACE_LAN=on, SURFACE_LAN_PASS=<passphrase>.
    No file / not on / no passphrase = today's local-only desk."""
    vals: dict[str, str] = {}
    try:
        for line in LAN_LOCAL.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    except OSError:
        pass
    on = vals.get("SURFACE_LAN", "").lower() in ("on", "1", "yes", "true")
    secret = vals.get("SURFACE_LAN_PASS", "")
    return (on and bool(secret)), secret


LAN_ON, LAN_PASS = _lan_settings()
BIND = "0.0.0.0" if LAN_ON else HOST
LOCK = threading.Lock()
deskstyle.configure(DATA)  # data/styles/<profile>.css
tints.configure(DATA)  # data/tints.json

# acct-p1: owner/guest accounts. Off until the one-time bootstrap succeeds (owner record +
# session secret in lan.local); until then (or with SURFACE_ACCOUNTS=off) the old shared
# passphrase gate is the fallback. Never print the passphrase or the secret.
USERS = Path(os.environ.get("SURFACE_USERS_DIR") or (_MYPI / "users"))  # env override: tests only
accounts.configure(USERS)
ACCOUNTS_ON, SESS_SECRET = accounts.bootstrap(LAN_LOCAL, LAN_PASS, USERS)

# mindsets without accounts: a single-user desk (accounts off, LAN off) keeps one passwordless local owner with
# several mindsets, in its own folder (never the real users dir). Same record, same switch, same layouts per mindset.
LOCAL_ROOT = DATA / "local-desk"
LOCAL_MINDSETS = not ACCOUNTS_ON and not LAN_ON


def _local_owner() -> dict[str, Any]:
    """The one local owner record, made on first use: no password, one mindset ("Studio" = data/layout.json).
    Kept here (not in the accounts lib) so it arrives with Surface itself; it only uses the lib's load/save."""
    have = accounts.load_account(accounts.OWNER_SLUG, LOCAL_ROOT)
    if have:
        return have
    accounts.save_account(accounts.OWNER_SLUG, {
        "display": accounts.OWNER_DISPLAY, "role": "owner", "created": int(time.time()), "last_profile": "host",
        "password": {}, "profiles": [{"id": "host", "display": "Studio", "skin": "", "roms": []}],
    }, LOCAL_ROOT)
    return accounts.load_account(accounts.OWNER_SLUG, LOCAL_ROOT) or {}


def _local_delete_profile(raw: str) -> tuple[bool, str]:
    """Delete a local mindset (accounts off). Never the one on screen, never the last one, never Studio (host = data/layout.json).
    Its own desk file data/layouts/<id>.json goes with it; data/layout.json is never touched."""
    pid = accounts.clean_name(raw)
    acct = _local_owner()
    profiles = acct.get("profiles") or []
    if accounts.find_profile(acct, pid) is None:
        return False, "no such mindset"
    if pid == (acct.get("last_profile") or "host"):
        return False, "switch to another mindset first; the one on screen can't be deleted"
    if len(profiles) <= 1:
        return False, "the last mindset can't be deleted"
    if pid == "host":
        return False, "Studio is the original desk and stays"
    acct["profiles"] = [q for q in profiles if q.get("id") != pid]
    accounts.save_account(accounts.OWNER_SLUG, acct, LOCAL_ROOT)
    try:
        (DATA / "layouts" / f"{pid}.json").unlink()
    except OSError:
        pass
    return True, ""


def _local_ident() -> Any:
    """The active local mindset (an accounts.Identity)."""
    acct = _local_owner()
    return accounts.identity_from(accounts.OWNER_SLUG, acct.get("last_profile") or "host", LOCAL_ROOT)

# Deck Host profile sizes (deck_host.py apply_profile, "standard" rung),
# used only when a rom has no width/height of its own.
PROFILE_SIZE = {
    "desk": (1024, 768),
    "office": (1280, 800),
    "datbox": (960, 520),
    "companion": (368, 740),
    "rail": (368, 740),
}
CAPTION_H = 36  # deck_host.py _CAPTION_H
CAPTION_JS = HERE.parent / "shell" / "caption.js"  # the launcher's caption, read-only
DESK_PORT = 43177  # set in main()


# ---------- desk embed: the launcher's caption inside each rom iframe ----------

_HEAD_RE = re.compile(rb"<head\b[^>]*>", re.I)


def desk_inject(html: bytes, rid: str) -> bytes:
    """Put the desk embed shim first in <head>; it loads shell/caption.js."""
    root = "" if LAN_ON else f"http://{HOST}:{DESK_PORT}"  # lan-p1: same door when seated via /rom/
    tag = (
        f'<script src="{root}/__desk/embed.js'
        f'?id={quote(rid)}&h={CAPTION_H}&v=20261210-dictate"></script>'
    ).encode("utf-8")
    # ARS-241: route hosted ROM skin requests through Rosewood OS's own /skins/ relay
    html = re.sub(
        rb"https?://(?:127\.0\.0\.1|localhost):43170/skins/",
        f"{root}/skins/".encode("utf-8"),
        html,
    )
    m = _HEAD_RE.search(html)
    if m:
        return html[: m.end()] + tag + html[m.end():]
    return tag + html


_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
}
PROXIES: dict[tuple[int, str], int] = {}  # (rom port, rom id) -> desk proxy port
_PROXY_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def proxy_host_allowed(headers: Any) -> bool:
    """True when the request's Host header names 127.0.0.1, localhost or ::1 (any port)."""
    vals = list(headers.get_all("Host") or []) if hasattr(headers, "get_all") else [headers.get("Host")]
    if len(vals) != 1 or not vals[0]:
        return False
    v = str(vals[0]).strip().lower()
    if v.startswith("["):
        end = v.find("]")
        if end < 0:
            return False
        name, rest = v[1:end], v[end + 1:]
        if rest and not (rest.startswith(":") and rest[1:].isdigit()):
            return False
    elif v.count(":") == 1:
        name, port = v.split(":", 1)
        if not port.isdigit():
            return False
    else:
        name = v
    return name in _PROXY_LOOPBACK_HOSTS


def proxy_for(target: int, rid: str) -> int:
    """A same-root reverse proxy for a port-served rom (paths stay as-is),
    so the desk can add its embed shim to HTML pages without touching the rom."""
    with LOCK:
        key = (target, L.slugify(rid))
        if key in PROXIES:
            return PROXIES[key]
        up_host = f"{HOST}:{target}"

        class Proxy(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def _go(self) -> None:
                # DNS-rebinding guard: the proxy only answers to this PC's loopback names.
                # It binds 127.0.0.1 only; LAN guests (phones, tablets) reach ROMs through
                # /rom/<id>/ on the desk port, never through this proxy, so they are unaffected.
                if not proxy_host_allowed(self.headers):
                    self.send_error(403, "forbidden host")
                    return
                me = f"{HOST}:{self.server.server_address[1]}"
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                body = self.rfile.read(n) if n > 0 else None
                hdrs = {}
                for k, v in self.headers.items():
                    lk = k.lower()
                    if lk in _HOP or lk in ("host", "accept-encoding") or lk.startswith("x-surface-"):
                        continue
                    if lk in ("origin", "referer"):
                        v = v.replace(me, up_host)
                    hdrs[k] = v
                hdrs["Host"] = up_host
                hdrs["Accept-Encoding"] = "identity"
                conflict = rom_port_conflict(rid, target)
                if conflict:
                    data, ctype = _conflict_body(conflict["error"], "text/html" in str(self.headers.get("Accept") or ""))
                    self.send_response(409, "Conflict")
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(data)
                    self.close_connection = True
                    return
                conn = http.client.HTTPConnection(HOST, target, timeout=300)
                try:
                    conn.request(self.command, self.path, body=body, headers=hdrs)
                    r = conn.getresponse()
                except OSError:
                    self.send_error(502, "rom server did not answer")
                    return
                try:
                    ctype = (r.getheader("Content-Type") or "").lower()
                    inject = self.command == "GET" and "text/html" in ctype and 200 <= r.status < 300
                    raw = desk_inject(r.read(), rid) if inject else None
                    self.send_response(r.status, r.reason)
                    for k, v in r.getheaders():
                        lk = k.lower()
                        if lk in _HOP or lk == "cache-control" and inject:
                            continue
                        if lk == "location":
                            v = v.replace(up_host, me)
                        self.send_header(k, v)
                    if raw is not None:
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                    clen = r.getheader("Content-Length")
                    if clen:
                        self.send_header("Content-Length", clen)
                    self.end_headers()
                    if self.command == "HEAD":
                        return
                    while True:
                        chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    conn.close()

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _go

        srv = ThreadingHTTPServer((HOST, 0), Proxy)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        PROXIES[key] = srv.server_address[1]
        return PROXIES[key]


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _about() -> dict[str, str]:
    """System menu > About: the plain facts (commit this Surface started on, and the platform)."""
    try:
        commit = subprocess.run(["git", "-C", str(updater.ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                timeout=5, creationflags=0x08000000 if sys.platform == "win32" else 0).stdout.strip()
    except Exception:  # noqa: BLE001 - no git here: fall back to the build Update recorded
        commit = ""
    if not commit:  # a copy with no .git (an archive, or an updated install): the build Update last applied
        try:
            commit = str(json.loads((DATA / "update.json").read_text(encoding="utf-8")).get("build") or "")[:7]
        except (OSError, ValueError):
            commit = ""
    return {"commit": commit, "platform": {"Darwin": "macOS"}.get(platform.system(), platform.system())}


ABOUT = _about()


def config() -> dict[str, Any]:
    cfg = {"os_label": "Rosewood OS", "port": 43177}
    cfg.update(load_json(CONFIG))
    cfg.update(load_json(CONFIG_LOCAL))  # per-machine overrides (git-ignored), e.g. {"os_label": "MyPI"}
    return cfg


def _skin_tokens_css(code: str) -> str:
    """Read-only tokens.css text for a skin on the shelf (used to advertise colorways)."""
    try:
        s = L.skin_find(code)
    except Exception:  # noqa: BLE001
        return ""
    folder = (s or {}).get("_dir") if isinstance(s, dict) else None
    if not folder:
        return ""
    path = Path(folder) / "tokens.css"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _skin_public(code: str) -> dict[str, Any] | None:
    """acct-p3: a skin's public card by code (read-only; never touches active.json)."""
    code = str(code or "").strip()
    if not code:
        return None
    try:
        s = L.skin_find(code)
    except Exception:  # noqa: BLE001  a bad skins shelf must not break the desk
        return None
    pub = L.skin_public(s) if s else None
    # ARS-7: include declared colorways so a client does not have to guess from computed CSS
    return tints.enrich(pub, _skin_tokens_css(code)) if pub else None


def _load_launcher():
    spec = importlib.util.spec_from_file_location("rom_launcher_core", LAUNCHER_PY)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"ROM Launcher missing: {LAUNCHER_PY}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if _DECK.parent.name != "Maker_CC":
    os.environ.setdefault("DECK_HOST_ROMS", str(_DECK / "roms"))
L = _load_launcher()  # the ROM Launcher's own logic (cc.lch)

# ---------- Live ROM Store (Cartridge model) ----------
_TOOLS_DIR = _DECK / "tools"
if _TOOLS_DIR.is_dir() and str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
try:
    import rom_install as _rom_install  # noqa: E402
except ImportError:
    _rom_install = None

_SKINS_DIR = _DECK / "skins"
if _SKINS_DIR.is_dir() and str(_SKINS_DIR) not in sys.path:
    sys.path.insert(0, str(_SKINS_DIR))
try:
    import dsc_serve as _dsc_serve  # noqa: E402
except ImportError:
    _dsc_serve = None

STORE_INDEX_URL = "https://raw.githubusercontent.com/meandgrok/rom-deck-surface/main/store/index.json"
STORE_BUNDLED_INDEX = _DECK / "store" / "index.json"
_STORE_CACHE: dict[str, Any] = {"ts": 0.0, "doc": None, "source": ""}


def _store_library() -> Path:
    return Path(os.environ.get("DECK_HOST_ROMS") or (_DECK / "roms"))


def _fetch_url_bytes(url: str, timeout: float = 60.0, no_cache: bool = False) -> bytes:
    headers = {"User-Agent": "rom-deck-surface/store"}
    if no_cache:  # ARS-240: force-refresh skips the raw.githubusercontent CDN cache
        headers["Cache-Control"] = "no-cache"
        headers["Pragma"] = "no-cache"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _cache_bust(url: str) -> str:
    """Append t=<unix seconds> to a URL, keeping any query string it already has."""
    parts = urlsplit(url)
    query = parts.query
    stamp = f"t={int(time.time())}"
    query = f"{query}&{stamp}" if query else stamp
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def _semver_key(v: Any) -> tuple[int, ...] | None:
    m = re.match(r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(v or ""))
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def _bundled_store_doc() -> dict[str, Any] | None:
    try:
        doc = json.loads(STORE_BUNDLED_INDEX.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _store_no_downgrade(remote: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """ARS-240: a stale CDN copy of store/index.json must never offer an older ROM than the
    index bundled with this Rosewood OS. Where the bundled entry has a newer semver, keep it."""
    local = _bundled_store_doc()
    if not local or not isinstance(remote, dict):
        return remote, []
    newer: dict[str, dict[str, Any]] = {}
    for item in local.get("roms") or []:
        if isinstance(item, dict) and item.get("id"):
            newer[str(item["id"])] = item
    kept: list[str] = []
    roms: list[Any] = []
    seen: set[str] = set()
    for item in remote.get("roms") or []:
        if isinstance(item, dict) and item.get("id"):
            rid = str(item["id"])
            seen.add(rid)
            loc = newer.get(rid)
            if loc is not None:
                lk, rk = _semver_key(loc.get("latest")), _semver_key(item.get("latest"))
                if lk is not None and (rk is None or lk > rk):
                    item = loc
                    kept.append(rid)
        roms.append(item)
    for rid, loc in newer.items():  # a ROM the stale copy does not list yet
        if rid not in seen:
            roms.append(loc)
            kept.append(rid)
    if not kept:
        return remote, []
    doc = dict(remote)
    doc["roms"] = roms
    return doc, kept


def _load_store_index(fresh: bool = False) -> tuple[dict[str, Any] | None, str, str]:
    override = os.environ.get("ROM_STORE_INDEX", "").strip()
    if override:
        if override.startswith(("http://", "https://")):
            try:
                raw = _fetch_url_bytes(_cache_bust(override) if fresh else override, timeout=15.0, no_cache=fresh)
                doc, kept = _store_no_downgrade(json.loads(raw.decode("utf-8")))
                return doc, f"override:{override}", ""
            except Exception as exc:
                local = _bundled_store_doc()
                if local is not None:
                    return local, "bundled", ""
                return None, "error", f"Cannot fetch ROM_STORE_INDEX ({override}): {exc}"
        p = Path(override)
        if not p.is_file():
            return None, "error", f"Store index not found: {p}"
        try:
            return json.loads(p.read_text(encoding="utf-8")), f"local:{p}", ""
        except Exception as exc:
            return None, "error", f"Cannot parse store index: {exc}"

    now = time.monotonic()
    if not fresh and _STORE_CACHE["doc"] is not None and (now - _STORE_CACHE["ts"]) < 30.0:
        return _STORE_CACHE["doc"], _STORE_CACHE["source"], ""

    try:
        url = _cache_bust(STORE_INDEX_URL) if fresh else STORE_INDEX_URL
        raw = _fetch_url_bytes(url, timeout=8.0, no_cache=fresh)
        doc, kept = _store_no_downgrade(json.loads(raw.decode("utf-8")))
        source = "live"
        _STORE_CACHE.update(ts=now, doc=doc, source=source)
        return doc, source, ""
    except Exception:
        local = _bundled_store_doc()
        if local is not None:
            _STORE_CACHE.update(ts=now, doc=local, source="bundled")
            return local, "bundled", ""
        if STORE_BUNDLED_INDEX.is_file():
            return None, "error", "Cannot parse bundled store index."
        return None, "error", "Store index unreachable and no bundled store/index.json found."


def _store_catalog(fresh: bool = False) -> dict[str, Any]:
    if _rom_install is None:
        return {"ok": False, "error": "tools/rom_install.py is not available.", "roms": []}
    doc, source, err = _load_store_index(fresh=fresh)
    if doc is None:
        return {"ok": False, "error": err, "roms": []}
    lib = _store_library()
    installed = _rom_install.list_installed(lib)
    rows: list[dict[str, Any]] = []
    for item in doc.get("roms") or []:
        if not isinstance(item, dict):
            continue
        rid = str(item.get("id") or "").strip()
        if not rid:
            continue
        latest = str(item.get("latest") or "").strip()
        rec = installed.get(rid)
        inst_ver = str((rec or {}).get("version") or "").strip()
        if not inst_ver:
            status = "get"
        elif latest and inst_ver.lstrip("v") != latest.lstrip("v"):
            status = "update"
        else:
            status = "installed"
        rows.append({
            "id": rid,
            "tile_id": L.slugify(rid),
            "title": str(item.get("title") or rid),
            "category": str(item.get("category") or ""),
            "repo": str(item.get("repo") or ""),
            "visibility": str(item.get("visibility") or "public"),
            "producer": str(item.get("producer") or ""),
            "description": str(item.get("description") or ""),
            "latest": latest,
            "tag": str(item.get("tag") or ""),
            "asset": str(item.get("asset") or ""),
            "asset_path": str(item.get("asset_path") or ""),
            "download_url": str(item.get("download_url") or ""),
            "sha256_url": str(item.get("sha256_url") or ""),
            "sha256": str(item.get("sha256") or ""),
            "header": str(item.get("header") or ""),
            "changelog": str(item.get("changelog") or ""),
            # Rosewood Store v2: curated human copy (optional; the Store falls back to its own copy)
            "display_name": str(item.get("display_name") or ""),
            "pitch": str(item.get("pitch") or ""),
            "about": str(item.get("about") or ""),
            "highlights": [str(x) for x in (item.get("highlights") or []) if isinstance(x, str)],
            "whats_new_summary": str(item.get("whats_new_summary") or ""),
            "whats_new": [str(x) for x in (item.get("whats_new") or []) if isinstance(x, str)],
            "screenshots": [str(x) for x in (item.get("screenshots") or []) if isinstance(x, str)],
            "data_paths": list(item.get("data_paths") or []),
            "installed_version": inst_ver,
            "status": status,
        })
    _store_mark_desk(rows, lib)
    return {"ok": True, "source": source, "library_dir": str(lib), "roms": rows}


# ---------- ARS-235: uninstall a managed ROM / remove a dev-folder link ----------

SURFACE_IDS = {"cc.srf", "rom-surface", "surface", "rom-deck-surface"}
_UNINSTALL_LOCK = threading.Lock()


def _slug(x: Any) -> str:
    return L.slugify(str(x or ""))


def _library_children(lib: Path) -> list[Path]:
    if not lib.is_dir():
        return []
    return [c for c in sorted(lib.iterdir()) if not c.name.startswith(("_", "."))]


def _folder_ids(folder: Path) -> set[str]:
    ids = {_slug(folder.name)}
    rec = _rom_install.read_installed(folder) if _rom_install is not None else None
    if rec and rec.get("id"):
        ids.add(_slug(rec["id"]))
    try:
        man = json.loads((folder / "rom.manifest").read_text(encoding="utf-8-sig"))
        for k in ("id", "sku"):
            if man.get(k):
                ids.add(_slug(man[k]))
    except (OSError, ValueError, AttributeError):
        pass
    return ids


def _library_folder_for(rid: str, lib: Path) -> Path | None:
    want = _slug(rid)
    for child in _library_children(lib):
        if (child.is_dir() or child.is_symlink()) and want in _folder_ids(child):
            return child
    return None


def _link_row_matches(row: dict[str, Any], rid: str) -> bool:
    want = _slug(rid)
    if not want:
        return False
    ids = {_slug(row.get("id"))}
    try:
        folder = Path(str(row.get("path") or "")).expanduser()
        ids.add(_slug(folder.name))
        if folder.is_dir():
            ids |= _folder_ids(folder)
    except OSError:
        pass
    return want in ids


def _link_rows_for(rid: str) -> list[dict[str, Any]]:
    return [row for row in L.read_links() if _link_row_matches(row, rid)]


def _desk_state(rid: str, lib: Path) -> dict[str, Any]:
    """How a ROM sits on this desk: managed (Store .rom install), link (dev folder), shelf (unmanaged copy), or none."""
    folder = _library_folder_for(rid, lib)
    if folder is not None and not folder.is_symlink():
        rec = _rom_install.read_installed(folder) if _rom_install is not None else None
        if rec and rec.get("id"):
            return {"desk": "managed", "folder": folder}
        if (folder / "rom.manifest").is_file() or (folder / "server.py").is_file():
            return {"desk": "shelf", "folder": folder}
    if folder is not None and folder.is_symlink():
        return {"desk": "link", "folder": folder, "symlink": True}
    if _link_rows_for(rid):
        return {"desk": "link", "folder": None}
    return {"desk": "", "folder": None}


def _store_mark_desk(rows: list[dict[str, Any]], lib: Path) -> None:
    seen: set[str] = set()
    for row in rows:
        st = _desk_state(row["id"], lib)
        row["desk"] = st["desk"]
        seen.add(_slug(row["id"]))
        seen.add(_slug(row.get("tile_id")))
        if st["desk"] == "link" and row.get("status") == "get":
            row["status"] = "linked"
        if st["desk"] == "shelf" and row.get("status") == "get":
            row["status"] = "installed"
            row["installed_version"] = row.get("installed_version") or "dev"
    # dev-folder links that are not in the Store index still get a card, so they can be unlinked here
    extra: list[tuple[str, Path | None]] = []
    for link in L.read_links():
        try:
            folder = Path(str(link.get("path") or "")).expanduser()
        except OSError:
            continue
        rid = _slug(link.get("id") or folder.name)
        if folder.is_dir():
            try:
                man = json.loads((folder / "rom.manifest").read_text(encoding="utf-8-sig"))
                rid = _slug(man.get("id") or man.get("sku") or rid)
            except (OSError, ValueError, AttributeError):
                pass
        extra.append((rid, folder if folder.is_dir() else None))
    for child in _library_children(lib):
        if child.is_symlink() or (child.is_dir() and not (_rom_install and _rom_install.read_installed(child))):
            extra.append((_slug(child.name), child))
    for rid, folder in extra:
        if not rid or rid in seen or rid in SURFACE_IDS:
            continue
        seen.add(rid)
        man: dict[str, Any] = {}
        if folder is not None:
            try:
                man = json.loads((folder / "rom.manifest").read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, AttributeError):
                man = {}
        st = _desk_state(rid, lib)
        if not st["desk"]:
            continue
        rows.append({
            "id": rid, "tile_id": rid, "title": str(man.get("title") or man.get("name") or rid),
            "category": str(man.get("category") or ""), "repo": "", "visibility": "local", "producer": "",
            "description": str(man.get("description") or "Local dev folder linked to this desk."),
            "latest": "", "installed_version": "dev", "status": "linked" if st["desk"] == "link" else "installed",
            "data_paths": [], "desk": st["desk"], "local_only": True,
        })


# ---------- ARS-238: shared Help binder ----------
# Every installed or dev-linked ROM can ship a help/ folder of guides. Surface copies
# them into one shared binder beside the roms/ library (<library parent>/help, or
# ROSEWOOD_HELP_DIR), one subfolder per ROM named by its display name, plus
# "Rosewood OS/" from rom-surface/help/. fileCAB's Help connector points at the binder
# when ROSEWOOD_HELP_DIR is set. The binder is runtime data: /help/ is git-ignored.
HELP_SOURCE = HERE / "help"  # rom-surface/help: Rosewood OS's own tracked guides
HELP_CORE_NAME = "Rosewood OS"
_HELP_LOCK = threading.Lock()
_HELP_LEDGER = ".rosewood-help-binder.json"  # beside the binder: names of the booklet folders Surface manages


import folder_registry as _folder_registry  # noqa: E402  shared .mypi/connectors.yaml registry


def folder_registry_path() -> Path:
    return _MYPI / "connectors.yaml"


def _legacy_filecab_candidates() -> list[Path]:
    cands: list[Path] = []
    lib = _store_library()
    if lib.is_dir():
        for child in sorted(lib.iterdir(), key=lambda p: p.name.casefold()):
            if not child.is_dir():
                continue
            man = L._manifest_in(child)
            rid = L.slugify(str(man.get("id") or man.get("sku") or child.name))
            if rid == L.slugify("cc.tfc") or "file-cabinet" in child.name.lower() or "filecab" in child.name.lower():
                cands.append(child / "store" / "connectors.yaml")
                cands.append(child / "store" / "connectors.json")
    for sib in (
        HERE.parent.parent / "FILE-CABINET",
        HERE.parent.parent / "file-cabinet-tool",
        HERE.parent / "file-cabinet-tool",
    ):
        cands.append(sib / "store" / "connectors.yaml")
        cands.append(sib / "store" / "connectors.json")
    cands.append(app_data_dir() / "fileCAB" / "connectors.yaml")
    return cands


def _installed_rom_specs() -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for title, root in _help_roms():  # every seated or dev-linked ROM on this desk
        man = L._manifest_in(root)
        spec = dict(man) if isinstance(man, dict) else {}
        spec.setdefault("title", title)
        specs.append(spec)
    return specs


def sync_folder_registry() -> dict[str, Any]:
    """Seed/migrate .mypi/connectors.yaml and register installed/dev-linked ROM folders."""
    try:
        res = _folder_registry.sync_registry(
            mypi_root=_MYPI,
            my_files=my_files_dir(),
            help_dir=help_binder_dir(),
            app_data=app_data_dir(),
            roms=_installed_rom_specs(),
            legacy_candidates=_legacy_filecab_candidates(),
        )
    except Exception as exc:
        import traceback
        _log(f"folders: registry sync failed: {type(exc).__name__}: {exc}")
        for line in traceback.format_exc().strip().splitlines()[-4:]:
            _log(f"folders:   {line.strip()}")
        try:
            sys.stderr.write(f"folders: registry sync failed: {type(exc).__name__}: {exc}\n")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "error": str(exc)}
    for problem in (res.get("problems") or []) if isinstance(res, dict) else []:
        _log(f"folders: {problem}")
    if isinstance(res, dict) and res.get("migrated_from"):
        _log(f"folders: migrated folder list from {res.get('migrated_from')}")
    if isinstance(res, dict) and res.get("legacy_restored"):
        _log("folders: restored removal records and metadata dropped by an older app")
    if isinstance(res, dict) and res.get("recovered_tmp"):
        _log("folders: recovered an interrupted registry write")
    return res


def help_binder_dir() -> Path:
    raw = os.environ.get("ROSEWOOD_HELP_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return _store_library().expanduser().parent / "help"


def my_files_dir() -> Path:
    """Portable Model 2 user files folder: <library-parent>/my-files (or ROSEWOOD_MY_FILES_DIR)."""
    raw = os.environ.get("ROSEWOOD_MY_FILES_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return _store_library().expanduser().parent / "my-files"


def app_data_dir() -> Path:
    """Portable Model 2 per-ROM app data folder: <library-parent>/app-data (or ROSEWOOD_APP_DATA_DIR)."""
    raw = os.environ.get("ROSEWOOD_APP_DATA_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return _store_library().expanduser().parent / "app-data"


def ensure_model2_dirs() -> None:
    """Ensure Model 2 portable folders (my-files/, app-data/) exist beside roms/ and help/."""
    for d in (my_files_dir(), app_data_dir()):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            _log(f"model2: could not create {d}: {type(e).__name__}: {e}")


def help_booklets() -> list[str]:
    """List sorted Help booklet subfolder names inside the shared Help binder."""
    binder = help_binder_dir()
    if not binder.is_dir():
        return []
    out: list[str] = []
    try:
        for child in sorted(binder.iterdir(), key=lambda p: p.name.casefold()):
            if child.is_dir() and not child.name.startswith("."):
                try:
                    if any(child.iterdir()):
                        out.append(child.name)
                except OSError:
                    pass
    except OSError:
        return []
    return out


def _help_ledger_path(binder: Path) -> Path:
    return binder.parent / _HELP_LEDGER


def _help_ledger_read(binder: Path) -> set[str]:
    try:
        data = json.loads(_help_ledger_path(binder).read_text(encoding="utf-8"))
        names = data.get("booklets") if isinstance(data, dict) else None
        return {str(n) for n in names} if isinstance(names, list) else set()
    except (OSError, ValueError):
        return set()


def _help_ledger_write(binder: Path, names: set[str]) -> None:
    path = _help_ledger_path(binder)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"booklets": sorted(names)}, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _help_folder_name(name: str, fallback: str) -> str:
    """A display name made safe as one folder name: no separators, no traversal, no leading dot."""
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(name or "")).strip().strip(".").strip()
    if not s or s in (".", ".."):
        s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(fallback or "ROM")).strip().strip(".") or "ROM"
    return s[:80]


def _help_roms() -> list[tuple[str, Path]]:
    """(display name, rom root) for every seated or dev-linked ROM on this desk."""
    out: list[tuple[str, Path]] = []
    try:
        seated = list(L.iter_seated())
    except Exception:  # noqa: BLE001
        seated = []
    for folder, man in seated:
        try:
            root = folder.resolve()
        except OSError:
            continue
        if not root.is_dir():
            continue
        rid = str(man.get("id") or man.get("sku") or folder.name)
        if _slug(rid) in {_slug(x) for x in SURFACE_IDS} or root == _DECK.resolve():
            continue
        title = str(man.get("title") or man.get("name") or folder.name)
        out.append((_help_folder_name(title, folder.name), root))
    return out


def _sync_booklet(src: Path, dest: Path) -> None:
    """Mirror src into dest (copy new/changed files, drop files no longer in src). Never touches src."""
    if dest.is_symlink():
        dest.unlink()
    dest.mkdir(parents=True, exist_ok=True)
    want: set[str] = set()
    for item in sorted(src.rglob("*")):
        rel = item.relative_to(src)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if item.is_symlink() or not item.is_file():
            continue
        want.add(rel.as_posix())
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        try:
            same = target.is_file() and target.read_bytes() == item.read_bytes()
        except OSError:
            same = False
        if not same:
            shutil.copy2(item, target)
    for item in sorted(dest.rglob("*"), reverse=True):
        rel = item.relative_to(dest).as_posix()
        if item.is_symlink() or item.is_file():
            if rel not in want:
                item.unlink()
        elif item.is_dir() and not any(item.iterdir()):
            item.rmdir()


def sync_help_binder() -> dict[str, Any]:
    """Bring the shared Help binder in line with the ROMs on this desk. Safe to call often."""
    with _HELP_LOCK:
        binder = help_binder_dir()
        try:
            if binder.resolve() == HELP_SOURCE.resolve() or binder.resolve() == _DECK.resolve():
                return {"ok": False, "error": f"help binder would overlap tracked files: {binder}"}
            binder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        managed = _help_ledger_read(binder)
        active: dict[str, Path] = {}
        if HELP_SOURCE.is_dir():
            active[HELP_CORE_NAME] = HELP_SOURCE
        taken = {HELP_CORE_NAME.lower()}
        for name, root in _help_roms():
            src = root / "help"
            if not src.is_dir() or src.is_symlink():
                continue
            folder = name
            n = 2
            while folder.lower() in taken:
                folder = f"{name} ({n})"
                n += 1
            taken.add(folder.lower())
            active[folder] = src
        synced: list[str] = []
        for folder, src in active.items():
            dest = binder / folder
            if dest.parent != binder:
                continue
            try:
                if dest.exists() and not dest.is_dir():
                    continue
                if dest.is_dir() and not dest.is_symlink() and any(dest.iterdir()) and folder not in managed:
                    continue  # a folder someone else put here: leave it alone
                _sync_booklet(src, dest)
                managed.add(folder)
                synced.append(folder)
            except OSError as exc:
                _log(f"help binder: {folder}: {exc}")
        removed: list[str] = []
        try:
            children = list(binder.iterdir())
        except OSError:
            children = []
        for child in children:
            if child.name in active or child.name not in managed:
                continue
            try:
                if child.is_symlink():
                    continue
                if child.is_dir():
                    shutil.rmtree(child)  # only a booklet Surface made, only inside the binder
                    removed.append(child.name)
                managed.discard(child.name)
            except OSError as exc:
                _log(f"help binder: remove {child.name}: {exc}")
        try:
            _help_ledger_write(binder, managed)
        except OSError as exc:
            _log(f"help binder: ledger: {exc}")
        return {"ok": True, "binder": str(binder), "booklets": synced, "removed": removed}


def _sync_help_quietly() -> None:
    try:
        res = sync_help_binder()
        if not res.get("ok"):
            _log(f"help binder: {res.get('error')}")
    except Exception as exc:  # noqa: BLE001  the binder must never break the desk
        _log(f"help binder: {type(exc).__name__}: {exc}")



# ---- ARS-240: Rosewood OS update checker (GitHub via git, no LAN update.local needed) ----------
OS_UPDATE_REMOTE = os.environ.get("ROSEWOOD_UPDATE_REMOTE", "origin").strip() or "origin"
OS_UPDATE_BRANCH = os.environ.get("ROSEWOOD_UPDATE_BRANCH", "main").strip() or "main"
OS_GITHUB_REPO = "meandgrok/rom-deck-surface"
_OS_UPDATE_LOCK = threading.RLock()  # apply re-checks status, which takes the same lock
_OS_LAST_CHECK: dict[str, Any] = {"checked": False, "error": ""}


def _os_git(root: Path, *args: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"  # never hang waiting for credentials
    env.setdefault("GCM_INTERACTIVE", "never")
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout, env=env,
                          creationflags=0x08000000 if sys.platform == "win32" else 0)


def _os_repo_root() -> Path | None:
    try:
        r = _os_git(_DECK, "rev-parse", "--show-toplevel", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    top = r.stdout.strip()
    if r.returncode != 0 or not top:
        return None
    try:  # only this install's own checkout counts (never a parent repo it happens to sit in)
        if Path(top).resolve() != _DECK.resolve():
            return None
    except OSError:
        return None
    return _DECK


def _os_status_entries(root: Path) -> list[tuple[str, str, str]]:
    """(XY, path, original path) for every tracked change in this checkout."""
    r = _os_git(root, "status", "--porcelain", "-z", "--untracked-files=no", timeout=10)
    parts = r.stdout.split("\0")
    out: list[tuple[str, str, str]] = []
    i = 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4:
            continue
        xy, path, orig = rec[:2], rec[3:], ""
        if "R" in xy or "C" in xy:
            orig = parts[i] if i < len(parts) else ""
            i += 1
        out.append((xy, path, orig))
    return out


def _os_is_placeholder(xy: str, path: str, orig: str = "") -> bool:
    """A missing, deleted or touched .gitkeep placeholder is never a real local edit."""
    if orig or "U" in xy or xy in ("AA", "DD"):
        return False
    return path.rsplit("/", 1)[-1] == ".gitkeep"


def _os_dirty_files(root: Path) -> list[str]:
    return [f"{xy} {orig + ' -> ' if orig else ''}{path}" for xy, path, orig in _os_status_entries(root)
            if not _os_is_placeholder(xy, path, orig)]


def _os_restore_placeholders(root: Path) -> None:
    """Put changed .gitkeep placeholders back to HEAD so a fast-forward pull cannot trip on them."""
    for xy, path, orig in _os_status_entries(root):
        if not _os_is_placeholder(xy, path, orig):
            continue
        if xy[0] == "A":
            _os_git(root, "rm", "--cached", "--quiet", "--", path, timeout=10)
        else:
            _os_git(root, "checkout", "HEAD", "--", path, timeout=10)


def _os_github_api_head() -> tuple[str, str]:
    url = f"https://api.github.com/repos/{OS_GITHUB_REPO}/commits/{OS_UPDATE_BRANCH}"
    req = urllib.request.Request(url, headers={"User-Agent": "rom-deck-surface/update", "Accept": "application/vnd.github+json",
                                              "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        doc = json.loads(resp.read().decode("utf-8"))
    sha = str(doc.get("sha") or "")
    subject = str(((doc.get("commit") or {}).get("message") or "")).splitlines()[0] if doc.get("commit") else ""
    return sha, subject


def _os_non_git_status(check: bool) -> dict[str, Any]:
    current = str(ABOUT.get("commit") or "")
    out: dict[str, Any] = {"ok": True, "git": False, "current_sha": current, "remote_sha": "", "behind": 0, "ahead": 0,
                           "commits": [], "dirty": False, "can_apply": False, "checked": False,
                           "lan_update": updater.button_on(), "status": "non_git",
                           "message": "This Rosewood OS is not a git checkout, so it cannot update itself from GitHub."}
    if not check:
        return out
    try:
        sha, subject = _os_github_api_head()
    except Exception as exc:  # noqa: BLE001
        out.update(status="error", message=f"Could not reach GitHub to check for updates ({type(exc).__name__}).")
        return out
    out.update(checked=True, remote_sha=sha[:7])
    if current and sha.startswith(current):
        out.update(status="up_to_date", message="Rosewood OS is up to date.")
    else:
        out["message"] = (f"GitHub has {sha[:7]}" + (f" ({subject})" if subject else "") +
                          ". This Rosewood OS is not a git checkout, so update it by reinstalling the latest release.")
    return out


def surface_update_status(check: bool = False) -> dict[str, Any]:
    root = _os_repo_root()
    if root is None:
        return _os_non_git_status(check)
    ref = f"{OS_UPDATE_REMOTE}/{OS_UPDATE_BRANCH}"
    out: dict[str, Any] = {"ok": True, "git": True, "current_sha": "", "remote_sha": "", "behind": 0, "ahead": 0,
                           "commits": [], "dirty": False, "can_apply": False, "checked": bool(_OS_LAST_CHECK["checked"]),
                           "lan_update": updater.button_on(), "branch": "", "remote": ref}
    try:
        out["current_sha"] = _os_git(root, "rev-parse", "--short", "HEAD", timeout=5).stdout.strip()
        out["branch"] = _os_git(root, "rev-parse", "--abbrev-ref", "HEAD", timeout=5).stdout.strip()
        try:
            d = _os_git(root, "log", "-1", "--format=%cs", timeout=5).stdout.strip()
            if d:
                out["date"] = d
        except (OSError, subprocess.SubprocessError):
            pass
        dirty = _os_dirty_files(root)
        out["dirty"] = bool(dirty)
        fetch_error = ""
        if check:
            with _OS_UPDATE_LOCK:
                try:
                    fr = _os_git(root, "fetch", "--quiet", OS_UPDATE_REMOTE, OS_UPDATE_BRANCH, timeout=30)
                    if fr.returncode != 0:
                        fetch_error = (fr.stderr.strip().splitlines() or ["git fetch failed"])[-1]
                    else:
                        _OS_LAST_CHECK.update(checked=True, error="")
                except subprocess.TimeoutExpired:
                    fetch_error = "the remote did not answer in time"
            out["checked"] = bool(_OS_LAST_CHECK["checked"]) and not fetch_error
        have_ref = _os_git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}^{{commit}}", timeout=5).returncode == 0
        if not check and not _OS_LAST_CHECK["checked"]:  # ARS-240b: nothing compared with GitHub yet this run
            out.update(status="not_checked", checked=False,
                       message="Click Check for updates to check GitHub for newer commits.")
            return out
        if not have_ref:
            if fetch_error:
                out.update(status="error", message=f"Could not check {ref} for updates: {fetch_error}")
            else:
                out.update(status="not_checked", message="Click Check for updates to check GitHub for newer commits.")
                out["checked"] = False
            return out
        out["remote_sha"] = _os_git(root, "rev-parse", "--short", ref, timeout=5).stdout.strip()
        behind = int(_os_git(root, "rev-list", "--count", f"HEAD..{ref}", timeout=10).stdout.strip() or 0)
        ahead = int(_os_git(root, "rev-list", "--count", f"{ref}..HEAD", timeout=10).stdout.strip() or 0)
        ff_ok = _os_git(root, "merge-base", "--is-ancestor", "HEAD", ref, timeout=10).returncode == 0
        out.update(behind=behind, ahead=ahead)
        log = _os_git(root, "log", "--format=%h%x09%s", "-n", "12", f"HEAD..{ref}", timeout=10).stdout
        out["commits"] = [{"sha": ln.split("\t", 1)[0], "subject": ln.split("\t", 1)[1] if "\t" in ln else ""}
                          for ln in log.splitlines() if ln.strip()]
        if fetch_error:
            out.update(status="error", message=f"Could not check {ref} for updates: {fetch_error}")
            return out
        n = f"{behind} commit" + ("" if behind == 1 else "s")
        if behind == 0:
            out.update(status="up_to_date", message="Rosewood OS is up to date.")
        elif not ff_ok:
            out.update(status="diverged",
                       message=f"GitHub has {n} this copy does not, but this copy also has {ahead} local commit"
                               + ("" if ahead == 1 else "s") + " of its own. Update it by hand so nothing is lost.")
        elif dirty:
            out.update(status="dirty",
                       message=f"Update available ({n}), but Rosewood OS has local edits to tracked files. "
                               "Commit or set them aside first; nothing will be overwritten.")
        else:
            out.update(status="update_available", can_apply=True, message=f"Update available ({n}).")
        return out
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        out.update(status="error", message=f"Could not read the Rosewood OS git checkout ({type(exc).__name__}).")
        return out


def surface_update_apply() -> tuple[int, dict[str, Any]]:
    """Fast-forward this checkout to origin/main. Never resets, never discards local edits."""
    root = _os_repo_root()
    if root is None:
        return 409, {"ok": False, "status": "non_git",
                     "error": "This Rosewood OS is not a git checkout, so it cannot update itself from GitHub."}
    with _OS_UPDATE_LOCK:
        st = surface_update_status(check=True)
        if st.get("status") == "error":
            return 502, {"ok": False, "status": "error", "error": st.get("message") or "Update check failed."}
        if st.get("dirty"):
            return 409, {"ok": False, "status": "dirty", "dirty": True,
                         "error": "Rosewood OS has local edits to tracked files, so the update was not applied. Nothing was changed."}
        if st.get("behind", 0) == 0:
            return 200, {"ok": True, "status": "up_to_date", "changed": False, "current_sha": st.get("current_sha"),
                         "previous_sha": st.get("current_sha"), "commits": [], "restart_required": False,
                         "message": "Rosewood OS is already up to date."}
        if not st.get("can_apply"):
            return 409, {"ok": False, "status": st.get("status"), "error": st.get("message") or "Cannot fast-forward."}
        prev = str(st.get("current_sha") or "")
        commits = list(st.get("commits") or [])
        try:
            _os_restore_placeholders(root)
            pr = _os_git(root, "pull", "--ff-only", OS_UPDATE_REMOTE, OS_UPDATE_BRANCH, timeout=60)
        except subprocess.TimeoutExpired:
            return 502, {"ok": False, "status": "error", "error": "The update download timed out. Nothing was changed."}
        if pr.returncode != 0:
            why = (pr.stderr.strip().splitlines() or ["git pull failed"])[-1]
            return 409, {"ok": False, "status": "error", "error": f"The update could not be applied: {why}"}
        new = _os_git(root, "rev-parse", "--short", "HEAD", timeout=5).stdout.strip()
    help_res = sync_help_binder()
    n = len(commits)
    summary = f"Updated Rosewood OS from {prev} to {new} ({n} commit" + ("" if n == 1 else "s") + ")."
    _log(f"rosewood update: {prev} -> {new} ({n} commits)")
    return 200, {"ok": True, "status": "updated", "changed": new != prev, "previous_sha": prev, "current_sha": new,
                 "commits": commits, "summary": summary, "restart_required": new != prev,
                 "help_synced": bool(help_res.get("ok")),
                 "message": summary + " Restart Rosewood OS to run the new version."}

BOOT_VERSION = surface_restart.read_git_version(_DECK) or ABOUT.get("commit", "")


def surface_health(owner: bool = False) -> dict[str, Any]:
    disk = surface_restart.read_git_version(_DECK)
    stale = bool(BOOT_VERSION and disk and not (
        BOOT_VERSION.startswith(disk) or disk.startswith(BOOT_VERSION)))
    out: dict[str, Any] = {"ok": True, "sku": SKU, "service": "rom-surface",
                           "boot_id": surface_restart.BOOT_ID, "version": BOOT_VERSION,
                           "restart_required": stale or bool(surface_restart.STATE.get("feed_changed")),
                           "restarting": bool(surface_restart.STATE["pending"])}
    if surface_restart.STATE.get("shell_migration_skipped"):
        # The server itself restarted; only the desktop shell still needs a full restart.
        out["shell_restart_required"] = True
    if owner:
        out["owner"] = True
        if surface_restart.STATE["error"]:
            out["restart_error"] = surface_restart.STATE["error"]
    return out


def public_grokchat_start(handler: Any) -> dict[str, Any]:
    if getattr(handler, "role", "owner") == "owner":
        return grokchat_settings.read(DATA, True)
    return grokchat_settings.hidden()


def _kept_data_paths(folder: Path) -> list[str]:
    """User-data folders to keep on uninstall: the package's data_paths plus store/ (always treated as saved data)."""
    paths: list[str] = ["store/"]
    rec = _rom_install.read_installed(folder) if _rom_install is not None else None
    if rec and isinstance(rec.get("data_paths"), list):
        paths += [str(x) for x in rec["data_paths"]]
    out: list[str] = []
    for raw in paths:
        rel = str(raw).replace("\\", "/").strip().lstrip("/")
        parts = [x for x in rel.split("/") if x not in ("", ".")]
        if not parts or any(x == ".." for x in parts) or ":" in rel:
            continue
        norm = "/".join(parts)
        if norm not in out:
            out.append(norm)
    return out


def _under_kept(rel: str, kept: list[str]) -> bool:
    r = rel.casefold()
    return any(r == k.casefold() or r.startswith(k.casefold() + "/") for k in kept)


def _holds_kept(rel: str, kept: list[str]) -> bool:
    r = rel.casefold() + "/"
    return any(k.casefold().startswith(r) for k in kept)


def _remove_code(folder: Path, kept: list[str], rel: str = "") -> None:
    """Delete package files under folder, leaving kept data paths in place. Never follows symlinks."""
    for child in list(folder.iterdir()):
        crel = f"{rel}/{child.name}" if rel else child.name
        if _under_kept(crel, kept):
            continue
        if child.is_dir() and not child.is_symlink() and _holds_kept(crel, kept):
            _remove_code(child, kept, crel)
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def _stop_rom_for_uninstall(rid: str, folder: Path | None) -> dict[str, Any]:
    slug = _slug(rid)
    ports: set[int] = set()
    if folder is not None:
        try:
            man = json.loads((folder / "rom.manifest").read_text(encoding="utf-8-sig"))
            if man.get("port"):
                ports.add(int(man["port"]))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    rp = rom_port(slug)
    if rp:
        ports.add(int(rp))
    with LOCK:
        if slug in OPEN:
            ports.add(int(OPEN.pop(slug)))
        for p in list(ports):
            STARTED.pop(p, None)
    RECIPE.pop(slug, None)
    stopped: list[int] = []
    if _rom_install is not None:
        for p in sorted(ports):
            if p == DESK_PORT:
                continue
            stopped += _rom_install.stop_rom_server(p, folder, library_dir=_store_library())
    return {"ports": sorted(ports), "stopped_pids": stopped}


def _store_uninstall(rid: str, keep_data: bool = True) -> dict[str, Any]:
    rid = str(rid or "").strip()
    if not rid:
        return {"ok": False, "error": "id required"}
    if _rom_install is not None and not _rom_install.ID_RE.fullmatch(rid):
        return {"ok": False, "error": "bad rom id"}
    if "/" in rid or "\\" in rid or ".." in rid:
        return {"ok": False, "error": "bad rom id"}
    if _slug(rid) in {_slug(x) for x in SURFACE_IDS}:
        return {"ok": False, "error": "Rosewood OS itself cannot be uninstalled from the Store."}
    lib = _store_library()
    with _UNINSTALL_LOCK:
        st = _desk_state(rid, lib)
        kind = st["desk"]
        if not kind:
            return {"ok": False, "error": f"{rid} is not installed on this desk."}
        title = rid
        folder = st.get("folder")
        if kind == "link" and folder is None:
            rows = _link_rows_for(rid)
            try:
                folder = Path(str(rows[0].get("path") or "")).expanduser()
            except (IndexError, OSError):
                folder = None
        if folder is not None:
            try:
                man = json.loads((folder / "rom.manifest").read_text(encoding="utf-8-sig"))
                title = str(man.get("title") or man.get("name") or rid)
            except (OSError, ValueError, AttributeError):
                pass
        if kind == "link":
            # dev-folder link: drop the registration only. The external folder is never touched.
            stop = _stop_rom_for_uninstall(rid, folder if folder and folder.is_dir() else None)
            if st.get("symlink") and st.get("folder") is not None:
                st["folder"].unlink()  # removes the symlink itself, not what it points to
            rows = L.read_links()
            drop = [r for r in rows if _link_row_matches(r, rid)]
            L.write_links([r for r in rows if not any(r is d for d in drop)])
            _log(f"store: removed dev link {rid}")
            return {"ok": True, "action": "unlink", "id": _slug(rid), "title": title, **stop}
        assert folder is not None
        lib_r = lib.resolve()
        if folder.resolve().parent != lib_r or folder.is_symlink():
            return {"ok": False, "error": "refusing to uninstall outside the ROM library"}
        stop = _stop_rom_for_uninstall(rid, folder)
        kept = _kept_data_paths(folder) if keep_data else []
        present = [k for k in kept if (folder / k).exists()]
        if kept:
            _remove_code(folder, kept)
            if not any(folder.iterdir()):
                folder.rmdir()
        else:
            shutil.rmtree(folder)
        _log(f"store: uninstalled {rid} ({kind}); kept data: {present if keep_data else 'none (deleted by choice)'}")
        return {"ok": True, "action": "uninstall", "id": _slug(rid), "title": title, "kept_data": bool(keep_data),
                "data_kept": present, "install_dir": str(folder), **stop}


def _store_install_by_id(rid: str) -> dict[str, Any]:
    return _with_install_warnings(_store_install_package(rid))


def _store_install_package(rid: str) -> dict[str, Any]:
    if _rom_install is None:
        return {"ok": False, "error": "tools/rom_install.py is not available."}
    cat = _store_catalog(fresh=True)
    if not cat.get("ok"):
        return {"ok": False, "error": cat.get("error") or "Store unavailable."}
    match = next((r for r in cat["roms"] if r["id"] == rid), None)
    if match is None:
        return {"ok": False, "error": f"ROM {rid!r} not found in store index."}
    lib = _store_library()
    lib.mkdir(parents=True, exist_ok=True)

    # Local asset_path (offline / override index)
    raw_asset = str(match.get("asset_path") or "").strip()
    if raw_asset:
        try:
            res = _rom_install.install_rom(Path(raw_asset), lib)
            return {"ok": True, **res}
        except _rom_install.InstallError as exc:
            return {"ok": False, "error": str(exc)}

    # Live GitHub Release download + checksum verification
    dl_url = str(match.get("download_url") or "").strip()
    if not dl_url:
        return {"ok": False, "error": f"No download_url for {rid!r} in store index."}
    asset_name = str(match.get("asset") or f"{rid}.rom").strip()
    expected_sha = str(match.get("sha256") or "").strip().lower()
    sha_url = str(match.get("sha256_url") or "").strip()

    import tempfile as _tempfile
    try:
        with _tempfile.TemporaryDirectory(prefix="rom-store-") as tmpdir:
            tmp = Path(tmpdir)
            rom_file = tmp / asset_name
            sha_file = tmp / f"{asset_name}.sha256"
            rom_bytes = _fetch_url_bytes(dl_url, timeout=120.0)
            rom_file.write_bytes(rom_bytes)
            if sha_url:
                sha_text = _fetch_url_bytes(sha_url, timeout=30.0).decode("utf-8").strip()
                remote_sha = sha_text.split()[0].lower() if sha_text else ""
                if expected_sha and remote_sha and remote_sha != expected_sha:
                    return {"ok": False, "error": f"SHA256 mismatch between store index and release .sha256 for {rid}"}
                sha_file.write_text(f"{remote_sha or expected_sha}  {asset_name}\n", encoding="utf-8")
            elif expected_sha:
                sha_file.write_text(f"{expected_sha}  {asset_name}\n", encoding="utf-8")
            else:
                return {"ok": False, "error": f"No sha256 or sha256_url provided for {rid}"}
            res = _rom_install.install_rom(rom_file, lib)
            return {"ok": True, **res}
    except _rom_install.InstallError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"Download/install failed: {exc}"}

sys.path.insert(0, str(HERE.parent / "shell"))
import rom_restart  # noqa: E402  shared real "Restart server"

RECIPE: dict[str, tuple[int, list[str], Path]] = {}  # rom id -> (port, spawn, cwd)
STAMP: dict[str, float] = {}  # rom id -> last restart time; desk windows poll it


# ---------- opening a rom on the surface ----------

def _size_from(man: dict[str, Any], fallback: tuple[int, int] | None = None) -> tuple[int, int]:
    prof = str(man.get("profile") or "desk").strip().lower()
    w, h = fallback or PROFILE_SIZE.get(prof, PROFILE_SIZE["desk"])
    try:
        if man.get("width"):
            w = int(man["width"])
        if man.get("height"):
            h = int(man["height"])
    except (TypeError, ValueError):
        pass
    return max(240, w), max(180, h)


def _argv(spawn: Any) -> list[str]:
    if isinstance(spawn, list):
        return _posix_argv([str(x) for x in spawn])
    s = str(spawn or "").strip()
    if not s:
        return []
    if os.name != "nt":
        # Linux: manifests keep Windows paths like prod\gtd_sys\server.py
        s = s.replace("\\", "/")
    parts = shlex.split(s, posix=(os.name != "nt"))
    return _posix_argv([p.strip('"') for p in parts])


def _posix_argv(argv: list[str]) -> list[str]:
    """Linux only: backslash paths to forward slashes, and python/python.exe to this python3."""
    if os.name == "nt" or not argv:
        return argv
    argv = [a.replace("\\", "/") for a in argv]
    head = argv[0].rsplit("/", 1)[-1].lower()
    if head in ("python", "python.exe", "python3", "python3.exe", "pythonw.exe", "py", "py.exe"):
        argv[0] = sys.executable
    return argv


def _rom_env() -> dict[str, str]:
    """Environment for every rom server Surface starts or restarts: this process's env plus the shared .mypi,
    found from this install (setdefault: a value already set wins). Same paths the repo walk gives on CS9."""
    env = dict(os.environ)
    env.setdefault("MYPI_ROOT", str(_MYPI))
    env.setdefault("DECK_BUILTIN_SKINS", str(_DECK / "skins"))
    _find_lib = _MYPI / "libs" / "find"
    if (_find_lib / "find_engine.py").is_file():
        env.setdefault("FIND_LIB", str(_find_lib))
    elif env.get("FIND_LIB"):
        _env_fl = Path(os.path.expandvars(os.path.expanduser(env["FIND_LIB"])))
        if not (_env_fl / "find_engine.py").is_file():
            env.pop("FIND_LIB", None)
    env["ROSEWOOD_HELP_DIR"] = str(help_binder_dir())  # ARS-238: every rom server sees the shared Help binder
    env["ROSEWOOD_MY_FILES_DIR"] = str(my_files_dir())  # ARS-241: Model 2 user files folder
    env["ROSEWOOD_APP_DATA_DIR"] = str(app_data_dir())  # ARS-241: Model 2 per-ROM app-data folder
    env["ROSEWOOD_FOLDERS_FILE"] = str(folder_registry_path())  # shared .mypi folder registry
    return env


def _start_quiet(argv: list[str], cwd: Path, title: str, owner: str | None = None) -> int | None:
    DATA.mkdir(parents=True, exist_ok=True)
    log_f = open(LOG, "a", encoding="utf-8", errors="replace")
    log_f.write(f"\n--- surface start {title} ---\n{argv}  cwd={cwd}\n")
    log_f.flush()
    env = _rom_env()
    env.pop("ROSEWOOD_ROM_OWNER", None)
    token = ""
    if owner:
        env, token = _owner_token(env)
    kw: dict[str, Any] = {"cwd": str(cwd), "stdout": log_f, "stderr": subprocess.STDOUT, "env": env}
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        kw["start_new_session"] = True
    pid = subprocess.Popen(argv, **kw).pid
    if owner:
        _remember_rom_pid(pid, owner, token)
    return pid


def _tile(rid: str) -> dict[str, Any]:
    for t in L.merge_tiles():
        if str(t.get("id")) == rid:
            return t
    return {}


# ---------- external roms (manifest "window": "external") ----------
# Some roms can't sit in an iframe (e.g. grok.com refuses framing). The desk
# launches their run script detached as a real Deck Host window instead.
_FOCUS_PS = r"""
Add-Type @"
using System; using System.Runtime.InteropServices;
public class XW {
 [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);
 [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
 [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
}
"@
# the Deck Host window retitles itself to the page title, so find it by its --title arg
$t = $env:XW_TITLE
$ids = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -like "*deck_host.py*--title $t *" } | ForEach-Object ProcessId
$w = Get-Process -Id $ids -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $w) { 'none'; exit }
$h = $w.MainWindowHandle
# Alt tap lets a background process take the foreground (Windows focus-steal rule)
if ($env:XW_DO -eq '1') { if ([XW]::IsIconic($h)) { [void][XW]::ShowWindow($h, 9) }; [XW]::keybd_event(0x12,0,0,[UIntPtr]::Zero); [XW]::keybd_event(0x12,0,2,[UIntPtr]::Zero); [void][XW]::SetForegroundWindow($h) }
'found'
"""


def focus_window(title: str, do: bool = True) -> bool:
    """Find the Deck Host window launched with --title <title>; bring it to the front if do."""
    if os.name != "nt" or not title:
        return False
    env = dict(os.environ, XW_TITLE=title, XW_DO="1" if do else "0")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _FOCUS_PS],
            env=env, capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "found" in out


_DECK_WINS_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$rows = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -like '*deck_host.py*' }
$out = foreach ($r in $rows) {
  $p = Get-Process -Id $r.ProcessId
  if ($p) { [pscustomobject]@{ pid = $r.ProcessId; hwnd = [int64]$p.MainWindowHandle; cmd = $r.CommandLine } }
}
ConvertTo-Json -Compress -InputObject @($out)
"""
_EXT_LOCK = threading.Lock()
_EXT_CACHE: dict[str, Any] = {"t": 0.0, "wins": None}
_TITLE_ARG = re.compile(r'--title\s+(?:"([^"]+)"|(\S+))')


def _deck_windows() -> dict[str, bool] | None:
    """{--title arg: has a live window} for every running Deck Host, from ONE live
    process query (pid alive + deck_host.py command line now, no stored pids).
    None when the query failed (callers keep the last answer instead of flipping off)."""
    if os.name != "nt":
        return {}
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _DECK_WINS_PS],
            capture_output=True, text=True, timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        rows = json.loads((res.stdout or "").strip() or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if isinstance(rows, dict):
        rows = [rows]
    wins: dict[str, bool] = {}
    for r in rows or []:
        m = _TITLE_ARG.search(str((r or {}).get("cmd") or ""))
        if m:
            t = m.group(1) or m.group(2)
            wins[t] = wins.get(t, False) or int((r or {}).get("hwnd") or 0) != 0
    return wins


def _ping_up(port: int) -> bool:
    try:
        c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=0.8)
        c.request("GET", "/api/ping")
        ok = c.getresponse().status == 200
        c.close()
        return ok
    except (OSError, ValueError, http.client.HTTPException):
        return False


def external_running() -> list[dict[str, Any]]:
    """External-window roms and whether their Deck Host window is up (for desk chips).
    manifest ping_port (webxoi 43363) -> /api/ping; otherwise the live Deck Host
    window list matched on --title. One process query per 2 s for all roms."""
    with _EXT_LOCK:
        now = time.time()
        if _EXT_CACHE["wins"] is None or now - _EXT_CACHE["t"] > 2.0:
            wins = _deck_windows()
            if wins is not None:
                _EXT_CACHE["wins"] = wins
            _EXT_CACHE["t"] = now
        wins = _EXT_CACHE["wins"] or {}
    out = []
    for t in L.merge_tiles():
        folder = Path(str(t.get("folder") or ""))
        man = load_json(folder / "rom.manifest") if t.get("folder") else {}
        if str(man.get("window") or "").lower() != "external":
            continue
        title = str(man.get("window_title") or man.get("title") or t.get("id"))
        running = bool(wins.get(title))
        if not running and man.get("ping_port"):
            running = _ping_up(int(man["ping_port"]))
        out.append({"id": t.get("id"), "title": title, "running": running})
    return out


def grok_pill_ok() -> bool:
    """The dock's Grok pill only shows where its helper works: Linux with wmctrl on PATH."""
    return os.name != "nt" and bool(shutil.which("wmctrl"))


def bring_grok_bot() -> dict[str, Any]:
    """Linux: raise the Grok Bot desktop window (wmctrl), or start it (its .desktop entry) if it isn't running."""
    if not grok_pill_ok():
        return {"ok": False, "error": "Grok pill works on Linux with wmctrl only"}
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    try:
        listed = subprocess.run(["wmctrl", "-lx"], env=env, capture_output=True, text=True, timeout=5).stdout
        if any(len(ln.split()) > 2 and ln.split()[2] == "grok-bot.grok-bot" for ln in listed.splitlines()):
            subprocess.run(["wmctrl", "-x", "-a", "grok-bot.grok-bot"], env=env, timeout=5)
            return {"ok": True, "action": "focused"}
        subprocess.Popen(["gtk-launch", "grok-bot"], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "action": "launched"}
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error": f"grok bot: {e}"}


def _external_url(folder: Path) -> str:
    """Linux: the page an external rom shows. Its run-in-deck-host.py names it (--url), else config.yaml `home:`."""
    for rs in sorted(folder.glob("**/run-in-deck-host.py")):
        m = re.search(r'"--url"\s*,\s*"(https?://[^"]+)"', rs.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    cfg = folder / "config.yaml"
    if cfg.is_file():
        m = re.search(r'^home:\s*"?([^"\s]+)"?', cfg.read_text(encoding="utf-8", errors="replace"), re.M)
        if m:
            return m.group(1)
    return ""


def open_external(rid: str, folder: Path, man: dict[str, Any]) -> dict[str, Any]:
    title = str(man.get("window_title") or man.get("title") or rid)
    if focus_window(title):
        return {"ok": True, "id": rid, "external": True, "title": title, "focused": True}
    if os.name != "nt":
        # Linux: no Deck Host here, so an external rom opens its page in a plain Epiphany window
        url = _external_url(folder)
        if not url:
            return {"ok": False, "error": f"no web address found for {rid}"}
        pid = _start_quiet(["epiphany", "--new-window", url], folder, title)
        _log(f"{rid}: plain Epiphany window {url} pid={pid}")
        return {"ok": True, "id": rid, "external": True, "title": title, "launched": bool(pid), "pid": pid}
    script = folder / str(man.get("run_script") or "")
    if not script.is_file():
        return {"ok": False, "error": f"run script missing: {script}"}
    pid = _start_quiet([sys.executable, script.name], script.parent, title)
    _log(f"{rid}: external window launched pid={pid}")
    return {"ok": True, "id": rid, "external": True, "title": title, "launched": bool(pid), "pid": pid}



# ---------- ROM identity and port conflicts ----------
STARTED_ROM_PIDS: dict[int, str] = {}


class _NoHealthRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _port_inventory() -> list[tuple[Path, dict[str, Any]]]:
    out: list[tuple[Path, dict[str, Any]]] = []
    try:
        for folder, man in L.iter_seated():
            out.append((Path(folder), man))
    except Exception:
        pass
    try:
        s = _find_server()
        if s is not None:
            f = s.parent.parent
            man = L._manifest_in(f) or {}
            out.append((f, {**man, "id": man.get("id") or "cc.fnd"}))
        c = _cab_server()
        if c is not None:
            f = c.parent.parent
            man = L._manifest_in(f) or {}
            out.append((f, {**man, "id": man.get("id") or "cc.cab"}))
    except Exception:
        pass
    # Older saved launch recipes can point outside the installed-ROM shelves.
    try:
        recipes = L.load_json(L.LAUNCHES).get("recipes") or {}
        for key, rec in recipes.items():
            if not isinstance(rec, dict) or not rec.get("run_script"):
                continue
            script = Path(L.ALICE) / str(rec["run_script"])
            if not script.is_file():
                continue
            glass = L.shared_glass_spec(script, rec.get("port"), str(key))
            folder = Path(glass["cwd"]) if glass else script.parent
            root = folder
            for candidate in (script.parent, *list(script.parent.parents)[:2]):
                if (candidate / "rom.manifest").is_file():
                    root = candidate
                    break
            man = L._manifest_in(root) or {}
            if not any(Path(f).resolve() == root.resolve() for f, _ in out):
                out.append((root, {**man, "id": man.get("id") or str(key)}))
    except Exception:
        pass
    return out


def _aliases(man: dict[str, Any], fallback: str = "") -> set[str]:
    if _rom_install is not None:
        return {L.slugify(x) for x in _rom_install.rom_aliases(man, fallback)}
    return {L.slugify(str(x)) for x in (man.get("id"), man.get("sku"), fallback) if x}


def _display(man: dict[str, Any], fallback: str = "") -> str:
    if _rom_install is not None:
        return _rom_install.rom_display_name(man, fallback)
    return str(man.get("title") or fallback)


def _port_is_listening(port: int) -> bool:
    try:
        with socket.create_connection((HOST, int(port)), timeout=0.25):
            return True
    except (OSError, ValueError, OverflowError):
        return False


def _health_identity(port: int) -> tuple[set[str], dict[str, Any]]:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoHealthRedirect())
        with opener.open(f"http://{HOST}:{int(port)}/api/health", timeout=0.6) as resp:
            data = json.loads(resp.read(65536).decode("utf-8"))
    except Exception:
        return set(), {}
    if not isinstance(data, dict):
        return set(), {}
    ids: set[str] = set()
    for key in ("rom", "sku", "id", "rom_id"):
        v = data.get(key)
        if isinstance(v, str) and v.strip():
            ids.add(L.slugify(v.strip()))
            if key in ("rom", "sku"):
                # Keep collecting other explicit identity fields.
                continue
    return ids, data


def _listener_pids(port: int) -> set[int]:
    if os.name == "nt":
        try:
            out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            found: set[int] = set()
            for line in out.splitlines():
                cols = line.split()
                if len(cols) >= 5 and cols[0].upper() == "TCP" and cols[1].rsplit(":", 1)[-1] == str(port):
                    if cols[2] in ("0.0.0.0:0", "[::]:0") and cols[-1].isdigit():
                        found.add(int(cols[-1]))
            if found:
                return found
        except (OSError, subprocess.SubprocessError):
            pass
    elif sys.platform.startswith("linux"):
        got = rom_restart._owners_proc(int(port))
        if got:
            return got
    try:
        return set(rom_restart.listeners(int(port)))
    except Exception:
        try:
            return set(_rom_install._pids_listening_on_port(int(port))) if _rom_install else set()
        except Exception:
            return set()


def _windows_process(pid: int) -> dict[str, Any]:
    """Windows process creation time, parent, working folder and command line."""
    import ctypes
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    n = ctypes.WinDLL("ntdll", use_last_error=True)
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.OpenProcess.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
    k.GetProcessTimes.restype = w.BOOL
    k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                    ctypes.POINTER(ctypes.c_size_t)]
    k.ReadProcessMemory.restype = w.BOOL
    n.NtQueryInformationProcess.argtypes = [w.HANDLE, w.ULONG, ctypes.c_void_p, w.ULONG, ctypes.c_void_p]
    n.NtQueryInformationProcess.restype = ctypes.c_long

    class Basic(ctypes.Structure):
        _fields_ = [("reserved1", ctypes.c_void_p), ("peb", ctypes.c_void_p),
                    ("reserved2", ctypes.c_void_p * 2), ("pid", ctypes.c_size_t),
                    ("parent", ctypes.c_size_t)]

    out: dict[str, Any] = {}
    handle = k.OpenProcess(0x0400 | 0x0010, False, int(pid))
    if not handle:
        handle = k.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return out
    try:
        code = w.DWORD()
        if k.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:
            return out
        times = [w.FILETIME() for _ in range(4)]
        if k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            ft = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            out["started"] = f"windows:{ft}"
            out["epoch"] = ft / 10000000 - 11644473600
        basic = Basic()
        if n.NtQueryInformationProcess(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic), None) != 0:
            return out
        out["parent"] = int(basic.parent)

        def mem(addr: int, size: int) -> bytes:
            buf = ctypes.create_string_buffer(size)
            read = ctypes.c_size_t()
            if not addr or not k.ReadProcessMemory(handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(read)):
                raise OSError("cannot read process")
            if read.value != size:
                raise OSError("short process read")
            return buf.raw

        size = ctypes.sizeof(ctypes.c_void_p)
        try:
            params = int.from_bytes(mem(int(basic.peb or 0) + (0x20 if size == 8 else 0x10), size), "little")

            def string(offset: int) -> str:
                raw = mem(params + offset, 16 if size == 8 else 8)
                length = int.from_bytes(raw[:2], "little")
                if not length:
                    return ""
                ptr = int.from_bytes(raw[8:16] if size == 8 else raw[4:8], "little")
                return mem(ptr, length).decode("utf-16-le", "replace")

            cwd = string(0x38 if size == 8 else 0x24)
            command = string(0x70 if size == 8 else 0x40)
            if cwd:
                out["cwd"] = Path(cwd)
            if command:
                shell32 = ctypes.WinDLL("shell32", use_last_error=True)
                shell32.CommandLineToArgvW.argtypes = [w.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
                shell32.CommandLineToArgvW.restype = ctypes.POINTER(w.LPWSTR)
                k.LocalFree.argtypes = [ctypes.c_void_p]
                count = ctypes.c_int()
                argv = shell32.CommandLineToArgvW(command, ctypes.byref(count))
                if argv:
                    try:
                        out["args"] = [str(argv[i]) for i in range(count.value)]
                    finally:
                        k.LocalFree(ctypes.cast(argv, ctypes.c_void_p))
                out.setdefault("args", [a.strip('"') for a in shlex.split(command, posix=False)])
        except (OSError, ValueError):
            pass
        return out
    finally:
        k.CloseHandle(handle)


def _process_info(pid: int) -> dict[str, Any]:
    if pid <= 0:
        return {}
    if os.name == "nt":
        try:
            return _windows_process(pid)
        except Exception:
            return {}
    out: dict[str, Any] = {}
    base = Path(f"/proc/{pid}")
    try:
        fields = (base / "stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] in ("Z", "X"):
            return {}
        out["parent"] = int(fields[1])
        out["session"] = int(fields[3])
        boot = ""
        try:
            boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            pass
        out["started"] = f"{boot}:{fields[19]}"
        try:
            uptime = float(Path("/proc/uptime").read_text().split()[0])
            out["epoch"] = time.time() - uptime + int(fields[19]) / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError):
            pass
    except (OSError, ValueError, IndexError):
        return {}
    try:
        cwd = os.readlink(base / "cwd")
        if not cwd.endswith(" (deleted)"):
            out["cwd"] = Path(cwd).resolve()
    except OSError:
        pass
    try:
        raw = (base / "cmdline").read_bytes()
        args = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        if len(args) == 1 and " " in args[0] and not Path(args[0]).exists():
            args = args[0].split()
        out["args"] = args
    except OSError:
        pass
    try:
        with open(base / "environ", "rb") as f:
            for entry in f.read(1024 * 1024).split(b"\0"):
                if entry.startswith(b"ROSEWOOD_ROM_OWNER="):
                    out["token"] = entry.split(b"=", 1)[1].decode("ascii", "replace")
                    break
    except OSError:
        pass
    return out


_ROM_TRACK_LOCK = threading.RLock()
_ROM_MEMORY_STARTS: dict[int, str] = {}


def _rom_tracks() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads((Path(DATA) / "rom-processes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict) and v.get("id")}


def _owner_token(env: dict[str, str]) -> tuple[dict[str, str], str]:
    token = os.urandom(16).hex()
    env = dict(env)
    env["ROSEWOOD_ROM_OWNER"] = token
    return env, token


def _remember_rom_pid(pid: int, rid: str, token: str = "") -> None:
    """Save which process the host started for a ROM, including across host restarts."""
    pid = int(pid)
    info = _process_info(pid)
    with _ROM_TRACK_LOCK:
        STARTED_ROM_PIDS[pid] = rid
        if info.get("started"):
            _ROM_MEMORY_STARTS[pid] = str(info["started"])
        tracks = _rom_tracks()
        # Keep dead launchers for a while: their detached children can inherit the launch token.
        cutoff = time.time() - 30 * 24 * 3600
        tracks = {k: v for k, v in tracks.items() if float(v.get("time") or 0) >= cutoff}
        tracks[str(pid)] = {"id": rid, "started": str(info.get("started") or ""), "token": token,
                            "time": time.time()}
        if len(tracks) > 300:
            ordered = sorted(tracks.items(), key=lambda kv: float(kv[1].get("time") or 0), reverse=True)
            live = []
            dead = []
            for k, v in ordered:
                cur = _process_info(int(k)) if k.isdigit() else {}
                (live if cur and cur.get("started") == v.get("started") else dead).append((k, v))
            tracks = dict(live + dead[:max(0, 300 - len(live))])
        try:
            Path(DATA).mkdir(parents=True, exist_ok=True)
            surface_restart.atomic_write(Path(DATA) / "rom-processes.json",
                                         json.dumps(tracks, indent=2).encode("utf-8"))
        except OSError as exc:
            _log(f"could not save ROM process record: {type(exc).__name__}")


def _pid_chain(pid: int) -> list[int]:
    chain = [pid]
    cur = pid
    for _ in range(12):
        info = _process_info(cur)
        parent = int(info.get("parent") or 0)
        if parent <= 1 or parent in chain or parent == os.getpid():
            break
        if os.name == "nt":
            pinfo = _process_info(parent)
            if not pinfo or float(pinfo.get("epoch") or 0) > float(info.get("epoch") or 0):
                break
        chain.append(parent)
        cur = parent
    return chain


def _tracked_owner(pid: int, chain: list[int]) -> str:
    tracks = _rom_tracks()
    first = _process_info(pid)

    def tracked(p: int) -> str:
        info = _process_info(p)
        if not info:
            return ""
        rec = tracks.get(str(p))
        if rec and rec.get("started") and rec.get("started") == info.get("started"):
            return str(rec["id"])
        rid = STARTED_ROM_PIDS.get(p)
        if rid:
            remembered = _ROM_MEMORY_STARTS.get(p)
            if not remembered or remembered == info.get("started"):
                if rec and rec.get("started") and rec.get("started") != info.get("started"):
                    return ""
                return rid
        return ""

    token = str(first.get("token") or "")
    if token:
        for rec in tracks.values():
            if rec.get("token") == token:
                return str(rec["id"])
        # The installer and command-line updater identify their own installed folder.
        if token.startswith("folder:"):
            return ""
    for p in chain:
        rid = tracked(p)
        if rid:
            return rid
    return ""


def _command_paths(args: list[str], cwd: Path | None) -> list[Path]:
    out: list[Path] = []
    if not args:
        return out
    candidates = [args[0]]
    exe = args[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    inline = False
    i = 1
    while i < len(args):
        a = args[i]
        if a in ("-c", "-e", "--eval"):
            inline = True
            break
        if a == "-m":
            break
        if a in ("-X", "-W") and "python" in exe:
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        candidates.append(a)
        break
    if not inline:
        for a in args[1:]:
            value = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
            if value.lower().endswith((".py", ".pyw", ".js", ".mjs", ".cjs")) and value not in candidates:
                if Path(value).is_absolute() or a != value:
                    candidates.append(value)
    for index, a in enumerate(candidates):
        if not a or "\n" in a or len(a) > 4096:
            continue
        try:
            p = Path(a.replace("\\", "/") if os.name == "nt" else a)
            if not p.is_absolute():
                if cwd is None:
                    continue
                p = cwd / p
                # A bare interpreter name such as "python" is found on PATH, not in cwd.
                if not p.exists():
                    continue
            # Only executable files or scripts prove which program is running.
            if index > 0 and not p.is_file() and not p.name.lower().endswith((".py", ".pyw", ".sh", ".bat", ".cmd", ".js", ".exe")):
                continue
            out.append(p.resolve())
        except (OSError, ValueError, RuntimeError):
            continue
    return out


def _inside(path: Path, folder: Path) -> bool:
    if folder == Path(folder.anchor) or folder == Path.home():
        return False
    return path == folder or folder in path.parents


def _match_path_owner(paths: list[Path], inventory: list[tuple[Path, dict[str, Any]]]) -> tuple[Path | None, dict[str, Any] | None]:
    best: tuple[int, Path, dict[str, Any]] | None = None
    for folder, man in inventory:
        try:
            f = Path(folder).resolve()
        except OSError:
            continue
        for p in paths:
            if _inside(p, f):
                score = len(f.parts)
                if best is None or score > best[0]:
                    best = (score, Path(folder), man)
    return (best[1], best[2]) if best else (None, None)


def _inventory_owner(rid: str, inventory: list[tuple[Path, dict[str, Any]]]) -> tuple[Path | None, dict[str, Any] | None]:
    want = _aliases({}, rid)
    for folder, man in inventory:
        if L.slugify(rid) in _aliases(man, folder.name) or want & _aliases(man):
            return folder, man
    return None, {"id": rid}


def _rom_pidfile_owner(pid: int, chain: list[int], inventory: list[tuple[Path, dict[str, Any]]]) -> tuple[Path | None, dict[str, Any] | None]:
    """A ROM's own pidfile, ignored when it predates the process now using that number."""
    for folder, man in inventory:
        files: list[Path] = []
        try:
            files = list(Path(folder).glob("*.pid"))
            declared = man.get("pidfile")
            if isinstance(declared, str) and declared.strip():
                p = Path(declared)
                files.append(p if p.is_absolute() else Path(folder) / p)
        except OSError:
            continue
        for path in files:
            try:
                if not path.is_file() or path.stat().st_size > 4096:
                    continue
                text = path.read_text(encoding="utf-8-sig").strip()
                if text.startswith("{"):
                    doc = json.loads(text)
                    value = doc.get("pid") if isinstance(doc, dict) else None
                else:
                    doc = {}
                    value = text
                recorded = int(str(value))
                if recorded not in chain:
                    continue
                info = _process_info(recorded)
                if not info:
                    continue
                if doc.get("started") and str(doc["started"]) != str(info.get("started")):
                    continue
                epoch = info.get("epoch")
                if epoch is None or float(epoch) > path.stat().st_mtime + 1.0:
                    continue
                return Path(folder), man
            except (OSError, ValueError, TypeError):
                continue
    return None, None


def _owner_of_pid(pid: int, inventory: list[tuple[Path, dict[str, Any]]]) -> tuple[Path | None, dict[str, Any] | None]:
    if pid == os.getpid():
        return None, None
    chain = _pid_chain(pid)
    info = _process_info(pid)
    rid = _tracked_owner(pid, chain)
    if rid:
        return _inventory_owner(rid, inventory)

    token = str(info.get("token") or "")
    if token.startswith("folder:"):
        installed = Path(token[len("folder:"):])
        for folder, man in inventory:
            try:
                if Path(folder).resolve() == installed.resolve():
                    return Path(folder), man
            except OSError:
                pass

    # The listener itself comes first. Ancestors help when a child worker changed folders.
    all_paths: list[Path] = []
    for index, p in enumerate(chain if len(chain) else [pid]):
        proc = info if index == 0 else _process_info(p)
        cwd = proc.get("cwd")
        args = list(proc.get("args") or [])
        command = _command_paths(args, cwd)
        paths = command + ([cwd] if isinstance(cwd, Path) else [])
        all_paths.extend(paths)
        folder, man = _match_path_owner(paths, inventory)
        if man is not None:
            return folder, man
        if index == 0:
            folder, man = _rom_pidfile_owner(pid, chain, inventory)
            if man is not None:
                return folder, man

    # Name another ROM when its manifest identifies it; this is only for the conflict message.
    for p in all_paths[:8]:
        cur = p if p.is_dir() else p.parent
        for candidate in list((cur, *cur.parents))[:4]:
            man = L._manifest_in(candidate)
            if man:
                return candidate, man
    return None, None


def _conflict_message(rid: str, requested: dict[str, Any], owner: dict[str, Any] | None, owner_id: str = "") -> str:
    own = _display(requested, rid)
    other = _display(owner or {}, owner_id) if (owner or owner_id) else ""
    if not other or other == "This ROM":
        return f"{own} can't open because another program is using its port."
    return f"{own} can't open because {other} is using the same port."


def rom_port_conflict(rid: str, port: int) -> dict[str, Any] | None:
    """Return a refusal unless the server on the port is proven to belong to this ROM."""
    if not port:
        return None
    rid = L.slugify(rid)
    if not _port_is_listening(port):
        return None
    inventory = _port_inventory()
    requested: dict[str, Any] = {}
    mine = _aliases({}, rid)
    for folder, man in inventory:
        aliases = _aliases(man, folder.name if not man.get("id") else "")
        if rid in aliases or aliases & mine:
            if not requested:
                requested = man
            mine |= aliases

    desk = int(globals().get("DESK_PORT") or 0)
    if port == desk:
        return {"ok": False, "conflict": True, "id": rid, "port": port,
                "error": _conflict_message(rid, requested, {"title": "Rosewood"})}

    identities, health = _health_identity(port)
    if identities & mine:
        return None

    known_other: tuple[str, dict[str, Any]] | None = None
    for ident in identities:
        for folder, man in inventory:
            if ident in _aliases(man):
                known_other = (ident, man)
                break
        if known_other:
            break
        if _rom_install is not None and ident in _rom_install.DISPLAY_NAMES:
            known_other = (ident, {"id": ident})
            break

    def refusal(owner: dict[str, Any] | None, owner_id: str = "") -> dict[str, Any]:
        return {"ok": False, "conflict": True, "id": rid, "port": int(port),
                "error": _conflict_message(rid, requested, owner, owner_id)}

    if known_other:
        return refusal(known_other[1], known_other[0])

    pids = _listener_pids(port)
    owned = False
    unknown = False
    for pid in pids:
        folder, man = _owner_of_pid(pid, inventory)
        if man is not None:
            aliases = _aliases(man, Path(folder).name if folder is not None and not man.get("id") else "")
            if aliases & mine:
                # Only folders this host knows can prove ownership; other copies may still name a conflict.
                if any(folder is not None and Path(folder).resolve() == Path(f).resolve() for f, _ in inventory):
                    owned = True
                    continue
                unknown = True
                continue
            return refusal(man, str(man.get("id") or ""))
        unknown = True
    if owned and not unknown:
        return None
    if owned and unknown:
        return refusal(None)

    # Some ROMs report a friendly name in /api/health instead of their id.
    friendly = {str(requested.get(k) or "").strip().lower() for k in ("title", "name")}
    if identities and any(i in {L.slugify(x) for x in friendly if x} for i in identities):
        return None

    if not pids and not _port_is_listening(port):
        return None

    if identities:
        explicit = str(health.get("sku") or health.get("rom_id") or health.get("id") or "").strip()
        if explicit and re.fullmatch(r"[A-Za-z0-9]+[.-][A-Za-z0-9._-]+", explicit):
            return refusal({"id": explicit, "title": str(health.get("title") or "")} if health.get("title") else {"id": explicit}, explicit)
    return refusal(None)


def _conflict_body(message: str, accept_html: bool) -> tuple[bytes, str]:
    import html as _html
    if accept_html:
        body = ("<!doctype html><html><head><meta charset=\"utf-8\"><title>Can't open ROM</title>"
                "<meta name=\"color-scheme\" content=\"light dark\"></head>"
                "<body style=\"font:16px system-ui,sans-serif;display:grid;place-items:center;"
                "min-height:90vh;margin:0\"><p role=\"alert\">" + _html.escape(message) + "</p></body></html>")
        return body.encode("utf-8"), "text/html; charset=utf-8"
    return json.dumps({"ok": False, "conflict": True, "error": message}).encode("utf-8"), "application/json; charset=utf-8"


def _repair_for_launch(folder: Path) -> dict[str, Any]:
    """Repair host-installed copies; leave linked development folders untouched."""
    if _rom_install is None:
        return {}
    folder = Path(folder)
    try:
        managed = (folder / ".rom-installed.json").is_file()
        shelves = {Path(p).resolve() for p in L.shelf_dirs()}
        if not managed and folder.resolve().parent not in shelves:
            return L._manifest_in(folder)
        return _rom_install.repair_installed_port(folder)
    except OSError as exc:
        _log(f"port repair failed for {folder.name}: {exc}")
        return L._manifest_in(folder)


def _with_install_warnings(res: dict[str, Any]) -> dict[str, Any]:
    if not res.get("ok") or _rom_install is None:
        return res
    rid = str(res.get("id") or "")
    folder = res.get("install_dir") or res.get("folder")
    man: dict[str, Any] = {}
    inventory = _port_inventory()
    if folder:
        man = L._manifest_in(Path(str(folder))) or {}
    if not man:
        for f, m in inventory:
            if L.slugify(rid) in _aliases(m):
                folder, man = str(f), m
                break
    if not man:
        return res
    if not man.get("port") and res.get("port"):
        man = {**man, "port": res.get("port")}
    warnings = _rom_install.port_conflict_warnings(
        [_store_library(), *L.shelf_dirs()], man, Path(str(folder)) if folder else None, extra=inventory)
    if warnings:
        res = {**res, "warnings": warnings, "warning": " ".join(warnings)}
    if res.get("restarted_pid"):
        _remember_rom_pid(int(res["restarted_pid"]), L.slugify(rid))
    if res.get("action") in ("install", "update"):
        # Drop cached addresses for this ROM so the next launch uses its current port.
        key = L.slugify(rid)
        new_port = _rom_install.as_port(res.get("port"))
        old = OPEN.get(key)
        if old and new_port and old != new_port:
            OPEN.pop(key, None)
        rec = RECIPE.get(key)
        if rec and new_port and rec[0] != new_port:
            RECIPE.pop(key, None)
    return res


def _repair_duplicate_roms(rid: str | None = None) -> list[dict[str, Any]]:
    if _rom_install is None:
        return []
    try:
        libraries = list(dict.fromkeys([_store_library(), *L.shelf_dirs()]))
        owners: dict[int, str] = {}
        # Only pass processes that are still the same ones the host recorded.
        for pid, rec in _rom_tracks().items():
            if pid.isdigit():
                info = _process_info(int(pid)) if os.name == "nt" else {}
                if info and info.get("started") == rec.get("started"):
                    owners[int(pid)] = str(rec["id"])
        results = _rom_install.repair_duplicate_installs(libraries, rid, owner_pids=owners)
        for res in results:
            key = L.slugify(str(res["id"]))
            OPEN.pop(key, None)
            RECIPE.pop(key, None)
            if res.get("restarted_pid"):
                _remember_rom_pid(int(res["restarted_pid"]), key)
            _log(f"merged duplicate folders for {key}; previous copies saved in {res['archive']}")
        return results
    except (OSError, ValueError, RuntimeError) as exc:
        _log(f"duplicate ROM repair failed: {exc}")
        return []


def open_spec(rid: str, start: bool = True) -> dict[str, Any]:
    """Where a rom lives on the surface: its server (started quietly if cold),
    its local URL and its normal deck-host window size."""
    rid = L.slugify(rid)
    if _rom_install is not None:
        libraries = [_store_library(), *L.shelf_dirs()]
        if len(_rom_install.installed_copies(libraries, rid)) > 1:
            _repair_duplicate_roms(rid)
    tile = _tile(rid)
    if tile.get("coming_soon") or tile.get("broken"):
        return {"ok": False, "error": "that rom is not launchable yet"}
    recipes = (L.load_json(L.LAUNCHES).get("recipes") or {})
    rec = recipes.get(rid) or {}
    spawn: list[str] = []
    cwd: Path | None = None
    port: Any = rec.get("port")
    man: dict[str, Any] = {}
    size: tuple[int, int] | None = None
    title = str(tile.get("name") or rid)
    static_dir: Path | None = None
    if rec.get("run_script"):
        script = L.ALICE / rec["run_script"]
        if not script.is_file():
            current = L.find_seated(rid)
            if current:
                target = Path(current[0])
                for library in [_store_library(), *L.shelf_dirs()]:
                    try:
                        parts = Path(script).relative_to(library).parts
                    except ValueError:
                        continue
                    archive = Path(library) / ".retired-duplicates"
                    if len(parts) >= 2 and archive.is_dir() and any(
                        (batch / parts[0]).is_dir() for batch in archive.iterdir() if batch.is_dir()
                    ):
                        replacement = target.joinpath(*parts[1:])
                        if replacement.is_file():
                            script = replacement
                            port = current[1].get("port") or port
                            break
        if not script.is_file():
            return {"ok": False, "error": f"run script missing: {script}"}
        glass = L.shared_glass_spec(script, port, rid)
        if glass:
            spawn, cwd = list(glass["spawn"]), Path(glass["cwd"])
            size = (int(glass["width"]), int(glass["height"]))
            man = L._manifest_in(script.parent) or L._manifest_in(cwd)
        else:
            # run-in-deck-host.py beside server.py + rom.manifest (ABUJO, MEM-DECK-TECH shape)
            folder = script.parent
            man = L._manifest_in(folder) or {}
            if (folder / "server.py").is_file():
                spawn, cwd = [sys.executable, "server.py"], folder
            else:
                spawn = _argv(man.get("spawn"))
                if spawn and spawn[0].lower() in ("python", "python3", "py"):
                    spawn[0] = sys.executable
                if spawn:
                    cwd = folder
                else:
                    return {"ok": False, "error": "this rom only opens in its own window", "own_window": True}
        port = port or man.get("port")
        seated_update = L.find_seated(rid)
        if seated_update and (Path(seated_update[0]) / ".rom-installed.json").is_file():
            installed_folder, installed_man = seated_update
            if _rom_install is not None:
                installed_man = _repair_for_launch(installed_folder) or installed_man
                # A saved recipe must not override the port of a Store-installed package.
                if installed_man.get("port"):
                    try:
                        recipe_root = Path(script).resolve()
                        base = Path(installed_folder).resolve()
                        if base in recipe_root.parents:
                            port = installed_man["port"]
                    except OSError:
                        pass
    else:
        seated = L.find_seated(rid)
        if not seated:
            return {"ok": False, "error": "no such rom on this deck"}
        folder, man = seated
        original_port = man.get("port")
        repaired = _repair_for_launch(folder)
        if repaired and repaired.get("port") and repaired.get("port") != original_port:
            man = {**man, "port": repaired["port"]}
        if str(man.get("window") or "").lower() == "external":
            return open_external(rid, folder, man) if start else {"ok": False, "error": "external window rom"}
        man = L._launch_view(folder, man)
        port = man.get("port")
        if str(man.get("run_script") or "").strip():
            script = folder / str(man["run_script"])
            glass = L.shared_glass_spec(script, port, rid) if script.is_file() else None
            if not glass:
                return {"ok": False, "error": "this rom only opens in its own window", "own_window": True}
            spawn, cwd = list(glass["spawn"]), Path(glass["cwd"])
        elif str(man.get("spawn") or "").strip():
            spawn, cwd = _argv(man["spawn"]), folder
        elif str(man.get("url") or "").strip():
            pass
        else:
            rd = str(man.get("rom_dir") or "").strip()
            static_dir = folder if rd in ("", ".") else (folder / rd)
            if not (static_dir / "index.html").is_file():
                return {"ok": False, "error": "no index.html to show"}
        title = str(man.get("title") or title)
    w, h = _size_from(man, size)
    try:
        port_i = int(port) if port else None
    except (TypeError, ValueError):
        port_i = None
    health = ""
    if static_dir is not None:
        url = f"/cart/{rid}/"
        started = None
    elif str(man.get("url") or "").strip() and not spawn:
        url, started = str(man["url"]), None
    else:
        if not port_i:
            return {"ok": False, "error": "that rom has no stable port"}
        url = f"http://127.0.0.1:{port_i}/"
        started = None
        if spawn:
            RECIPE[rid] = (port_i, list(spawn), Path(cwd or HERE))
        conflict = rom_port_conflict(rid, port_i)
        if conflict:
            return {**conflict, "title": conflict["error"].split(" can't open", 1)[0], "width": w, "height": h}
        if start and not L.health_up(port_i):
            started = _start_quiet(spawn, cwd or HERE, title, owner=rid)
            if started:
                STARTED[port_i] = started
        if LAN_ON:  # lan-p1: one door; every rom window goes through /rom/<id>/ on the desk port
            url = f"/rom/{rid}/"
            health = url + "api/health"
        else:
            health = url + "api/health"  # warm check goes straight to the rom
            url = f"http://{HOST}:{proxy_for(port_i, rid)}/"  # seated through the desk proxy
    if port_i:
        OPEN[rid] = port_i
    if not health and url.startswith("http"):
        health = url.rstrip("/") + "/api/health"
    return {
        "ok": True,
        "id": rid,
        "title": str(man.get("title") or title),
        "chip": str(tile.get("chip_code") or man.get("sku") or ""),
        "url": url,
        "health": health,
        "port": port_i,
        "width": w,
        "height": h,
        "caption": CAPTION_H,
        "started_pid": started,
    }


def rom_ready(rid: str) -> dict[str, Any]:
    """Cartridge boot check: is the page this rom's window will load answering healthy?

    Static carts (/cart/) and already-served pages are ready at once. A server-backed rom is
    ready only when its window URL (desk proxy, or /rom/<id>/ with LAN on) answers with an
    HTTP status under 500. A proxy that is up while the rom behind it is still booting answers
    502, and a refused connection is not ready either. Never starts the rom."""
    # ARS-233: the dock's FIND window loads FIND_PORT's proxy, so check that page, not a seated copy's port
    if L.slugify(rid) == L.slugify("cc.fnd"):
        conflict = rom_port_conflict(L.slugify(rid), FIND_PORT)
        if conflict:
            return {**conflict, "ready": False}
        target = (f"http://{HOST}:{DESK_PORT}/rom/{L.slugify(rid)}/" if LAN_ON
                  else f"http://{HOST}:{proxy_for(FIND_PORT, L.slugify(rid))}/")
        status: int | None = None
        try:
            with urllib.request.urlopen(urllib.request.Request(target, method="GET"), timeout=2.0) as resp:
                status = int(resp.status)
                resp.read(256)
        except urllib.error.HTTPError as e:
            status = int(e.code)
        except Exception:
            status = None
        return {"ok": True, "ready": status is not None and status < 500, "static": False, "status": status}
    spec = open_spec(rid, start=False)
    if not spec.get("ok"):
        return {"ok": False, "ready": False, "error": spec.get("error") or "no such rom"}
    url = str(spec.get("url") or "")
    if not spec.get("port") or url.startswith("/cart/"):
        return {"ok": True, "ready": True, "static": True, "status": 200}
    target = url if url.startswith("http") else f"http://{HOST}:{DESK_PORT}{url}"
    status: int | None = None
    try:
        with urllib.request.urlopen(urllib.request.Request(target, method="GET"), timeout=2.0) as resp:
            status = int(resp.status)
            resp.read(256)
    except urllib.error.HTTPError as e:
        status = int(e.code)
    except Exception:
        status = None
    ready = status is not None and status < 500
    return {"ok": True, "ready": ready, "static": False, "status": status}


def static_cart_dir(rid: str) -> Path | None:
    seated = L.find_seated(rid)
    if not seated:
        return None
    folder, man = seated
    rd = str(man.get("rom_dir") or "").strip()
    d = folder if rd in ("", ".") else folder / rd
    return d if (d / "index.html").is_file() else None


# ---------- lifecycle: release what the desk started ----------

STARTED: dict[int, int] = {}   # rom port -> pid of the server the desk started
OPEN: dict[str, int] = {}      # rom id open on the desk -> its port
ALIVE = {"ping": 0.0, "bye": 0.0, "boot": time.time()}
IDLE_S = 150    # no desk page ping for this long -> shut down
BOOT_S = 300    # never had a desk page at all -> shut down (no hand-started orphans)
BYE_S = 4       # page said goodbye and nothing came back (a reload pings again)
TICK_S = 2      # watchdog loop step
WAKE_GAP_S = 30  # a step that took this much longer than TICK_S = the computer slept (lid shut) or stalled
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _launcher_window_uses(port: int) -> bool:
    """Is a Deck Host (launcher) window showing this rom? Then it is theirs too."""
    needle = f"127.0.0.1:{port}/"
    if sys.platform == "win32":
        cmd = ["powershell", "-NoProfile", "-Command",
               "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | % { $_.CommandLine }"]
    else:
        cmd = ["ps", "-eo", "args"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=_NOWIN).stdout
    except (OSError, subprocess.SubprocessError):
        return True  # can't tell: leave it running
    return any("deck_host" in ln and needle in ln for ln in out.splitlines())


def _kill_tree(pid: int) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           timeout=15, creationflags=_NOWIN)
        else:
            os.killpg(os.getpgid(pid), 15)
    except (OSError, subprocess.SubprocessError):
        pass


def release_port(port: int) -> str:
    """Stop a rom server the desk started, unless still open here or in a launcher window."""
    with LOCK:
        if port not in STARTED:
            return "not started by the desk"
        if port in OPEN.values():
            return "still open on the desk"
        if _launcher_window_uses(port):
            STARTED.pop(port, None)  # the launcher window shares it now; never ours to kill
            return "in use by a launcher window"
        pid = STARTED.pop(port)
    _kill_tree(pid)
    _log(f"released rom server port={port} pid={pid}")
    return "stopped"


def release(rid: str) -> str:
    port = OPEN.pop(L.slugify(rid), None)
    return release_port(port) if port else "not open"


def _log(msg: str) -> None:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def shutdown(why: str) -> None:
    _log(f"desk server shutting down: {why}")
    OPEN.clear()
    for port in list(STARTED):
        release_port(port)
    os._exit(0)


def _woke(prev: float, now: float) -> bool:
    """sleep-fix: the wall clock runs on while a laptop is suspended, the loop does not.
    One step that took far longer than TICK_S means the computer slept (or stalled); same test on Windows and Linux."""
    return now - prev > TICK_S + WAKE_GAP_S


def _watchdog() -> None:
    prev = time.time()
    wake = 0.0  # last time the computer came back from sleep: sleep never counts as idle
    while True:
        time.sleep(TICK_S)
        now, a = time.time(), ALIVE
        if _woke(prev, now):
            wake = now  # the page gets a fresh IDLE_S (BOOT_S with no page yet) to check in again
            _log(f"desk server: computer woke after {now - prev:.0f}s; idle clock restarts")
        prev = now
        if LAN_ON:  # lan host: stays up for other devices even when no desk page is open on this PC
            continue
        if a["bye"] and a["ping"] <= a["bye"] and now - a["bye"] > BYE_S:
            shutdown("desk page closed")
        if a["ping"] and now - max(a["ping"], wake) > IDLE_S:
            shutdown("no desk page for a while")
        if not a["ping"] and now - max(a["boot"], wake) > BOOT_S:
            shutdown("no desk page ever opened")


def leave_fullscreen() -> dict[str, Any]:
    """sleep-fix: Rosewood's run-surface.sh makes the Epiphany window full screen with wmctrl (the window
    manager's full screen, which the page itself cannot leave). Undo just that, on this computer's Surface
    window only. Linux only; Windows has no such window state to clear."""
    if not sys.platform.startswith("linux"):
        return {"ok": False, "error": "only on Linux"}
    try:
        out = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "error": "wmctrl is not installed"}
    ids = [ln.split()[0] for ln in out.splitlines() if "ROM Surface Desk" in ln and ln.split()]
    for wid in ids:
        try:
            subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "remove,fullscreen"], capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass
    return {"ok": bool(ids), "windows": len(ids)} if ids else {"ok": False, "error": "no Surface window found"}


# ---------- window memory ----------

def layout_path(who: str = "host") -> Path:
    """lan-p1: this PC keeps data/layout.json; each LAN guest gets data/layouts/<name>.json."""
    return LAYOUT if who == "host" else DATA / "layouts" / f"{lan_gate.clean_name(who)}.json"


def read_layout(who: str = "host") -> dict[str, Any]:
    data = load_json(layout_path(who))
    if not isinstance(data.get("windows"), dict):
        data["windows"] = {}
    settings = data.get("settings")
    cabdock = settings.get("cabdock") if isinstance(settings, dict) else None
    if not (isinstance(cabdock, dict) and "open" in cabdock) and not cab_installed():
        # CAB_MISSING 20261219: a fresh desk with no CAB installed starts with the CAB dock closed
        # (collapsed to its tab) instead of opening an empty dock that shows a 502.
        settings = dict(settings) if isinstance(settings, dict) else {}
        settings["cabdock"] = {**(cabdock if isinstance(cabdock, dict) else {}), "open": False}
        data["settings"] = settings
    return data


def _clean_cabdock(c: Any) -> dict[str, Any]:
    """The side dock's state: which edge, open or collapsed to its tab, popped out."""
    c = c if isinstance(c, dict) else {}
    return {"side": "left" if c.get("side") == "left" else "right",
            "open": bool(c.get("open", True)), "pop": bool(c.get("pop", False))}


def _normalize(doc: dict[str, Any]) -> dict[str, Any]:
    keep = {
        "view": doc.get("view") if isinstance(doc.get("view"), dict) else {},
        "windows": {},
        "dock": [L.slugify(str(x)) for x in (doc.get("dock") or []) if str(x).strip()][:64]
        if isinstance(doc.get("dock"), list) else [],
        "settings": {
            "edgeScroll": True if not isinstance(doc.get("settings"), dict) else bool(doc["settings"].get("edgeScroll", True)),
            "cabdock": _clean_cabdock((doc.get("settings") or {}).get("cabdock") if isinstance(doc.get("settings"), dict) else None),
        },
    }
    for k, v in (doc.get("windows") or {}).items():
        if not isinstance(v, dict):
            continue
        row = {}
        for f in ("x", "y", "w", "h", "z"):
            try:
                row[f] = round(float(v.get(f, 0)), 1)
            except (TypeError, ValueError):
                row[f] = 0
        try:
            wz = float(v.get("wz", 1) or 1)
        except (TypeError, ValueError):
            wz = 1.0
        row["wz"] = round(min(4.0, max(0.25, wz)), 3)
        row["open"] = bool(v.get("open"))
        # roseWEB (cc.web) / grokCHAT (cc.grk): remember the last page and the interior page zoom
        if "url" in v:
            u = str(v.get("url") or "").strip()
            if re.match(r"^https?://", u, re.I) and len(u) <= 2048 and "\\" not in u:
                row["url"] = u
        if "pageZoom" in v:
            try:
                row["pageZoom"] = round(min(5.0, max(0.25, float(v.get("pageZoom") or 1))), 3)
            except (TypeError, ValueError):
                row["pageZoom"] = 1.0
        if "min" in v:
            row["min"] = bool(v.get("min"))
        layer = str(v.get("layer") or "")
        if layer in ("pin", "bg"):
            row["layer"] = layer
            path = str(v.get("path") or "")
            if path.startswith("/pop.html") and "\\" not in path and "//" not in path:
                row["path"] = path[:500]
            title = str(v.get("title") or "").replace("\n", " ")[:120]
            if title:
                row["title"] = title
            parent = re.sub(r"[^a-zA-Z0-9._~-]+", "-", str(v.get("parent") or "")).strip("-._")[:96]
            if parent:
                row["parent"] = parent
            chip = str(v.get("chip") or "")[:40]
            if chip:
                row["chip"] = chip
            fit = str(v.get("fit") or "")
            if fit in ("center", "fill", "stretch", "tile"):
                row["fit"] = fit
        key = re.sub(r"[^a-zA-Z0-9._~-]+", "-", str(k)).strip("-._")[:96] or "win"
        keep["windows"][key] = row
    keep["groups"] = {}
    for k, v in (doc.get("groups") or {}).items() if isinstance(doc.get("groups"), dict) else []:
        g = _clean_group(v)
        key = _slug_id(k)
        if g is not None and key:
            keep["groups"][key] = g
    return keep


def _slug_id(k: Any) -> str:
    return re.sub(r"[^a-zA-Z0-9._~-]+", "-", str(k or "")).strip("-._")[:96]


def _clean_group(v: Any) -> dict[str, Any] | None:
    """groups-p1: a titled frame on the canvas holding roms (members' x/y are inside it)."""
    if not isinstance(v, dict):
        return None
    g: dict[str, Any] = {}
    for f, dflt in (("x", 0.0), ("y", 0.0), ("w", 640.0), ("h", 400.0)):
        try:
            g[f] = round(float(v.get(f, dflt)), 1)
        except (TypeError, ValueError):
            g[f] = dflt
    g["w"] = max(120.0, g["w"])
    g["h"] = max(80.0, g["h"])
    try:
        s = float(v.get("s", 1) or 1)
    except (TypeError, ValueError):
        s = 1.0
    g["s"] = round(min(3.0, max(0.2, s)), 3)
    g["title"] = str(v.get("title") or "Group").replace("\n", " ")[:80] or "Group"
    mem = v.get("members") if isinstance(v.get("members"), list) else []
    g["members"] = list(dict.fromkeys(m for m in (_slug_id(x) for x in mem) if m))[:64]
    g["c"] = bool(v.get("c"))
    return g


def _save_layout(keep: dict[str, Any], who: str) -> None:
    """Atomic write. Caller holds LOCK."""
    dest = layout_path(who)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(keep, indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)


def write_layout(doc: dict[str, Any], who: str = "host") -> None:
    keep = _normalize(doc)
    with LOCK:
        _save_layout(keep, who)


# ---------- sync-p2: per-item ops + push to every desk window (SSE) ----------
# A window sends only what it touched: {src, ops:[{t:"win",id,row} | {t:"win-del",id} |
# {t:"dock",dock} | {t:"settings",settings} | {t:"view",view}]}. The server applies them to
# layout.json under LOCK and pushes the cleaned ops to the other windows. "view" (the main
# window's camera) is saved but never pushed: pan/zoom is per window.

SUBS: list[tuple[str, Any]] = []  # (who, queue.Queue)
SUBS_LOCK = threading.Lock()


def apply_ops(ops: list, who: str) -> list[dict[str, Any]]:
    done: list[dict[str, Any]] = []
    with LOCK:
        cur = read_layout(who)
        cur.setdefault("view", {})
        cur.setdefault("dock", [])
        cur.setdefault("settings", {"edgeScroll": True})
        if not isinstance(cur.get("groups"), dict):
            cur["groups"] = {}
        for op in ops[:200]:
            if not isinstance(op, dict):
                continue
            t = op.get("t")
            if t == "win" and isinstance(op.get("row"), dict):
                one = _normalize({"windows": {str(op.get("id") or ""): op["row"]}})["windows"]
                for k, row in one.items():
                    cur["windows"][k] = row
                    done.append({"t": "win", "id": k, "row": row})
            elif t == "win-del":
                k = re.sub(r"[^a-zA-Z0-9._~-]+", "-", str(op.get("id") or "")).strip("-._")[:96]
                if k and cur["windows"].pop(k, None) is not None:
                    done.append({"t": "win-del", "id": k})
            elif t == "group":
                k, g = _slug_id(op.get("id")), _clean_group(op.get("row"))
                if k and g is not None:
                    # a rom sits in one group at most
                    for ok, og in cur["groups"].items():
                        if ok != k and isinstance(og, dict) and isinstance(og.get("members"), list):
                            og["members"] = [m for m in og["members"] if m not in g["members"]]
                    cur["groups"][k] = g
                    done.append({"t": "group", "id": k, "row": g})
            elif t == "group-del":
                k = _slug_id(op.get("id"))
                if k and cur["groups"].pop(k, None) is not None:
                    done.append({"t": "group-del", "id": k})
            elif t == "dock" and isinstance(op.get("dock"), list):
                cur["dock"] = _normalize({"dock": op["dock"]})["dock"]
                done.append({"t": "dock", "dock": cur["dock"]})
            elif t == "settings" and isinstance(op.get("settings"), dict):
                cur["settings"] = _normalize({"settings": op["settings"]})["settings"]
                done.append({"t": "settings", "settings": cur["settings"]})
            elif t == "view" and isinstance(op.get("view"), dict):
                try:
                    cur["view"] = {f: float(op["view"].get(f, 0)) for f in ("x", "y", "z")}
                except (TypeError, ValueError):
                    pass
        _save_layout(cur, who)
    return done


def broadcast(who: str, src: str, ops: list[dict[str, Any]]) -> None:
    if not ops:
        return
    msg = json.dumps({"src": src, "ops": ops}, ensure_ascii=False)
    with SUBS_LOCK:
        for w, q in SUBS:
            if w == who:
                q.put(msg)


# ---------- lan-p1: one door (/rom/<id>/ + launcher relays) ----------

_ROM_PATH_RE = re.compile(r"^/rom/([^/?#]+)(.*)$")
_REF_ROM_RE = re.compile(r"^/rom/([^/?#]+)/")
# lanzoom: keep desk-global /skins/ /fonts/ /mypi/ /__desk/ /__lan/ on the desk origin
_ATTR_RE = re.compile(
    rb"""((?:src|href|action|poster)\s*=\s*["'])/(?!/|skins/|fonts/|mypi/|__desk/|__lan/)""",
    re.I,
)
_CSSURL_RE = re.compile(
    rb"""(url\(\s*["']?)/(?!/|skins/|fonts/|mypi/|__desk/|__lan/)""",
    re.I,
)
HOST_ONLY_POST = {"/api/settings/grokchat", "/api/install", "/api/store/install", "/api/store/uninstall", "/api/link", "/api/release", "/api/own-window", "/api/bye", "/api/grok", "/api/update/check", "/api/update/apply", "/api/surface/update-apply", "/api/surface/restart", "/api/surface/desktop-shell", "/api/window/leave-fullscreen"}
HOST_ONLY_RE = re.compile(r"^/api/rom/[^/]+/(restart|focus)$")


def rom_port(rid: str) -> int | None:
    if rid == L.slugify("cc.cab"):
        return CAB_PORT  # the side dock's rom: not a launcher tile
    if rid == L.slugify("cc.fnd"):
        return FIND_PORT  # the FIND dock button's rom
    port = OPEN.get(rid) or (RECIPE.get(rid) or (None,))[0]
    if not port:
        spec = open_spec(rid, start=False)
        port = spec.get("port") if spec.get("ok") else None
    try:
        return int(port) if port else None
    except (TypeError, ValueError):
        return None


def rom_rewrite(raw: bytes, rid: str, port: int, ctype: str) -> bytes:
    """Point a rom page's root paths and 127.0.0.1 links at the desk's one door."""
    pre = f"/rom/{quote(rid)}".encode("utf-8")
    if "html" in ctype:
        raw = _ATTR_RE.sub(lambda m: m.group(1) + pre + b"/", raw)
    if "html" in ctype or "css" in ctype:
        raw = _CSSURL_RE.sub(lambda m: m.group(1) + pre + b"/", raw)
    for h in (b"127.0.0.1", b"localhost"):
        raw = raw.replace(b"http://" + h + b":" + str(port).encode() + b"/", pre + b"/")
        raw = raw.replace(b"http://" + h + b":" + str(LAUNCHER_PORT).encode() + b"/", b"/")
        raw = raw.replace(b"http://" + h + b":" + str(DESK_PORT).encode() + b"/", b"/")
    return raw


def _strip_desk_cookies(raw: str) -> str:
    """The desk's own login cookies stay at the desk; roms get the rest."""
    keep = []
    for part in str(raw or "").split(";"):
        name = part.split("=", 1)[0].strip()
        if name in (accounts.COOKIE, accounts.OLD_COOKIE) or not part.strip():
            continue
        keep.append(part.strip())
    return "; ".join(keep)


def _launcher_up() -> bool:
    """True when the ROM Deck launcher answers on its port (a connect only, no request)."""
    try:
        socket.create_connection((HOST, LAUNCHER_PORT), timeout=0.3).close()
        return True
    except OSError:
        return False


def forward(h: Any, port: int, upath: str, rid: str | None) -> None:
    """Relay one request to a local server. rid set = a seated rom (rewrite + embed)."""
    try:
        n = int(h.headers.get("Content-Length") or 0)
    except ValueError:
        n = 0
    body = h.rfile.read(n) if n > 0 else None
    up_host = f"{HOST}:{port}"
    me = str(h.headers.get("Host") or f"{HOST}:{DESK_PORT}")
    hdrs = {}
    for k, v in h.headers.items():
        lk = k.lower()
        if lk in _HOP or lk in ("host", "accept-encoding") or lk.startswith("x-surface-"):
            continue  # acct-p4: a client can never hand a rom its own X-Surface-* identity
        if lk == "cookie":
            v = _strip_desk_cookies(v)
            if not v:
                continue
        if lk in ("origin", "referer"):
            v = v.replace(me, up_host)
            if rid:
                v = v.replace(f"{up_host}/rom/{quote(rid)}/", f"{up_host}/")
        hdrs[k] = v
    hdrs["Host"] = up_host
    hdrs["Accept-Encoding"] = "identity"
    if rid:
        conflict = rom_port_conflict(rid, port)
        if conflict:
            data, ctype = _conflict_body(conflict["error"], "text/html" in str(h.headers.get("Accept") or ""))
            h.send_response(409, "Conflict")
            h.send_header("Content-Type", ctype)
            h.send_header("Content-Length", str(len(data)))
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
            if h.command != "HEAD":
                h.wfile.write(data)
            h.close_connection = True
            return
    ident = getattr(h, "ident", None)
    if ACCOUNTS_ON and SESS_SECRET and ident is not None:
        hdrs.update(accounts.signed_headers(ident.account, ident.profile, ident.role, SESS_SECRET))
    conn = http.client.HTTPConnection(HOST, port, timeout=300)
    try:
        conn.request(h.command, upath or "/", body=body, headers=hdrs)
        r = conn.getresponse()
    except OSError:
        h.send_error(502, "rom server did not answer")
        return
    h.close_connection = True
    try:
        ctype = (r.getheader("Content-Type") or "").lower()
        ok = 200 <= r.status < 300 and h.command == "GET"
        text = rid and ok and any(t in ctype for t in ("html", "css", "javascript"))
        raw = None
        if text:
            raw = rom_rewrite(r.read(), rid, port, ctype)
            if "html" in ctype:
                raw = desk_inject(raw, rid)
        h.send_response(r.status, r.reason)
        pre = f"/rom/{quote(rid)}" if rid else ""
        for k, v in r.getheaders():
            lk = k.lower()
            if lk in _HOP or (lk == "cache-control" and raw is not None):
                continue
            if lk == "location" and rid:
                v = v.replace(f"http://{up_host}/", pre + "/").replace(f"http://localhost:{port}/", pre + "/")
                if v.startswith("/") and not v.startswith("//") and not v.startswith(pre + "/"):
                    v = pre + v
            h.send_header(k, v)
        if upath.startswith("/skins/") and not any(k.lower() == "access-control-allow-origin" for k, _ in r.getheaders()):
            h.send_header("Access-Control-Allow-Origin", "*")
        if raw is not None:
            h.send_header("Content-Length", str(len(raw)))
            h.send_header("Cache-Control", "no-store")
            h.end_headers()
            h.wfile.write(raw)
            return
        clen = r.getheader("Content-Length")
        if clen:
            h.send_header("Content-Length", clen)
        h.end_headers()
        if h.command == "HEAD":
            return
        while True:
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
            if not chunk:
                break
            h.wfile.write(chunk)
            h.wfile.flush()
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()


# ---------- http ----------

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, directory=str(ROM), **k)

    def log_message(self, fmt: str, *args: Any) -> None:
        if sys.stderr is None:  # surface-fix: pythonw spawn (launcher tile) has no stderr
            return
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # lan-p1: who is asking ("host" = this PC), the passphrase gate, and the one door
    # acct-p1/p2: with accounts on, who = the active profile (mindset) id and role decides
    # host-only actions; loopback is trusted as the owner but follows the profile cookie or
    # the owner's last-used mindset instead of a fixed "host" desk.
    who = "host"
    role = "owner"
    ident: Any = None
    lid: Any = None  # accounts off: the active local mindset

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        self.who, self.role, self.ident, self.lid = "host", "owner", None, None
        feed_path = urlparse(self.path).path
        if feed_path.startswith("/__code/"):  # code feed: its own HMAC lock (update.local), before the desk's door
            updater.serve_feed(self, feed_path)
            self.close_connection = True
            return False
        if feed_path.startswith("/api/dictate") and not lan_gate.is_local(self):  # dictation: another Surface, signed only
            dictation.handle_remote(self, feed_path)
            self.close_connection = True
            return False
        if ACCOUNTS_ON:
            if not accounts.gate(self, SESS_SECRET, "ROM Surface", USERS):
                return False
            ident = accounts.identify(self, SESS_SECRET, USERS)
            if ident is None:  # gate passed, so this is only a race with a deleted account
                self._json(401, {"ok": False, "error": "sign in needed"})
                return False
            self.ident, self.who, self.role = ident, ident.profile, ident.role
            return True
        if LOCAL_MINDSETS:
            try:
                lid = _local_ident()
            except OSError:
                lid = None
            if lid is not None:
                self.who = lid.profile  # layouts, desk style and fragments follow the mindset
                self.lid = lid
            return True
        if not LAN_ON:
            return True
        if not lan_gate.gate(self, LAN_PASS, "srf_lan", "ROM Surface"):
            return False
        self.who = lan_gate.viewer(self, LAN_PASS, "srf_lan") or "guest"
        self.role = "owner" if self.who == "host" else "guest"
        return True

    def _rom_ok(self, rid: str) -> bool:
        """acct-p4: may this profile see / open / reach this rom? Owner default = all."""
        if not ACCOUNTS_ON:
            return True
        return accounts.rom_allowed(self.ident, L.slugify(rid), USERS)

    def _deny_rom(self, rid: str) -> None:
        self._json(403, {"ok": False, "error": f"{rid}: not on this desk's rom list"})

    def _profile_info(self) -> dict[str, Any]:
        if not ACCOUNTS_ON or self.ident is None:
            out = {"accounts": False, "who": self.who, "role": self.role}
            if self.lid is not None:  # accounts off: the local owner's mindsets
                acct = accounts.load_account(accounts.OWNER_SLUG, LOCAL_ROOT) or {}
                out.update({"mindsets": True, "profile": self.lid.profile, "display": self.lid.display, "local": True,
                            "profiles": accounts.public_profiles(acct)})
            return out
        acct = accounts.load_account(self.ident.account, USERS) or {}
        prof = accounts.find_profile(acct, self.ident.profile) or {}
        code = str(prof.get("skin") or "")
        skin = _skin_public(code) if code else None
        if skin is not None:
            skin = tints.attach(skin, self.ident.account, self.ident.profile)
        out = {
            "accounts": True,
            "who": self.who,
            "account": self.ident.account,
            "account_display": self.ident.account_display,
            "profile": self.ident.profile,
            "display": self.ident.display,
            "role": self.role,
            "skin": skin,
            "local": lan_gate.is_local(self),
            "profiles": accounts.public_profiles(acct) if self.role == "owner" else [],
            "limited": bool(prof.get("roms")) or self.role != "owner",
        }
        return out

    def _style(self, method: str, path: str, data: dict[str, Any]) -> bool:
        """deskstyle-p1: this desk's own style only (profile with accounts on, else who)."""
        if not path.startswith("/api/deskstyle"):
            return False
        if ACCOUNTS_ON and self.ident is not None:
            prof, title = self.ident.profile, self.ident.display or self.ident.profile
        else:
            prof, title = self.who, ("Studio" if self.who == "host" else self.who)
        return deskstyle.handle(self, method, path, data, prof, self.role, title)

    def _routed(self) -> bool:
        """/rom/<id>/..., /skins/ + /fonts/ relays, and rom pages' stray root paths."""
        path = urlparse(self.path).path
        if path.startswith(("/skins/", "/fonts/", "/mypi/")):  # relays work with LAN on or off
            if ACCOUNTS_ON and self._profile_skin_route(path):
                return True
            if self.command not in ("GET", "HEAD") and self.role != "owner":
                self._json(403, {"ok": False, "error": "host only"})
                return True
            if self.command == "POST" and path == "/skins/active" and not _launcher_up():
                code = str(self._body().get("code") or "").strip()
                res = L.skin_set(code)
                self._json(200 if res.get("ok") else 400, res)
                return True
            if self.command in ("GET", "HEAD") and path.startswith("/mypi/") and not _launcher_up():
                rel = unquote(path[len("/mypi/"):]).lstrip("/")
                mypi_root = (HERE.parent / ".mypi").resolve()
                target = (mypi_root / rel).resolve()
                if str(target).startswith(str(mypi_root)) and target.is_file():
                    raw = target.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    if self.command == "GET":
                        self.wfile.write(raw)
                    return True
            if self.command in ("GET", "HEAD") and path.startswith("/skins/"):
                if path == "/skins/current":
                    # Hosted roms ask for the one current skin. Answer from this desk so a
                    # missing or non-launcher process on 43170 cannot 404 without CORS.
                    skin = L.skin_active()
                    self._json(200, {"ok": True, "skin": skin, "from": "desk", "rev": 0})
                    return True
                if path in ("/skins/active", "/skins/list", "/skins/rev") and not _launcher_up():
                    self._skins_without_launcher(path)
                    return True
                if _dsc_serve is not None and _dsc_serve.try_serve(self, path, start=_SKINS_DIR):
                    return True
            forward(self, LAUNCHER_PORT, self.path, None)
            return True
        if not LAN_ON:
            return False
        m = _ROM_PATH_RE.match(self.path)
        if m:
            rid = L.slugify(unquote(m.group(1)))
            rest = m.group(2)
            if not rest.startswith("/"):
                self.send_response(301)
                self.send_header("Location", f"/rom/{quote(rid)}/{rest}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True
            if not self._rom_ok(rid):
                self._deny_rom(rid)
                return True
            port = rom_port(rid)
            if not port:
                self._json(404, {"ok": False, "error": f"{rid}: no server to reach"})
                return True
            forward(self, port, rest, rid)
            return True
        if not path.startswith(("/__desk/", "/__lan/", "/api/rom/", "/cart/")):
            ref = urlparse(str(self.headers.get("Referer") or "")).path
            r = _REF_ROM_RE.match(ref)
            if r:
                rid = L.slugify(unquote(r.group(1)))
                if not self._rom_ok(rid):
                    self._deny_rom(rid)
                    return True
                port = rom_port(rid)
                if port:
                    forward(self, port, self.path, rid)
                    return True
        return False

    def _skins_without_launcher(self, path: str) -> None:
        """The same three answers the launcher gives, from the launcher code this process already loads (L)."""
        if path == "/skins/rev":
            self._json(200, {"ok": True, "rev": 0})
        elif path == "/skins/active":
            self._json(200, {"ok": True, "skin": L.skin_active()})
        else:
            self._json(200, {"ok": True, "active": L.skin_active(), "skins": [L.skin_public(x) for x in L.skin_list()]})

    def _profile_skin_route(self, path: str) -> bool:
        """acct-p3: skins are per profile. Reads of the active skin and Use go to the
        profile; the machine-wide active.json (launcher) is never written from here.
        mindset-tint 20261120: colorway overrides live per mindset in data/tints.json."""
        if path == "/skins/tint" and self.command == "POST":
            body = self._body()
            stored, err = tints.set_tint(
                self.ident.account, self.ident.profile,
                str(body.get("code") or ""), body.get("tint") if "tint" in body else "")
            if err:
                self._json(400, {"ok": False, "error": err})
                return True
            code = tints.clean_skin(str(body.get("code") or ""))
            pub = _skin_public(code) if code else None
            skin = tints.attach(pub, self.ident.account, self.ident.profile) if pub else None
            self._json(200, {"ok": True, "tint": stored, "skin": skin, "profile": self.ident.profile})
            return True
        if path == "/skins/tint/migrate" and self.command == "POST":
            body = self._body()
            legacy = body.get("tints") if isinstance(body.get("tints"), dict) else {}
            self._json(200, tints.migrate(legacy, self._tint_identities()))
            return True
        if path == "/skins/active" and self.command == "POST":
            code = str(self._body().get("code") or "").strip()
            pub = _skin_public(code)
            if pub is None:
                self._json(400, {"ok": False, "error": f"no skin {code}"})
                return True
            accounts.set_profile_skin(self.ident.account, self.ident.profile, code, USERS)
            skin = tints.attach(pub, self.ident.account, self.ident.profile)
            self._json(200, {"ok": True, "skin": skin, "profile": self.ident.profile})
            return True
        if path in ("/skins/active", "/skins/list") and self.command in ("GET", "HEAD"):
            acct = accounts.load_account(self.ident.account, USERS) or {}
            prof = accounts.find_profile(acct, self.ident.profile) or {}
            mine = _skin_public(str(prof.get("skin") or "")) if prof.get("skin") else None
            active = mine or L.skin_active()
            active = tints.attach(active, self.ident.account, self.ident.profile)
            if path == "/skins/active":
                self._json(200, {"ok": True, "skin": active, "profile": self.ident.profile})
            else:
                skins = [tints.enrich(L.skin_public(x), _skin_tokens_css(str(x.get("code") or "")))
                         for x in L.skin_list()]
                self._json(200, {"ok": True, "active": active, "profile": self.ident.profile,
                                 "skins": skins})
            return True
        return False

    def _tint_identities(self) -> list[tuple[str, str]]:
        """Every account/profile in this users dir, for first-load color seeding.

        Read-only: never writes account.yaml. Scratch tests point USERS at a temp dir.
        """
        out: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        slugs: list[str] = []
        if USERS.is_dir():
            slugs = [p.name for p in USERS.iterdir() if p.is_dir()]
        if self.ident is not None and self.ident.account not in slugs:
            slugs.append(self.ident.account)
        for slug in slugs:
            acct = accounts.load_account(slug, USERS) or {}
            for prof in acct.get("profiles") or []:
                pid = str(prof.get("id") or "")
                row = (slug, pid)
                if pid and row not in seen:
                    seen.add(row)
                    out.append(row)
        return out

    def _host_only(self) -> bool:
        if self.role == "owner":
            return False
        path = urlparse(self.path).path
        if path == "/api/external" or (self.command == "POST" and (path in HOST_ONLY_POST or HOST_ONLY_RE.match(path))):
            self._json(403, {"ok": False, "error": "host only"})
            return True
        return False

    def _update(self, what: str) -> None:
        """Update button: check what the source has, or apply it (code only) and restart Surface."""
        s = updater.settings()
        if not updater.button_on(s):
            self._json(400, {"ok": False, "error": "no update source on this machine"})
            return
        try:
            res = updater.check(DATA, s) if what == "check" else updater.apply(DATA, s)
        except ValueError as e:
            self._json(502, {"ok": False, "error": str(e)})
            return
        except OSError as e:
            self._json(500, {"ok": False, "error": f"could not write the update ({type(e).__name__})"})
            return
        if what == "apply":
            res["restarting"] = bool(res.get("changed"))
            res["boot_id"] = surface_restart.BOOT_ID
            _log(f"update: {res.get('changed')} files, build {str(res.get('build'))[:12]}")
            if res.get("changed") and not s["restart_cmd"].strip():
                surface_restart.STATE["feed_changed"] = True
                _, restart = surface_restart.schedule(sys.modules[__name__], delay=1.5)
                res["restarting"] = bool(restart.get("restarting"))
                if not res["restarting"]:
                    res["restart_error"] = restart.get("error") or "Rosewood did not restart."
        self._json(200, res)
        if what == "apply" and res.get("changed") and s["restart_cmd"].strip():
            updater.restart(s)

    def _other(self) -> None:
        if self._routed():
            return
        self._json(405, {"ok": False, "error": "method not allowed"})

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _other

    def do_HEAD(self) -> None:
        if self._routed():
            return
        super().do_HEAD()

    def _bytes(self, code: int, ctype: str, raw: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _json(self, code: int, obj: Any) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if self.path.startswith(("/api/rom/", "/skins/")):
            self.send_header("Access-Control-Allow-Origin", "*")  # rom iframes sit on their own ports (they read the active skin)
        self.end_headers()
        self.wfile.write(raw)

    def _events(self) -> None:
        """sync-p2: server-sent events, one stream per desk window."""
        import queue
        q: Any = queue.Queue()
        me = (self.who, q)
        with SUBS_LOCK:
            SUBS.append(me)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(b": hi\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    out = ("data: " + msg + "\n\n").encode("utf-8")
                except queue.Empty:
                    out = b": ping\n\n"
                self.wfile.write(out)
                self.wfile.flush()
        except (OSError, ValueError):
            pass
        finally:
            with SUBS_LOCK:
                if me in SUBS:
                    SUBS.remove(me)
            self.close_connection = True

    def _body(self) -> dict[str, Any]:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 2_000_000:
            return {}
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def do_GET(self) -> None:
        if self._routed() or self._host_only():
            return
        if urlparse(self.path).path.startswith("/api/drive"):
            self._drive_get(urlparse(self.path).path)
            return
        if urlparse(self.path).path == "/api/mira/lock":
            self._mira_cli("/api/mira/lock", listing=True)
            return
        if urlparse(self.path).path == "/api/mira/cli/list":
            self._mira_cli("/api/mira/cli/list", listing=True)
            return
        if urlparse(self.path).path == "/api/mira/sessions" or urlparse(self.path).path.startswith("/api/mira/sessions/"):
            self._mira_sessions(urlparse(self.path).path, writing=False)
            return
        path = urlparse(self.path).path
        if dictation.handle_local(self, path):
            return
        if fragments.handle(self, "GET", path, {}, self.who):
            return
        if self._style("GET", path, {}):
            return
        if path == "/api/folders":
            try:
                _folder_registry.protect_registry(folder_registry_path())
            except OSError as exc:
                _log(f"folders: registry protection failed: {exc}")
            rows, removed, _, _ = _folder_registry.read_registry(folder_registry_path())
            self._json(200, {"ok": True, "path": str(folder_registry_path()), "connectors": rows, "removed": removed})
            return
        if path == "/api/health":
            self._json(200, surface_health(getattr(self, "role", "owner") == "owner"))
            return
        if path == "/api/ready":
            # cartridge boot: the window asks here until the rom's page answers healthy
            rid = str((parse_qs(urlparse(self.path).query).get("id") or [""])[0]).strip()
            if not rid:
                self._json(400, {"ok": False, "ready": False, "error": "id required"})
                return
            if not self._rom_ok(L.slugify(rid)):
                self._deny_rom(L.slugify(rid))
                return
            res = rom_ready(rid)
            self._json(200 if res.get("ok") else 404, res)
            return
        if path == "/api/colorpick/favorites":  # colorpick-s1: read-only; never writes her favorites.json
            self._json(200, {"ok": True, **colorpick_favs.read_clr_favorites()})
            return
        if path == "/api/config":
            cfg = config()
            self._json(200, {"ok": True, "os_label": str(cfg.get("os_label") or "Rosewood OS"), "sku": SKU,
                             "grok": grok_pill_ok(), "update": updater.button_on(),
                             "about": ABOUT, **self._profile_info()})
            return
        if path == "/api/profile":
            self._json(200, {"ok": True, **self._profile_info()})
            return
        if path == "/api/accounts":
            if self.role != "owner" or not ACCOUNTS_ON:
                self._json(403, {"ok": False, "error": "owner only"})
                return
            acct = accounts.load_account(accounts.OWNER_SLUG, USERS) or {}
            self._json(200, {"ok": True,
                             "profiles": [{"id": p["id"], "display": p["display"], "skin": p.get("skin") or "",
                                           "veil": p.get("veil") or "", "roms": list(p.get("roms") or [])}
                                          for p in acct.get("profiles") or []],
                             "guests": [dict(g, style=deskstyle.guest_allowed(str(g.get("name") or "")))
                                        for g in accounts.list_guests(USERS)],
                             "roms": [{"id": t.get("id"), "title": t.get("title") or t.get("name") or t.get("id")}
                                      for t in L.merge_tiles() if t.get("id") and t.get("id") != "rom-surface"]})
            return
        if path == "/api/cabdock":
            # the side dock's cc.cab: start it quietly if it is down (host only); the desk does
            # not own it, so release/shutdown never stop it
            rid = L.slugify("cc.cab")
            if not self._rom_ok(rid):
                self._json(200, {"ok": False, "blocked": True, "id": rid, "error": "cab is not on this desk's rom list"})
                return
            conflict = rom_port_conflict(rid, CAB_PORT)
            if conflict:
                self._json(200, conflict)
                return
            up = bool(L.health_up(CAB_PORT))
            cab_srv = _cab_server()  # ARS-235: sibling checkout or seated sideCAB cartridge
            if not up and self.role == "owner" and cab_srv is not None:
                pid = _start_quiet([sys.executable, "server.py"], cab_srv, "CAB", owner=rid)
            if not up and cab_srv is None:
                # CAB_MISSING 20261219: nothing to load; the desk shows a friendly note instead of a 502 page
                self._json(200, {"ok": True, "id": rid, "installed": False, "up": False})
                return
            url = f"/rom/{rid}/" if LAN_ON else f"http://{HOST}:{proxy_for(CAB_PORT, rid)}/"
            self._json(200, {"ok": True, "id": rid, "url": url, "up": up, "installed": True})
            return
        if path == "/api/finddock":
            # the dock's FIND button: cc.fnd, started quietly if down (host only); read-only, the desk
            # does not own it, so release/shutdown never stop it
            rid = L.slugify("cc.fnd")
            if not self._rom_ok(rid):
                self._json(200, {"ok": False, "blocked": True, "id": rid, "error": "FIND is not on this desk's rom list"})
                return
            conflict = rom_port_conflict(rid, FIND_PORT)
            if conflict:
                self._json(200, conflict)
                return
            up = bool(L.health_up(FIND_PORT))
            # ARS-233: fileFIND not on this desk -> say so; the desk shows an install note instead of a 502 page
            if not up and _find_server() is None and _find_seated_dir() is None:
                self._json(200, {"ok": True, "id": rid, "installed": False, "up": False})
                return
            srv = _find_server()
            if not up and self.role == "owner" and srv is not None:
                pid = _start_quiet([sys.executable, "server.py"], srv, "FIND", owner=rid)
            url = f"/rom/{rid}/" if LAN_ON else f"http://{HOST}:{proxy_for(FIND_PORT, rid)}/"
            self._json(200, {"ok": True, "id": rid, "url": url, "up": up, "installed": True})
            return
        if path == "/api/surface/update-status":  # ARS-240: Rosewood OS checker (read-only)
            q = parse_qs(urlparse(self.path).query)
            check = (q.get("check", ["0"])[0] in ("1", "true", "yes"))
            self._json(200, surface_update_status(check=check))
            return
        if path == "/api/help/booklets":
            self._json(200, {"ok": True, "booklets": help_booklets()})
            return
        if path == "/api/store":
            qs = parse_qs(urlparse(self.path).query)
            fresh = any(qs.get(k, ["0"])[0] in ("1", "true", "yes") for k in ("fresh", "force"))
            self._json(200, _store_catalog(fresh=fresh))
            return
        if path == "/api/tiles":
            tiles = [t for t in L.merge_tiles() if t.get("id") != "rom-surface" and self._rom_ok(str(t.get("id") or ""))]
            for t in tiles:
                t["warm"] = bool(t.get("port")) and L.health_up(int(t["port"]))
            self._json(200, {"ok": True, "tiles": tiles})
            return
        if path == "/api/external":
            self._json(200, {"ok": True, "roms": external_running()})
            return
        if path == "/api/alive":
            if not LAN_ON or lan_gate.is_local(self):  # lan-p1: only this PC keeps the desk alive
                ALIVE["ping"] = time.time()
            self._json(200, {"ok": True})
            return
        if path == "/api/layout":
            self._json(200, {"ok": True, **read_layout(self.who),
                             "grokchatStart": public_grokchat_start(self)})
            return
        if path == "/api/settings/grokchat":
            if not mira_cli.origin_ok(self.headers):
                self._json(403, {"ok": False, "error": "This setting answers only the desk's own page."})
                return
            self._json(200, public_grokchat_start(self))
            return
        if path == "/api/events":
            self._events()
            return
        m = re.match(r"^/api/rom/([^/]+)/stamp$", path)
        if m:
            self._json(200, {"ok": True, "stamp": STAMP.get(L.slugify(unquote(m.group(1))), 0)})
            return
        if path in ("/__desk/embed.js", "/__desk/caption.js"):
            f = (ROM / "desk-embed.js") if path.endswith("embed.js") else CAPTION_JS
            try:
                raw = f.read_bytes()
            except OSError:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path.startswith("/cart/"):
            bits = path.split("/", 3)
            rid = L.slugify(unquote(bits[2])) if len(bits) > 2 else ""
            if rid and not self._rom_ok(rid):
                self._deny_rom(rid)
                return
            base = static_cart_dir(rid) if rid else None
            rest = unquote(bits[3]) if len(bits) > 3 else ""
            if base is None:
                self.send_error(404)
                return
            target = (base / (rest or "index.html")).resolve()
            try:
                target.relative_to(base.resolve())
            except ValueError:
                self.send_error(403)
                return
            if target.is_dir():
                target = target / "index.html"
            if not target.is_file():
                self.send_error(404)
                return
            raw = target.read_bytes()
            if target.suffix.lower() in (".html", ".htm"):
                raw = desk_inject(raw, rid)
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        return super().do_GET()

    def _accounts_post(self, path: str, data: dict[str, Any]) -> bool:
        """acct-p1/p2/p4/p5: switch mindset, add or rename a mindset, guests, rom lists. Never echoes a password."""
        if not ACCOUNTS_ON and self.lid is not None:  # accounts off: switch and new only
            if path == "/api/profile/switch":
                ident = accounts.set_last_profile(accounts.OWNER_SLUG, str(data.get("profile") or "").strip(), LOCAL_ROOT)
                if ident is None:
                    self._json(404, {"ok": False, "error": "no such mindset"})
                    return True
                self._json(200, {"ok": True, "profile": ident.profile, "display": ident.display})
                _log(f"profile switch -> {ident.profile}")
                return True
            if path == "/api/profile/new":
                prof, err = accounts.add_owner_profile(str(data.get("name") or ""), LOCAL_ROOT)
                self._json(200 if prof else 400, {"ok": bool(prof), "error": err, "profile": prof and prof["id"]})
                return True
            if path == "/api/profile/rename":
                prof, err = accounts.rename_owner_profile(str(data.get("profile") or ""), str(data.get("name") or ""), LOCAL_ROOT)
                if prof:
                    self._json(200, {"ok": True, "error": "", "profile": prof["id"], "display": prof["display"]})
                else:
                    self._json(404 if err == "no such mindset" else 400, {"ok": False, "error": err, "profile": "", "display": ""})
                return True
            if path == "/api/profile/veil":
                raw = str(data.get("veil") or "").strip()
                color = accounts.clean_veil(raw)
                if raw and not color:
                    self._json(400, {"ok": False, "error": "pick a color like #1b1a17", "veil": ""})
                    return True
                pid = accounts.clean_name(str(data.get("profile") or ""))
                ident = accounts.set_profile_veil(accounts.OWNER_SLUG, pid, color, LOCAL_ROOT)
                self._json(200 if ident else 404, {"ok": bool(ident), "error": "" if ident else "no such mindset",
                                                   "profile": pid, "veil": color})
                return True
            if path == "/api/profile/delete":
                ok, err = _local_delete_profile(str(data.get("profile") or ""))
                self._json(200 if ok else (404 if err == "no such mindset" else 409), {"ok": ok, "error": err})
                if ok:
                    _log(f"mindset deleted: {accounts.clean_name(str(data.get('profile') or ''))}")
                return True
        if not ACCOUNTS_ON or self.ident is None:
            self._json(409, {"ok": False, "error": "accounts are not on yet"})
            return True
        if path == "/api/profile/switch":
            if self.role != "owner":
                self._json(403, {"ok": False, "error": "guests have one desk"})
                return True
            pid = str(data.get("profile") or "").strip()
            ident = accounts.set_last_profile(self.ident.account, pid, USERS)
            if ident is None:
                self._json(404, {"ok": False, "error": "no such mindset"})
                return True
            val = accounts.issue_cookie(ident.account, ident.profile, SESS_SECRET)
            raw = json.dumps({"ok": True, "profile": ident.profile, "display": ident.display}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Set-Cookie", accounts.cookie_header(val))
            self.end_headers()
            self.wfile.write(raw)
            _log(f"profile switch -> {ident.profile}")
            return True
        if self.role != "owner":
            self._json(403, {"ok": False, "error": "owner only"})
            return True
        if path == "/api/profile/new":
            prof, err = accounts.add_owner_profile(str(data.get("name") or ""), USERS)
            self._json(200 if prof else 400, {"ok": bool(prof), "error": err, "profile": prof and prof["id"]})
            return True
        if path == "/api/profile/rename":
            prof, err = accounts.rename_owner_profile(str(data.get("profile") or ""), str(data.get("name") or ""), USERS)
            if prof:
                self._json(200, {"ok": True, "error": "", "profile": prof["id"], "display": prof["display"]})
            else:
                self._json(404 if err == "no such mindset" else 400, {"ok": False, "error": err, "profile": "", "display": ""})
            return True
        if path == "/api/profile/veil":
            # the mindset's loading-screen color ("" = follow the skin's desk color)
            raw = str(data.get("veil") or "").strip()
            color = accounts.clean_veil(raw)
            if raw and not color:
                self._json(400, {"ok": False, "error": "pick a color like #1b1a17", "veil": ""})
                return True
            pid = accounts.clean_name(str(data.get("profile") or ""))
            ident = accounts.set_profile_veil(accounts.OWNER_SLUG, pid, color, USERS)
            self._json(200 if ident else 404, {"ok": bool(ident), "error": "" if ident else "no such mindset",
                                               "profile": pid, "veil": color})
            return True
        if path == "/api/profile/roms":
            acct_name = accounts.clean_name(str(data.get("account") or accounts.OWNER_SLUG))
            pid = accounts.clean_name(str(data.get("profile") or acct_name))
            roms = data.get("roms") if isinstance(data.get("roms"), list) else []
            ident = accounts.set_profile_roms(acct_name, pid, [L.slugify(str(r)) for r in roms if str(r).strip()], USERS)
            self._json(200 if ident else 404, {"ok": bool(ident), "error": "" if ident else "no such desk"})
            return True
        if path == "/api/accounts/guest":
            roms = data.get("roms") if isinstance(data.get("roms"), list) else []
            acct, err = accounts.create_guest(str(data.get("name") or ""), str(data.get("password") or ""),
                                              [L.slugify(str(r)) for r in roms if str(r).strip()], USERS)
            self._json(200 if acct else 400, {"ok": bool(acct), "error": err,
                                              "name": accounts.clean_name(str(data.get("name") or "")) if acct else ""})
            if acct:
                _log("guest account added")
            return True
        if path == "/api/accounts/delete":
            ok = accounts.delete_account(str(data.get("name") or ""), USERS)
            self._json(200 if ok else 400, {"ok": ok, "error": "" if ok else "no such guest"})
            return True
        return False

    def _drive_connected_clients(self) -> int:
        with SUBS_LOCK:
            return sum(1 for w, _ in SUBS if w == self.who)

    def _drive_roms_list(self) -> list[dict[str, Any]]:
        try:
            tiles = [t for t in L.merge_tiles() if t.get("id") != "rom-surface" and self._rom_ok(str(t.get("id") or ""))]
            for t in tiles:
                t["warm"] = bool(t.get("port")) and L.health_up(int(t["port"]))
        except Exception:
            tiles = []
        try:
            hroms = _help_roms()
        except Exception:
            hroms = []
        try:
            clis = mira_cli.discover(hroms, app_data_dir(), host_root=_DECK)
        except Exception:
            clis = []
        ver = str((ABOUT or {}).get("version") or "0.1.0")
        return drive_surface.list_roms(tiles, hroms, Path(__file__).resolve().parent, clis=clis, host_version=ver)

    def _drive_allowed(self) -> bool:
        if not lan_gate.is_local(self):
            self._json(403, {"ok": False, "error": "Drive API is loopback-only (this computer only)"})
            return False
        port = int(self.server.server_address[1])
        allowed, error = drive_surface.drive_request_allowed(self.headers, port)
        if not allowed:
            self.close_connection = True
            self._json(403, {"ok": False, "error": error})
            return False
        return True

    def _set_grokchat_start(self, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        code, res = grokchat_settings.write(DATA, data.get("url"))
        if code == 200:
            msg = json.dumps({"src": "host-settings", "ops": [{"t": "grokchat-start"}]}, ensure_ascii=False)
            with SUBS_LOCK:
                for _, q in SUBS:
                    q.put(msg)
        return code, res

    def _drive_get(self, path: str) -> None:
        if not self._drive_allowed():
            return
        if path == "/api/drive/grokchat":
            self._json(200, public_grokchat_start(self))
            return
        roms = self._drive_roms_list()
        if path == "/api/drive/status":
            st = drive_surface.build_status(
                read_layout(self.who), roms, DESK_PORT, SKU, self._drive_connected_clients()
            )
            self._json(200, st)
            return
        if path == "/api/drive/roms":
            self._json(200, {"ok": True, "roms": roms})
            return
        if path == "/api/drive/manual":
            qs = parse_qs(urlparse(self.path).query)
            qrom = str((qs.get("rom") or [""])[0]).strip()
            if not qrom:
                self._json(400, {"ok": False, "error": "rom query parameter required"})
                return
            code, res = drive_surface.read_manual(qrom, roms)
            self._json(code, res)
            return
        self._json(404, {"ok": False, "error": "unknown drive endpoint"})

    def _drive_exec_op(self, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        action = str(data.get("action") or "").strip().lower()
        actor = str(data.get("actor") or data.get("as") or "Grok").strip() or "Grok"
        force = bool(data.get("force"))
        roms = self._drive_roms_list()
        clients = self._drive_connected_clients()

        if action == "status":
            st = drive_surface.build_status(read_layout(self.who), roms, DESK_PORT, SKU, clients)
            return 200, {**st, "action": "status"}
        if action == "roms":
            return 200, {"ok": True, "action": "roms", "roms": roms}
        if action == "manual":
            code, res = drive_surface.read_manual(str(data.get("rom") or ""), roms)
            res["action"] = "manual"
            return code, res

        if action == "exit-fullscreen":
            cmd_id = drive_surface.new_cmd_id()
            op = {"t": "drive", "cmd_id": cmd_id, "action": "exit-fullscreen", "actor": actor}
            ev = drive_surface.register_pending(cmd_id) if clients > 0 else None
            broadcast(self.who, "drive", [op])
            ack = drive_surface.wait_pending(cmd_id, ev, timeout=2.0) if ev else None
            msg = "Exited full screen"
            drive_surface.log_drive_action(DATA, actor, msg, kind="info", broadcast_fn=broadcast, who=self.who)
            st = drive_surface.build_status(read_layout(self.who), roms, DESK_PORT, SKU, self._drive_connected_clients())
            return 200, {"ok": True, "action": "exit-fullscreen", "actor": actor, "message": msg, "ack": bool(ack), "status": st}

        if action in ("tile", "arrange"):
            raw_roms = data.get("roms")
            if not isinstance(raw_roms, list) or len(raw_roms) < 2:
                return 400, {"ok": False, "error": "tile requires at least two ROMs"}
            resolved: list[dict[str, Any]] = []
            for rq in raw_roms[:6]:
                r, err = drive_surface.resolve_rom(str(rq), roms)
                if not r:
                    return 404, {"ok": False, "error": err}
                if r.get("host"):
                    return 400, {"ok": False, "error": "cannot tile the Rosewood host itself"}
                resolved.append(r)
            for r in resolved:
                if not r.get("docked"):
                    open_spec(r["id"])
            ids = [r["id"] for r in resolved]
            names = [r["name"] for r in resolved]
            cmd_id = drive_surface.new_cmd_id()
            op = {"t": "drive", "cmd_id": cmd_id, "action": "tile", "ids": ids, "actor": actor}
            ev = drive_surface.register_pending(cmd_id) if clients > 0 else None
            broadcast(self.who, "drive", [op])
            ack = drive_surface.wait_pending(cmd_id, ev, timeout=3.0) if ev else None
            if clients == 0:
                non_cab = [r for r in resolved if not r.get("docked")]
                has_cab = any(r.get("docked") for r in resolved)
                layout_ops: list[dict[str, Any]] = []
                if has_cab:
                    cur = read_layout(self.who)
                    s = dict(cur.get("settings") or {})
                    s["cabdock"] = {"side": "right", "open": True, "pop": False}
                    layout_ops.append({"t": "settings", "settings": s})
                if non_cab:
                    total_w = 920 if has_cab else 1240
                    col_w = round((total_w - 12 * (len(non_cab) - 1)) / len(non_cab), 1)
                    for idx, r in enumerate(non_cab):
                        layout_ops.append({
                            "t": "win", "id": r["id"],
                            "row": {"x": 12 + idx * (col_w + 12), "y": 12, "w": col_w, "h": 700, "z": 10 + idx, "wz": 1, "open": True, "min": False},
                        })
                tiled_ids = set(ids)
                for wid, row in (read_layout(self.who).get("windows") or {}).items():
                    if wid not in tiled_ids and isinstance(row, dict) and row.get("open") and not row.get("min"):
                        layout_ops.append({"t": "win", "id": wid, "row": {**row, "min": True}})
                if layout_ops:
                    apply_ops(layout_ops, self.who)
            msg = f"Tiled {' + '.join(names)} side by side"
            drive_surface.log_drive_action(DATA, actor, msg, kind="info", broadcast_fn=broadcast, who=self.who)
            st = drive_surface.build_status(read_layout(self.who), roms, DESK_PORT, SKU, self._drive_connected_clients())
            return 200, {"ok": True, "action": "tile", "roms": ids, "names": names, "actor": actor, "message": msg, "ack": bool(ack), "status": st}

        if action not in ("open", "focus", "fullscreen", "minimize", "restore", "close"):
            return 400, {"ok": False, "error": f"unknown drive action '{action}'"}

        r, err = drive_surface.resolve_rom(str(data.get("rom") or ""), roms)
        if not r:
            return 404, {"ok": False, "error": err}
        if r.get("host"):
            return 400, {"ok": False, "error": f"cannot run '{action}' on the Rosewood host itself"}
        rid = r["id"]
        rname = r["name"]
        item = str(data.get("item") or "").strip()

        def refuse_close(reason: str, unconfirmed: bool = False, details: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
            msg = f"Refused to close {rname}: {reason}" + ("" if "--force" in reason else " (pass --force to override)")
            drive_surface.log_drive_action(DATA, actor, msg, kind="warn", broadcast_fn=broadcast, who=self.who)
            result: dict[str, Any] = {
                "ok": False,
                "refused": True,
                "action": "close",
                "rom": rid,
                "name": rname,
                "actor": actor,
                "reason": (f"can't confirm saved: {rname}; pass --force to close anyway"
                           if unconfirmed else f"{rname} has {reason}; save first or pass --force"),
                "error": msg,
            }
            if unconfirmed:
                result["unconfirmed"] = True
            if details:
                for key in ("document_title", "item"):
                    if key in details:
                        result[key] = str(details.get(key) or "")
            return 409, result

        if action == "close" and not force and clients == 0:
            dinfo = drive_surface.get_dirty(rid)
            if dinfo.get("dirty"):
                row = (read_layout(self.who).get("windows") or {}).get(rid) or {}
                live = drive_surface.snapshot_live_state()["windows"].get(rid) or row
                # With no desk connected, only persisted layout is current on disk.
                if row:
                    live = row if (row.get("item") or row.get("document_title")) else live
                entry = drive_surface._DIRTY.get(rid)
                reason = drive_surface.dirty_reason_for(live, entry)
                return refuse_close(reason, details=live)

        if action in ("open", "fullscreen") and not r.get("docked") and not r.get("desk_window"):
            if not self._rom_ok(L.slugify(rid)):
                return 403, {"ok": False, "error": f"{rname} is not allowed on this desk"}
            spec = open_spec(rid)
            if not spec.get("ok"):
                return 400, {"ok": False, "error": spec.get("error") or f"could not open {rname}"}

        cmd_id = drive_surface.new_cmd_id()
        op: dict[str, Any] = {"t": "drive", "cmd_id": cmd_id, "action": action, "id": rid, "actor": actor}
        if item:
            op["item"] = item
        if action == "close":
            op["force"] = force
            if not force:
                op["deadline"] = int(time.time() * 1000) + 2500

        ev = drive_surface.register_pending(cmd_id) if clients > 0 else None
        broadcast(self.who, "drive", [op])
        ack = drive_surface.wait_pending(cmd_id, ev, timeout=3.0) if ev else None

        if action == "close" and isinstance(ack, dict) and ack.get("refused"):
            return refuse_close(str(ack.get("reason") or "unsaved edits"),
                                unconfirmed=bool(ack.get("unconfirmed")), details=ack)

        if action == "close" and not force and clients > 0 and ack is None:
            # The desk never answered in time: this is not a refusal, and the close may or may not
            # have happened. Say so plainly and point at drive status.
            msg = (f"Could not confirm the close of {rname}: the desktop did not answer in time. "
                   f"Check with drive status before trying again.")
            drive_surface.log_drive_action(DATA, actor, msg, kind="warn", broadcast_fn=broadcast, who=self.who)
            return 504, {"ok": False, "confirmed": False, "action": "close", "rom": rid, "name": rname,
                         "actor": actor, "reason": msg, "error": msg}

        if action == "close" and not force and clients > 0 and not (isinstance(ack, dict) and ack.get("ok")):
            return refuse_close("can't confirm saved, pass --force", unconfirmed=True)

        if clients == 0:
            cur = read_layout(self.who)
            existing = dict((cur.get("windows") or {}).get(rid) or {"x": 80, "y": 60, "w": 920, "h": 640, "z": 10, "wz": 1})
            if r.get("docked") and action in ("open", "close"):
                s = dict(cur.get("settings") or {})
                cd = dict(s.get("cabdock") or {"side": "right", "open": True, "pop": False})
                cd["open"] = (action == "open")
                s["cabdock"] = cd
                apply_ops([{"t": "settings", "settings": s}], self.who)
            elif action in ("open", "fullscreen"):
                existing["open"] = True
                existing["min"] = False
                apply_ops([{"t": "win", "id": rid, "row": existing}], self.who)
            elif action == "minimize":
                existing["open"] = True
                existing["min"] = True
                apply_ops([{"t": "win", "id": rid, "row": existing}], self.who)
            elif action == "restore":
                existing["open"] = True
                existing["min"] = False
                apply_ops([{"t": "win", "id": rid, "row": existing}], self.who)
            elif action == "close":
                existing["open"] = False
                existing["min"] = False
                apply_ops([{"t": "win", "id": rid, "row": existing}], self.who)
                drive_surface.set_dirty(rid, False)
            if action == "open" and item:
                drive_surface.update_live_state({"selection": {"rom": rid, "item": item, "path": item}})

        if action == "close":
            drive_surface.set_dirty(rid, False)

        # A desk that answered "not opened" is a failed open: never report "Opened".
        if action in ("open", "fullscreen") and isinstance(ack, dict) and ack.get("ok") is False:
            why = str(ack.get("error") or "the desk could not open it")
            msg = f"Could not open {rname}: {why}"
            drive_surface.log_drive_action(DATA, actor, msg, kind="warn", broadcast_fn=broadcast, who=self.who)
            return 409, {"ok": False, "action": action, "rom": rid, "name": rname, "actor": actor,
                         "error": msg, "ack": True}

        verb_labels = {
            "open": f"Opened {rname}" + (f" at {item}" if item else ""),
            "focus": f"Focused {rname}",
            "fullscreen": f"Switched full screen to {rname}",
            "minimize": f"Minimized {rname}",
            "restore": f"Restored {rname}",
            "close": f"Closed {rname}" + (" (forced)" if force else ""),
        }
        msg = verb_labels.get(action, f"{action} {rname}")
        drive_surface.log_drive_action(DATA, actor, msg, kind="info", broadcast_fn=broadcast, who=self.who)
        st = drive_surface.build_status(read_layout(self.who), roms, DESK_PORT, SKU, self._drive_connected_clients())
        return 200, {
            "ok": True,
            "action": action,
            "rom": rid,
            "sku": r["sku"],
            "name": rname,
            "item": item,
            "actor": actor,
            "message": msg,
            "ack": bool(ack),
            "status": st,
        }

    def _drive_post(self, path: str) -> None:
        if not self._drive_allowed():
            return
        data = self._body()
        if path == "/api/drive/state":
            st = drive_surface.update_live_state(data)
            self._json(200, {"ok": True, "updated_at": st["updated_at"]})
            return
        if path == "/api/drive/ack":
            cmd_id = str(data.get("cmd_id") or data.get("id") or "").strip()
            matched = drive_surface.complete_pending(cmd_id, data) if cmd_id else False
            self._json(200, {"ok": True, "matched": matched})
            return
        if path == "/api/drive/dirty":
            roms = self._drive_roms_list()
            r, err = drive_surface.resolve_rom(str(data.get("rom") or data.get("id") or ""), roms)
            if not r:
                self._json(404, {"ok": False, "error": err})
                return
            caller_dirty = bool(data.get("dirty", True))
            entry = drive_surface.set_dirty(r["id"], caller_dirty, str(data.get("reason") or ""))
            broadcast(self.who, "drive", [{"t": "drive-dirty", "id": r["id"], "dirty": caller_dirty,
                                          "reason": entry["reason"], "caller_note": entry.get("caller_note", "")}])
            self._json(200, {"ok": True, **entry})
            return
        if path == "/api/drive/grokchat":
            if getattr(self, "role", "owner") != "owner":
                self._json(403, {"ok": False, "error": "Only the owner can change the grokCHAT opening page."})
                return
            if mira_cli.writes_locked(DATA):
                self._json(423, {"ok": False, "blocked": True, "error": mira_cli.LOCKED_MSG})
                return
            code, res = self._set_grokchat_start(data)
            if code == 200:
                actor = str(data.get("actor") or "Grok").strip() or "Grok"
                message = ("grokCHAT opens to " + res["url"]) if res["url"] else "grokCHAT opening page reset to the default"
                drive_surface.log_drive_action(DATA, actor, message, kind="info", broadcast_fn=broadcast, who=self.who)
                res["message"] = message
            self._json(code, res)
            return
        if path == "/api/drive/op":
            code, res = self._drive_exec_op(data)
            self._json(code, res)
            return
        if path == "/api/drive/say":
            parsed, err = drive_surface.parse_say(str(data.get("phrase") or ""))
            if not parsed:
                self._json(400, {"ok": False, "error": err})
                return
            parsed["actor"] = str(data.get("actor") or data.get("as") or "Grok")
            if data.get("force"):
                parsed["force"] = True
            code, res = self._drive_exec_op(parsed)
            res["parsed"] = parsed
            self._json(code, res)
            return
        self._json(404, {"ok": False, "error": "unknown drive endpoint"})

    def _mira_cli(self, path: str, listing: bool = False) -> None:
        """Mira Terminal ROM CLI bridge: registered ROM CLIs only, never a shell. This computer only."""
        if not lan_gate.is_local(self):
            self._json(403, {"ok": False, "blocked": True, "error": "Mira ROM CLIs run on this computer only"})
            return
        if not mira_cli.origin_ok(self.headers):
            self._json(403, {"ok": False, "blocked": True, "error": "Mira ROM CLIs answer only the desk's own page"})
            return
        try:
            clis = mira_cli.discover(_help_roms(), app_data_dir(), host_root=_DECK)
        except Exception:  # noqa: BLE001
            clis = []
        if path == "/api/mira/lock":
            if listing:  # GET: status only
                self._json(200, mira_cli.lock_status(DATA))
                return
            data = self._body()
            code, res = mira_cli.lock_action(data.get("action"), data.get("passphrase"), DATA, data.get("confirm"))
            self._json(code, res)
            return
        if listing or path == "/api/mira/cli/list":
            self._json(200, {"ok": True, "clis": mira_cli.public_list(clis)})
            return
        data = self._body()
        code, res = mira_cli.run(
            data.get("line"), clis, app_data_dir(), lock_dir=DATA,
            extra_env={"SURFACE_PORT": str(DESK_PORT), "SURFACE_URL": f"http://{HOST}:{DESK_PORT}"},
        )
        self._json(code, res)

    def _mira_sessions(self, path: str, writing: bool = False) -> None:
        """Disk-persisted Mira Terminal session log history (this computer only)."""
        if not lan_gate.is_local(self):
            self._json(403, {"ok": False, "error": "Mira session history is available on this computer only"})
            return
        if not mira_cli.origin_ok(self.headers):
            self._json(403, {"ok": False, "error": "Mira session history answers only the desk's own page"})
            return
        if writing:
            data = self._body()
            sid = str(data.get("session_id") or "")
            raw = data.get("entries")
            if raw is None and data.get("entry") is not None:
                raw = [data.get("entry")]
            if not isinstance(raw, list):
                raw = []
            code, res = mira_sessions.append_entries(DATA, sid, raw, started_at=data.get("started_at"))
            self._json(code, res)
            return
        if path == "/api/mira/sessions":
            self._json(200, {"ok": True, "sessions": mira_sessions.list_sessions(DATA)})
            return
        sid = path.split("/api/mira/sessions/", 1)[1].strip("/")
        sess = mira_sessions.read_session(DATA, sid)
        if not sess:
            self._json(404, {"ok": False, "error": "session not found"})
            return
        self._json(200, {"ok": True, "session": sess})

    def do_POST(self) -> None:
        if self._routed() or self._host_only():
            return
        path = urlparse(self.path).path
        if path.startswith("/api/drive"):
            self._drive_post(path)
            return
        if path in ("/api/mira/cli", "/api/mira/cli/list", "/api/mira/lock"):
            self._mira_cli(path)
            return
        if path == "/api/mira/sessions/append":
            self._mira_sessions(path, writing=True)
            return
        if dictation.handle_local(self, path):  # before _body: the clip is WAV, not JSON
            return
        data = self._body()
        if path == "/api/settings/grokchat":
            if getattr(self, "role", "owner") != "owner" or not mira_cli.origin_ok(self.headers):
                self._json(403, {"ok": False, "error": "Only the owner can change the grokCHAT opening page."})
                return
            code, res = self._set_grokchat_start(data)
            self._json(code, res)
            return
        if fragments.handle(self, "POST", path, data, self.who):
            return
        if self._style("POST", path, data):
            return
        if path.startswith(("/api/profile/", "/api/accounts/")) and self._accounts_post(path, data):
            return
        if path == "/api/open":
            rid = str(data.get("id") or "").strip()
            if rid and not self._rom_ok(rid):
                self._deny_rom(L.slugify(rid))
                return
            res = open_spec(rid) if rid else {"ok": False, "error": "id required"}
            if res.get("ok") and hasattr(L, "touch_usage"):
                L.touch_usage(rid)  # opening waters the rom (usage.json, decaying cases)
            self._json(200 if res.get("ok") else 400, res)
            return
        m = re.match(r"^/api/rom/([^/]+)/restart$", path)
        if m:
            rid = L.slugify(unquote(m.group(1)))
            spec = open_spec(rid, start=False)
            rec = RECIPE.get(rid)
            if not spec.get("ok") or not rec:
                msg = spec.get("error") or "no server recipe to restart"
                self._json(400, {"ok": False, "old_pids": [], "new_pid": None, "message": f"{rid}: {msg}"})
                return
            port, spawn, cwd = rec
            conflict = rom_port_conflict(rid, port)
            if conflict:
                self._json(409, {**conflict, "old_pids": [], "new_pid": None, "message": conflict["error"]})
                return
            restart_env, restart_token = _owner_token(_rom_env())
            res = rom_restart.restart(port, spawn, cwd, f"http://{HOST}:{port}/", title=str(spec.get("title") or rid),
                                      env=restart_env)
            proc = res.pop("proc", None)
            if res.get("ok") and proc is not None:
                with LOCK:
                    STARTED[port] = proc.pid
                    _remember_rom_pid(proc.pid, rid, restart_token)
                    STAMP[rid] = time.time()
                res["stamp"] = STAMP[rid]
            _log(res.get("message") or "")
            self._json(200 if res.get("ok") else (409 if res.get("reason") == "no-port-owner" else 500), res)
            return
        m = re.match(r"^/api/rom/([^/]+)/focus$", path)
        if m:
            seated = L.find_seated(L.slugify(unquote(m.group(1))))
            title = str((seated[1].get("window_title") or seated[1].get("title")) if seated else "")
            ok = focus_window(title, do=not data.get("probe"))
            self._json(200, {"ok": ok, "title": title})
            return
        if path == "/api/bye":
            if not LAN_ON or lan_gate.is_local(self):  # acct-p1: a remote owner's page closing never stops the desk
                ALIVE["bye"] = time.time()
            self._json(200, {"ok": True})
            return
        if path == "/api/surface/update-apply":  # ARS-240: host-only, fast-forward only
            if not mira_cli.origin_ok(self.headers):
                self._json(403, {"ok": False, "error": "This update answers only the desk's own page."})
                return
            code, res = surface_update_apply()
            health = surface_health(True)
            res["boot_id"] = surface_restart.BOOT_ID
            if code == 200 and res.get("ok") and (res.get("changed") or health["restart_required"]):
                res["restart_required"] = True
                if data.get("defer_restart") is True:
                    res["restarting"] = False
                else:
                    _, restart = surface_restart.schedule(sys.modules[__name__])
                    res["restarting"] = bool(restart.get("restarting"))
                    if not res["restarting"]:
                        res["restart_error"] = restart.get("error") or "Rosewood did not restart."
                    else:
                        res["message"] = str(res.get("summary") or "Rosewood OS updated.") + " Restarting Rosewood…"
            self._json(code, res)
            return
        if path == "/api/surface/restart":
            if getattr(self, "role", "owner") != "owner" or not mira_cli.origin_ok(self.headers):
                self._json(403, {"ok": False, "restarting": False, "error": "Only the owner can restart Rosewood."})
                return
            requested = data.get("boot_id")
            if requested and requested != surface_restart.BOOT_ID:
                self._json(409, {"ok": False, "restarting": False, "already_restarted": True,
                                 "error": "Rosewood has already restarted."})
                return
            code, res = surface_restart.schedule(sys.modules[__name__])
            self._json(code, res)
            return
        if path == "/api/surface/desktop-shell":
            if (getattr(self, "role", "owner") != "owner" or not lan_gate.is_local(self)
                    or not mira_cli.origin_ok(self.headers) or self.headers.get("Origin")):
                self._json(403, {"ok": False, "error": "this desktop app only"})
                return
            ok = surface_restart.register_shell(sys.modules[__name__], str(data.get("folder") or ""))
            self._json(200 if ok else 400, {"ok": ok})
            return
        if path in ("/api/update/check", "/api/update/apply"):
            self._update(path.rsplit("/", 1)[1])
            return
        if path == "/api/window/leave-fullscreen":  # sleep-fix: this computer only, never a LAN guest
            if not lan_gate.is_local(self):
                self._json(403, {"ok": False, "error": "this computer only"})
                return
            res = leave_fullscreen()
            self._json(200 if res.get("ok") else 409, res)
            return
        if path == "/api/grok":
            res = bring_grok_bot()
            self._json(200 if res.get("ok") else 500, res)
            return
        if path == "/api/release":
            rid = str(data.get("id") or "").strip()
            self._json(200, {"ok": True, "result": release(rid) if rid else "id required"})
            return
        if path == "/api/own-window":
            # the launcher's ordinary launch (its own Deck Host window)
            rid = str(data.get("id") or "").strip()
            res = L.launch_rom(rid) if rid else {"ok": False, "error": "id required"}
            self._json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/store/install":
            rid = str(data.get("id") or "").strip()
            res = _store_install_by_id(rid) if rid else {"ok": False, "error": "id required"}
            _sync_help_quietly()  # ARS-238
            sync_folder_registry()
            self._json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/store/uninstall":
            # ARS-235: uninstall a managed ROM (keep saved data unless keep_data is false) or remove a dev link
            rid = str(data.get("id") or "").strip()
            keep = data.get("keep_data", True)
            res = _store_uninstall(rid, keep_data=keep is not False) if rid else {"ok": False, "error": "id required"}
            _sync_help_quietly()  # ARS-238
            self._json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/install":
            raw = str(data.get("path") or "").strip()
            res = _with_install_warnings(L.install_cart(Path(raw))) if raw else {"ok": False, "error": "path required"}
            _sync_help_quietly()  # ARS-238
            sync_folder_registry()
            self._json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/link":
            raw = str(data.get("path") or "").strip()
            res = _with_install_warnings(L.link_cart(Path(raw))) if raw else {"ok": False, "error": "path required"}
            _sync_help_quietly()  # ARS-238
            sync_folder_registry()
            self._json(200 if res.get("ok") else 400, res)
            return
        if path == "/api/layout":
            write_layout(data, self.who)
            self._json(200, {"ok": True})
            return
        if path == "/api/layout/op":
            ops = data.get("ops") if isinstance(data.get("ops"), list) else []
            done = apply_ops(ops, self.who)
            broadcast(self.who, str(data.get("src") or "")[:64], done)
            self._json(200, {"ok": True, "ops": done})
            return
        self._json(404, {"ok": False, "error": "not found"})


def main() -> int:
    global DESK_PORT
    port = int(os.environ.get("SURFACE_PORT") or config().get("port") or 43177)
    DESK_PORT = port
    _repair_duplicate_roms()
    os.environ["ROSEWOOD_HELP_DIR"] = str(help_binder_dir())  # ARS-238: children inherit the binder path
    os.environ["ROSEWOOD_MY_FILES_DIR"] = str(my_files_dir())  # ARS-241: Model 2 user files folder
    os.environ["ROSEWOOD_APP_DATA_DIR"] = str(app_data_dir())  # ARS-241: Model 2 per-ROM app-data folder
    ensure_model2_dirs()  # ARS-241: create my-files/ and app-data/ on a fresh desk
    _sync_help_quietly()  # ARS-238: shared Help binder matches the ROMs on this desk
    os.environ["ROSEWOOD_FOLDERS_FILE"] = str(folder_registry_path())
    sync_folder_registry()
    _folder_registry.watch_registry(folder_registry_path(), log=_log)
    # surface-fix: on Windows SO_REUSEADDR lets a second desk bind the same port silently
    ThreadingHTTPServer.allow_reuse_address = sys.platform != "win32"
    httpd = ThreadingHTTPServer((BIND, port), Handler)
    surface_restart.HTTPD = httpd
    surface_restart.STATE["active"] = True
    surface_restart.finish_handoff(DATA, port)
    surface_restart.start_legacy_migration(sys.modules[__name__])
    threading.Thread(target=_watchdog, daemon=True).start()
    dictation.prewarm()  # role server/client: load the local model in the background
    print(f"ROM Surface Desk · {SKU} · http://{HOST}:{port}/", flush=True)
    if LAN_ON:
        door = "owner/guest accounts" if ACCOUNTS_ON else "passphrase gate (accounts off)"
        print(f"  LAN on (lan.local): bound {BIND}:{port}, {door} for other devices", flush=True)
    try:
        httpd.serve_forever()
        if surface_restart.STATE["pending"]:
            # The restart thread owns the process now; do not let main exit before it replaces it.
            while surface_restart.STATE["pending"]:
                time.sleep(0.1)
    except KeyboardInterrupt:
        print("\nstop", flush=True)
        shutdown("keyboard interrupt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
