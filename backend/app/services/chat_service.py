"""LLM chat logic — Phase 3.

Task 3.1 implements a deterministic context builder that is safe to hand to an
LLM (no per-second streams) and can be reused across all intents.
"""

from __future__ import annotations

import json
import logging
import time
from time import perf_counter
from datetime import date, datetime, timedelta, timezone
from typing import Any

from supabase import Client

from openai import OpenAI

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.activity_ai_analysis_store import (
    DEFAULT_ACTIVITY_ANALYSIS_PROMPT_VERSION,
    RACE_ACTIVITY_ANALYSIS_PROMPT_VERSION,
    fetch_activity_analysis_text,
    upsert_activity_analysis_text,
)
from app.services.athlete_profile_service import fetch_athlete_profile
from app.services.formatters import meters_to_km, seconds_to_duration, speed_to_pace, kmh_to_pace
from app.services.race_time_prediction_service import compute_race_time_predictions
from app.services.summary_service import get_weekly_summary
from app.services.training_plan_digest_service import build_active_plan_digest
from app.services.llm_pricing import compute_cost_usd, safe_extract_usage_tokens
from app.services.llm_telemetry import TelemetryCall, TelemetryRun

logger = logging.getLogger(__name__)

# Telemetry / prompt versions
CHAT_INTENT_PROMPT_VERSION = "intent_classifier_v1"
CHAT_MAIN_PROMPT_VERSION = "coach_main_v1"

# OpenAI client (openai>=1.0.0). If the key is missing, we fall back.
_openai_client: OpenAI | None = OpenAI(api_key=settings.OPENAI_API_KEY) if settings.OPENAI_API_KEY else None

# Cache the *context*, not responses.
_CONTEXT_CACHE: dict[str, dict[str, Any]] = {}
_CACHE_TTL_SECONDS = 45 * 60  # 45 minutes (fits the 30–60 min recommendation)


def _feel_label(feel: int | None) -> str | None:
    if feel is None:
        return None
    mapping = {
        1: "very_weak",
        2: "weak",
        3: "normal",
        4: "strong",
        5: "very_strong",
    }
    return mapping.get(int(feel))


def _perceived_effort_label(rpe: int | None) -> str | None:
    """Return the user-facing label for perceived effort (1..10)."""
    if rpe is None:
        return None
    mapping = {
        1: "very_light",
        2: "light",
        3: "moderate",
        4: "somewhat_hard",
        5: "hard",
        6: "hard",
        7: "very_hard",
        8: "very_hard",
        9: "extremely_hard",
        10: "maximum",
    }
    return mapping.get(int(rpe))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _context_cache_key(user_id: str) -> str:
    return f"user:{user_id}:coach_context:v3:current"


def _context_cache_key_asof(user_id: str, as_of: date) -> str:
    return f"user:{user_id}:coach_context:v3:asof:{as_of.isoformat()}"


def invalidate_context_cache(user_id: str) -> None:
    """Delete any cached base context for this user."""
    # Clear both current and any anchored context variants.
    prefixes = (
        f"user:{user_id}:coach_context:v1",
        f"user:{user_id}:coach_context:v2:",
        f"user:{user_id}:coach_context:v3:",
    )
    for k in list(_CONTEXT_CACHE.keys()):
        if any(k.startswith(p) for p in prefixes):
            _CONTEXT_CACHE.pop(k, None)


def _get_cached_context(cache_key: str) -> dict | None:
    entry = _CONTEXT_CACHE.get(cache_key)
    if not entry:
        return None
    if entry["expires_at"] <= time.time():
        _CONTEXT_CACHE.pop(cache_key, None)
        return None
    return entry["value"]


def _set_cached_context(cache_key: str, ctx: dict) -> None:
    _CONTEXT_CACHE[cache_key] = {
        "expires_at": time.time() + _CACHE_TTL_SECONDS,
        "value": ctx,
    }


def _fetch_athlete_profile(sb: Client, user_id: str) -> dict:
    # Only fields needed for coaching (no secrets/tokens).
    fields = (
        "gender, weight, height, birth_date, activity_level, "
        "vo2max_running, vo2max_cycling, lactate_threshold_speed, lactate_threshold_heart_rate, "
        "ftp_auto_detected, available_training_days, preferred_long_training_days, sleep_time, wake_time"
    )
    try:
        result = sb.table("user_profiles").select(fields).eq("user_id", user_id).execute()
        row = result.data[0] if result.data else {}
    except Exception as e:
        logger.error("Failed to load user profile for %s: %s", user_id, e)
        return {}

    # Normalize a couple units to be human-friendly (still deterministic).
    weight_g = row.get("weight")
    if isinstance(weight_g, (int, float)):
        row["weight_kg"] = round(weight_g / 1000.0, 1)
    return row


