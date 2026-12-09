"""Capital gains tax estimate for listed Indian equity (delivery trades).

Pure functions, no database: pass in trades, get back matched lots and a
per-financial-year summary. This is an estimate for a tracker, not tax advice.

Rules applied
-------------
* Only delivery (CNC) trades count. Intraday (MIS) is speculative business
  income and is taxed at slab rates, so it is reported separately, not here.
* Lots are matched first in, first out (FIFO) per stock.
* Gain = sale value - sell costs - (buy value + buy costs), where costs are
  every trading charge except STT (brokerage, exchange, SEBI, stamp duty, GST,
  DP). STT is not deductible for capital gains. Trade.brokerage carries them.
* Long-term means held MORE than 12 months (sold after the 12-month
  anniversary of the buy date); otherwise short-term.
* Rates depend on the sale date:
    - sold before 23 July 2024: STCG 15%, LTCG 10%
    - sold on or after 23 July 2024: STCG 20%, LTCG 12.5%
* LTCG exemption per financial year: Rs 1,00,000 up to FY 2023-24,
  Rs 1,25,000 from FY 2024-25.
* Within a financial year, a short-term loss can offset short-term and
  long-term gains; a long-term loss can offset only long-term gains.
* Not modelled: grandfathering of pre-1 Feb 2018 holdings, loss carry-forward
  across years, surcharge, 4% cess, the basic-exemption shortfall, and
  corporate actions (splits, bonuses).
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

CUTOVER = date(2024, 7, 23)

OLD_RATES = {"STCG": Decimal("0.15"), "LTCG": Decimal("0.10")}
NEW_RATES = {"STCG": Decimal("0.20"), "LTCG": Decimal("0.125")}


class OversellError(ValueError):
    """Raised when a sell is larger than the shares held at that time."""


@dataclass(frozen=True)
class Trade:
    ticker: str
    side: str  # "BUY" or "SELL"
    quantity: Decimal
    price: Decimal
    traded_at: date
    brokerage: Decimal = Decimal("0")
    product: str = "CNC"


@dataclass(frozen=True)
class RealisedLot:
    ticker: str
    quantity: Decimal
    buy_date: date
    sell_date: date
    cost: Decimal  # buy value + share of buy brokerage
    proceeds: Decimal  # sell value - share of sell brokerage
    term: str  # "STCG" or "LTCG"

    @property
    def gain(self) -> Decimal:
        return self.proceeds - self.cost

    @property
    def regime(self) -> str:
        return "new" if self.sell_date >= CUTOVER else "old"


def _d(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _as_date(value) -> date:
    return value.date() if isinstance(value, datetime) else value


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _add_months(d: date, months: int) -> date:
    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    # Clamp the day for shorter months (for example 29 Feb + 12 months).
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(f"cannot add {months} months to {d}")


def is_long_term(buy_date: date, sell_date: date) -> bool:
    """True when held more than 12 months."""
    return sell_date > _add_months(buy_date, 12)


def financial_year(d: date) -> str:
    """Indian financial year label, April to March, for example '2024-25'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def ltcg_exemption(fy: str) -> Decimal:
    start = int(fy[:4])
    return Decimal("125000") if start >= 2024 else Decimal("100000")


def match_lots(trades: list[Trade]) -> list[RealisedLot]:
    """Match delivery sells to earlier buys, first in first out, per stock."""
    open_lots: dict[str, deque] = defaultdict(deque)
    realised: list[RealisedLot] = []

    ordered = sorted(
        (t for t in trades if t.product.upper() == "CNC"),
        # Buys before sells on the same day, so a same-day buy can be sold.
        key=lambda t: (_as_date(t.traded_at), 0 if t.side.upper() == "BUY" else 1),
    )
    for t in ordered:
        qty, price, fee = _d(t.quantity), _d(t.price), _d(t.brokerage)
        day = _as_date(t.traded_at)
        ticker = t.ticker.upper()

        if t.side.upper() == "BUY":
            # [remaining qty, cost per share including brokerage, buy date]
            open_lots[ticker].append([qty, (qty * price + fee) / qty, day])
            continue

        held = sum(lot[0] for lot in open_lots[ticker])
        if qty > held:
            raise OversellError(
                f"Sell of {qty} {ticker} on {day} is more than the {held} held"
            )
        proceeds_per_share = (qty * price - fee) / qty
        left = qty
        while left > 0:
            lot = open_lots[ticker][0]
            take = min(lot[0], left)
            realised.append(
                RealisedLot(
                    ticker=ticker,
                    quantity=take,
                    buy_date=lot[2],
                    sell_date=day,
                    cost=take * lot[1],
                    proceeds=take * proceeds_per_share,
                    term="LTCG" if is_long_term(lot[2], day) else "STCG",
                )
            )
            lot[0] -= take
            left -= take
            if lot[0] == 0:
                open_lots[ticker].popleft()
    return realised


