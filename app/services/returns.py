"""Portfolio returns: XIRR, and a fair comparison with the NIFTY 50.

XIRR is the yearly return that makes all cash flows (money in, money out, and
today's value) add up to zero. It accounts for when money went in, so it is the
right measure for SIPs and for portfolios with many buys and sells.

The NIFTY 50 comparison asks: "if every rupee had gone into the index on the
same day instead, and come out on the same days, what would it be worth now?"
Comparing the two XIRRs gives alpha. (This is a public-market-equivalent
comparison; the old code compared total return with one day's index change,
which meant nothing.)
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from app.database import query
from app.providers import INDEX_SYMBOL, get_provider
from app.providers.base import now_ist

MIN_DAYS_FOR_XIRR = 90  # a yearly rate from a few weeks of data swings wildly


def xirr(flows: list[tuple[date, float]], guess: float = 0.1) -> float | None:
    """Annual rate r with sum(cf / (1+r)^(days/365)) = 0. None if there's no answer."""
    flows = [(d, float(a)) for d, a in flows if a]
    if len(flows) < 2 or all(a >= 0 for _, a in flows) or all(a <= 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)
    years = [((d - t0).days / 365.0, a) for d, a in flows]

    def npv(r):
        return sum(a / (1 + r) ** t for t, a in years)

    def dnpv(r):
        return sum(-t * a / (1 + r) ** (t + 1) for t, a in years)

    r = guess
    for _ in range(100):  # Newton's method
        f, df = npv(r), dnpv(r)
        if df == 0:
            break
        nxt = r - f / df
        if nxt <= -0.9999:
            break
        if abs(nxt - r) < 1e-9:
            return nxt
        r = nxt
    lo, hi = -0.9999, 100.0  # fall back to bisection
    flo, fhi = npv(lo), npv(hi)
    if flo * fhi > 0:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if abs(fm) < 1e-7:
            return mid
        if flo * fm < 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def _pct(x: float | None) -> float | None:
    return None if x is None else round(x * 100, 2)


def _trade_flows(rows: list[dict]) -> list[tuple[date, float]]:
    """Money out of your pocket is negative, money back is positive (after charges)."""
    flows = []
    for r in rows:
        value = float(r["quantity"]) * float(r["price"])
        charges = float(r.get("total_charges") or 0)
        d = r["traded_at"].date() if hasattr(r["traded_at"], "date") else r["traded_at"]
        flows.append((d, -(value + charges) if r["trade_type"] == "BUY" else value - charges))
    return flows


def _index_closes(start: date, end: date) -> pd.Series:
    return get_provider().get_history(INDEX_SYMBOL, start - timedelta(days=10), end)["Close"]


def benchmark_value(flows: list[tuple[date, float]], today: date) -> float | None:
    """Value today if every flow had bought or sold NIFTY 50 units on the same day."""
    if not flows:
        return None
    closes = _index_closes(min(d for d, _ in flows), today)
    if closes.empty:
        return None

    def close_on(d):
        s = closes.loc[: pd.Timestamp(d)]
        return float(s.iloc[-1]) if not s.empty else float(closes.iloc[0])

    units = 0.0
    for d, amount in sorted(flows):
        units += -amount / close_on(d)  # a buy (negative flow) adds units; a sale removes them
    return units * float(closes.iloc[-1])


def summarise(flows: list[tuple[date, float]], current_value: float, today: date) -> dict:
    invested = -sum(a for _, a in flows if a < 0)
    withdrawn = sum(a for _, a in flows if a > 0)
    gain = current_value + withdrawn - invested
    first = min((d for d, _ in flows), default=today)
    long_enough = (today - first).days >= MIN_DAYS_FOR_XIRR
    rate = xirr(flows + [(today, current_value)]) if long_enough and current_value >= 0 else None
    return {
        "invested": round(invested, 2),
        "withdrawn": round(withdrawn, 2),
        "current_value": round(current_value, 2),
        "gain": round(gain, 2),
        "gain_pct": round(gain / invested * 100, 2) if invested else 0.0,
        "xirr_pct": _pct(rate),
        "since": first.isoformat(),
        "xirr_note": None if long_enough else f"XIRR shows after {MIN_DAYS_FOR_XIRR} days of history.",
    }


def portfolio_returns(portfolio_id: int, today: date | None = None) -> dict:
    today = today or now_ist().date()
    trades = query(
        "SELECT t.trade_type, t.quantity, t.price, t.total_charges, t.traded_at, t.sip_id "
        "FROM trades t WHERE t.portfolio_id=%s ORDER BY t.traded_at",
        (portfolio_id,), fetch=True,
    ) or []
    holdings = query("SELECT current_value FROM v_portfolio_pnl WHERE portfolio_id=%s", (portfolio_id,), fetch=True) or []
    current = sum(float(h["current_value"] or 0) for h in holdings)
    flows = _trade_flows(trades)

    mine = summarise(flows, current, today)
    nifty_now = benchmark_value(flows, today)
    nifty = summarise(flows, nifty_now, today) if nifty_now is not None else None
    alpha = (
        round(mine["xirr_pct"] - nifty["xirr_pct"], 2)
        if nifty and mine["xirr_pct"] is not None and nifty["xirr_pct"] is not None else None
    )
    return {
        "portfolio": mine,
        "nifty50_same_cash_flows": nifty,
        "alpha_pct": alpha,
        "explanation": "NIFTY 50 figures assume every rupee you put in or took out went into or came out of the index on the same day.",
        "sips": sip_returns(portfolio_id, today),
    }


def sip_returns(portfolio_id: int, today: date | None = None) -> list[dict]:
    """XIRR for each SIP, valuing the units it bought at today's price (assumes they're still held)."""
    today = today or now_ist().date()
    sips = query(
        "SELECT sp.sip_id, sp.amount, sp.frequency, sp.next_due, sp.is_active, sp.last_run_status, "
        "s.ticker, s.company, s.current_price FROM sip_plans sp JOIN stocks s ON s.stock_id = sp.stock_id "
        "WHERE sp.portfolio_id=%s ORDER BY sp.sip_id",
        (portfolio_id,), fetch=True,
    ) or []
    out = []
    for sp in sips:
        buys = query(
            "SELECT trade_type, quantity, price, total_charges, traded_at FROM trades "
            "WHERE sip_id=%s AND trade_type='BUY' ORDER BY traded_at", (sp["sip_id"],), fetch=True,
        ) or []
        units = sum(float(b["quantity"]) for b in buys)
        value = units * float(sp["current_price"] or 0)
        out.append({
            "sip_id": sp["sip_id"], "ticker": sp["ticker"], "company": sp["company"],
            "amount": float(sp["amount"]), "frequency": sp["frequency"], "is_active": bool(sp["is_active"]),
            "next_due": sp["next_due"].isoformat() if sp["next_due"] else None,
            "last_run_status": sp["last_run_status"], "instalments": len(buys), "units": units,
            **summarise(_trade_flows(buys), value, today),
        })
    return out
