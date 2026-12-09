"""Trading, SIP and returns tests against the database.

Needs the seeded database and sql/07, sql/08 migrations.
Run: pytest tests/test_trading.py -v
"""
import threading
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.database import query
from app.main import app
from app.providers import get_provider
from app.providers.base import now_ist
from app.security import limiter
from app.services.sips import run_due_sips
from app.services.trading import TradeError, place_trade


@pytest.fixture(autouse=True)
def _fresh_limits():
    limiter.reset()


def account(cash=1_000_000):
    c = TestClient(app)
    name = "tr_" + uuid.uuid4().hex[:10]
    r = c.post("/auth/register", json={"username": name, "email": f"{name}@example.com",
                                       "password": "Quiet-Harbor-2031", "starting_balance": cash})
    assert r.status_code == 201, r.text
    body = r.json()
    c.headers["X-CSRF-Token"] = c.cookies.get("dsp_csrf")
    return c, body["user_id"], body["portfolios"][0]["portfolio_id"]


def trade(c, pid, **kw):
    return c.post(f"/portfolio/{pid}/trade", json={"ticker": "ITC", "trade_type": "BUY", "quantity": 1, **kw})


def cash(uid):
    return float(query("SELECT balance FROM users WHERE user_id=%s", (uid,), fetch=True)[0]["balance"])


def test_market_buy_uses_live_price_and_takes_cash_with_charges():
    c, uid, pid = account()
    r = trade(c, pid, quantity=10, price=0.01)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["price"] == get_provider().get_quote("ITC").price
    assert cash(uid) == pytest.approx(1_000_000 - body["value"] - body["total_charges"], abs=0.01)
    row = query("SELECT total_charges, stamp_duty, stt FROM trades WHERE trade_id=%s", (body["trade_id"],), fetch=True)[0]
    assert float(row["total_charges"]) == body["total_charges"] and float(row["stamp_duty"]) > 0


def test_sell_returns_cash_after_charges():
    c, uid, pid = account()
    trade(c, pid, quantity=10)
    before = cash(uid)
    body = trade(c, pid, trade_type="SELL", quantity=4).json()
    assert body["charges"]["dp"] == 15.34
    assert cash(uid) == pytest.approx(before + body["value"] - body["total_charges"], abs=0.01)


def test_cannot_spend_more_cash_than_you_have():
    c, uid, pid = account(cash=1000)
    r = trade(c, pid, ticker="MARUTI", quantity=1)
    assert r.status_code == 400 and "Not enough cash" in r.json()["detail"]
    assert cash(uid) == 1000


def test_quantity_must_be_whole():
    c, _, pid = account()
    assert trade(c, pid, quantity=1.5).status_code == 422


