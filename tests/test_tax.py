"""Unit tests for app/services/tax.py. No database needed.

Run: pytest tests/test_tax.py -v
"""
from datetime import date
from decimal import Decimal as D

import pytest

from app.services.tax import (
    OversellError,
    Trade,
    financial_year,
    is_long_term,
    match_lots,
    summarise,
    tax_report,
)


def buy(ticker, qty, price, day, brokerage=0, product="CNC"):
    return Trade(ticker, "BUY", D(qty), D(price), day, D(brokerage), product)


def sell(ticker, qty, price, day, brokerage=0, product="CNC"):
    return Trade(ticker, "SELL", D(qty), D(price), day, D(brokerage), product)


# ---- holding period -------------------------------------------------------

def test_sold_on_12_month_anniversary_is_short_term():
    assert not is_long_term(date(2024, 1, 10), date(2025, 1, 10))


def test_sold_one_day_after_anniversary_is_long_term():
    assert is_long_term(date(2024, 1, 10), date(2025, 1, 11))


def test_leap_day_buy_anniversary_is_28_feb():
    assert not is_long_term(date(2024, 2, 29), date(2025, 2, 28))
    assert is_long_term(date(2024, 2, 29), date(2025, 3, 1))


# ---- financial year -------------------------------------------------------

@pytest.mark.parametrize(
    "day, fy",
    [(date(2025, 3, 31), "2024-25"), (date(2025, 4, 1), "2025-26"), (date(2024, 7, 23), "2024-25")],
)
def test_financial_year_boundaries(day, fy):
    assert financial_year(day) == fy


# ---- FIFO matching ----------------------------------------------------------

def test_fifo_uses_oldest_lot_first():
    lots = match_lots([
        buy("TCS", 10, 100, date(2023, 1, 2)),
        buy("TCS", 10, 200, date(2023, 6, 1)),
        sell("TCS", 15, 300, date(2024, 1, 10)),
    ])
    assert [(l.quantity, l.buy_date, l.term) for l in lots] == [
        (D(10), date(2023, 1, 2), "LTCG"),
        (D(5), date(2023, 6, 1), "STCG"),
    ]
    assert lots[0].gain == D(2000)  # 10 x (300 - 100)
    assert lots[1].gain == D(500)   # 5 x (300 - 200)


def test_stocks_are_matched_separately():
    lots = match_lots([
        buy("TCS", 5, 100, date(2025, 1, 1)),
        buy("INFY", 5, 50, date(2025, 1, 1)),
        sell("INFY", 5, 60, date(2025, 2, 1)),
    ])
    assert len(lots) == 1 and lots[0].ticker == "INFY" and lots[0].gain == D(50)


def test_overselling_raises():
    with pytest.raises(OversellError):
        match_lots([buy("TCS", 5, 100, date(2025, 1, 1)), sell("TCS", 6, 110, date(2025, 2, 1))])


def test_sell_before_any_buy_raises():
    with pytest.raises(OversellError):
        match_lots([sell("TCS", 1, 110, date(2025, 1, 1)), buy("TCS", 1, 100, date(2025, 2, 1))])


def test_same_day_buy_then_sell_is_matched():
    lots = match_lots([sell("TCS", 1, 110, date(2025, 1, 1)), buy("TCS", 1, 100, date(2025, 1, 1))])
    assert lots[0].gain == D(10)


def test_intraday_trades_are_excluded():
    lots = match_lots([
        buy("TCS", 5, 100, date(2025, 1, 1), product="MIS"),
        sell("TCS", 5, 120, date(2025, 1, 1), product="MIS"),
    ])
    assert lots == []


def test_brokerage_reduces_gain_on_both_sides():
    lots = match_lots([
        buy("TCS", 10, 100, date(2025, 1, 1), brokerage=20),
        sell("TCS", 10, 110, date(2025, 2, 1), brokerage=20),
    ])
    assert lots[0].gain == D(60)  # 100 gain - 20 - 20


def test_partial_sells_split_brokerage_by_quantity():
    lots = match_lots([
        buy("TCS", 10, 100, date(2025, 1, 1), brokerage=10),
        sell("TCS", 4, 110, date(2025, 2, 1)),
    ])
    assert lots[0].cost == D(404)  # 4 x 100 + 4/10 of 10


# ---- rates, cut-over and exemption ------------------------------------------

def _tax(trades):
    return summarise(match_lots(trades))


def test_stcg_before_cutover_is_15_percent():
    s = _tax([buy("TCS", 10, 100, date(2024, 5, 1)), sell("TCS", 10, 200, date(2024, 7, 22))])
    assert s["2024-25"]["stcg_tax"] == D("150.00")


def test_stcg_on_cutover_day_is_20_percent():
    s = _tax([buy("TCS", 10, 100, date(2024, 5, 1)), sell("TCS", 10, 200, date(2024, 7, 23))])
    assert s["2024-25"]["stcg_tax"] == D("200.00")


def test_ltcg_above_exemption_taxed_at_12_5_percent():
    # 2,00,000 gain - 1,25,000 exemption = 75,000 x 12.5% = 9,375
    s = _tax([buy("TCS", 1000, 100, date(2024, 1, 1)), sell("TCS", 1000, 300, date(2025, 6, 1))])
    fy = s["2025-26"]
    assert fy["ltcg_exemption_used"] == D("125000.00")
    assert fy["taxable_ltcg"] == D("75000.00")
    assert fy["ltcg_tax"] == D("9375.00")


