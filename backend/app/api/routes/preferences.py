import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import get_current_user, get_current_user_id
from app.services.user_preferences_service import get_user_preferences, set_include_trail_running

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/preferences", tags=["preferences"], dependencies=[Depends(get_current_user)])


class PreferencesResponse(BaseModel):
    include_trail_running: bool


class PreferencesUpdateRequest(BaseModel):
    include_trail_running: bool


@router.get("", response_model=PreferencesResponse)
async def get_preferences(user_id: str = Depends(get_current_user_id)) -> PreferencesResponse:
    """Return current per-user app preferences."""
    try:
        prefs = get_user_preferences(user_id)
        return PreferencesResponse(include_trail_running=bool(prefs.include_trail_running))
    except Exception as e:
        logger.exception("Failed to load preferences for %s: %s", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to load preferences")


@router.patch("", response_model=PreferencesResponse)
async def update_preferences(
    payload: PreferencesUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> PreferencesResponse:
    """Update per-user app preferences."""
    try:
        prefs = set_include_trail_running(user_id=user_id, include_trail_running=payload.include_trail_running)
        return PreferencesResponse(include_trail_running=bool(prefs.include_trail_running))
    except Exception as e:
        logger.exception("Failed to update preferences for %s: %s", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to update preferences")

