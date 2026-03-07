"""Race time prediction service.

Computes race-time predictions from:
- Athlete-entered race results (athlete_profiles.recent_races) when available
- Recent activity performance as fallback (activities)
- Garmin lactate threshold speed (user_profiles.lactate_threshold_speed)

Stores results on the `user_profiles` row (JSONB) using an upsert.
"""

from __future__ import annotations

import json
import logging
import math
import re
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.activity_type_service import running_activity_types
from app.services.user_preferences_service import get_user_preferences

logger = logging.getLogger(__name__)


HARD_LABELS = {"TEMPO", "VO2_MAX", "THRESHOLD", "ANAEROBIC"}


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


def _seconds_to_hms(total_seconds: float | int | None) -> str | None:
    if total_seconds is None:
        return None
    try:
        s = int(round(float(total_seconds)))
    except (TypeError, ValueError):
        return None
    if s < 0:
        return None
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h > 0 else f"{m}:{sec:02d}"


def _time_to_seconds(value: Any) -> float | None:
    """Parse common time formats into seconds.

    Supported:
    - "MM:SS"
    - "H:MM:SS"
    - "SS" (numeric string)
    - numeric seconds
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    if not isinstance(value, str):
        return None

    s = value.strip()
    if not s:
        return None

    # Try colon formats
    if ":" in s:
        parts = [p.strip() for p in s.split(":") if p.strip() != ""]
        if len(parts) == 2:  # MM:SS
            try:
                mm = int(parts[0])
                ss = float(parts[1])
                if mm < 0 or ss < 0:
                    return None
                return mm * 60 + ss
            except (TypeError, ValueError):
                return None
        if len(parts) == 3:  # H:MM:SS
            try:
                hh = int(parts[0])
                mm = int(parts[1])
                ss = float(parts[2])
                if hh < 0 or mm < 0 or ss < 0:
                    return None
                return hh * 3600 + mm * 60 + ss
            except (TypeError, ValueError):
                return None
        return None

    # Numeric string seconds
    try:
        val = float(s)
        return val if val >= 0 else None
    except ValueError:
        return None


def _distance_to_km(value: Any) -> float | None:
    """Parse common distance representations into kilometers."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        km = float(value)
        return km if km > 0 else None
    if not isinstance(value, str):
        return None

    s = value.strip().lower()
    if not s:
        return None

    # Common labels
    if s in {"5k", "5km", "5 k", "5 km"}:
        return 5.0
    if s in {"10k", "10km", "10 k", "10 km"}:
        return 10.0
    if "half" in s and "mar" in s:
        return 21.0975
    if "marathon" in s and "half" not in s:
        return 42.195

    # Try number + unit like "21.1 km" / "13.1 mi"
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(km|k|mi|miles?)?\s*$", s)
    if not m:
        return None

    try:
        num = float(m.group(1))
    except ValueError:
        return None
    unit = (m.group(2) or "km").strip()

    if num <= 0:
        return None
    if unit in {"km", "k"}:
        return num
    if unit in {"mi", "mile", "miles"}:
        return num * 1.609344
    return None


def riegel_prediction(t1_seconds: float, d1_km: float, d2_km: float, exponent: float = 1.06) -> float:
    return t1_seconds * (d2_km / d1_km) ** exponent


def lt_prediction(d2_km: float, lt_pace_min_per_km: float, k: float) -> float:
    lt_velocity = 1 / (lt_pace_min_per_km * 60)
    race_velocity = k * lt_velocity
    return d2_km / race_velocity


def log_blended_prediction(t_riegel: float, t_lt: float) -> float:
    return math.exp((math.log(t_riegel) + math.log(t_lt)) / 2)


def _k_for_distance_km(d_km: float) -> float:
    # Conservative defaults aligned with common coaching heuristics.
    if d_km <= 5.5:
        return 1.06
    if d_km <= 11.0:
        return 1.03
    if d_km <= 22.0:
        return 0.97
    return 0.91