def _format_recent_activity_summary(row: dict) -> dict:
    # Keep this lightweight (no big JSONB blobs).
    return {
        "garmin_activity_id": row.get("garmin_activity_id"),
        "activity_name": row.get("activity_name"),
        "activity_type": row.get("activity_type"),
        "start_time": row.get("start_time"),
        "distance_km": meters_to_km(row.get("distance")),
        "duration": seconds_to_duration(row.get("duration")),
        "pace": speed_to_pace(row.get("average_speed")),
        "average_hr": row.get("average_hr"),
        "max_hr": row.get("max_hr"),
        "calories": row.get("calories"),
        "aerobic_training_effect": round(row["aerobic_training_effect"], 1)
        if row.get("aerobic_training_effect") is not None
        else None,
        "anaerobic_training_effect": round(row["anaerobic_training_effect"], 1)
        if row.get("anaerobic_training_effect") is not None
        else None,
        "training_effect_label": row.get("training_effect_label"),
        "activity_training_load": row.get("activity_training_load"),
        "elevation_gain": row.get("elevation_gain"),
        "perceived_effort": row.get("perceived_effort"),
        "perceived_effort_label": _perceived_effort_label(row.get("perceived_effort")),
        "feel": row.get("feel"),
        "feel_label": _feel_label(row.get("feel")),
        "subjective_source": row.get("subjective_source"),
    }


def _fetch_recent_activity_summaries(
    sb: Client, user_id: str, limit: int = 10, *, as_of_date: date | None = None
) -> list[dict]:
    base_fields = (
        "garmin_activity_id, activity_name, activity_type, start_time, "
        "distance, duration, average_speed, average_hr, max_hr, calories, "
        "aerobic_training_effect, anaerobic_training_effect, training_effect_label, "
        "activity_training_load, elevation_gain"
    )
    fields = base_fields + ", feel, perceived_effort, subjective_source"
    try:
        try:
            q = sb.table("activities").select(fields).eq("user_id", user_id)
        except Exception:
            q = sb.table("activities").select(base_fields).eq("user_id", user_id)
        if as_of_date is not None:
            # Use an exclusive upper bound to include all activity times on as_of_date.
            q = q.lt("start_time", (as_of_date + timedelta(days=1)).isoformat())
        try:
            result = q.order("start_time", desc=True).limit(limit).execute()
        except Exception as e:
            msg = str(e).lower()
            missing_subjective_cols = (
                ("column" in msg and "does not exist" in msg)
                and any(k in msg for k in ("feel", "perceived_effort", "subjective_source"))
            )
            if not missing_subjective_cols:
                raise
            logger.warning("Recent activity summaries missing subjective columns; falling back to base fields")
            q2 = sb.table("activities").select(base_fields).eq("user_id", user_id)
            if as_of_date is not None:
                q2 = q2.lt("start_time", (as_of_date + timedelta(days=1)).isoformat())
            result = q2.order("start_time", desc=True).limit(limit).execute()
        rows = result.data or []
        return [_format_recent_activity_summary(r) for r in rows]
    except Exception as e:
        logger.error("Failed to load recent activities for %s: %s", user_id, e)
        return []


def _objective_distance_to_prediction_key(distance: str | None) -> str | None:
    s = (distance or "").strip().lower()
    if not s:
        return None
    # Keep this aligned with the UI mapping in `frontend/components/plan-tab.tsx`.
    if "half" in s:
        return "half_marathon"
    if "marathon" in s:
        return "marathon"
    if "10" in s:
        return "10k"
    if "5" in s:
        return "5k"
    if "21" in s:
        return "half_marathon"
    if "42" in s:
        return "marathon"
    return None


def _fetch_athlete_objective(*, user_id: str) -> dict | None:
    """Fetch `athlete_profiles.objective` (sanitized by the athlete profile service)."""
    try:
        profile = fetch_athlete_profile(user_id=user_id)
        if not profile or not isinstance(profile, dict):
            return None
        objective = profile.get("objective")
        return objective if isinstance(objective, dict) and objective else None
    except Exception as e:
        logger.error("Failed to load athlete_profiles.objective for %s: %s", user_id, e)
        return None


def _parse_json(value: Any) -> dict | list | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError, ValueError):
            return None
    return None


