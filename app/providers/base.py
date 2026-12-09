"""The one interface every market-data source implements.

The rest of the app asks a provider for prices and never calls Yahoo, Fyers or
anything else directly. Swapping the source is one setting, DATA_PROVIDER.

Symbols
-------
Inside the app a stock is its plain NSE symbol ("RELIANCE") and the NIFTY 50
index is "NIFTY50". Older forms ("RELIANCE.NS", "^NSEI") are accepted and
normalised. Each provider maps the plain symbol to its own format.

History
-------
get_history returns a pandas DataFrame shaped like yfinance's: a DatetimeIndex
named "Date" (timezone-naive, one row per trading day) and the columns
Open, High, Low, Close, Volume. The existing indicator and ML code works on it
unchanged.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone

import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
INDEX_SYMBOL = "NIFTY50"

# period string -> calendar days back from today
PERIOD_DAYS = {
    "5d": 7,
    "1mo": 31,
    "3mo": 92,
    "6mo": 183,
    "1y": 366,
    "2y": 731,
    "5y": 1827,
    "10y": 3653,
    "max": 3653,
}

HISTORY_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


class ProviderError(RuntimeError):
    """A provider could not answer (unknown symbol, not logged in, network)."""


class UnknownSymbolError(ProviderError):
    pass


def normalize_symbol(symbol: str) -> str:
    """'reliance', 'RELIANCE.NS', 'RELIANCE.BO' -> 'RELIANCE'; '^NSEI' -> 'NIFTY50'."""
    s = symbol.strip().upper()
    if s in ("^NSEI", "NIFTY", "NIFTY 50", "NIFTY_50", "NSE:NIFTY50-INDEX"):
        return INDEX_SYMBOL
    for suffix in (".NS", ".BO"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    if s.startswith("NSE:") and s.endswith("-EQ"):
        s = s[4:-3]
    return s


def period_start(period: str, today: date | None = None) -> date:
    if period not in PERIOD_DAYS:
        raise ValueError(f"Invalid period: {period}. Use one of {', '.join(PERIOD_DAYS)}")
    return (today or now_ist().date()) - timedelta(days=PERIOD_DAYS[period])


def now_ist() -> datetime:
    return datetime.now(IST)


def empty_history() -> pd.DataFrame:
    df = pd.DataFrame(columns=HISTORY_COLUMNS, dtype="float64")
    df.index = pd.DatetimeIndex([], name="Date")
    return df


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: float
    open: float
    high: float
    low: float
    prev_close: float
    volume: int
    as_of: datetime
    source: str

    @property
    def change(self) -> float:
        return round(self.price - self.prev_close, 2)

    @property
    def change_pct(self) -> float:
        return round((self.price - self.prev_close) / self.prev_close * 100, 2) if self.prev_close else 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["as_of"] = self.as_of.isoformat()
        d["change"] = self.change
        d["change_pct"] = self.change_pct
        return d


class MarketDataProvider(ABC):
    """Base class. `name` is shown to users next to every price."""

    name: str = "base"
    #: True when prices are generated, so the UI can show a "Simulated" badge.
    simulated: bool = False

    @abstractmethod
    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Latest quote per symbol. Unknown symbols are left out of the result."""

    @abstractmethod
    def get_history(self, symbol: str, start: date, end: date | None = None) -> pd.DataFrame:
        """Daily OHLCV from start to end (inclusive), oldest first."""

    def get_fundamentals(self, symbol: str) -> dict | None:
        """Key ratios, or None when this source has none (Fyers has none)."""
        return None

    # ---- conveniences built on the two methods above ----

    def get_quote(self, symbol: str) -> Quote:
        sym = normalize_symbol(symbol)
        quotes = self.get_quotes([sym])
        if sym not in quotes:
            raise UnknownSymbolError(f"No quote for {sym} from {self.name}")
        return quotes[sym]

    def get_history_period(self, symbol: str, period: str = "1y") -> pd.DataFrame:
        return self.get_history(symbol, period_start(period))

    def info(self) -> dict:
        return {"provider": self.name, "simulated": self.simulated}
