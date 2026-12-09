"""Unit tests for the market-data providers. No database or network needed.

Run: pytest tests/test_providers.py -v
"""
from datetime import date, datetime

import pandas as pd
import pytest

from app.providers import ProviderError, get_provider, normalize_symbol, provider_name
from app.providers import _build
from app.providers.base import HISTORY_COLUMNS, IST, UnknownSymbolError
from app.providers.fake import FakeProvider
from app.providers.fyers import FyersProvider, from_fyers, load_token, save_token, to_fyers
from app.providers.universe import UNIVERSE
from scripts.fyers_login import extract_auth_code


def at(y, m, d, hh=12, mm=0, ss=0):
    return FakeProvider(clock=lambda: datetime(y, m, d, hh, mm, ss, tzinfo=IST))


# ---- symbols ------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw, expected",
    [("reliance", "RELIANCE"), ("RELIANCE.NS", "RELIANCE"), ("TCS.BO", "TCS"), ("^NSEI", "NIFTY50"),
     ("NSE:SBIN-EQ", "SBIN"), ("NSE:NIFTY50-INDEX", "NIFTY50"), (" m&m ", "M&M")],
)
def test_normalize_symbol(raw, expected):
    assert normalize_symbol(raw) == expected


def test_fyers_symbol_round_trip():
    assert to_fyers("RELIANCE.NS") == "NSE:RELIANCE-EQ"
    assert to_fyers("^NSEI") == "NSE:NIFTY50-INDEX"
    assert from_fyers("NSE:RELIANCE-EQ") == "RELIANCE"


# ---- provider switch ------------------------------------------------------------

def test_default_provider_is_fake(monkeypatch):
    monkeypatch.delenv("DATA_PROVIDER", raising=False)
    assert provider_name() == "fake"
    assert get_provider().simulated


def test_unknown_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("DATA_PROVIDER", "zerodha")
    with pytest.raises(ProviderError):
        provider_name()


