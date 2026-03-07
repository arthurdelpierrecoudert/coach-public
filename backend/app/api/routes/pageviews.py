import logging

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_current_user_id
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/pageviews", tags=["pageviews"], dependencies=[Depends(get_current_user)])


class PageViewRequest(BaseModel):
    pathname: str = Field(min_length=1, max_length=500)
    search: str | None = Field(default=None, max_length=2000)
    referrer: str | None = Field(default=None, max_length=500)
    session_id: str | None = Field(default=None, max_length=64)
    client_local_date: str | None = Field(default=None, max_length=32)
    client_tz_offset_minutes: int | None = None


class PageViewResponse(BaseModel):
    success: bool


@router.post("", response_model=PageViewResponse)
async def create_page_view(
    request: PageViewRequest,
    user_id: str = Depends(get_current_user_id),
    user_agent: str | None = Header(default=None, alias="User-Agent"),
):
    try:
        sb = get_supabase()
        local_date = (request.client_local_date or "").strip() or None
        if local_date:
            local_date = local_date[:10]
        payload = {
            "user_id": user_id,
            "pathname": request.pathname.strip(),
            "search": (request.search or "").strip() or None,
            "referrer": (request.referrer or "").strip() or None,
            "session_id": (request.session_id or "").strip() or None,
            "user_agent": (user_agent or "").strip() or None,
            "occurred_local_date": local_date,
            "client_tz_offset_minutes": request.client_tz_offset_minutes,
        }
        try:
            sb.table("page_views").insert(payload).execute()
        except Exception:
            # Backward-compatible fallback: if new columns don't exist yet, retry without them.
            payload.pop("occurred_local_date", None)
            payload.pop("client_tz_offset_minutes", None)
            sb.table("page_views").insert(payload).execute()
        return PageViewResponse(success=True)
    except Exception as e:
        logger.exception("Failed to record page view user=%s path=%s: %s", user_id, request.pathname, e)
        raise HTTPException(status_code=500, detail="Failed to record page view")

