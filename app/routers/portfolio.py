import csv
import io
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Depends, Path, Query, Response
from pydantic import BaseModel, Field
from typing import Literal, Optional
from app.database import query
from app.auth import get_current_user
from app.authz import require_portfolio
from app.services.tax import OversellError, Trade, financial_year, tax_report
from app.services.charges import RATES_AS_OF, RATES_SOURCE, compute_charges
from app.services.trading import TradeError, place_trade
from app.providers import UnknownSymbolError, get_provider
from app.providers.base import now_ist
from app.services.returns import portfolio_returns, sip_returns
from app.services.sips import due_date, instalment_index, trading_day
from datetime import date

router = APIRouter(prefix="/portfolio", tags=["Portfolio"])

TICKER = r"^[A-Za-z0-9&.\-]{1,20}$"


class TradeRequest(BaseModel):
    ticker: str = Field(pattern=TICKER)
    trade_type: Literal["BUY", "SELL"]
    product_type: Literal["CNC", "MIS"] = "CNC"
    order_type: Literal["MARKET", "LIMIT", "SL", "SL-M"] = "MARKET"
    quantity: int = Field(gt=0, le=1_000_000)
    # Only used as the limit for LIMIT orders. Market orders fill at the live price.
    price: Optional[float] = Field(default=None, gt=0, le=10_000_000)
    notes: Optional[str] = Field(default=None, max_length=500)
    # Your own id for this order, reused on every retry: an order sent again is never placed twice.
    client_order_id: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")

class SIPRequest(BaseModel):
    ticker: str = Field(pattern=TICKER)
    amount: float = Field(gt=0, le=10_000_000)
    frequency: Literal["DAILY", "WEEKLY", "MONTHLY", "QUARTERLY"] = "MONTHLY"
    start_date: date

@router.get("/all")
def all_portfolios(user: dict = Depends(get_current_user)):
    return query(
        "SELECT p.*, COUNT(h.holding_id) AS holdings_count FROM portfolios p "
        "LEFT JOIN holdings h ON p.portfolio_id=h.portfolio_id WHERE p.user_id=%s "
        "GROUP BY p.portfolio_id ORDER BY p.is_default DESC",
        (user["user_id"],), fetch=True
    )

