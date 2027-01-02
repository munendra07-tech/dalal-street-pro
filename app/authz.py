"""Who may touch what.

Every route that takes a portfolio_id uses owned_portfolio() so one user can
never read or change another user's portfolio. A portfolio that exists but
belongs to someone else gets the same 404 as one that doesn't exist, so IDs
can't be probed.
"""
from __future__ import annotations

import os

from fastapi import Depends, HTTPException

from app.database import query
from app.security import get_current_user

DEMO_PREFIX = "demo_"


def require_portfolio(portfolio_id: int, user: dict) -> dict:
    rows = query(
        "SELECT * FROM portfolios WHERE portfolio_id=%s AND user_id=%s",
        (portfolio_id, user["user_id"]),
        fetch=True,
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Portfolio not found")
    return rows[0]


def owned_portfolio(portfolio_id: int, user: dict = Depends(get_current_user)) -> dict:
    """Route dependency: the portfolio, if it belongs to the signed-in user."""
    return require_portfolio(portfolio_id, user)


def is_demo(user: dict) -> bool:
    return str(user.get("username", "")).startswith(DEMO_PREFIX)


def admin_usernames() -> set[str]:
    """Usernames listed in ADMIN_USERNAMES (comma-separated). Empty means nobody is an admin."""
    raw = os.getenv("ADMIN_USERNAMES", "")
    return {u.strip().lower() for u in raw.split(",") if u.strip()}


def is_admin(user: dict) -> bool:
    """A demo guest is never an admin, whatever the setting says."""
    if is_demo(user):
        return False
    return str(user.get("username", "")).lower() in admin_usernames()


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """Route dependency: 401 when signed out, 403 when signed in but not an admin."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admins only.")
    return user
