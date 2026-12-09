import logging

logger = logging.getLogger("dalal_street.api")
import asyncio
import pandas as pd

from fastapi import APIRouter, HTTPException

from app.providers import ProviderError, UnknownSymbolError, get_provider, normalize_symbol
from app.providers.base import PERIOD_DAYS

router = APIRouter(prefix="/live", tags=["Live Prices"])


@router.get("/test")
async def test_live():
    return {"status": "working", **get_provider().info()}


@router.get("/{ticker}")
async def live_quote(ticker: str):
    provider = get_provider()
    try:
        q = await asyncio.to_thread(provider.get_quote, ticker)
    except UnknownSymbolError:
        raise HTTPException(status_code=404, detail=f"No data found for {normalize_symbol(ticker)}")
    except ProviderError as e:
        raise HTTPException(status_code=503, detail=str(e))

    return {
        "ticker": q.symbol,
        "price": q.price,
        "open": q.open,
        "high": q.high,
        "low": q.low,
        "prev_close": q.prev_close,
        "volume": q.volume,
        "change": q.change,
        "change_pct": f"{q.change_pct:.2f}",
        "date": q.as_of.date().isoformat(),
        "as_of": q.as_of.isoformat(),
        "source": q.source,
        "simulated": provider.simulated,
    }


@router.get("/{ticker}/history")
async def price_history(ticker: str, period: str = "1y"):
    ticker = normalize_symbol(ticker)
    provider = get_provider()

    if period not in PERIOD_DAYS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid period: {period}"
        )

    try:
        df = await asyncio.to_thread(provider.get_history_period, ticker, period)

        if df.empty:
            raise HTTPException(
                status_code=404,
                detail=f"No historical data found for {ticker}"
            )

        # Moving averages
        df["SMA20"] = df["Close"].rolling(20).mean()
        df["SMA50"] = df["Close"].rolling(50).mean()
        df["SMA200"] = df["Close"].rolling(200).mean()

        # RSI
        delta = df["Close"].diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)

        avg_gain = gain.rolling(14).mean()
        avg_loss = loss.rolling(14).mean()

        rs = avg_gain / avg_loss
        df["RSI"] = 100 - (100 / (1 + rs))

        # MACD
        ema12 = df["Close"].ewm(
            span=12,
            adjust=False
        ).mean()

        ema26 = df["Close"].ewm(
            span=26,
            adjust=False
        ).mean()

        df["MACD"] = ema12 - ema26

        df["MACD_signal"] = df["MACD"].ewm(
            span=9,
            adjust=False
        ).mean()

        # Bollinger Bands
        df["BB_middle"] = df["Close"].rolling(20).mean()

        std20 = df["Close"].rolling(20).std()

        df["BB_upper"] = df["BB_middle"] + (2 * std20)
        df["BB_lower"] = df["BB_middle"] - (2 * std20)

        # Volume average
        df["Volume_avg20"] = df["Volume"].rolling(20).mean()

        df = df.reset_index()

        data = []

        for _, row in df.iterrows():

            def val(column):
                value = row[column]

                if pd.isna(value):
                    return None

                return round(float(value), 2)

            data.append({
                "date": row["Date"].strftime("%Y-%m-%d"),
                "open": val("Open"),
                "high": val("High"),
                "low": val("Low"),
                "close": val("Close"),
                "volume": int(row["Volume"]),
                "sma20": val("SMA20"),
                "sma50": val("SMA50"),
                "sma200": val("SMA200"),
                "rsi": val("RSI"),
                "macd": val("MACD"),
                "macd_signal": val("MACD_signal"),
                "bb_upper": val("BB_upper"),
                "bb_middle": val("BB_middle"),
                "bb_lower": val("BB_lower"),
                "volume_avg20": val("Volume_avg20")
            })

        latest = df.iloc[-1]

        def latest_val(column):
            value = latest[column]

            if pd.isna(value):
                return None

            return round(float(value), 2)

        current_price = float(latest["Close"])

        if (
            pd.notna(latest["SMA50"])
            and current_price > latest["SMA50"]
        ):
            trend = "BULLISH"
        elif (
            pd.notna(latest["SMA50"])
            and current_price < latest["SMA50"]
        ):
            trend = "BEARISH"
        else:
            trend = "NEUTRAL"

        summary = {
            "price": round(current_price, 2),
            "sma20": latest_val("SMA20"),
            "sma50": latest_val("SMA50"),
            "sma200": latest_val("SMA200"),
            "rsi": latest_val("RSI"),
            "macd": latest_val("MACD"),
            "macd_signal": latest_val("MACD_signal"),
            "bb_upper": latest_val("BB_upper"),
            "bb_middle": latest_val("BB_middle"),
            "bb_lower": latest_val("BB_lower"),
            "trend": trend
        }

        return {
            "ticker": ticker,
            "period": period,
            "source": provider.name,
            "simulated": provider.simulated,
            "count": len(data),
            "summary": summary,
            "data": data
        }

    except HTTPException:
        raise

    except ProviderError as e:
        raise HTTPException(status_code=503, detail=str(e))

    except Exception:
        logger.exception("History failed for %s", ticker)
        raise HTTPException(status_code=500, detail="Could not load price history. Please try again later.")
