"""Authentication and request security.

Sessions
--------
* The browser gets three cookies at login:
    dsp_access   httpOnly, 15-minute JWT access token (sent on every request)
    dsp_refresh  httpOnly, 7-day random refresh token, only sent to /auth/refresh
    dsp_csrf     readable by the page; copied into the X-CSRF-Token header
  JavaScript never sees the access or refresh token, so an XSS bug can't steal them.
* Refresh tokens rotate on every use and are stored only as SHA-256 hashes. All
  tokens from one login share a family; reusing an old one (a sign it was stolen)
  revokes the whole family.
* Every access token carries the user's token_version. Changing the password or
  "sign out everywhere" bumps it, which ends every existing session at once.
* API clients (scripts, tests, Swagger) can still send "Authorization: Bearer <token>".
  Bearer requests need no CSRF token because browsers never attach them on their own.

CSRF
----
Cookie-authenticated requests that change data (POST, PUT, PATCH, DELETE) must send
X-CSRF-Token equal to the dsp_csrf cookie (double-submit). SameSite cookies are a
second layer.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.database import query

load_dotenv()
logger = logging.getLogger("dalal_street.security")

# ---------------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------------

APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
IS_PRODUCTION = APP_ENV == "production"


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes")


SECRET_KEY = os.getenv("SECRET_KEY", "")
if IS_PRODUCTION and len(SECRET_KEY) < 32:
    raise RuntimeError(
        "SECRET_KEY must be set to at least 32 random characters when APP_ENV=production. "
        'Generate one with: python -c "import secrets; print(secrets.token_hex(32))"'
    )
if not SECRET_KEY:
    SECRET_KEY = secrets.token_hex(32)
    logger.warning("SECRET_KEY is not set: using a temporary key, so sessions end on every restart.")

ALGORITHM = "HS256"
ISSUER = "dalal-street-pro"
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
REFRESH_TOKEN_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))

COOKIE_SECURE = _env_bool("COOKIE_SECURE", IS_PRODUCTION)
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "lax").strip().lower()
COOKIE_DOMAIN = os.getenv("COOKIE_DOMAIN") or None
if COOKIE_SAMESITE == "none" and not COOKIE_SECURE:
    raise RuntimeError("COOKIE_SAMESITE=none needs COOKIE_SECURE=true (browsers reject it otherwise).")

# The refresh cookie is only sent to the refresh/logout endpoints. If the site reaches
# the API through a proxy prefix (for example Vercel rewriting /api/* to the API),
# set REFRESH_COOKIE_PATH=/api/auth so the browser still sends it.
REFRESH_COOKIE_PATH = os.getenv("REFRESH_COOKIE_PATH", "/auth")

ACCESS_COOKIE = "dsp_access"
REFRESH_COOKIE = "dsp_refresh"
CSRF_COOKIE = "dsp_csrf"
CSRF_HEADER = "X-CSRF-Token"

MAX_FAILED_LOGINS = int(os.getenv("MAX_FAILED_LOGINS", "5"))
LOCKOUT_MINUTES = int(os.getenv("LOCKOUT_MINUTES", "15"))
TRUST_PROXY = _env_bool("TRUST_PROXY", False)

# ---------------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------------

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)
# Checked when a username doesn't exist, so a wrong username takes as long as a wrong password.
_DUMMY_HASH = pwd_context.hash(secrets.token_urlsafe(16))

PASSWORD_MIN = 10
PASSWORD_MAX_BYTES = 72  # bcrypt ignores everything after 72 bytes

COMMON_PASSWORDS = {
    "password", "password1", "password123", "passw0rd", "123456", "12345678", "123456789", "1234567890",
    "qwerty", "qwerty123", "qwertyuiop", "abc123", "111111", "000000", "iloveyou", "admin", "admin123",
    "welcome", "welcome1", "letmein", "monkey", "dragon", "football", "cricket", "india123", "india@123",
    "pass@123", "password@123", "admin@123", "test@123", "test1234", "changeme", "sunshine", "princess",
    "trustno1", "superman", "baseball", "master", "shadow", "hello123", "zaq12wsx", "1q2w3e4r", "asdfghjkl",
    "stockmarket", "dalalstreet", "sensex", "nifty50", "zerodha", "portfolio",
}


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    try:
        return pwd_context.verify(password, hashed or _DUMMY_HASH)
    except (ValueError, TypeError):
        return False


def password_problems(password: str, username: str = "", email: str = "") -> list[str]:
    """Reasons a new password is not allowed. Empty list means it's fine."""
    problems = []
    if len(password) < PASSWORD_MIN:
        problems.append(f"Use at least {PASSWORD_MIN} characters.")
    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        problems.append("Use at most 72 bytes (about 64 characters).")
    classes = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if classes < 3:
        problems.append("Mix at least three of: lowercase, uppercase, numbers, symbols.")
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS or re.sub(r"[\d\W_]+$", "", lowered) in COMMON_PASSWORDS:
        problems.append("This password is too common.")
    for part in (username, email.split("@")[0] if email else ""):
        if part and len(part) >= 3 and part.lower() in lowered:
            problems.append("Don't include your username or email in the password.")
            break
    if re.search(r"(.)\1{3,}", password):
        problems.append("Avoid repeating the same character 4 or more times.")
    return problems


