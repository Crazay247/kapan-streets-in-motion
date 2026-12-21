"""Private thesis-archive admin panel - hardened, single-user, fail-closed.

This is the one private surface of the site: a login-protected file manager
for thesis documents, raw data and outputs that must never be public. It is
deliberately boring on the outside and strict on the inside.

Security model (every choice is a line item because this protects real
private documents):

* **Fail closed.** Nothing exists unless ``THESIS_ADMIN_PASSWORD_HASH`` is set
  and a storage backend is configured (R2 credentials or a writable
  ``THESIS_ARCHIVE_DIR``): without them ``/admin`` answers 404. There is no
  default password, ever.
* **Password storage.** Only a PBKDF2-HMAC-SHA256 hash lives in the
  environment (``pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>``). Generate
  it with ``python website/admin.py``. Comparison is constant-time, and a
  wrong username still pays one hash so the timing does not reveal which part
  was wrong.
* **Sessions.** Random 32-byte ids held server-side (in memory) - the cookie
  carries only the id, so logout and expiry are real revocations, not just
  cookie deletion. Cookie: HttpOnly, SameSite=Strict, Secure on HTTPS,
  Path=/admin, 30 min idle / 8 h absolute.
* **Login throttling.** After 5 failures the (IP, username) pair is locked
  for 60 s, doubling per further failure up to 15 min; the lockout applies
  even to a correct password.
* **CSRF.** SameSite=Strict plus, on every mutating call, a required
  ``X-Thesis-Admin: 1`` header (cross-site forms cannot set headers) and an
  Origin check when the browser sends one.
* **Path safety.** Storage keys are server-generated (``<prefix>/files/
  <sha256>/<safe-name>``) and the storage layer refuses anything that could
  escape its root; the browser never receives a key at all.
* **Uploads.** The library API streams the body into a spooled temp file with
  a hard size cap before anything is stored, so an interrupted or oversized
  upload leaves neither an object nor a manifest entry. Inline display is
  allowed only for verified PDF magic bytes and raster images; anything else
  (HTML, SVG, ...) is forced to download as ``application/octet-stream`` so an
  uploaded file can never run as a page.
* **Headers.** Every admin response carries a strict CSP (no inline script),
  ``frame-ancestors 'none'``, ``nosniff`` and no referrer.
* **Audit trail.** Logins, failures and every library mutation append a line
  to ``<archive>_audit.log`` beside a local archive (never inside it) and to
  the library manifest's audit tail.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

try:
    from .library.storage import local_root, storage_configured
except ImportError:  # pragma: no cover - script / importlib spec mode
    from library.storage import local_root, storage_configured  # type: ignore[no-redef]

# ---------------------------------------------------------------------------
# Configuration (read per call so tests and deploys can set env freely)
# ---------------------------------------------------------------------------
COOKIE_NAME = "thesis_admin"
SESSION_IDLE_MIN = 30.0
SESSION_MAX_HOURS = 8.0
MAX_UPLOAD_MB_DEFAULT = 200.0
LOCKOUT_START_S = 60.0
LOCKOUT_MAX_S = 15 * 60.0
LOCKOUT_AFTER = 5

_ITERATIONS_MIN = 200_000


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def admin_user() -> str:
    return _env("THESIS_ADMIN_USER") or "admin"


def password_hash() -> str:
    return _env("THESIS_ADMIN_PASSWORD_HASH")


def archive_root() -> Path | None:
    return local_root()


def enabled() -> bool:
    return bool(password_hash()) and storage_configured()


def max_upload_bytes() -> int:
    try:
        mb = float(_env("THESIS_ADMIN_MAX_UPLOAD_MB") or MAX_UPLOAD_MB_DEFAULT)
    except ValueError:
        mb = MAX_UPLOAD_MB_DEFAULT
    return int(mb * 1024 * 1024)


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------
def hash_password(password: str, iterations: int = 600_000) -> str:
    """Return ``pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>``."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against the stored hash string."""
    try:
        scheme, iterations, salt_hex, hash_hex = stored.split("$")
        iterations = max(_ITERATIONS_MIN, int(iterations))
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        # A malformed hash must still cost a hash, and must always fail.
        hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), b"malformed", _ITERATIONS_MIN)
        return False
    if scheme != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(digest, expected)


# ---------------------------------------------------------------------------
# Sessions and lockout (in-memory; a restart logs everyone out)
# ---------------------------------------------------------------------------
_SESSIONS: dict[str, dict[str, float | str]] = {}
_FAILURES: dict[tuple[str, str], dict[str, float]] = {}


