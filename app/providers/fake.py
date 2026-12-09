"""Simulated NSE market. No network, no API key, the same numbers every run.

How the prices are made
-----------------------
* Daily closes: a market factor (the simulated NIFTY 50) plus a stock-specific
  random walk. The whole path is generated once from SIM_START to SIM_END and
  then cut at today, so history never changes as days pass. Each stock has its
  own fixed random seed, so RELIANCE on 3 March 2023 always has the same price.
* The stock-specific part is pulled most of the way back to the stock's own
  trend, so no stock ends up 100 times higher by luck.
* The market factor includes a scripted crash from 20 February to 23 March
  2020 and a recovery after it, so charts and drawdowns look believable.
* Trading days are Monday to Friday. Exchange holidays are not modelled.
* Today, during market hours (9:15 am to 3:30 pm IST), the price moves along a
  15-second path that ends exactly at today's close (a Brownian bridge), so a
  page refresh shows a new price without any background job or stored state.
  Before the open the quote is yesterday's close; after the close it is today's.

Every price from here is labelled simulated (provider.simulated is True).
"""
from __future__ import annotations

import zlib
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Callable

import numpy as np
import pandas as pd

from app.providers.base import (
    HISTORY_COLUMNS,
    INDEX_SYMBOL,
    IST,
    MarketDataProvider,
    Quote,
    empty_history,
    normalize_symbol,
    now_ist,
)
from app.providers.universe import BY_SYMBOL, INDEX_START, SIM_START, SimStock

SIM_END = date(2030, 12, 31)
TREND_PULL = 0.9  # share of the random drift removed from each stock's path

OPEN = time(9, 15)
CLOSE = time(15, 30)
STEP_SECONDS = 15
STEPS_PER_DAY = int((CLOSE.hour * 60 + CLOSE.minute - OPEN.hour * 60 - OPEN.minute) * 60 / STEP_SECONDS)  # 1500

TRADING_DAYS_PER_YEAR = 252
MARKET_DRIFT = float(np.log1p(0.11))  # 11% a year, as a log return
MAX_STOCK_DRIFT = 0.35  # cap on a stock's yearly trend
MARKET_VOL = 0.15
CRASH = (date(2020, 2, 20), date(2020, 3, 23), -0.014)  # start, end, mean daily log return
RECOVERY = (date(2020, 3, 24), date(2020, 8, 31), 0.0025)

# Typical daily traded value in rupees, used to size simulated volume.
TURNOVER = {"LARGE_CAP": 6e9, "MID_CAP": 1.5e9, "SMALL_CAP": 3e8}


def _seed(*parts) -> int:
    return zlib.crc32("|".join(str(p) for p in parts).encode())


def trading_days(start: date, end: date) -> pd.DatetimeIndex:
    """Weekdays from start to end inclusive."""
    if end < start:
        return pd.DatetimeIndex([], name="Date")
    return pd.bdate_range(start, end, name="Date")


@lru_cache(maxsize=1)
def _market_returns() -> pd.Series:
    days = trading_days(SIM_START, SIM_END)
    rng = np.random.default_rng(_seed("MARKET"))
    mu = MARKET_DRIFT / TRADING_DAYS_PER_YEAR
    sigma = MARKET_VOL / np.sqrt(TRADING_DAYS_PER_YEAR)
    r = rng.normal(mu, sigma, len(days))
    d = days.date
    for start, end, mean in (CRASH, RECOVERY):
        mask = (d >= start) & (d <= end)
        r[mask] = rng.normal(mean, sigma * (2.5 if mean < 0 else 1.2), mask.sum())
    return pd.Series(r, index=days)


def _daily_bars(symbol: str, last_day: date) -> pd.DataFrame:
    """Daily OHLCV for one symbol from SIM_START to last_day."""
    return _full_bars(symbol).loc[: pd.Timestamp(last_day)]


@lru_cache(maxsize=64)
def _full_bars(symbol: str) -> pd.DataFrame:
    """Daily OHLCV for one symbol over the whole simulation, SIM_START to SIM_END."""
    market = _market_returns()
    days = market.index
    n = len(days)
    if n == 0:
        return empty_history()

    if symbol == INDEX_SYMBOL:
        rets = market.to_numpy()
        start_price, day_vol, volume_base = INDEX_START, MARKET_VOL / np.sqrt(TRADING_DAYS_PER_YEAR), 0
    else:
        s: SimStock = BY_SYMBOL[symbol]
        rng = np.random.default_rng(_seed("STOCK", symbol))
        beta = float(np.clip(rng.normal(1.0, 0.25), 0.5, 1.5))
        day_vol = s.vol / np.sqrt(TRADING_DAYS_PER_YEAR)
        market_part = beta * MARKET_VOL / np.sqrt(TRADING_DAYS_PER_YEAR)
        idio_vol = float(np.sqrt(max(day_vol**2 - market_part**2, (0.4 * day_vol) ** 2)))
        drift = float(np.log1p(min(s.drift, MAX_STOCK_DRIFT)))
        idio_mu = drift / TRADING_DAYS_PER_YEAR - beta * MARKET_DRIFT / TRADING_DAYS_PER_YEAR
        idio = rng.normal(0, idio_vol, n)
        idio -= TREND_PULL * idio.sum() / n
        rets = beta * market.to_numpy() + idio_mu + idio
        start_price = s.start_price
        volume_base = TURNOVER.get(s.cap, 1e9)

    rng = np.random.default_rng(_seed("BARS", symbol))
    close = start_price * np.exp(np.cumsum(rets))
    prev_close = np.concatenate([[start_price], close[:-1]])
    open_ = prev_close * np.exp(rng.normal(0, day_vol * 0.3, n))
    spread_hi = np.abs(rng.normal(0, day_vol * 0.6, n))
    spread_lo = np.abs(rng.normal(0, day_vol * 0.6, n))
    high = np.maximum(open_, close) * np.exp(spread_hi)
    low = np.minimum(open_, close) * np.exp(-spread_lo)
    if volume_base:
        volume = (volume_base / close) * rng.lognormal(0, 0.35, n) * (1 + 8 * np.abs(rets))
    else:
        volume = np.zeros(n)

    df = pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume.astype("int64")},
        index=days,
    )
    df[["Open", "High", "Low", "Close"]] = df[["Open", "High", "Low", "Close"]].round(2)
    return df[HISTORY_COLUMNS]


