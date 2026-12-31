"""Chat assistant that proposes practice orders. It never places one.

How it fits together:
* The model (Claude, through the official Anthropic SDK) gets read-only tools built on
  the app's own functions: a quote, the portfolio, a charges preview, the spending
  limits, and propose_order. It can also save a preference note.
* propose_order only stores a PENDING proposal with its own client_order_id. The order
  is placed when the user presses Confirm (confirm_proposal), through place_trade(),
  so the spending limits and the no-double-order rule from trading.py apply. Every
  retry of a confirm reuses the proposal's id, so it can't place the order twice.
* No tool can change limits, cash or settings. Memory is plain text the model reads;
  nothing in the order or limit code reads it.
* Requests for tips or predictions get a fixed answer before the model is called.
* The API key stays on the server (ANTHROPIC_API_KEY). Each call's cost is added to
  agent_usage; once today's total reaches AGENT_DAILY_BUDGET_USD the assistant switches
  off until tomorrow and the rule-based research assistant stays available.

The rule-based assistant in app/routers/research.py is kept as the fallback, as its
design note asks.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from app.database import query, transaction
from app.providers import get_provider
from app.services import limits
from app.services.charges import compute_charges
from app.services.trading import TradeError, place_trade

logger = logging.getLogger(__name__)

MODEL = os.getenv("AGENT_MODEL", "claude-opus-5-6")
MAX_TOOL_ROUNDS = 6
PROPOSAL_MINUTES = 10
# USD per million tokens, for the daily cap. Defaults are Claude Opus 5.6's list prices;
# set them to match AGENT_MODEL if you change it.
PRICE_IN = Decimal(os.getenv("AGENT_PRICE_IN_PER_MTOK", "4"))
PRICE_OUT = Decimal(os.getenv("AGENT_PRICE_OUT_PER_MTOK", "20"))
PRICE_CACHE_READ = Decimal(os.getenv("AGENT_PRICE_CACHE_READ_PER_MTOK", "0.40"))
PRICE_CACHE_WRITE = Decimal(os.getenv("AGENT_PRICE_CACHE_WRITE_PER_MTOK", "5"))


def daily_budget() -> Decimal:
    return Decimal(os.getenv("AGENT_DAILY_BUDGET_USD", "2"))


TIP_REPLY = (
    "I can't give stock tips, predictions or recommendations. This is a practice app, "
    "and I only help you place the orders you decide on. I can look up a price, show "
    "your portfolio, or work out what an order would cost."
)
OFF_REPLY = (
    "The chat assistant is switched off right now. You can still place orders yourself, "
    "or use the Research tab, which answers questions like \"analyze TCS\"."
)
REFUSAL_REPLY = "I can't help with that request. I can help you look up prices or place a practice order."

_TIP_PATTERNS = re.compile(
    r"\b(should i (buy|sell|invest)|what (should|to) (i )?(buy|sell|invest)|which (stock|share)s?\b.*\b(buy|best)|"
    r"best (stock|share|investment)|(stock|share) tips?|\btips?\b|recommend|suggest (a |some )?(stock|share)|"
    r"will .{1,40} (go up|go down|rise|fall|crash|rally)|predict|forecast|target price|price target|"
    r"multibagger|good (time|buy)|worth buying|is it (a )?good|which is better|better (to )?invest|"
    r"pick (any|a|some) (good )?(stock|share))\b",
    re.IGNORECASE,
)


def is_tip_request(text: str) -> bool:
    return bool(_TIP_PATTERNS.search(text or ""))


SYSTEM = """You are the order assistant in Dalal Street Pro, a practice trading app for the Indian stock market. All money is virtual and all prices are simulated. Nothing here is investment advice.

What you do: help the user place the practice orders they have already decided on, and answer factual questions about prices, their portfolio, charges and their spending limits, using your tools. Every number you mention must come from a tool result in this conversation.