# ---------------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(user_id: int, token_version: int = 0, minutes: int | None = None) -> str:
    now = _now()
    payload = {
        "sub": str(user_id),
        "ver": int(token_version or 0),
        "typ": "access",
        "iss": ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes or ACCESS_TOKEN_MINUTES)).timestamp()),
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def create_token(data: dict) -> str:
    """Backwards-compatible helper: data = {"sub": user_id}."""
    uid = int(data["sub"])
    rows = query("SELECT token_version FROM users WHERE user_id=%s", (uid,), fetch=True)
    return create_access_token(uid, rows[0]["token_version"] if rows else 0)


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], issuer=ISSUER)
    except JWTError:
        raise HTTPException(status_code=401, detail="Session expired or invalid. Please sign in again.")
    if payload.get("typ") != "access" or not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Session expired or invalid. Please sign in again.")
    return payload


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_refresh_token(user_id: int, request: Request | None, family_id: str | None = None) -> str:
    raw = secrets.token_urlsafe(48)
    query(
        # Expiry uses the database clock, the same clock it is checked against.
        "INSERT INTO refresh_tokens (user_id, family_id, token_hash, expires_at, user_agent, ip_address) "
        "VALUES (%s,%s,%s,app_now() + make_interval(days => %s),%s,%s)",
        (
            user_id,
            family_id or secrets.token_hex(16),
            _hash_token(raw),
            REFRESH_TOKEN_DAYS,
            (request.headers.get("user-agent", "")[:255] if request else None),
            (client_ip(request) if request else None),
        ),
    )
    return raw


def rotate_refresh_token(raw: str, request: Request) -> tuple[dict, str]:
    """Swap a refresh token for a new one. Returns (user row, new raw token)."""
    rows = query("SELECT *, (expires_at < app_now()) AS expired FROM refresh_tokens WHERE token_hash=%s",
                 (_hash_token(raw),), fetch=True)
    if not rows:
        raise HTTPException(401, "Session expired. Please sign in again.")
    t = rows[0]
    if t["revoked_at"] or t["used_at"]:
        # Someone is replaying an old token: end every session from that login.
        query("UPDATE refresh_tokens SET revoked_at=app_now() WHERE family_id=%s AND revoked_at IS NULL", (t["family_id"],))
        audit("REFRESH_REUSE", request, user_id=t["user_id"])
        raise HTTPException(401, "Session expired. Please sign in again.")
    if t["expired"]:
        raise HTTPException(401, "Session expired. Please sign in again.")
    # Mark used only if nobody else used it in the meantime (two tabs refreshing at once).
    if not query("UPDATE refresh_tokens SET used_at=app_now() WHERE token_id=%s AND used_at IS NULL", (t["token_id"],)):
        raise HTTPException(401, "Session expired. Please sign in again.")
    users = query("SELECT * FROM users WHERE user_id=%s", (t["user_id"],), fetch=True)
    if not users:
        raise HTTPException(401, "Session expired. Please sign in again.")
    return users[0], issue_refresh_token(t["user_id"], request, t["family_id"])


def revoke_refresh_family(raw: str | None) -> None:
    if not raw:
        return
    rows = query("SELECT family_id FROM refresh_tokens WHERE token_hash=%s", (_hash_token(raw),), fetch=True)
    if rows:
        query("UPDATE refresh_tokens SET revoked_at=app_now() WHERE family_id=%s AND revoked_at IS NULL", (rows[0]["family_id"],))


def revoke_all_sessions(user_id: int) -> None:
    query("UPDATE users SET token_version = token_version + 1 WHERE user_id=%s", (user_id,))
    query("UPDATE refresh_tokens SET revoked_at=app_now() WHERE user_id=%s AND revoked_at IS NULL", (user_id,))


# ---------------------------------------------------------------------------------
# Cookies
# ---------------------------------------------------------------------------------

def _cookie(response: Response, name: str, value: str, max_age: int, httponly: bool, path: str = "/") -> None:
    response.set_cookie(
        name, value, max_age=max_age, httponly=httponly, secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE, domain=COOKIE_DOMAIN, path=path,
    )


