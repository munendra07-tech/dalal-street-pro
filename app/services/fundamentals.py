"""Cache key ratios for a stock in the fundamentals table.

The ratios come from the active data provider. The simulated market has
illustrative ratios; Fyers has none, so with DATA_PROVIDER=fyers the cached
values are left as they are.
"""
from __future__ import annotations

import math

from app.database import query
from app.providers import get_provider


def _clean(value):
    """Convert NaN/infinite values to None for the database."""
    if value is None:
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def sync_fundamentals_for_stock(stock_id: int, ticker: str) -> bool:
    """Fetch ratios from the provider and upsert them. False when none are available."""
    try:
        data = get_provider().get_fundamentals(ticker)
    except Exception as exc:  # noqa: BLE001
        print(f"Fundamentals sync failed for {ticker}: {exc}")
        return False
    if not data:
        return False

    query(
        """
        INSERT INTO fundamentals
            (stock_id, pe_ratio, pb_ratio, eps, roe, dividend_yield, market_cap, book_value, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (stock_id) DO UPDATE SET
            pe_ratio = EXCLUDED.pe_ratio,
            pb_ratio = EXCLUDED.pb_ratio,
            eps = EXCLUDED.eps,
            roe = EXCLUDED.roe,
            dividend_yield = EXCLUDED.dividend_yield,
            market_cap = EXCLUDED.market_cap,
            book_value = EXCLUDED.book_value,
            source = EXCLUDED.source
        """,
        (
            stock_id,
            _clean(data.get("pe_ratio")),
            _clean(data.get("pb_ratio")),
            _clean(data.get("eps")),
            _clean(data.get("roe")),
            _clean(data.get("dividend_yield")),
            int(data["market_cap"]) if data.get("market_cap") else None,
            _clean(data.get("book_value")),
            data.get("source", get_provider().name)[:50],
        ),
    )
    return True
