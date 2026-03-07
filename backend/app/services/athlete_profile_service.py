"""Athlete profile service (Task 5.4).

Provides deterministic fetch + upsert helpers for the `athlete_profiles` table.
This module MUST NOT call an LLM and should stay null-safe.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Literal

from app.config import settings
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

DayOfWeek = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_json(value: Any) -> dict | list | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return None
    return None


def _normalize_day(value: Any) -> DayOfWeek | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    if v in {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}:
        return v  # type: ignore[return-value]
    return None


def _sanitize_athlete_profile(row: dict | None, *, user_id: str) -> dict:
    if not row:
        return {
            "user_id": user_id,
            "updated_at": None,
            "age": None,
            "weight_kg": None,
            "height_cm": None,
            "recent_races": [],
            "objective": None,
            "constraints": None,
        }

    recent_races_raw = _parse_json(row.get("recent_races"))
    recent_races: list[dict] = []
    if isinstance(recent_races_raw, list):
        for item in recent_races_raw:
            if not isinstance(item, dict):
                continue
            recent_races.append(
                {
                    "date": (item.get("date") or None),
                    "distance": (item.get("distance") or None),
                    "time": (item.get("time") or None),
                }
            )

    objective_raw = _parse_json(row.get("objective"))
    objective: dict | None = None
    if isinstance(objective_raw, dict) and objective_raw:
        objective = {
            "race_name": objective_raw.get("race_name") or None,
            "date": objective_raw.get("date") or None,
            "plan_start_date": objective_raw.get("plan_start_date") or None,
            "distance": objective_raw.get("distance") or None,
            "time": objective_raw.get("time") or None,
            "total_ascent": objective_raw.get("total_ascent") or objective_raw.get("total_ascent_m") or None,
        }

    constraints_raw = _parse_json(row.get("constraints"))
    constraints: dict | None = None
    if isinstance(constraints_raw, dict) and constraints_raw:
        days_available = constraints_raw.get("days_available")
        if isinstance(days_available, list):
            days_available = [d for d in (_normalize_day(x) for x in days_available) if d]
        else:
            days_available = None

        constraints = {
            "sessions_per_week": constraints_raw.get("sessions_per_week") or None,
            "days_available": days_available,
            "long_run_day": _normalize_day(constraints_raw.get("long_run_day")),
            "custom_text": (
                str(constraints_raw.get("custom_text")).strip()[:160]
                if isinstance(constraints_raw.get("custom_text"), str) and str(constraints_raw.get("custom_text")).strip()
                else None
            ),
        }

    return {
        "user_id": row.get("user_id") or user_id,
        "updated_at": row.get("updated_at"),
        "age": row.get("age"),
        "weight_kg": row.get("weight_kg"),
        "height_cm": row.get("height_cm"),
        "recent_races": recent_races,
        "objective": objective,
        "constraints": constraints,
    }


def fetch_athlete_profile(*, user_id: str) -> dict | None:
    """Return sanitized athlete profile, or None if missing."""
    user_id = user_id or settings.DEFAULT_USER_ID
    sb = get_supabase()
    try:
        result = (
            sb.table("athlete_profiles")
            .select("user_id, updated_at, age, weight_kg, height_cm, recent_races, objective, constraints")
            .eq("user_id", user_id)
            .execute()
        )
        if not result.data:
            return None
        return _sanitize_athlete_profile(result.data[0], user_id=user_id)
    except Exception as e:
        logger.error("Failed to fetch athlete_profiles for %s: %s", user_id, e)
        raise


def upsert_athlete_profile(*, user_id: str, athlete_profile: dict) -> dict:
    """Upsert athlete profile by user_id and return sanitized profile."""
    user_id = user_id or settings.DEFAULT_USER_ID

    payload = dict(athlete_profile or {})
    payload["user_id"] = user_id

    # Canonicalize nested fields so DB values are consistent across clients.
    if isinstance(payload.get("recent_races"), list):
        cleaned: list[dict] = []
        for item in payload["recent_races"]:
            if not isinstance(item, dict):
                continue
            cleaned.append(
                {
                    "date": item.get("date") or None,
                    "distance": item.get("distance") or None,
                    "time": item.get("time") or None,
                }
            )
        payload["recent_races"] = cleaned
    elif payload.get("recent_races") is None:
        payload["recent_races"] = []

    obj = payload.get("objective")
    if isinstance(obj, dict):
        payload["objective"] = {
            "race_name": obj.get("race_name") or None,
            "date": obj.get("date") or None,
            "plan_start_date": obj.get("plan_start_date") or None,
            "distance": obj.get("distance") or None,
            "time": obj.get("time") or None,
            "total_ascent": obj.get("total_ascent") or obj.get("total_ascent_m") or None,
        }
    elif obj is None:
        payload["objective"] = None

    cons = payload.get("constraints")
    if isinstance(cons, dict):
        days_available = cons.get("days_available")
        if isinstance(days_available, list):
            days_available = [d for d in (_normalize_day(x) for x in days_available) if d]
        else:
            days_available = None

        custom_text = cons.get("custom_text")
        if isinstance(custom_text, str):
            custom_text = custom_text.strip()[:160] or None
        else:
            custom_text = None

        payload["constraints"] = {
            "sessions_per_week": cons.get("sessions_per_week") or None,
            "days_available": days_available,
            "long_run_day": _normalize_day(cons.get("long_run_day")),
            "custom_text": custom_text,
        }
    elif cons is None:
        payload["constraints"] = None

    sb = get_supabase()
    try:
        sb.table("athlete_profiles").upsert(payload, on_conflict="user_id").execute()
    except Exception as e:
        logger.error("Failed to upsert athlete_profiles for %s: %s", user_id, e)
        raise

    # Fetch back the row to return the canonical, sanitized shape.
    return fetch_athlete_profile(user_id=user_id) or _sanitize_athlete_profile(None, user_id=user_id)

