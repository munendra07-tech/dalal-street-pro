"""Unit tests for charges, XIRR, SIP schedules and order fills. No database needed.

Run: pytest tests/test_money.py -v
"""
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.services.charges import compute_charges
from app.services.returns import summarise, xirr
from app.services.sips import due_date, instalment_index, schedule, trading_day
from app.services.trading import TradeError, fill_price


# ---- charges (Zerodha equity schedule, Dec 2026) -----------------------------------

def test_delivery_buy_charges():
    c = compute_charges("BUY", "CNC", 100, 1000)  # Rs 1,00,000
    assert c.brokerage == 0
    assert c.stt == D("100.00")        # 0.1%
    assert c.exchange == D("3.07")     # 0.00307%
    assert c.sebi == D("0.10")         # Rs 10 per crore
    assert c.stamp == D("15.00")       # 0.015% on buy
    assert c.gst == D("0.57")          # 18% of (3.07 + 0.10)
    assert c.dp == 0
    assert c.total == D("118.74")


def test_delivery_sell_has_dp_charge_and_no_stamp_duty():
    c = compute_charges("SELL", "CNC", 100, 1000)
    assert c.stamp == 0 and c.dp == D("15.34") and c.stt == D("100.00")


def test_intraday_charges():
    buy = compute_charges("BUY", "MIS", 100, 1000)
    sell = compute_charges("SELL", "MIS", 100, 1000)
    assert buy.brokerage == D("20.00")  # 0.03% = 30, capped at 20
    assert buy.stt == 0 and sell.stt == D("25.00")  # 0.025% on sell only
    assert buy.stamp == D("3.00")  # 0.003% on buy
    assert sell.dp == 0


def test_small_intraday_order_pays_percentage_brokerage():
    assert compute_charges("BUY", "MIS", 10, 100).brokerage == D("0.30")  # 0.03% of 1,000


def test_stt_is_not_tax_deductible():
    c = compute_charges("SELL", "CNC", 100, 1000)
    assert c.tax_deductible == c.total - c.stt


def test_bad_side_is_rejected():
    with pytest.raises(ValueError):
        compute_charges("HOLD", "CNC", 1, 1)


# ---- XIRR -------------------------------------------------------------------------------

def test_xirr_one_year_ten_percent():
    assert xirr([(date(2024, 1, 1), -1000), (date(2025, 1, 1), 1100)]) == pytest.approx(0.0997, abs=1e-3)  # 366-day year


def test_xirr_matches_spreadsheet_example():
    # The standard spreadsheet XIRR example: about 37.34%.
    flows = [(date(2008, 1, 1), -10000), (date(2008, 3, 1), 2750), (date(2008, 10, 30), 4250),
             (date(2009, 2, 15), 3250), (date(2009, 4, 1), 2750)]
    assert xirr(flows) == pytest.approx(0.3734, abs=1e-3)


def test_xirr_loss():
    assert xirr([(date(2024, 1, 1), -1000), (date(2025, 1, 1), 800)]) < 0


def test_xirr_needs_money_in_and_out():
    assert xirr([(date(2024, 1, 1), -1000)]) is None
    assert xirr([(date(2024, 1, 1), 1000), (date(2025, 1, 1), 1000)]) is None


def test_monthly_sip_flat_price_has_zero_xirr():
    flows = [(due_date(date(2024, 1, 10), "MONTHLY", n), -1000) for n in range(12)]
    assert xirr(flows + [(date(2025, 1, 10), 12000)]) == pytest.approx(0.0, abs=1e-6)


def test_summary_hides_xirr_for_short_histories():
    today = date(2026, 12, 9)
    s = summarise([(today - timedelta(days=10), -1000)], 1100, today)
    assert s["xirr_pct"] is None and s["gain"] == 100 and s["gain_pct"] == 10


# ---- SIP schedule -------------------------------------------------------------------------

def test_monthly_dates_dont_drift_after_short_months():
    start = date(2025, 1, 31)
    assert [due_date(start, "MONTHLY", n) for n in range(4)] == [
        date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 31), date(2025, 4, 30)]


def test_weekend_due_dates_move_to_monday():
    assert trading_day(date(2026, 12, 12)) == date(2026, 12, 14)  # Saturday -> Monday


def test_quarterly_and_weekly():
    assert due_date(date(2025, 1, 15), "QUARTERLY", 2) == date(2025, 7, 15)
    assert due_date(date(2025, 1, 15), "WEEKLY", 3) == date(2025, 2, 5)


def test_daily_sip_skips_weekends():
    days = schedule(date(2026, 12, 11), "DAILY", 3)  # Friday
    assert days == [date(2026, 12, 11), date(2026, 12, 14), date(2026, 12, 15)]


def test_instalment_index():
    start = date(2025, 3, 5)  # a Wednesday
    assert instalment_index(start, "MONTHLY", start) == 0
    assert instalment_index(start, "MONTHLY", date(2025, 3, 6)) == 1
    assert instalment_index(start, "MONTHLY", date(2025, 6, 5)) == 3


def test_weekend_start_is_instalment_zero_on_monday():
    assert instalment_index(date(2025, 1, 5), "MONTHLY", date(2025, 1, 6)) == 0  # Sunday start, paid Monday


def test_negative_months_go_back():
    assert due_date(date(2026, 11, 29), "MONTHLY", -35) == date(2023, 12, 29)


# ---- order fills ---------------------------------------------------------------------------

def test_market_order_fills_at_market_price_whatever_the_client_says():
    assert fill_price("BUY", "MARKET", 500.0, 1.0) == 500.0


@pytest.mark.parametrize("side, limit, ok", [("BUY", 510, True), ("BUY", 490, False), ("SELL", 490, True), ("SELL", 510, False)])
def test_limit_orders_fill_only_when_marketable(side, limit, ok):
    if ok:
        assert fill_price(side, "LIMIT", 500.0, limit) == 500.0
    else:
        with pytest.raises(TradeError):
            fill_price(side, "LIMIT", 500.0, limit)


@pytest.mark.parametrize("order_type", ["SL", "SL-M"])
def test_stop_loss_is_not_supported_yet(order_type):
    with pytest.raises(TradeError, match="Stop-loss"):
        fill_price("SELL", order_type, 500.0, None)
