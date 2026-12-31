"""Your spending limits on practice buys.

GET shows them; PUT changes them and needs your password typed again, so a stolen
session token alone can't raise them. Lowering works at once, raising starts the
next day (see app/services/limits.py). Demo accounts keep the defaults.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.authz import is_demo
from app.database import query
from app.security import audit, get_current_user, rate_limit, verify_password
from app.services import limits

router = APIRouter(prefix="/account", tags=["Account"])


class LimitsRequest(BaseModel):
    per_order: Decimal = Field(gt=0, le=limits.MAX_LIMIT, decimal_places=2)
    per_day: Decimal = Field(gt=0, le=limits.MAX_LIMIT, decimal_places=2)
    password: str = Field(min_length=1, max_length=200)


@router.get("/limits")
def get_limits(user: dict = Depends(get_current_user)):
    return limits.status(user["user_id"])


@router.put("/limits")
def put_limits(body: LimitsRequest, request: Request, user: dict = Depends(get_current_user)):
    if is_demo(user):
        raise HTTPException(403, "The demo account keeps the standard limits.")
    rate_limit(request, "limits", 5, 900, key=str(user["user_id"]))
    if body.per_order > body.per_day:
        raise HTTPException(422, "The per-order limit can't be higher than the daily limit.")
    stored = query("SELECT password_hash FROM users WHERE user_id=%s", (user["user_id"],), fetch=True)[0]["password_hash"]
    if not verify_password(body.password, stored):
        audit("LIMITS_CHANGE_FAIL", request, user["user_id"], user["username"])
        raise HTTPException(400, "Your password is incorrect.")
    result = limits.set_limits(user["user_id"], body.per_order, body.per_day)
    audit("LIMITS_CHANGE", request, user["user_id"], user["username"])
    return result
