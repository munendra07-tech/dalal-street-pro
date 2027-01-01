"""The "cut the connection" demo: what it shows must match the database.

Needs the seeded database. Run: pytest tests/test_connection_demo.py -v
"""
import pytest

from app.security import limiter
from test_trading import account


@pytest.fixture(autouse=True)
def _reset_limits():
    limiter.reset()  # each test signs up new accounts; keep the sign-up limit out of the way


def demo_order(run, order_id=None):
    o = {"ticker": "ITC", "trade_type": "BUY", "quantity": 1, "product_type": "CNC",
         "order_type": "MARKET", "notes": f"connection-demo:{run}"}
    if order_id:
        o["client_order_id"] = order_id
    return o


def test_with_an_order_id_the_demo_counts_one_trade():
    c, uid, pid = account()
    o = demo_order("run-with-id-1", "order-with-id-1")
    assert c.post(f"/portfolio/{pid}/trade", json=o).status_code == 200  # reply thrown away
    assert c.post(f"/portfolio/{pid}/trade", json=o).json()["replayed"] is True
    r = c.get(f"/portfolio/{pid}/connection-demo/run-with-id-1").json()
    assert r["trades"] == 1


def test_without_an_order_id_the_demo_counts_two_trades():
    c, uid, pid = account()
    o = demo_order("run-no-id-1")
    c.post(f"/portfolio/{pid}/trade", json=o)
    c.post(f"/portfolio/{pid}/trade", json=o)
    assert c.get(f"/portfolio/{pid}/connection-demo/run-no-id-1").json()["trades"] == 2


def test_the_count_is_only_for_my_portfolio():
    c, uid, pid = account()
    c2, uid2, pid2 = account()
    assert c.get(f"/portfolio/{pid2}/connection-demo/run-with-id-1").status_code in (403, 404)


def test_a_bad_run_id_is_refused():
    c, uid, pid = account()
    assert c.get(f"/portfolio/{pid}/connection-demo/x'y").status_code == 422
