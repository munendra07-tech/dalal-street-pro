"""What-if: a monthly SIP versus investing the same total all at once.

Both strategies put in exactly the same money:

* SIP: `amount` on each monthly instalment date (same calendar as real SIPs,
  weekends moved to Monday), buying whole shares at that day's close.
* Lump sum: amount x number of instalments, all on the first instalment date.

Whole shares only, as on the exchange: money that doesn't buy a full share
stays as cash and is added to the next purchase, so nothing is lost and both
end values include leftover cash. Every buy pays the normal delivery charges.

The NIFTY 50 lines answer "what if the same money had gone into the index on
the same days", in fractional units with no charges (like an index fund).

The lump sum assumes you had all the money on day one. That is the real
trade-off, so the result says so instead of declaring a winner.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from app.services.charges import compute_charges
from app.services.returns import xirr
from app.services.sips import schedule

YEARS_ALLOWED = (1, 3, 5)
MIN_AMOUNT, MAX_AMOUNT = 500, 1_000_000


@dataclass
class _Account:
    """Cash and units for one strategy."""
    whole_shares: bool
    pay_charges: bool
    cash: float = 0.0
    units: float = 0.0
    charges: float = 0.0
    flows: list = field(default_factory=list)  # (date, -money put in)
    invested: float = 0.0

    def add_money(self, d: date, money: float) -> None:
        self.cash += money
        self.invested += money
        self.flows.append((d, -money))

    def buy(self, price: float) -> None:
        if price <= 0:
            return
        if not self.whole_shares:
            self.units += self.cash / price
            self.cash = 0.0
            return
        qty = int(self.cash // price)
        # Charges come out of the same cash, so step down until both fit.
        while qty > 0:
            cost = float(compute_charges("BUY", "CNC", qty, price).total) if self.pay_charges else 0.0
            if qty * price + cost <= self.cash + 1e-9:
                break
            qty -= 1
        if qty > 0:
            self.units += qty
            self.cash -= qty * price + cost
            self.charges += cost

    def value(self, price: float) -> float:
        return self.units * price + self.cash


def _close_on(closes: pd.Series, d: date) -> float | None:
    """Close on d, or the last close before it (holidays)."""
    s = closes.loc[: pd.Timestamp(d)]
    return float(s.iloc[-1]) if not s.empty else None


def _summary(acc: _Account, price: float, today: date) -> dict:
    final = acc.value(price)
    gain = final - acc.invested
    rate = xirr(acc.flows + [(today, final)])
    return {
        "invested": round(acc.invested, 2),
        "final_value": round(final, 2),
        "gain": round(gain, 2),
        "gain_pct": round(gain / acc.invested * 100, 2) if acc.invested else 0.0,
        "xirr_pct": None if rate is None else round(rate * 100, 2),
        "units": round(acc.units, 4),
        "cash_left": round(acc.cash, 2),
        "charges": round(acc.charges, 2),
    }


def compare(
    closes: pd.Series,
    amount: float,
    start: date,
    today: date,
    index_closes: pd.Series | None = None,
) -> dict:
    """Run both strategies on daily closes (DatetimeIndex, oldest first)."""
    if not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        raise ValueError(f"Amount must be between ₹{MIN_AMOUNT:,} and ₹{MAX_AMOUNT:,}")
    closes = closes.dropna()
    if closes.empty:
        raise ValueError("No price history for this period")

    # Monthly instalment dates up to today, skipping any before the history starts.
    first_day = closes.index[0].date()
    dates = [d for d in schedule(start, "MONTHLY", 400) if first_day <= d <= today]
    if len(dates) < 2:
        raise ValueError("Not enough price history for this period")
    total = amount * len(dates)

    sip = _Account(whole_shares=True, pay_charges=True)
    lump = _Account(whole_shares=True, pay_charges=True)
    lump.add_money(dates[0], total)
    lump.buy(_close_on(closes, dates[0]))

    idx_sip = idx_lump = None
    if index_closes is not None and not index_closes.dropna().empty:
        index_closes = index_closes.dropna()
        idx_sip = _Account(whole_shares=False, pay_charges=False)
        idx_lump = _Account(whole_shares=False, pay_charges=False)
        idx_lump.add_money(dates[0], total)
        idx_lump.buy(_close_on(index_closes, dates[0]) or 0)

    series = []
    for d in dates:
        price = _close_on(closes, d)
        sip.add_money(d, amount)
        sip.buy(price)
        if idx_sip is not None:
            idx_sip.add_money(d, amount)
            idx_sip.buy(_close_on(index_closes, d) or 0)
        series.append({
            "date": d.isoformat(),
            "invested_sip": round(sip.invested, 2),
            "sip_value": round(sip.value(price), 2),
            "lump_value": round(lump.value(price), 2),
        })

    last = float(closes.iloc[-1])
    if series[-1]["date"] != today.isoformat():
        series.append({
            "date": today.isoformat(),
            "invested_sip": round(sip.invested, 2),
            "sip_value": round(sip.value(last), 2),
            "lump_value": round(lump.value(last), 2),
        })

    result = {
        "amount": amount,
        "instalments": len(dates),
        "start": dates[0].isoformat(),
        "end": today.isoformat(),
        "start_price": round(_close_on(closes, dates[0]), 2),
        "end_price": round(last, 2),
        "sip": _summary(sip, last, today),
        "lump_sum": _summary(lump, last, today),
        "nifty50": None,
        "series": series,
    }
    if idx_sip is not None:
        idx_last = float(index_closes.iloc[-1])
        result["nifty50"] = {"sip": _summary(idx_sip, idx_last, today), "lump_sum": _summary(idx_lump, idx_last, today)}

    diff = result["lump_sum"]["final_value"] - result["sip"]["final_value"]
    ahead = "Lump sum" if diff > 0 else "SIP"
    result["difference"] = round(abs(diff), 2)
    result["ahead"] = None if abs(diff) < 1 else ahead
    result["explanation"] = (
        "Both put in the same total. The lump sum assumes you had all of it on day one; "
        "the SIP spreads it over the months and buys more shares when the price is low. "
        "Past simulated prices, not a forecast or advice."
    )
    return result
