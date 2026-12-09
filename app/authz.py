"""Who may touch what.

Every route that takes a portfolio_id uses owned_portfolio() so one user can
never read or change another user's portfolio. A portfolio that exists but
belongs to someone else gets the same 404 as one that doesn't exist, so IDs
can't be probed.
"""
from __future__ import annotations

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
