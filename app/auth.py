"""Sign-up, sign-in, sessions and account security.

Endpoints
---------
POST /auth/register         create an account and sign in
POST /auth/login            sign in (form fields username, password)
POST /auth/refresh          swap the refresh cookie for a fresh session
POST /auth/logout           end this session
POST /auth/logout-all       end every session on every device
POST /auth/change-password  change password; ends all other sessions
GET  /auth/me               the signed-in user
GET  /auth/guest/profiles   demo accounts the login page can offer
POST /auth/guest            one-click demo sign-in
GET  /auth/password-rules   the rules, so the page can show them
"""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, field_validator

from app.authz import is_admin, is_demo
from app.database import query
from app.demo import DEMO_PREFIX, PROFILES, guest_login_enabled, reset_account
from app.security import (
    LOCKOUT_MINUTES,
    MAX_FAILED_LOGINS,
    PASSWORD_MIN,
    REFRESH_COOKIE,
    audit,
    end_session,
    get_current_user,
    hash_password,
    password_problems,
    public_user,
    rate_limit,
    revoke_all_sessions,
    revoke_refresh_family,
    rotate_refresh_token,
    start_session,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Auth"])

USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.]{2,29}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")
BAD_LOGIN = "Incorrect username or password."


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=30)
    email: str = Field(max_length=100)
    password: str = Field(min_length=1, max_length=200)
    phone: str = Field(default="", max_length=15)
    risk_profile: Literal["CONSERVATIVE", "MODERATE", "AGGRESSIVE"] = "MODERATE"
    # Virtual cash for the paper portfolio, capped so nobody starts with a silly number.
    starting_balance: float = Field(default=1_000_000.0, ge=0, le=10_000_000)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.strip()
        if not USERNAME_RE.match(v):
            raise ValueError("3-30 characters: letters, numbers, dots and underscores, starting with a letter or number.")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address.")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        v = re.sub(r"[\s-]", "", v)
        if v and not re.fullmatch(r"\+?\d{10,14}", v):
            raise ValueError("Enter a valid phone number, or leave it empty.")
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


def _portfolios(user_id: int) -> list[dict]:
    return query("SELECT portfolio_id,name,color,is_default FROM portfolios WHERE user_id=%s", (user_id,), fetch=True)


def _session_body(user: dict, session: dict) -> dict:
    return {
        "user": {**public_user(user), "demo": is_demo(user), "admin": is_admin(user)},
        "portfolios": _portfolios(user["user_id"]),
        "csrf_token": session["csrf_token"],
        "expires_in": session["expires_in"],
        # For API clients (scripts, Swagger). The website ignores it and uses the cookie.
        "access_token": session["access_token"],
        "token_type": "bearer",
        "user_id": user["user_id"],
        "username": user["username"],
    }


@router.get("/password-rules")
def password_rules():
    return {
        "min_length": PASSWORD_MIN,
        "rules": [
            f"At least {PASSWORD_MIN} characters",
            "At least three of: lowercase, uppercase, numbers, symbols",
            "Not a common password, and not your username or email",
        ],
    }


@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, response: Response):
    rate_limit(request, "register", 5, 3600)
    if body.username.lower().startswith(DEMO_PREFIX):
        raise HTTPException(400, "Usernames starting with 'demo_' are reserved for the guest demo.")
    problems = password_problems(body.password, body.username, body.email)
    if problems:
        raise HTTPException(422, {"field": "password", "problems": problems})
    taken = query("SELECT username, email FROM users WHERE LOWER(username)=LOWER(%s) OR email=%s",
                  (body.username, body.email), fetch=True)
    if taken:
        field = "username" if any(t["username"].lower() == body.username.lower() for t in taken) else "email"
        raise HTTPException(409, f"That {field} is already registered.")

    uid = query(
        "INSERT INTO users (username,email,phone,password_hash,balance,risk_profile,password_changed_at,last_login_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,app_now(),app_now())",
        (body.username, body.email, body.phone, hash_password(body.password), body.starting_balance, body.risk_profile),
        return_lastrowid=True,
    )
    query("INSERT INTO portfolios (user_id,name,is_default,color) VALUES (%s,'My Portfolio',TRUE,'#6366f1')", (uid,))
    user = query("SELECT * FROM users WHERE user_id=%s", (uid,), fetch=True)[0]
    audit("REGISTER", request, uid, body.username)
    return _session_body(user, start_session(response, user, request))