def test_two_sells_at_once_cannot_sell_the_same_shares():
    c, uid, pid = account()
    trade(c, pid, quantity=10)
    results = []

    def sell():
        try:
            place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="SELL", quantity=10,
                        market_price=get_provider().get_quote("ITC").price)
            results.append("sold")
        except TradeError:
            results.append("refused")

    threads = [threading.Thread(target=sell) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["refused", "refused", "refused", "sold"]
    assert query("SELECT COUNT(*) n FROM holdings WHERE portfolio_id=%s", (pid,), fetch=True)[0]["n"] == 0


def test_two_buys_at_once_cannot_overspend():
    c, uid, pid = account(cash=10_000)
    price = get_provider().get_quote("ITC").price
    qty = int(7_000 // price)  # each buy fits alone, two together don't
    results = []

    def buy():
        try:
            place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=qty, market_price=price)
            results.append("bought")
        except TradeError:
            results.append("refused")

    threads = [threading.Thread(target=buy) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("bought") == 1
    assert cash(uid) >= 0


def test_charge_preview_matches_the_fill():
    c, _, pid = account()
    preview = c.get("/portfolio/charges/preview?ticker=TCS&quantity=3").json()
    fill = trade(c, pid, ticker="TCS", quantity=3).json()
    assert preview["total_charges"] == fill["total_charges"]


def test_sip_cannot_start_in_the_past():
    c, _, pid = account()
    r = c.post(f"/portfolio/{pid}/sip", json={"ticker": "ITC", "amount": 2000, "start_date": "2024-01-01"})
    assert r.status_code == 422


def test_sip_runs_once_per_instalment():
    c, uid, pid = account()
    today = now_ist().date()
    r = c.post(f"/portfolio/{pid}/sip", json={"ticker": "ITC", "amount": 3000, "start_date": today.isoformat()})
    assert r.status_code == 201
    sip_id = r.json()["sip_id"]
    run_due_sips(today + timedelta(days=3))  # covers today even when today is a weekend
    run_due_sips(today + timedelta(days=3))
    sp = query("SELECT * FROM sip_plans WHERE sip_id=%s", (sip_id,), fetch=True)[0]
    assert sp["installments_done"] == 1
    assert query("SELECT COUNT(*) n FROM trades WHERE sip_id=%s", (sip_id,), fetch=True)[0]["n"] == 1
    assert sp["next_due"] > today


def test_sip_catches_up_missed_instalments_at_their_own_prices():
    c, uid, pid = account()
    start = now_ist().date()
    sip_id = c.post(f"/portfolio/{pid}/sip", json={"ticker": "ITC", "amount": 3000, "frequency": "WEEKLY",
                                                   "start_date": start.isoformat()}).json()["sip_id"]
    # Pretend the plan began three weeks ago and the server was off since.
    query("UPDATE sip_plans SET start_date = start_date - 21, next_due = next_due - 21 WHERE sip_id=%s", (sip_id,))
    run_due_sips(start + timedelta(days=3))
    rows = query("SELECT price, traded_at FROM trades WHERE sip_id=%s ORDER BY traded_at", (sip_id,), fetch=True)
    assert len(rows) == 4
    assert len({float(r["price"]) for r in rows}) > 1  # each week at its own price


def test_sip_skips_when_cash_runs_out():
    c, uid, pid = account(cash=500)
    today = now_ist().date()
    sip_id = c.post(f"/portfolio/{pid}/sip", json={"ticker": "TCS", "amount": 20000,
                                                   "start_date": today.isoformat()}).json()["sip_id"]
    run_due_sips(today + timedelta(days=3))
    sp = query("SELECT * FROM sip_plans WHERE sip_id=%s", (sip_id,), fetch=True)[0]
    assert sp["installments_done"] == 0 and sp["last_run_status"].startswith("Skipped")
    assert cash(uid) == 500


def test_pause_and_resume_sip():
    c, _, pid = account()
    sip_id = c.post(f"/portfolio/{pid}/sip", json={"ticker": "ITC", "amount": 2000,
                                                   "start_date": now_ist().date().isoformat()}).json()["sip_id"]
    assert c.patch(f"/portfolio/{pid}/sip/{sip_id}", json={"is_active": False}).json()["is_active"] is False
    run_due_sips(now_ist().date() + timedelta(days=3))
    assert query("SELECT COUNT(*) n FROM trades WHERE sip_id=%s", (sip_id,), fetch=True)[0]["n"] == 0  # paused: no buy
    assert c.patch(f"/portfolio/{pid}/sip/{sip_id}", json={"is_active": True}).status_code == 200


def test_returns_reconcile_with_trades():
    c, uid, pid = account()
    b = trade(c, pid, ticker="TCS", quantity=4).json()
    s = trade(c, pid, ticker="TCS", trade_type="SELL", quantity=1).json()
    r = c.get(f"/portfolio/{pid}/returns").json()["portfolio"]
    assert r["invested"] == pytest.approx(b["value"] + b["total_charges"], abs=0.01)
    assert r["withdrawn"] == pytest.approx(s["value"] - s["total_charges"], abs=0.01)
    assert r["gain"] == pytest.approx(r["current_value"] + r["withdrawn"] - r["invested"], abs=0.01)


def test_demo_investor_beats_or_trails_nifty_with_a_number():
    g = TestClient(app)
    body = g.post("/auth/guest?profile=investor").json()
    r = g.get(f"/analytics/benchmark/{body['portfolios'][0]['portfolio_id']}").json()
    assert r["portfolio"]["xirr_pct"] is not None and r["nifty50_same_cash_flows"]["xirr_pct"] is not None
    assert r["alpha_pct"] == pytest.approx(r["portfolio"]["xirr_pct"] - r["nifty50_same_cash_flows"]["xirr_pct"], abs=0.01)


def test_tax_csv_download():
    g = TestClient(app)
    pid = g.post("/auth/guest?profile=investor").json()["portfolios"][0]["portfolio_id"]
    r = g.get(f"/portfolio/{pid}/tax-report.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert "Estimated tax" in r.text
    other, _, _ = account()
    assert other.get(f"/portfolio/{pid}/tax-report.csv").status_code == 404