def _fetch_race_time_predictions(sb: Client, *, user_id: str) -> dict | None:
    """Load stored `user_profiles.race_time_predictions`; fall back to compute if missing."""
    try:
        resp = (
            sb.table("user_profiles")
            .select("race_time_predictions")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if resp.data:
            raw = (resp.data[0] or {}).get("race_time_predictions")
            parsed = _parse_json(raw)
            if isinstance(parsed, dict) and parsed:
                return parsed
    except Exception as e:
        logger.warning("Failed to load stored race_time_predictions for %s: %s", user_id, e)

    try:
        computed = compute_race_time_predictions(user_id=user_id)
        return computed if isinstance(computed, dict) and computed else None
    except Exception as e:
        logger.warning("Failed to compute race_time_predictions for %s: %s", user_id, e)
        return None


def _extract_objective_prediction_time(*, objective: dict | None, predictions_blob: dict | None) -> str | None:
    """Return the `predicted_time` string shown in the Plan page Objective card."""
    if not objective or not isinstance(objective, dict):
        return None
    key = _objective_distance_to_prediction_key(objective.get("distance"))
    if not key:
        return None
    preds = (predictions_blob or {}).get("predictions")
    if not isinstance(preds, dict):
        return None
    val = preds.get(key)
    if not isinstance(val, dict):
        return None
    t = val.get("predicted_time")
    return t.strip() if isinstance(t, str) and t.strip() else None


def _date_from_iso_datetime(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def build_base_context(user_id: str, *, as_of_date: date | None = None) -> dict:
    """Build the base deterministic context envelope for the LLM.

    This is safe by construction: no per-second streams and no secrets.
    """
    cache_key = _context_cache_key_asof(user_id, as_of_date) if as_of_date else _context_cache_key(user_id)
    cached = _get_cached_context(cache_key)
    if cached is not None:
        return cached

    sb = get_supabase()

    athlete_profile = _fetch_athlete_profile(sb, user_id) or {}
    athlete_objective = _fetch_athlete_objective(user_id=user_id)
    race_time_predictions = _fetch_race_time_predictions(sb, user_id=user_id) if athlete_objective else None
    objective_prediction_time = _extract_objective_prediction_time(
        objective=athlete_objective, predictions_blob=race_time_predictions
    )
    # Surface plan-related fields in the main profile blob too, so the LLM sees them naturally.
    athlete_profile["objective"] = athlete_objective
    athlete_profile["objective_prediction_time"] = objective_prediction_time
    try:
        four_week_summary = get_weekly_summary(user_id, end_date=as_of_date)
    except Exception as e:
        logger.error("Failed to build 4-week summary for %s: %s", user_id, e)
        four_week_summary = {"weeks": [], "week_deltas": [], "overall": {}, "current_state": {}}

    recent_activity_summaries = _fetch_recent_activity_summaries(sb, user_id, limit=10, as_of_date=as_of_date)

    ctx = {
        "athlete_profile": athlete_profile,
        "athlete_objective": athlete_objective,
        "objective_prediction_time": objective_prediction_time,
        "four_week_summary": four_week_summary
        or {"weeks": [], "week_deltas": [], "overall": {}, "current_state": {}},
        "recent_activity_summaries": recent_activity_summaries,
        "generated_at": _utc_now_iso(),
    }

    # Ensure JSON-serializable; if not, fail closed to a minimal safe context.
    try:
        json.dumps(ctx)
    except TypeError as e:
        logger.error("Base context not JSON-serializable for %s: %s", user_id, e)
        ctx = {
            "athlete_profile": {},
            "athlete_objective": None,
            "objective_prediction_time": None,
            "four_week_summary": {"weeks": [], "week_deltas": [], "overall": {}, "current_state": {}},
            "recent_activity_summaries": [],
            "generated_at": _utc_now_iso(),
        }

    _set_cached_context(cache_key, ctx)
    return ctx


# ------------------------------------------------------------------ #
# Task 3.2: Intent detection + deterministic orchestrator
# ------------------------------------------------------------------ #

INTENT_CATEGORIES = [
    "progress_trajectory",
    "activity_debrief",
    "patterns_root_causes",
    "training_focus",
    "plan_adjustment",
    "fatigue_risk",
    "benchmarks_normality",
    "physiology_education",
    "race_guidance",
    "anomalies_intuition",
    "unknown",
]


def _fallback_intent_classifier(user_message: str) -> dict:
    """Simple keyword-based fallback classifier with low/moderate confidence."""
    msg = (user_message or "").lower()
    keywords = {
        "progress_trajectory": ["track", "on track", "improv", "improved", "where would i stand", "stagnat"],
        "activity_debrief": ["yesterday", "debrief", "what did", "pace", "drift", "session"],
        "patterns_root_causes": ["why", "because", "keep happening", "pattern"],
        "training_focus": ["focus", "work on", "what should i", "focus on"],
        "plan_adjustment": ["too tired", "skip", "replace", "instead", "reschedule", "substitut"],
        "fatigue_risk": ["training too much", "overdoing", "rest day", "injury risk", "too much"],
        "benchmarks_normality": ["normal", "reasonable", "is this normal", "is my volume"],
        "physiology_education": ["what is", "explain", "meaning of", "what does"],
        "race_guidance": ["race", "race day", "start my race", "pace for the race", "taper"],
        "anomalies_intuition": ["feels off", "something feels off", "i feel", "felt awful"],
    }

    for intent, kws in keywords.items():
        for kw in kws:
            if kw in msg:
                return {"intent": intent if intent in INTENT_CATEGORIES else "unknown", "urgency": "low", "confidence": 0.7}

    # Default unknown
    return {"intent": "unknown", "urgency": "low", "confidence": 0.5}


def _extract_json_object(text: str) -> dict | None:
    """Best-effort extraction of a JSON object from model text."""
    if not text:
        return None
    text = text.strip()
    try:
        val = json.loads(text)
        return val if isinstance(val, dict) else None
    except Exception:
        pass

    # Try to salvage the first {...} block if the model wrapped it in extra text.
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    candidate = text[start : end + 1]
    try:
        val = json.loads(candidate)
        return val if isinstance(val, dict) else None
    except Exception:
        return None


def detect_intent(user_message: str, *, telemetry: TelemetryRun | None = None) -> dict:
    """Detect intent using the LLM; return strict JSON with keys intent/urgency/confidence.

    Falls back to a lightweight keyword classifier on error.
    """
    if not user_message:
        return {"intent": "unknown", "urgency": "low", "confidence": 0.0}

    system_prompt = (
        "You are an intent classifier. Given a user's message about running/training, "
        "output ONLY a JSON object with keys: intent, urgency, confidence. "
        f"Allowed intents: {', '.join(INTENT_CATEGORIES)}. Urgency must be one of: low, medium, high. "
        "Confidence must be a float between 0 and 1. Reply with parsable JSON and nothing else."
    )

    if _openai_client is None:
        return _fallback_intent_classifier(user_message)

    t0 = perf_counter()
    try:
        # GPT-5 mini works best via the Responses API; also set low reasoning effort
        # so we actually get user-visible text output to parse.
        resp = _openai_client.responses.create(
            model="gpt-5-mini",
            instructions=system_prompt,
            input=user_message,
            reasoning={"effort": "low"},
            max_output_tokens=120,
        )
        latency_ms = int(round((perf_counter() - t0) * 1000))
        in_tok, out_tok, tot_tok = safe_extract_usage_tokens(resp)
        cost = compute_cost_usd(model="gpt-5-mini", input_tokens=in_tok, output_tokens=out_tok)
        if telemetry is not None:
            telemetry.add_call(
                TelemetryCall(
                    call_name="intent",
                    model="gpt-5-mini",
                    prompt_version=CHAT_INTENT_PROMPT_VERSION,
                    pricing_version=telemetry.pricing_version,
                    latency_ms=latency_ms,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=tot_tok,
                    cost_usd=cost,
                    ok=True,
                )
            )
        content = (resp.output_text or "").strip()
        parsed = _extract_json_object(content)
        if not parsed:
            logger.warning("LLM intent response not JSON-parseable, falling back. raw=%s", content)
            return _fallback_intent_classifier(user_message)

        intent = parsed.get("intent") if parsed.get("intent") in INTENT_CATEGORIES else "unknown"
        urgency = parsed.get("urgency") if parsed.get("urgency") in ("low", "medium", "high") else "low"
        confidence = float(parsed.get("confidence") or 0.0)
        confidence = max(0.0, min(1.0, confidence))
        return {"intent": intent, "urgency": urgency, "confidence": confidence}
    except Exception as e:
        if telemetry is not None:
            try:
                latency_ms = int(round((perf_counter() - t0) * 1000))
                telemetry.add_call(
                    TelemetryCall(
                        call_name="intent",
                        model="gpt-5-mini",
                        prompt_version=CHAT_INTENT_PROMPT_VERSION,
                        pricing_version=telemetry.pricing_version,
                        latency_ms=latency_ms,
                        ok=False,
                        error_type=type(e).__name__,
                        error_message=str(e),
                    )
                )
            except Exception:
                pass
        logger.warning("LLM intent detection failed: %s — falling back to keyword classifier", e)
        return _fallback_intent_classifier(user_message)


def orchestrate_reasoning(intent: dict, base_context: dict) -> dict:
    """Deterministically map (intent, base_context) -> reasoning constraints.

    Example outputs:
    {
      "reasoning_style": "analytical",
      "risk_tolerance": "low",
      "max_recommendations": 3
    }
    """
    # Defaults
    constraints = {
        "reasoning_style": "analytical",
        "risk_tolerance": "medium",
        "max_recommendations": 3,
    }

    # If intent clearly asks for plan adjustment, be more prescriptive by default
    if intent and intent.get("intent") == "plan_adjustment" and intent.get("confidence", 0) >= 0.6:
        constraints["reasoning_style"] = "prescriptive"
        constraints["max_recommendations"] = 3

    # If low confidence, be conservative
    if intent.get("confidence", 0) < 0.6:
        constraints["reasoning_style"] = "conservative"
        constraints["risk_tolerance"] = "low"
        constraints["max_recommendations"] = 1

    # Inspect fatigue/readiness signals from the 4-week summary current_state
    try:
        current_state = (base_context or {}).get("four_week_summary", {}).get("current_state", {}) or {}
        training_load_status = current_state.get("training_load_status") or {}
        tsb_label = training_load_status.get("tsb_label")
        acwr_label = training_load_status.get("acwr_label")

        # If fatigue/risk is high, force conservative rules
        if tsb_label in ("very_fatigued",) or acwr_label in ("danger",):
            constraints["reasoning_style"] = "conservative"
            constraints["risk_tolerance"] = "low"
            constraints["max_recommendations"] = 1
    except Exception:
        # defensive: don't crash
        logger.debug("Failed to read training_load_status for orchestration")

    # Intent-dependent tweaks
    intent_name = (intent or {}).get("intent")
    if intent_name == "activity_debrief":
        # Debriefs should be evaluative and actionable by default.
        constraints["reasoning_style"] = "evaluative"
        constraints["risk_tolerance"] = "medium"
        constraints["max_recommendations"] = 2
    if intent_name in ("fatigue_risk", "patterns_root_causes"):
        constraints["reasoning_style"] = "analytical"
        constraints["risk_tolerance"] = "low"
        constraints["max_recommendations"] = 1

    if intent_name in ("training_focus", "progress_trajectory", "benchmarks_normality"):
        constraints["reasoning_style"] = "analytical"
        constraints["risk_tolerance"] = "medium"
        constraints["max_recommendations"] = 2

    if intent_name == "race_guidance":
        constraints["reasoning_style"] = "prescriptive"
        constraints["risk_tolerance"] = "medium"
        constraints["max_recommendations"] = 3

    if intent_name == "physiology_education":
        constraints["reasoning_style"] = "educational"
        constraints["risk_tolerance"] = "low"
        constraints["max_recommendations"] = 1

    # Ensure caps
    constraints["max_recommendations"] = int(max(1, min(3, constraints.get("max_recommendations", 3))))

    return constraints


# ------------------------------------------------------------------ #
# Context extensions (do not load automatically in Task 3.1)
# ------------------------------------------------------------------ #

def _parse_json_field(value: Any) -> list | dict | None:
    if value is None:
        return None
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return None
    return None


def _format_laps(laps_raw: Any) -> list[dict] | None:
    laps = _parse_json_field(laps_raw)
    if not isinstance(laps, list):
        return None

    formatted: list[dict] = []
    for i, lap in enumerate(laps):
        if not isinstance(lap, dict):
            continue
        formatted.append({
            "lap_number": i + 1,
            "distance_km": lap.get("distance"),  # stored in km
            "pace": kmh_to_pace(lap.get("averageSpeed")),  # stored in km/h
            "average_hr": lap.get("averageHR"),
        })
    return formatted


def _format_activity_detail(row: dict) -> dict:
    # Mirrors GET /api/activities/{id} response shape (safe: no streams).
    result = {
        "garmin_activity_id": row.get("garmin_activity_id"),
        "activity_name": row.get("activity_name"),
        "activity_type": row.get("activity_type"),
        "start_time": row.get("start_time"),
        "event_type_key": row.get("event_type_key"),
        "event_type_id": row.get("event_type_id"),
        "distance_km": meters_to_km(row.get("distance")),
        "duration": seconds_to_duration(row.get("duration")),
        "pace": speed_to_pace(row.get("average_speed")),
        "average_hr": row.get("average_hr"),
        "max_hr": row.get("max_hr"),
        "calories": row.get("calories"),
        "aerobic_training_effect": round(row["aerobic_training_effect"], 1)
        if row.get("aerobic_training_effect") is not None
        else None,
        "anaerobic_training_effect": round(row["anaerobic_training_effect"], 1)
        if row.get("anaerobic_training_effect") is not None
        else None,
        "training_effect_label": row.get("training_effect_label"),
        "activity_training_load": row.get("activity_training_load"),
        "perceived_effort": row.get("perceived_effort"),
        "perceived_effort_label": _perceived_effort_label(row.get("perceived_effort")),
        "feel": row.get("feel"),
        "feel_label": _feel_label(row.get("feel")),
        "subjective_source": row.get("subjective_source"),
        "laps": _format_laps(row.get("laps")),
    }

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
        "hr_zones": _parse_json_field(row.get("hr_zones")),
        "weather": _parse_json_field(row.get("weather")),
    })
    return result


