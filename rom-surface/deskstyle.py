"""Desk style: a per-mindset stylesheet that holds ONLY design tokens (deskstyle-p1).

data/styles/<profile>.css is a tiny `:root { --srf-...: ...; }` file: colors, opacity,
corner radius, shadow tint, a font from a short list, and a CSS-only background
(solid / grid / dots / gradient / a few textures). Never positions, sizes or layout.

Layering (last wins): base Surface CSS, then the mindset's .dsc skin, then this.
The desk applies the tokens client-side (rom/deskstyle.js); nothing here touches the
machine-wide skins active.json.

The server is the only judge of what is allowed: sanitize() keeps whitelisted --srf-*
properties with safe values and reports every dropped line with its line number, so a
bad line never breaks the desk. Saved files are re-rendered from the clean tokens.

Self-contained (stdlib only). server.py calls configure(DATA) and handle(...).
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

LOCK = threading.Lock()
_DATA: Path = Path(__file__).resolve().parent / "data"
MAX_TEXT = 20_000

# ---------- the whitelist ----------
# (name, kind, label, group). Kinds: color, radius, font, opacity, length, angle, bgtype, shape.
TOKENS: list[tuple[str, str, str, str]] = [
    ("--srf-desk-bg", "color", "Desk background", "Desk"),
    ("--srf-text", "color", "Text", "Desk"),
    ("--srf-muted", "color", "Muted text", "Desk"),
    ("--srf-accent", "color", "Accent", "Desk"),
    ("--srf-accent-ink", "color", "Text on accent", "Desk"),
    ("--srf-selection", "color", "Selection", "Desk"),
    ("--srf-focus", "color", "Focus ring", "Desk"),
    ("--srf-font", "font", "Font", "Desk"),
    ("--srf-font-chip", "font", "Label font (chip, titles)", "Desk"),
    ("--srf-radius", "radius", "Corners (menus, dialogs, groups)", "Desk"),
    ("--srf-frame", "color", "Window frame", "Windows"),
    ("--srf-frame-radius", "radius", "Window corners", "Windows"),
    ("--srf-title-bg", "color", "Title bar (active)", "Windows"),
    ("--srf-title-ink", "color", "Title text (active)", "Windows"),
    ("--srf-title-idle-bg", "color", "Title bar (inactive)", "Windows"),
    ("--srf-title-idle-ink", "color", "Title text (inactive)", "Windows"),
    ("--srf-shadow-tint", "color", "Shadow tint", "Windows"),
    ("--srf-strip-bg", "color", "Top strip", "Chrome"),
    ("--srf-strip-ink", "color", "Top strip text", "Chrome"),
    ("--srf-chip-bg", "color", "IOX chip", "Chrome"),
    ("--srf-chip-ink", "color", "IOX chip text", "Chrome"),
    ("--srf-chip-rule", "color", "IOX chip edge", "Chrome"),
    ("--srf-menu-bg", "color", "Menus & dialogs", "Chrome"),
    ("--srf-menu-ink", "color", "Menu text", "Chrome"),
    ("--srf-menu-rule", "color", "Menu edge", "Chrome"),
    ("--srf-menu-hover", "color", "Menu hover", "Chrome"),
    ("--srf-dock-bg", "color", "Dock bar", "Launcher"),
    ("--srf-dock-ink", "color", "Dock text", "Launcher"),
    ("--srf-tile-bg", "color", "Tiles & pills", "Launcher"),
    ("--srf-tile-ink", "color", "Tile text", "Launcher"),
    ("--srf-tile-rule", "color", "Tile edge", "Launcher"),
    ("--srf-tile-radius", "radius", "Tile corners", "Launcher"),
    # background (pure CSS, panned/zoomed with the desk except gradient)
    ("--srf-bg-type", "bgtype", "Background", "Background"),
    ("--srf-bg-color", "color", "Pattern color", "Background"),
    ("--srf-bg-opacity", "opacity", "Pattern opacity", "Background"),
    ("--srf-bg-size", "length", "Pattern size", "Background"),
    ("--srf-bg-weight", "weight", "Line / dot weight", "Background"),
    ("--srf-bg-shape", "shape", "Gradient shape", "Background"),
    ("--srf-bg-angle", "angle", "Gradient angle", "Background"),
    ("--srf-bg-stop-1", "color", "Gradient stop 1", "Background"),
    ("--srf-bg-stop-2", "color", "Gradient stop 2", "Background"),
    ("--srf-bg-stop-3", "color", "Gradient stop 3 (optional)", "Background"),
]
KIND = {n: k for n, k, _, _ in TOKENS}
ORDER = [n for n, _, _, _ in TOKENS]
BG_TYPES = ["solid", "grid", "dots", "gradient", "paper", "scanlines", "crosshatch", "checker", "stripes"]
SHAPES = ["linear", "radial"]
FONTS: dict[str, str] = {
    "Segoe UI": '"Segoe UI", system-ui, sans-serif',
    "System": "system-ui, sans-serif",
    "Georgia": 'Georgia, "Times New Roman", serif',
    "Palatino": '"Palatino Linotype", Palatino, Georgia, serif',
    "Trebuchet MS": '"Trebuchet MS", "Segoe UI", sans-serif',
    "Verdana": "Verdana, Tahoma, sans-serif",
    "Courier New": '"Courier New", Courier, monospace',
    "Consolas": "Consolas, ui-monospace, monospace",
    "Special Elite": '"Special Elite", "Courier New", monospace',
    "Comic Sans MS": '"Comic Sans MS", "Comic Neue", cursive',
    "Impact": 'Impact, "Arial Narrow", sans-serif',
    "Serif": "serif",
    "Sans-serif": "sans-serif",
    "Monospace": "ui-monospace, monospace",
}
_FONT_KEYS = {k.lower(): k for k in FONTS}
NAMED = {
    "transparent", "black", "white", "red", "green", "blue", "yellow", "orange", "purple", "pink",
    "gray", "grey", "silver", "gold", "navy", "teal", "maroon", "olive", "lime", "aqua", "fuchsia",
    "cyan", "magenta", "indigo", "violet", "brown", "tan", "beige", "ivory", "coral", "salmon",
    "crimson", "plum", "orchid", "lavender", "khaki", "turquoise", "chocolate", "tomato", "wheat",
    "snow", "linen", "mintcream", "honeydew", "slategray", "slategrey", "darkslategray", "dimgray",
    "rebeccapurple", "midnightblue", "steelblue", "skyblue", "seagreen", "forestgreen", "firebrick",
    "hotpink", "deeppink", "rosybrown", "sienna", "peru", "goldenrod", "darkgoldenrod", "cornsilk",
}

_HEX = re.compile(r"^#(?:[0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$", re.I)
_NUM = r"[+-]?(?:\d+\.?\d*|\.\d+)"
_FUNC = re.compile(r"^(rgba?|hsla?)\(\s*(" + _NUM + r")(%|deg)?\s*[, ]\s*(" + _NUM + r")(%)?\s*[, ]\s*(" + _NUM
                   + r")(%)?\s*(?:[,/]\s*(" + _NUM + r")(%)?\s*)?\)$", re.I)
_LEN = re.compile(r"^(" + _NUM + r")(px|rem|em)?$", re.I)
_ANG = re.compile(r"^(" + _NUM + r")(deg)?$", re.I)
_BAD = re.compile(r"url\s*\(|expression\s*\(|javascript\s*:|@import|\\|<|>|\{|\}|;|/\*|\*/|!\s*important|attr\s*\(|var\s*\(|env\s*\(|calc\s*\(", re.I)
NAME_RE = re.compile(r"^--srf-[a-z0-9-]{1,40}$")


def _n(v: str) -> str:
    s = f"{float(v):.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def clean_color(v: str) -> str | None:
    s = v.strip()
    low = s.lower()
    if _HEX.match(s):
        return low
    if low in NAMED:
        return low
    m = _FUNC.match(s)
    if not m:
        return None
    fn = m.group(1).lower()
    a, au, b, bu, c, cu, al, alu = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7), m.group(8), m.group(9)
    if fn.startswith("rgb"):
        if au == "deg" or not all(0 <= float(x) <= (100 if u else 255) for x, u in ((a, au), (b, bu), (c, cu))):
            return None
        parts = [_n(a) + (au or ""), _n(b) + (bu or ""), _n(c) + (cu or "")]
    else:
        if au == "%" or not (0 <= float(b) <= 100 and 0 <= float(c) <= 100) or bu != "%" or cu != "%":
            return None
        parts = [_n(a) + (au or ""), _n(b) + "%", _n(c) + "%"]
    if al is not None:
        if not (0 <= float(al) <= (100 if alu else 1)):
            return None
        return f"{fn[:3]}a({', '.join(parts)}, {_n(al)}{alu or ''})"
    return f"{fn[:3]}({', '.join(parts)})"


def _clean_len(v: str, lo: float, hi: float, unitless_ok: bool = False) -> str | None:
    m = _LEN.match(v.strip())
    if not m:
        return None
    num, unit = float(m.group(1)), (m.group(2) or "").lower()
    if not unit:
        if not unitless_ok and num != 0:
            return None
        unit = "px"
    px = num * 16 if unit in ("rem", "em") else num
    if not lo <= px <= hi:
        return None
    return f"{_n(m.group(1))}{unit}"


def clean_value(name: str, value: str) -> tuple[str | None, str]:
    """(clean value, '') or (None, why)."""
    kind = KIND.get(name)
    v = value.strip()
    if kind is None:
        return None, f"{name} isn't a desk style token"
    if not v:
        return None, "empty value"
    if len(v) > 120:
        return None, "value too long"
    if _BAD.search(v):
        return None, "not allowed here (no url(), var(), calc(), @import, scripts or braces)"
    if kind == "color":
        c = clean_color(v)
        return (c, "") if c else (None, "expected a color like #1a2030, rgb(…), hsl(…) or a color name")
    if kind == "radius":
        c = _clean_len(v, 0, 32, unitless_ok=True)
        return (c, "") if c else (None, "expected a corner radius 0–32px")
    if kind == "length":
        c = _clean_len(v, 4, 400, unitless_ok=True)
        return (c, "") if c else (None, "expected a pattern size 4–400px")
    if kind == "weight":
        c = _clean_len(v, 0.5, 12, unitless_ok=True)
        return (c, "") if c else (None, "expected a weight 0.5–12px")
    if kind == "opacity":
        m = re.match(r"^(" + _NUM + r")(%)?$", v)
        if not m:
            return None, "expected an opacity 0–1 (or 0–100%)"
        x = float(m.group(1)) / (100 if m.group(2) else 1)
        return (_n(str(x)), "") if 0 <= x <= 1 else (None, "expected an opacity 0–1 (or 0–100%)")
    if kind == "angle":
        m = _ANG.match(v)
        if not m or not -360 <= float(m.group(1)) <= 360:
            return None, "expected an angle like 135deg"
        return f"{_n(m.group(1))}deg", ""
    if kind == "font":
        k = _FONT_KEYS.get(v.strip("\"' ").lower())
        return (k, "") if k else (None, "font must be one of: " + ", ".join(FONTS))
    if kind == "bgtype":
        t = v.lower()
        return (t, "") if t in BG_TYPES else (None, "background type must be one of: " + ", ".join(BG_TYPES))
    if kind == "shape":
        t = v.lower()
        return (t, "") if t in SHAPES else (None, "gradient shape is linear or radial")
    return None, "unknown kind"


_GRAD = re.compile(r"^(linear|radial)-gradient\((.*)\)$", re.I | re.S)


def _split_top(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [x.strip() for x in out]


def parse_gradient(value: str) -> tuple[dict[str, str] | None, str]:
    """The whitelisted gradient grammar: linear-gradient([<angle>,] c1 [p%], c2 [p%][, c3 [p%]])
    or radial-gradient([circle,] c1, c2[, c3]). Becomes the shape / angle / stop tokens."""
    v = value.strip()
    if _BAD.search(v):
        return None, "not allowed here (no url(), var(), calc(), @import, scripts or braces)"
    m = _GRAD.match(v)
    if not m:
        return None, "expected linear-gradient(…) or radial-gradient(…)"
    shape = m.group(1).lower()
    parts = _split_top(m.group(2))
    out: dict[str, str] = {"--srf-bg-type": "gradient", "--srf-bg-shape": shape}
    if parts and shape == "linear" and _ANG.match(parts[0]) and parts[0].lower().endswith("deg"):
        ang, why = clean_value("--srf-bg-angle", parts.pop(0))
        if ang is None:
            return None, why
        out["--srf-bg-angle"] = ang
    elif parts and shape == "radial" and parts[0].lower() in ("circle", "ellipse", "circle at center", "ellipse at center"):
        parts.pop(0)
    if not 2 <= len(parts) <= 3:
        return None, "a gradient takes 2 or 3 color stops"
    for i, p in enumerate(parts, 1):
        col = re.sub(r"\s+" + _NUM + r"%$", "", p).strip()
        c = clean_color(col)
        if not c:
            return None, f"stop {i}: expected a color"
        out[f"--srf-bg-stop-{i}"] = c
    return out, ""


def _strip_comments(text: str) -> str:
    """Comments become spaces (newlines kept) so line numbers still line up."""
    return re.sub(r"/\*.*?(\*/|$)", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def sanitize(text: Any) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Keep whitelisted --srf-* declarations inside :root (or bare). Everything else is
    dropped with an error {line, msg, text}. Later lines win over earlier ones."""
    tokens: dict[str, str] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(text, str):
        return tokens, [{"line": 0, "msg": "style must be text", "text": ""}]
    if len(text) > MAX_TEXT:
        return tokens, [{"line": 0, "msg": f"style is too long (max {MAX_TEXT} characters)", "text": ""}]
    raw_lines = text.splitlines()
    src = _strip_comments(text.replace("\r\n", "\n").replace("\r", "\n"))
    i, n, line = 0, len(src), 1

    def err(ln: int, msg: str) -> None:
        snippet = raw_lines[ln - 1].strip()[:80] if 0 < ln <= len(raw_lines) else ""
        errors.append({"line": ln, "msg": msg, "text": snippet})

    def take_decl(chunk: str, ln: int) -> None:
        body = chunk.strip()
        if not body:
            return
        if ":" not in body:
            err(ln, "expected  --srf-name: value;")
            return
        name, value = body.split(":", 1)
        name = name.strip().lower()
        if not NAME_RE.match(name):
            err(ln, f"only --srf-* tokens are allowed (got “{name[:40]}”)")
            return
        if name == "--srf-bg-gradient":
            got, why = parse_gradient(value)
            if got is None:
                err(ln, why)
            else:
                tokens.update(got)
            return
        clean, why = clean_value(name, value)
        if clean is None:
            err(ln, why)
            return
        tokens[name] = clean

    def skip_block(j: int) -> int:
        """j points just past '{'; return index past the matching '}'."""
        depth = 1
        while j < n and depth:
            if src[j] == "{":
                depth += 1
            elif src[j] == "}":
                depth -= 1
            j += 1
        return j

    buf, buf_line = "", 1
    while i < n:
        ch = src[i]
        if ch == "{":
            prelude = buf.strip()
            pl = buf_line + buf[: len(buf) - len(buf.lstrip())].count("\n")
            buf = ""
            head, _, last = prelude.rpartition("\n")
            if head.strip() and last.strip().lower() == ":root":  # a bare line missing its ';'
                take_decl(head, pl)
                prelude = ":root"
            if prelude.lower() == ":root":
                # declarations until the matching '}'
                j, decl, decl_line, cur = i + 1, "", line, line
                while j < n and src[j] != "}":
                    c = src[j]
                    if c == "{":
                        err(cur, "nested blocks aren't allowed")
                        end = skip_block(j + 1)
                        cur += src[j:end].count("\n")
                        j, decl = end, ""
                        continue
                    if c == ";":
                        take_decl(decl, decl_line)
                        decl = ""
                    else:
                        if not decl.strip() and c not in " \t\n":
                            decl_line = cur
                        decl += c
                    if c == "\n":
                        cur += 1
                    j += 1
                take_decl(decl, decl_line)
                line = cur
                i = j + 1
            else:
                what = "@-rules aren't allowed" if prelude.startswith("@") else f"only :root is allowed (selector “{prelude[:40]}” ignored)"
                err(pl, what)
                end = skip_block(i + 1)
                line += src[i:end].count("\n")
                i = end
            buf_line = line
            continue
        if ch == ";":
            stmt = buf
            sl = buf_line + stmt[: len(stmt) - len(stmt.lstrip())].count("\n")
            buf = ""
            s = stmt.strip()
            if s.startswith("@"):
                err(sl, "@-rules aren't allowed")
            elif s:
                take_decl(s, sl)  # bare declarations are fine too
            i += 1
            buf_line = line
            continue
        if ch == "}":
            err(line, "stray }")
            buf = ""
            i += 1
            buf_line = line
            continue
        if ch == "\n":
            line += 1
            if not buf.strip():
                buf, buf_line = "", line
                i += 1
                continue
        buf += ch
        i += 1
    tail = buf.strip()
    if tail:
        tl = buf_line + buf[: len(buf) - len(buf.lstrip())].count("\n")
        if tail.startswith("@"):
            err(tl, "@-rules aren't allowed")
        else:
            take_decl(tail, tl)
    return tokens, errors