def start_session(response: Response, user: dict, request: Request, refresh_raw: str | None = None) -> dict:
    """Set the three session cookies. Returns the access token and CSRF token."""
    access = create_access_token(user["user_id"], user.get("token_version", 0))
    refresh_raw = refresh_raw or issue_refresh_token(user["user_id"], request)
    csrf = secrets.token_urlsafe(32)
    _cookie(response, ACCESS_COOKIE, access, ACCESS_TOKEN_MINUTES * 60, httponly=True)
    _cookie(response, REFRESH_COOKIE, refresh_raw, REFRESH_TOKEN_DAYS * 86400, httponly=True, path=REFRESH_COOKIE_PATH)
    _cookie(response, CSRF_COOKIE, csrf, REFRESH_TOKEN_DAYS * 86400, httponly=False)
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": access, "csrf_token": csrf, "expires_in": ACCESS_TOKEN_MINUTES * 60}


def end_session(response: Response) -> None:
    for name, path in ((ACCESS_COOKIE, "/"), (REFRESH_COOKIE, REFRESH_COOKIE_PATH), (CSRF_COOKIE, "/")):
        response.delete_cookie(name, path=path, domain=COOKIE_DOMAIN, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE)


# ---------------------------------------------------------------------------------
# Current user
# ---------------------------------------------------------------------------------

# auto_error=False: a missing header is fine when the cookie is there. Keeps Swagger's Authorize button.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

PUBLIC_USER_FIELDS = ("user_id", "username", "email", "phone", "balance", "risk_profile", "created_at",
                      "last_login_at", "token_version")


def public_user(user: dict) -> dict:
    return {k: user[k] for k in PUBLIC_USER_FIELDS if k in user}


def _token_from(request: Request, bearer: str | None) -> str | None:
    return bearer or request.cookies.get(ACCESS_COOKIE)


def get_current_user(request: Request, bearer: str | None = Depends(oauth2_scheme)) -> dict:
    token = _token_from(request, bearer)
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in.")
    payload = decode_access_token(token)
    rows = query("SELECT * FROM users WHERE user_id=%s", (payload["sub"],), fetch=True)
    if not rows or int(rows[0].get("token_version") or 0) != int(payload.get("ver", 0)):
        raise HTTPException(status_code=401, detail="Session expired or invalid. Please sign in again.")
    user = rows[0]
    user.pop("password_hash", None)  # never let it reach a response by accident
    return user


def get_optional_user(request: Request, bearer: str | None = Depends(oauth2_scheme)) -> dict | None:
    if not _token_from(request, bearer):
        return None
    try:
        return get_current_user(request, bearer)
    except HTTPException:
        return None


def csrf_ok(request: Request) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get(CSRF_HEADER, "")
    return bool(cookie) and hmac.compare_digest(cookie, header)


# ---------------------------------------------------------------------------------
# Client IP, rate limits, audit log
# ---------------------------------------------------------------------------------

def client_ip(request: Request) -> str:
    if TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:45]
    return (request.client.host if request.client else "unknown")[:45]


class RateLimiter:
    """Sliding-window limits kept in memory.

    Fine for one server process. With several processes or servers, move the
    counts to Redis so every instance shares them.
    """

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int) -> int:
        """Record a hit. Returns 0 if allowed, else seconds until the next hit is allowed."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(q[0] + window_seconds - now) + 1)
            q.append(now)
            return 0

    def reset(self, prefix: str = "") -> None:
        with self._lock:
            for k in [k for k in self._hits if k.startswith(prefix)]:
                del self._hits[k]


limiter = RateLimiter()


def rate_limit(request: Request, bucket: str, limit: int, window_seconds: int, key: str | None = None) -> None:
    wait = limiter.hit(f"{bucket}:{key or client_ip(request)}", limit, window_seconds)
    if wait:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )


def limit(bucket: str, max_hits: int, window_seconds: int):
    """Route dependency: Depends(limit("ai", 10, 60))."""

    def dependency(request: Request):
        rate_limit(request, bucket, max_hits, window_seconds)

    return dependency


def audit(event: str, request: Request | None, user_id: int | None = None, username: str | None = None) -> None:
    try:
        query(
            "INSERT INTO auth_events (user_id, username, event, ip_address, user_agent) VALUES (%s,%s,%s,%s,%s)",
            (
                user_id,
                (username or "")[:50] or None,
                event,
                client_ip(request) if request else None,
                request.headers.get("user-agent", "")[:255] if request else None,
            ),
        )
    except RuntimeError:
        logger.exception("Could not write auth event %s", event)