def load_activity_detail(user_id: str, garmin_activity_id: int) -> dict:
    """Load a single activity's safe detail shape (laps + HR zone summaries OK)."""
    sb = get_supabase()
    try:
        result = (
            sb.table("activities")
            .select("*")
            .eq("user_id", user_id)
            .eq("garmin_activity_id", garmin_activity_id)
            .execute()
        )
        if not result.data:
            logger.warning("Activity not found for detail load: user=%s id=%s", user_id, garmin_activity_id)
            return {}
        detail = _format_activity_detail(result.data[0])
        json.dumps(detail)  # enforce serializable
        return detail
    except Exception as e:
        logger.error("Failed to load activity detail user=%s id=%s: %s", user_id, garmin_activity_id, e)
        return {}


# ------------------------------------------------------------------ #
# Task 3.3: Chat response pipeline (single main LLM call)
# ------------------------------------------------------------------ #


def _safe_json_dumps(obj: Any) -> str:
    """Dump JSON deterministically; never raise."""
    try:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    except Exception:
        return "{}"


def _format_history_snippet(conversation_history: list[dict]) -> str:
    if not conversation_history:
        return "(none)"
    lines: list[str] = []
    for m in conversation_history[-4:]:
        role = (m.get("role") or "").strip().lower()
        content = (m.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        # Keep history short; it is only for disambiguation.
        if len(content) > 900:
            content = content[:900].rstrip() + "…"
        lines.append(f"{role}: {content}")
    return "\n".join(lines) if lines else "(none)"


def _main_system_prompt() -> str:
    return (
        "You are a running coach. Be practical, supportive, and specific.\n\n"
        "Constraints:\n"
        "- Use ONLY the provided CONTEXT_JSON (and any explicitly provided message history) for facts.\n"
        "- Do NOT invent numbers or compute new metrics not present in the context,unless it's for converting metrics present in the user input.\n"
        "- Do NOT claim to remember anything outside this conversation and context.\n"
        "Relative planning rule:\n"
        "- If the user refers to a time horizon (e.g. 'half-marathon in 5 days'), you MAY give guidance using relative days (Day -5 → Day -1), without requiring calendar dates.\n"
        "Missing information policy:\n"
        "- If context is incomplete, do NOT block unless there is a safety risk.\n"
        "- Proceed with conservative, generic best-practice advice.\n"
        "- Clearly state assumptions.\n"
        "- Explain what additional info would allow more precise guidance.\n"
        "Style:\n"
        "- Prefer concise structure: short paragraphs + bullets where helpful."
    )


def _developer_prompt(intent: dict, constraints: dict) -> str:
    return (
        "You must follow the orchestrator constraints exactly.\n\n"
        f"INTENT_JSON: {_safe_json_dumps(intent)}\n"
        f"CONSTRAINTS_JSON: {_safe_json_dumps(constraints)}\n\n"
        "Critical instruction (avoid over-description):\n"
        "- The user can already see the activity stats in the UI. Do NOT restate the full workout.\n"
        "- Use at most 1–3 key numbers as evidence, then spend most of the response on implications and what to do next.\n"
        "- Always connect the session to the recent context (four_week_summary + recent_activity_summaries) when present.\n\n"
        "Objective & prediction usage:\n"
        "- If CONTEXT_JSON includes athlete_objective (or athlete_profile.objective), treat it as the user's upcoming goal race.\n"
        "- If objective_prediction_time (or athlete_profile.objective_prediction_time) is present, you MAY cite it as the current predicted time for that objective distance.\n"
        "- Do NOT say 'you haven't told me your race/distance' if athlete_objective is present.\n\n"
        "Training plan usage:\n"
        "- If CONTEXT_JSON includes active_plan_digest, use it to interpret recent training trends in context of the current phase objective.\n"
        "- Use active_plan_digest.current_week_days to understand what was done vs still planned this week.\n"
        "- Do NOT ask whether a session is completed if its status is \"done\" and a mapped_activity is present.\n"
        "- When asked to adjust/replace sessions, propose substitutions that preserve the plan intent (e.g. keep the key stimulus) and align with next_days when present.\n"
        "- Do NOT call a session \"today\" unless its date matches (CONTEXT_JSON.context_clock.client_local_date or active_plan_digest.today). Otherwise refer to it as \"Tuesday\" or by its date.\n"
        "- Do NOT invent a detailed day-by-day schedule if active_plan_digest.next_days is empty; ask a short clarifying question or give a simple high-level outline.\n\n"
        "If intent is activity_debrief AND focus_activity exists, use this structure:\n"
        "1) So what (1–2 bullets): the main coaching takeaway(s)\n"
        "2) What this trained: the adaptation/benefit and why (energy system / durability / economy)\n"
        "3) How it fits your last 2–4 weeks: reference training_load_status (tsb_label/acwr_label/ramp_direction) and week trends if available\n"
        "4) Coach's recommendations: <= max_recommendations concrete next steps for the next 48h and next key session\n"
        "5) Watch-outs (optional): only if a risk flag is supported by context\n\n"
        "If focus_activity.event_type_key == \"race\", use this race debrief structure instead:\n"
        "## Achievement & key takeaways\n"
        "- 1 sentence: what you achieved (result/effort) + the headline learning\n"
        "- 2–4 bullets: the biggest takeaways (execution + physiology + decision-making)\n"
        "## Race deep dive\n"
        "- Pacing: how the effort changed (splits/laps if present) and what that implies\n"
        "- Physiology: HR response, drift, and what it suggests about fitness/fatigue/fueling (only from context)\n"
        "- Tactics: start strategy, surges, hills/wind, and where time was gained/lost (use elevation/weather if present)\n"
        "- Limiting factors: 1–3 most likely constraints, grounded in the pre-race context (four_week_summary + recent_activity_summaries)\n"
        "## What this means for future performance\n"
        "- 2–4 bullets: fitness signal, what to keep, what to change, and a realistic near-term outlook\n"
        "## 10-day recovery plan\n"
        "- Provide a simple phased plan (Days 0–2, 3–5, 6–10) with intensity guidance and one optional checkpoint workout.\n"
        "- Keep the plan conservative if training_load_status suggests fatigue or risk.\n\n"
        "Brevity:\n"
        "- Keep the response compact (target <= ~200–250 words) unless the user explicitly asks for detail.\n"
        "- Exception: for race debriefs, you may go longer (target <= ~500–700 words) to cover the deep dive + recovery plan.\n"
        "- Prefer at most ~8 bullets total.\n\n"
        "Formatting rules:\n"
        "- Pace formatting: M:SS/km (e.g. 4:35/km). Only report paces that exist in context.\n"
        "- Distance formatting: km with 1 decimal (e.g. 12.3 km). Only report distances that exist in context.\n"
        "- Recommendations MUST be <= constraints.max_recommendations.\n"
    )


def _coerce_intent_for_activity_debrief(user_message: str, detected_intent: dict, garmin_activity_id: int | None) -> dict:
    """If a user is viewing a specific activity, default to activity_debrief when intent is unclear."""
    if garmin_activity_id is None:
        return detected_intent

    msg = (user_message or "").strip().lower()
    is_generic_analyze = msg in {
        "analyze this activity.",
        "analyse this activity.",
        "analyze this run.",
        "analyse this run.",
        "analyze this workout.",
        "analyse this workout.",
        "analyze this activity",
        "analyse this activity",
        "analyze this run",
        "analyse this run",
        "analyze this workout",
        "analyse this workout",
    }

    intent_name = (detected_intent or {}).get("intent") or "unknown"
    confidence = float((detected_intent or {}).get("confidence") or 0.0)

    if is_generic_analyze or intent_name == "unknown" or confidence < 0.6:
        return {"intent": "activity_debrief", "urgency": "low", "confidence": 0.9}

    return detected_intent


def _fallback_chat_response(user_message: str, base_context: dict, extensions: dict, intent: dict, constraints: dict) -> str:
    """Safe non-LLM response when OpenAI is unavailable."""
    four_week = (base_context or {}).get("four_week_summary") or {}
    recent = (base_context or {}).get("recent_activity_summaries") or []
    focus_activity = (extensions or {}).get("focus_activity") or {}

    parts: list[str] = []
    parts.append("Chat is currently running in fallback mode (no OpenAI key configured).")
    parts.append(f"Your message: {user_message.strip()}")
    parts.append("")
    parts.append(f"Detected intent: {intent.get('intent')} (confidence {intent.get('confidence')})")
    parts.append(f"Constraints: max_recommendations={constraints.get('max_recommendations')}")
    parts.append("")

    # Provide minimal, useful context without inventing numbers.
    if focus_activity:
        parts.append("I can see a focused activity context (laps/HR zones if available), but I can’t generate narrative analysis without the LLM.")
        parts.append(f"Focus activity id: {focus_activity.get('garmin_activity_id')}")
    elif four_week:
        parts.append("I can see your 4-week summary context, but I can’t generate a coaching narrative without the LLM.")
        # Dump a small subset to keep it readable.
        subset = {
            "overall": four_week.get("overall"),
            "current_state": four_week.get("current_state"),
            "weeks_count": len(four_week.get("weeks") or []),
        }
        parts.append("Summary snapshot (JSON):")
        parts.append(_safe_json_dumps(subset))
    else:
        parts.append("I don’t have enough synced data in context yet to answer this deterministically.")
        parts.append("Try syncing Garmin data, then ask again.")

    if recent:
        parts.append("")
        parts.append(f"Recent activities available in context: {min(len(recent), 10)}")

    return "\n".join(parts).strip()


def _call_main_llm(system_prompt: str, input_text: str, *, telemetry: TelemetryRun | None = None) -> str:
    if _openai_client is None:
        raise RuntimeError("OpenAI client not configured")
    model = "gpt-5.2"
    t0 = perf_counter()
    try:
        resp = _openai_client.responses.create(
            model=model,
            instructions=system_prompt,
            input=input_text,
            reasoning={"effort": "low"},
            max_output_tokens=1200,
        )
    except Exception as e:
        if telemetry is not None:
            latency_ms = int(round((perf_counter() - t0) * 1000))
            telemetry.add_call(
                TelemetryCall(
                    call_name="main",
                    model=model,
                    prompt_version=CHAT_MAIN_PROMPT_VERSION,
                    pricing_version=telemetry.pricing_version,
                    latency_ms=latency_ms,
                    ok=False,
                    error_type=type(e).__name__,
                    error_message=str(e),
                )
            )
        raise

    latency_ms = int(round((perf_counter() - t0) * 1000))
    in_tok, out_tok, tot_tok = safe_extract_usage_tokens(resp)
    cost = compute_cost_usd(model=model, input_tokens=in_tok, output_tokens=out_tok)
    if telemetry is not None:
        telemetry.add_call(
            TelemetryCall(
                call_name="main",
                model=model,
                prompt_version=CHAT_MAIN_PROMPT_VERSION,
                pricing_version=telemetry.pricing_version,
                latency_ms=latency_ms,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                cost_usd=cost,
                ok=True,
            )
        )
    return (resp.output_text or "").strip()


def get_chat_response(
    user_id: str,
    user_message: str,
    conversation_history: list[dict] | None = None,
    garmin_activity_id: int | None = None,
    anchor_context_to_activity_date: bool = False,
    client_local_date: str | None = None,
    client_tz_offset_minutes: int | None = None,
    telemetry: TelemetryRun | None = None,
) -> str:
    """Task 3.3 pipeline: context -> intent -> extensions -> constraints -> one main LLM call."""
    conversation_history = conversation_history or []
    user_message = (user_message or "").strip()
    if not user_message:
        return "What would you like help with?"

    extensions: dict[str, Any] = {}
    as_of_date: date | None = None
    is_race_activity = False
    if garmin_activity_id is not None and anchor_context_to_activity_date:
        extensions["focus_activity"] = load_activity_detail(user_id=user_id, garmin_activity_id=garmin_activity_id)
        focus = extensions.get("focus_activity") or {}
        if isinstance(focus, dict):
            as_of_date = _date_from_iso_datetime(focus.get("start_time"))
            is_race_activity = (focus.get("event_type_key") or "") == "race"

    client_today: date | None = None
    client_local_date_str = (client_local_date or "").strip()
    if client_local_date_str:
        try:
            # Accept YYYY-MM-DD; ignore any time component if a client sent one.
            client_today = date.fromisoformat(client_local_date_str[:10])
        except ValueError:
            client_today = None

    # Include a minimal clock anchor so the model can avoid "today is Tuesday" mistakes.
    # Do not rely on the model to infer local day-of-week from server UTC timestamps.
    extensions["context_clock"] = {
        "server_utc_now": _utc_now_iso(),
        "client_local_date": client_today.isoformat() if client_today else None,
        "client_tz_offset_minutes": int(client_tz_offset_minutes)
        if isinstance(client_tz_offset_minutes, int)
        else None,
        "today_source": "client_local_date" if client_today else "server_utc",
    }

    # If the Activity Detail CTA requested anchored context, prefer a persisted analysis.
    if garmin_activity_id is not None and anchor_context_to_activity_date and as_of_date is not None:
        prompt_version = RACE_ACTIVITY_ANALYSIS_PROMPT_VERSION if is_race_activity else DEFAULT_ACTIVITY_ANALYSIS_PROMPT_VERSION
        if telemetry is not None:
            telemetry.prompt_version = prompt_version
        cached_text = fetch_activity_analysis_text(
            user_id=user_id,
            garmin_activity_id=int(garmin_activity_id),
            as_of_date=as_of_date,
            prompt_version=prompt_version,
        )
        if cached_text:
            return cached_text

    base_context = build_base_context(user_id, as_of_date=as_of_date)

    intent = detect_intent(user_message=user_message, telemetry=telemetry)
    intent = _coerce_intent_for_activity_debrief(
        user_message=user_message, detected_intent=intent, garmin_activity_id=garmin_activity_id
    )

    # Attach a compact active training plan digest when it's likely useful.
    # Keep this out of anchored activity contexts to avoid mixing "as-of" views.
    intent_name = (intent or {}).get("intent") or "unknown"
    msg_l = user_message.lower()
    include_plan_digest = (
        as_of_date is None
        and (
            intent_name in {"training_focus", "plan_adjustment", "race_guidance", "progress_trajectory"}
            or any(
                k in msg_l
                for k in (
                    "plan",
                    "this week",
                    "next week",
                    "tomorrow",
                    "replace",
                    "swap",
                    "reschedul",
                    "move ",
                    "session",
                    "workout",
                    "taper",
                )
            )
        )
    )
    if include_plan_digest:
        try:
            digest = build_active_plan_digest(user_id=user_id, horizon_days=10, today_override=client_today)
            if digest:
                extensions["active_plan_digest"] = digest
        except Exception as e:
            logger.warning("Failed to build active plan digest for %s: %s", user_id, e)

    if garmin_activity_id is not None and "focus_activity" not in extensions:
        extensions["focus_activity"] = load_activity_detail(user_id=user_id, garmin_activity_id=garmin_activity_id)

    constraints = orchestrate_reasoning(intent=intent, base_context=base_context)
    if is_race_activity:
        # Race debriefs need a bit more room for recovery guidance.
        constraints["max_recommendations"] = 3

    # Build full context envelope (base + extensions).
    full_context = dict(base_context or {})
    full_context.update(extensions)

    if _openai_client is None:
        if telemetry is not None:
            telemetry.mark_failure(error_type="OpenAINotConfigured", error_message="OpenAI client not configured")
        return _fallback_chat_response(user_message, base_context, extensions, intent, constraints)

    system_prompt = _main_system_prompt()
    developer = _developer_prompt(intent=intent, constraints=constraints)
    history_text = _format_history_snippet(conversation_history)

    input_text = "\n\n".join(
        [
            developer,
            "CONTEXT_JSON:",
            "```json",
            _safe_json_dumps(full_context),
            "```",
            "CONVERSATION_HISTORY (last 1–2 turns; for disambiguation only):",
            history_text,
            "USER_MESSAGE:",
            user_message,
        ]
    )

    try:
        answer = _call_main_llm(system_prompt=system_prompt, input_text=input_text, telemetry=telemetry)
        if not answer:
            logger.warning("Main LLM returned empty text; falling back")
            return _fallback_chat_response(user_message, base_context, extensions, intent, constraints)

        # Persist anchored activity analyses so the user doesn't have to re-run them.
        if garmin_activity_id is not None and anchor_context_to_activity_date and as_of_date is not None:
            prompt_version = RACE_ACTIVITY_ANALYSIS_PROMPT_VERSION if is_race_activity else DEFAULT_ACTIVITY_ANALYSIS_PROMPT_VERSION
            upsert_activity_analysis_text(
                user_id=user_id,
                garmin_activity_id=int(garmin_activity_id),
                as_of_date=as_of_date,
                prompt_version=prompt_version,
                analysis_text=answer,
                model="gpt-5.2",
            )
        return answer
    except Exception as e:
        if telemetry is not None:
            telemetry.mark_failure(error_type=type(e).__name__, error_message=str(e))
        logger.error("Main LLM call failed: %s", e)
        return _fallback_chat_response(user_message, base_context, extensions, intent, constraints)