def render(tokens: dict[str, str], title: str = "") -> str:
    """The clean file: colors etc. in one :root block, the background in another."""
    head = "/* Desk style" + (f" · {re.sub(r'[^A-Za-z0-9 ._-]', '', title)[:40]}" if title else "") + \
        "\n   Colors, fonts, corners and the background only: positions and sizes stay\n" \
        "   with the Surface. Delete a line to fall back to the skin. */\n"
    main = [n for n in ORDER if n in tokens and not n.startswith("--srf-bg-")]
    bg = [n for n in ORDER if n in tokens and n.startswith("--srf-bg-")]
    out = head + ":root {\n" + "".join(f"  {n}: {tokens[n]};\n" for n in main) + "}\n"
    out += "\n/* background: " + " | ".join(BG_TYPES) + " */\n:root {\n" + \
        "".join(f"  {n}: {tokens[n]};\n" for n in bg) + "}\n"
    return out


def css_values(tokens: dict[str, str]) -> dict[str, str]:
    """What the desk puts on :root (fonts become their stacks)."""
    return {n: (FONTS[v] if KIND.get(n) == "font" else v) for n, v in tokens.items()}


def schema() -> dict[str, Any]:
    return {"tokens": [{"name": n, "kind": k, "label": lab, "group": g} for n, k, lab, g in TOKENS],
            "fonts": FONTS, "bg_types": BG_TYPES, "shapes": SHAPES}