def test_ltcg_below_exemption_is_tax_free():
    s = _tax([buy("TCS", 1000, 100, date(2024, 1, 1)), sell("TCS", 1000, 220, date(2025, 6, 1))])
    assert s["2025-26"]["ltcg_tax"] == D("0.00")
    assert s["2025-26"]["ltcg_exemption_used"] == D("120000.00")


def test_ltcg_exactly_at_exemption_is_tax_free():
    s = _tax([buy("TCS", 1000, 100, date(2024, 1, 1)), sell("TCS", 1000, 225, date(2025, 6, 1))])
    assert s["2025-26"]["ltcg_tax"] == D("0.00")


def test_old_financial_year_uses_1_lakh_exemption_and_10_percent():
    # FY 2023-24: 1,50,000 gain - 1,00,000 = 50,000 x 10% = 5,000
    s = _tax([buy("TCS", 1000, 100, date(2022, 1, 1)), sell("TCS", 1000, 250, date(2023, 6, 1))])
    assert s["2023-24"]["ltcg_tax"] == D("5000.00")


def test_fy_2024_25_sale_before_cutover_gets_1_25_lakh_exemption():
    # The Rs 1,25,000 limit covers the whole of FY 2024-25, even sales before
    # 23 July 2024 (taxed at the old 10%). Under a Rs 1,00,000 limit this would
    # owe Rs 2,000.
    s = _tax([buy("TCS", 1000, 100, date(2023, 1, 2)), sell("TCS", 1000, 220, date(2024, 6, 3))])
    fy = s["2024-25"]
    assert fy["ltcg_exemption_used"] == D("120000.00")
    assert fy["ltcg_tax"] == D("0.00")


def test_fy_2024_25_shares_one_exemption_across_the_cutover():
    # 1,00,000 sold before 23 July (10%) + 1,00,000 after (12.5%), one Rs 1,25,000
    # limit for the year, used first on the gain taxed at 12.5%:
    # the other 25,000 of it covers part of the old-rate gain, so 75,000 x 10% = 7,500.
    s = _tax([
        buy("TCS", 1000, 100, date(2023, 1, 2)),
        buy("INFY", 1000, 100, date(2023, 1, 2)),
        sell("TCS", 1000, 200, date(2024, 6, 3)),   # LTCG 1,00,000, old rate
        sell("INFY", 1000, 200, date(2024, 9, 2)),  # LTCG 1,00,000, new rate
    ])
    fy = s["2024-25"]
    assert fy["ltcg_exemption_used"] == D("125000.00")
    assert fy["taxable_ltcg"] == D("75000.00")
    assert fy["ltcg_tax"] == D("7500.00")


def test_exemption_is_shared_across_stocks_in_a_year():
    s = _tax([
        buy("TCS", 1000, 100, date(2024, 1, 1)),
        buy("INFY", 1000, 100, date(2024, 1, 1)),
        sell("TCS", 1000, 200, date(2025, 6, 1)),   # 1,00,000
        sell("INFY", 1000, 200, date(2025, 7, 1)),  # 1,00,000
    ])
    assert s["2025-26"]["taxable_ltcg"] == D("75000.00")


def test_exemption_resets_each_financial_year():
    s = _tax([
        buy("TCS", 2000, 100, date(2023, 1, 1)),
        sell("TCS", 1000, 200, date(2025, 3, 1)),  # FY 2024-25, 1,00,000
        sell("TCS", 1000, 200, date(2025, 4, 1)),  # FY 2025-26, 1,00,000
    ])
    assert s["2024-25"]["ltcg_tax"] == D("0.00")
    assert s["2025-26"]["ltcg_tax"] == D("0.00")


# ---- losses -------------------------------------------------------------------

def test_short_term_loss_offsets_long_term_gain():
    s = _tax([
        buy("TCS", 1000, 100, date(2024, 1, 1)),
        sell("TCS", 1000, 400, date(2025, 6, 1)),   # LTCG 3,00,000
        buy("INFY", 1000, 200, date(2025, 5, 1)),
        sell("INFY", 1000, 150, date(2025, 6, 2)),  # STCL 50,000
    ])
    fy = s["2025-26"]
    assert fy["taxable_ltcg"] == D("125000.00")  # 3,00,000 - 50,000 - 1,25,000
    assert fy["ltcg_tax"] == D("15625.00")


def test_long_term_loss_does_not_offset_short_term_gain():
    s = _tax([
        buy("TCS", 100, 100, date(2025, 5, 1)),
        sell("TCS", 100, 200, date(2025, 6, 1)),    # STCG 10,000
        buy("INFY", 100, 300, date(2024, 1, 1)),
        sell("INFY", 100, 200, date(2025, 6, 1)),   # LTCL 10,000
    ])
    fy = s["2025-26"]
    assert fy["stcg_tax"] == D("2000.00")
    assert fy["unused_loss"] == D("10000.00")


def test_net_figures_include_losses():
    s = _tax([
        buy("TCS", 10, 100, date(2025, 5, 1)),
        sell("TCS", 10, 90, date(2025, 6, 1)),
    ])
    assert s["2025-26"]["stcg_net"] == D("-100.00")
    assert s["2025-26"]["estimated_tax"] == D("0.00")


def test_report_is_json_friendly():
    report = tax_report([buy("TCS", 1, 100, date(2025, 1, 1)), sell("TCS", 1, 110, date(2025, 2, 1))])
    assert report["lots"][0]["gain"] == "10.00"
    assert report["by_financial_year"]["2024-25"]["stcg_tax"] == "2.00"
