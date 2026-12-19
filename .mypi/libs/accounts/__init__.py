"""Shared Surface account records, sessions, and rom allowlists.

Owner and guest accounts live under .mypi/users/<account>/account.yaml.
Passwords are scrypt hashes. Sessions are HttpOnly cookies signed with a
server secret (never with the user's password). Never log a password,
passphrase, hash, salt, or session secret.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

COOKIE = "srf_sess"
OLD_COOKIE = "srf_lan"
LOGIN = "/__lan/login"
LOGOUT_PATHS = {"/__lan/logout", "/api/logout"}
MAX_AGE = 30 * 24 * 3600
OWNER_SLUG = "owner"
OWNER_DISPLAY = "Owner"
OWNER_ALIASES = frozenset({"owner"})
RESERVED = frozenset({
    "host", "master", "anon", "login", "logout", "api", "surface",
    "www", "admin", "root", "owner", "guest", "",
})
NAME_RE = re.compile(r"^[a-z0-9-]{1,24}$")
LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
_LOCK = threading.Lock()
_USERS: Path | None = None

DEFAULT_OWNER_PROFILES: list[dict[str, Any]] = [
    {"id": "host", "display": "Studio", "skin": "", "roms": []},
    {"id": "demo-host", "display": "Demo desk", "skin": "", "roms": []},
    {"id": "guest", "display": "Guest desk", "skin": "", "roms": []},
]


@dataclass(frozen=True)
class Identity:
    account: str
    profile: str
    role: str
    display: str = ""
    account_display: str = ""


def configure(users_root: Path) -> None:
    global _USERS
    _USERS = Path(users_root)


def users_root() -> Path:
    if _USERS is None:
        raise RuntimeError("accounts.configure() was not called")
    return _USERS


def is_local(h: Any) -> bool:
    try:
        return str(h.client_address[0]) in LOOPBACK
    except (AttributeError, IndexError, TypeError):
        return False


def clean_name(raw: str) -> str:
    name = re.sub(r"[^a-z0-9-]+", "-", str(raw or "").strip().lower()).strip("-")[:24]
    return name


def clean_rom(raw: str) -> str:
    s = re.sub(r"[^a-z0-9._-]+", "-", str(raw or "").strip().lower()).strip("-._")
    return s[:64]


def clean_display(raw: str, fallback: str = "") -> str:
    text = re.sub(r"[\r\n]+", " ", str(raw or "")).strip()[:40]
    return text or fallback


def _cookies(h: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(h.headers.get("Cookie") or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def hash_password(password: str) -> dict[str, Any]:
    if not password or len(password) > 1024:
        raise ValueError("bad password")
    salt = secrets.token_bytes(16)
    n, r, p, dklen = 16384, 8, 1, 64
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen)
    return {
        "algo": "scrypt",
        "salt": salt.hex(),
        "hash": digest.hex(),
        "n": n,
        "r": r,
        "p": p,
        "dklen": dklen,
    }


def verify_password(acct: dict[str, Any], password: str) -> bool:
    pw = acct.get("password") if isinstance(acct.get("password"), dict) else {}
    try:
        salt = bytes.fromhex(str(pw.get("salt") or ""))
        expected = bytes.fromhex(str(pw.get("hash") or ""))
        n = int(pw.get("n"))
        r = int(pw.get("r"))
        p = int(pw.get("p"))
        dklen = int(pw.get("dklen"))
    except (TypeError, ValueError):
        return False
    if not password or len(password) > 1024 or not salt or not expected:
        return False
    try:
        got = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen)
    except (TypeError, ValueError, MemoryError, OSError):
        return False
    return hmac.compare_digest(got, expected)


# ---------- tiny YAML subset (mappings, lists, scalars) ----------

def _fmt_scalar(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    s = str(v)
    if s == "" or re.search(r"[:#\[\]{}\n\r]|^\s|\s$", s) or s in ("true", "false", "null") or re.fullmatch(r"-?\d+", s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if s == "[]":
        return []
    if s in ("null", "~", ""):
        return "" if s == "" else None
    if s == "true":
        return True
    if s == "false":
        return False
    if re.fullmatch(r"-?\d+", s):
        try:
            return int(s)
        except ValueError:
            return s
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return s


def dump_yaml(doc: dict[str, Any]) -> str:
    lines: list[str] = []

    def write_map(data: dict[str, Any], indent: int) -> None:
        pad = "  " * indent
        for key, val in data.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(key)):
                continue
            if isinstance(val, dict):
                lines.append(f"{pad}{key}:")
                write_map(val, indent + 1)
            elif isinstance(val, list):
                if not val:
                    lines.append(f"{pad}{key}: []")
                elif all(isinstance(x, dict) for x in val):
                    lines.append(f"{pad}{key}:")
                    for item in val:
                        first = True
                        for ik, iv in item.items():
                            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(ik)):
                                continue
                            ipad = "  " * (indent + 1)
                            if first:
                                if isinstance(iv, list):
                                    if not iv:
                                        lines.append(f"{ipad}- {ik}: []")
                                    else:
                                        lines.append(f"{ipad}- {ik}:")
                                        for rom in iv:
                                            lines.append(f"{ipad}  - {_fmt_scalar(rom)}")
                                else:
                                    lines.append(f"{ipad}- {ik}: {_fmt_scalar(iv)}")
                                first = False
                            else:
                                if isinstance(iv, list):
                                    if not iv:
                                        lines.append(f"{ipad}  {ik}: []")
                                    else:
                                        lines.append(f"{ipad}  {ik}:")
                                        for rom in iv:
                                            lines.append(f"{ipad}    - {_fmt_scalar(rom)}")
                                else:
                                    lines.append(f"{ipad}  {ik}: {_fmt_scalar(iv)}")
                else:
                    lines.append(f"{pad}{key}:")
                    for item in val:
                        lines.append(f"{pad}  - {_fmt_scalar(item)}")
            else:
                lines.append(f"{pad}{key}: {_fmt_scalar(val)}")

    write_map(doc, 0)
    return "\n".join(lines) + "\n"


def load_yaml(text: str) -> dict[str, Any]:
    raw_lines = text.replace("\t", "  ").splitlines()
    items: list[tuple[int, str]] = []
    for line in raw_lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        items.append((indent, line.strip()))

    def parse_block(idx: int, ident: int) -> tuple[Any, int]:
        if idx >= len(items):
            return {}, idx
        if items[idx][0] < ident:
            return {}, idx
        if items[idx][1].startswith("- "):
            return parse_list(idx, ident)
        return parse_map(idx, ident)

    def parse_map(idx: int, ident: int) -> tuple[dict[str, Any], int]:
        out: dict[str, Any] = {}
        while idx < len(items):
            ind, body = items[idx]
            if ind < ident or body.startswith("- "):
                break
            if ind > ident:
                idx += 1
                continue
            if ":" not in body:
                idx += 1
                continue
            key, rest = body.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            idx += 1
            if rest != "":
                out[key] = _parse_scalar(rest)
                continue
            if idx < len(items) and items[idx][0] > ident:
                child, idx = parse_block(idx, items[idx][0])
                out[key] = child
            else:
                out[key] = ""
        return out, idx

    def parse_list(idx: int, ident: int) -> tuple[list[Any], int]:
        out: list[Any] = []
        while idx < len(items):
            ind, body = items[idx]
            if ind < ident or not body.startswith("- "):
                break
            payload = body[2:].strip()
            idx += 1
            if payload == "":
                if idx < len(items) and items[idx][0] > ident:
                    child, idx = parse_block(idx, items[idx][0])
                    out.append(child)
                else:
                    out.append("")
                continue
            if ":" in payload and not payload.startswith(("'", '"')):
                key, rest = payload.split(":", 1)
                row: dict[str, Any] = {}
                rest = rest.strip()
                row[key.strip()] = _parse_scalar(rest) if rest != "" else ""
                if idx < len(items) and items[idx][0] > ident and not items[idx][1].startswith("- "):
                    more, idx = parse_map(idx, items[idx][0])
                    row.update(more)
                # list values nested under this row, already consumed by parse_map if present
                out.append(row)
            else:
                out.append(_parse_scalar(payload))
        return out, idx

    doc, _ = parse_map(0, items[0][0] if items else 0)
    return doc


# ---------- account files ----------

def account_path(slug: str, root: Path | None = None) -> Path:
    return (root or users_root()) / slug / "account.yaml"


def clean_veil(raw: Any) -> str:
    """A mindset's loading-screen color: '#rrggbb' (a '#rgb' is widened), or '' for the skin's own desk color."""
    v = str(raw or "").strip().lower()
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        v = "#" + "".join(c * 2 for c in v[1:])
    return v if re.fullmatch(r"#[0-9a-f]{6}", v) else ""


