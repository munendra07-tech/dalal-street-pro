"""Unit tests for the demo account builder. No database needed.

Run: pytest tests/test_demo.py -v
"""
from datetime import date

import pytest

from app.demo import PROFILES, build_trades, charges, holdings_from_trades
from app.services.tax import Trade, match_lots, summarise

TODAY = date(2026, 12, 8)


@pytest.mark.parametrize("profile", list(PROFILES))
def test_trades_never_sell_more_than_held(profile):
    trades = build_trades(profile, TODAY)
    lots = match_lots([Trade(t.ticker, t.side, t.quantity, t.price, t.day) for t in trades])  # raises if oversold
    assert lots or profile != "trader"


@pytest.mark.parametrize("profile", list(PROFILES))
def test_trades_are_in_the_past_on_weekdays(profile):
    for t in build_trades(profile, TODAY):
        assert t.day <= TODAY and t.day.weekday() < 5 and t.quantity > 0 and t.price > 0


@pytest.mark.parametrize("profile", list(PROFILES))
def test_build_is_deterministic(profile):
    assert build_trades(profile, TODAY) == build_trades(profile, TODAY)


@pytest.mark.parametrize("profile", list(PROFILES))
def test_demo_fits_inside_starting_cash(profile):
    trades = build_trades(profile, TODAY)
    spent = sum(t.quantity * t.price * (1 if t.side == "BUY" else -1) for t in trades)
    assert spent < PROFILES[profile].cash


def test_every_profile_shows_tax_this_financial_year():
    for profile in PROFILES:
        lots = match_lots([Trade(t.ticker, t.side, t.quantity, t.price, t.day) for t in build_trades(profile, TODAY)])
        assert "2026-27" in summarise(lots), profile


def test_investor_has_long_term_gains_and_trader_short_term():
    def terms(profile):
        lots = match_lots([Trade(t.ticker, t.side, t.quantity, t.price, t.day) for t in build_trades(profile, TODAY)])
        return {l.term for l in lots}

    assert "LTCG" in terms("investor")
    assert terms("trader") == {"STCG"}


def test_holdings_match_fifo_remainder():
    from app.demo import DemoTrade

    trades = [
        DemoTrade("TCS", "BUY", 10, 100.0, date(2024, 1, 1)),
        DemoTrade("TCS", "BUY", 10, 200.0, date(2024, 6, 1)),
        DemoTrade("TCS", "SELL", 15, 300.0, date(2025, 1, 1)),
        DemoTrade("INFY", "BUY", 5, 50.0, date(2024, 1, 1)),
        DemoTrade("INFY", "SELL", 5, 60.0, date(2024, 2, 1)),
    ]
    assert holdings_from_trades(trades) == {"TCS": (5, 200.0)}


def test_demo_uses_real_delivery_charges():
    c = charges("BUY", 100, 100.0)  # Rs 10,000 delivery buy
    assert float(c.brokerage) == 0 and float(c.stt) == 10.0 and float(c.stamp) == 1.5
