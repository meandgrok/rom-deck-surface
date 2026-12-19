"""Dictation (cc.srf): speech to text with a local whisper.cpp engine. No cloud, no paid APIs.

Per machine, git-ignored: dictation.local.yaml (flat YAML, key: value) and the dictation/ folder
(the whisper-server binary under dictation/bin, the model under dictation/models).

  role: server   transcribe here; also answer other home-network Surfaces (signed requests only)
  role: client   try server_url first (700 ms probe), else transcribe here
  role: off      no dictation (also the default when the file is missing)

The desk page records and sends 16 kHz mono WAV to its own Surface: POST /api/dictate.
Remote calls are signed the way the update code feed signs them (HMAC with UPDATE_PASS from
update.local); the passphrase never travels and is never printed. whisper-server only ever
binds 127.0.0.1. stdlib only.
"""

from __future__ import annotations

import atexit
import datetime
import hashlib
import hmac
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import updater

HERE = Path(__file__).resolve().parent
CFG = Path(os.environ.get("SURFACE_DICTATION_CFG") or (HERE / "dictation.local.yaml"))
DIR = Path(os.environ.get("SURFACE_DICTATION_DIR") or (HERE / "dictation"))
MAX_WAV = 12 * 1024 * 1024  # about 6 minutes of 16 kHz mono
PING = "/api/dictate/ping"
POST = "/api/dictate"
LOCK = threading.Lock()  # one engine start at a time
_PROC: dict[str, Any] = {"p": None}

DEFAULTS = {
    "role": "off", "model": "", "server_url": "", "probe_timeout_ms": "700", "remote_timeout_s": "15",
    "local_timeout_s": "30", "start_wait_s": "20",
    "threads": "4", "language": "en", "engine_port": "43178", "prewarm": "on",
}


def settings(path: Path | None = None) -> dict[str, str]:
    s = dict(DEFAULTS)
    for k, v in updater._kv_lines(path or CFG, ":").items():
        if k in s:
            s[k] = v.strip().strip("\"'")
    s["role"] = s["role"].lower() if s["role"].lower() in ("server", "client", "off") else "off"
    return s


def _num(s: dict[str, str], k: str) -> float:
    try:
        return float(s[k])
    except (KeyError, ValueError):
        return float(DEFAULTS[k])


def model_path(s: dict[str, str]) -> Path:
    m = s["model"] or "base.en"
    p = Path(m)
    if p.is_absolute():
        return p
    if not m.endswith(".bin"):
        m = f"ggml-{m}.bin"
    return DIR / "models" / m


def engine_bin() -> Path | None:
    names = ("whisper-server.exe",) if sys.platform == "win32" else ("whisper-server",)
    for sub in ("bin/Release", "bin", "."):
        for n in names:
            p = DIR / sub / n
            if p.is_file():
                return p
    return None


def model_label(s: dict[str, str]) -> str:
    return model_path(s).stem.removeprefix("ggml-")


# ---- the local engine (whisper-server on 127.0.0.1) --------------------------------------------------------
def _engine_up(port: int, timeout: float = 1.0) -> bool:
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        c.request("GET", "/")
        ok = c.getresponse().status < 500
        c.close()
        return ok
    except (OSError, http.client.HTTPException):
        return False


def _stop_engine() -> None:
    p = _PROC.get("p")
    if p is not None and p.poll() is None:
        try:
            p.terminate()
        except OSError:
            pass


atexit.register(_stop_engine)


def ensure_engine(s: dict[str, str], wait: float = 0.0) -> tuple[bool, str]:
    """Start whisper-server on 127.0.0.1 if it is not up. Reuses one already listening on engine_port.
    A start that is stuck holding the lock can't block later requests for longer than start_wait_s."""
    port = int(_num(s, "engine_port"))
    if _engine_up(port):
        return True, ""
    if not LOCK.acquire(timeout=float(_num(s, "start_wait_s"))):
        return False, "the dictation engine is still starting"
    wait = wait or float(_num(s, "start_wait_s"))
    try:
        if _engine_up(port):
            return True, ""
        exe, model = engine_bin(), model_path(s)
        if exe is None:
            return False, f"no whisper-server in {DIR.name}/bin"
        if not model.is_file():
            return False, f"no model {model.name} in {DIR.name}/models"
        p = _PROC.get("p")
        if p is None or p.poll() is not None:
            args = [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(port),
                    "-t", str(int(_num(s, "threads"))), "-l", s["language"] or "en", "-nt"]
            flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
            log = open(DIR / "engine.log", "ab")  # noqa: SIM115 (the child keeps it)
            _PROC["p"] = subprocess.Popen(args, cwd=str(exe.parent), stdout=log, stderr=log,
                                          stdin=subprocess.DEVNULL, creationflags=flags)
        end = time.time() + wait
        while time.time() < end:
            if _engine_up(port, 0.5):
                return True, ""
            if _PROC["p"].poll() is not None:
                return False, "the dictation engine stopped while starting (see dictation/engine.log)"
            time.sleep(0.25)
        return False, "the dictation engine is still loading"
    finally:
        LOCK.release()


