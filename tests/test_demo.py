"""Unit tests for the demo account builder. No database needed.

Run: pytest tests/test_demo.py -v
"""
from datetime import date, datetime, timedelta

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


# --- SIP demo schedule and the start-up catch-up -----------------------------

def test_sip_demo_next_instalment_is_never_in_the_past():
    # Every reset day for two years: weekend start dates used to shift the
    # schedule and put the next instalment in the past (a double buy).
    from app.demo import SIP_DEMO_INSTALMENTS, sip_demo_schedule

    day = date(2026, 1, 1)
    for _ in range(730):
        start, days, next_due = sip_demo_schedule(day)
        assert len(days) == SIP_DEMO_INSTALMENTS
        assert days == sorted(days) and days[-1] < day
        assert next_due > day, (day, next_due)
        assert (next_due - days[-1]).days >= 25, (day, days[-1], next_due)
        assert all(d.weekday() < 5 for d in days + [next_due])
        day += timedelta(days=1)


def test_sip_demo_schedule_is_the_sip_engines_schedule():
    # The stored start date must give the same instalment days the SIP engine uses.
    from app.demo import sip_demo_schedule
    from app.services.sips import instalment_index, schedule

    for day in (date(2026, 12, 10), date(2027, 3, 5), date(2026, 8, 31)):
        start, days, next_due = sip_demo_schedule(day)
        assert schedule(start, "MONTHLY", len(days) + 1) == days + [next_due]
        assert instalment_index(start, "MONTHLY", next_due) == len(days)


def test_sip_catch_up_only_after_the_morning_run_on_weekdays():
    from app.scheduler import sip_catch_up_due

    thu = datetime(2026, 12, 10)
    assert sip_catch_up_due(thu.replace(hour=9, minute=20))
    assert sip_catch_up_due(thu.replace(hour=20, minute=45))
    assert not sip_catch_up_due(thu.replace(hour=9, minute=19))
    assert not sip_catch_up_due(datetime(2026, 12, 12, 12, 0))  # Saturday
    assert not sip_catch_up_due(datetime(2026, 12, 13, 12, 0))  # Sunday


def test_price_sync_catch_up_looks_back_to_the_last_6_pm():
    from app.scheduler import last_price_sync_time

    # After 18:00 it is today's run; before 18:00, yesterday's.
    assert last_price_sync_time(datetime(2026, 12, 10, 19, 5)) == datetime(2026, 12, 10, 18, 0)
    assert last_price_sync_time(datetime(2026, 12, 10, 18, 0)) == datetime(2026, 12, 10, 18, 0)
    assert last_price_sync_time(datetime(2026, 12, 11, 9, 30)) == datetime(2026, 12, 10, 18, 0)
    # Monday morning looks back to Sunday 18:00 (the job runs every day).
    assert last_price_sync_time(datetime(2026, 12, 14, 8, 0)) == datetime(2026, 12, 13, 18, 0)


def test_price_sync_missed_asks_for_a_run_since_the_last_6_pm(monkeypatch):
    import app.database
    from app.scheduler import price_sync_missed

    seen = {}

    def fake_query(sql, params=None, fetch=False, **kw):
        seen["since"] = params[0]
        return seen.get("rows", [])

    monkeypatch.setattr(app.database, "query", fake_query)
    now = datetime(2026, 12, 11, 9, 30)
    assert price_sync_missed(now) is True
    assert seen["since"] == datetime(2026, 12, 10, 18, 0)
    seen["rows"] = [{"?column?": 1}]
    assert price_sync_missed(now) is False
