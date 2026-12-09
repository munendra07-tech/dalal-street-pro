from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from app.database import query
from app.auth import get_current_user
from app.authz import DEMO_PREFIX, require_portfolio
from app.providers import INDEX_SYMBOL, ProviderError, get_provider
from app.providers.base import normalize_symbol, now_ist
from app.security import limit as rate_limited
from app.services.returns import portfolio_returns
from app.services.sip_vs_lumpsum import MAX_AMOUNT, MIN_AMOUNT, YEARS_ALLOWED, compare
from app.services.sips import _add_months

router = APIRouter(prefix="/analytics", tags=["Analytics"])

def _live_indices() -> list[dict]:
    """NIFTY 50 from the active data provider (the only index every provider has)."""
    try:
        q = get_provider().get_quote(INDEX_SYMBOL)
    except ProviderError:
        return []
    return [{"name": "NIFTY50", "value": q.price, "change_pct": q.change_pct, "recorded_at": q.as_of.isoformat(),
             "source": q.source}]


@router.get("/market-overview")
def market_overview():
    return {
        "indices": _live_indices(),
        "gainers": query(
            "SELECT ticker,company,sector,current_price,prev_close,"
            "ROUND((current_price-prev_close)/prev_close*100,2) AS change_pct "
            "FROM stocks WHERE active = TRUE AND prev_close>0 ORDER BY change_pct DESC LIMIT 5", fetch=True
        ),
        "losers": query(
            "SELECT ticker,company,sector,current_price,prev_close,"
            "ROUND((current_price-prev_close)/prev_close*100,2) AS change_pct "
            "FROM stocks WHERE active = TRUE AND prev_close>0 ORDER BY change_pct ASC LIMIT 5", fetch=True
        ),
        "news": query(
            "SELECT n.*,s.ticker FROM market_news n LEFT JOIN stocks s ON n.stock_id=s.stock_id "
            "ORDER BY n.published_at DESC LIMIT 8", fetch=True
        ),
    }

@router.get("/leaderboard")
def leaderboard(user: dict = Depends(get_current_user)):
    """Top 10 by total wealth. Other users' names are masked; demo accounts are left out."""
    rows = query("""
        WITH uw AS (
            SELECT u.user_id, u.username, u.risk_profile, u.balance,
                   COALESCE(SUM(v.current_value),0) AS hv,
                   COALESCE(SUM(v.unrealized_pnl),0) AS tp
            FROM users u
            LEFT JOIN portfolios p ON u.user_id=p.user_id
            LEFT JOIN v_portfolio_pnl v ON p.portfolio_id=v.portfolio_id
            WHERE u.is_active AND u.username NOT LIKE %s
            GROUP BY u.user_id, u.username, u.risk_profile, u.balance
        )
        SELECT user_id, username, risk_profile, ROUND(balance+hv,2) AS total_wealth, ROUND(tp,2) AS unrealized_pnl,
               RANK() OVER (ORDER BY balance+hv DESC) AS wealth_rank
        FROM uw ORDER BY wealth_rank LIMIT 10
    """, (DEMO_PREFIX + "%",), fetch=True)

    def mask(name: str) -> str:
        return name[0] + "*" * max(3, len(name) - 2) + name[-1] if len(name) > 2 else "***"

    return [
        {
            "rank": r["wealth_rank"],
            "username": r["username"] if r["user_id"] == user["user_id"] else mask(r["username"]),
            "is_you": r["user_id"] == user["user_id"],
            "risk_profile": r["risk_profile"],
            "total_wealth": r["total_wealth"],
            "unrealized_pnl": r["unrealized_pnl"],
        }
        for r in rows
    ]


@router.get("/sector-breakdown/{portfolio_id}")
def sector_breakdown(portfolio_id: int, user: dict = Depends(get_current_user)):
    require_portfolio(portfolio_id, user)
    return query("""
        SELECT s.sector, COUNT(*) AS stocks,
               ROUND(SUM(v.current_value),2) AS total_value,
               ROUND(SUM(v.unrealized_pnl),2) AS total_pnl,
               ROUND(AVG(v.pnl_pct),2) AS avg_pnl_pct,
               ROUND(SUM(v.current_value)/SUM(SUM(v.current_value)) OVER()*100,2) AS allocation_pct
        FROM v_portfolio_pnl v JOIN stocks s ON v.ticker=s.ticker
        WHERE v.portfolio_id=%s GROUP BY s.sector ORDER BY total_value DESC
    """, (portfolio_id,), fetch=True)

@router.get("/benchmark/{portfolio_id}")
def benchmark(portfolio_id: int, user: dict = Depends(get_current_user)):
    """Your returns against the same cash flows invested in the NIFTY 50 (see app/services/returns.py)."""
    require_portfolio(portfolio_id, user)
    r = portfolio_returns(portfolio_id)
    return {
        **r,
        # Older field names used by the dashboard.
        "portfolio_return_pct": r["portfolio"]["gain_pct"],
        "alpha_vs_nifty": r["alpha_pct"],
    }


