import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import CoachUserConfig
from app.api.deps import get_current_user, get_current_user_id
from app.db.supabase_client import get_supabase
from app.services.sync_service import run_sync

router = APIRouter(prefix="/api/sync", tags=["sync"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)

_MAX_ERROR_CHARS = 900


def _truncate(s: str | None, n: int = _MAX_ERROR_CHARS) -> str | None:
    if not s:
        return None
    t = str(s).strip()
    if not t:
        return None
    if len(t) <= n:
        return t
    return t[: n - 1].rstrip() + "…"


def _record_sync_attempt(*, user_id: str, ok: bool, force_full: bool, result: dict | None, error: Exception | None) -> None:
    """Best-effort persistence of sync attempt telemetry. Never raises."""
    try:
        sb = get_supabase()
        payload: dict = {
            "user_id": user_id,
            "ok": bool(ok),
            "force_full": bool(force_full),
        }
        if isinstance(result, dict):
            payload["run_id"] = result.get("run_id")
            payload["is_incremental"] = result.get("is_incremental")
            payload["activities_count"] = result.get("activities_count")
        if error is not None:
            payload["error_type"] = type(error).__name__
            payload["error_message"] = _truncate(str(error))
        sb.table("sync_attempts").insert(payload).execute()
    except Exception:
        return


class SyncRequest(BaseModel):
    force_full: bool = False


class SyncResponse(BaseModel):
    run_id: str
    is_incremental: bool
    activities_count: int


@router.post("", response_model=SyncResponse)
async def trigger_sync(
    request: SyncRequest = SyncRequest(),
    user: CoachUserConfig = Depends(get_current_user),
):
    """Trigger a Garmin data sync. Use force_full=true to bypass incremental logic."""
    try:
        result = run_sync(
            user_id=user.user_id,
            garmin_email=user.garmin_email,
            garmin_password=user.garmin_password,
            force_full=request.force_full,
        )
        _record_sync_attempt(
            user_id=user.user_id,
            ok=True,
            force_full=request.force_full,
            result=result,
            error=None,
        )
        return SyncResponse(**result)
    except Exception as e:
        _record_sync_attempt(
            user_id=user.user_id,
            ok=False,
            force_full=request.force_full,
            result=None,
            error=e,
        )
        logger.exception("Failed to run sync: %s", e)
        raise HTTPException(status_code=500, detail="Sync failed")


@router.get("/status")
async def sync_status(user_id: str = Depends(get_current_user_id)):
    """Check the current sync state for the authenticated user."""
    from app.db.supabase_client import get_supabase
    from app.services.sync_service import get_sync_state

    try:
        state = get_sync_state(get_supabase(), user_id)
        if state is None:
            return {"synced": False, "message": "Never synced"}
        return {"synced": True, **state}
    except Exception as e:
        logger.exception("Failed to load sync status: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load sync status")
