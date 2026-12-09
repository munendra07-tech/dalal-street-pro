"""Run SIP instalments when they fall due.

Each active SIP buys as many whole shares as its amount covers, at the closing
price of the due day (or the live price if it's due today), through the normal
trade service, so charges and the cash check apply. Rules:

* Due dates are counted from the start date (5 Jan, 5 Feb, 5 Mar...), so they
  never drift. A due date on a weekend moves to the next weekday.
* If the server was off, missed instalments are caught up on the next run, each
  at its own day's price.
* An amount smaller than one share's price buys nothing that time.
* Not enough cash: the instalment is skipped and recorded, like a bounced SIP.
* Each instalment is claimed first (next_due moves on only if no other run got
  there first), so two runs at once can't buy twice.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import pandas as pd

from app.database import query
from app.providers import get_provider
from app.providers.base import now_ist
from app.services.trading import TradeError, place_trade

logger = logging.getLogger(__name__)

MAX_CATCH_UP = 400  # instalments per SIP per run, a safety stop


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    year, month = d.year + m // 12, m % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


def due_date(start: date, frequency: str, n: int) -> date:
    """The n-th instalment date (n = 0 is the start date), before weekend adjustment."""
    f = frequency.upper()
    if f == "DAILY":
        return pd.Timestamp(start) + pd.offsets.BDay(n) if n else start  # type: ignore[return-value]
    if f == "WEEKLY":
        return start + timedelta(weeks=n)
    if f == "MONTHLY":
        return _add_months(start, n)
    if f == "QUARTERLY":
        return _add_months(start, 3 * n)
    raise ValueError(f"Unknown SIP frequency: {frequency}")


def trading_day(d) -> date:
    """The date itself, or the next weekday if it falls on a weekend."""
    if isinstance(d, pd.Timestamp):
        d = d.date()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def instalment_index(start: date, frequency: str, due: date) -> int:
    """Which instalment `due` is: the number of scheduled dates before it."""
    n = 0
    while trading_day(due_date(start, frequency, n)) < due:
        n += 1
    return n


def schedule(start: date, frequency: str, count: int) -> list[date]:
    return [trading_day(due_date(start, frequency, n)) for n in range(count)]


def _price_on(ticker: str, day: date, today: date) -> float | None:
    provider = get_provider()
    if day >= today:
        return provider.get_quote(ticker).price
    closes = provider.get_history(ticker, day - timedelta(days=7), day)["Close"]
    return round(float(closes.iloc[-1]), 2) if not closes.empty else None


def run_due_sips(today: date | None = None) -> dict:
    today = today or now_ist().date()
    sips = query(
        "SELECT sp.*, s.ticker, p.user_id FROM sip_plans sp "
        "JOIN stocks s ON s.stock_id = sp.stock_id JOIN portfolios p ON p.portfolio_id = sp.portfolio_id "
        "WHERE sp.is_active = TRUE AND sp.next_due <= %s",
        (today,), fetch=True,
    ) or []
    stats = {"sips": len(sips), "bought": 0, "skipped": 0}

    for sip in sips:
        due = sip["next_due"]
        n = instalment_index(sip["start_date"], sip["frequency"], due)
        for _ in range(MAX_CATCH_UP):
            if due > today:
                break
            nxt = trading_day(due_date(sip["start_date"], sip["frequency"], n + 1))
            # Claim this instalment. If another run already moved next_due on, stop.
            if not query("UPDATE sip_plans SET next_due=%s WHERE sip_id=%s AND next_due=%s", (nxt, sip["sip_id"], due)):
                break
            status = _run_one(sip, due, today)
            stats["bought" if status.startswith("Bought") else "skipped"] += 1
            query("UPDATE sip_plans SET last_run_at=app_now(), last_run_status=%s WHERE sip_id=%s", (status[:120], sip["sip_id"]))
            n += 1
            due = nxt
    logger.info("SIP run: %s", stats)
    return stats


def _run_one(sip: dict, day: date, today: date) -> str:
    amount = float(sip["amount"])
    price = _price_on(sip["ticker"], day, today)
    if not price:
        return f"Skipped {day}: no price available"
    qty = int(amount // price)
    if qty == 0:
        return f"Skipped {day}: ₹{amount:,.0f} is less than one share (₹{price:,.2f})"
    try:
        fill = place_trade(
            user_id=sip["user_id"], portfolio_id=sip["portfolio_id"], ticker=sip["ticker"], side="BUY",
            quantity=qty, market_price=price, notes=f"SIP instalment {day}",
            traded_at=datetime.combine(day, datetime.min.time()).replace(hour=9, minute=20) if day < today else None,
            sip_id=sip["sip_id"],
        )
    except TradeError as e:
        return f"Skipped {day}: {e}"
    query(
        "UPDATE sip_plans SET total_invested = total_invested + %s, units_purchased = units_purchased + %s, "
        "installments_done = installments_done + 1 WHERE sip_id=%s",
        (round(fill.value + fill.charges["total"], 2), qty, sip["sip_id"]),
    )
    return f"Bought {qty} @ ₹{fill.price:,.2f} on {day}"
