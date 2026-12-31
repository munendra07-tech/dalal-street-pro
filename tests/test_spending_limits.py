"""Spending limits on practice buys: enforced by the server, counted from the database.

Needs the seeded database. Run: pytest tests/test_spending_limits.py -v
"""
import threading
import uuid
from decimal import Decimal

import pytest

from app.database import query
from app.security import limiter
from app.services.charges import compute_charges
from app.services.trading import TradeError, place_trade
from test_trading import account, cash

PASSWORD = "Quiet-Harbor-2031"  # the password test_trading.account() registers with
PRICE = 100.0


@pytest.fixture(autouse=True)
def _fresh_limits():
    limiter.reset()


def cost(qty, price=PRICE):
    return Decimal(str(qty)) * Decimal(str(price)) + compute_charges("BUY", "CNC", qty, price).total


def set_row(uid, per_order, per_day):
    query("INSERT INTO spending_limits (user_id, per_order, per_day) VALUES (%s,%s,%s) "
          "ON CONFLICT (user_id) DO UPDATE SET per_order=EXCLUDED.per_order, per_day=EXCLUDED.per_day, "
          "pending_per_order=NULL, pending_per_day=NULL, pending_from=NULL", (uid, per_order, per_day))


def buy(uid, pid, qty, **kw):
    return place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=qty, market_price=PRICE, **kw)


def trades_in(pid):
    return query("SELECT COUNT(*) AS n FROM trades WHERE portfolio_id=%s", (pid,), fetch=True)[0]["n"]


def test_a_buy_exactly_at_the_per_order_limit_goes_through_and_a_paisa_over_does_not():
    c, uid, pid = account()
    set_row(uid, cost(10), 10_000_000)
    buy(uid, pid, 10)
    set_row(uid, cost(10) - Decimal("0.01"), 10_000_000)
    before = cash(uid)
    with pytest.raises(TradeError) as e:
        buy(uid, pid, 10)
    assert e.value.status == 403 and "per-order limit" in str(e.value)
    assert trades_in(pid) == 1 and cash(uid) == before


def test_buys_together_cannot_pass_the_daily_limit():
    c, uid, pid = account()
    set_row(uid, 10_000_000, cost(10) * 3)
    for _ in range(3):
        buy(uid, pid, 10)
    with pytest.raises(TradeError) as e:
        buy(uid, pid, 1)
    assert e.value.status == 403 and "daily limit" in str(e.value)
    assert trades_in(pid) == 3


def test_buys_sent_at_the_same_moment_cannot_pass_the_daily_limit():
    c, uid, pid = account()
    set_row(uid, 10_000_000, cost(10) * 2)
    errors = []

    def send():
        try:
            buy(uid, pid, 10)
        except TradeError as e:
            errors.append(e)

    threads = [threading.Thread(target=send) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert trades_in(pid) == 2 and len(errors) == 4


def test_the_daily_limit_counts_every_portfolio_of_the_user():
    c, uid, pid = account()
    pid2 = query("INSERT INTO portfolios (user_id, name) VALUES (%s, 'Second') RETURNING portfolio_id",
                 (uid,), fetch=True)[0]["portfolio_id"]
    set_row(uid, 10_000_000, cost(10) * 2)
    buy(uid, pid, 10)
    buy(uid, pid2, 10)
    with pytest.raises(TradeError):
        buy(uid, pid, 10)


def test_sells_are_not_limited():
    c, uid, pid = account()
    buy(uid, pid, 10)
    set_row(uid, 1, 1)
    place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="SELL", quantity=10, market_price=PRICE)
    assert trades_in(pid) == 2


def test_sip_instalments_are_not_limited():
    c, uid, pid = account()
    stock_id = query("SELECT stock_id FROM stocks WHERE ticker='ITC'", fetch=True)[0]["stock_id"]
    sip_id = query("INSERT INTO sip_plans (portfolio_id, stock_id, amount, start_date, next_due) "
                   "VALUES (%s,%s,5000, app_today(), app_today()) RETURNING sip_id", (pid, stock_id), fetch=True)[0]["sip_id"]
    set_row(uid, 1, 1)
    buy(uid, pid, 10, sip_id=sip_id)
    with pytest.raises(TradeError):
        buy(uid, pid, 10)
    assert trades_in(pid) == 1