def test_fyers_without_login_gives_a_clear_message(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_PROVIDER", "fyers")
    monkeypatch.setattr("app.providers.fyers.TOKEN_FILE", tmp_path / "missing.json")
    _build.cache_clear()
    with pytest.raises(ProviderError, match="fyers_login"):
        get_provider()
    _build.cache_clear()


# ---- simulated market -----------------------------------------------------------

def test_universe_has_50_unique_stocks():
    assert len({s.symbol for s in UNIVERSE}) == 50


def test_history_has_yfinance_shape():
    df = at(2026, 12, 8).get_history_period("RELIANCE", "1y")
    assert list(df.columns) == HISTORY_COLUMNS
    assert df.index.name == "Date" and df.index.tz is None
    assert df.index.is_monotonic_increasing
    assert (df.index.dayofweek < 5).all()
    assert ((df["High"] >= df[["Open", "Close"]].max(axis=1)) & (df["Low"] <= df[["Open", "Close"]].min(axis=1))).all()
    assert 240 <= len(df) <= 265


def test_prices_are_the_same_every_run_and_every_day():
    a = at(2025, 1, 10, 16).get_history("TCS", date(2024, 1, 1), date(2024, 12, 31))
    b = at(2026, 12, 8, 16).get_history("TCS", date(2024, 1, 1), date(2024, 12, 31))
    pd.testing.assert_frame_equal(a, b)


def test_price_moves_during_market_hours():
    p1 = at(2026, 12, 8, 11, 0, 0).get_quote("INFY").price
    p2 = at(2026, 12, 8, 11, 0, 30).get_quote("INFY").price
    assert p1 != p2


def test_quote_before_open_is_yesterdays_close():
    q = at(2026, 12, 8, 8, 0).get_quote("INFY")
    yesterday = at(2026, 12, 8, 16).get_history("INFY", date(2026, 12, 7), date(2026, 12, 7))["Close"].iloc[-1]
    assert q.price == yesterday
    assert q.as_of.date() == date(2026, 12, 8)


def test_quote_after_close_matches_the_daily_bar():
    p = at(2026, 12, 8, 16)
    assert p.get_quote("INFY").price == p.get_history("INFY", date(2026, 12, 8))["Close"].iloc[-1]


def test_intraday_bar_stays_inside_the_days_range():
    full = at(2026, 12, 8, 16).get_history("SBIN", date(2026, 12, 8)).iloc[-1]
    q = at(2026, 12, 8, 13, 7).get_quote("SBIN")
    assert full["Low"] * 0.97 <= q.price <= full["High"] * 1.03
    assert q.low <= q.price <= q.high


def test_weekend_quote_is_fridays_close():
    p = at(2026, 12, 12, 11)  # Saturday
    q = p.get_quote("TCS")
    friday = p.get_history("TCS", date(2026, 12, 11), date(2026, 12, 11))["Close"].iloc[-1]
    assert q.price == friday


def test_nifty_index_and_the_2020_crash():
    s = at(2026, 12, 8, 16).get_history("^NSEI", date(2020, 2, 1), date(2020, 4, 30))["Close"]
    assert s.min() < s.iloc[0] * 0.85  # a real drawdown in March 2020


def test_unknown_symbol():
    p = at(2026, 12, 8)
    assert p.get_quotes(["NOTREAL"]) == {}
    assert p.get_history("NOTREAL", date(2026, 1, 1)).empty
    with pytest.raises(UnknownSymbolError):
        p.get_quote("NOTREAL")


def test_batch_quotes_cover_every_stock():
    quotes = at(2026, 12, 8, 11).get_quotes([s.symbol for s in UNIVERSE] + ["NIFTY50"])
    assert len(quotes) == 51
    assert all(q.price > 0 and q.prev_close > 0 for q in quotes.values())


def test_fundamentals_are_illustrative_and_labelled():
    f = at(2026, 12, 8).get_fundamentals("TCS")
    assert f["pe_ratio"] > 0 and f["source"] == "Simulated market"


# ---- Fyers adapter (with a stand-in for the Fyers SDK client) ----------------------

class FakeFyersClient:
    def __init__(self):
        self.history_calls = []

    def quotes(self, data):
        syms = data["symbols"].split(",")
        return {"s": "ok", "d": [
            {"n": s, "s": "ok", "v": {"lp": 101.5, "open_price": 100, "high_price": 102, "low_price": 99,
                                      "prev_close_price": 100, "volume": 12345, "tt": 1765180800}}
            for s in syms if s != "NSE:BAD-EQ"
        ]}

    def history(self, data):
        self.history_calls.append((data["range_from"], data["range_to"]))
        start = pd.Timestamp(data["range_from"], tz="Asia/Kolkata")
        candles = [[int((start + pd.Timedelta(days=i)).timestamp()), 10 + i, 11 + i, 9 + i, 10.5 + i, 1000] for i in range(3)]
        return {"s": "ok", "candles": candles}


def test_fyers_quotes_are_mapped():
    q = FyersProvider(FakeFyersClient()).get_quotes(["RELIANCE", "BAD"])
    assert set(q) == {"RELIANCE"}
    assert q["RELIANCE"].price == 101.5 and q["RELIANCE"].change_pct == 1.5


def test_fyers_quotes_are_batched_by_50():
    client = FakeFyersClient()
    calls = []
    original = client.quotes
    client.quotes = lambda data: calls.append(data) or original(data)
    FyersProvider(client).get_quotes([s.symbol for s in UNIVERSE] + ["NIFTY50"])
    assert len(calls) == 2


def test_fyers_history_is_fetched_a_year_at_a_time():
    client = FakeFyersClient()
    df = FyersProvider(client).get_history("TCS", date(2022, 1, 1), date(2024, 12, 31))
    assert len(client.history_calls) == 3
    assert list(df.columns) == HISTORY_COLUMNS and df.index.name == "Date" and df.index.tz is None
    assert df.index[0] == pd.Timestamp("2022-01-01")


def test_fyers_error_is_reported():
    class Broken(FakeFyersClient):
        def quotes(self, data):
            return {"s": "error", "message": "invalid token"}

    with pytest.raises(ProviderError, match="invalid token"):
        FyersProvider(Broken()).get_quotes(["TCS"])


def test_fyers_token_expires_with_the_day(tmp_path, monkeypatch):
    path = tmp_path / "token.json"
    save_token("abc", "APP-100", path)
    assert load_token(path)["access_token"] == "abc"
    path.write_text(path.read_text().replace('"date": "', '"date": "1999-01-01", "old": "'))
    with pytest.raises(ProviderError, match="expired"):
        load_token(path)


@pytest.mark.parametrize(
    "pasted",
    ["http://127.0.0.1:8000/fyers/callback?s=ok&code=200&auth_code=XYZ123&state=None", "XYZ123", "  XYZ123\n"],
)
def test_login_helper_reads_the_auth_code(pasted):
    assert extract_auth_code(pasted) == "XYZ123"
