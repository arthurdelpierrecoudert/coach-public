"""Prediction endpoints.

Expose deterministic race-time predictions stored on `user_profiles`.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_current_user_id
from app.db.supabase_client import get_supabase
from app.services.race_time_prediction_service import compute_race_time_predictions, upsert_race_time_predictions

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/predictions", tags=["predictions"], dependencies=[Depends(get_current_user)])


class RaceTimePredictionsResponse(BaseModel):
    user_id: str
    generated_at: str | None = None
    predictions: dict = Field(default_factory=dict)
    inputs: dict = Field(default_factory=dict)
    insufficient_data: bool = False


def _parse_json(value: Any) -> dict | list | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError, ValueError):
            return None
    return None


@router.post("/race-time/refresh", response_model=RaceTimePredictionsResponse)
async def refresh_race_time_predictions(user_id: str = Depends(get_current_user_id)):
    """Compute + persist race-time predictions for the authenticated user."""
    try:
        computed = upsert_race_time_predictions(user_id=user_id)
        return RaceTimePredictionsResponse(**computed)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Failed to refresh race-time predictions: %s", e)
        raise HTTPException(status_code=500, detail="Failed to compute race-time predictions")


@router.get("/race-time", response_model=RaceTimePredictionsResponse)
async def get_race_time_predictions(user_id: str = Depends(get_current_user_id)):
    """Return race-time predictions for the authenticated user.

    Prefer stored predictions from `user_profiles.race_time_predictions`; if missing, compute on-demand
    (null-safe) so the UI can show an objective prediction immediately after plan generation.
    """
    sb = get_supabase()
    try:
        resp = (
            sb.table("user_profiles")
            .select("race_time_predictions")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if resp.data:
            raw = (resp.data[0] or {}).get("race_time_predictions")
            parsed = _parse_json(raw)
            if isinstance(parsed, dict):
                return RaceTimePredictionsResponse(**parsed)

        computed = compute_race_time_predictions(user_id=user_id)
        return RaceTimePredictionsResponse(**computed)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to load race-time predictions: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load race-time predictions")