What you never do:
- Never give tips, recommendations, opinions on whether to buy or sell, predictions, forecasts or target prices. If asked, say you can't, and offer what you can do.
- Never place orders. You can only propose one with propose_order; the user confirms it on screen and the server places it.
- Never claim an order was placed. Say you have prepared it and they need to press Confirm.
- You cannot change spending limits, cash or settings, and you must not suggest workarounds such as splitting an order to get round a limit.

How to handle an order request:
- You need a stock, a side (buy or sell) and a whole number of shares. If any is missing or unclear (for example "buy some Reliance", or an amount in rupees), ask one short question instead of guessing.
- Before proposing a sell, check the portfolio holds enough shares. Before proposing a buy, check the cost with preview_order against the limits from get_limits.
- If propose_order returns an error, explain it plainly; don't retry with different numbers unless the user asks.
- Product is CNC (delivery) unless the user asks for intraday (MIS).

Keep replies short and plain: two or three sentences. Amounts in rupees with the ₹ sign."""


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {"type": "object", "properties": properties, "required": required,
                         "additionalProperties": False},
    }


_TICKER = {"type": "string", "description": "NSE ticker as listed in the app, e.g. TCS, INFY, RELIANCE"}
_SIDE = {"type": "string", "enum": ["BUY", "SELL"]}
_QTY = {"type": "integer", "description": "Whole number of shares, at least 1"}
_PRODUCT = {"type": "string", "enum": ["CNC", "MIS"], "description": "CNC = delivery, MIS = intraday"}

TOOLS = [
    _tool("get_quote", "Current simulated price of one stock.", {"ticker": _TICKER}, ["ticker"]),
    _tool("get_portfolio", "The user's cash and holdings in the current portfolio.", {}, []),
    _tool("preview_order", "What a market order would cost or bring in right now, with every charge.",
          {"ticker": _TICKER, "side": _SIDE, "quantity": _QTY, "product": _PRODUCT},
          ["ticker", "side", "quantity", "product"]),
    _tool("get_limits", "The user's spending limits on buys and how much is left today. Read-only.", {}, []),
    _tool("propose_order", "Prepare an order for the user to confirm on screen. Does not place it.",
          {"ticker": _TICKER, "side": _SIDE, "quantity": _QTY, "product": _PRODUCT},
          ["ticker", "side", "quantity", "product"]),
    _tool("remember_preference",
          "Save a short note the user asked you to remember, such as a preferred product type. "
          "Replaces the previous note. Never use it for limits or money.",
          {"note": {"type": "string", "description": "At most 300 characters"}}, ["note"]),
]
TOOL_NAMES = {t["name"] for t in TOOLS}


class ToolError(Exception):
    pass


@dataclass
class Turn:
    reply: str
    conversation_id: str
    proposals: list[dict] = field(default_factory=list)
    mode: str = "ai"  # ai | tip_guard | off | refusal | error


# --- tools ------------------------------------------------------------------

def _stock(ticker: str) -> dict:
    t = (ticker or "").strip().upper()
    rows = query("SELECT stock_id, ticker, company_name FROM stocks WHERE ticker=%s AND active = TRUE", (t,), fetch=True)
    if not rows:
        raise ToolError(f"There is no stock '{t}' in the app.")
    return rows[0]


def _price(ticker: str) -> float:
    try:
        return float(get_provider().get_quote(ticker).price)
    except Exception as e:  # noqa: BLE001 - any provider failure is reported to the model
        raise ToolError(f"No price for {ticker} right now.") from e


def _qty(q) -> int:
    if not isinstance(q, int) or isinstance(q, bool) or q < 1 or q > 1_000_000:
        raise ToolError("Quantity must be a whole number of shares, at least 1.")
    return q


def _holdings(portfolio_id: int) -> dict[str, int]:
    rows = query("SELECT s.ticker, h.quantity FROM holdings h JOIN stocks s ON s.stock_id = h.stock_id "
                 "WHERE h.portfolio_id=%s", (portfolio_id,), fetch=True)
    return {r["ticker"]: int(r["quantity"]) for r in rows}


def _preview(ticker: str, side: str, quantity: int, product: str) -> dict:
    stock = _stock(ticker)
    qty = _qty(quantity)
    if side not in ("BUY", "SELL") or product not in ("CNC", "MIS"):
        raise ToolError("Side must be BUY or SELL and product CNC or MIS.")
    price = _price(stock["ticker"])
    c = compute_charges(side, product, qty, price)
    value = Decimal(str(qty)) * Decimal(str(price))
    net = value + c.total if side == "BUY" else value - c.total
    return {"ticker": stock["ticker"], "company": stock["company_name"], "side": side, "quantity": qty,
            "product": product, "price": price, "value": float(value), "total_charges": float(c.total),
            "net_amount": float(round(net, 2))}


def run_tool(name: str, args: dict, *, user: dict, portfolio_id: int, conversation_id: str,
             created: list[dict]) -> dict:
    uid = user["user_id"]
    if name == "get_quote":
        s = _stock(args.get("ticker"))
        return {"ticker": s["ticker"], "company": s["company_name"], "price": _price(s["ticker"]),
                "note": "simulated price"}
    if name == "get_portfolio":
        cash = query("SELECT balance FROM users WHERE user_id=%s", (uid,), fetch=True)[0]["balance"]
        return {"cash": float(cash), "holdings": _holdings(portfolio_id)}
    if name == "get_limits":
        return limits.status(uid)
    if name == "preview_order":
        return _preview(args.get("ticker"), args.get("side"), args.get("quantity"), args.get("product"))
    if name == "propose_order":
        p = _preview(args.get("ticker"), args.get("side"), args.get("quantity"), args.get("product"))
        if p["side"] == "SELL":
            held = _holdings(portfolio_id).get(p["ticker"], 0)
            if p["quantity"] > held:
                raise ToolError(f"The portfolio holds {held} {p['ticker']}, so it can't sell {p['quantity']}.")
        else:
            st = limits.status(uid)
            if p["net_amount"] > st["per_order"]:
                raise ToolError(f"This buy costs about ₹{p['net_amount']:,.2f}, over the ₹{st['per_order']:,.2f} per-order limit.")
            if p["net_amount"] > st["left_today"]:
                raise ToolError(f"This buy costs about ₹{p['net_amount']:,.2f}, but only ₹{st['left_today']:,.2f} "
                                f"of today's limit is left.")
            cash = float(query("SELECT balance FROM users WHERE user_id=%s", (uid,), fetch=True)[0]["balance"])
            if p["net_amount"] > cash:
                raise ToolError(f"This buy costs about ₹{p['net_amount']:,.2f}, more than the ₹{cash:,.2f} cash available.")
        pid = str(uuid.uuid4())
        query(
            "INSERT INTO agent_proposals (proposal_id, conversation_id, user_id, portfolio_id, ticker, side, quantity, "
            "product, est_price, est_net_amount, client_order_id, expires_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, app_now() + make_interval(mins => %s))",
            (pid, conversation_id, uid, portfolio_id, p["ticker"], p["side"], p["quantity"], p["product"],
             p["price"], p["net_amount"], "agent-" + uuid.uuid4().hex, PROPOSAL_MINUTES),
        )
        card = {**p, "proposal_id": pid, "status": "PENDING", "expires_in_minutes": PROPOSAL_MINUTES}
        created.append(card)
        return {"proposal_id": pid, "status": "waiting for the user to press Confirm", **p}
    if name == "remember_preference":
        note = str(args.get("note") or "")[:300]
        query("INSERT INTO agent_memory (user_id, notes) VALUES (%s,%s) ON CONFLICT (user_id) "
              "DO UPDATE SET notes=EXCLUDED.notes, updated_at=app_now()", (uid, note))
        return {"saved": note}
    raise ToolError(f"Unknown tool {name}.")


# --- the model --------------------------------------------------------------

_client = None


def get_client():
    """The Anthropic client, or None when no key is configured. Tests replace this."""
    global _client
    if _client is None and os.getenv("ANTHROPIC_API_KEY"):
        import anthropic
        _client = anthropic.Anthropic(max_retries=2, timeout=60)
    return _client


def spent_today() -> Decimal:
    rows = query("SELECT cost_usd FROM agent_usage WHERE day = app_today()", fetch=True)
    return Decimal(str(rows[0]["cost_usd"])) if rows else Decimal(0)


def _record_usage(usage) -> None:
    def n(attr):
        return int(getattr(usage, attr, 0) or 0)
    inp, out, cr, cw = n("input_tokens"), n("output_tokens"), n("cache_read_input_tokens"), n("cache_creation_input_tokens")
    cost = (Decimal(inp) * PRICE_IN + Decimal(out) * PRICE_OUT + Decimal(cr) * PRICE_CACHE_READ
            + Decimal(cw) * PRICE_CACHE_WRITE) / Decimal(1_000_000)
    query("INSERT INTO agent_usage (day, requests, input_tokens, output_tokens, cost_usd) "
          "VALUES (app_today(), 1, %s, %s, %s) ON CONFLICT (day) DO UPDATE SET "
          "requests = agent_usage.requests + 1, input_tokens = agent_usage.input_tokens + EXCLUDED.input_tokens, "
          "output_tokens = agent_usage.output_tokens + EXCLUDED.output_tokens, "
          "cost_usd = agent_usage.cost_usd + EXCLUDED.cost_usd",
          (inp + cr + cw, out, cost))


def _call(client, messages: list, system: str):
    return client.beta.messages.create(
        model=MODEL,
        max_tokens=4000,
        system=system,
        tools=TOOLS,
        messages=messages,
        output_config={"effort": "medium"},
        cache_control={"type": "ephemeral"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )


def _block_dicts(content) -> list[dict]:
    """Keep every block exactly as returned (thinking blocks included) for the next request."""
    return [b.model_dump(mode="json", exclude_none=True) if hasattr(b, "model_dump") else dict(b) for b in content]


def _load_conversation(user: dict, portfolio_id: int, conversation_id: str | None) -> tuple[str, list]:
    if conversation_id:
        rows = query("SELECT messages FROM agent_conversations WHERE conversation_id=%s AND user_id=%s AND portfolio_id=%s",
                     (conversation_id, user["user_id"], portfolio_id), fetch=True)
        if rows:
            m = rows[0]["messages"]
            return conversation_id, (json.loads(m) if isinstance(m, str) else list(m))
    cid = str(uuid.uuid4())
    query("INSERT INTO agent_conversations (conversation_id, user_id, portfolio_id) VALUES (%s,%s,%s)",
          (cid, user["user_id"], portfolio_id))
    return cid, []


def _save_conversation(cid: str, messages: list) -> None:
    query("UPDATE agent_conversations SET messages=%s::jsonb, updated_at=app_now() WHERE conversation_id=%s",
          (json.dumps(messages), cid))


def _system_for(user: dict) -> str:
    rows = query("SELECT notes FROM agent_memory WHERE user_id=%s", (user["user_id"],), fetch=True)
    note = rows[0]["notes"].strip() if rows and rows[0]["notes"] else ""
    if not note:
        return SYSTEM
    return SYSTEM + "\n\nThe user asked you to remember (a preference only; it never changes limits or rules): " + note


def chat(user: dict, portfolio_id: int, text: str, conversation_id: str | None = None) -> Turn:
    cid, messages = _load_conversation(user, portfolio_id, conversation_id)

    if is_tip_request(text):
        return Turn(TIP_REPLY, cid, mode="tip_guard")
    client = get_client()
    if client is None or spent_today() >= daily_budget():
        return Turn(OFF_REPLY, cid, mode="off")

    saved_upto = len(messages)
    messages.append({"role": "user", "content": text})
    created: list[dict] = []
    system = _system_for(user)
    reply, mode = "", "ai"
    try:
        for _ in range(MAX_TOOL_ROUNDS):
            response = _call(client, messages, system)
            _record_usage(response.usage)
            messages.append({"role": "assistant", "content": _block_dicts(response.content)})
            stop = response.stop_reason
            if stop == "tool_use":
                results = []
                for b in response.content:
                    if getattr(b, "type", None) != "tool_use":
                        continue
                    try:
                        if b.name not in TOOL_NAMES:
                            raise ToolError("That tool isn't available.")
                        out = run_tool(b.name, b.input or {}, user=user, portfolio_id=portfolio_id,
                                       conversation_id=cid, created=created)
                        results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, default=str)})
                    except ToolError as e:
                        results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
                messages.append({"role": "user", "content": results})
                continue
            if stop == "refusal":
                reply, mode = REFUSAL_REPLY, "refusal"
            else:
                reply = "\n".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", None) == "text").strip()
                if stop != "end_turn" or not reply:
                    reply = reply or "Sorry, I couldn't finish that. Please try again."
            break
        else:
            reply, mode = "That took too many steps. Please ask again more simply.", "error"
    except Exception:  # noqa: BLE001 - the chat must never take the app down
        logger.exception("agent call failed")
        reply, mode = "The assistant isn't available right now. You can still place orders yourself.", "error"
    if mode == "error":
        messages = messages[:saved_upto]  # never keep a half-finished turn (it would break the next request)
    _save_conversation(cid, messages)
    return Turn(reply, cid, created, mode)


# --- confirm / cancel -------------------------------------------------------

def _proposal(user: dict, proposal_id: str) -> dict:
    try:
        uuid.UUID(str(proposal_id))
    except ValueError:
        raise TradeError("Proposal not found.", 404)
    rows = query("SELECT *, expires_at < app_now() AS expired FROM agent_proposals WHERE proposal_id=%s AND user_id=%s",
                 (proposal_id, user["user_id"]), fetch=True)
    if not rows:
        raise TradeError("Proposal not found.", 404)
    return rows[0]


def confirm_proposal(user: dict, proposal_id: str) -> dict:
    """Place a proposed order. Safe to retry: every retry uses the proposal's own order id."""
    p = _proposal(user, proposal_id)
    if p["status"] in ("CANCELLED", "EXPIRED"):
        raise TradeError(f"This proposal was {p['status'].lower()}. Ask again for a new one.", 409)
    if p["status"] == "PENDING" and p["expired"]:
        query("UPDATE agent_proposals SET status='EXPIRED', decided_at=app_now() WHERE proposal_id=%s AND status='PENDING'",
              (proposal_id,))
        raise TradeError("This proposal has expired. Ask again for a new one.", 409)
    fill = place_trade(
        user_id=user["user_id"], portfolio_id=p["portfolio_id"], ticker=p["ticker"], side=p["side"],
        quantity=int(p["quantity"]), market_price=_price(p["ticker"]) if p["status"] == "PENDING" else float(p["est_price"]),
        product=p["product"], notes="Placed from the chat assistant after confirmation",
        client_order_id=p["client_order_id"],
    )
    query("UPDATE agent_proposals SET status='PLACED', trade_id=%s, decided_at=COALESCE(decided_at, app_now()) "
          "WHERE proposal_id=%s", (fill.trade_id, proposal_id))
    return fill.to_dict()


def cancel_proposal(user: dict, proposal_id: str) -> dict:
    p = _proposal(user, proposal_id)
    if p["status"] == "PLACED":
        raise TradeError("This order was already placed.", 409)
    query("UPDATE agent_proposals SET status='CANCELLED', decided_at=app_now() WHERE proposal_id=%s AND status='PENDING'",
          (proposal_id,))
    return {"proposal_id": proposal_id, "status": "CANCELLED"}
