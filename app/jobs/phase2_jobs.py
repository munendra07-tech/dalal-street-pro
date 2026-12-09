"""Scheduled market-data jobs.

They ask the active data provider (DATA_PROVIDER) for prices and store them in
the tables the rest of the app reads: stocks (latest quote) and price_history
(daily bars). Each run is recorded in data_sync_log.
"""
from __future__ import annotations

import logging
from datetime import timedelta

import pandas as pd

from app.database import query, query_many
from app.providers import get_provider
from app.providers.base import now_ist

logger = logging.getLogger(__name__)

UPSERT_BAR = """
    INSERT INTO price_history (stock_id, open_price, high_price, low_price, close_price, volume, recorded_at)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (stock_id, recorded_at) DO UPDATE SET
        open_price = EXCLUDED.open_price,
        high_price = EXCLUDED.high_price,
        low_price = EXCLUDED.low_price,
        close_price = EXCLUDED.close_price,
        volume = EXCLUDED.volume
"""


def _active_stocks() -> list[dict]:
    return query("SELECT stock_id, ticker FROM stocks WHERE active = TRUE ORDER BY stock_id", fetch=True) or []


def _log_start(job: str) -> int | None:
    try:
        return query("INSERT INTO data_sync_log (job_name) VALUES (%s)", (job,), return_lastrowid=True)
    except RuntimeError:
        return None  # logging must never stop the job


def _log_end(sync_id: int | None, ok: int, failed: int, error: str | None = None) -> None:
    if sync_id is None:
        return
    status = "SUCCESS" if failed == 0 else ("PARTIAL" if ok else "FAILED")
    try:
        query(
            "UPDATE data_sync_log SET completed_at = app_now(), status = %s, records_processed = %s, "
            "records_failed = %s, error_message = %s WHERE sync_id = %s",
            (status, ok, failed, error, sync_id),
        )
    except RuntimeError:
        pass


def bar_rows(stock_id: int, df: pd.DataFrame) -> list[tuple]:
    return [
        (
            stock_id,
            round(float(r.Open), 2),
            round(float(r.High), 2),
            round(float(r.Low), 2),
            round(float(r.Close), 2),
            int(r.Volume),
            idx.date(),
        )
        for idx, r in df.iterrows()
        if pd.notna(r.Close)
    ]


def store_history(stock_id: int, ticker: str, start, end=None) -> int:
    df = get_provider().get_history(ticker, start, end)
    return query_many(UPSERT_BAR, bar_rows(stock_id, df)) if not df.empty else 0


def update_stock_quotes() -> dict:
    """Write the latest quote of every active stock into the stocks table."""
    stocks = _active_stocks()
    sync_id = _log_start("update_stock_quotes")
    try:
        quotes = get_provider().get_quotes([s["ticker"] for s in stocks])
    except Exception as e:  # noqa: BLE001
        logger.exception("Quote update failed")
        _log_end(sync_id, 0, len(stocks), str(e)[:500])
        return {"success": 0, "failed": len(stocks), "stocks": len(stocks)}

    rows = [
        (q.price, q.prev_close, q.high, q.low, q.volume, s["stock_id"])
        for s in stocks
        if (q := quotes.get(s["ticker"]))
    ]
    query_many(
        "UPDATE stocks SET current_price = %s, prev_close = %s, day_high = %s, day_low = %s, volume = %s "
        "WHERE stock_id = %s",
        rows,
    )
    failed = len(stocks) - len(rows)
    _log_end(sync_id, len(rows), failed)
    logger.info("Stock quote update completed: success=%s failed=%s", len(rows), failed)
    return {"success": len(rows), "failed": failed, "stocks": len(stocks)}


def sync_recent_prices() -> dict:
    """Upsert the last week of daily bars, including today's bar while the market is open."""
    return _sync_bars("sync_recent_prices", days=7)


def sync_daily_prices(years: int = 5) -> dict:
    """Upsert several years of daily bars and refresh 52-week highs and lows."""
    result = _sync_bars("sync_daily_prices", days=365 * years + 2)
    refresh_52_week_range()
    return result


def _sync_bars(job: str, days: int) -> dict:
    stocks = _active_stocks()
    sync_id = _log_start(job)
    start = now_ist().date() - timedelta(days=days)
    ok = failed = 0
    last_error = None
    for s in stocks:
        try:
            store_history(s["stock_id"], s["ticker"], start)
            ok += 1
        except Exception as e:  # noqa: BLE001
            failed += 1
            last_error = f"{s['ticker']}: {e}"
            logger.exception("%s failed for %s", job, s["ticker"])
    _log_end(sync_id, ok, failed, last_error[:500] if last_error else None)
    logger.info("%s completed: success=%s failed=%s", job, ok, failed)
    return {"success": ok, "failed": failed, "stocks": len(stocks)}


def refresh_52_week_range() -> int:
    return query(
        """
        UPDATE stocks s
        SET week_52_high = r.hi, week_52_low = r.lo
        FROM (
            SELECT stock_id, MAX(high_price) AS hi, MIN(low_price) AS lo
            FROM price_history
            WHERE recorded_at >= app_today() - 365
            GROUP BY stock_id
        ) r
        WHERE r.stock_id = s.stock_id
        """
    )


def refresh_market() -> dict:
    """The frequent job: latest quotes plus this week's bars."""
    return {"quotes": update_stock_quotes(), "bars": sync_recent_prices()}
