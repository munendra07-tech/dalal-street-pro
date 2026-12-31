"""Spending limits on practice buys.

Two limits per user: the most one buy may cost (value plus charges), and the most
all of today's buys together may cost (midnight to midnight IST). Sells don't count,
and neither do scheduled SIP instalments, which the user set up themselves.

The check runs inside place_trade(), in the same transaction and after the user's
cash row is locked, so buys sent at the same moment can't pass the daily limit
together. Today's total is added up from the trades table, never taken from a request.

Lowering a limit works at once; raising one starts the next day. Only
PUT /account/limits (password required) changes them.
"""
from __future__ import annotations

import os
from decimal import Decimal

from app.database import query

MAX_LIMIT = Decimal("100000000")  # ₹10 crore: anything higher is a typo


def defaults() -> dict:
    return {
        "per_order": Decimal(os.getenv("SPEND_LIMIT_PER_ORDER", "100000")),
        "per_day": Decimal(os.getenv("SPEND_LIMIT_PER_DAY", "250000")),
    }


_EFFECTIVE = """
    SELECT
      CASE WHEN pending_from <= app_today() THEN COALESCE(pending_per_order, per_order) ELSE per_order END AS per_order,
      CASE WHEN pending_from <= app_today() THEN COALESCE(pending_per_day, per_day) ELSE per_day END AS per_day,
      CASE WHEN pending_from > app_today() THEN pending_per_order END AS pending_per_order,
      CASE WHEN pending_from > app_today() THEN pending_per_day END AS pending_per_day,
      CASE WHEN pending_from > app_today() THEN pending_from END AS pending_from
    FROM spending_limits WHERE user_id=%s
"""

_SPENT_TODAY = """
    SELECT COALESCE(SUM(t.total_value + t.total_charges), 0) AS spent
    FROM trades t JOIN portfolios p ON p.portfolio_id = t.portfolio_id
    WHERE p.user_id=%s AND t.trade_type='BUY' AND t.sip_id IS NULL
      AND t.traded_at >= app_today() AND t.traded_at < app_today() + 1
"""


def _row(run, user_id: int) -> dict:
    rows = run(_EFFECTIVE, (user_id,))
    if rows:
        return dict(rows[0])
    return {**defaults(), "pending_per_order": None, "pending_per_day": None, "pending_from": None}


def _q(sql, params):
    return query(sql, params, fetch=True)


def _in(tx):
    return lambda sql, params: [r] if (r := tx.one(sql, params)) else []


def status(user_id: int) -> dict:
    """What the user sees: limits now, today's spending, and any raise that starts later."""
    row = _row(_q, user_id)
    spent = Decimal(str(_q(_SPENT_TODAY, (user_id,))[0]["spent"]))
    pending = None
    if row["pending_from"] is not None:
        pending = {
            "per_order": float(row["pending_per_order"]) if row["pending_per_order"] is not None else None,
            "per_day": float(row["pending_per_day"]) if row["pending_per_day"] is not None else None,
            "starts_on": row["pending_from"].isoformat(),
        }
    return {
        "per_order": float(row["per_order"]),
        "per_day": float(row["per_day"]),
        "spent_today": float(spent),
        "left_today": float(max(Decimal(0), Decimal(str(row["per_day"])) - spent)),
        "pending": pending,
        "sips_count": False,
    }


def check_buy(tx, user_id: int, cost: Decimal) -> str | None:
    """Return why this buy is over a limit, or None. Call with the user's row locked."""
    row = _row(_in(tx), user_id)
    per_order, per_day = Decimal(str(row["per_order"])), Decimal(str(row["per_day"]))
    if cost > per_order:
        return f"This buy costs ₹{cost:,.2f} including charges, over your ₹{per_order:,.2f} per-order limit."
    spent = Decimal(str(tx.one(_SPENT_TODAY, (user_id,))["spent"]))
    if spent + cost > per_day:
        left = max(Decimal(0), per_day - spent)
        return (f"This buy costs ₹{cost:,.2f} including charges, but only ₹{left:,.2f} is left "
                f"of your ₹{per_day:,.2f} daily limit today.")
    return None


def set_limits(user_id: int, per_order: Decimal, per_day: Decimal) -> dict:
    """Lower at once, raise from tomorrow. Returns the new status."""
    from app.database import transaction

    with transaction() as tx:
        tx.one("SELECT user_id FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
        now = _row(_in(tx), user_id)
        cur_o, cur_d = Decimal(str(now["per_order"])), Decimal(str(now["per_day"]))
        new_o, pend_o = (per_order, None) if per_order <= cur_o else (cur_o, per_order)
        new_d, pend_d = (per_day, None) if per_day <= cur_d else (cur_d, per_day)
        tx.run(
            "INSERT INTO spending_limits (user_id, per_order, per_day, pending_per_order, pending_per_day, pending_from, updated_at) "
            "VALUES (%s,%s,%s,%s,%s, CASE WHEN %s OR %s THEN app_today() + 1 END, app_now()) "
            "ON CONFLICT (user_id) DO UPDATE SET per_order=EXCLUDED.per_order, per_day=EXCLUDED.per_day, "
            "pending_per_order=EXCLUDED.pending_per_order, pending_per_day=EXCLUDED.pending_per_day, "
            "pending_from=EXCLUDED.pending_from, updated_at=app_now()",
            (user_id, new_o, new_d, pend_o, pend_d, pend_o is not None, pend_d is not None),
        )
    return status(user_id)
