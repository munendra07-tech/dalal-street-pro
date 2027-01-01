"""Chat assistant API. The AI proposes orders; only POST .../confirm places one.

See app/services/agent.py for how the pieces fit and what keeps it safe.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.authz import is_demo, require_portfolio
from app.security import get_current_user, rate_limit
from app.services import agent
from app.services.trading import TradeError

router = APIRouter(prefix="/agent", tags=["Chat assistant"])


class ChatRequest(BaseModel):
    portfolio_id: int
    message: str = Field(min_length=1, max_length=500)
    conversation_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-fA-F-]{36}$")


@router.get("/status")
def status(user: dict = Depends(get_current_user)):
    on = agent.get_client() is not None and agent.spent_today() < agent.daily_budget()
    return {"enabled": on, "model": agent.MODEL if on else None,
            "notice": "Practice orders only. The assistant proposes; you confirm. No tips or predictions."}


@router.post("/chat")
def chat(body: ChatRequest, request: Request, user: dict = Depends(get_current_user)):
    require_portfolio(body.portfolio_id, user)
    uid = str(user["user_id"])
    rate_limit(request, "agent-minute", 6, 60, key=uid)
    rate_limit(request, "agent-day", 30 if is_demo(user) else 200, 86400, key=uid)
    turn = agent.chat(user, body.portfolio_id, body.message.strip(), body.conversation_id)
    return {"reply": turn.reply, "conversation_id": turn.conversation_id, "proposals": turn.proposals, "mode": turn.mode}


def _run(fn, user, proposal_id):
    try:
        return fn(user, proposal_id)
    except TradeError as e:
        raise HTTPException(e.status, str(e))


@router.post("/proposals/{proposal_id}/confirm")
def confirm(proposal_id: str, request: Request, user: dict = Depends(get_current_user)):
    rate_limit(request, "agent-confirm", 20, 60, key=str(user["user_id"]))
    return _run(agent.confirm_proposal, user, proposal_id)


@router.post("/proposals/{proposal_id}/cancel")
def cancel(proposal_id: str, user: dict = Depends(get_current_user)):
    return _run(agent.cancel_proposal, user, proposal_id)
