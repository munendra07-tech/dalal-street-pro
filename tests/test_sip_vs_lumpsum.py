"""SIP vs lump sum: the pure calculation, then the API (needs the seeded database)."""
import uuid
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security import limiter
from app.services.sip_vs_lumpsum import compare

START, TODAY = date(2024, 1, 1), date(2025, 1, 1)


def closes(prices_by_month):
    """Daily closes where each calendar month has one flat price."""
    days = pd.bdate_range(START, TODAY)
    return pd.Series([prices_by_month(d) for d in days], index=days, dtype="float64")


def test_both_strategies_put_in_the_same_money():
    r = compare(closes(lambda d: 100.0), 5000, START, TODAY)
    assert r["instalments"] == 13  # 1 Jan 2024 to 1 Jan 2025 inclusive
    assert r["sip"]["invested"] == r["lump_sum"]["invested"] == 65000


def test_flat_price_both_lose_only_the_charges():
    r = compare(closes(lambda d: 100.0), 5000, START, TODAY)
    for k in ("sip", "lump_sum"):
        s = r[k]
        assert s["charges"] > 0
        assert s["final_value"] == pytest.approx(s["invested"] - s["charges"], abs=0.01)
    # Paying charges 13 times costs a little more than once, but percentage charges dominate.
    assert r["sip"]["charges"] >= r["lump_sum"]["charges"]


def test_rising_market_favours_lump_sum():
    r = compare(closes(lambda d: 100.0 + 10 * (d.month - 1) + 120 * (d.year - 2024)), 5000, START, TODAY)
    assert r["ahead"] == "Lump sum"
    assert r["lump_sum"]["final_value"] > r["sip"]["final_value"]


def test_dip_then_recovery_favours_sip():
    # Falls to half mid-year and recovers to the start price: the SIP bought cheap shares.
    def price(d):
        m = (d.year - 2024) * 12 + d.month - 1  # 0..12
        return 100.0 - 50 * (1 - abs(m - 6) / 6)
    r = compare(closes(price), 5000, START, TODAY)
    assert r["ahead"] == "SIP"
    assert r["sip"]["xirr_pct"] > 0
    assert r["lump_sum"]["gain"] < 0  # back where it started, minus charges


def test_whole_shares_and_leftover_cash_are_kept():
    r = compare(closes(lambda d: 3000.0), 5000, START, TODAY)  # one share per month, ~2,000 left over
    sip = r["sip"]
    assert sip["units"] == int(sip["units"])
    assert sip["cash_left"] >= 0
    # Leftover cash rolls over, so the SIP ends up with more than one share per instalment.
    assert sip["units"] > r["instalments"]
    assert sip["final_value"] == pytest.approx(sip["units"] * 3000 + sip["cash_left"], abs=0.01)


def test_amount_too_small_for_one_share_still_buys_once_cash_builds_up():
    r = compare(closes(lambda d: 2000.0), 500, START, TODAY)
    assert r["sip"]["units"] >= 2


def test_series_ends_today_and_is_cumulative():
    r = compare(closes(lambda d: 100.0), 5000, START, TODAY)
    s = r["series"]
    assert s[-1]["date"] == TODAY.isoformat()
    assert [p["invested_sip"] for p in s] == sorted(p["invested_sip"] for p in s)


def test_index_comparison_has_no_charges_and_fractional_units():
    idx = closes(lambda d: 333.0)
    r = compare(closes(lambda d: 100.0), 5000, START, TODAY, idx)
    n = r["nifty50"]
    assert n["sip"]["charges"] == 0 and n["lump_sum"]["charges"] == 0
    assert n["lump_sum"]["final_value"] == pytest.approx(65000, abs=0.01)


@pytest.mark.parametrize("amount", [100, 5_000_000])
def test_amount_limits(amount):
    with pytest.raises(ValueError):
        compare(closes(lambda d: 100.0), amount, START, TODAY)


def test_too_little_history():
    short = closes(lambda d: 100.0).loc["2024-12-20":]
    with pytest.raises(ValueError):
        compare(short, 5000, START, TODAY)


# ---- API -------------------------------------------------------------------------

@pytest.fixture
def signed_in():
    limiter.reset()
    client = TestClient(app)
    name = "t_" + uuid.uuid4().hex[:10]
    r = client.post("/auth/register", json={"username": name, "email": f"{name}@example.com",
                                             "password": "Quiet-Harbor-2031"})
    assert r.status_code == 201, r.text
    yield client
    limiter.reset()


def test_api_needs_sign_in():
    assert TestClient(app).get("/analytics/sip-vs-lumpsum?ticker=RELIANCE").status_code == 401


def test_api_compares_a_stock(signed_in):
    r = signed_in.get("/analytics/sip-vs-lumpsum?ticker=reliance&amount=5000&years=3")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ticker"] == "RELIANCE"
    assert body["sip"]["invested"] == body["lump_sum"]["invested"]
    assert body["nifty50"] is not None
    assert len(body["series"]) >= 36


@pytest.mark.parametrize("query", ["ticker=RELIANCE&years=2", "ticker=RELIANCE&amount=10",
                                   "ticker=NIFTY50", "ticker=NOPE123"])
def test_api_rejects_bad_input(signed_in, query):
    assert signed_in.get(f"/analytics/sip-vs-lumpsum?{query}").status_code in (404, 422)
