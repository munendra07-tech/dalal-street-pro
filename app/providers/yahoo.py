"""Yahoo Finance via yfinance. For experiments on your own machine only.

Yahoo's data is for personal use, so never set DATA_PROVIDER=yahoo on the
public site. yfinance is unofficial and breaks when Yahoo changes its pages.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from app.providers.base import (
    HISTORY_COLUMNS,
    INDEX_SYMBOL,
    MarketDataProvider,
    ProviderError,
    Quote,
    empty_history,
    normalize_symbol,
    now_ist,
)


def to_yahoo(symbol: str) -> str:
    sym = normalize_symbol(symbol)
    return "^NSEI" if sym == INDEX_SYMBOL else f"{sym}.NS"


class YahooProvider(MarketDataProvider):
    name = "Yahoo Finance (personal use)"
    simulated = False

    def __init__(self):
        try:
            import yfinance  # noqa: F401
        except ImportError as e:  # pragma: no cover
            raise ProviderError("pip install yfinance to use DATA_PROVIDER=yahoo") from e

    def _ticker(self, symbol: str):
        import yfinance as yf

        return yf.Ticker(to_yahoo(symbol))

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        out = {}
        for raw in symbols:
            sym = normalize_symbol(raw)
            df = self._ticker(sym).history(period="5d", interval="1d", auto_adjust=False)
            if df is None or len(df) < 2:
                continue
            last, prev = df.iloc[-1], df.iloc[-2]
            out[sym] = Quote(
                symbol=sym,
                price=round(float(last["Close"]), 2),
                open=round(float(last["Open"]), 2),
                high=round(float(last["High"]), 2),
                low=round(float(last["Low"]), 2),
                prev_close=round(float(prev["Close"]), 2),
                volume=int(last["Volume"]),
                as_of=now_ist(),
                source=self.name,
            )
        return out

    def get_history(self, symbol: str, start: date, end: date | None = None) -> pd.DataFrame:
        end = end or now_ist().date()
        df = self._ticker(symbol).history(start=start, end=end + timedelta(days=1), interval="1d", auto_adjust=False)
        if df is None or df.empty:
            return empty_history()
        df = df[HISTORY_COLUMNS].copy()
        df.index = pd.DatetimeIndex(df.index.tz_localize(None).normalize(), name="Date")
        return df

    def get_fundamentals(self, symbol: str) -> dict | None:
        info = self._ticker(symbol).info or {}
        if not info:
            return None
        roe = info.get("returnOnEquity")
        dy = info.get("dividendYield")
        return {
            "pe_ratio": info.get("trailingPE"),
            "pb_ratio": info.get("priceToBook"),
            "eps": info.get("trailingEps"),
            "book_value": info.get("bookValue"),
            "roe": round(roe * 100, 2) if roe is not None else None,
            # yfinance has returned this both as a fraction and as a percent over time.
            "dividend_yield": (round(dy * 100, 2) if dy is not None and dy < 1 else dy),
            "market_cap": info.get("marketCap"),
            "source": self.name,
        }