def _offset(gains: dict[str, Decimal], losses: Decimal, order: list[str]) -> Decimal:
    """Use a loss (positive number) against gain buckets in order; return what is left."""
    for key in order:
        if losses <= 0:
            break
        used = min(gains[key], losses)
        gains[key] -= used
        losses -= used
    return losses


def summarise(lots: list[RealisedLot]) -> dict[str, dict]:
    """Net gains, apply set-off and exemption, and estimate tax per financial year."""
    by_year: dict[str, list[RealisedLot]] = defaultdict(list)
    for lot in lots:
        by_year[financial_year(lot.sell_date)].append(lot)

    result = {}
    for fy, year_lots in sorted(by_year.items()):
        # Buckets: (term, regime) -> net gain. In FY 2024-25 a year can hold both regimes.
        gains = {f"{term}_{regime}": Decimal("0") for term in ("STCG", "LTCG") for regime in ("old", "new")}
        st_loss = lt_loss = Decimal("0")
        for lot in year_lots:
            key = f"{lot.term}_{lot.regime}"
            if lot.gain >= 0:
                gains[key] += lot.gain
            elif lot.term == "STCG":
                st_loss += -lot.gain
            else:
                lt_loss += -lot.gain

        # Use losses against the highest-taxed gains first.
        lt_loss = _offset(gains, lt_loss, ["LTCG_new", "LTCG_old"])
        st_loss = _offset(gains, st_loss, ["STCG_new", "STCG_old", "LTCG_new", "LTCG_old"])

        exemption_left = ltcg_exemption(fy)
        exemption_left = _offset(gains, exemption_left, ["LTCG_new", "LTCG_old"])
        exemption_used = ltcg_exemption(fy) - exemption_left

        tax = (
            gains["STCG_old"] * OLD_RATES["STCG"]
            + gains["STCG_new"] * NEW_RATES["STCG"]
            + gains["LTCG_old"] * OLD_RATES["LTCG"]
            + gains["LTCG_new"] * NEW_RATES["LTCG"]
        )
        st_gross = sum((l.gain for l in year_lots if l.term == "STCG"), Decimal("0"))
        lt_gross = sum((l.gain for l in year_lots if l.term == "LTCG"), Decimal("0"))
        result[fy] = {
            "stcg_net": _money(st_gross),
            "ltcg_net": _money(lt_gross),
            "ltcg_exemption_used": _money(exemption_used),
            "taxable_stcg": _money(gains["STCG_old"] + gains["STCG_new"]),
            "taxable_ltcg": _money(gains["LTCG_old"] + gains["LTCG_new"]),
            "stcg_tax": _money(gains["STCG_old"] * OLD_RATES["STCG"] + gains["STCG_new"] * NEW_RATES["STCG"]),
            "ltcg_tax": _money(gains["LTCG_old"] * OLD_RATES["LTCG"] + gains["LTCG_new"] * NEW_RATES["LTCG"]),
            "estimated_tax": _money(tax),
            "unused_loss": _money(st_loss + lt_loss),
        }
    return result


def tax_report(trades: list[Trade]) -> dict:
    lots = match_lots(trades)
    return {
        "lots": [
            {
                "ticker": l.ticker,
                "quantity": str(l.quantity),
                "buy_date": l.buy_date.isoformat(),
                "sell_date": l.sell_date.isoformat(),
                "cost": str(_money(l.cost)),
                "proceeds": str(_money(l.proceeds)),
                "gain": str(_money(l.gain)),
                "term": l.term,
            }
            for l in lots
        ],
        "by_financial_year": {fy: {k: str(v) for k, v in s.items()} for fy, s in summarise(lots).items()},
        "note": "Estimate before surcharge and 4% cess. Delivery trades only. Not tax advice.",
    }