def test_a_repeat_after_the_limit_was_lowered_still_gets_its_first_result():
    c, uid, pid = account()
    order_id = uuid.uuid4().hex
    first = buy(uid, pid, 10, client_order_id=order_id)
    set_row(uid, 1, 1)
    again = buy(uid, pid, 10, client_order_id=order_id)
    assert again.replayed and again.trade_id == first.trade_id and trades_in(pid) == 1


def test_standard_limits_apply_without_a_saved_row():
    c, uid, pid = account()
    r = c.get("/account/limits").json()
    assert r["per_order"] == 100_000 and r["per_day"] == 250_000 and r["spent_today"] == 0
    with pytest.raises(TradeError):
        buy(uid, pid, 1001)  # over ₹1,00,000


def test_the_api_reports_what_was_spent_today():
    c, uid, pid = account()
    buy(uid, pid, 10)
    r = c.get("/account/limits").json()
    assert r["spent_today"] == pytest.approx(float(cost(10)))
    assert r["left_today"] == pytest.approx(250_000 - float(cost(10)))


def test_lowering_works_at_once():
    c, uid, pid = account()
    r = c.put("/account/limits", json={"per_order": 500, "per_day": 1000, "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["per_order"] == 500 and r.json()["pending"] is None
    with pytest.raises(TradeError):
        buy(uid, pid, 10)


def test_raising_waits_until_tomorrow():
    c, uid, pid = account()
    r = c.put("/account/limits", json={"per_order": 200_000, "per_day": 400_000, "password": PASSWORD}).json()
    assert r["per_order"] == 100_000 and r["per_day"] == 250_000
    assert r["pending"]["per_order"] == 200_000 and r["pending"]["per_day"] == 400_000
    with pytest.raises(TradeError):
        buy(uid, pid, 1500)  # ₹1.5 lakh: still over today's limit
    query("UPDATE spending_limits SET pending_from = app_today() WHERE user_id=%s", (uid,))  # tomorrow comes
    assert c.get("/account/limits").json()["per_order"] == 200_000
    buy(uid, pid, 1500)


def test_a_wrong_password_changes_nothing():
    c, uid, pid = account()
    r = c.put("/account/limits", json={"per_order": 1, "per_day": 1, "password": "not-the-password"})
    assert r.status_code == 400
    assert not query("SELECT 1 FROM spending_limits WHERE user_id=%s", (uid,), fetch=True)


def test_per_order_above_per_day_is_refused():
    c, uid, pid = account()
    r = c.put("/account/limits", json={"per_order": 5000, "per_day": 1000, "password": PASSWORD})
    assert r.status_code == 422


def test_signed_out_requests_are_refused():
    from fastapi.testclient import TestClient
    from app.main import app
    anon = TestClient(app)
    assert anon.get("/account/limits").status_code == 401
    assert anon.put("/account/limits", json={"per_order": 1, "per_day": 1, "password": "x"}).status_code in (401, 403)


def test_the_demo_account_cannot_change_limits():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.post("/auth/guest")
    if r.status_code != 200:
        pytest.skip("guest login is switched off")
    c.headers["X-CSRF-Token"] = c.cookies.get("dsp_csrf")
    assert c.put("/account/limits", json={"per_order": 1, "per_day": 1, "password": "x"}).status_code == 403


def test_an_order_over_the_limit_through_the_api_gets_403():
    c, uid, pid = account()
    set_row(uid, 50, 50)
    r = c.post(f"/portfolio/{pid}/trade", json={"ticker": "ITC", "trade_type": "BUY", "quantity": 10})
    assert r.status_code == 403 and "limit" in r.json()["detail"]
