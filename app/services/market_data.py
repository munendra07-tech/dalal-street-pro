"""Stock lookups shared by the routers.

Prices and ratios come from app.providers; this module only resolves a ticker
to a row in the stocks table.
"""
from __future__ import annotations

from app.database import query
from app.providers import normalize_symbol


def normalize_ticker(ticker: str) -> str:
    """'reliance', 'RELIANCE.NS' -> 'RELIANCE' (the form stored in the stocks table)."""
    return normalize_symbol(ticker)


def find_stock(ticker: str) -> dict | None:
    rows = query("SELECT * FROM stocks WHERE ticker = %s", (normalize_ticker(ticker),), fetch=True)
    return rows[0] if rows else None


def get_or_create_stock(ticker: str) -> dict:
    """Return the stock row. Raises LookupError when the stock is not in the app's universe.

    Stocks are added by the seed script (python -m scripts.seed_demo), not on
    demand, so a typo in a URL can't create junk rows.
    """
    stock = find_stock(ticker)
    if not stock:
        raise LookupError(f"Unknown stock: {normalize_ticker(ticker)}")
    return stock


def sync_news_for_stock(stock_id: int, ticker: str):
    """Placeholder: no news source is connected yet."""
    return 0