@router.get("/{portfolio_id}")
def get_portfolio(portfolio_id: int, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    holdings = query("SELECT * FROM v_portfolio_pnl WHERE portfolio_id=%s ORDER BY current_value DESC", (portfolio_id,), fetch=True)
    ti = sum(float(h["cost_basis"] or 0) for h in holdings)
    tv = sum(float(h["current_value"] or 0) for h in holdings)
    tp = sum(float(h["unrealized_pnl"] or 0) for h in holdings)
    dp = sum(float(h["day_pnl"] or 0) for h in holdings)
    return {
        "portfolio_id": portfolio_id, "holdings": holdings,
        "summary": {
            "total_invested": round(ti, 2), "current_value": round(tv, 2),
            "unrealized_pnl": round(tp, 2), "pnl_pct": round(tp / ti * 100, 2) if ti else 0,
            "day_pnl": round(dp, 2), "holdings_count": len(holdings)
        }
    }

def _market_price(ticker: str) -> float:
    try:
        return get_provider().get_quote(ticker).price
    except UnknownSymbolError:
        raise HTTPException(404, f"Stock '{ticker.upper()}' not found")


@router.get("/charges/preview")
def preview_charges(ticker: str = Query(pattern=TICKER), trade_type: Literal["BUY", "SELL"] = "BUY",
                    product_type: Literal["CNC", "MIS"] = "CNC", quantity: int = Query(gt=0, le=1_000_000),
                    user: dict = Depends(get_current_user)):
    """What a market order would cost right now, before placing it."""
    price = _market_price(ticker)
    c = compute_charges(trade_type, product_type, quantity, price)
    value = round(quantity * price, 2)
    return {
        "ticker": ticker.upper(), "price": price, "quantity": quantity, "value": value,
        "charges": c.to_dict(), "total_charges": float(c.total),
        "net_amount": round(value + float(c.total) if trade_type == "BUY" else value - float(c.total), 2),
        "cash": float(user["balance"]), "rates_as_of": RATES_AS_OF, "rates_source": RATES_SOURCE,
    }


@router.post("/{portfolio_id}/trade")
def execute_trade(portfolio_id: int, trade: TradeRequest, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    try:
        fill = place_trade(
            user_id=user["user_id"], portfolio_id=portfolio_id, ticker=trade.ticker, side=trade.trade_type,
            quantity=trade.quantity, market_price=_market_price(trade.ticker), product=trade.product_type,
            order_type=trade.order_type, limit_price=trade.price, notes=trade.notes,
            client_order_id=trade.client_order_id,
        )
    except TradeError as e:
        raise HTTPException(e.status, str(e))
    return fill.to_dict()


@router.get("/{portfolio_id}/trades")
def trade_history(portfolio_id: int, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    return query(
        "SELECT t.*, s.ticker, s.company, s.exchange FROM trades t JOIN stocks s ON t.stock_id=s.stock_id "
        "WHERE t.portfolio_id=%s ORDER BY t.traded_at DESC",
        (portfolio_id,), fetch=True
    )

DEMO_RUN = r"^[A-Za-z0-9_-]{8,64}$"


@router.get("/{portfolio_id}/connection-demo/{run_id}")
def connection_demo_count(portfolio_id: int, run_id: str = Path(pattern=DEMO_RUN),
                          user: dict = Depends(get_current_user)):
    """How many trades a "cut the connection" demo run really placed, counted in the database.
    The demo tags its orders with the note 'connection-demo:<run_id>'."""
    require_portfolio(portfolio_id, user)
    rows = query("SELECT trade_id FROM trades WHERE portfolio_id=%s AND notes=%s ORDER BY trade_id",
                 (portfolio_id, f"connection-demo:{run_id}"), fetch=True)
    return {"run_id": run_id, "trades": len(rows), "trade_ids": [r["trade_id"] for r in rows]}


@router.get("/{portfolio_id}/pnl")
def pnl_report(portfolio_id: int, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    unrealized = query("SELECT * FROM v_portfolio_pnl WHERE portfolio_id=%s", (portfolio_id,), fetch=True)
    rows = query(
        "SELECT s.ticker, t.trade_type, t.product_type, t.quantity, t.price, "
        "(t.total_charges - t.stt) AS deductible_charges, t.traded_at "
        "FROM trades t JOIN stocks s ON t.stock_id=s.stock_id "
        "WHERE t.portfolio_id=%s ORDER BY t.traded_at ASC, t.trade_id ASC",
        (portfolio_id,), fetch=True
    )
    trades = [
        Trade(r["ticker"], r["trade_type"], r["quantity"], r["price"], r["traded_at"],
              r["deductible_charges"] or 0, r["product_type"] or "CNC")
        for r in rows
    ]
    try:
        report = tax_report(trades)
    except OversellError as e:
        raise HTTPException(409, f"Trade history is inconsistent: {e}")

    # Headline figures for the current financial year, kept under the old keys
    # so the dashboard keeps working.
    current = report["by_financial_year"].get(financial_year(date.today()), {})
    return {
        "unrealized": unrealized,
        "realized": report["lots"],
        "tax_summary": {
            "financial_year": financial_year(date.today()),
            "stcg": current.get("stcg_net", "0.00"),
            "ltcg": current.get("ltcg_net", "0.00"),
            "stcg_tax": current.get("stcg_tax", "0.00"),
            "ltcg_tax": current.get("ltcg_tax", "0.00"),
            "ltcg_exemption_used": current.get("ltcg_exemption_used", "0.00"),
            "estimated_tax": current.get("estimated_tax", "0.00"),
        },
        "tax_by_financial_year": report["by_financial_year"],
        "tax_note": report["note"],
    }

@router.post("/{portfolio_id}/sip", status_code=201)
def create_sip(portfolio_id: int, sip: SIPRequest, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    today = now_ist().date()
    if sip.start_date < today:
        # A start date in the past would buy at prices you already know.
        raise HTTPException(422, "The start date can't be in the past.")
    if sip.start_date > today + timedelta(days=366):
        raise HTTPException(422, "Start within the next year.")
    stocks = query("SELECT stock_id, ticker, current_price FROM stocks WHERE ticker=%s AND active = TRUE",
                   (sip.ticker.upper(),), fetch=True)
    if not stocks:
        raise HTTPException(404, "Stock not found")
    first = trading_day(sip.start_date)
    sip_id = query(
        "INSERT INTO sip_plans (portfolio_id, stock_id, amount, frequency, start_date, next_due) VALUES (%s,%s,%s,%s,%s,%s)",
        (portfolio_id, stocks[0]["stock_id"], sip.amount, sip.frequency, sip.start_date, first),
        return_lastrowid=True,
    )
    note = ""
    price = float(stocks[0]["current_price"] or 0)
    if price and sip.amount < price:
        note = f" Note: ₹{sip.amount:,.0f} is less than one share at today's price (₹{price:,.2f}), so it may buy nothing."
    return {"sip_id": sip_id, "first_instalment": first.isoformat(),
            "message": f"SIP of ₹{sip.amount:,.0f} {sip.frequency.lower()} in {sip.ticker.upper()} starts {first:%d %b %Y}.{note}"}


@router.get("/{portfolio_id}/sip")
def get_sips(portfolio_id: int, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    rows = sip_returns(portfolio_id)
    # Older field names, so existing screens keep working.
    for r in rows:
        r["total_invested"] = r["invested"]
        r["sip_return_pct"] = r["gain_pct"]
        r["installments_done"] = r["instalments"]
    return rows


class SIPUpdate(BaseModel):
    is_active: bool


@router.patch("/{portfolio_id}/sip/{sip_id}")
def update_sip(portfolio_id: int, sip_id: int, body: SIPUpdate, user: dict = Depends(get_current_user)):
    """Pause or resume a SIP. Resuming doesn't buy the instalments missed while paused."""
    require_portfolio(portfolio_id, user)
    rows = query("SELECT * FROM sip_plans WHERE sip_id=%s AND portfolio_id=%s", (sip_id, portfolio_id), fetch=True)
    if not rows:
        raise HTTPException(404, "SIP not found")
    sp = rows[0]
    next_due = sp["next_due"]
    if body.is_active and not sp["is_active"]:
        today = now_ist().date()
        n = instalment_index(sp["start_date"], sp["frequency"], next_due)
        while next_due < today:  # skip what was missed while paused
            n += 1
            next_due = trading_day(due_date(sp["start_date"], sp["frequency"], n))
    query("UPDATE sip_plans SET is_active=%s, next_due=%s WHERE sip_id=%s", (body.is_active, next_due, sip_id))
    return {"sip_id": sip_id, "is_active": body.is_active, "next_due": next_due.isoformat()}


@router.get("/{portfolio_id}/returns")
def returns(portfolio_id: int, user: dict = Depends(get_current_user)):
    """XIRR for the portfolio and each SIP, and the same cash flows invested in the NIFTY 50."""
    require_portfolio(portfolio_id, user)
    return portfolio_returns(portfolio_id)


def _csv_cell(value) -> str:
    """Spreadsheets run cells that start with = + - @ as formulas; text cells get a leading quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


@router.get("/{portfolio_id}/tax-report.csv")
def tax_report_csv(portfolio_id: int, fy: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                   user: dict = Depends(get_current_user)):
    """Realised gains for one financial year (default: the current one), as a CSV file."""
    portfolio = require_portfolio(portfolio_id, user)
    report = pnl_report(portfolio_id, user)
    fy = fy or report["tax_summary"]["financial_year"]
    lots = [l for l in report["realized"] if financial_year(date.fromisoformat(l["sell_date"])) == fy]
    summary = report["tax_by_financial_year"].get(fy, {})

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_csv_cell(f"Dalal Street Pro capital gains estimate, FY {fy}, portfolio: {portfolio['name']}")])
    w.writerow(["Estimate before surcharge and 4% cess. Delivery trades only. Not tax advice."])
    w.writerow([])
    w.writerow(["Stock", "Quantity", "Buy date", "Sell date", "Cost incl. charges (Rs)", "Sale value after charges (Rs)",
                "Gain (Rs)", "Type"])
    for l in lots:
        w.writerow([_csv_cell(l["ticker"]), l["quantity"], l["buy_date"], l["sell_date"], l["cost"], l["proceeds"],
                    l["gain"], "Long-term" if l["term"] == "LTCG" else "Short-term"])
    w.writerow([])
    labels = {"stcg_net": "Net short-term gain", "ltcg_net": "Net long-term gain",
              "ltcg_exemption_used": "LTCG exemption used", "taxable_stcg": "Taxable short-term gain",
              "taxable_ltcg": "Taxable long-term gain", "stcg_tax": "Short-term tax", "ltcg_tax": "Long-term tax",
              "estimated_tax": "Estimated tax", "unused_loss": "Loss not set off this year"}
    for key, label in labels.items():
        w.writerow([label, summary.get(key, "0.00")])
    filename = f"capital-gains-FY{fy}-portfolio{portfolio_id}.csv"
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})
