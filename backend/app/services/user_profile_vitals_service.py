"""User profile vitals service.

Fetch vitals from Garmin-derived `user_profiles` and normalize units for app use.
This module MUST be deterministic, null-safe, and must not call an LLM.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from app.config import settings
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _date_from_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _compute_age_years(*, birth_date: str | None) -> int | None:
    b = _date_from_iso(birth_date)
    if b is None:
        return None
    today = _utc_today()
    age = today.year - b.year - (1 if (today.month, today.day) < (b.month, b.day) else 0)
    if age < 0 or age > 130:
        return None
    return age


def _weight_kg_from_grams(value: Any) -> float | None:
    if value is None:
        return None
    try:
        g = float(value)
    except (TypeError, ValueError):
        return None
    if g <= 0:
        return None
    # Garmin stores profile weight in grams.
    return round(g / 1000.0, 1)


def _height_cm_from_cm(value: Any) -> int | None:
    if value is None:
        return None
    try:
        cm = float(value)
    except (TypeError, ValueError):
        return None
    if cm <= 0:
        return None
    return int(round(cm))


def fetch_user_profile_vitals(*, user_id: str) -> dict | None:
    """Fetch normalized vitals from `user_profiles` (or None if row missing)."""
    user_id = user_id or settings.DEFAULT_USER_ID
    sb = get_supabase()
    try:
        resp = (
            sb.table("user_profiles")
            .select("user_id, birth_date, weight, height")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if not resp.data:
            return None
        row = resp.data[0] or {}
    except Exception as e:
        logger.error("Failed to fetch user_profiles vitals for %s: %s", user_id, e)
        return None

    birth_date = row.get("birth_date")
    if not isinstance(birth_date, str):
        birth_date = None

    weight_kg = _weight_kg_from_grams(row.get("weight"))
    height_cm = _height_cm_from_cm(row.get("height"))
    age = _compute_age_years(birth_date=birth_date)

    return {
        "user_id": row.get("user_id") or user_id,
        "birth_date": birth_date,
        "age": age,
        "weight_kg": weight_kg,
        "height_cm": height_cm,
    }

