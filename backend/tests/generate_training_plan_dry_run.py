import json
import os
import sys
from datetime import date, timedelta

from dotenv import load_dotenv

load_dotenv()

# Ensure `import app.*` resolves when running as a script.
_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from app.services.training_plan_generator_service import generate_and_persist_training_plan


def _next_monday(d: date) -> date:
    # Python: Monday=0..Sunday=6
    delta = (7 - d.weekday()) % 7
    if delta == 0:
        return d
    return d + timedelta(days=delta)


def main() -> None:
    today = date.today()
    plan_start = _next_monday(today)
    # 4-week plan (minimum supported by the plan schema): race on Sunday of week 4.
    race_date = plan_start + timedelta(days=7 * 4 - 1)

    athlete_profile = {
        "user_id": "dry_run_user",
        "updated_at": None,
        "age": 35,
        "weight_kg": 70.0,
        "height_cm": 178,
        "recent_races": [],
        "objective": {
            "race_name": "Berlin Marathon",
            "date": race_date.isoformat(),
            "plan_start_date": plan_start.isoformat(),
            "distance": "Marathon",
            "time": "3:15:00",
            "total_ascent": 250,
        },
        "constraints": {
            "sessions_per_week": 5,
            "days_available": ["monday", "tuesday", "thursday", "saturday", "sunday"],
            "long_run_day": "sunday",
            "custom_text": None,
        },
    }

    # Minimal evidence payload: enough for intensity definition + plan rationale context.
    training_evidence = {
        "garmin_performance_metrics": {
            "current_vo2max": {"value": 52.0},
            "lactate_threshold": {"pace": "4:10", "hr_bpm": 172, "pace_seconds_per_km": 250.0},
        },
        "volume_metrics": {
            "weekly_volumes_last_6w": [],
            "max_distance_last_8w": 28.0,
            "max_duration_last_8w": 165.0,
        },
        "recovery_indicators": {
            "avg_sleep_past_week": {"start_date": None, "end_date": None, "avg_sleep_hours": 7.5},
            "avg_weekly_training_load_last_4w": {"weeks": [], "avg_weekly_load": None},
            "avg_weekly_stress_last_4w": {"weeks": [], "avg_weekly_stress": None},
        },
        "time_ranges": {},
    }

    evidence_payload_override = {
        "schema_version": "training_evidence_payload_v1",
        "user_id": "dry_run_user",
        "generated_at": None,
        "athlete_profile": athlete_profile,
        "training_evidence": training_evidence,
        "insufficient_data": {"any": False, "missing_athlete_profile": False, "missing_objective": False},
    }

    res = generate_and_persist_training_plan(
        "dry_run_user",
        evidence_payload_override=evidence_payload_override,
        persist=False,
    )

    out = res.get("training_plan_output") or {}
    macro = out.get("macro") or {}
    weeks = out.get("weeks") or []

    # Assertions: no DB writes, macro dates align, race name applied only at end.
    assert macro.get("start_date") == plan_start.isoformat()
    assert macro.get("end_date") == race_date.isoformat()

    race_label = "Berlin Marathon (42.2K)"
    race_weeks = [w for w in weeks if isinstance(w, dict) and w.get("is_race_week") is True]
    assert race_weeks, "Expected at least one race week"
    any_race_session = False
    for w in race_weeks:
        for s in (w.get("sessions") or []):
            if isinstance(s, dict) and (s.get("name") == race_label):
                any_race_session = True
                break
    assert any_race_session, "Expected race session name to be post-processed with race label"

    print(
        json.dumps(
            {
                "ok": True,
                "persist": False,
                "plan_id": res.get("plan_id"),
                "macro": {"start_date": macro.get("start_date"), "end_date": macro.get("end_date"), "total_weeks": macro.get("total_weeks")},
                "race_label": race_label,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

