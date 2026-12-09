"""Broad market regime from the NIFTY 50, using whichever data provider is set."""
from __future__ import annotations

import math

from app.providers import INDEX_SYMBOL, get_provider

# market_regime_log.regime only allows these four values.
_STORED_REGIME = {
    "BULLISH": "BULLISH",
    "BEARISH": "BEARISH",
    "RECOVERY": "BULLISH",
    "CORRECTION": "BEARISH",
    "SIDEWAYS": "SIDEWAYS",
}


def detect_market_regime():
    """Detect the current broad Indian market regime using NIFTY 50."""
    provider = get_provider()
    try:
        df = provider.get_history_period(INDEX_SYMBOL, "1y")

        if df.empty or len(df) < 200:
            return {"index": INDEX_SYMBOL, "regime": "UNKNOWN", "confidence": 0, "source": provider.name}

        close = df["Close"]
        current = float(close.iloc[-1])
        sma20 = float(close.rolling(20).mean().iloc[-1])
        sma50 = float(close.rolling(50).mean().iloc[-1])
        sma200 = float(close.rolling(200).mean().iloc[-1])
        vol20 = float(close.pct_change().rolling(20).std().iloc[-1] * math.sqrt(252))

        if current > sma20 > sma50 > sma200:
            regime, confidence = "BULLISH", 90
        elif current < sma20 < sma50 < sma200:
            regime, confidence = "BEARISH", 90
        elif current > sma50:
            regime, confidence = "RECOVERY", 65
        elif current < sma50:
            regime, confidence = "CORRECTION", 65
        else:
            regime, confidence = "SIDEWAYS", 50

        return {
            "index": INDEX_SYMBOL,
            "current": round(current, 2),
            "sma20": round(sma20, 2),
            "sma50": round(sma50, 2),
            "sma200": round(sma200, 2),
            "volatility_20d": round(vol20, 4),
            "regime": regime,
            "confidence": confidence,
            "source": provider.name,
            "simulated": provider.simulated,
        }

    except Exception as e:  # noqa: BLE001
        return {"index": INDEX_SYMBOL, "regime": "UNKNOWN", "confidence": 0, "error": str(e)}


def snapshot_market_regime():
    """Detect and store the current market regime."""
    from app.database import query

    result = detect_market_regime()
    if result.get("regime") == "UNKNOWN":
        return result

    query(
        """
        INSERT INTO market_regime_log (regime, confidence, nifty_trend, volatility_20d)
        VALUES (%s, %s, %s, %s)
        """,
        (
            _STORED_REGIME[result["regime"]],
            result["confidence"],
            result["regime"],
            result["volatility_20d"],
        ),
    )
    return result
