"""Training endpoints (Task 5.4).

Expose athlete profile CRUD and training plan generation/reading endpoints
for the single-user MVP (DEFAULT_USER_ID).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException
from openai import APIConnectionError, APIError, APITimeoutError, RateLimitError
from pydantic import BaseModel, Field, ValidationError

from app.api.deps import get_current_user, get_current_user_id
from app.db.supabase_client import get_supabase
from app.services.athlete_profile_service import fetch_athlete_profile, upsert_athlete_profile
from app.services.training_plan_generator_service import generate_and_persist_training_plan
from app.services.user_profile_vitals_service import fetch_user_profile_vitals
from app.services.llm_pricing import pricing_version
from app.services.llm_telemetry import TelemetryRun
from app.services.llm_telemetry_store import persist_llm_telemetry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["training"], dependencies=[Depends(get_current_user)])

DayOfWeek = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MappingSource = Literal["manual", "auto"]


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


def _format_validation_error(e: ValidationError, *, prefix: str) -> str:
    parts: list[str] = []
    for err in e.errors():
        loc = ".".join(str(x) for x in (err.get("loc") or []) if x is not None)
        msg = err.get("msg") or "invalid value"
        parts.append(f"{loc}: {msg}" if loc else msg)
    details = "; ".join(parts) if parts else str(e)
    return f"{prefix}: {details}"


def _parse_iso_date(value: str | None, *, field_name: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail=f"Missing {field_name}")
    # Normalize to YYYY-MM-DD (backend stores date fields as TEXT in this schema)
    return raw[:10]


def _assert_valid_day(day: str) -> str:
    d = (day or "").strip().lower()
    if d not in {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}:
        raise HTTPException(status_code=400, detail="Invalid day: expected monday..sunday")
    return d


def _assert_plan_belongs_to_user(*, user_id: str, plan_id: str) -> None:
    sb = get_supabase()
    try:
        resp = (
            sb.table("training_plans")
            .select("id")
            .eq("user_id", user_id)
            .eq("id", plan_id)
            .limit(1)
            .execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail="Training plan not found")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to verify plan ownership for %s plan_id=%s: %s", user_id, plan_id, e)
        raise HTTPException(status_code=500, detail="Failed to verify training plan")


def _objective_distance_label(distance: str | None) -> str | None:
    if not distance:
        return None
    s = str(distance).strip().lower()
    if not s:
        return None
    if "half" in s:
        return "21.1K"
    if "marathon" in s:
        return "42.2K"
    if "10" in s:
        return "10K"
    if "5" in s:
        return "5K"
    return str(distance).strip() or None


def _objective_display_title(objective: dict) -> str:
    dist = _objective_distance_label(objective.get("distance") if isinstance(objective, dict) else None) or "Objective"
    race_name = objective.get("race_name") if isinstance(objective, dict) else None
    race_name = str(race_name).strip() if isinstance(race_name, str) else ""
    if race_name:
        return f"{race_name} ({dist})"
    return dist


class RaceInput(BaseModel):
    date: str | None = Field(default=None, max_length=32)
    distance: str | None = Field(default=None, max_length=40)
    time: str | None = Field(default=None, max_length=32)


class ObjectiveInput(BaseModel):
    race_name: str | None = Field(default=None, max_length=80)
    date: str = Field(min_length=8, max_length=32)
    plan_start_date: str = Field(min_length=8, max_length=32)
    distance: str = Field(min_length=2, max_length=40)
    time: str | None = Field(default=None, max_length=32)
    total_ascent: float | None = Field(default=None, ge=0, le=100_000)


class ConstraintsInput(BaseModel):
    sessions_per_week: int | None = Field(default=None, ge=1, le=14)
    days_available: list[DayOfWeek] | None = None
    long_run_day: DayOfWeek | None = None
    custom_text: str | None = Field(default=None, max_length=160)


class AthleteProfileUpsertRequest(BaseModel):
    age: int | None = Field(default=None, ge=1, le=120)
    weight_kg: float | None = Field(default=None, ge=20, le=300)
    height_cm: int | None = Field(default=None, ge=80, le=250)
    recent_races: list[RaceInput] = Field(default_factory=list)
    objective: ObjectiveInput | None = None
    constraints: ConstraintsInput | None = None


class AthleteProfileResponse(BaseModel):
    user_id: str
    updated_at: str | None = None
    age: int | None = None
    weight_kg: float | None = None
    height_cm: int | None = None
    recent_races: list[dict] = Field(default_factory=list)
    objective: dict | None = None
    constraints: dict | None = None


class TrainingPlanGenerateResponse(BaseModel):
    plan_id: str
    training_plan_output: dict


class TrainingPlanCurrentResponse(BaseModel):
    plan_id: str
    created_at: str | None = None
    training_plan_output: dict


class TrainingPlanHistoryItem(BaseModel):
    id: str
    created_at: str | None = None
    objective_summary: str


class TrainingPlanResetResponse(BaseModel):
    ok: bool = True


class UserProfileVitalsResponse(BaseModel):
    user_id: str
    birth_date: str | None = None
    age: int | None = None
    weight_kg: float | None = None
    height_cm: int | None = None


class MappedActivity(BaseModel):
    garmin_activity_id: int
    activity_name: str
    start_time: str | None = None
    distance_km: float | None = None


class TrainingSessionMapping(BaseModel):
    plan_id: str
    week_number: int
    day: DayOfWeek
    session_index: int = 0
    planned_date: str
    source: MappingSource = "manual"
    mapped_activity: MappedActivity


class UpsertTrainingSessionMappingRequest(BaseModel):
    plan_id: str = Field(min_length=8, max_length=64)
    week_number: int = Field(ge=1, le=60)
    day: DayOfWeek
    session_index: int = Field(default=0, ge=0, le=20)
    planned_date: str = Field(min_length=8, max_length=32)
    garmin_activity_id: int = Field(ge=1)
    source: MappingSource = "manual"


class DeleteTrainingSessionMappingResponse(BaseModel):
    ok: bool = True


@router.get("/user-profile/vitals", response_model=UserProfileVitalsResponse)
async def get_user_profile_vitals(user_id: str = Depends(get_current_user_id)):
    """Return Garmin-derived vitals from `user_profiles` (404 if missing)."""
    try:
        vitals = fetch_user_profile_vitals(user_id=user_id)
        if vitals is None:
            raise HTTPException(status_code=404, detail="User profile not found")
        return UserProfileVitalsResponse(**vitals)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to load user profile vitals: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load user profile vitals")


@router.get("/athlete-profile", response_model=AthleteProfileResponse)
async def get_athlete_profile(user_id: str = Depends(get_current_user_id)):
    """Return the current athlete profile (404 if missing)."""
    try:
        profile = fetch_athlete_profile(user_id=user_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Athlete profile not found")
        return AthleteProfileResponse(**profile)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get athlete profile: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load athlete profile")


@router.put("/athlete-profile", response_model=AthleteProfileResponse)
async def put_athlete_profile(payload: Any = Body(default_factory=dict), user_id: str = Depends(get_current_user_id)):
    """Upsert athlete profile by user_id."""
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid athlete profile: JSON object expected")

    try:
        req = AthleteProfileUpsertRequest.model_validate(payload)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=_format_validation_error(e, prefix="Invalid athlete profile"))

    # Objective validation: training plan start date is required, must be a Monday, and must be <= race date.
    if req.objective is not None:
        race_date = _parse_iso_date(req.objective.date, field_name="objective.date")
        plan_start_date = _parse_iso_date(req.objective.plan_start_date, field_name="objective.plan_start_date")
        try:
            start_d = datetime.fromisoformat(plan_start_date).date()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid objective.plan_start_date: expected YYYY-MM-DD")
        if start_d.weekday() != 0:
            raise HTTPException(status_code=400, detail="Invalid objective.plan_start_date: must be a Monday")
        if plan_start_date > race_date:
            raise HTTPException(status_code=400, detail="Invalid objective.plan_start_date: must be on or before objective.date")

    try:
        saved = upsert_athlete_profile(user_id=user_id, athlete_profile=req.model_dump())
        return AthleteProfileResponse(**saved)
    except Exception as e:
        logger.error("Failed to upsert athlete profile: %s", e)
        raise HTTPException(status_code=500, detail="Failed to save athlete profile")


def _get_current_plan_id(*, user_id: str) -> str | None:
    sb = get_supabase()
    try:
        resp = sb.table("training_plan_state").select("current_plan_id").eq("user_id", user_id).execute()
        if not resp.data:
            return None
        return (resp.data[0] or {}).get("current_plan_id")
    except Exception as e:
        logger.error("Failed to fetch training_plan_state for %s: %s", user_id, e)
        raise


def _fetch_training_plan_row(*, user_id: str, plan_id: str) -> dict | None:
    sb = get_supabase()
    try:
        resp = (
            sb.table("training_plans")
            .select("id, user_id, created_at, training_plan_output, step1_user_inputs")
            .eq("user_id", user_id)
            .eq("id", plan_id)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None
    except Exception as e:
        logger.error("Failed to fetch training_plans row for %s plan_id=%s: %s", user_id, plan_id, e)
        raise


@router.get("/training/plan", response_model=TrainingPlanCurrentResponse)
async def get_current_training_plan(user_id: str = Depends(get_current_user_id)):
    """Return the current training plan (404 if none exists)."""
    try:
        plan_id = _get_current_plan_id(user_id=user_id)
        if not plan_id:
            raise HTTPException(status_code=404, detail="Training plan not found")

        row = _fetch_training_plan_row(user_id=user_id, plan_id=plan_id)
        if not row:
            raise HTTPException(status_code=404, detail="Training plan not found")

        output = _parse_json(row.get("training_plan_output"))
        if not isinstance(output, dict):
            raise HTTPException(status_code=500, detail="Stored training plan is invalid")

        return TrainingPlanCurrentResponse(plan_id=row.get("id") or plan_id, created_at=row.get("created_at"), training_plan_output=output)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get current training plan: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load training plan")


@router.post("/training/plan", response_model=TrainingPlanGenerateResponse)
async def generate_training_plan(
    background_tasks: BackgroundTasks,
    _: Any = Body(default_factory=dict),
    user_id: str = Depends(get_current_user_id),
):
    """Generate a new plan using the latest athlete profile + computed evidence."""
    t0 = perf_counter()
    run = TelemetryRun(user_id=user_id, kind="plan_definition", surface="plan", pricing_version=pricing_version())
    try:
        result = generate_and_persist_training_plan(user_id, telemetry=run)
        run.plan_id = result.get("plan_id") if isinstance(result, dict) else None
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        # Background persistence should never impact UX.
        try:
            if background_tasks is not None and (run.has_any_llm_call() or (not run.ok)):
                background_tasks.add_task(persist_llm_telemetry, run)
            elif run.has_any_llm_call() or (not run.ok):
                persist_llm_telemetry(run)
        except Exception:
            pass
        return TrainingPlanGenerateResponse(**result)
    except ValueError as e:
        run.mark_failure(error_type=type(e).__name__, error_message=str(e))
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        try:
            persist_llm_telemetry(run)
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=str(e))
    except (APITimeoutError, RateLimitError, APIConnectionError, APIError) as e:
        run.mark_failure(error_type=type(e).__name__, error_message=str(e))
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        try:
            persist_llm_telemetry(run)
        except Exception:
            pass
        logger.error("OpenAI call failed: %s", e)
        raise HTTPException(status_code=502, detail="Plan generation service is temporarily unavailable. Please try again.")
    except ValidationError as e:
        run.mark_failure(error_type=type(e).__name__, error_message=str(e))
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        try:
            persist_llm_telemetry(run)
        except Exception:
            pass
        # Model output violated schema; treat as upstream failure.
        logger.error("LLM output validation failed: %s", e)
        raise HTTPException(status_code=502, detail="Plan generation failed due to an upstream response issue. Please try again.")
    except RuntimeError as e:
        run.mark_failure(error_type=type(e).__name__, error_message=str(e))
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        try:
            persist_llm_telemetry(run)
        except Exception:
            pass
        # e.g. missing OPENAI_API_KEY / client not configured
        logger.error("Plan generation runtime error: %s", e)
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        run.mark_failure(error_type=type(e).__name__, error_message=str(e))
        run.set_latency_total_ms(int(round((perf_counter() - t0) * 1000)))
        try:
            persist_llm_telemetry(run)
        except Exception:
            pass
        logger.error("Failed to generate training plan: %s", e)
        raise HTTPException(status_code=500, detail="Failed to generate training plan")


@router.post("/training/plan/reset", response_model=TrainingPlanResetResponse)
async def reset_current_training_plan(user_id: str = Depends(get_current_user_id)):
    """Deactivate the current plan pointer (keep history in `training_plans`)."""
    sb = get_supabase()
    now = _utc_now_iso()
    try:
        sb.table("training_plan_state").upsert(
            {"user_id": user_id, "current_plan_id": None, "updated_at": now},
            on_conflict="user_id",
        ).execute()
        return TrainingPlanResetResponse(ok=True)
    except Exception as e:
        logger.error("Failed to reset training_plan_state for %s: %s", user_id, e)
        raise HTTPException(status_code=500, detail="Failed to reset training plan")


@router.get("/training/session-mappings", response_model=list[TrainingSessionMapping])
async def list_training_session_mappings(plan_id: str, user_id: str = Depends(get_current_user_id)):
    """List mapped Garmin activities for a given training plan."""
    plan_id = (plan_id or "").strip()
    if not plan_id:
        raise HTTPException(status_code=400, detail="Missing plan_id")

    _assert_plan_belongs_to_user(user_id=user_id, plan_id=plan_id)

    sb = get_supabase()
    try:
        resp = (
            sb.table("training_session_activity_mappings")
            .select(
                "plan_id, week_number, day, session_index, planned_date, garmin_activity_id, garmin_activity_name, source"
            )
            .eq("user_id", user_id)
            .eq("plan_id", plan_id)
            .order("week_number", desc=False)
            .execute()
        )
        rows = resp.data or []
    except Exception as e:
        logger.error("Failed to list session mappings for %s plan_id=%s: %s", user_id, plan_id, e)
        raise HTTPException(status_code=500, detail="Failed to load session mappings")

    # Fetch lightweight activity details in one query (non-fatal if it fails).
    activity_ids: list[int] = []
    for r in rows:
        gid = r.get("garmin_activity_id")
        try:
            activity_ids.append(int(gid))
        except (TypeError, ValueError):
            continue

    activity_by_id: dict[int, dict] = {}
    if activity_ids:
        try:
            aresp = (
                sb.table("activities")
                .select("garmin_activity_id, activity_name, start_time, distance")
                .eq("user_id", user_id)
                .in_("garmin_activity_id", activity_ids)
                .limit(len(activity_ids))
                .execute()
            )
            for a in aresp.data or []:
                gid = a.get("garmin_activity_id")
                if gid is None:
                    continue
                try:
                    activity_by_id[int(gid)] = a
                except (TypeError, ValueError):
                    continue
        except Exception:
            activity_by_id = {}

    out: list[TrainingSessionMapping] = []
    for r in rows:
        gid = r.get("garmin_activity_id")
        try:
            gid_int = int(gid)
        except (TypeError, ValueError):
            continue
        a = activity_by_id.get(gid_int) or {}
        name = a.get("activity_name") or r.get("garmin_activity_name") or "Activity"
        start_time = a.get("start_time")
        dist_m = a.get("distance")
        try:
            dist_km = round(float(dist_m) / 1000.0, 2) if dist_m is not None else None
        except (TypeError, ValueError):
            dist_km = None

        source_raw = str(r.get("source") or "manual").strip().lower()
        source: MappingSource = "auto" if source_raw == "auto" else "manual"

        out.append(
            TrainingSessionMapping(
                plan_id=str(r.get("plan_id") or plan_id),
                week_number=int(r.get("week_number") or 0),
                day=_assert_valid_day(str(r.get("day") or "")),  # type: ignore[arg-type]
                session_index=int(r.get("session_index") or 0),
                planned_date=str(r.get("planned_date") or "")[:10],
                source=source,
                mapped_activity=MappedActivity(
                    garmin_activity_id=gid_int,
                    activity_name=str(name),
                    start_time=str(start_time) if isinstance(start_time, str) else None,
                    distance_km=dist_km,
                ),
            )
        )
    return out


@router.put("/training/session-mappings", response_model=TrainingSessionMapping)
async def upsert_training_session_mapping(
    payload: UpsertTrainingSessionMappingRequest, user_id: str = Depends(get_current_user_id)
):
    """Upsert a mapping for a single planned session to a Garmin activity."""
    plan_id = payload.plan_id.strip()
    _assert_plan_belongs_to_user(user_id=user_id, plan_id=plan_id)

    planned_date = _parse_iso_date(payload.planned_date, field_name="planned_date")
    day = _assert_valid_day(payload.day)

    sb = get_supabase()

    # Verify activity exists for this user (and get canonical name snapshot).
    try:
        act = (
            sb.table("activities")
            .select("garmin_activity_id, activity_name, start_time, distance")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", int(payload.garmin_activity_id))
            .limit(1)
            .execute()
        )
        if not act.data:
            raise HTTPException(status_code=404, detail="Activity not found")
        activity_row = act.data[0] or {}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to load activity %s for mapping: %s", payload.garmin_activity_id, e)
        raise HTTPException(status_code=500, detail="Failed to validate activity")

    activity_name = str(activity_row.get("activity_name") or "Activity")

    # Enforce 1:1 activity usage within this plan.
    try:
        existing = (
            sb.table("training_session_activity_mappings")
            .select("week_number, day, session_index")
            .eq("user_id", user_id)
            .eq("plan_id", plan_id)
            .eq("garmin_activity_id", int(payload.garmin_activity_id))
            .limit(1)
            .execute()
        )
        if existing.data:
            row = existing.data[0] or {}
            same_session = (
                int(row.get("week_number") or -1) == int(payload.week_number)
                and str(row.get("day") or "").strip().lower() == day
                and int(row.get("session_index") or -1) == int(payload.session_index)
            )
            if not same_session:
                raise HTTPException(status_code=409, detail="This activity is already mapped to another session")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to check existing activity mapping: %s", e)
        raise HTTPException(status_code=500, detail="Failed to validate mapping")

    now = _utc_now_iso()
    record = {
        "user_id": user_id,
        "plan_id": plan_id,
        "week_number": int(payload.week_number),
        "day": day,
        "session_index": int(payload.session_index),
        "planned_date": planned_date,
        "garmin_activity_id": int(payload.garmin_activity_id),
        "garmin_activity_name": activity_name,
        "source": payload.source,
        "updated_at": now,
    }

    try:
        sb.table("training_session_activity_mappings").upsert(
            record,
            on_conflict="user_id,plan_id,week_number,day,session_index",
        ).execute()
    except Exception as e:
        logger.error("Failed to upsert session mapping for %s plan_id=%s: %s", user_id, plan_id, e)
        raise HTTPException(status_code=500, detail="Failed to save mapping")

    dist_m = activity_row.get("distance")
    try:
        dist_km = round(float(dist_m) / 1000.0, 2) if dist_m is not None else None
    except (TypeError, ValueError):
        dist_km = None
    start_time = activity_row.get("start_time")

    return TrainingSessionMapping(
        plan_id=plan_id,
        week_number=int(payload.week_number),
        day=day,  # type: ignore[arg-type]
        session_index=int(payload.session_index),
        planned_date=planned_date,
        source=payload.source,
        mapped_activity=MappedActivity(
            garmin_activity_id=int(payload.garmin_activity_id),
            activity_name=activity_name,
            start_time=str(start_time) if isinstance(start_time, str) else None,
            distance_km=dist_km,
        ),
    )


@router.delete("/training/session-mappings", response_model=DeleteTrainingSessionMappingResponse)
async def delete_training_session_mapping(
    plan_id: str,
    week_number: int,
    day: DayOfWeek,
    session_index: int = 0,
    user_id: str = Depends(get_current_user_id),
):
    """Delete a mapping (revert session to Planned/Missed)."""
    plan_id = (plan_id or "").strip()
    if not plan_id:
        raise HTTPException(status_code=400, detail="Missing plan_id")

    _assert_plan_belongs_to_user(user_id=user_id, plan_id=plan_id)
    d = _assert_valid_day(day)

    sb = get_supabase()
    try:
        (
            sb.table("training_session_activity_mappings")
            .delete()
            .eq("user_id", user_id)
            .eq("plan_id", plan_id)
            .eq("week_number", int(week_number))
            .eq("day", d)
            .eq("session_index", int(session_index))
            .execute()
        )
        return DeleteTrainingSessionMappingResponse(ok=True)
    except Exception as e:
        logger.error("Failed to delete mapping for %s plan_id=%s: %s", user_id, plan_id, e)
        raise HTTPException(status_code=500, detail="Failed to delete mapping")


@router.get("/training/plan/history", response_model=list[TrainingPlanHistoryItem])
async def training_plan_history(limit: int = 20, user_id: str = Depends(get_current_user_id)):
    """Return compact plan history (no huge payload), newest first."""
    limit = max(1, min(int(limit or 20), 50))
    sb = get_supabase()
    try:
        resp = (
            sb.table("training_plans")
            .select("id, created_at, step1_user_inputs")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        out: list[TrainingPlanHistoryItem] = []
        for row in resp.data or []:
            step1 = _parse_json(row.get("step1_user_inputs")) or {}
            if not isinstance(step1, dict):
                step1 = {}
            objective = step1.get("objective") or {}
            if not isinstance(objective, dict):
                objective = {}

            title = _objective_display_title(objective)
            date = objective.get("date")
            time = objective.get("time")
            summary = f"{title}" + (f" on {date}" if date else "") + (f" ({time})" if time else "")

            out.append(
                TrainingPlanHistoryItem(
                    id=row.get("id"),
                    created_at=row.get("created_at"),
                    objective_summary=summary,
                )
            )
        return out
    except Exception as e:
        logger.error("Failed to list training plan history: %s", e)
        raise HTTPException(status_code=500, detail="Failed to load training plan history")

