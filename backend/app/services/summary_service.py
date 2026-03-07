"""4-week summary & trends service.

Computes weekly aggregates using rolling 7-day windows (not calendar weeks)
to avoid partial-week bias. Also computes week-over-week deltas, overall
summary, and current-state indicators from Supabase data.

Reference: memory-bank/trends-analysis.md
"""

import json
import logging
from datetime import date, timedelta

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.activity_type_service import running_activity_types
from app.services.user_preferences_service import get_user_preferences

logger = logging.getLogger(__name__)

EASY_LABELS = {"RECOVERY", "AEROBIC_BASE"}
HARD_LABELS = {"TEMPO", "VO2_MAX", "THRESHOLD", "ANAEROBIC"}


# ------------------------------------------------------------------ #
# Label mappers
# ------------------------------------------------------------------ #

def _tsb_label(tsb: float | None) -> str | None:
    if tsb is None:
        return None
    if tsb > 20:
        return "very_fresh"
    if tsb > 5:
        return "fresh"
    if tsb > -10:
        return "balanced"
    if tsb > -30:
        return "fatigued"
    return "very_fatigued"


def _acwr_label(acwr: float | None) -> str | None:
    if acwr is None:
        return None
    if acwr < 0.8:
        return "undertraining"
    if acwr <= 1.0:
        return "maintenance"
    if acwr <= 1.3:
        return "progressive_overload"
    if acwr <= 1.5:
        return "caution"
    return "danger"


def _ramp_direction(ramp: float | None) -> str | None:
    if ramp is None:
        return None
    if ramp > 0.5:
        return "building"
    if ramp < -0.5:
        return "declining"
    return "flat"


def _vo2max_trend(vo2_history: list[dict]) -> str:
    """Compare first vs last VO2 max value in the history window."""
    if len(vo2_history) < 2:
        return "stable"
    first = vo2_history[0].get("value")
    last = vo2_history[-1].get("value")
    if first is None or last is None:
        return "stable"
    diff = last - first
    if diff > 0.5:
        return "improving"
    if diff < -0.5:
        return "declining"
    return "stable"


def _hrv_status(hrv: dict | None) -> dict:
    """Determine HRV status relative to baseline."""
    if not hrv:
        return {"weekly_avg": None, "status": None}

    weekly_avg = hrv.get("weekly_avg")
    baseline = hrv.get("baseline") or {}
    balanced_low = baseline.get("balanced_low")
    balanced_upper = baseline.get("balanced_upper")

    if weekly_avg is None:
        return {"weekly_avg": None, "status": None}

    status = "within_baseline"
    if balanced_upper is not None and weekly_avg > balanced_upper:
        status = "above_baseline"
    elif balanced_low is not None and weekly_avg < balanced_low:
        status = "below_baseline"

    return {"weekly_avg": round(weekly_avg), "status": status}


def _safe_avg(values: list[float | int | None]) -> float | None:
    """Compute average of non-None values. Returns None if no valid values."""
    filtered = [v for v in values if v is not None]
    if not filtered:
        return None
    return sum(filtered) / len(filtered)


def _pace_seconds_per_km(total_distance_m: float, total_duration_s: float) -> float | None:
    """Compute pace in seconds per km from totals."""
    if total_distance_m <= 0 or total_duration_s <= 0:
        return None
    return total_duration_s / (total_distance_m / 1000)