def _now() -> float:
    return time.time()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _purge_sessions() -> None:
    now = _now()
    for sid in [s for s, v in _SESSIONS.items() if float(v["expires"]) <= now]:
        _SESSIONS.pop(sid, None)


def create_session(user: str) -> str:
    _purge_sessions()
    sid = secrets.token_urlsafe(32)
    now = _now()
    _SESSIONS[sid] = {"user": user, "created": now,
                     "expires": now + min(SESSION_IDLE_MIN * 60,
                                          SESSION_MAX_HOURS * 3600)}
    return sid


def session_user(request: Request, touch: bool = True) -> str | None:
    sid = request.cookies.get(COOKIE_NAME)
    if not sid:
        return None
    record = _SESSIONS.get(sid)
    if record is None:
        return None
    now = _now()
    if float(record["expires"]) <= now:
        _SESSIONS.pop(sid, None)
        return None
    if touch:
        # Sliding idle window, capped by the absolute lifetime.
        idle = SESSION_IDLE_MIN * 60
        absolute = float(record["created"]) + SESSION_MAX_HOURS * 3600
        record["expires"] = min(now + idle, absolute)
    return str(record["user"])


def revoke_session(request: Request) -> None:
    sid = request.cookies.get(COOKIE_NAME)
    if sid:
        _SESSIONS.pop(sid, None)


def lockout_remaining(ip: str, user: str) -> float:
    key = (ip, user.lower())
    record = _FAILURES.get(key)
    if not record:
        return 0.0
    return max(0.0, float(record.get("locked_until", 0.0)) - _now())


def record_failure(ip: str, user: str) -> None:
    key = (ip, user.lower())
    now = _now()
    record = _FAILURES.setdefault(key, {"count": 0.0, "locked_until": 0.0, "last": 0.0})
    record["count"] += 1
    record["last"] = now
    if record["count"] >= LOCKOUT_AFTER:
        over = record["count"] - LOCKOUT_AFTER
        delay = min(LOCKOUT_MAX_S, LOCKOUT_START_S * (2 ** over))
        record["locked_until"] = now + delay
    # Keep the table small: only records that are neither locked nor recent.
    for k in [k for k, v in _FAILURES.items()
              if float(v.get("locked_until", 0)) < now
              and now - float(v.get("last", 0)) > 3600]:
        _FAILURES.pop(k, None)


def clear_failures(ip: str, user: str) -> None:
    _FAILURES.pop((ip, user.lower()), None)


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------
def audit(action: str, request: Request, detail: str = "", ok: bool = True) -> None:
    root = archive_root()
    if root is not None:
        line = json.dumps({
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action, "ok": ok, "ip": _client_ip(request),
            "detail": detail,
        }, ensure_ascii=False)
        try:
            with open(root.parent / (root.name + "_audit.log"), "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass  # an unwritable log must never break the request
    # Mirror the line into the library manifest's audit tail (best effort:
    # an audit entry is a log line, never a reason to fail a request).
    try:
        try:
            from .library.service import get_library
        except ImportError:
            from library.service import get_library  # type: ignore[no-redef]
        library = get_library()
        if library is not None:
            library.audit(action, detail=detail, ok=ok, ip=_client_ip(request))
    except Exception:  # noqa: BLE001 - never recurse into audit() or break the call
        pass


# ---------------------------------------------------------------------------
# File names (display only - storage keys are server-generated)
# ---------------------------------------------------------------------------
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


def safe_filename(name: str) -> str:
    name = Path((name or "").replace("\\", "/")).name
    name = name.replace("\x00", "")
    name = _SAFE_NAME.sub("_", name).strip(" .")
    if not name or name in (".", ".."):
        name = "upload.bin"
    return name[:180]


# ---------------------------------------------------------------------------
# Request guards
# ---------------------------------------------------------------------------
def require_session(request: Request) -> str:
    if not enabled():
        raise HTTPException(status_code=404)
    user = session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not signed in.")
    return user


def require_csrf(request: Request,
                 x_thesis_admin: str | None = Header(default=None)) -> None:
    if x_thesis_admin != "1":
        raise HTTPException(status_code=403, detail="Missing CSRF header.")
    origin = request.headers.get("origin")
    if origin and origin not in ("null",):
        host = request.headers.get("host", "")
        if not origin.split("://", 1)[-1].rstrip("/") == host:
            raise HTTPException(status_code=403, detail="Cross-origin request refused.")


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------
router = APIRouter()

_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
        "font-src 'self'; img-src 'self' data:; connect-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'")


def _security_headers(response: Any) -> Any:
    response.headers["Content-Security-Policy"] = _CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def _json(payload: dict, status: int = 200, request: Request | None = None) -> JSONResponse:
    response = JSONResponse(payload, status_code=status)
    if request is not None and request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return _security_headers(response)


