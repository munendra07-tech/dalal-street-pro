"""Demo accounts for the one-click guest login.

Three profiles, each a normal user whose username starts with "demo_":

    investor  long-term buyer of large caps, a few sells (mostly LTCG)
    trader    frequent buys and sells over the last 18 months (mostly STCG, some losses)
    sip       monthly SIPs into three stocks for three years

Their trades are built from the active provider's own prices on each trade
date, placed relative to today, so every tax year shown is recent. Rebuilding
is deterministic: the same day gives the same account. The nightly job resets
all three, so visitors can try anything without breaking it for the next one.

Demo accounts have an unusable random password: the only way in is the guest
login endpoint, and nobody can register a "demo_" username.
"""
from __future__ import annotations

import os
import secrets
from collections import deque
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from app.providers import get_provider
from app.providers.base import now_ist

DEMO_PREFIX = "demo_"


@dataclass(frozen=True)
class Profile:
    key: str
    username: str
    label: str
    risk: str
    cash: float
    portfolio: str
    color: str


PROFILES = {
    "investor": Profile("investor", "demo_investor", "Long-term investor", "MODERATE", 2_500_000, "Core Holdings", "#6366f1"),
    "trader": Profile("trader", "demo_trader", "Active trader", "AGGRESSIVE", 1_500_000, "Swing Trades", "#f59e0b"),
    "sip": Profile("sip", "demo_sip", "SIP investor", "CONSERVATIVE", 1_000_000, "Monthly SIPs", "#10b981"),
}


def guest_login_enabled() -> bool:
    return os.getenv("ENABLE_GUEST_LOGIN", "true").strip().lower() == "true"


def charges(side: str, quantity: int, price: float):
    """The same charges a real delivery trade pays (app/services/charges.py)."""
    from app.services.charges import compute_charges

    return compute_charges(side, "CNC", quantity, price)


@dataclass(frozen=True)
class DemoTrade:
    ticker: str
    side: str
    quantity: int
    price: float
    day: date


class _Prices:
    """Close price on or before a date, from the active provider, cached per stock."""

    def __init__(self, start: date, today: date):
        self._provider = get_provider()
        self._start, self._today = start, today
        self._cache: dict[str, pd.Series] = {}

    def on(self, ticker: str, day: date) -> tuple[date, float]:
        if ticker not in self._cache:
            self._cache[ticker] = self._provider.get_history(ticker, self._start, self._today)["Close"]
        closes = self._cache[ticker].loc[: pd.Timestamp(day)]
        if closes.empty:
            raise ValueError(f"No price for {ticker} on or before {day}")
        return closes.index[-1].date(), round(float(closes.iloc[-1]), 2)