def prewarm() -> None:
    s = settings()
    if s["role"] != "off" and s["prewarm"].lower() in ("on", "1", "yes", "true"):
        threading.Thread(target=ensure_engine, args=(s,), daemon=True).start()


def _multipart(wav: bytes) -> tuple[bytes, str]:
    b = "----srf" + uuid.uuid4().hex
    parts = [
        f"--{b}\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\njson\r\n".encode(),
        f"--{b}\r\nContent-Disposition: form-data; name=\"temperature\"\r\n\r\n0.0\r\n".encode(),
        f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n".encode() + wav + b"\r\n",
        f"--{b}--\r\n".encode(),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def transcribe_local(s: dict[str, str], wav: bytes) -> str:
    ok, why = ensure_engine(s)
    if not ok:
        raise RuntimeError(why)
    body, ctype = _multipart(wav)
    c = http.client.HTTPConnection("127.0.0.1", int(_num(s, "engine_port")), timeout=float(_num(s, "local_timeout_s")))
    try:
        c.request("POST", "/inference", body=body, headers={"Content-Type": ctype})
        r = c.getresponse()
        raw = r.read()
    finally:
        c.close()
    if r.status != 200:
        raise RuntimeError(f"the dictation engine answered {r.status}")
    return str(json.loads(raw.decode("utf-8", "replace")).get("text") or "").strip()


# ---- signing (the update feed's HMAC, never the passphrase itself) -----------------------------------------
def _sig_path(path: str, body: bytes) -> str:
    return f"{path}#{hashlib.sha256(body).hexdigest()}"


def signed_headers(secret: str, path: str, body: bytes = b"") -> dict[str, str]:
    ts = str(int(time.time()))
    return {"X-Dictate-Ts": ts, "X-Dictate-Sig": updater.sign(secret, ts, _sig_path(path, body))}


def check_sig(secret: str, headers: Any, path: str, body: bytes = b"") -> bool:
    ts = str(headers.get("X-Dictate-Ts") or "")
    sig = str(headers.get("X-Dictate-Sig") or "")
    try:
        fresh = abs(time.time() - int(ts)) <= updater.SKEW
    except ValueError:
        return False
    return bool(secret and fresh and sig and hmac.compare_digest(sig, updater.sign(secret, ts, _sig_path(path, body))))


# ---- the client side: reach the server Surface ---------------------------------------------------------------
def _remote(s: dict[str, str], method: str, path: str, body: bytes, timeout: float) -> dict[str, Any]:
    u = urlparse(s["server_url"])
    if u.scheme != "http" or not u.hostname:
        raise RuntimeError("server_url must be http://host:port")
    secret = updater.settings()["pass"]
    if not secret:
        raise RuntimeError("no UPDATE_PASS in update.local, so no signed calls")
    hdrs = signed_headers(secret, path, body)
    if body:
        hdrs["Content-Type"] = "audio/wav"
    c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    try:
        c.request(method, path, body=body or None, headers=hdrs)
        r = c.getresponse()
        raw = r.read()
    finally:
        c.close()
    if r.status != 200:
        raise RuntimeError(f"server answered {r.status}")
    return json.loads(raw.decode("utf-8", "replace"))


def transcribe(s: dict[str, str], wav: bytes) -> dict[str, Any]:
    """Client: the server first (probe, then the clip), else here. Server: here."""
    note = ""
    if s["role"] == "client" and s["server_url"]:
        try:
            p = _remote(s, "GET", PING, b"", _num(s, "probe_timeout_ms") / 1000.0)
            if p.get("ok") and p.get("ready"):
                j = _remote(s, "POST", POST, wav, _num(s, "remote_timeout_s"))
                if j.get("ok"):
                    return {"ok": True, "text": str(j.get("text") or ""), "engine": "server " + str(j.get("model") or ""),
                            "where": "server"}
                note = str(j.get("error") or "server error")
            else:
                note = "server not ready"
        except (OSError, http.client.HTTPException, ValueError, RuntimeError) as e:
            note = str(e) or type(e).__name__
    text = transcribe_local(s, wav)
    return {"ok": True, "text": text, "engine": "local " + model_label(s), "where": "local", "note": note}


# ---- HTTP -----------------------------------------------------------------------------------------------------
def _send(h: Any, code: int, obj: dict[str, Any]) -> None:
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Content-Length", str(len(raw)))
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    h.wfile.write(raw)


def _read(h: Any) -> bytes | None:
    try:
        n = int(h.headers.get("Content-Length") or 0)
    except ValueError:
        return None
    if n <= 44 or n > MAX_WAV:
        return None
    return h.rfile.read(n)


def _ping(s: dict[str, str]) -> dict[str, Any]:
    port = int(_num(s, "engine_port"))
    return {"ok": True, "role": s["role"], "model": model_label(s) if s["role"] != "off" else "",
            "ready": s["role"] != "off" and _engine_up(port, 0.3), "server": bool(s["server_url"])}


LOG_FILE = DIR / "dictate.log"
LOG_ROUTE = "/api/dictate/log"


def log_event(src: str, ev: str, **kw: Any) -> None:
    """One line per dictation step in dictation/dictate.log (never audio, never secrets)."""
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        extra = " ".join(f"{k}={v}" for k, v in kw.items() if v not in (None, ""))
        with open(LOG_FILE, "a", encoding="utf-8", newline="\n") as f:
            f.write(f"{stamp} {src} {ev} {extra}\n".rstrip() + "\n")
    except OSError:
        pass


def handle_log(h: Any) -> None:
    raw = b""
    try:
        n = min(int(h.headers.get("Content-Length") or 0), 4096)
        raw = h.rfile.read(n) if n > 0 else b""
    except (OSError, ValueError):
        pass
    try:
        d = json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        d = {}
    keep = {k: str(d.get(k))[:160] for k in ("rec_mime", "blob", "pcm", "where", "ms", "error") if isinstance(d, dict) and k in d}
    log_event("page", str(d.get("ev") if isinstance(d, dict) else "?")[:40], **keep)
    _send(h, 200, {"ok": True})


def handle_local(h: Any, path: str) -> bool:
    """This PC's own desk page. True when the request was answered."""
    if path == LOG_ROUTE and h.command == "POST":
        handle_log(h)
        return True
    if path not in (PING, POST):
        return False
    s = settings()
    if h.command == "GET" and path == PING:
        _send(h, 200, _ping(s))
        return True
    if h.command != "POST" or path != POST:
        _send(h, 405, {"ok": False, "error": "method"})
        return True
    if s["role"] == "off":
        _send(h, 404, {"ok": False, "error": "dictation is off on this machine (dictation.local.yaml)"})
        return True
    wav = _read(h)
    if wav is None or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        log_event("surface", "bad-clip", bytes=len(wav or b""))
        _send(h, 400, {"ok": False, "error": "send a 16 kHz mono WAV"})
        return True
    secs = round(max(0, len(wav) - 44) / 32000.0, 1)
    log_event("surface", "clip", role=s["role"], bytes=len(wav), secs=secs)
    try:
        t0 = time.time()
        out = transcribe(s, wav)
        out["ms"] = int((time.time() - t0) * 1000)
        log_event("surface", "result", where=out.get("where"), engine=out.get("engine"), ms=out["ms"],
                  chars=len(str(out.get("text") or "")), note=out.get("note"))
        _send(h, 200, out)
    except (OSError, http.client.HTTPException, ValueError, RuntimeError) as e:
        log_event("surface", "error", error=str(e) or type(e).__name__)
        _send(h, 503, {"ok": False, "error": str(e) or type(e).__name__})
    return True


def handle_remote(h: Any, path: str) -> None:
    """Another machine on the home network. Server role only, signed requests only."""
    s = settings()
    addr = str(getattr(h, "client_address", ("",))[0])
    if s["role"] != "server" or path not in (PING, POST):
        return _send(h, 404, {"ok": False, "error": "no dictation server here"})
    if not updater._peer_ok(addr):
        return _send(h, 403, {"ok": False, "error": "home network only"})
    secret = updater.settings()["pass"]
    body = b""
    if h.command == "POST" and path == POST:
        got = _read(h)
        if got is None or got[:4] != b"RIFF":
            return _send(h, 400, {"ok": False, "error": "send a 16 kHz mono WAV"})
        body = got
    elif not (h.command == "GET" and path == PING):
        return _send(h, 405, {"ok": False, "error": "method"})
    if not check_sig(secret, h.headers, path, body):
        time.sleep(1.0)  # slow guessing down
        return _send(h, 401, {"ok": False, "error": "locked"})
    if not body:
        return _send(h, 200, _ping(s))
    try:
        _send(h, 200, {"ok": True, "text": transcribe_local(s, body), "model": model_label(s)})
    except (OSError, http.client.HTTPException, ValueError, RuntimeError) as e:
        _send(h, 503, {"ok": False, "error": str(e) or type(e).__name__})
