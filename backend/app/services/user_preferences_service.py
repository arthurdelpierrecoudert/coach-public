import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UserPreferences:
    include_trail_running: bool = True


_PREFS_CACHE: dict[str, dict[str, Any]] = {}
_CACHE_TTL_SECONDS = 10 * 60  # 10 minutes


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _cache_key(user_id: str) -> str:
    return f"user:{user_id}:prefs:v1"


def _get_cached(cache_key: str) -> UserPreferences | None:
    entry = _PREFS_CACHE.get(cache_key)
    if not entry:
        return None
    if entry["expires_at"] <= time.time():
        _PREFS_CACHE.pop(cache_key, None)
        return None
    val = entry.get("value")
    return val if isinstance(val, UserPreferences) else None


def _set_cached(cache_key: str, prefs: UserPreferences) -> None:
    _PREFS_CACHE[cache_key] = {
        "expires_at": time.time() + _CACHE_TTL_SECONDS,
        "value": prefs,
    }


def invalidate_preferences_cache(user_id: str) -> None:
    _PREFS_CACHE.pop(_cache_key(user_id), None)


def get_user_preferences(user_id: str) -> UserPreferences:
    """Load user preferences from Supabase. Safe defaults on error/missing table."""
    key = _cache_key(user_id)
    cached = _get_cached(key)
    if cached is not None:
        return cached

    sb = get_supabase()
    try:
        resp = (
            sb.table("user_preferences")
            .select("include_trail_running")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        row = resp.data[0] if resp.data else {}
        include_trail = row.get("include_trail_running")
        prefs = UserPreferences(include_trail_running=bool(include_trail) if include_trail is not None else True)
        _set_cached(key, prefs)
        return prefs
    except Exception as e:
        # If the table isn't created yet, or Supabase is temporarily unavailable, fail closed to defaults.
        logger.warning("Failed to load user_preferences for %s: %s", user_id, e)
        prefs = UserPreferences()
        _set_cached(key, prefs)
        return prefs


def set_include_trail_running(*, user_id: str, include_trail_running: bool) -> UserPreferences:
    """Upsert include_trail_running preference. Returns the saved preferences.

    If the backing table is missing/unavailable, raises so the API can surface an error.
    """
    sb = get_supabase()
    payload = {
        "user_id": user_id,
        "include_trail_running": bool(include_trail_running),
        "updated_at": _utc_now_iso(),
    }
    try:
        sb.table("user_preferences").upsert(payload, on_conflict="user_id").execute()
    except Exception as e:
        logger.error("Failed to upsert user_preferences for %s: %s", user_id, e)
        raise

    prefs = UserPreferences(include_trail_running=bool(include_trail_running))
    _set_cached(_cache_key(user_id), prefs)
    return prefs