@router.get("/breadth")
def market_breadth():
    """
    Section 21: market-wide advance/decline based on the `stocks` table's
    current_price vs prev_close, which is kept fresh by the
    update_stock_quotes sync job. Real counts from real data -- no
    fabricated breadth numbers.
    """
    rows = query(
        """
        SELECT
            SUM(CASE WHEN current_price > prev_close THEN 1 ELSE 0 END) AS advancing,
            SUM(CASE WHEN current_price < prev_close THEN 1 ELSE 0 END) AS declining,
            SUM(CASE WHEN current_price = prev_close THEN 1 ELSE 0 END) AS unchanged,
            SUM(CASE WHEN current_price >= week_52_high THEN 1 ELSE 0 END) AS new_52w_highs,
            SUM(CASE WHEN current_price <= week_52_low THEN 1 ELSE 0 END) AS new_52w_lows,
            SUM(CASE WHEN current_price > prev_close THEN volume ELSE 0 END) AS advancing_volume,
            SUM(CASE WHEN current_price < prev_close THEN volume ELSE 0 END) AS declining_volume
        FROM stocks WHERE active = TRUE AND prev_close > 0
        """,
        fetch=True,
    )
    r = rows[0] if rows else {}
    adv, dec = r.get("advancing") or 0, r.get("declining") or 0
    r["advance_decline_ratio"] = round(adv / dec, 2) if dec else None
    return r


@router.get("/sectors")
def sector_performance():
    """
    Section 22: market-wide (not per-portfolio) sector analytics --
    return, momentum proxy, breadth, and top/weakest stock per sector.
    """
    sectors = query(
        """
        SELECT
            sector,
            COUNT(*) AS stock_count,
            ROUND(AVG((current_price - prev_close) / NULLIF(prev_close, 0) * 100), 2) AS avg_change_pct,
            SUM(CASE WHEN current_price > prev_close THEN 1 ELSE 0 END) AS advancing,
            SUM(CASE WHEN current_price < prev_close THEN 1 ELSE 0 END) AS declining
        FROM stocks
        WHERE active = TRUE AND prev_close > 0 AND sector IS NOT NULL
        GROUP BY sector
        ORDER BY avg_change_pct DESC
        """,
        fetch=True,
    )
    for s in sectors:
        top = query(
            """
            SELECT ticker, ROUND((current_price-prev_close)/NULLIF(prev_close,0)*100,2) AS change_pct
            FROM stocks WHERE sector=%s AND active=TRUE AND prev_close>0
            ORDER BY change_pct DESC LIMIT 1
            """, (s["sector"],), fetch=True,
        )
        weak = query(
            """
            SELECT ticker, ROUND((current_price-prev_close)/NULLIF(prev_close,0)*100,2) AS change_pct
            FROM stocks WHERE sector=%s AND active=TRUE AND prev_close>0
            ORDER BY change_pct ASC LIMIT 1
            """, (s["sector"],), fetch=True,
        )
        s["top_stock"] = top[0] if top else None
        s["weakest_stock"] = weak[0] if weak else None
    return sectors


@router.get("/dividends/{user_id}")
def dividends(user_id: int, user: dict = Depends(get_current_user)):
    if user_id != user["user_id"]:
        raise HTTPException(404, "Not found")
    d = query("SELECT * FROM v_dividend_income WHERE user_id=%s ORDER BY ex_date ASC", (user_id,), fetch=True)
    return {"dividends": d, "total_projected_income": round(sum(float(x["income_earned"] or 0) for x in d), 2)}


@router.get("/sip-vs-lumpsum", dependencies=[Depends(rate_limited("sip-vs-lumpsum", 30, 60))])
def sip_vs_lumpsum(
    ticker: str = Query(..., min_length=1, max_length=20),
    amount: float = Query(5000, ge=MIN_AMOUNT, le=MAX_AMOUNT),
    years: int = Query(5),
    user: dict = Depends(get_current_user),
):
    """Monthly SIP vs the same total invested on day one, on past prices."""
    if years not in YEARS_ALLOWED:
        raise HTTPException(422, f"years must be one of {', '.join(map(str, YEARS_ALLOWED))}")
    sym = normalize_symbol(ticker)
    if sym == INDEX_SYMBOL:
        raise HTTPException(422, "Pick a stock; the NIFTY 50 is already shown for comparison")
    provider = get_provider()
    today = now_ist().date()
    start = _add_months(today, -12 * years)
    try:
        closes = provider.get_history(sym, start - timedelta(days=10), today)["Close"]
        index = provider.get_history(INDEX_SYMBOL, start - timedelta(days=10), today)["Close"]
    except ProviderError:
        raise HTTPException(503, "Prices are unavailable right now")
    if closes.empty:
        raise HTTPException(404, f"No price history for {sym}")
    try:
        result = compare(closes, amount, start, today, index)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ticker": sym, "years": years, "data_source": provider.name, **result}