def _qty_for(amount: float, price: float) -> int:
    return max(1, int(amount // price))


SIP_DEMO_INSTALMENTS = 36


def sip_demo_schedule(today: date) -> tuple[date, list[date], date]:
    """The SIP demo's schedule: (start date, the 36 instalment days, next due day).

    The start date is the planned one, not the first trading day: if it falls on
    a weekend, the first buy moves to Monday but the schedule keeps its own day
    of the month. Anchoring on the moved date shifted every later instalment and
    could put the next one in the past, which made the first SIP run buy a
    "missed" instalment a day after the last demo buy.
    """
    from app.services.sips import due_date, trading_day

    last = today - timedelta(days=10)
    start = due_date(last, "MONTHLY", -(SIP_DEMO_INSTALMENTS - 1))
    days = [trading_day(due_date(start, "MONTHLY", n)) for n in range(SIP_DEMO_INSTALMENTS)]
    next_due = trading_day(due_date(start, "MONTHLY", SIP_DEMO_INSTALMENTS))
    return start, days, next_due


def build_trades(profile: str, today: date | None = None) -> list[DemoTrade]:
    """The trade list for a profile, oldest first. Pure apart from reading prices."""
    today = today or now_ist().date()
    prices = _Prices(today - timedelta(days=5 * 365), today)
    trades: list[DemoTrade] = []

    def buy(ticker, days_ago, amount):
        d, p = prices.on(ticker, today - timedelta(days=days_ago))
        trades.append(DemoTrade(ticker, "BUY", _qty_for(amount, p), p, d))

    def sell_part(ticker, days_ago, fraction):
        held = sum(t.quantity if t.side == "BUY" else -t.quantity for t in trades if t.ticker == ticker)
        qty = max(1, int(held * fraction))
        d, p = prices.on(ticker, today - timedelta(days=days_ago))
        trades.append(DemoTrade(ticker, "SELL", min(qty, held), p, d))

    if profile == "investor":
        for i, (ticker, amount) in enumerate(
            [("HDFCBANK", 300_000), ("TCS", 250_000), ("RELIANCE", 300_000), ("ITC", 150_000),
             ("LT", 200_000), ("SUNPHARMA", 150_000), ("BHARTIARTL", 150_000), ("ASIANPAINT", 120_000)]
        ):
            buy(ticker, 1300 - i * 75, amount)
        buy("HDFCBANK", 600, 100_000)  # a second lot, so FIFO matters
        sell_part("TCS", 420, 0.30)  # long-term, last financial year
        sell_part("BHARTIARTL", 150, 0.50)  # long-term, this year
        sell_part("HDFCBANK", 90, 0.40)  # mixes the old lot (LTCG)
        buy("TITAN", 200, 120_000)
        sell_part("TITAN", 40, 1.0)  # short-term, this year
    elif profile == "trader":
        swings = [
            ("TATAMOTORS", 540, 470), ("ADANIPORTS", 500, 430), ("BAJFINANCE", 460, 400),
            ("TATASTEEL", 420, 330), ("INFY", 380, 300), ("TRENT", 330, 250), ("BEL", 300, 210),
            ("SBIN", 260, 180), ("JSWSTEEL", 220, 150), ("M&M", 170, 100), ("HINDALCO", 130, 60),
            ("AXISBANK", 90, 30),
        ]
        for ticker, opened, closed in swings:
            buy(ticker, opened, 150_000)
            sell_part(ticker, closed, 1.0)
        buy("ICICIBANK", 45, 200_000)
        buy("TATAMOTORS", 25, 120_000)
        buy("BEL", 10, 100_000)
    elif profile == "sip":
        # 36 monthly instalments on the SIP's own schedule, the last one about 10 days ago.
        _, days, _ = sip_demo_schedule(today)
        for day in days:
            for ticker, amount in (("HDFCBANK", 5_000), ("NESTLEIND", 4_000), ("POWERGRID", 3_000)):
                buy(ticker, (today - day).days, amount)
        sell_part("POWERGRID", 60, 0.25)  # part withdrawal, mostly long-term
    else:
        raise KeyError(f"Unknown demo profile: {profile}")

    trades.sort(key=lambda t: (t.day, 0 if t.side == "BUY" else 1))
    return trades


def holdings_from_trades(trades: list[DemoTrade]) -> dict[str, tuple[float, float]]:
    """ticker -> (quantity, average cost of the shares still held), matching sells FIFO."""
    lots: dict[str, deque] = {}
    for t in trades:
        q = lots.setdefault(t.ticker, deque())
        if t.side == "BUY":
            q.append([t.quantity, t.price])
            continue
        left = t.quantity
        while left:
            take = min(q[0][0], left)
            q[0][0] -= take
            left -= take
            if q[0][0] == 0:
                q.popleft()
    out = {}
    for ticker, q in lots.items():
        qty = sum(l[0] for l in q)
        if qty:
            out[ticker] = (qty, round(sum(l[0] * l[1] for l in q) / qty, 2))
    return out


def reset_account(profile_key: str) -> int:
    """Rebuild one demo account from scratch. Returns its user_id."""
    from app.database import query, query_many
    from app.security import hash_password

    p = PROFILES[profile_key]
    today = now_ist().date()
    trades = build_trades(profile_key, today)
    stocks = {r["ticker"]: r["stock_id"] for r in query("SELECT stock_id, ticker FROM stocks", fetch=True)}
    missing = sorted({t.ticker for t in trades} - stocks.keys())
    if missing:
        raise RuntimeError(f"Seed the stocks first (python -m scripts.seed_demo); missing: {', '.join(missing)}")

    spent = sum(
        (t.quantity * t.price + float(charges(t.side, t.quantity, t.price).total)) if t.side == "BUY"
        else -(t.quantity * t.price - float(charges(t.side, t.quantity, t.price).total))
        for t in trades
    )
    balance = round(p.cash - spent, 2)

    rows = query("SELECT user_id FROM users WHERE username = %s", (p.username,), fetch=True)
    if rows:
        uid = rows[0]["user_id"]
        query("DELETE FROM portfolios WHERE user_id = %s", (uid,))  # cascades to holdings, trades, SIPs
        query("DELETE FROM watchlist WHERE user_id = %s", (uid,))
        query("DELETE FROM alerts WHERE user_id = %s", (uid,))
        query("UPDATE users SET balance = %s, risk_profile = %s WHERE user_id = %s", (balance, p.risk, uid))
    else:
        uid = query(
            "INSERT INTO users (username, email, phone, password_hash, balance, risk_profile) VALUES (%s,%s,%s,%s,%s,%s)",
            (p.username, f"{p.username}@demo.invalid", "", hash_password(secrets.token_urlsafe(32)), balance, p.risk),
            return_lastrowid=True,
        )

    pid = query(
        "INSERT INTO portfolios (user_id, name, description, color, is_default) VALUES (%s,%s,%s,%s,TRUE)",
        (uid, p.portfolio, f"{p.label} demo. Resets every night.", p.color),
        return_lastrowid=True,
    )

    trade_rows = []
    for t in trades:
        c = charges(t.side, t.quantity, t.price)
        trade_rows.append(
            (pid, stocks[t.ticker], t.side, "CNC", "MARKET", t.quantity, t.price, c.brokerage, c.stt, c.exchange,
             c.sebi, c.stamp, c.gst, c.dp, c.total, "Demo trade", f"{t.day} 10:30:00")
        )
    query_many(
        "INSERT INTO trades (portfolio_id, stock_id, trade_type, product_type, order_type, quantity, price, brokerage, stt, "
        "exchange_charges, sebi_charges, stamp_duty, gst, dp_charges, total_charges, notes, traded_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        trade_rows,
    )
    query_many(
        "INSERT INTO holdings (portfolio_id, stock_id, quantity, avg_buy_price) VALUES (%s,%s,%s,%s)",
        [(pid, stocks[t], q, avg) for t, (q, avg) in holdings_from_trades(trades).items()],
    )

    if profile_key == "sip":
        sip_trades = [t for t in trades if t.side == "BUY"]
        start, _, nxt = sip_demo_schedule(today)
        for ticker, amount in (("HDFCBANK", 5_000), ("NESTLEIND", 4_000), ("POWERGRID", 3_000)):
            mine = [t for t in sip_trades if t.ticker == ticker]
            invested = sum(t.quantity * t.price for t in mine)
            sip_id = query(
                "INSERT INTO sip_plans (portfolio_id, stock_id, amount, frequency, start_date, next_due, total_invested, "
                "units_purchased, installments_done) VALUES (%s,%s,%s,'MONTHLY',%s,%s,%s,%s,%s)",
                (pid, stocks[ticker], amount, start, nxt, round(invested, 2), sum(t.quantity for t in mine), len(mine)),
                return_lastrowid=True,
            )
            # Every buy in this demo profile is a SIP instalment: link them so per-SIP XIRR works.
            query("UPDATE trades SET sip_id=%s WHERE portfolio_id=%s AND stock_id=%s AND trade_type='BUY'",
                  (sip_id, pid, stocks[ticker]))

    watch = {"investor": ["MARUTI", "NESTLEIND", "APOLLOHOSP"], "trader": ["TRENT", "BEL", "TATAMOTORS", "ADANIPORTS"],
             "sip": ["ITC", "COALINDIA"]}[profile_key]
    query_many(
        "INSERT INTO watchlist (user_id, stock_id, notes) VALUES (%s,%s,%s)",
        [(uid, stocks[t], "Demo watchlist") for t in watch],
    )
    return uid


def reset_all() -> dict[str, int]:
    return {key: reset_account(key) for key in PROFILES}
