import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.config import CoachUserConfig
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["me"], dependencies=[Depends(get_current_user)])


class MeResponse(BaseModel):
    user_id: str
    is_admin: bool


@router.get("/me", response_model=MeResponse)
async def get_me(user: CoachUserConfig = Depends(get_current_user)) -> MeResponse:
    """Return the resolved internal `user_id` for the authenticated request."""
    try:
        return MeResponse(user_id=user.user_id, is_admin=settings.is_admin_user_id(user.user_id))
    except Exception as e:
        logger.exception("Failed to resolve current user: %s", e)
        raise HTTPException(status_code=500, detail="Failed to resolve current user")

