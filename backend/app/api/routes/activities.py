import json
import logging
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.config import settings
from app.api.deps import get_current_user, get_current_user_id
from app.db.supabase_client import get_supabase
from app.services.formatters import meters_to_km, seconds_to_duration, speed_to_pace, kmh_to_pace
from app.services.activity_type_service import running_activity_types
from app.services.user_preferences_service import get_user_preferences
from app.services.activity_ai_analysis_store import (
    DEFAULT_ACTIVITY_ANALYSIS_PROMPT_VERSION,
    RACE_ACTIVITY_ANALYSIS_PROMPT_VERSION,
    fetch_activity_analysis_text,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/activities", tags=["activities"], dependencies=[Depends(get_current_user)])

# Fields returned in the list endpoint (lighter than the full row).
#
# Keep a fallback list so the endpoint still works if the DB migration adding
# subjective columns hasn't been applied yet.
LIST_FIELDS_BASE = (
    "garmin_activity_id, activity_name, activity_type, start_time, "
    "event_type_key, "
    "distance, duration, average_speed, average_hr, max_hr, calories, "
    "aerobic_training_effect, anaerobic_training_effect, training_effect_label, "
    "activity_training_load, laps"
)

LIST_FIELDS = LIST_FIELDS_BASE + ", feel, perceived_effort, subjective_source"


def _format_laps(laps_raw: Any) -> list[dict] | None:
    """Parse and format the laps JSONB column."""
    if laps_raw is None:
        return None
    if isinstance(laps_raw, str):
        try:
            laps_raw = json.loads(laps_raw)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(laps_raw, list):
        return None

    formatted = []
    for i, lap in enumerate(laps_raw):
        formatted.append({
            "lap_number": i + 1,
            "distance_km": lap.get("distance"),  # already stored in km
            "pace": kmh_to_pace(lap.get("averageSpeed")),  # stored in km/h
            "average_hr": lap.get("averageHR"),
            "elevation_gain": lap.get("elevationGain"),  # stored in meters
        })
    return formatted


def _format_activity_summary(row: dict) -> dict:
    """Format a DB row into the activity list response shape."""
    return {
        "garmin_activity_id": row.get("garmin_activity_id"),
        "activity_name": row.get("activity_name"),
        "activity_type": row.get("activity_type"),
        "start_time": row.get("start_time"),
        "event_type_key": row.get("event_type_key"),
        "distance_km": meters_to_km(row.get("distance")),
        "duration": seconds_to_duration(row.get("duration")),
        "pace": speed_to_pace(row.get("average_speed")),
        "average_hr": row.get("average_hr"),
        "max_hr": row.get("max_hr"),
        "calories": row.get("calories"),
        "aerobic_training_effect": round(row["aerobic_training_effect"], 1) if row.get("aerobic_training_effect") is not None else None,
        "anaerobic_training_effect": round(row["anaerobic_training_effect"], 1) if row.get("anaerobic_training_effect") is not None else None,
        "training_effect_label": row.get("training_effect_label"),
        "activity_training_load": row.get("activity_training_load"),
        "laps": _format_laps(row.get("laps")),
        "feel": row.get("feel"),
        "perceived_effort": row.get("perceived_effort"),
        "subjective_source": row.get("subjective_source"),
    }


def _format_activity_detail(row: dict) -> dict:
    """Format a DB row into the full activity detail response."""
    # Start with the summary fields
    result = _format_activity_summary(row)

    # Parse JSONB columns
    hr_zones = row.get("hr_zones")
    if isinstance(hr_zones, str):
        try:
            hr_zones = json.loads(hr_zones)
        except (json.JSONDecodeError, TypeError):
            hr_zones = None

    weather = row.get("weather")
    if isinstance(weather, str):
        try:
            weather = json.loads(weather)
        except (json.JSONDecodeError, TypeError):
            weather = None

    # Add detail-only fields
    result.update({
        "moving_duration": seconds_to_duration(row.get("moving_duration")),
        "elevation_gain": row.get("elevation_gain"),
        "elevation_loss": row.get("elevation_loss"),
        "max_speed_pace": speed_to_pace(row.get("max_speed")),
        "min_hr": row.get("min_hr"),
        "recovery_heart_rate": row.get("recovery_heart_rate"),
        "moderate_intensity_minutes": row.get("moderate_intensity_minutes"),
        "vigorous_intensity_minutes": row.get("vigorous_intensity_minutes"),
        "avg_respiration_rate": row.get("avg_respiration_rate"),
        "min_respiration_rate": row.get("min_respiration_rate"),
        "max_respiration_rate": row.get("max_respiration_rate"),
        "avg_power": row.get("avg_power"),
        "max_power": row.get("max_power"),
        "normalized_power": row.get("normalized_power"),
        "aerobic_training_effect_message": row.get("aerobic_training_effect_message"),
        "anaerobic_training_effect_message": row.get("anaerobic_training_effect_message"),
        "hr_zones": hr_zones,
        "weather": weather,
    })
    return result


def _date_from_iso_datetime(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _parse_iso_date(value: str | None, *, field_name: str) -> date | None:
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}: expected YYYY-MM-DD")


class SubjectiveActivityUpdate(BaseModel):
    feel: int | None = Field(default=None, ge=1, le=5)
    perceived_effort: int | None = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def _at_least_one_value(self) -> "SubjectiveActivityUpdate":
        if self.feel is None and self.perceived_effort is None:
            raise ValueError("Provide at least one of feel or perceived_effort")
        return self


class SubjectiveActivityResponse(BaseModel):
    garmin_activity_id: int
    feel: int | None = None
    perceived_effort: int | None = None
    subjective_source: str | None = None
    subjective_updated_at: str | None = None


@router.get("")
async def list_activities(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    activity_type: str | None = Query(default=None),
    start_date: str | None = Query(default=None, description="Filter start_time >= start_date (YYYY-MM-DD)"),
    end_date: str | None = Query(default=None, description="Filter start_time <= end_date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
):
    """List activities for the authenticated user, ordered by start_time descending."""
    try:
        sb = get_supabase()
        start_d = _parse_iso_date(start_date, field_name="start_date")
        end_d = _parse_iso_date(end_date, field_name="end_date")
        if start_d and end_d and end_d < start_d:
            raise HTTPException(status_code=400, detail="Invalid date window: end_date must be >= start_date")

        def _build_query(select_fields: str):
            return (
                sb.table("activities")
                .select(select_fields)
                .eq("user_id", user_id)
                .order("start_time", desc=True)
                .range(offset, offset + limit - 1)
            )

        query = _build_query(LIST_FIELDS)
        if start_d:
            # PostgREST will parse YYYY-MM-DD as a timestamptz lower bound.
            query = query.gte("start_time", start_d.isoformat())
        if end_d:
            # Inclusive end-of-day bound in UTC. Use explicit offset to avoid timezone ambiguity.
            query = query.lte("start_time", f"{end_d.isoformat()}T23:59:59+00:00")
        if activity_type:
            # Compatibility: callers pass activity_type=running expecting the app's "running family".
            if activity_type.strip().lower() == "running":
                prefs = get_user_preferences(user_id)
                types = running_activity_types(include_trail_running=prefs.include_trail_running)
                query = query.in_("activity_type", types)
            else:
                query = query.eq("activity_type", activity_type)

        try:
            result = query.execute()
        except Exception as e:
            # Graceful fallback when DB hasn't been migrated yet.
            msg = str(e).lower()
            missing_subjective_cols = (
                ("column" in msg and "does not exist" in msg)
                and any(k in msg for k in ("feel", "perceived_effort", "subjective_source"))
            )
            if not missing_subjective_cols:
                raise
            logger.warning("Activities list missing subjective columns; falling back to base fields")
            fallback_q = _build_query(LIST_FIELDS_BASE)
            if start_d:
                fallback_q = fallback_q.gte("start_time", start_d.isoformat())
            if end_d:
                fallback_q = fallback_q.lte("start_time", f"{end_d.isoformat()}T23:59:59+00:00")
            if activity_type:
                if activity_type.strip().lower() == "running":
                    prefs = get_user_preferences(user_id)
                    types = running_activity_types(include_trail_running=prefs.include_trail_running)
                    fallback_q = fallback_q.in_("activity_type", types)
                else:
                    fallback_q = fallback_q.eq("activity_type", activity_type)
            result = fallback_q.execute()
        return [_format_activity_summary(row) for row in (result.data or [])]
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to list activities: %s", e)
        raise HTTPException(status_code=500, detail="Failed to list activities")


@router.get("/{garmin_activity_id}")
async def get_activity(garmin_activity_id: int, user_id: str = Depends(get_current_user_id)):
    """Get full details for a single activity."""
    try:
        sb = get_supabase()
        result = (
            sb.table("activities")
            .select("*")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", garmin_activity_id)
            .execute()
        )
        if not result.data:
            raise HTTPException(status_code=404, detail="Activity not found")
        return _format_activity_detail(result.data[0])
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get activity %s: %s", garmin_activity_id, e)
        raise HTTPException(status_code=500, detail="Failed to load activity")


@router.patch("/{garmin_activity_id}/subjective", response_model=SubjectiveActivityResponse)
async def patch_activity_subjective(
    garmin_activity_id: int,
    payload: SubjectiveActivityUpdate,
    user_id: str = Depends(get_current_user_id),
):
    """Update subjective activity context fields (feel, perceived effort).

    These fields are only supported for running-family activities. If Garmin provides
    these values (subjective_source='garmin'), Coach treats them as read-only.
    """
    sb = get_supabase()
    try:
        result = (
            sb.table("activities")
            .select("garmin_activity_id, activity_type, feel, perceived_effort, subjective_source, subjective_updated_at")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", garmin_activity_id)
            .limit(1)
            .execute()
        )
        if not result.data:
            raise HTTPException(status_code=404, detail="Activity not found")
        row = result.data[0] or {}

        activity_type = (row.get("activity_type") or "").strip().lower()
        prefs = get_user_preferences(user_id)
        allowed_types = set(running_activity_types(include_trail_running=prefs.include_trail_running))
        if activity_type not in allowed_types:
            raise HTTPException(
                status_code=400,
                detail="Subjective effort is only available for running activities",
            )

        source = (row.get("subjective_source") or "").strip().lower()
        if source == "garmin":
            raise HTTPException(
                status_code=409,
                detail="This activity's subjective effort is sourced from Garmin and cannot be edited here",
            )

        update: dict[str, Any] = {}
        if payload.feel is not None:
            update["feel"] = int(payload.feel)
        if payload.perceived_effort is not None:
            update["perceived_effort"] = int(payload.perceived_effort)

        # Write metadata on any change.
        update["subjective_source"] = "user"
        update["subjective_updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

        sb.table("activities").update(update).eq("user_id", user_id).eq(
            "garmin_activity_id", garmin_activity_id
        ).execute()

        # Return the updated fields.
        after = (
            sb.table("activities")
            .select("garmin_activity_id, feel, perceived_effort, subjective_source, subjective_updated_at")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", garmin_activity_id)
            .limit(1)
            .execute()
        )
        out = after.data[0] if after.data else {}
        return SubjectiveActivityResponse(
            garmin_activity_id=int(out.get("garmin_activity_id") or garmin_activity_id),
            feel=out.get("feel"),
            perceived_effort=out.get("perceived_effort"),
            subjective_source=out.get("subjective_source"),
            subjective_updated_at=out.get("subjective_updated_at"),
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to patch subjective fields for %s: %s", garmin_activity_id, e)
        raise HTTPException(status_code=500, detail="Failed to update subjective fields")


@router.get("/{garmin_activity_id}/analysis")
async def get_activity_analysis(garmin_activity_id: int, user_id: str = Depends(get_current_user_id)):
    """Return persisted AI analysis for an activity (if present)."""
    try:
        sb = get_supabase()
        result = (
            sb.table("activities")
            .select("start_time, event_type_key")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", garmin_activity_id)
            .limit(1)
            .execute()
        )
        if not result.data:
            raise HTTPException(status_code=404, detail="Activity not found")

        row = result.data[0] or {}
        start_time = row.get("start_time")
        as_of = _date_from_iso_datetime(start_time)
        event_type_key = (row.get("event_type_key") or "").strip().lower() if isinstance(row.get("event_type_key"), str) else ""
        prompt_version = RACE_ACTIVITY_ANALYSIS_PROMPT_VERSION if event_type_key == "race" else DEFAULT_ACTIVITY_ANALYSIS_PROMPT_VERSION
        if as_of is None:
            return {
                "garmin_activity_id": garmin_activity_id,
                "as_of_date": None,
                "prompt_version": prompt_version,
                "analysis_text": None,
            }

        text = fetch_activity_analysis_text(
            user_id=user_id,
            garmin_activity_id=int(garmin_activity_id),
            as_of_date=as_of,
            prompt_version=prompt_version,
        )
        return {
            "garmin_activity_id": garmin_activity_id,
            "as_of_date": as_of.isoformat(),
            "prompt_version": prompt_version,
            "analysis_text": text,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to get analysis for activity %s: %s", garmin_activity_id, e)
        raise HTTPException(status_code=500, detail="Failed to load activity analysis")