def _pace_seconds_per_km(*, distance_m: float, duration_s: float) -> float | None:
    if distance_m <= 0 or duration_s <= 0:
        return None
    km = distance_m / 1000.0
    if km <= 0:
        return None
    return duration_s / km


def _extract_best_known_performance_from_recent_races(recent_races: list[dict]) -> dict | None:
    """Return {t1_seconds, d1_km, source} or None."""
    candidates: list[dict] = []
    for item in recent_races:
        if not isinstance(item, dict):
            continue
        d_km = _distance_to_km(item.get("distance"))
        t_sec = _time_to_seconds(item.get("time"))
        if d_km is None or t_sec is None:
            continue
        if d_km < 3.0 or d_km > 60.0:
            continue
        candidates.append(
            {
                "d1_km": d_km,
                "t1_seconds": t_sec,
                "date": item.get("date"),
                "pace_sec_per_km": (t_sec / d_km) if d_km > 0 else None,
            }
        )
    if not candidates:
        return None

    # Prefer the most recent dated race; otherwise prefer fastest pace.
    dated = [c for c in candidates if isinstance(c.get("date"), str) and (c.get("date") or "").strip()]
    if dated:
        dated.sort(key=lambda x: str(x.get("date")), reverse=True)
        best = dated[0]
    else:
        candidates.sort(key=lambda x: (x.get("pace_sec_per_km") or 1e18))
        best = candidates[0]

    return {
        "t1_seconds": float(best["t1_seconds"]),
        "d1_km": float(best["d1_km"]),
        "source": "athlete_recent_race",
        "source_date": best.get("date"),
    }


def _extract_base_performance_from_objective(objective: dict | None) -> dict | None:
    """Fallback base performance derived from the athlete objective (distance + target time).

    Only used when both:
    - no recent races / suitable activities base performance, and
    - no lactate-threshold pace signal.
    """
    if not objective or not isinstance(objective, dict):
        return None
    d_km = _distance_to_km(objective.get("distance"))
    t_sec = _time_to_seconds(objective.get("time"))
    if d_km is None or t_sec is None:
        return None
    if d_km < 3.0 or d_km > 60.0:
        return None
    return {
        "t1_seconds": float(t_sec),
        "d1_km": float(d_km),
        "source": "objective_target_time",
        "source_date": objective.get("date"),
    }


def _default_base_performance_from_objective_distance(objective: dict | None) -> dict | None:
    """Last-resort fallback when we have no fitness signal at all.

    Uses the objective distance and a conservative default pace so the UI can show
    a deterministic prediction time for the selected objective distance.
    """
    if not objective or not isinstance(objective, dict):
        return None
    d_km = _distance_to_km(objective.get("distance"))
    if d_km is None:
        return None

    default_pace_sec_per_km = 360.0  # 6:00/km baseline
    t_sec = float(d_km) * default_pace_sec_per_km
    return {
        "t1_seconds": t_sec,
        "d1_km": float(d_km),
        "source": "default_baseline",
        "source_date": None,
        "pace_sec_per_km": default_pace_sec_per_km,
    }


def _extract_best_known_performance_from_activities(activities: list[dict]) -> dict | None:
    """Return {t1_seconds, d1_km, source} or None.

    Uses simple heuristics to prefer race-like efforts:
    - running activities with distance 3–25 km
    - prefer hard labels and names containing "race"
    - choose the fastest adjusted pace
    """
    best: dict | None = None
    best_score: float | None = None

    for act in activities:
        if not isinstance(act, dict):
            continue
        dist_m = act.get("distance")
        dur = act.get("moving_duration") or act.get("duration")
        try:
            dist_m_f = float(dist_m) if dist_m is not None else 0.0
            dur_f = float(dur) if dur is not None else 0.0
        except (TypeError, ValueError):
            continue

        if dist_m_f <= 0 or dur_f <= 0:
            continue
        d_km = dist_m_f / 1000.0
        if d_km < 3.0 or d_km > 25.0:
            continue

        pace = _pace_seconds_per_km(distance_m=dist_m_f, duration_s=dur_f)
        if pace is None:
            continue

        label = (act.get("training_effect_label") or "").upper()
        name = (act.get("activity_name") or "")
        name_l = name.lower() if isinstance(name, str) else ""

        bonus = 0.0
        if label in HARD_LABELS:
            bonus += 0.03
        if "race" in name_l:
            bonus += 0.05
        if re.search(r"\b(5k|10k|half|marathon)\b", name_l):
            bonus += 0.03

        score = pace * (1.0 - bonus)
        if best_score is None or score < best_score:
            best_score = score
            best = {
                "t1_seconds": dur_f,
                "d1_km": d_km,
                "source": "activities_best_effort",
                "source_date": act.get("start_time"),
                "activity_name": act.get("activity_name"),
                "training_effect_label": act.get("training_effect_label"),
            }

    return best


