#!/usr/bin/env python3
"""Rosewood OS host Drive-with-Grok CLI (tools/drive.py).

Drives the local Rosewood OS desktop over loopback HTTP (127.0.0.1).
Registered in Mira Terminal as `drive`.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

USAGE = """Rosewood OS · Drive it with Grok (cc.srf)

Usage:
  drive [--json] [--as ACTOR] [--url URL] <verb> [args...]

Verbs:
  status                        Open windows, docked panels, and current selection
  roms                          Installed ROMs, versions, and Drive manual paths
  open <rom> [item]             Open a ROM (optionally at an item; broadcasts to sideCAB)
  focus <rom>                   Bring a ROM window to the front
  fullscreen <rom | --exit>     Take over full screen with a ROM, or exit full screen
  exit-fullscreen               Exit ROM full screen back to the desk
  minimize <rom>                Minimize a ROM window
  restore <rom>                 Restore a minimized, maximized, or full-screen ROM
  tile <rom1> <rom2> [...]      Tile ROMs side by side (alias: arrange)
  close <rom> [--force]         Close a ROM (refuses unsaved edits unless --force)
  grokchat                      Show the page grokCHAT opens to
  set-grokchat <url>            Set the page grokCHAT opens to (https://grok.com/ only)
  reset-grokchat                Clear the saved grokCHAT opening page
  manual <rom>                  Print a ROM's Drive manual (use 'host' for Rosewood OS)
  say "<phrase>"                Map a natural phrase deterministically to a drive verb

Options:
  --json                        Print machine-readable JSON
  --as ACTOR                    Actor name logged to Mira Terminal (default: Grok)
  --url URL                     Loopback host URL (default: $SURFACE_URL or http://127.0.0.1:43177)
  --force                       Override unsaved-edits refusal on close
  -h, --help                    Show this help
"""


def _default_url() -> str:
    env_url = (os.environ.get("SURFACE_URL") or "").strip()
    if env_url:
        return env_url.rstrip("/")
    port = (os.environ.get("SURFACE_PORT") or "43177").strip()
    return f"http://127.0.0.1:{port}"


def _is_loopback_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "http" and host in ("127.0.0.1", "localhost", "::1")


def _request(base_url: str, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    if not _is_loopback_url(base_url):
        return 403, {"ok": False, "error": "drive only talks to loopback (127.0.0.1 / localhost)"}
    url = base_url.rstrip("/") + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw else {"ok": True}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else {"ok": False, "error": f"HTTP {e.code}"}
        except ValueError:
            payload = {"ok": False, "error": raw or f"HTTP {e.code}"}
        return e.code, payload
    except urllib.error.URLError as e:
        return 503, {"ok": False, "error": f"could not reach Rosewood host at {base_url}: {e.reason}"}


def _extract_flags(argv: list[str]) -> tuple[dict[str, Any], list[str], str]:
    opts: dict[str, Any] = {
        "json": False,
        "force": False,
        "exit": False,
        "help": False,
        "actor": (os.environ.get("ROSEWOOD_DRIVE_ACTOR") or "Grok").strip() or "Grok",
        "url": _default_url(),
    }
    pos: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            opts["help"] = True
        elif a == "--json":
            opts["json"] = True
        elif a == "--force":
            opts["force"] = True
        elif a == "--exit":
            opts["exit"] = True
        elif a in ("--as", "--by"):
            if i + 1 >= len(argv):
                return opts, pos, f"{a} requires a value"
            i += 1
            opts["actor"] = argv[i]
        elif a.startswith("--as="):
            opts["actor"] = a.split("=", 1)[1]
        elif a == "--url":
            if i + 1 >= len(argv):
                return opts, pos, "--url requires a value"
            i += 1
            opts["url"] = argv[i]
        elif a.startswith("--url="):
            opts["url"] = a.split("=", 1)[1]
        else:
            pos.append(a)
        i += 1
    return opts, pos, ""


def _fmt_status(res: dict[str, Any]) -> str:
    lines = [f"Rosewood OS ({res.get('sku', 'cc.srf')}) · port {res.get('port')} · clients {res.get('connected_clients', 0)}"]
    wins = res.get("windows") or []
    if not wins:
        lines.append("Windows: (none open)")
    else:
        lines.append(f"Windows ({len(wins)}):")
        for w in wins:
            flags = []
            if w.get("focused"):
                flags.append("focused")
            if w.get("fullscreen"):
                flags.append("fullscreen")
            if w.get("maximized"):
                flags.append("maximized")
            if w.get("minimized"):
                flags.append("minimized")
            if w.get("dirty"):
                flags.append(f"dirty: {w.get('dirty_reason') or 'unsaved edits'}")
            tag = f" [{', '.join(flags)}]" if flags else ""
            item = f" · item={w['item']}" if w.get("item") else ""
            lines.append(
                f"  - {w.get('name')} ({w.get('id')}) {w.get('w')}x{w.get('h')} @ ({w.get('x')},{w.get('y')}){item}{tag}"
            )
    sc = ((res.get("docked") or {}).get("sidecab") or {})
    lines.append(f"sideCAB: {'open' if sc.get('open') else 'closed'} · side={sc.get('side', 'right')}" + (" · popped" if sc.get("pop") else ""))
    sel = res.get("selection") or {}
    if sel.get("path") or sel.get("item"):
        lines.append(f"Selection: {sel.get('path') or sel.get('item')}" + (f" ({sel.get('rom')})" if sel.get("rom") else ""))
    return "\n".join(lines)


def _fmt_roms(res: dict[str, Any]) -> str:
    roms = res.get("roms") or []
    lines = [f"Installed ROMs ({len(roms)}):"]
    for r in roms:
        ver = f" v{r['version']}" if r.get("version") else ""
        man = f"manual={r.get('manual_kind')} ({r.get('manual_path')})" if r.get("has_manual") else "manual=none"
        cli = f" · cli={r['cli']}" if r.get("cli") else ""
        lines.append(f"  - {r.get('name')} [{r.get('sku')}]{ver}{cli} · {man}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    opts, pos, err = _extract_flags(sys.argv[1:] if argv is None else argv)
    if err:
        if opts["json"]:
            print(json.dumps({"ok": False, "error": err}))
        else:
            print(f"error: {err}", file=sys.stderr)
        return 2
    if opts["help"] or not pos or pos[0].lower() == "help":
        if opts["json"]:
            print(json.dumps({"ok": True, "usage": USAGE}))
        else:
            print(USAGE.rstrip())
        return 0

    verb = pos[0].lower()
    args = pos[1:]
    base = opts["url"]
    actor = opts["actor"]

    if verb == "status":
        code, res = _request(base, "GET", "/api/drive/status")
    elif verb == "roms":
        code, res = _request(base, "GET", "/api/drive/roms")
    elif verb == "grokchat":
        if args:
            code, res = 400, {"ok": False, "error": "grokchat takes no arguments; use set-grokchat <url> to change it"}
        else:
            code, res = _request(base, "GET", "/api/drive/grokchat")
    elif verb in ("set-grokchat", "reset-grokchat"):
        if (verb == "set-grokchat" and (len(args) != 1 or not args[0].strip())) or (verb == "reset-grokchat" and args):
            code, res = 400, {"ok": False, "error": "use set-grokchat <url> or reset-grokchat"}
        else:
            code, res = _request(base, "POST", "/api/drive/grokchat",
                                 {"url": args[0] if args else "", "actor": actor})
    elif verb == "manual":
        if not args:
            code, res = 400, {"ok": False, "error": "manual requires a ROM name or id (e.g. drive manual datBOX)"}
        else:
            q = urllib.parse.urlencode({"rom": args[0]})
            code, res = _request(base, "GET", f"/api/drive/manual?{q}")
    elif verb == "open":
        if not args:
            code, res = 400, {"ok": False, "error": "open requires a ROM name or id"}
        else:
            payload: dict[str, Any] = {"action": "open", "rom": args[0], "actor": actor}
            if len(args) > 1:
                payload["item"] = " ".join(args[1:])
            code, res = _request(base, "POST", "/api/drive/op", payload)
    elif verb == "focus":
        if not args:
            code, res = 400, {"ok": False, "error": "focus requires a ROM name or id"}
        else:
            code, res = _request(base, "POST", "/api/drive/op", {"action": "focus", "rom": args[0], "actor": actor})
    elif verb in ("exit-fullscreen", "unfullscreen"):
        code, res = _request(base, "POST", "/api/drive/op", {"action": "exit-fullscreen", "actor": actor})
    elif verb == "fullscreen":
        if opts["exit"] or (args and args[0].lower() in ("off", "exit", "leave", "none")):
            code, res = _request(base, "POST", "/api/drive/op", {"action": "exit-fullscreen", "actor": actor})
        elif not args:
            code, res = 400, {"ok": False, "error": "fullscreen requires a ROM name or --exit"}
        else:
            code, res = _request(base, "POST", "/api/drive/op", {"action": "fullscreen", "rom": args[0], "actor": actor})
    elif verb == "minimize":
        if not args:
            code, res = 400, {"ok": False, "error": "minimize requires a ROM name or id"}
        else:
            code, res = _request(base, "POST", "/api/drive/op", {"action": "minimize", "rom": args[0], "actor": actor})
    elif verb == "restore":
        if not args:
            code, res = 400, {"ok": False, "error": "restore requires a ROM name or id"}
        else:
            code, res = _request(base, "POST", "/api/drive/op", {"action": "restore", "rom": args[0], "actor": actor})
    elif verb in ("tile", "arrange"):
        if len(args) < 2:
            code, res = 400, {"ok": False, "error": f"{verb} requires at least two ROM names"}
        else:
            code, res = _request(base, "POST", "/api/drive/op", {"action": "tile", "roms": args, "actor": actor})
    elif verb == "close":
        if not args:
            code, res = 400, {"ok": False, "error": "close requires a ROM name or id"}
        else:
            code, res = _request(
                base, "POST", "/api/drive/op",
                {"action": "close", "rom": args[0], "force": bool(opts["force"]), "actor": actor},
            )
    elif verb == "say":
        if not args:
            code, res = 400, {"ok": False, "error": "say requires a phrase"}
        else:
            code, res = _request(
                base, "POST", "/api/drive/say",
                {"phrase": " ".join(args), "actor": actor, "force": bool(opts["force"])},
            )
    else:
        code, res = 400, {"ok": False, "error": f"unknown verb '{verb}' · run 'drive --help'"}

    ok = bool(res.get("ok")) and 200 <= code < 300
    if opts["json"]:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if not ok:
        if res.get("refused"):
            print(f"REFUSED: {res.get('reason') or res.get('error') or 'action refused'}")
        else:
            print(f"error: {res.get('error') or 'request failed'}")
        return 1

    if verb == "status" or (verb == "say" and res.get("action") == "status"):
        print(_fmt_status(res))
    elif verb == "roms" or (verb == "say" and res.get("action") == "roms"):
        print(_fmt_roms(res))
    elif verb == "grokchat":
        print("grokCHAT opens to " + str(res.get("url") or (str(res.get("default")) + " (default)")))
    elif verb == "manual" or (verb == "say" and res.get("action") == "manual"):
        print(res.get("content") or "")
    else:
        print(res.get("message") or f"{res.get('action', verb)} ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