def _blank_profile(pid: str, display: str = "", skin: str = "", roms: list[str] | None = None, veil: str = "") -> dict[str, Any]:
    return {
        "id": pid,
        "display": display or pid,
        "skin": skin or "",
        "veil": clean_veil(veil),
        "roms": list(roms or []),
    }


def _norm_profile(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    pid = clean_name(str(raw.get("id") or ""))
    if not pid:
        return None
    roms = raw.get("roms") if isinstance(raw.get("roms"), list) else []
    return _blank_profile(
        pid,
        clean_display(str(raw.get("display") or ""), pid),
        str(raw.get("skin") or "").strip(),
        [r for r in (clean_rom(x) for x in roms) if r],
        clean_veil(raw.get("veil")),
    )


def _norm_account(slug: str, raw: dict[str, Any]) -> dict[str, Any]:
    role = "owner" if raw.get("role") == "owner" else "guest"
    profiles: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw.get("profiles") or []:
        prof = _norm_profile(item)
        if not prof or prof["id"] in seen:
            continue
        # guests may only keep a profile that matches their account slug
        if role == "guest" and prof["id"] != slug:
            continue
        seen.add(prof["id"])
        profiles.append(prof)
    if not profiles:
        profiles = [_blank_profile(slug if role == "guest" else "host", raw.get("display") or slug)]
    last = clean_name(str(raw.get("last_profile") or ""))
    if last not in seen:
        last = profiles[0]["id"]
    pw = raw.get("password") if isinstance(raw.get("password"), dict) else {}
    return {
        "display": clean_display(str(raw.get("display") or ""), slug),
        "role": role,
        "created": int(raw["created"]) if str(raw.get("created") or "").isdigit() else int(time.time()),
        "last_profile": last,
        "password": {
            "algo": str(pw.get("algo") or "scrypt"),
            "salt": str(pw.get("salt") or ""),
            "hash": str(pw.get("hash") or ""),
            "n": int(pw["n"]) if str(pw.get("n") or "").isdigit() else 16384,
            "r": int(pw["r"]) if str(pw.get("r") or "").isdigit() else 8,
            "p": int(pw["p"]) if str(pw.get("p") or "").isdigit() else 1,
            "dklen": int(pw["dklen"]) if str(pw.get("dklen") or "").isdigit() else 64,
        },
        "profiles": profiles,
    }


def load_account(slug: str, root: Path | None = None) -> dict[str, Any] | None:
    slug = clean_name(slug)
    if not slug or not NAME_RE.match(slug):
        return None
    path = account_path(slug, root)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    try:
        raw = load_yaml(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(raw, dict) or not raw:
        return None
    return _norm_account(slug, raw)


def save_account(slug: str, acct: dict[str, Any], root: Path | None = None) -> None:
    slug = clean_name(slug)
    if not slug or not NAME_RE.match(slug):
        raise ValueError("bad account name")
    doc = _norm_account(slug, acct)
    path = account_path(slug, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = dump_yaml(doc)
    tmp = path.with_name("account.yaml.tmp")
    with _LOCK:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        tmp.replace(path)


def find_profile(acct: dict[str, Any], pid: str) -> dict[str, Any] | None:
    pid = clean_name(pid)
    for prof in acct.get("profiles") or []:
        if prof.get("id") == pid:
            return prof
    return None


def public_profiles(acct: dict[str, Any]) -> list[dict[str, str]]:
    out = []
    for prof in acct.get("profiles") or []:
        out.append({
            "id": str(prof.get("id") or ""),
            "display": str(prof.get("display") or prof.get("id") or ""),
            "skin": str(prof.get("skin") or ""),
            "veil": str(prof.get("veil") or ""),
        })
    return out


def owner_profile_ids(root: Path | None = None) -> set[str]:
    acct = load_account(OWNER_SLUG, root)
    if not acct:
        return set()
    return {str(p.get("id") or "") for p in acct.get("profiles") or [] if p.get("id")}


# ---------- sessions ----------

def issue_cookie(account: str, profile: str, secret: str, now: int | None = None) -> str:
    if not secret:
        raise ValueError("missing session secret")
    account = clean_name(account)
    profile = clean_name(profile)
    if not account or not profile:
        raise ValueError("bad session")
    iat = int(now if now is not None else time.time())
    exp = iat + MAX_AGE
    payload = f"{account}:{profile}:{iat}:{exp}"
    sig = hmac.new(secret.encode("utf-8"), ("sess:" + payload).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def parse_cookie(value: str, secret: str, now: int | None = None) -> tuple[str, str] | None:
    if not value or not secret or "." not in value:
        return None
    payload, sig = value.rsplit(".", 1)
    parts = payload.split(":")
    if len(parts) != 4:
        return None
    account, profile, iat_s, exp_s = parts
    if not NAME_RE.match(account) or not NAME_RE.match(profile):
        return None
    try:
        iat = int(iat_s)
        exp = int(exp_s)
    except ValueError:
        return None
    expect = hmac.new(secret.encode("utf-8"), ("sess:" + payload).encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    stamp = int(now if now is not None else time.time())
    if stamp > exp or iat > stamp + 60:
        return None
    return account, profile


def cookie_header(value: str, max_age: int = MAX_AGE) -> str:
    return f"{COOKIE}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax"


def clear_cookie_headers() -> list[str]:
    return [
        f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax",
        f"{OLD_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax",
    ]


def signed_headers(account: str, profile: str, role: str, secret: str) -> dict[str, str]:
    account = clean_name(account)
    profile = clean_name(profile)
    role = "owner" if role == "owner" else "guest"
    msg = f"{account}:{profile}:{role}"
    sig = hmac.new(secret.encode("utf-8"), ("xsurf:" + msg).encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "X-Surface-User": account,
        "X-Surface-Profile": profile,
        "X-Surface-Role": role,
        "X-Surface-Sig": sig,
    }


def verify_headers(headers: dict[str, str], secret: str) -> tuple[str, str, str] | None:
    if not secret:
        return None
    def g(name: str) -> str:
        for k, v in headers.items():
            if k.lower() == name.lower():
                return str(v)
        return ""
    account, profile, role, sig = g("X-Surface-User"), g("X-Surface-Profile"), g("X-Surface-Role"), g("X-Surface-Sig")
    if not sig:
        return None
    msg = f"{clean_name(account)}:{clean_name(profile)}:{'owner' if role == 'owner' else 'guest'}"
    expect = hmac.new(secret.encode("utf-8"), ("xsurf:" + msg).encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    return clean_name(account), clean_name(profile), ("owner" if role == "owner" else "guest")


def identity_from(account: str, profile: str, root: Path | None = None) -> Identity | None:
    acct = load_account(account, root)
    if not acct:
        return None
    prof = find_profile(acct, profile)
    if prof is None:
        return None
    if acct["role"] != "owner" and prof["id"] != clean_name(account):
        return None
    return Identity(
        account=clean_name(account),
        profile=prof["id"],
        role=acct["role"],
        display=str(prof.get("display") or prof["id"]),
        account_display=str(acct.get("display") or account),
    )


def identify(h: Any, secret: str, root: Path | None = None) -> Identity | None:
    if secret:
        parsed = parse_cookie(_cookies(h).get(COOKIE, ""), secret)
        if parsed:
            ident = identity_from(parsed[0], parsed[1], root)
            if ident:
                return ident
    if is_local(h):
        owner = load_account(OWNER_SLUG, root)
        if owner and owner.get("role") == "owner":
            last = str(owner.get("last_profile") or "host")
            return identity_from(OWNER_SLUG, last, root)
    return None


def rom_allowed(ident: Identity | None, rid: str, root: Path | None = None) -> bool:
    if ident is None:
        return False
    rid = clean_rom(rid)
    if not rid:
        return False
    acct = load_account(ident.account, root)
    if not acct:
        return False
    prof = find_profile(acct, ident.profile)
    if prof is None:
        return False
    roms = [clean_rom(x) for x in (prof.get("roms") or []) if str(x).strip()]
    if acct.get("role") == "owner":
        return True if not roms else rid in roms
    return rid in roms


def set_last_profile(slug: str, profile: str, root: Path | None = None) -> Identity | None:
    acct = load_account(slug, root)
    if not acct:
        return None
    prof = find_profile(acct, profile)
    if prof is None:
        return None
    if acct["role"] != "owner" and prof["id"] != slug:
        return None
    acct["last_profile"] = prof["id"]
    save_account(slug, acct, root)
    return identity_from(slug, prof["id"], root)


def set_profile_skin(slug: str, profile: str, code: str, root: Path | None = None) -> Identity | None:
    acct = load_account(slug, root)
    if not acct:
        return None
    prof = find_profile(acct, profile)
    if prof is None:
        return None
    prof["skin"] = str(code or "").strip()
    save_account(slug, acct, root)
    return identity_from(slug, profile, root)


def set_profile_veil(slug: str, profile: str, color: str, root: Path | None = None) -> Identity | None:
    """The mindset's loading-screen color shown while Surface switches to it. '' = follow the skin's desk color."""
    acct = load_account(slug, root)
    if not acct:
        return None
    prof = find_profile(acct, profile)
    if prof is None:
        return None
    prof["veil"] = clean_veil(color)
    save_account(slug, acct, root)
    return identity_from(slug, profile, root)


def set_profile_roms(slug: str, profile: str, roms: list[str], root: Path | None = None) -> Identity | None:
    acct = load_account(slug, root)
    if not acct:
        return None
    prof = find_profile(acct, profile)
    if prof is None:
        return None
    prof["roms"] = [r for r in (clean_rom(x) for x in roms) if r]
    save_account(slug, acct, root)
    return identity_from(slug, profile, root)


def add_owner_profile(name: str, root: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    """A new mindset under the owner login. Its desk file appears on first save."""
    acct = load_account(OWNER_SLUG, root)
    if not acct:
        return None, "no owner account yet"
    display = clean_display(name, "")
    pid = clean_name(name)
    if not pid or pid in RESERVED - {"guest"} or pid == OWNER_SLUG:
        return None, "that name is reserved"
    if find_profile(acct, pid) is not None:
        return None, "that mindset already exists"
    if load_account(pid, root) is not None:
        return None, "a guest already uses that name"
    if len(acct.get("profiles") or []) >= 24:
        return None, "too many mindsets"
    prof = _blank_profile(pid, display or pid)
    acct["profiles"].append(prof)
    save_account(OWNER_SLUG, acct, root)
    return prof, ""


def rename_owner_profile(pid: str, name: str, root: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    """Change a mindset's display name. The id stays put so desks, skins and sessions keep working."""
    acct = load_account(OWNER_SLUG, root)
    if not acct:
        return None, "no owner account yet"
    prof = find_profile(acct, pid)
    if prof is None:
        return None, "no such mindset"
    display = clean_display(name, "")
    if not display:
        return None, "give it a name"
    want = display.casefold()
    for other in acct.get("profiles") or []:
        if other.get("id") == prof["id"]:
            continue
        if str(other.get("display") or other.get("id") or "").casefold() == want:
            return None, "that name is already used"
    if prof.get("display") == display:
        return prof, ""
    prof["display"] = display
    save_account(OWNER_SLUG, acct, root)
    return find_profile(load_account(OWNER_SLUG, root) or {}, prof["id"]), ""

def list_guests(root: Path | None = None) -> list[dict[str, Any]]:
    out = []
    base = root or users_root()
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        if not d.is_dir() or d.name == OWNER_SLUG or not (d / "account.yaml").is_file():
            continue
        acct = load_account(d.name, root)
        if not acct or acct.get("role") != "guest":
            continue
        prof = acct["profiles"][0]
        out.append({"name": d.name, "display": acct.get("display") or d.name, "roms": list(prof.get("roms") or [])})
    return out


def create_owner(password: str, root: Path | None = None, profiles: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if load_account(OWNER_SLUG, root):
        return load_account(OWNER_SLUG, root)  # type: ignore[return-value]
    rows = []
    for item in profiles or DEFAULT_OWNER_PROFILES:
        prof = _norm_profile(item)
        if prof:
            rows.append(prof)
    if not rows:
        rows = [_blank_profile("host", "Studio")]
    acct = {
        "display": OWNER_DISPLAY,
        "role": "owner",
        "created": int(time.time()),
        "last_profile": rows[0]["id"],
        "password": hash_password(password),
        "profiles": rows,
    }
    save_account(OWNER_SLUG, acct, root)
    return load_account(OWNER_SLUG, root)  # type: ignore[return-value]


def create_guest(name: str, password: str, roms: list[str] | None = None, root: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    display = clean_display(name, "")
    slug = clean_name(name)
    if not slug or slug in RESERVED or slug == OWNER_SLUG:
        return None, "that name is reserved"
    if slug in owner_profile_ids(root):
        return None, "that name is already a desk"
    if load_account(slug, root):
        return None, "that name is already used"
    if not password or len(password) > 1024:
        return None, "password required"
    cleaned = [r for r in (clean_rom(x) for x in (roms or [])) if r]
    acct = {
        "display": display or slug,
        "role": "guest",
        "created": int(time.time()),
        "last_profile": slug,
        "password": hash_password(password),
        "profiles": [_blank_profile(slug, display or slug, "", cleaned)],
    }
    save_account(slug, acct, root)
    return load_account(slug, root), ""


def delete_account(slug: str, root: Path | None = None) -> bool:
    slug = clean_name(slug)
    if not slug or slug == OWNER_SLUG or slug in RESERVED:
        return False
    path = account_path(slug, root)
    folder = path.parent
    if not path.is_file():
        return False
    try:
        path.unlink()
        tmp = folder / "account.yaml.tmp"
        if tmp.is_file():
            tmp.unlink()
        # remove empty profile leftovers we created; do not chase other folders
        for child in list(folder.rglob("*")):
            if child.is_file() and child.name.startswith("account.yaml"):
                child.unlink()
        # if the folder now only has empty dirs (or is empty), remove it
        for sub in sorted(folder.rglob("*"), reverse=True):
            if sub.is_dir():
                try:
                    sub.rmdir()
                except OSError:
                    pass
        try:
            folder.rmdir()
        except OSError:
            pass
        return True
    except OSError:
        return False


# ---------- lan.local (KEY=value) ----------

def read_lan(path: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    except OSError:
        pass
    return vals


def write_lan_keys(path: Path, updates: dict[str, str]) -> None:
    """Update KEY=value lines without rewriting unrelated keys. Never log updates."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        lines = []
    found: set[str] = set()
    out: list[str] = []
    for line in lines:
        raw = line.strip()
        if raw and not raw.startswith("#") and "=" in raw:
            k = raw.split("=", 1)[0].strip()
            if k in updates:
                out.append(f"{k}={updates[k]}")
                found.add(k)
                continue
        out.append(line)
    for k, v in updates.items():
        if k not in found:
            out.append(f"{k}={v}")
    text = "\n".join(out) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def accounts_wanted(vals: dict[str, str]) -> bool | None:
    """True/False if SURFACE_ACCOUNTS is set, else None (undecided)."""
    raw = vals.get("SURFACE_ACCOUNTS", "").strip().lower()
    if raw in ("off", "0", "no", "false"):
        return False
    if raw in ("on", "1", "yes", "true"):
        return True
    return None


def bootstrap(lan_path: Path, passphrase: str, root: Path | None = None) -> tuple[bool, str]:
    """Create the owner record and session secret once.

    Returns (enabled, session_secret). On any problem, enabled is False so the
    old passphrase gate remains the fallback. Never logs secrets.
    """
    root = root or users_root()
    try:
        vals = read_lan(lan_path)
        wanted = accounts_wanted(vals)
        if wanted is False:
            return False, ""
        owner = load_account(OWNER_SLUG, root)
        secret = vals.get("SURFACE_SESS_SECRET", "").strip()
        if owner is None:
            if not passphrase:
                return False, ""
            create_owner(passphrase, root)
            owner = load_account(OWNER_SLUG, root)
            if owner is None:
                return False, ""
        if not secret:
            secret = secrets.token_hex(32)
            write_lan_keys(lan_path, {"SURFACE_SESS_SECRET": secret, "SURFACE_ACCOUNTS": "on"})
        elif wanted is not True:
            write_lan_keys(lan_path, {"SURFACE_ACCOUNTS": "on"})
        if not secret or load_account(OWNER_SLUG, root) is None:
            return False, ""
        return True, secret
    except (OSError, ValueError, TypeError):
        return False, ""


# ---------- HTTP gate ----------

def _safe_next(raw: str) -> str:
    nxt = str(raw or "/")
    return nxt if nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt else "/"


def _form(title: str, nxt: str, err: str = "", user: str = "") -> bytes:
    t = html.escape(title)
    e = f'<p class="err" role="alert">{html.escape(err)}</p>' if err else ""
    page = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t} · come in</title>
<style>
:root {{ --bg:#0d1117; --card:#161b22; --line:#30363d; --ink:#e6edf3; --dim:#8b949e; --acc:#4b8bf5; --bad:#f07070;
  --font:"Segoe UI",system-ui,sans-serif; }}
body {{ margin:0; min-height:100vh; display:grid; place-items:center; background:var(--bg); color:var(--ink); font-family:var(--font); }}
form {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:24px; width:min(320px,86vw); display:grid; gap:12px; }}
h1 {{ margin:0; font-size:18px; }} p {{ margin:0; color:var(--dim); font-size:13px; }}
input {{ padding:10px; border-radius:8px; border:1px solid var(--line); background:var(--bg); color:var(--ink); font:inherit; }}
button {{ padding:10px; border:0; border-radius:8px; background:var(--acc); color:#fff; font:inherit; cursor:pointer; }}
.err {{ color:var(--bad); }}
label {{ display:grid; gap:4px; font-size:13px; color:var(--dim); }}
</style></head><body>
<form method="post" action="{LOGIN}">
<h1>{t}</h1><p>This desk is shared on the home network. Sign in with your own name and password.</p>{e}
<label>Account name<input name="user" value="{html.escape(user, quote=True)}" placeholder="your account name" autocomplete="username" maxlength="24" required></label>
<label>Password<input name="pass" type="password" placeholder="password" autocomplete="current-password" autofocus required></label>
<input type="hidden" name="next" value="{html.escape(nxt, quote=True)}">
<button type="submit">Come in</button>
</form></body></html>"""
    return page.encode("utf-8")


def _send(h: Any, code: int, body: bytes, ctype: str, headers: list[tuple[str, str]] | None = None) -> None:
    h.close_connection = True
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Cache-Control", "no-store")
    for k, v in headers or []:
        h.send_header(k, v)
    h.end_headers()
    if getattr(h, "command", "") != "HEAD":
        h.wfile.write(body)


def _login_ok(h: Any, ident: Identity, secret: str, nxt: str) -> None:
    val = issue_cookie(ident.account, ident.profile, secret)
    headers = [
        ("Location", nxt),
        ("Set-Cookie", cookie_header(val)),
        ("Set-Cookie", f"{OLD_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"),
    ]
    _send(h, 303, b"", "text/plain", headers)


def _do_login(h: Any, secret: str, title: str, root: Path | None) -> None:
    try:
        n = min(int(h.headers.get("Content-Length") or 0), 8192)
    except ValueError:
        n = 0
    form = parse_qs(h.rfile.read(n).decode("utf-8", "replace")) if n > 0 else {}
    given = (form.get("pass") or [""])[0]
    user = clean_name((form.get("user") or form.get("name") or [""])[0])
    if user in OWNER_ALIASES and load_account(user, root) is None:
        user = OWNER_SLUG
    nxt = _safe_next((form.get("next") or ["/"])[0])
    acct = load_account(user, root) if user else None
    if acct and secret and verify_password(acct, given):
        last = str(acct.get("last_profile") or user)
        ident = identity_from(user, last, root)
        if ident:
            _login_ok(h, ident, secret, nxt)
            return
    time.sleep(1.0)
    typed = (form.get("user") or form.get("name") or [""])[0].strip()[:24]
    _send(h, 401, _form(title, nxt, "That account name or password didn't match. Try again.", typed), "text/html; charset=utf-8")


def _do_logout(h: Any) -> None:
    headers = [("Location", "/")]
    for c in clear_cookie_headers():
        headers.append(("Set-Cookie", c))
    _send(h, 303, b"", "text/plain", headers)


def gate(h: Any, secret: str, title: str = "ROM Surface", root: Path | None = None) -> bool:
    """Call after parse_request. True = let the request through."""
    path = urlparse(h.path).path
    if path == LOGIN:
        if h.command == "POST":
            _do_login(h, secret, title, root)
            return False
        ident = identify(h, secret, root)
        if ident is not None and not is_local(h):
            # already signed in from the LAN: go through to the desk
            pass
        _send(h, 200, _form(title, _safe_next((parse_qs(urlparse(h.path).query).get("next") or ["/"])[0])),
              "text/html; charset=utf-8")
        return False
    if path in LOGOUT_PATHS:
        _do_logout(h)
        return False
    if identify(h, secret, root) is not None:
        return True
    if h.command in ("GET", "HEAD") and not path.startswith("/api/"):
        _send(h, 200, _form(title, _safe_next(h.path)), "text/html; charset=utf-8")
    else:
        _send(h, 401, b'{"ok":false,"error":"sign in needed"}', "application/json; charset=utf-8",
              [("Location", LOGIN + "?next=" + quote(path))])
    return False