def _format_pace(seconds_per_km: float | None) -> str | None:
    """Format seconds-per-km as 'M:SS'."""
    if seconds_per_km is None:
        return None
    minutes = int(seconds_per_km // 60)
    secs = int(round(seconds_per_km % 60))
    if secs == 60:
        minutes += 1
        secs = 0
    return f"{minutes}:{secs:02d}"


def _parse_json_field(value) -> list | dict | None:
    """Parse a JSONB column that might be a string or already parsed."""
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


def _rolling_windows(today: date, num_windows: int = 4) -> list[tuple[date, date]]:
    """Build rolling 7-day windows counting backwards from today.

    Returns a list of (start, end) tuples, oldest first.
    Window 0 (most recent): (today - 6, today)
    Window 1:               (today - 13, today - 7)
    ...
    Each window is exactly 7 days (start and end inclusive).
    """
    windows = []
    for i in range(num_windows):
        end = today - timedelta(days=7 * i)
        start = end - timedelta(days=6)
        windows.append((start, end))
    # Return oldest first
    windows.reverse()
    return windows


# ------------------------------------------------------------------ #
# Data queries
# ------------------------------------------------------------------ #

def _query_activities(
    sb,
    user_id: str,
    start_date: str,
    end_date: date,
    *,
    include_trail_running: bool,
) -> list[dict]:
    """Query running-family activities for the 28-day window."""
    try:
        end_exclusive = (end_date + timedelta(days=1)).isoformat()
        types = running_activity_types(include_trail_running=include_trail_running)
        result = (
            sb.table("activities")
            .select("*")
            .eq("user_id", user_id)
            .in_("activity_type", types)
            .gte("start_time", start_date)
            .lt("start_time", end_exclusive)
            .order("start_time", desc=False)
            .execute()
        )
        return result.data or []
    except Exception as e:
        logger.error("Failed to query activities: %s", e)
        return []


def _query_recovery_indicators(sb, user_id: str, start_date: str, end_date: date) -> list[dict]:
    """Query recovery indicators for the 28-day window."""
    try:
        result = (
            sb.table("recovery_indicators")
            .select("date, sleep_total, sleep_overall_score, avg_overnight_hrv, stress_avg_level")
            .eq("user_id", user_id)
            .gte("date", start_date)
            .lte("date", end_date.isoformat())
            .order("date", desc=False)
            .execute()
        )
        return result.data or []
    except Exception as e:
        logger.error("Failed to query recovery indicators: %s", e)
        return []


def _query_training_load_history(sb, user_id: str, start_date: str, end_date: date) -> list[dict]:
    """Query training load history for the 28-day window."""
    try:
        result = (
            sb.table("training_load_history")
            .select("date, tsb, acwr_uncoupled, monotony_7d, strain_7d, ramp_7d")
            .eq("user_id", user_id)
            .gte("date", start_date)
            .lte("date", end_date.isoformat())
            .order("date", desc=False)
            .execute()
        )
        return result.data or []
    except Exception as e:
        logger.error("Failed to query training load history: %s", e)
        return []


def _query_physiological_markers(sb, user_id: str) -> dict | None:
    """Query the latest physiological markers snapshot."""
    try:
        result = (
            sb.table("physiological_markers")
            .select("resting_heart_rate, vo2_max, hrv")
            .eq("user_id", user_id)
            .execute()
        )
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error("Failed to query physiological markers: %s", e)
        return None


def _query_vo2_max_history(sb, user_id: str, start_date: str, end_date: date) -> list[dict]:
    """Query running VO2 max history for the 28-day window."""
    try:
        result = (
            sb.table("vo2_max_history")
            .select("date, value")
            .eq("user_id", user_id)
            .eq("sport", "running")
            .gte("date", start_date)
            .lte("date", end_date.isoformat())
            .order("date", desc=False)
            .execute()
        )
        return result.data or []
    except Exception as e:
        logger.error("Failed to query VO2 max history: %s", e)
        return []


# ------------------------------------------------------------------ #
# Per-week computation
# ------------------------------------------------------------------ #

def _compute_easy_hard_ratio(activities: list[dict]) -> dict:
    """Aggregate HR zone time across all activities in a week."""
    total_easy_secs = 0
    total_hard_secs = 0

    for act in activities:
        hr_zones = _parse_json_field(act.get("hr_zones"))
        if not hr_zones or not isinstance(hr_zones, list):
            continue
        for zone in hr_zones:
            zone_num = zone.get("zone_number")
            secs = zone.get("secs_in_zone") or 0
            if zone_num is not None and zone_num <= 2:
                total_easy_secs += secs
            elif zone_num is not None and zone_num >= 3:
                total_hard_secs += secs

    total = total_easy_secs + total_hard_secs
    if total == 0:
        return {"easy_pct": None, "hard_pct": None}

    return {
        "easy_pct": round(total_easy_secs / total * 100),
        "hard_pct": round(total_hard_secs / total * 100),
    }


def _compute_week_aggregate(activities: list[dict], window_start: date, window_end: date) -> dict:
    """Compute all per-week metrics from a list of activities in a 7-day window."""
    if not activities:
        return {
            "week_start": window_start.isoformat(),
            "week_end": window_end.isoformat(),
            "total_runs": 0,
            "total_distance_km": 0.0,
            "total_duration_min": 0,
            "avg_pace": None,
            "avg_heart_rate": None,
            "total_elevation_gain": 0,
            "total_calories": 0,
            "total_training_load": 0,
            "longest_run_km": 0.0,
            "longest_run_pct": 0,
            "avg_easy_run_hr": None,
            "hard_session_count": 0,
            "easy_hard_ratio": {"easy_pct": None, "hard_pct": None},
            "avg_recovery_hr": None,
        }

    total_runs = len(activities)
    total_distance_m = sum(a.get("distance") or 0 for a in activities)
    total_duration_s = sum(a.get("duration") or 0 for a in activities)
    total_distance_km = round(total_distance_m / 1000, 1) if total_distance_m > 0 else 0.0
    total_duration_min = round(total_duration_s / 60) if total_duration_s > 0 else 0

    pace_sec = _pace_seconds_per_km(total_distance_m, total_duration_s)

    avg_hr = _safe_avg([a.get("average_hr") for a in activities])

    total_elevation = sum(a.get("elevation_gain") or 0 for a in activities)
    total_calories = sum(a.get("calories") or 0 for a in activities)
    total_load = sum(a.get("activity_training_load") or 0 for a in activities)

    longest_m = max((a.get("distance") or 0) for a in activities)
    longest_km = round(longest_m / 1000, 1)
    longest_pct = round(longest_km / total_distance_km * 100) if total_distance_km > 0 else 0

    easy_hrs = [
        a.get("average_hr") for a in activities
        if (a.get("training_effect_label") or "").upper() in EASY_LABELS
        and a.get("average_hr") is not None
    ]
    avg_easy_hr = round(_safe_avg(easy_hrs)) if easy_hrs else None

    hard_count = sum(
        1 for a in activities
        if (a.get("training_effect_label") or "").upper() in HARD_LABELS
    )

    recovery_hrs = [
        a.get("recovery_heart_rate") for a in activities
        if a.get("recovery_heart_rate") is not None
    ]
    avg_recovery = round(_safe_avg(recovery_hrs)) if recovery_hrs else None

    return {
        "week_start": window_start.isoformat(),
        "week_end": window_end.isoformat(),
        "total_runs": total_runs,
        "total_distance_km": total_distance_km,
        "total_duration_min": total_duration_min,
        "avg_pace": _format_pace(pace_sec),
        "avg_heart_rate": round(avg_hr) if avg_hr is not None else None,
        "total_elevation_gain": round(total_elevation),
        "total_calories": total_calories,
        "total_training_load": total_load,
        "longest_run_km": longest_km,
        "longest_run_pct": longest_pct,
        "avg_easy_run_hr": avg_easy_hr,
        "hard_session_count": hard_count,
        "easy_hard_ratio": _compute_easy_hard_ratio(activities),
        "avg_recovery_hr": avg_recovery,
    }


# ------------------------------------------------------------------ #
# Week-over-week deltas
# ------------------------------------------------------------------ #

def _compute_week_deltas(weeks: list[dict]) -> list[dict]:
    """Compute deltas between consecutive weeks (oldest to newest)."""
    deltas = []
    for i in range(1, len(weeks)):
        older = weeks[i - 1]
        newer = weeks[i]

        older_dist = older["total_distance_km"]
        newer_dist = newer["total_distance_km"]

        # Distance change %
        if older_dist and older_dist > 0:
            dist_pct = round((newer_dist - older_dist) / older_dist * 100, 1)
        else:
            dist_pct = None

        # Pace change (seconds per km)
        older_pace_sec = _pace_seconds_per_km(
            older_dist * 1000 if older_dist else 0,
            older["total_duration_min"] * 60 if older["total_duration_min"] else 0,
        )
        newer_pace_sec = _pace_seconds_per_km(
            newer_dist * 1000 if newer_dist else 0,
            newer["total_duration_min"] * 60 if newer["total_duration_min"] else 0,
        )
        if older_pace_sec and newer_pace_sec:
            pace_change = round(newer_pace_sec - older_pace_sec)
        else:
            pace_change = None

        # HR change
        older_hr = older["avg_heart_rate"]
        newer_hr = newer["avg_heart_rate"]
        if older_hr is not None and newer_hr is not None:
            hr_change = newer_hr - older_hr
        else:
            hr_change = None

        # Volume flag
        if dist_pct is None:
            volume_flag = None
        elif dist_pct < 0:
            volume_flag = "decrease"
        elif dist_pct <= 10:
            volume_flag = "safe"
        else:
            volume_flag = "aggressive"

        deltas.append({
            "from_week": older["week_start"],
            "to_week": newer["week_start"],
            "distance_change_pct": dist_pct,
            "pace_change_sec": pace_change,
            "hr_change_bpm": hr_change,
            "volume_flag": volume_flag,
        })

    return deltas


# ------------------------------------------------------------------ #
# Overall summary
# ------------------------------------------------------------------ #

def _compute_overall(weeks: list[dict]) -> dict:
    """Compute 4-week overall totals and averages."""
    total_runs = sum(w["total_runs"] for w in weeks)
    total_dist = round(sum(w["total_distance_km"] for w in weeks), 1)
    total_dur = sum(w["total_duration_min"] for w in weeks)
    total_elev = sum(w["total_elevation_gain"] for w in weeks)
    total_cal = sum(w["total_calories"] for w in weeks)
    total_load = sum(w["total_training_load"] for w in weeks)

    # Recompute pace from totals (more accurate than averaging weekly paces)
    pace_sec = _pace_seconds_per_km(total_dist * 1000, total_dur * 60) if total_dist > 0 else None

    hr_values = [w["avg_heart_rate"] for w in weeks if w["avg_heart_rate"] is not None]
    avg_hr = round(_safe_avg(hr_values)) if hr_values else None

    num_weeks = len(weeks) if weeks else 1

    return {
        "total_runs": total_runs,
        "total_distance_km": total_dist,
        "total_duration_min": total_dur,
        "avg_pace": _format_pace(pace_sec),
        "avg_heart_rate": avg_hr,
        "total_elevation_gain": total_elev,
        "total_calories": total_cal,
        "total_training_load": total_load,
        "runs_per_week_avg": round(total_runs / num_weeks, 1),
        "distance_per_week_avg_km": round(total_dist / num_weeks, 1),
    }


# ------------------------------------------------------------------ #
# Current state
# ------------------------------------------------------------------ #

def _compute_current_state(
    physio: dict | None,
    vo2_history: list[dict],
    load_history: list[dict],
    recovery_rows: list[dict],
    as_of: date,
) -> dict:
    """Compute current-state indicators from snapshot and time-series data."""

    # VO2max
    if vo2_history and isinstance(vo2_history[-1], dict) and vo2_history[-1].get("value") is not None:
        vo2_value = vo2_history[-1].get("value")
    else:
        vo2_value = physio.get("vo2_max") if physio else None
    vo2_trend = _vo2max_trend(vo2_history)

    # Resting HR
    resting_hr = physio.get("resting_heart_rate") if physio else None

    # HRV status
    hrv_raw = physio.get("hrv") if physio else None
    if isinstance(hrv_raw, str):
        try:
            hrv_raw = json.loads(hrv_raw)
        except (json.JSONDecodeError, TypeError):
            hrv_raw = None
    hrv = _hrv_status(hrv_raw)

    # Training load status — most recent row
    load_status: dict = {
        "tsb": None, "tsb_label": None,
        "acwr": None, "acwr_label": None,
        "monotony_7d": None, "strain_7d": None, "monotony_flag": None,
        "ramp_7d": None, "ramp_direction": None,
    }
    if load_history:
        latest = load_history[-1]
        tsb = latest.get("tsb")
        acwr = latest.get("acwr_uncoupled")
        monotony = latest.get("monotony_7d")
        strain = latest.get("strain_7d")
        ramp = latest.get("ramp_7d")

        load_status = {
            "tsb": round(tsb, 1) if tsb is not None else None,
            "tsb_label": _tsb_label(tsb),
            "acwr": round(acwr, 2) if acwr is not None else None,
            "acwr_label": _acwr_label(acwr),
            "monotony_7d": round(monotony, 1) if monotony is not None else None,
            "strain_7d": round(strain) if strain is not None else None,
            "monotony_flag": "high_monotony" if monotony is not None and monotony > 2.0 else None,
            "ramp_7d": round(ramp, 1) if ramp is not None else None,
            "ramp_direction": _ramp_direction(ramp),
        }

    # Recovery summary — last 7 days
    seven_days_ago = (as_of - timedelta(days=7)).isoformat()
    recent_recovery = [r for r in recovery_rows if r.get("date", "") >= seven_days_ago]

    if recent_recovery:
        avg_sleep = _safe_avg([r.get("sleep_total") for r in recent_recovery])
        avg_score = _safe_avg([r.get("sleep_overall_score") for r in recent_recovery])
        avg_hrv = _safe_avg([r.get("avg_overnight_hrv") for r in recent_recovery])
        avg_stress = _safe_avg([r.get("stress_avg_level") for r in recent_recovery])
        recovery_summary = {
            "avg_sleep_hours": round(avg_sleep, 1) if avg_sleep is not None else None,
            "avg_sleep_score": round(avg_score) if avg_score is not None else None,
            "avg_overnight_hrv": round(avg_hrv) if avg_hrv is not None else None,
            "avg_stress": round(avg_stress) if avg_stress is not None else None,
        }
    else:
        recovery_summary = {
            "avg_sleep_hours": None,
            "avg_sleep_score": None,
            "avg_overnight_hrv": None,
            "avg_stress": None,
        }

    return {
        "vo2max": {"value": vo2_value, "trend": vo2_trend},
        "resting_hr": resting_hr,
        "hrv_status": hrv,
        "training_load_status": load_status,
        "recovery_summary": recovery_summary,
    }


# ------------------------------------------------------------------ #
# Main entry point
# ------------------------------------------------------------------ #

def get_weekly_summary(user_id: str | None = None, end_date: date | None = None) -> dict:
    """Compute the full 4-week summary & trends response.

    Uses rolling 7-day windows (not calendar weeks) to avoid partial-week
    bias. Each window is exactly 7 days regardless of what day it is.

    Returns a dict with keys: weeks, week_deltas, overall, current_state.
    """
    user_id = user_id or settings.DEFAULT_USER_ID
    sb = get_supabase()

    as_of = end_date or date.today()
    windows = _rolling_windows(as_of, num_windows=4)
    start_date = windows[0][0].isoformat()  # oldest window start

    prefs = get_user_preferences(user_id)

    # --- Query all data ---
    activities = _query_activities(
        sb,
        user_id,
        start_date,
        as_of,
        include_trail_running=prefs.include_trail_running,
    )
    recovery_rows = _query_recovery_indicators(sb, user_id, start_date, as_of)
    load_history = _query_training_load_history(sb, user_id, start_date, as_of)
    physio = _query_physiological_markers(sb, user_id)
    vo2_history = _query_vo2_max_history(sb, user_id, start_date, as_of)

    # --- Assign activities to rolling 7-day windows ---
    window_buckets: list[list[dict]] = [[] for _ in windows]
    for act in activities:
        start_time = act.get("start_time", "")
        if not start_time or len(start_time) < 10:
            continue
        act_date = date.fromisoformat(start_time[:10])
        for idx, (w_start, w_end) in enumerate(windows):
            if w_start <= act_date <= w_end:
                window_buckets[idx].append(act)
                break

    # --- Compute per-window aggregates (oldest first) ---
    weeks = [
        _compute_week_aggregate(window_buckets[i], windows[i][0], windows[i][1])
        for i in range(len(windows))
    ]

    # --- Compute deltas, overall, current state ---
    week_deltas = _compute_week_deltas(weeks)
    overall = _compute_overall(weeks)
    current_state = _compute_current_state(physio, vo2_history, load_history, recovery_rows, as_of)

    # --- Subjective effort aggregates (deterministic, compact) ---
    total_runs = len(activities or [])
    rpe_vals: list[int] = []
    feel_vals: list[int] = []
    feel_counts = {"very_weak": 0, "weak": 0, "normal": 0, "strong": 0, "very_strong": 0}
    feel_label = {1: "very_weak", 2: "weak", 3: "normal", 4: "strong", 5: "very_strong"}

    for a in activities or []:
        rpe = a.get("perceived_effort")
        if isinstance(rpe, int) and 1 <= rpe <= 10:
            rpe_vals.append(rpe)
        feel = a.get("feel")
        if isinstance(feel, int) and 1 <= feel <= 5:
            feel_vals.append(feel)
            k = feel_label.get(feel)
            if k:
                feel_counts[k] += 1

    subjective_effort_summary = {
        "runs_total": total_runs,
        "rpe_logged_count": len(rpe_vals),
        "rpe_logged_pct": round(len(rpe_vals) / total_runs * 100) if total_runs > 0 else None,
        "rpe_avg": round(sum(rpe_vals) / len(rpe_vals), 1) if rpe_vals else None,
        "rpe_high_count": sum(1 for v in rpe_vals if v >= 8) if rpe_vals else 0,
        "feel_logged_count": len(feel_vals),
        "feel_logged_pct": round(len(feel_vals) / total_runs * 100) if total_runs > 0 else None,
        "feel_avg": round(sum(feel_vals) / len(feel_vals), 2) if feel_vals else None,
        "feel_distribution": feel_counts,
    }

    return {
        "weeks": weeks,
        "week_deltas": week_deltas,
        "overall": overall,
        "current_state": current_state,
        "subjective_effort_summary": subjective_effort_summary,
    }
