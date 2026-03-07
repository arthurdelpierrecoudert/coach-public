import logging

from fastapi import Depends, Header, HTTPException, status
import httpx

from app.config import CoachUserConfig, settings
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) != 2:
        return None
    if parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def get_current_user(authorization: str | None = Header(default=None)) -> CoachUserConfig:
    """
    Resolve the request user from the Supabase access token.

    - Multi-user mode (COACH_USERS set): requires a valid Supabase JWT and a configured UID.
    - Single-user mode: does not require auth; returns legacy DEFAULT_USER_ID + GARMIN creds.
    """
    if not settings.multi_user_enabled:
        return CoachUserConfig(
            user_id=settings.DEFAULT_USER_ID,
            supabase_uid="",
            garmin_email=settings.GARMIN_EMAIL,
            garmin_password=settings.GARMIN_PASSWORD,
        )

    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    try:
        sb = get_supabase()
        user_resp = sb.auth.get_user(token)
    except httpx.RequestError as e:
        # Network-level failure talking to Supabase; do not misclassify as an auth failure.
        logger.warning("Supabase token validation request failed: %s", str(e))
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Auth service unavailable")
    except httpx.HTTPStatusError as e:
        code = int(getattr(getattr(e, "response", None), "status_code", 0) or 0)
        if code in (401, 403):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
        logger.warning("Supabase token validation HTTP error: %s", str(e))
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Auth service unavailable")
    except Exception as e:
        # Supabase client errors vary by version. Try to distinguish real auth failures from upstream issues.
        code = None
        for attr in ("status_code", "status"):
            val = getattr(e, attr, None)
            if isinstance(val, int):
                code = val
                break
        resp = getattr(e, "response", None)
        if code is None and resp is not None:
            resp_code = getattr(resp, "status_code", None)
            if isinstance(resp_code, int):
                code = resp_code

        if code in (401, 403):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

        logger.warning("Supabase token validation failed: %s", str(e), exc_info=True)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Auth service unavailable")

    user_obj = getattr(user_resp, "user", None)
    uid: str | None = None
    if user_obj is not None:
        uid = getattr(user_obj, "id", None)
        if uid is None and isinstance(user_obj, dict):
            uid = user_obj.get("id")

    if not uid or not isinstance(uid, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    resolved = settings.resolve_user(uid)
    if resolved is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is not allowed")

    return resolved


def get_current_user_id(user: CoachUserConfig = Depends(get_current_user)) -> str:
    return user.user_id

