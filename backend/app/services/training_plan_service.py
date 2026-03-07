"""Training plan service (Task 5.2; rewritten in Task 5.7).

Build a deterministic, token-optimized training evidence payload from Supabase.

Constraints:
- MUST NOT call an LLM
- MUST be null-safe (never crash if data is missing / tables are sparse)
- MUST be fast: prefer a small number of Supabase queries
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.user_profile_vitals_service import fetch_user_profile_vitals
from app.services.activity_type_service import running_activity_types
from app.services.user_preferences_service import get_user_preferences

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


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


def _safe_avg(values: list[float | int | None]) -> float | None:
    filtered: list[float] = []
    for v in values:
        if v is None:
            continue
        try:
            filtered.append(float(v))
        except (TypeError, ValueError):
            continue
    if not filtered:
        return None
    return float(sum(filtered) / len(filtered))


def _format_pace(seconds_per_km: float | None) -> str | None:
    if seconds_per_km is None:
        return None
    minutes = int(seconds_per_km // 60)
    secs = int(round(seconds_per_km % 60))
    if secs == 60:
        minutes += 1
        secs = 0
    return f"{minutes}:{secs:02d}"


def _rolling_week_windows(*, end: date, weeks: int) -> list[tuple[date, date]]:
    """Return rolling 7-day windows (start/end inclusive), oldest first."""
    windows: list[tuple[date, date]] = []
    for i in range(weeks):
        w_end = end - timedelta(days=7 * i)
        w_start = w_end - timedelta(days=6)
        windows.append((w_start, w_end))
    windows.reverse()
    return windows


def _date_from_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _normalize_day(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    if v in {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}:
        return v
    return None


def _fetch_athlete_profile_row(*, user_id: str) -> dict | None:
    sb = get_supabase()
    try:
        resp = (
            sb.table("athlete_profiles")
            .select("user_id, updated_at, age, weight_kg, height_cm, recent_races, objective, constraints")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None
    except Exception as e:
        logger.error("Failed to fetch athlete_profiles for %s: %s", user_id, e)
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
        days_available_raw = constraints_raw.get("days_available")
        days_available: list[str] | None
        if isinstance(days_available_raw, list):
            days_available = [d for d in (_normalize_day(x) for x in days_available_raw) if d]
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


def _fetch_user_profiles_row(*, user_id: str) -> dict | None:
    sb = get_supabase()
    try:
        resp = (
            sb.table("user_profiles")
            .select("vo2max_running, lactate_threshold_speed, lactate_threshold_heart_rate")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None
    except Exception as e:
        logger.error("Failed to fetch user_profiles for %s: %s", user_id, e)
        return None


def _lactate_threshold_from_user_profiles(user_profiles_row: dict | None) -> dict:
    speed_mps = None if not user_profiles_row else user_profiles_row.get("lactate_threshold_speed")
    hr_bpm = None if not user_profiles_row else user_profiles_row.get("lactate_threshold_heart_rate")

    pace_s_per_km: float | None = None
    if speed_mps is not None:
        try:
            mps = float(speed_mps)
            if mps > 0:
                pace_s_per_km = 1000.0 / mps
        except (TypeError, ValueError):
            pace_s_per_km = None

    try:
        hr_bpm_int = int(hr_bpm) if hr_bpm is not None else None
    except (TypeError, ValueError):
        hr_bpm_int = None

    return {
        "pace": _format_pace(pace_s_per_km),
        "hr_bpm": hr_bpm_int,
        "pace_seconds_per_km": round(pace_s_per_km, 1) if pace_s_per_km is not None else None,
    }


def _current_vo2max_from_user_profiles(user_profiles_row: dict | None) -> dict:
    val = None if not user_profiles_row else user_profiles_row.get("vo2max_running")
    try:
        val_f = float(val) if val is not None else None
    except (TypeError, ValueError):
        val_f = None
    return {"value": val_f}


def _fetch_running_activities_since(
    *,
    user_id: str,
    start_date: date,
    include_trail_running: bool,
) -> list[dict]:
    sb = get_supabase()
    try:
        types = running_activity_types(include_trail_running=include_trail_running)
        resp = (
            sb.table("activities")
            .select("start_time, distance, duration, activity_training_load")
            .eq("user_id", user_id)
            .in_("activity_type", types)
            .gte("start_time", start_date.isoformat())
            .order("start_time", desc=False)
            .limit(5000)
            .execute()
        )
        return resp.data or []
    except Exception as e:
        logger.error("Failed to fetch running activities for %s: %s", user_id, e)
        return []


def _fetch_daily_stats_since(*, user_id: str, start_date: date) -> list[dict]:
    sb = get_supabase()
    try:
        resp = (
            sb.table("daily_stats")
            .select("date, sleeping_hours, average_stress_level, resting_heart_rate")
            .eq("user_id", user_id)
            .gte("date", start_date.isoformat())
            .order("date", desc=False)
            .limit(200)
            .execute()
        )
        return resp.data or []
    except Exception as e:
        logger.error("Failed to fetch daily_stats for %s: %s", user_id, e)
        return []


def _weekly_activity_aggregates(*, windows: list[tuple[date, date]], activities: list[dict]) -> list[dict]:
    indexed: list[tuple[date, dict]] = []
    for a in activities:
        d = _date_from_iso(a.get("start_time"))
        if d:
            indexed.append((d, a))

    out: list[dict] = []
    for w_start, w_end in windows:
        total_m = 0.0
        sessions = 0
        for d, a in indexed:
            if w_start <= d <= w_end:
                sessions += 1
                try:
                    total_m += float(a.get("distance") or 0.0)
                except (TypeError, ValueError):
                    continue
        out.append(
            {
                "start_date": w_start.isoformat(),
                "end_date": w_end.isoformat(),
                "sessions": sessions,
                "distance_km": round(total_m / 1000.0, 2),
            }
        )
    return out


def _max_distance_duration(*, activities: list[dict]) -> dict:
    max_distance_m = -1.0
    max_duration_s = -1.0
    for a in activities:
        try:
            max_distance_m = max(max_distance_m, float(a.get("distance") or 0.0))
        except (TypeError, ValueError):
            pass
        try:
            max_duration_s = max(max_duration_s, float(a.get("duration") or 0.0))
        except (TypeError, ValueError):
            pass
    return {
        "max_distance_km": round(max_distance_m / 1000.0, 2) if max_distance_m > 0 else None,
        "max_duration_minutes": round(max_duration_s / 60.0, 1) if max_duration_s > 0 else None,
    }


def _avg_sleep_past_week(*, today: date, daily_rows: list[dict]) -> dict:
    start = today - timedelta(days=6)
    hours: list[float | int | None] = []
    for r in daily_rows:
        d = _date_from_iso(r.get("date"))
        if d and start <= d <= today:
            hours.append(r.get("sleeping_hours"))
    return {"start_date": start.isoformat(), "end_date": today.isoformat(), "avg_sleep_hours": _safe_avg(hours)}


def _weekly_from_daily_stats(
    *, windows: list[tuple[date, date]], daily_rows: list[dict], key: str
) -> dict:
    indexed: list[tuple[date, dict]] = []
    for r in daily_rows:
        d = _date_from_iso(r.get("date"))
        if d:
            indexed.append((d, r))

    weekly: list[dict] = []
    for w_start, w_end in windows:
        vals: list[float | int | None] = []
        for d, r in indexed:
            if w_start <= d <= w_end:
                vals.append(r.get(key))
        w_avg = _safe_avg(vals)
        weekly.append(
            {
                "start_date": w_start.isoformat(),
                "end_date": w_end.isoformat(),
                "avg": round(w_avg, 2) if w_avg is not None else None,
            }
        )

    avg_weekly = _safe_avg([w.get("avg") for w in weekly])
    return {"weeks": weekly, "avg_weekly": round(avg_weekly, 2) if avg_weekly is not None else None}


def _weekly_training_load_from_activities(*, windows: list[tuple[date, date]], activities: list[dict]) -> dict:
    indexed: list[tuple[date, dict]] = []
    for a in activities:
        d = _date_from_iso(a.get("start_time"))
        if d:
            indexed.append((d, a))

    weekly: list[dict] = []
    for w_start, w_end in windows:
        total = 0.0
        any_vals = False
        for d, a in indexed:
            if w_start <= d <= w_end:
                v = a.get("activity_training_load")
                if v is None:
                    continue
                try:
                    total += float(v)
                    any_vals = True
                except (TypeError, ValueError):
                    continue
        weekly.append(
            {
                "start_date": w_start.isoformat(),
                "end_date": w_end.isoformat(),
                "total_load": round(total, 1) if any_vals else None,
            }
        )

    avg_weekly = _safe_avg([w.get("total_load") for w in weekly])
    return {"weeks": weekly, "avg_weekly_load": round(avg_weekly, 1) if avg_weekly is not None else None}


def build_training_evidence_payload(user_id: str) -> dict:
    """Single public function: deterministic evidence payload for plan generation."""
    user_id = user_id or settings.DEFAULT_USER_ID
    today = _utc_today()
    prefs = get_user_preferences(user_id)

    windows_4w = _rolling_week_windows(end=today, weeks=4)
    windows_6w = _rolling_week_windows(end=today, weeks=6)
    windows_8w = _rolling_week_windows(end=today, weeks=8)

    start_4w = windows_4w[0][0]
    start_6w = windows_6w[0][0]
    start_8w = windows_8w[0][0]

    athlete_profile_row = _fetch_athlete_profile_row(user_id=user_id)
    athlete_profile = _sanitize_athlete_profile(athlete_profile_row, user_id=user_id)

    # Prefer Garmin-derived vitals from `user_profiles` over user-entered values.
    # If Garmin data is missing, fall back to any manually-entered fields (legacy).
    vitals = fetch_user_profile_vitals(user_id=user_id) or {}
    if isinstance(vitals, dict):
        if vitals.get("age") is not None:
            athlete_profile["age"] = vitals.get("age")
        if vitals.get("weight_kg") is not None:
            athlete_profile["weight_kg"] = vitals.get("weight_kg")
        if vitals.get("height_cm") is not None:
            athlete_profile["height_cm"] = vitals.get("height_cm")

    user_profiles_row = _fetch_user_profiles_row(user_id=user_id)
    vo2 = _current_vo2max_from_user_profiles(user_profiles_row)
    lt = _lactate_threshold_from_user_profiles(user_profiles_row)

    activities_8w = _fetch_running_activities_since(
        user_id=user_id,
        start_date=start_8w,
        include_trail_running=prefs.include_trail_running,
    )
    daily_4w = _fetch_daily_stats_since(user_id=user_id, start_date=start_4w)

    weekly_volumes_6w = _weekly_activity_aggregates(windows=windows_6w, activities=activities_8w)
    maxes_8w = _max_distance_duration(activities=activities_8w)

    sleep_7d = _avg_sleep_past_week(today=today, daily_rows=daily_4w)
    weekly_load_4w = _weekly_training_load_from_activities(windows=windows_4w, activities=activities_8w)
    weekly_stress_4w = _weekly_from_daily_stats(windows=windows_4w, daily_rows=daily_4w, key="average_stress_level")

    insufficient_data = {
        "missing_athlete_profile": athlete_profile_row is None,
        "missing_objective": not (isinstance(athlete_profile.get("objective"), dict) and athlete_profile.get("objective")),
        # Garmin vitals (used for plan personalization); null-safe, not required to generate.
        "missing_garmin_birth_date": not bool(vitals.get("birth_date")),
        "missing_garmin_weight": vitals.get("weight_kg") is None,
        "missing_garmin_height": vitals.get("height_cm") is None,
        "missing_vo2max": vo2.get("value") is None,
        "missing_running_activities_8w": len(activities_8w) == 0,
        "missing_lactate_threshold": lt.get("hr_bpm") is None and lt.get("pace_seconds_per_km") is None,
        "missing_sleep_past_week": sleep_7d.get("avg_sleep_hours") is None,
        "missing_training_load_4w": weekly_load_4w.get("avg_weekly_load") is None,
        "missing_stress_4w": weekly_stress_4w.get("avg_weekly") is None,
    }

    payload = {
        "schema_version": "training_evidence_payload_v1",
        "user_id": user_id,
        "generated_at": _utc_now_iso(),
        "athlete_profile": athlete_profile,
        "training_evidence": {
            "garmin_performance_metrics": {
                "current_vo2max": vo2,
                "lactate_threshold": {
                    "pace": lt.get("pace"),
                    "hr_bpm": lt.get("hr_bpm"),
                    "pace_seconds_per_km": lt.get("pace_seconds_per_km"),
                },
            },
            "volume_metrics": {
                "weekly_volumes_last_6w": weekly_volumes_6w,
                "max_distance_last_8w": maxes_8w.get("max_distance_km"),
                "max_duration_last_8w": maxes_8w.get("max_duration_minutes"),
            },
            "recovery_indicators": {
                "avg_sleep_past_week": sleep_7d,
                "avg_weekly_training_load_last_4w": weekly_load_4w,
                "avg_weekly_stress_last_4w": {
                    "weeks": weekly_stress_4w.get("weeks"),
                    "avg_weekly_stress": weekly_stress_4w.get("avg_weekly"),
                },
            },
            "time_ranges": {
                "weekly_volumes_last_6w": {"start_date": start_6w.isoformat(), "end_date": today.isoformat()},
                "activities_last_8w": {"start_date": start_8w.isoformat(), "end_date": today.isoformat()},
                "daily_stats_last_4w": {"start_date": start_4w.isoformat(), "end_date": today.isoformat()},
            },
        },
        "insufficient_data": {"any": any(insufficient_data.values()), **insufficient_data},
    }

    try:
        json.dumps(payload)
    except TypeError as e:
        logger.error("Evidence payload not JSON-serializable for %s: %s", user_id, e)
        payload = {
            "schema_version": "training_evidence_payload_v1",
            "user_id": user_id,
            "generated_at": _utc_now_iso(),
            "athlete_profile": athlete_profile,
            "training_evidence": {},
            "insufficient_data": {"any": True, **insufficient_data},
        }

    return payload