# ---------- files ----------

def configure(data_dir: Path) -> None:
    global _DATA
    _DATA = Path(data_dir)


def _slug(profile: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", str(profile or "").strip().lower()).strip("-")[:48]
    return s or "host"


def style_path(profile: str) -> Path:
    return _DATA / "styles" / f"{_slug(profile)}.css"


POLICY = "_policy.json"


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")  # utf-8, no BOM
    tmp.replace(p)


def load(profile: str) -> dict[str, str]:
    try:
        text = style_path(profile).read_text(encoding="utf-8")
    except OSError:
        return {}
    return sanitize(text)[0]  # re-checked on every read


def save(profile: str, text: Any, title: str = "") -> tuple[dict[str, str], list[dict[str, Any]], str]:
    tokens, errors = sanitize(text)
    clean = render(tokens, title)
    with LOCK:
        if tokens:
            _write(style_path(profile), clean)
        else:
            try:
                style_path(profile).unlink()
            except OSError:
                pass
    return tokens, errors, clean


def reset(profile: str) -> None:
    with LOCK:
        try:
            style_path(profile).unlink()
        except OSError:
            pass


def _policy() -> dict[str, Any]:
    try:
        d = json.loads((_DATA / "styles" / POLICY).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def guest_allowed(name: str) -> bool:
    """Default: a guest may style their own desk. The owner can switch that off."""
    return _slug(name) not in set(_policy().get("locked") or [])


def set_guest_allowed(name: str, allow: bool) -> None:
    with LOCK:
        p = _policy()
        locked = set(p.get("locked") or [])
        (locked.discard if allow else locked.add)(_slug(name))
        p["locked"] = sorted(locked)
        _write(_DATA / "styles" / POLICY, json.dumps(p, indent=2) + "\n")


# ---------- http ----------

def _payload(profile: str, tokens: dict[str, str], errors: list, title: str, can_edit: bool, **extra: Any) -> dict[str, Any]:
    return {"ok": True, "profile": profile, "tokens": tokens, "css": css_values(tokens),
            "text": render(tokens, title), "errors": errors, "can_edit": can_edit, **extra}


def handle(h: Any, method: str, path: str, data: dict[str, Any], profile: str, role: str, title: str = "") -> bool:
    """GET /api/deskstyle, POST /api/deskstyle/{check,save,reset,policy}. Returns True if handled.
    Everyone edits only their OWN profile's style; guests only when the owner allows it."""
    if not path.startswith("/api/deskstyle"):
        return False
    can_edit = role == "owner" or guest_allowed(profile)
    if method == "GET" and path == "/api/deskstyle":
        tokens = load(profile)
        h._json(200, _payload(profile, tokens, [], title, can_edit, schema=schema(),
                              saved=style_path(profile).is_file()))
        return True
    if method != "POST":
        h._json(405, {"ok": False, "error": "method not allowed"})
        return True
    if path == "/api/deskstyle/check":  # no write: the live preview
        tokens, errors = sanitize(data.get("text"))
        h._json(200, {"ok": True, "tokens": tokens, "css": css_values(tokens), "errors": errors})
        return True
    if path == "/api/deskstyle/policy":
        if role != "owner":
            h._json(403, {"ok": False, "error": "owner only"})
            return True
        name = str(data.get("guest") or "").strip()
        if not name:
            h._json(400, {"ok": False, "error": "guest required"})
            return True
        set_guest_allowed(name, bool(data.get("allow")))
        h._json(200, {"ok": True, "guest": _slug(name), "allow": guest_allowed(name)})
        return True
    if path in ("/api/deskstyle/save", "/api/deskstyle/reset"):
        if not can_edit:
            h._json(403, {"ok": False, "error": "the owner hasn't allowed desk styles for this desk"})
            return True
        if path.endswith("/reset"):
            reset(profile)
            h._json(200, _payload(profile, {}, [], title, can_edit, saved=False))
            return True
        tokens, errors, _ = save(profile, data.get("text"), title)
        h._json(200, _payload(profile, tokens, errors, title, can_edit, saved=bool(tokens)))
        return True
    h._json(404, {"ok": False, "error": "not found"})
    return True
