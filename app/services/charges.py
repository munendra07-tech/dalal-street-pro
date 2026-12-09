"""Trading charges for NSE equity, modelled on a zero-brokerage discount broker.

Rates follow Zerodha's published equity schedule (https://zerodha.com/charges),
checked 9 December 2026. Brokers and exchanges change these; update RATES and
RATES_AS_OF together.

                      Delivery (CNC)              Intraday (MIS)
    Brokerage         0                           0.03% or Rs 20 per order, lower
    STT               0.1% on buy and sell        0.025% on sell
    Exchange (NSE)    0.00307%                    0.00307%
    SEBI fee          Rs 10 per crore             Rs 10 per crore
    Stamp duty        0.015% on buy               0.003% on buy
    GST               18% of (brokerage + exchange + SEBI)
    DP charge         Rs 15.34 per stock sold     none

For income tax, every charge except STT counts as a cost of the transfer.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import ROUND_HALF_UP, Decimal

RATES_AS_OF = "2026-12-09"
RATES_SOURCE = "https://zerodha.com/charges"

D = Decimal
RATES = {
    "intraday_brokerage_pct": D("0.0003"),
    "intraday_brokerage_cap": D("20"),
    "stt_delivery_pct": D("0.001"),
    "stt_intraday_sell_pct": D("0.00025"),
    "nse_txn_pct": D("0.0000307"),
    "sebi_per_crore": D("10"),
    "stamp_delivery_buy_pct": D("0.00015"),
    "stamp_intraday_buy_pct": D("0.00003"),
    "gst_pct": D("0.18"),
    "dp_per_sell": D("15.34"),  # already includes GST
}
CRORE = D("10000000")


def _r(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Charges:
    brokerage: Decimal
    stt: Decimal
    exchange: Decimal
    sebi: Decimal
    stamp: Decimal
    gst: Decimal
    dp: Decimal

    @property
    def total(self) -> Decimal:
        return self.brokerage + self.stt + self.exchange + self.sebi + self.stamp + self.gst + self.dp

    @property
    def tax_deductible(self) -> Decimal:
        """Charges that count as transfer costs for capital gains (everything but STT)."""
        return self.total - self.stt

    def to_dict(self) -> dict:
        d = {k: float(v) for k, v in asdict(self).items()}
        d["total"] = float(self.total)
        return d


def compute_charges(side: str, product: str, quantity, price) -> Charges:
    """Charges for one executed order. side: BUY/SELL. product: CNC (delivery) or MIS/NRML (intraday)."""
    side, product = side.upper(), product.upper()
    if side not in ("BUY", "SELL"):
        raise ValueError(f"side must be BUY or SELL, not {side}")
    value = D(str(quantity)) * D(str(price))
    delivery = product == "CNC"

    brokerage = D("0") if delivery else min(value * RATES["intraday_brokerage_pct"], RATES["intraday_brokerage_cap"])
    if delivery:
        stt = value * RATES["stt_delivery_pct"]
    else:
        stt = value * RATES["stt_intraday_sell_pct"] if side == "SELL" else D("0")
    exchange = value * RATES["nse_txn_pct"]
    sebi = value * RATES["sebi_per_crore"] / CRORE
    if side == "BUY":
        stamp = value * (RATES["stamp_delivery_buy_pct"] if delivery else RATES["stamp_intraday_buy_pct"])
    else:
        stamp = D("0")
    gst = (brokerage + exchange + sebi) * RATES["gst_pct"]
    dp = RATES["dp_per_sell"] if (delivery and side == "SELL") else D("0")

    return Charges(*(_r(x) for x in (brokerage, stt, exchange, sebi, stamp, gst, dp)))
