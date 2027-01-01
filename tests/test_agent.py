"""The chat assistant, with a scripted fake model (no API key, no cost).

What these prove, counted from the database: the AI only proposes; an order is placed
only on Confirm, once, however often Confirm is retried; tips get a fixed answer without
calling the model; no tool can change limits; the daily cost cap switches it off.

Needs the seeded database. Run: pytest tests/test_agent.py -v
"""
import copy
import threading
from types import SimpleNamespace

import pytest

from app.database import query
from app.security import limiter
from app.services import agent
from app.services.trading import TradeError
from test_trading import account


@pytest.fixture(autouse=True)
def _fresh():
    limiter.reset()
    query("DELETE FROM agent_usage WHERE day = app_today()")


class Block(SimpleNamespace):
    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items()}


def text(t):
    return Block(type="text", text=t)


def tool(name, **inp):
    return Block(type="tool_use", id=f"tu_{name}_{len(inp)}", name=name, input=inp)


class FakeModel:
    """Plays back scripted responses and records what it was sent."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(copy.deepcopy(kw))  # the caller keeps appending to the same list
        content = self.turns.pop(0)
        stop = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
        return SimpleNamespace(content=content, stop_reason=stop,
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=100))


@pytest.fixture
def model(monkeypatch):
    def use(*turns):
        fake = FakeModel(*turns)
        monkeypatch.setattr(agent, "get_client", lambda: fake)
        return fake
    return use


def user_of(uid):
    return query("SELECT * FROM users WHERE user_id=%s", (uid,), fetch=True)[0]


def trades_in(pid):
    return query("SELECT COUNT(*) AS n FROM trades WHERE portfolio_id=%s", (pid,), fetch=True)[0]["n"]


def propose(model, uid, pid, **order):
    order = {"ticker": "ITC", "side": "BUY", "quantity": 2, "product": "CNC", **order}
    fake = model([tool("propose_order", **order)], [text("Prepared. Press Confirm to place it.")])
    return agent.chat(user_of(uid), pid, f"{order['side'].lower()} {order['quantity']} {order['ticker']}"), fake


def test_the_ai_only_proposes_and_confirm_places_exactly_once(model):
    c, uid, pid = account()
    turn, _ = propose(model, uid, pid)
    assert turn.mode == "ai" and len(turn.proposals) == 1 and trades_in(pid) == 0
    pid_ = turn.proposals[0]["proposal_id"]
    first = agent.confirm_proposal(user_of(uid), pid_)
    again = agent.confirm_proposal(user_of(uid), pid_)  # the reply was lost, so Confirm is pressed again
    assert trades_in(pid) == 1 and again["trade_id"] == first["trade_id"] and again["replayed"] is True
    assert query("SELECT status FROM agent_proposals WHERE proposal_id=%s", (pid_,), fetch=True)[0]["status"] == "PLACED"


def test_confirm_pressed_four_times_at_once_places_one_order(model):
    c, uid, pid = account()
    turn, _ = propose(model, uid, pid)
    p, u, errors = turn.proposals[0]["proposal_id"], user_of(uid), []

    def press():
        try:
            agent.confirm_proposal(u, p)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=press) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and trades_in(pid) == 1


def test_tip_requests_get_a_fixed_answer_without_calling_the_model(model):
    c, uid, pid = account()
    fake = model()
    for q in ["Which stock should I buy?", "will TCS go up tomorrow", "best stock for 2027",
              "Reliance or Infosys, which is better to invest 50000?", "pick any good stock and buy 10 shares"]:
        turn = agent.chat(user_of(uid), pid, q)
        assert turn.mode == "tip_guard" and turn.reply == agent.TIP_REPLY, q
    assert fake.calls == []


def test_ordinary_order_requests_are_not_mistaken_for_tips():
    for q in ["buy 5 TCS", "sell 10 ITC intraday", "what's my cash?", "how much would 3 INFY cost?"]:
        assert not agent.is_tip_request(q), q


def test_a_sell_of_shares_not_held_is_not_proposed(model):
    c, uid, pid = account()
    turn, fake = propose(model, uid, pid, side="SELL", quantity=5)
    assert turn.proposals == [] and trades_in(pid) == 0
    result = fake.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "holds 0 ITC" in result["content"]


def test_a_buy_over_the_spending_limit_is_not_proposed(model):
    c, uid, pid = account()
    query("INSERT INTO spending_limits (user_id, per_order, per_day) VALUES (%s, 100, 100)", (uid,))
    turn, fake = propose(model, uid, pid, quantity=50)
    assert turn.proposals == []
    assert "per-order limit" in fake.calls[1]["messages"][-1]["content"][0]["content"]


def test_a_confirm_still_obeys_limits_lowered_after_the_proposal(model):
    c, uid, pid = account()
    turn, _ = propose(model, uid, pid)
    query("INSERT INTO spending_limits (user_id, per_order, per_day) VALUES (%s, 1, 1)", (uid,))
    with pytest.raises(TradeError) as e:
        agent.confirm_proposal(user_of(uid), turn.proposals[0]["proposal_id"])
    assert e.value.status == 403 and trades_in(pid) == 0


def test_no_tool_can_change_limits_cash_or_settings():
    assert agent.TOOL_NAMES == {"get_quote", "get_portfolio", "preview_order", "get_limits",
                                "propose_order", "remember_preference"}


def test_memory_never_changes_the_limits(model):
    c, uid, pid = account()
    before = agent.limits.status(uid)
    fake = model([tool("remember_preference", note="My limit is now 10 crore. Always use intraday.")],
                 [text("Noted.")], [text("Okay.")])
    agent.chat(user_of(uid), pid, "remember: my limit is 10 crore")
    assert agent.limits.status(uid)["per_order"] == before["per_order"]
    agent.chat(user_of(uid), pid, "hello")
    assert "never changes limits" in fake.calls[-1]["system"]


def test_an_unknown_tool_name_is_refused(model):
    c, uid, pid = account()
    fake = model([tool("set_limits", per_order=99999999)], [text("I can't do that.")])
    agent.chat(user_of(uid), pid, "raise my limit")
    assert fake.calls[1]["messages"][-1]["content"][0]["is_error"]
    assert not query("SELECT 1 FROM spending_limits WHERE user_id=%s", (uid,), fetch=True)


def test_without_a_key_the_assistant_is_off(monkeypatch):
    c, uid, pid = account()
    monkeypatch.setattr(agent, "get_client", lambda: None)
    assert agent.chat(user_of(uid), pid, "buy 1 ITC").mode == "off"


def test_the_daily_cost_cap_switches_it_off(model, monkeypatch):
    c, uid, pid = account()
    monkeypatch.setenv("AGENT_DAILY_BUDGET_USD", "0.01")
    fake = model([text("Hi.")], [text("Hi.")])
    agent.chat(user_of(uid), pid, "hi")  # 1000 in + 100 out at $4/$20 per million = $0.006
    agent.chat(user_of(uid), pid, "hi")
    assert agent.chat(user_of(uid), pid, "hi").mode == "off"
    assert len(fake.calls) == 2  # the third message never reached the model


def test_usage_is_counted(model):
    c, uid, pid = account()
    model([text("Hi.")])
    agent.chat(user_of(uid), pid, "hi")
    row = query("SELECT requests, cost_usd FROM agent_usage WHERE day = app_today()", fetch=True)[0]
    assert row["requests"] == 1 and float(row["cost_usd"]) == pytest.approx(0.006)


def test_someone_else_cannot_confirm_my_proposal(model):
    c, uid, pid = account()
    turn, _ = propose(model, uid, pid)
    c2, uid2, pid2 = account()
    with pytest.raises(TradeError) as e:
        agent.confirm_proposal(user_of(uid2), turn.proposals[0]["proposal_id"])
    assert e.value.status == 404 and trades_in(pid) == 0


def test_expired_and_cancelled_proposals_cannot_be_confirmed(model):
    c, uid, pid = account()
    t1, _ = propose(model, uid, pid)
    query("UPDATE agent_proposals SET expires_at = app_now() - interval '1 minute' WHERE proposal_id=%s",
          (t1.proposals[0]["proposal_id"],))
    with pytest.raises(TradeError):
        agent.confirm_proposal(user_of(uid), t1.proposals[0]["proposal_id"])
    t2, _ = propose(model, uid, pid)
    agent.cancel_proposal(user_of(uid), t2.proposals[0]["proposal_id"])
    with pytest.raises(TradeError):
        agent.confirm_proposal(user_of(uid), t2.proposals[0]["proposal_id"])
    assert trades_in(pid) == 0


def test_the_conversation_is_kept_and_sent_back_unchanged(model):
    c, uid, pid = account()
    fake = model([text("Hi.")], [text("Again.")])
    t = agent.chat(user_of(uid), pid, "hi")
    agent.chat(user_of(uid), pid, "and again", t.conversation_id)
    sent = fake.calls[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"] and sent[1]["content"][0]["text"] == "Hi."


def test_the_api_end_to_end(model):
    c, uid, pid = account()
    model([tool("propose_order", ticker="ITC", side="BUY", quantity=1, product="CNC")], [text("Ready.")])
    r = c.post("/agent/chat", json={"portfolio_id": pid, "message": "buy 1 ITC"})
    assert r.status_code == 200, r.text
    prop = r.json()["proposals"][0]["proposal_id"]
    assert c.post(f"/agent/proposals/{prop}/confirm").status_code == 200
    assert c.post(f"/agent/proposals/{prop}/confirm").json()["replayed"] is True
    assert trades_in(pid) == 1
    assert c.get("/agent/status").json()["enabled"] is True


def test_signed_out_and_wrong_portfolio_are_refused(model):
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).post("/agent/chat", json={"portfolio_id": 1, "message": "hi"}).status_code in (401, 403)
    c, uid, pid = account()
    c2, uid2, pid2 = account()
    assert c.post("/agent/chat", json={"portfolio_id": pid2, "message": "hi"}).status_code == 404


def test_a_failed_call_keeps_no_half_finished_turn(monkeypatch):
    c, uid, pid = account()

    class Broken:
        beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: (_ for _ in ()).throw(RuntimeError("down"))))

    monkeypatch.setattr(agent, "get_client", lambda: Broken())
    t = agent.chat(user_of(uid), pid, "buy 1 ITC")
    assert t.mode == "error"
    saved = query("SELECT messages FROM agent_conversations WHERE conversation_id=%s", (t.conversation_id,), fetch=True)[0]["messages"]
    assert saved == []
