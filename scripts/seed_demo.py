"""Set up the stocks, price history, fundamentals and guest demo accounts.

Run once after creating the database (and again any time you want a fresh demo):

    python -m scripts.seed_demo
    python -m scripts.seed_demo --skip-history   # faster: stocks, quotes and demo accounts only

It uses whichever DATA_PROVIDER is set. With the default (fake) it needs no
API key or internet connection.
"""
from __future__ import annotations

import argparse
import sys
import time

from dotenv import load_dotenv


def seed_stocks() -> int:
    from app.database import query, query_many
    from app.providers.fake import FakeProvider
    from app.providers.universe import UNIVERSE

    fake = FakeProvider()
    quotes = fake.get_quotes([s.symbol for s in UNIVERSE])
    rows = [
        (
            s.symbol, s.company, "NSE", s.sector, s.industry, s.cap,
            quotes[s.symbol].price, quotes[s.symbol].prev_close,
            s.face_value, s.pe, s.pb, s.div_yield, s.fo,
        )
        for s in UNIVERSE
    ]
    query_many(
        """
        INSERT INTO stocks (ticker, company, exchange, sector, industry, market_cap_cat, current_price, prev_close,
                            face_value, pe_ratio, pb_ratio, dividend_yield, is_fo_enabled, active)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,TRUE)
        ON CONFLICT (ticker) DO UPDATE SET
            company = EXCLUDED.company, sector = EXCLUDED.sector, industry = EXCLUDED.industry,
            market_cap_cat = EXCLUDED.market_cap_cat, face_value = EXCLUDED.face_value,
            pe_ratio = EXCLUDED.pe_ratio, pb_ratio = EXCLUDED.pb_ratio, dividend_yield = EXCLUDED.dividend_yield,
            is_fo_enabled = EXCLUDED.is_fo_enabled, active = TRUE
        """,
        rows,
    )
    # Stocks from older seeds that the market doesn't cover stay in the table
    # (old trades may point at them) but stop being refreshed or listed.
    symbols = [s.symbol for s in UNIVERSE]
    placeholders = ",".join(["%s"] * len(symbols))
    query(f"UPDATE stocks SET active = FALSE WHERE ticker NOT IN ({placeholders})", tuple(symbols))
    return len(rows)


def seed_dividends() -> int:
    """One upcoming simulated dividend for each stock that pays one, dated from today."""
    import zlib
    from datetime import timedelta

    from app.database import query, query_many
    from app.providers.base import now_ist
    from app.providers.universe import UNIVERSE

    today = now_ist().date()
    stocks = {r["ticker"]: (r["stock_id"], float(r["current_price"]))
              for r in query("SELECT stock_id, ticker, current_price FROM stocks WHERE active", fetch=True)}
    rows = []
    for s in UNIVERSE:
        if s.div_yield < 1.0 or s.symbol not in stocks:
            continue
        stock_id, price = stocks[s.symbol]
        ex = today + timedelta(days=10 + zlib.crc32(s.symbol.encode()) % 110)  # spread over the next ~4 months
        amount = round(price * s.div_yield / 100 * 0.6, 1)  # a final dividend: most of the yearly payout
        rows.append((stock_id, amount, "FINAL", ex, ex + timedelta(days=1), ex + timedelta(days=21)))
    query("DELETE FROM dividends")
    query_many("INSERT INTO dividends (stock_id, amount_per_share, dividend_type, ex_date, record_date, pay_date) "
               "VALUES (%s,%s,%s,%s,%s,%s)", rows)
    return len(rows)


def main(argv=None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-history", action="store_true", help="don't backfill 5 years of daily prices")
    args = parser.parse_args(argv)

    from app.demo import reset_all
    from app.jobs.phase2_jobs import refresh_52_week_range, sync_daily_prices, update_stock_quotes
    from app.database import query
    from app.providers import get_provider
    from app.services.fundamentals import sync_fundamentals_for_stock

    provider = get_provider()
    print(f"Data provider: {provider.name}")
    t = time.time()

    print(f"Stocks: {seed_stocks()} upserted")

    if not args.skip_history:
        result = sync_daily_prices(years=5)
        print(f"Price history: {result['success']} stocks backfilled, {result['failed']} failed")
    else:
        refresh_52_week_range()

    q = update_stock_quotes()
    print(f"Quotes: {q['success']} updated")

    stocks = query("SELECT stock_id, ticker FROM stocks WHERE active = TRUE", fetch=True)
    done = sum(sync_fundamentals_for_stock(s["stock_id"], s["ticker"]) for s in stocks)
    print(f"Fundamentals: {done} of {len(stocks)} stored")

    print(f"Dividends: {seed_dividends()} upcoming (simulated)")

    users = reset_all()
    print("Demo accounts: " + ", ".join(f"{k} (user {v})" for k, v in users.items()))
    print(f"Done in {time.time() - t:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
