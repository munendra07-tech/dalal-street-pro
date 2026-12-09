"""Pick the market-data source from the DATA_PROVIDER setting.

    DATA_PROVIDER=fake    simulated market (default, and the only one for the public site)
    DATA_PROVIDER=fyers   live NSE data from your own Fyers account (private use)
    DATA_PROVIDER=yahoo   Yahoo Finance via yfinance (private experiments only)

Everything else in the app calls get_provider() and never imports a data
library directly.
"""
from __future__ import annotations

import os
from functools import lru_cache

from app.providers.base import (
    INDEX_SYMBOL,
    MarketDataProvider,
    ProviderError,
    Quote,
    UnknownSymbolError,
    normalize_symbol,
)

CHOICES = ("fake", "fyers", "yahoo")


def provider_name() -> str:
    name = os.getenv("DATA_PROVIDER", "fake").strip().lower()
    if name not in CHOICES:
        raise ProviderError(f"DATA_PROVIDER must be one of {', '.join(CHOICES)}, not '{name}'")
    return name


@lru_cache(maxsize=1)
def _build(name: str) -> MarketDataProvider:
    if name == "fake":
        from app.providers.fake import FakeProvider

        return FakeProvider()
    if name == "fyers":
        from app.providers.fyers import FyersProvider

        return FyersProvider.from_env()
    from app.providers.yahoo import YahooProvider

    return YahooProvider()


def get_provider() -> MarketDataProvider:
    return _build(provider_name())


__all__ = [
    "INDEX_SYMBOL",
    "MarketDataProvider",
    "ProviderError",
    "Quote",
    "UnknownSymbolError",
    "get_provider",
    "normalize_symbol",
    "provider_name",
]