# Public names for the library API (website/library/api.py), which builds its
# responses with the same headers and JSON envelope.
security_headers = _security_headers
json_response = _json


def _set_cookie(response: Any, request: Request, sid: str | None) -> None:
    secure = (request.headers.get("x-forwarded-proto") or request.url.scheme) == "https"
    if sid is None:
        response.delete_cookie(COOKIE_NAME, path="/admin")
        return
    response.set_cookie(
        COOKIE_NAME, sid, max_age=int(SESSION_IDLE_MIN * 60), path="/admin",
        httponly=True, samesite="strict", secure=secure,
    )


@router.get("/admin")
def admin_page() -> HTMLResponse:
    if not enabled():
        raise HTTPException(status_code=404)
    page = Path(__file__).resolve().parent / "static" / "admin.html"
    return _security_headers(HTMLResponse(page.read_text(encoding="utf-8")))


@router.get("/admin/app.js")
def admin_js() -> Any:
    if not enabled():
        raise HTTPException(status_code=404)
    path = Path(__file__).resolve().parent / "static" / "admin.js"
    return _security_headers(FileResponse(path, media_type="text/javascript"))


@router.get("/admin/app.css")
def admin_css() -> Any:
    if not enabled():
        raise HTTPException(status_code=404)
    path = Path(__file__).resolve().parent / "static" / "admin.css"
    return _security_headers(FileResponse(path, media_type="text/css"))


# Self-hosted fonts (the CSP allows only same-origin assets, never Google Fonts).
# An explicit allowlist keeps this route immune to path traversal.
_ADMIN_FONTS = {
    "inter-latin-var.woff2",
    "poppins-latin-600.woff2",
    "poppins-latin-700.woff2",
    "poppins-latin-800.woff2",
}


@router.get("/admin/fonts/{name}")
def admin_font(name: str) -> Any:
    if not enabled() or name not in _ADMIN_FONTS:
        raise HTTPException(status_code=404)
    path = Path(__file__).resolve().parent / "static" / "fonts" / name
    return _security_headers(FileResponse(path, media_type="font/woff2"))


@router.post("/admin/api/login")
async def login(request: Request) -> Any:
    if not enabled():
        raise HTTPException(status_code=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    username = str(body.get("username") or "")
    password = str(body.get("password") or "")
    ip = _client_ip(request)
    wait = lockout_remaining(ip, username)
    if wait > 0:
        audit("login_locked", request, username, ok=False)
        return _json({"detail": f"Too many attempts. Try again in {int(wait) + 1} s."},
                     status=429, request=request)
    stored = password_hash()
    user_ok = hmac.compare_digest(username.encode(), admin_user().encode())
    pass_ok = verify_password(password, stored)
    # Pay the hash even for a wrong username (timing), then fail uniformly.
    if not (user_ok and pass_ok):
        record_failure(ip, username)
        audit("login_failed", request, username, ok=False)
        wait = lockout_remaining(ip, username)
        return _json({"detail": "Wrong username or password.",
                      "retry_after_s": int(wait) if wait else 0},
                     status=401, request=request)
    clear_failures(ip, username)
    sid = create_session(username)
    response = _json({"ok": True, "user": username}, request=request)
    _set_cookie(response, request, sid)
    audit("login", request, username)
    return response


@router.post("/admin/api/logout")
def logout(request: Request, _csrf: None = Depends(require_csrf)) -> Any:
    if not enabled():
        raise HTTPException(status_code=404)
    revoke_session(request)
    response = _json({"ok": True}, request=request)
    _set_cookie(response, request, None)
    audit("logout", request)
    return response


@router.get("/admin/api/session")
def session_state(request: Request) -> Any:
    if not enabled():
        raise HTTPException(status_code=404)
    user = session_user(request)
    return _json({"authenticated": user is not None, "user": user}, request=request)


def reset_state_for_tests() -> None:
    """Clear sessions and lockouts (tests only)."""
    _SESSIONS.clear()
    _FAILURES.clear()


if __name__ == "__main__":  # pragma: no cover - operator helper
    import getpass
    pw = getpass.getpass("New admin password: ")
    again = getpass.getpass("Repeat: ")
    if not pw or pw != again:
        raise SystemExit("Passwords empty or different - nothing written.")
    print("\nSet these on the server (never commit them):\n")
    print(f"THESIS_ADMIN_USER={input('Username [admin]: ') or 'admin'}")
    print(f"THESIS_ADMIN_PASSWORD_HASH={hash_password(pw)}")
    print("THESIS_ARCHIVE_DIR=/var/data/thesis-archive")
