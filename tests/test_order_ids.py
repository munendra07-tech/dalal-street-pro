"""An order that is sent again must not be placed again.

A reply can be lost after the server has saved the order. The sender can't tell
that apart from an order that never arrived, so it sends it again. Every count
here comes from the database, not from what the API says.

Needs the seeded database. Run: pytest tests/test_order_ids.py -v
"""
import threading
import uuid

import pytest

from app.database import query
from app.providers import get_provider
from app.security import limiter
from app.services.trading import TradeError, place_trade
from test_trading import account, cash, trade


@pytest.fixture(autouse=True)
def _fresh_limits():
    limiter.reset()


def new_id():
    return str(uuid.uuid4())


def trades_in(pid):
    return query("SELECT COUNT(*) AS n FROM trades WHERE portfolio_id=%s", (pid,), fetch=True)[0]["n"]


def shares_in(pid):
    return int(query("SELECT COALESCE(SUM(quantity), 0) AS n FROM holdings WHERE portfolio_id=%s", (pid,), fetch=True)[0]["n"])


def test_lost_replies_do_not_double_orders():
    c, uid, pid = account()
    orders = 20
    for _ in range(orders):
        order_id = new_id()
        # The server saves the order, but its reply never reaches the sender...
        assert trade(c, pid, client_order_id=order_id).status_code == 200
        # ...so the sender tries again.
        trade(c, pid, client_order_id=order_id)
    assert trades_in(pid) == orders, f"{trades_in(pid) - orders} of {orders} orders were placed twice"
    assert shares_in(pid) == orders


def test_a_repeat_gets_the_first_result_back():
    c, uid, pid = account()
    order_id = new_id()
    first = trade(c, pid, quantity=3, client_order_id=order_id).json()
    again = trade(c, pid, quantity=3, client_order_id=order_id)
    assert again.status_code == 200
    body = again.json()
    assert body["replayed"] is True and first["replayed"] is False
    for key in ("trade_id", "price", "quantity", "value", "total_charges", "net_amount", "cash_after", "client_order_id"):
        assert body[key] == first[key], key
    assert cash(uid) == pytest.approx(first["cash_after"], abs=0.01)


def test_retries_sent_at_the_same_time_place_one_order():
    c, uid, pid = account()
    order_id = new_id()
    price = get_provider().get_quote("ITC").price
    results, errors = [], []

    def send():
        try:
            results.append(place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=5,
                                       market_price=price, client_order_id=order_id))
        except Exception as e:  # noqa: BLE001 - any error is a failure here
            errors.append(e)

    threads = [threading.Thread(target=send) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert len({f.trade_id for f in results}) == 1
    assert sorted(f.replayed for f in results) == [False, True, True, True]
    assert trades_in(pid) == 1 and shares_in(pid) == 5


def test_same_id_for_a_different_order_is_refused():
    c, uid, pid = account()
    order_id = new_id()
    trade(c, pid, quantity=2, client_order_id=order_id)
    before = cash(uid)
    for change in ({"quantity": 3}, {"ticker": "TCS", "quantity": 2}, {"trade_type": "SELL", "quantity": 2},
                   {"quantity": 2, "product_type": "MIS"}):
        r = trade(c, pid, client_order_id=order_id, **change)
        assert r.status_code == 409, (change, r.text)
        assert "different order" in r.json()["detail"]
    assert trades_in(pid) == 1 and cash(uid) == before


def test_a_repeat_keeps_its_first_price_and_ignores_later_cash():
    c, uid, pid = account(cash=50_000)
    order_id = new_id()
    price = get_provider().get_quote("ITC").price
    qty = int(30_000 // price)
    first = place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=qty,
                        market_price=price, client_order_id=order_id)
    # The price has moved a lot, and the cash left could not pay for the order again.
    again = place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=qty,
                        market_price=price * 1.5, client_order_id=order_id)
    assert again.replayed and again.trade_id == first.trade_id and again.price == first.price
    assert trades_in(pid) == 1


def test_a_filled_limit_order_repeats_even_after_the_price_moves_away():
    c, uid, pid = account()
    order_id = new_id()
    price = get_provider().get_quote("ITC").price
    limit = round(price * 1.01, 2)
    first = place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=2, market_price=price,
                        order_type="LIMIT", limit_price=limit, client_order_id=order_id)
    # Now the limit could not fill; the retry still returns the order that did.
    again = place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=2, market_price=price * 1.2,
                        order_type="LIMIT", limit_price=limit, client_order_id=order_id)
    assert again.replayed and again.trade_id == first.trade_id
    with pytest.raises(TradeError) as e:
        place_trade(user_id=uid, portfolio_id=pid, ticker="ITC", side="BUY", quantity=2, market_price=price,
                    order_type="LIMIT", limit_price=round(limit + 1, 2), client_order_id=order_id)
    assert e.value.status == 409


def test_a_refused_order_saves_nothing_so_its_id_can_be_used_again():
    c, uid, pid = account()
    order_id = new_id()
    r = trade(c, pid, trade_type="SELL", quantity=4, client_order_id=order_id)
    assert r.status_code == 400 and trades_in(pid) == 0  # no shares to sell yet
    trade(c, pid, quantity=4, client_order_id=new_id())
    assert trade(c, pid, trade_type="SELL", quantity=4, client_order_id=order_id).status_code == 200
    assert trades_in(pid) == 2 and shares_in(pid) == 0


def test_the_same_id_in_another_portfolio_is_a_separate_order():
    c1, _, pid1 = account()
    c2, _, pid2 = account()
    order_id = new_id()
    assert trade(c1, pid1, client_order_id=order_id).status_code == 200
    r = trade(c2, pid2, quantity=2, client_order_id=order_id)
    assert r.status_code == 200 and r.json()["replayed"] is False
    assert trades_in(pid1) == 1 and trades_in(pid2) == 1


def test_orders_without_an_id_work_as_before():
    c, uid, pid = account()
    a = trade(c, pid).json()
    b = trade(c, pid).json()
    assert a["trade_id"] != b["trade_id"] and a["client_order_id"] is None
    assert trades_in(pid) == 2


@pytest.mark.parametrize("bad", ["short", "has space here", "x" * 65, "semi;colon-0000"])
def test_order_ids_must_be_simple(bad):
    c, _, pid = account()
    assert trade(c, pid, client_order_id=bad).status_code == 422
