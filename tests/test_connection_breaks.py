"""An order sent again after the connection breaks is placed exactly once.

Three places it can break: before the order reaches the server, after the order
is saved but before the reply arrives, and with a server restart before the
retry. Every count here comes from the database, not from what the API says.
The same scenarios without a client_order_id record the old behaviour.

Needs the seeded database. Run: pytest tests/test_connection_breaks.py -v
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database import close_pool, query
from app.main import app
from app.security import limiter
from test_trading import account, cash, trade

LOOPS = 20


@pytest.fixture(autouse=True)
def _fresh_limits():
    limiter.reset()


def new_id():
    return str(uuid.uuid4())


def trades_in(pid):
    return query("SELECT COUNT(*) AS n FROM trades WHERE portfolio_id=%s", (pid,), fetch=True)[0]["n"]


def trade_ids(pid):
    rows = query("SELECT trade_id FROM trades WHERE portfolio_id=%s ORDER BY trade_id", (pid,), fetch=True)
    return [r["trade_id"] for r in rows]


def restart(old):
    """Stand in for a server restart: drop the DB pool (it reopens on the next
    query) and use a new TestClient carrying the same signed-in cookies. The
    Python process itself is not restarted."""
    close_pool()
    c = TestClient(app)
    c.cookies.update(old.cookies)
    c.headers["X-CSRF-Token"] = old.headers["X-CSRF-Token"]
    return c


def send_through_break(scenario, c, pid, order_id=None):
    """Send one order across a broken connection, then retry it.

    Returns (client to keep using, the retry's reply).
    """
    extra = {} if order_id is None else {"client_order_id": order_id}
    if scenario != "before_server":
        assert trade(c, pid, **extra).status_code == 200  # saved, but the sender never sees this reply
    # "before_server": the first send never arrives, so nothing is called for it.
    if scenario == "restart":
        c = restart(c)
    reply = trade(c, pid, **extra)
    assert reply.status_code == 200, reply.text
    return c, reply.json()


# --- with a client_order_id: always exactly one trade ---

def test_break_before_the_server_then_retry_places_one_trade():
    c, uid, pid = account()
    _, body = send_through_break("before_server", c, pid, new_id())
    assert body["replayed"] is False
    assert trade_ids(pid) == [body["trade_id"]]


@pytest.mark.parametrize("scenario", ["lost_reply", "restart"])
def test_retry_of_a_saved_order_gets_the_first_trade_back(scenario):
    c, uid, pid = account()
    order_id = new_id()
    assert trade(c, pid, client_order_id=order_id).status_code == 200  # reply is lost
    first_ids, first_cash = trade_ids(pid), cash(uid)
    if scenario == "restart":
        c = restart(c)
    body = trade(c, pid, client_order_id=order_id).json()
    assert body["replayed"] is True
    assert trade_ids(pid) == first_ids == [body["trade_id"]]
    assert cash(uid) == first_cash


# --- without a client_order_id: documents the behaviour before the fix ---

def test_without_an_id_a_break_before_the_server_places_one_trade():
    c, _, pid = account()
    send_through_break("before_server", c, pid)
    assert trades_in(pid) == 1


@pytest.mark.parametrize("scenario", ["lost_reply", "restart"])
def test_without_an_id_a_retry_of_a_saved_order_places_it_twice(scenario):
    """Pre-fix behaviour, expected: the server can't tell a retry from a new order."""
    c, _, pid = account()
    _, body = send_through_break(scenario, c, pid)
    assert body["replayed"] is False
    assert trades_in(pid) == 2


# --- the same, many times over ---

@pytest.mark.parametrize("scenario, with_id, expected", [
    ("before_server", True, LOOPS),
    ("lost_reply", True, LOOPS),
    ("restart", True, LOOPS),
    ("before_server", False, LOOPS),
    ("lost_reply", False, 2 * LOOPS),  # pre-fix behaviour: every order placed twice
    ("restart", False, 2 * LOOPS),     # pre-fix behaviour: every order placed twice
])
def test_twenty_orders_across_broken_connections(scenario, with_id, expected):
    c, _, pid = account()
    for _ in range(LOOPS):
        c, _ = send_through_break(scenario, c, pid, new_id() if with_id else None)
    assert trades_in(pid) == expected
