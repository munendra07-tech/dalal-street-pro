"""Live NSE data from your own Fyers account (private use only).

Fyers gives market data only to its own clients, and broker data may not be
shown to other users of a website. Use DATA_PROVIDER=fyers on your own
machine; keep the public site on DATA_PROVIDER=fake.

Setup (once)
------------
1. Open a Fyers account, then create an app at https://myapi.fyers.in/dashboard
   with redirect URL http://127.0.0.1:8000/fyers/callback (any URL works; you
   only copy the code from it).
2. Put these in your .env (never commit them):
       FYERS_APP_ID=XXXXXXXX-100
       FYERS_SECRET_KEY=...
       FYERS_REDIRECT_URI=http://127.0.0.1:8000/fyers/callback
3. Each trading day, run:  python -m scripts.fyers_login
   It saves the day's access token to .fyers_token.json (git-ignored).

The access token stops working after the day ends, so the provider checks the
token's date and tells you to log in again instead of failing quietly.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from app.providers.base import (
    HISTORY_COLUMNS,
    INDEX_SYMBOL,
    IST,
    MarketDataProvider,
    ProviderError,
    Quote,
    empty_history,
    normalize_symbol,
    now_ist,
)

TOKEN_FILE = Path(os.getenv("FYERS_TOKEN_FILE", ".fyers_token.json"))
QUOTE_BATCH = 50  # Fyers allows up to 50 symbols per quotes call
HISTORY_CHUNK_DAYS = 366  # Fyers returns at most 366 days of daily candles per request


def to_fyers(symbol: str) -> str:
    """'RELIANCE' -> 'NSE:RELIANCE-EQ', 'NIFTY50' -> 'NSE:NIFTY50-INDEX'."""
    sym = normalize_symbol(symbol)
    return "NSE:NIFTY50-INDEX" if sym == INDEX_SYMBOL else f"NSE:{sym}-EQ"


def from_fyers(fyers_symbol: str) -> str:
    return normalize_symbol(fyers_symbol)


def save_token(access_token: str, app_id: str, path: Path = TOKEN_FILE) -> None:
    path.write_text(json.dumps({"app_id": app_id, "access_token": access_token, "date": now_ist().date().isoformat()}))


def load_token(path: Path = TOKEN_FILE) -> dict:
    if not path.exists():
        raise ProviderError("No Fyers login found. Run: python -m scripts.fyers_login")
    data = json.loads(path.read_text())
    if data.get("date") != now_ist().date().isoformat():
        raise ProviderError("Fyers login has expired (tokens last one day). Run: python -m scripts.fyers_login")
    return data


def _check(response: dict, what: str) -> dict:
    if not isinstance(response, dict) or response.get("s") != "ok":
        message = response.get("message") if isinstance(response, dict) else response
        raise ProviderError(f"Fyers {what} failed: {message}")
    return response


class FyersProvider(MarketDataProvider):
    name = "Fyers (live, private use)"
    simulated = False

    def __init__(self, client):
        """client: a fyers_apiv3 FyersModel, or any object with quotes() and history()."""
        self._client = client

    @classmethod
    def from_env(cls) -> "FyersProvider":
        token = load_token()  # first, so a missing login says "run fyers_login"
        try:
            from fyers_apiv3 import fyersModel
        except ImportError as e:
            raise ProviderError("pip install fyers-apiv3 to use DATA_PROVIDER=fyers") from e
        app_id = os.getenv("FYERS_APP_ID") or token.get("app_id")
        if not app_id:
            raise ProviderError("Set FYERS_APP_ID in .env")
        client = fyersModel.FyersModel(
            client_id=app_id,
            token=token["access_token"],
            is_async=False,
            log_path=tempfile.gettempdir(),  # the SDK writes log files; keep them out of the repo
        )
        return cls(client)

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        wanted = [normalize_symbol(s) for s in symbols]
        out: dict[str, Quote] = {}
        for i in range(0, len(wanted), QUOTE_BATCH):
            batch = wanted[i : i + QUOTE_BATCH]
            resp = _check(self._client.quotes({"symbols": ",".join(to_fyers(s) for s in batch)}), "quotes")
            for item in resp.get("d", []):
                if item.get("s") != "ok":
                    continue
                v = item.get("v", {})
                sym = from_fyers(item.get("n") or v.get("symbol", ""))
                ts = v.get("tt")
                out[sym] = Quote(
                    symbol=sym,
                    price=float(v["lp"]),
                    open=float(v.get("open_price") or v["lp"]),
                    high=float(v.get("high_price") or v["lp"]),
                    low=float(v.get("low_price") or v["lp"]),
                    prev_close=float(v.get("prev_close_price") or v["lp"]),
                    volume=int(v.get("volume") or 0),
                    as_of=datetime.fromtimestamp(int(ts), IST) if ts else now_ist(),
                    source=self.name,
                )
        return out

    def get_history(self, symbol: str, start: date, end: date | None = None) -> pd.DataFrame:
        end = end or now_ist().date()
        rows = []
        chunk_start = start
        while chunk_start <= end:
            chunk_end = min(chunk_start + timedelta(days=HISTORY_CHUNK_DAYS - 1), end)
            resp = _check(
                self._client.history(
                    {
                        "symbol": to_fyers(symbol),
                        "resolution": "D",
                        "date_format": "1",
                        "range_from": chunk_start.isoformat(),
                        "range_to": chunk_end.isoformat(),
                        "cont_flag": "1",
                    }
                ),
                "history",
            )
            rows.extend(resp.get("candles", []))
            chunk_start = chunk_end + timedelta(days=1)
        if not rows:
            return empty_history()
        df = pd.DataFrame(rows, columns=["ts", *HISTORY_COLUMNS])
        df.index = pd.DatetimeIndex(
            pd.to_datetime(df.pop("ts"), unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None).dt.normalize(),
            name="Date",
        )
        df = df[~df.index.duplicated(keep="last")].sort_index()
        df["Volume"] = df["Volume"].astype("int64")
        return df[HISTORY_COLUMNS]
