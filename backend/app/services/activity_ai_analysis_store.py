"""Persisted AI analyses for activity debriefs.

Used by the Activity Detail "Analyze" CTA so users don't have to re-run analysis.
This module is deterministic and does not call any LLM.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone

from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

DEFAULT_ACTIVITY_ANALYSIS_PROMPT_VERSION = "activity_debrief_v1"
RACE_ACTIVITY_ANALYSIS_PROMPT_VERSION = "race_debrief_v1"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch_activity_analysis_text(
    *,
    user_id: str,
    garmin_activity_id: int,
    as_of_date: date,
    prompt_version: str,
) -> str | None:
    """Return stored analysis text if present; otherwise None.

    Defensive: if the table doesn't exist yet or any DB error occurs, return None.
    """
    sb = get_supabase()
    try:
        resp = (
            sb.table("activity_ai_analyses")
            .select("analysis_text")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", garmin_activity_id)
            .eq("as_of_date", as_of_date.isoformat())
            .eq("prompt_version", prompt_version)
            .limit(1)
            .execute()
        )
        row = resp.data[0] if resp.data else None
        if not isinstance(row, dict):
            return None
        text = row.get("analysis_text")
        return text if isinstance(text, str) and text.strip() else None
    except Exception as e:
        logger.debug("Failed to fetch persisted activity analysis: %s", e)
        return None


def upsert_activity_analysis_text(
    *,
    user_id: str,
    garmin_activity_id: int,
    as_of_date: date,
    prompt_version: str,
    analysis_text: str,
    model: str | None = None,
) -> bool:
    """Persist analysis text (upsert). Returns True on success, False on failure."""
    text = (analysis_text or "").strip()
    if not text:
        return False

    sb = get_supabase()
    now = _utc_now_iso()
    try:
        sb.table("activity_ai_analyses").upsert(
            {
                "user_id": user_id,
                "garmin_activity_id": garmin_activity_id,
                "as_of_date": as_of_date.isoformat(),
                "prompt_version": prompt_version,
                "analysis_text": text,
                "model": model,
                "updated_at": now,
            },
            on_conflict="user_id,garmin_activity_id,as_of_date,prompt_version",
        ).execute()
        return True
    except Exception as e:
        logger.debug("Failed to upsert persisted activity analysis: %s", e)
        return False

