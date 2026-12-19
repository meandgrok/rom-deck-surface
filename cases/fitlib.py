"""Shared .romfit case-pack serving and wilt math. Used by ROM CAT and tests.

Wilt thresholds (days since last launch), from each pack's wilt_days
or the default [3, 7, 14, 30]:

    bloom     the rom is running now (warm)
    fresh     last used less than 3 days ago, or never / unreadable
              (healthy default — a new or untracked rom is not shown wilted)
    droop     3 up to (not including) 7 days
    wilt      7 up to 14 days
    dry       14 up to 30 days
    dormant   30 days or more

Daily roms can also be "thirsty" (not launched since local midnight);
that flag is separate from the wilt stage.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

FIT_CART_TYPES = ("classicboi", "julie")
FIT_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
FIT_WILT_DAYS = [3, 7, 14, 30]
FIT_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
FIT_FILE_SUFFIXES = {".css"} | FIT_IMAGE_SUFFIXES
STAGES = ("bloom", "fresh", "droop", "wilt", "dry", "dormant")
CODE_RE = re.compile(r"[a-z0-9]+\.[a-z0-9]{3}$")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}$")
PACK_CODE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
ROM_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}$")
REL_RE = re.compile(r"[A-Za-z0-9._/-]{1,128}\.(svg|png|webp|css|jpg|jpeg|gif)$")


def wilt_stage(
    last_used: Any = None,
    now: datetime | None = None,
    wilt_days: list[int] | tuple[int, ...] | None = None,
    warm: bool = False,
) -> str:
    """Return the decay stage for a rom case."""
    if warm:
        return "bloom"
    days_list = list(wilt_days or FIT_WILT_DAYS)
    while len(days_list) < 4:
        days_list.append(FIT_WILT_DAYS[len(days_list)])
    last = _parse_when(last_used)
    if last is None:
        return "fresh"
    here = now or datetime.now().astimezone()
    if last.tzinfo is None:
        last = last.replace(tzinfo=here.tzinfo)
    if here.tzinfo is None:
        here = here.replace(tzinfo=last.tzinfo)
    days = int((here - last).total_seconds() // 86400)
    if days < days_list[0]:
        return "fresh"
    if days < days_list[1]:
        return "droop"
    if days < days_list[2]:
        return "wilt"
    if days < days_list[3]:
        return "dry"
    return "dormant"


def thirsty(last_used: Any = None, now: datetime | None = None, daily: bool = False, warm: bool = False) -> bool:
    if not daily or warm:
        return False
    here = now or datetime.now().astimezone()
    mid = here.replace(hour=0, minute=0, second=0, microsecond=0)
    last = _parse_when(last_used)
    return last is None or last < mid


def _parse_when(raw: Any) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


class FitLib:
    """Read installed + builtin .romfit packs and answer /cases/* requests."""

    def __init__(
        self,
        builtin: Path,
        installed: Path | None = None,
        usage_file: Path | None = None,
    ) -> None:
        self.builtin = Path(builtin)
        self.installed = Path(installed) if installed else None
        self.usage_file = Path(usage_file) if usage_file else None

    def roots(self) -> list[tuple[Path, bool]]:
        out: list[tuple[Path, bool]] = []
        if self.builtin.is_dir():
            out.append((self.builtin, True))
        if self.installed and self.installed.is_dir() and self.installed.resolve() != self.builtin.resolve():
            out.append((self.installed, False))
        return out

    def _manifest(self, folder: Path) -> dict[str, Any] | None:
        try:
            man = json.loads((folder / "romfit.manifest").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(man, dict):
            return None
        code = str(man.get("code") or "").strip()
        name = str(man.get("name") or "").strip()
        if not CODE_RE.fullmatch(code) or not NAME_RE.fullmatch(name):
            return None
        types = [t for t in (man.get("types") or []) if isinstance(t, dict) and FIT_ID_RE.fullmatch(str(t.get("id") or ""))]
        looks = [x for x in (man.get("looks") or []) if isinstance(x, dict) and FIT_ID_RE.fullmatch(str(x.get("id") or ""))]
        glyphs = man.get("glyphs") if isinstance(man.get("glyphs"), dict) else {}
        return {**man, "code": code, "name": name, "types": types, "looks": looks, "glyphs": glyphs}

    def fit_list(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for root, builtin in self.roots():
            try:
                kids = sorted(root.iterdir())
            except OSError:
                continue
            for d in kids:
                if not (d.is_dir() and d.name.lower().endswith(".romfit")):
                    continue
                man = self._manifest(d)
                if man is None or man["code"] in seen:
                    continue
                seen.add(man["code"])
                out.append({**man, "builtin": builtin, "_dir": d})
        return out

    def fit_index(self) -> dict[str, Any]:
        types: dict[str, Any] = {}
        looks: dict[str, Any] = {}
        for pack in self.fit_list():
            for t in pack["types"]:
                types.setdefault(str(t["id"]), (pack, t))
            for lk in pack["looks"]:
                looks[f"{pack['code']}/{lk['id']}"] = (pack, lk)
        return {"types": types, "looks": looks}

    def _tints(self) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for pack in self.fit_list():
            if pack["code"] != "cc.cls":
                continue
            for t in pack.get("tints") or []:
                if not isinstance(t, dict):
                    continue
                tid = str(t.get("id") or "").strip().lower()
                sw = str(t.get("swatch") or "").strip().lower()
                if FIT_ID_RE.fullmatch(tid) and re.fullmatch(r"#[0-9a-f]{6}", sw):
                    out.append({"id": tid, "swatch": sw})
        return out

    def look_class(self, key: str) -> str:
        return "rf-look-" + re.sub(r"[^a-z0-9-]", "-", key.lower())

    def glyphs_public(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for pack in self.fit_list():
            for rid, rel in (pack.get("glyphs") or {}).items():
                rid_s, rel_s = str(rid), str(rel)
                if rid_s in out:
                    continue
                if ROM_ID_RE.fullmatch(rid_s) and REL_RE.fullmatch(rel_s):
                    out[rid_s] = f"/cases/{pack['code']}/{rel_s}"
        return out

    def fit_public(self) -> dict[str, Any]:
        idx = self.fit_index()
        packs = []
        for pack in self.fit_list():
            packs.append({
                "code": pack["code"],
                "name": pack["name"],
                "maker": str(pack.get("maker") or ""),
                "version": pack.get("version") or 1,
                "builtin": pack["builtin"],
                "types": [str(t["id"]) for t in pack["types"]],
                "looks": [f"{pack['code']}/{x['id']}" for x in pack["looks"]],
            })
        types = {}
        for tid, (pack, t) in idx["types"].items():
            dl = str(t.get("default_look") or "")
            types[tid] = {
                "pack": pack["code"],
                "name": str(t.get("name") or tid),
                "markup": "cart" if tid in FIT_CART_TYPES else "fit",
                "decay_default": bool(t.get("decay_default")),
                "default_look": f"{pack['code']}/{dl}" if dl else "",
                "wilt_days": pack.get("wilt_days") or FIT_WILT_DAYS,
            }
        looks = {}
        for key, (pack, lk) in idx["looks"].items():
            prev = str(lk.get("preview") or "")
            looks[key] = {
                "type": str(lk.get("type") or ""),
                "name": str(lk.get("name") or lk["id"]),
                "only_roms": [str(r) for r in (lk.get("only_roms") or [])],
                "class": self.look_class(key),
                "preview": f"/cases/{pack['code']}/{prev}" if prev else "",
            }
        return {
            "ok": True,
            "packs": packs,
            "types": types,
            "looks": looks,
            "tints": self._tints(),
            "glyphs": self.glyphs_public(),
        }

    def _css_file(self, pack: dict[str, Any], rel: str, look_class: str = "") -> str:
        if not rel:
            return ""
        base = pack["_dir"].resolve()
        f = (base / rel).resolve()
        if not str(f).startswith(str(base) + os.sep) or not f.is_file():
            return ""
        css = f.read_text(encoding="utf-8", errors="replace")
        here = f"/cases/{pack['code']}/"
        folder = Path(rel).parent.as_posix()
        prefix = here + ("" if folder in ("", ".") else folder + "/")
        css = re.sub(
            r"url\(\s*(['\"]?)(?![a-z]+:|/)([^)'\"]+)\1\s*\)",
            lambda m: f'url("{prefix}{m.group(2).strip()}")',
            css,
            flags=re.I,
        )
        if look_class:
            css = css.replace(".LOOK", "." + look_class)
        return f"/* {pack['code']} · {rel} */\n{css}\n"

    def fit_css(self, types: list[str], looks: list[str]) -> str:
        idx = self.fit_index()
        parts: list[str] = []
        done_base: set[str] = set()
        want_looks: list[str] = [lk for lk in looks if lk in idx["looks"]]
        glyph_packs = False
        classic = next((p for p in self.fit_list() if p["code"] == "cc.cls"), None)
        if classic and types:
            done_base.add(classic["code"])
            parts.append(self._css_file(classic, str(classic.get("base") or "")))
        for tid in types:
            hit = idx["types"].get(tid)
            if not hit:
                continue
            pack, t = hit
            if pack["code"] not in done_base:
                done_base.add(pack["code"])
                parts.append(self._css_file(pack, str(pack.get("base") or "")))
            if tid not in FIT_CART_TYPES:
                parts.append(self._css_file(pack, str(t.get("css") or "")))
            dl = str(t.get("default_look") or "")
            if dl and f"{pack['code']}/{dl}" not in want_looks:
                want_looks.append(f"{pack['code']}/{dl}")
            glyph_packs = glyph_packs or bool(t.get("glyphs"))
        for key in want_looks:
            hit = idx["looks"].get(key)
            if hit and str(hit[1].get("type") or "") in types:
                parts.append(self._css_file(hit[0], str(hit[1].get("css") or ""), self.look_class(key)))
        if glyph_packs:
            rules = []
            for pack in self.fit_list():
                for rid, rel in pack["glyphs"].items():
                    if ROM_ID_RE.fullmatch(str(rid)) and REL_RE.fullmatch(str(rel)):
                        rules.append(
                            f'.rf-case[data-rom="{rid}"] .rf-glyph{{'
                            f'background-image:url("/cases/{pack["code"]}/{rel}");color:transparent}}'
                        )
            parts.append("/* glyphs */\n" + "\n".join(rules) + "\n")
        return "".join(p for p in parts if p)

    def usage_last(self) -> dict[str, str]:
        path = self.usage_file
        if not path or not path.is_file():
            return {}
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        roms = doc.get("roms") if isinstance(doc, dict) else None
        if not isinstance(roms, dict):
            # some files are { "last": { id: iso } }
            last = doc.get("last") if isinstance(doc, dict) else None
            if isinstance(last, dict):
                return {str(k): str(v) for k, v in last.items() if v}
            return {}
        out: dict[str, str] = {}
        for rid, rec in roms.items():
            if isinstance(rec, dict):
                val = rec.get("last") or rec.get("last_used") or ""
            else:
                val = rec
            if val:
                out[str(rid)] = str(val)
        return out

    def pack_file(self, code: str, rel: str) -> Path | None:
        if not PACK_CODE_RE.fullmatch(code) or not REL_RE.fullmatch(rel) or ".." in rel:
            return None
        for pack in self.fit_list():
            if pack["code"] != code:
                continue
            base = pack["_dir"].resolve()
            f = (base / rel).resolve()
            if not str(f).startswith(str(base) + os.sep) or not f.is_file():
                return None
            if f.suffix.lower() not in FIT_FILE_SUFFIXES:
                return None
            return f
        return None

    def load_js(self) -> Path | None:
        f = self.builtin / "romfit-load.js"
        return f if f.is_file() else None

    def serve_get(self, path: str, query: dict[str, list[str]] | None = None) -> tuple[int, str, bytes] | None:
        """Answer a /cases/... GET. None if the path is not a cases route."""
        if path == "/cases/list":
            body = json.dumps(self.fit_public(), ensure_ascii=False).encode("utf-8")
            return 200, "application/json; charset=utf-8", body
        if path == "/cases/usage":
            body = json.dumps({"ok": True, "last": self.usage_last()}, ensure_ascii=False).encode("utf-8")
            return 200, "application/json; charset=utf-8", body
        if path == "/cases/fit.css":
            q = query or {}
            types = [t for t in ",".join(q.get("types", [])).split(",") if FIT_ID_RE.fullmatch(t)][:32]
            looks = [lk for lk in ",".join(q.get("looks", [])).split(",") if lk][:32]
            css = self.fit_css(types, looks).encode("utf-8")
            return 200, "text/css; charset=utf-8", css
        if path == "/cases/romfit-load.js":
            f = self.load_js()
            if not f:
                return 404, "text/plain; charset=utf-8", b"romfit-load.js missing"
            return 200, "text/javascript; charset=utf-8", f.read_bytes()
        if path.startswith("/cases/"):
            rest = path[len("/cases/") :]
            if "/" not in rest:
                return 404, "text/plain; charset=utf-8", b"romfit file"
            code, rel = rest.split("/", 1)
            f = self.pack_file(code, rel)
            if not f:
                return 404, "text/plain; charset=utf-8", b"romfit file"
            mime = {
                ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
            }.get(f.suffix.lower(), "application/octet-stream")
            return 200, mime, f.read_bytes()
        return None


def default_usage_path() -> Path | None:
    local = os.environ.get("DECK_HOST_USAGE", "").strip()
    if local:
        return Path(local).expanduser()
    app = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
    if not app:
        return None
    return Path(app) / "DeckHost" / "roms" / "usage.json"


def default_installed_path() -> Path | None:
    env = os.environ.get("DECK_HOST_CASES", "").strip()
    if env:
        return Path(env).expanduser()
    app = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
    if not app:
        return None
    return Path(app) / "DeckHost" / "cases"
