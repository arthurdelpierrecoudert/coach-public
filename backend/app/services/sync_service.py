import logging
from datetime import date, timedelta
from pathlib import Path

from supabase import Client

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.garmin.client import GarminConnectClient
from app.services.garmin.extractor import GarminDataExtractor
from app.services.garmin.models import ExtractionConfig
from app.services.supabase_loader import load_to_supabase

logger = logging.getLogger(__name__)

OVERLAP_BUFFER_DAYS = 2


def get_sync_state(sb: Client, user_id: str) -> dict | None:
    """Fetch the last sync dates for a user. Returns None if never synced."""
    try:
        result = sb.table("sync_state").select("*").eq("user_id", user_id).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error("Failed to fetch sync state: %s", e)
        return None


def compute_incremental_ranges(
    sync_state: dict | None,
    full_activities_days: int,
    full_metrics_days: int,
    full_long_term_days: int,
) -> dict:
    """Compute narrowed date ranges based on last sync. Returns range dict."""
    today = date.today()

    if sync_state is None:
        return {
            "activities_range": full_activities_days,
            "metrics_range": full_metrics_days,
            "long_term_range": full_long_term_days,
            "is_incremental": False,
        }

    # Subsequent run: narrow to (last_sync - buffer) .. today
    last_act = date.fromisoformat(sync_state["last_activities_sync"])
    days_since_act = (today - last_act).days + OVERLAP_BUFFER_DAYS

    last_met = date.fromisoformat(sync_state["last_metrics_sync"])
    days_since_met = (today - last_met).days + OVERLAP_BUFFER_DAYS

    # Long-term: use last_long_term_sync if available, else full range
    long_term_range = full_long_term_days
    last_lt = sync_state.get("last_long_term_sync")
    if last_lt:
        last_lt_date = date.fromisoformat(last_lt)
        long_term_range = (today - last_lt_date).days + OVERLAP_BUFFER_DAYS

    return {
        "activities_range": days_since_act,
        "metrics_range": days_since_met,
        "long_term_range": long_term_range,
        "is_incremental": True,
    }


def update_sync_state(sb: Client, user_id: str) -> None:
    """Update the sync watermark to today after a successful extraction."""
    today_iso = date.today().isoformat()
    try:
        sb.table("sync_state").upsert({
            "user_id": user_id,
            "last_activities_sync": today_iso,
            "last_metrics_sync": today_iso,
            "last_long_term_sync": today_iso,
        }, on_conflict="user_id").execute()
        logger.info("Updated sync state for %s to %s", user_id, today_iso)
    except Exception as e:
        logger.error("Failed to update sync state: %s", e)
        raise


def run_sync(
    user_id: str,
    garmin_email: str,
    garmin_password: str,
    force_full: bool = False,
) -> dict:
    """Orchestrate a full Garmin sync: extract → load → update watermark."""
    # 1. Get Supabase client
    sb = get_supabase()

    # 2. Read sync state (skip if force_full)
    sync_state = None
    if not force_full:
        sync_state = get_sync_state(sb, user_id)

    # 3. Compute date ranges
    default_config = ExtractionConfig()
    ranges = compute_incremental_ranges(
        sync_state,
        full_activities_days=default_config.activities_range,
        full_metrics_days=default_config.metrics_range,
        full_long_term_days=default_config.long_term_range,
    )
    is_incremental = ranges["is_incremental"]

    config = ExtractionConfig(
        activities_range=ranges["activities_range"],
        metrics_range=ranges["metrics_range"],
        include_long_term_trends=not is_incremental,
        long_term_range=ranges["long_term_range"],
    )

    logger.info(
        "Starting %s sync for %s (activities: %d days, metrics: %d days, long_term: %s)",
        "incremental" if is_incremental else "full",
        user_id,
        config.activities_range,
        config.metrics_range,
        "skipped" if is_incremental else f"{config.long_term_range} days",
    )

    # 4. Connect to Garmin
    token_dir = (Path(settings.GARMIN_TOKEN_ROOT).expanduser() / user_id).as_posix()
    gc = GarminConnectClient(token_dir=token_dir)
    gc.connect(garmin_email, garmin_password)

    # 5. Run extraction
    extractor = GarminDataExtractor(gc)
    data = extractor.extract_data(config)

    # 6. Load to Supabase
    run_id = load_to_supabase(
        garmin_data=data,
        user_id=user_id,
        athlete_email=garmin_email,
        extraction_config=config,
        is_incremental=is_incremental,
    )

    # 7. Update sync state
    update_sync_state(sb, user_id)

    # 7b. Invalidate cached coach context (new data available)
    try:
        from app.services.chat_service import invalidate_context_cache

        invalidate_context_cache(user_id)
    except Exception as e:
        # Sync should still be considered successful even if cache invalidation fails.
        logger.warning("Failed to invalidate coach context cache for %s: %s", user_id, e)

    # 8. Return summary
    activities_count = len(data.recent_activities or [])
    logger.info(
        "Sync complete: run_id=%s, incremental=%s, activities=%d",
        run_id, is_incremental, activities_count,
    )

    return {
        "run_id": run_id,
        "is_incremental": is_incremental,
        "activities_count": activities_count,
    }