def _intraday_path(symbol: str, day: date, open_: float, close: float) -> np.ndarray:
    """Log-price path over the session, starting at open and ending at close."""
    rng = np.random.default_rng(_seed("INTRADAY", symbol, day.isoformat()))
    steps = rng.normal(0, 1, STEPS_PER_DAY)
    walk = np.concatenate([[0.0], np.cumsum(steps)])
    t = np.linspace(0, 1, STEPS_PER_DAY + 1)
    bridge = walk - t * walk[-1]
    # Scale the wiggle so it is about a third of the day's move or 0.3%, whichever is larger.
    target = abs(np.log(close / open_))
    scale = max(target / 3, 0.003) / (np.std(bridge) or 1)
    return np.log(open_) + bridge * scale + t * np.log(close / open_)


class FakeProvider(MarketDataProvider):
    name = "Simulated market"
    simulated = True

    def __init__(self, clock: Callable[[], datetime] | None = None):
        self._clock = clock or now_ist

    # ---- helpers ----

    def _now(self) -> datetime:
        now = self._clock()
        return now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)

    @staticmethod
    def known(symbol: str) -> bool:
        return symbol == INDEX_SYMBOL or symbol in BY_SYMBOL

    def _session_position(self, now: datetime) -> float | None:
        """Fraction of today's session done: None before open, 1.0 after close."""
        if now.weekday() >= 5:
            return None
        t = now.time()
        if t < OPEN:
            return None
        if t >= CLOSE:
            return 1.0
        elapsed = (now - now.replace(hour=OPEN.hour, minute=OPEN.minute, second=0, microsecond=0)).total_seconds()
        return elapsed / (STEPS_PER_DAY * STEP_SECONDS)

    def _bars_until_now(self, symbol: str) -> pd.DataFrame:
        """Daily bars including today's bar, made partial when the session is running."""
        now = self._now()
        bars = _daily_bars(symbol, now.date())
        if bars.empty:
            return bars
        today = pd.Timestamp(now.date())
        position = self._session_position(now)
        if today not in bars.index:
            return bars
        if position is None:
            return bars.drop(index=today)
        if position >= 1.0:
            return bars
        row = bars.loc[today]
        path = np.exp(_intraday_path(symbol, now.date(), float(row["Open"]), float(row["Close"])))
        upto = path[: int(position * STEPS_PER_DAY) + 1]
        partial = bars.copy()
        partial.loc[today, ["High", "Low", "Close"]] = [round(upto.max(), 2), round(upto.min(), 2), round(upto[-1], 2)]
        partial.loc[today, "Volume"] = int(row["Volume"] * position)
        return partial

    # ---- interface ----

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        now = self._now()
        out = {}
        for raw in symbols:
            sym = normalize_symbol(raw)
            if not self.known(sym):
                continue
            bars = self._bars_until_now(sym)
            if len(bars) < 2:
                continue
            last, prev = bars.iloc[-1], bars.iloc[-2]
            out[sym] = Quote(
                symbol=sym,
                price=float(last["Close"]),
                open=float(last["Open"]),
                high=float(last["High"]),
                low=float(last["Low"]),
                prev_close=float(prev["Close"]),
                volume=int(last["Volume"]),
                as_of=now,
                source=self.name,
            )
        return out

    def get_history(self, symbol: str, start: date, end: date | None = None) -> pd.DataFrame:
        sym = normalize_symbol(symbol)
        if not self.known(sym):
            return empty_history()
        bars = self._bars_until_now(sym)
        end = end or self._now().date()
        return bars.loc[pd.Timestamp(start) : pd.Timestamp(end)].copy()

    def get_fundamentals(self, symbol: str) -> dict | None:
        sym = normalize_symbol(symbol)
        s = BY_SYMBOL.get(sym)
        if not s:
            return None
        price = self.get_quote(sym).price
        eps = round(price / s.pe, 2)
        book = round(price / s.pb, 2)
        return {
            "pe_ratio": s.pe,
            "pb_ratio": s.pb,
            "eps": eps,
            "book_value": book,
            "roe": round(eps / book * 100, 2),
            "dividend_yield": s.div_yield,
            "source": self.name,
        }

    def stocks(self) -> list[SimStock]:
        """Every stock this market knows, for seeding the database."""
        return list(BY_SYMBOL.values())
