import json

from dotenv import load_dotenv

load_dotenv()

from datetime import datetime, timedelta, timezone

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.training_plan_generator_service import generate_and_persist_training_plan


def _count_training_plans(sb, user_id: str) -> int:
    try:
        resp = sb.table("training_plans").select("id", count="exact").eq("user_id", user_id).execute()
        return int(resp.count or 0)
    except Exception:
        return -1


def _get_current_plan_id(sb, user_id: str) -> str | None:
    try:
        resp = sb.table("training_plan_state").select("current_plan_id").eq("user_id", user_id).execute()
        return (resp.data[0] or {}).get("current_plan_id") if resp.data else None
    except Exception:
        return None


def _has_athlete_profile(sb, user_id: str) -> bool:
    try:
        resp = sb.table("athlete_profiles").select("user_id").eq("user_id", user_id).execute()
        return bool(resp.data)
    except Exception:
        return False


def _seed_athlete_profile(sb, user_id: str) -> None:
    """Seed a minimal athlete profile for manual testing only."""
    race_date = (datetime.now(timezone.utc).date() + timedelta(days=84)).isoformat()
    sb.table("athlete_profiles").upsert(
        {
            "user_id": user_id,
            "age": None,
            "weight_kg": None,
            "height_cm": None,
            "recent_races": [],
            "objective": {"date": race_date, "distance": "Half Marathon", "time": None, "total_ascent": None},
            "constraints": {
                "sessions_per_week": 4,
                "days_available": ["tuesday", "thursday", "saturday", "sunday"],
                "long_run_day": "sunday",
            },
        },
        on_conflict="user_id",
    ).execute()


sb = get_supabase()
user_id = settings.DEFAULT_USER_ID

before = _count_training_plans(sb, user_id)
print(json.dumps({"before_count": before, "current_plan_id": _get_current_plan_id(sb, user_id)}, indent=2))

if not _has_athlete_profile(sb, user_id):
    _seed_athlete_profile(sb, user_id)
    print(json.dumps({"seeded_athlete_profile": True}, indent=2))

res1 = generate_and_persist_training_plan(user_id)
mid = _count_training_plans(sb, user_id)
print(json.dumps({"after_first": {"plan_id": res1["plan_id"], "count": mid}}, indent=2))

res2 = generate_and_persist_training_plan(user_id)
after = _count_training_plans(sb, user_id)
current = _get_current_plan_id(sb, user_id)
print(json.dumps({"after_second": {"plan_id": res2["plan_id"], "count": after, "current_plan_id": current}}, indent=2))

