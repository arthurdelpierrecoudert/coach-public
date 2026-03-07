"""Weekly summary & trends endpoint.

Returns a comprehensive 4-week running summary with weekly aggregates,
week-over-week trends, intensity distribution, and current-state indicators.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException

from app.services.summary_service import get_weekly_summary
from app.api.deps import get_current_user, get_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/summary", tags=["summary"], dependencies=[Depends(get_current_user)])


@router.get("/weekly")
async def weekly_summary(user_id: str = Depends(get_current_user_id)):
    """Return the full 4-week summary & trends for the authenticated user."""
    try:
        return get_weekly_summary(user_id)
    except Exception as e:
        logger.exception("Failed to compute weekly summary: %s", e)
        raise HTTPException(status_code=500, detail="Failed to compute weekly summary")