@router.post("/login")
def login(request: Request, response: Response, form: OAuth2PasswordRequestForm = Depends()):
    username = form.username.strip()
    rate_limit(request, "login-ip", 20, 300)  # 20 tries per 5 minutes from one address
    rate_limit(request, "login-user", 10, 300, key=username.lower())  # covers unknown usernames too

    rows = query("SELECT *, GREATEST(EXTRACT(EPOCH FROM (locked_until - app_now())), 0)::int AS locked_seconds "
                 "FROM users WHERE LOWER(username)=LOWER(%s) AND is_active", (username,), fetch=True)
    user = rows[0] if rows else None

    if user and (user["username"].startswith(DEMO_PREFIX)):
        verify_password(form.password, None)  # same timing as any other failure
        raise HTTPException(401, BAD_LOGIN)

    if user and int(user.get("locked_seconds") or 0) > 0:
        verify_password(form.password, None)
        minutes = max(1, int(user["locked_seconds"]) // 60 + 1)
        audit("LOGIN_LOCKED", request, user["user_id"], user["username"])
        raise HTTPException(429, f"Too many failed attempts. Try again in {minutes} minutes.",
                            headers={"Retry-After": str(minutes * 60)})

    if not verify_password(form.password, user["password_hash"] if user else None):
        if user:
            failed = int(user.get("failed_logins") or 0) + 1
            locked = failed >= MAX_FAILED_LOGINS
            query("UPDATE users SET failed_logins=%s, "
                  "locked_until=CASE WHEN %s THEN app_now() + make_interval(mins => %s) END WHERE user_id=%s",
                  (0 if locked else failed, locked, LOCKOUT_MINUTES, user["user_id"]))
            audit("LOGIN_LOCKED" if locked else "LOGIN_FAIL", request, user["user_id"], user["username"])
        else:
            audit("LOGIN_FAIL", request, None, username)
        raise HTTPException(401, BAD_LOGIN)

    query("UPDATE users SET failed_logins=0, locked_until=NULL, last_login_at=app_now() WHERE user_id=%s", (user["user_id"],))
    audit("LOGIN_OK", request, user["user_id"], user["username"])
    return _session_body(user, start_session(response, user, request))


@router.post("/refresh")
def refresh(request: Request, response: Response):
    rate_limit(request, "refresh", 60, 300)
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise HTTPException(401, "Please sign in.")
    try:
        user, new_raw = rotate_refresh_token(raw, request)
    except HTTPException:
        end_session(response)
        raise
    return _session_body(user, start_session(response, user, request, refresh_raw=new_raw))


@router.post("/logout")
def logout(request: Request, response: Response):
    revoke_refresh_family(request.cookies.get(REFRESH_COOKIE))
    end_session(response)
    return {"ok": True}


@router.post("/logout-all")
def logout_all(request: Request, response: Response, user: dict = Depends(get_current_user)):
    if is_demo(user):
        raise HTTPException(403, "Not available in the demo account.")
    revoke_all_sessions(user["user_id"])
    audit("LOGOUT_ALL", request, user["user_id"], user["username"])
    end_session(response)
    return {"ok": True}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, request: Request, response: Response,
                    user: dict = Depends(get_current_user)):
    if is_demo(user):
        raise HTTPException(403, "Not available in the demo account.")
    rate_limit(request, "change-password", 5, 900, key=str(user["user_id"]))
    stored = query("SELECT password_hash FROM users WHERE user_id=%s", (user["user_id"],), fetch=True)[0]["password_hash"]
    if not verify_password(body.current_password, stored):
        audit("PASSWORD_CHANGE_FAIL", request, user["user_id"], user["username"])
        raise HTTPException(400, "Your current password is incorrect.")
    problems = password_problems(body.new_password, user["username"], user.get("email") or "")
    if body.new_password == body.current_password:
        problems.append("Choose a password you haven't just used.")
    if problems:
        raise HTTPException(422, {"field": "new_password", "problems": problems})

    query("UPDATE users SET password_hash=%s, password_changed_at=app_now() WHERE user_id=%s",
          (hash_password(body.new_password), user["user_id"]))
    revoke_all_sessions(user["user_id"])  # signs out every other device
    audit("PASSWORD_CHANGE", request, user["user_id"], user["username"])
    fresh = query("SELECT * FROM users WHERE user_id=%s", (user["user_id"],), fetch=True)[0]
    return _session_body(fresh, start_session(response, fresh, request))  # keep this device signed in


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return {**public_user(user), "portfolios": _portfolios(user["user_id"]), "demo": is_demo(user), "admin": is_admin(user)}


@router.get("/guest/profiles")
def guest_profiles():
    """The demo profiles the login page can offer."""
    return {
        "enabled": guest_login_enabled(),
        "profiles": [{"key": p.key, "label": p.label} for p in PROFILES.values()],
    }


@router.post("/guest")
def guest_login(request: Request, response: Response, profile: str = "investor"):
    """One-click demo sign-in. No password: demo data resets every night."""
    if not guest_login_enabled():
        raise HTTPException(403, "Guest demo is turned off.")
    rate_limit(request, "guest", 30, 3600)
    if profile not in PROFILES:
        raise HTTPException(400, f"Unknown demo profile. Choose one of: {', '.join(PROFILES)}")
    p = PROFILES[profile]
    rows = query("SELECT user_id FROM users WHERE username=%s", (p.username,), fetch=True)
    uid = rows[0]["user_id"] if rows else reset_account(profile)
    if not _portfolios(uid):  # someone deleted the demo portfolio; rebuild it
        reset_account(profile)
    user = query("SELECT * FROM users WHERE user_id=%s", (uid,), fetch=True)[0]
    audit("GUEST_LOGIN", request, uid, p.username)
    body = _session_body(user, start_session(response, user, request))
    return {**body, "demo": True, "demo_profile": p.label}