def _lt_pace_min_per_km_from_user_profiles(user_profiles_row: dict | None) -> float | None:
    speed_mps = None if not user_profiles_row else user_profiles_row.get("lactate_threshold_speed")
    if speed_mps is None:
        return None
    try:
        mps = float(speed_mps)
    except (TypeError, ValueError):
        return None
    if mps <= 0:
        return None
    pace_sec_per_km = 1000.0 / mps
    return pace_sec_per_km / 60.0


def compute_race_time_predictions(*, user_id: str) -> dict:
    """Compute predictions from DB data. Does not write to DB."""
    user_id = user_id or settings.DEFAULT_USER_ID
    sb = get_supabase()
    prefs = get_user_preferences(user_id)

    athlete_profile_row: dict | None = None
    user_profiles_row: dict | None = None
    activities: list[dict] = []

    try:
        resp = (
            sb.table("athlete_profiles")
            .select("recent_races, objective")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        athlete_profile_row = resp.data[0] if resp.data else None
    except Exception as e:
        logger.warning("Failed to read athlete_profiles for %s: %s", user_id, e)

    try:
        resp = (
            sb.table("user_profiles")
            .select("user_id, run_id, lactate_threshold_speed, lactate_threshold_heart_rate")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        user_profiles_row = resp.data[0] if resp.data else None
    except Exception as e:
        logger.error("Failed to read user_profiles for %s: %s", user_id, e)
        user_profiles_row = None

    try:
        types = running_activity_types(include_trail_running=prefs.include_trail_running)
        resp = (
            sb.table("activities")
            .select("start_time, activity_name, training_effect_label, distance, duration, moving_duration")
            .eq("user_id", user_id)
            .in_("activity_type", types)
            .order("start_time", desc=True)
            .limit(400)
            .execute()
        )
        activities = resp.data or []
    except Exception as e:
        logger.warning("Failed to read activities for %s: %s", user_id, e)
        activities = []

    recent_races_raw = _parse_json((athlete_profile_row or {}).get("recent_races"))
    recent_races = recent_races_raw if isinstance(recent_races_raw, list) else []

    objective_raw = _parse_json((athlete_profile_row or {}).get("objective"))
    objective = objective_raw if isinstance(objective_raw, dict) else None

    base = _extract_best_known_performance_from_recent_races(recent_races) or _extract_best_known_performance_from_activities(activities)

    lt_pace_min_per_km = _lt_pace_min_per_km_from_user_profiles(user_profiles_row)
    if base is None and lt_pace_min_per_km is None:
        base = _extract_base_performance_from_objective(objective) or _default_base_performance_from_objective_distance(objective)

    # We consider predictions "insufficient" unless we have an actual fitness signal
    # (recent races, suitable activities, or LT speed). Objective/default fallbacks are not signals.
    has_fitness_signal = bool(lt_pace_min_per_km is not None or (base and base.get("source") in {"athlete_recent_race", "activities_best_effort"}))

    targets = {
        "5k": 5.0,
        "10k": 10.0,
        "half_marathon": 21.0975,
        "marathon": 42.195,
    }

    predictions: dict[str, dict] = {}
    for label, d2_km in targets.items():
        t_riegel = None
        if base:
            try:
                t_riegel = float(riegel_prediction(float(base["t1_seconds"]), float(base["d1_km"]), d2_km, 1.06))
            except Exception:
                t_riegel = None

        t_lt = None
        if lt_pace_min_per_km is not None:
            try:
                t_lt = float(lt_prediction(d2_km, lt_pace_min_per_km, _k_for_distance_km(d2_km)))
            except Exception:
                t_lt = None

        t_linear = None
        t_log = None
        method = None
        if t_riegel is not None and t_lt is not None:
            t_linear = 0.5 * t_lt + 0.5 * t_riegel
            t_log = float(log_blended_prediction(t_riegel, t_lt))
            method = "blended"
        elif t_lt is not None:
            t_linear = t_lt
            t_log = t_lt
            method = "lt_only"
        elif t_riegel is not None:
            t_linear = t_riegel
            t_log = t_riegel
            method = "riegel_only"

        predictions[label] = {
            "distance_km": d2_km,
            "method": method,
            "riegel_seconds": round(t_riegel, 1) if t_riegel is not None else None,
            "lt_seconds": round(t_lt, 1) if t_lt is not None else None,
            "blended_linear_seconds": round(t_linear, 1) if t_linear is not None else None,
            "blended_log_seconds": round(t_log, 1) if t_log is not None else None,
            "predicted_time": _seconds_to_hms(t_log if t_log is not None else t_linear),
        }

    return {
        "user_id": user_id,
        "generated_at": _utc_now_iso(),
        "inputs": {
            "base_performance": base,
            "lactate_threshold": {
                "speed_mps": None if not user_profiles_row else user_profiles_row.get("lactate_threshold_speed"),
                "pace_min_per_km": round(lt_pace_min_per_km, 3) if lt_pace_min_per_km is not None else None,
                "heart_rate_bpm": None if not user_profiles_row else user_profiles_row.get("lactate_threshold_heart_rate"),
            },
        },
        "predictions": predictions,
        "insufficient_data": (not has_fitness_signal),
    }


def upsert_race_time_predictions(*, user_id: str) -> dict:
    """Compute + store predictions on the existing user_profiles row.

    If a `user_profiles` row does not exist yet (e.g. plan generated before first sync),
    we create a minimal row so predictions can still be stored.
    """
    user_id = user_id or settings.DEFAULT_USER_ID
    sb = get_supabase()

    try:
        existing = (
            sb.table("user_profiles")
            .select("user_id, run_id")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        row = existing.data[0] if existing.data else None
    except Exception as e:
        logger.error("Failed to fetch user_profiles row for %s: %s", user_id, e)
        raise

    if not row:
        try:
            sb.table("user_profiles").upsert({"user_id": user_id}, on_conflict="user_id").execute()
            row = {"user_id": user_id, "run_id": None}
            logger.info("Created minimal user_profiles row for %s (no sync yet).", user_id)
        except Exception as e:
            logger.error("Failed to create minimal user_profiles row for %s: %s", user_id, e)
            raise ValueError("No user_profiles row found. Run a Garmin sync first.") from e

    computed = compute_race_time_predictions(user_id=user_id)

    payload = {
        "user_id": user_id,
        "run_id": row.get("run_id"),
        # Store as JSONB (dict) so Supabase UI shows a real object, not a string.
        # Readers are already null-safe and handle dict/str.
        "race_time_predictions": computed,
        "race_time_predictions_updated_at": _utc_now_iso(),
    }

    try:
        sb.table("user_profiles").upsert(payload, on_conflict="user_id").execute()
    except Exception as e:
        msg = str(e)
        logger.error("Failed to upsert race_time_predictions for %s: %s", user_id, msg)
        if "race_time_predictions" in msg and ("does not exist" in msg or "column" in msg):
            raise ValueError(
                "Supabase schema missing required columns. Add JSONB column "
                "`user_profiles.race_time_predictions` and timestamptz column "
                "`user_profiles.race_time_predictions_updated_at`, then retry."
            ) from e
        raise

    return computed

