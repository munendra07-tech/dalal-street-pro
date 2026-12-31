"""An order that is sent again must not be placed again.

A reply can be lost after the server has saved the order. The sender can't tell
that apart from an order that never arrived, so it sends it again. Every count
here comes from the database, not from what the API says.

Needs the seeded database. Run: pytest tests/test_order_ids.py -v
"""
import uuid

import pytest

from app.database import query
from app.security import limiter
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
