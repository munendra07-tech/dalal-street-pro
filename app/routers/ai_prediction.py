import logging

logger = logging.getLogger("dalal_street.api")
from fastapi import APIRouter, Depends, HTTPException

from app.ml.predict_service import run_ai_prediction, PredictionError


from app.security import limit as rate_limited

router = APIRouter(
    prefix="/prediction/ai",
    tags=["AI Predictions"]
)


# Each call trains a model, so limit it to keep one visitor from tying up the server.
@router.get("/{ticker}", dependencies=[Depends(rate_limited("ai-prediction", 10, 60))])
def ai_prediction(ticker: str):
    try:
        return run_ai_prediction(ticker)
    except PredictionError as e:
        # 404 for "no data", 400 for "not enough data" -- both are client-facing,
        # expected conditions, not server errors.
        status = 404 if "No market data" in str(e) else 400
        raise HTTPException(status_code=status, detail=str(e))
    except Exception:  # noqa: BLE001
        logger.exception("AI prediction failed for %s", ticker)
        raise HTTPException(status_code=500, detail="AI prediction failed. Please try again later.")
