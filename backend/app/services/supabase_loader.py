import json
import logging
from dataclasses import asdict
from datetime import datetime
from uuid import uuid4

from app.db.supabase_client import get_supabase
from app.services.garmin.models import GarminData, ExtractionConfig

logger = logging.getLogger(__name__)


def load_to_supabase(
    garmin_data: GarminData,
    user_id: str,
    athlete_email: str,
    extraction_config: ExtractionConfig,
    is_incremental: bool = False,
) -> str:
    """Load cleaned GarminData into Supabase using upserts. Returns the run_id."""
    sb = get_supabase()
    run_id = str(uuid4())

    # 1. Extraction run (always insert — one row per pipeline execution)
    try:
        sb.table("extraction_runs").insert({
            "id": run_id,
            "user_id": user_id,
            "athlete_email": athlete_email,
            "extracted_at": datetime.utcnow().isoformat(),
            "extraction_config": asdict(extraction_config),
            "activities_range": extraction_config.activities_range,
            "metrics_range": extraction_config.metrics_range,
            "long_term_range": extraction_config.long_term_range,
            "is_incremental": is_incremental,
        }).execute()
        logger.info("Created extraction run: %s", run_id)
    except Exception as e:
        logger.error("Failed to insert extraction run: %s", e)
        raise

    # 2. User profile — upsert by user_id
    if garmin_data.user_profile:
        try:
            row = asdict(garmin_data.user_profile)
            row["run_id"] = run_id
            row["user_id"] = user_id
            # Serialize list fields as JSON for JSONB columns
            for key in ("available_training_days", "preferred_long_training_days"):
                if row.get(key) is not None:
                    row[key] = json.dumps(row[key])
            sb.table("user_profiles").upsert(row, on_conflict="user_id").execute()
            logger.info("Upserted user profile for %s", user_id)
        except Exception as e:
            logger.error("Failed to upsert user profile: %s", e)

    # 3. Daily stats — upsert by (user_id, date)
    if garmin_data.daily_stats:
        loaded = 0
        for ds in garmin_data.daily_stats:
            try:
                row = asdict(ds)
                row["run_id"] = run_id
                row["user_id"] = user_id
                sb.table("daily_stats").upsert(row, on_conflict="user_id,date").execute()
                loaded += 1
            except Exception as e:
                logger.error("Failed to upsert daily stats for %s: %s", ds.date, e)
        logger.info("Upserted %d daily stats for %s", loaded, user_id)

    # 4. Activities — upsert by (user_id, garmin_activity_id)
    if garmin_data.recent_activities:
        loaded_count = 0
        for activity in garmin_data.recent_activities:
            try:
                a = asdict(activity)
                summary = a.pop("summary", {}) or {}
                # Never overwrite Coach-entered subjective fields with NULL on re-sync.
                # Only persist these when Garmin actually provides a value.
                garmin_feel = summary.get("feel")
                garmin_effort = summary.get("perceived_effort")
                if garmin_feel is None:
                    summary.pop("feel", None)
                if garmin_effort is None:
                    summary.pop("perceived_effort", None)
                row = {
                    "run_id": run_id,
                    "user_id": user_id,
                    "garmin_activity_id": a["activity_id"],
                    "activity_type": a["activity_type"],
                    "activity_name": a["activity_name"],
                    "start_time": a["start_time"],
                    "event_type_key": a.get("event_type_key"),
                    "event_type_id": a.get("event_type_id"),
                    **summary,
                    "weather": json.dumps(a.get("weather")) if a.get("weather") else None,
                    "hr_zones": json.dumps(a.get("hr_zones")) if a.get("hr_zones") else None,
                    "laps": json.dumps(a.get("laps")) if a.get("laps") else None,
                }
                if garmin_feel is not None or garmin_effort is not None:
                    row["subjective_source"] = "garmin"
                    row["subjective_updated_at"] = datetime.utcnow().replace(microsecond=0).isoformat()
                sb.table("activities").upsert(
                    row, on_conflict="user_id,garmin_activity_id"
                ).execute()
                loaded_count += 1
            except Exception as e:
                logger.error(
                    "Failed to upsert activity %s: %s", activity.activity_id, e
                )
        logger.info("Upserted %d activities for %s", loaded_count, user_id)

    # 5. Physiological markers — upsert by user_id (latest snapshot)
    if garmin_data.physiological_markers:
        try:
            pm = asdict(garmin_data.physiological_markers)
            pm["run_id"] = run_id
            pm["user_id"] = user_id
            if pm.get("hrv") is not None:
                pm["hrv"] = json.dumps(pm["hrv"])
            sb.table("physiological_markers").upsert(pm, on_conflict="user_id").execute()
            logger.info("Upserted physiological markers for %s", user_id)
        except Exception as e:
            logger.error("Failed to upsert physiological markers: %s", e)

    # 6. Body metrics — weight records — upsert by (user_id, date)
    if garmin_data.body_metrics and garmin_data.body_metrics.weight:
        weight_data = garmin_data.body_metrics.weight
        if isinstance(weight_data, dict):
            loaded = 0
            for entry in weight_data.get("data", []):
                if not entry.get("date"):
                    continue
                try:
                    sb.table("weight_records").upsert({
                        "run_id": run_id,
                        "user_id": user_id,
                        "date": entry["date"],
                        "weight_kg": entry.get("weight"),
                        "source": entry.get("source"),
                    }, on_conflict="user_id,date").execute()
                    loaded += 1
                except Exception as e:
                    logger.error("Failed to upsert weight record: %s", e)
            logger.info("Upserted %d weight records for %s", loaded, user_id)

    # 7. Body metrics — hydration records — upsert by (user_id, date)
    if garmin_data.body_metrics and garmin_data.body_metrics.hydration:
        loaded = 0
        for entry in garmin_data.body_metrics.hydration:
            try:
                sb.table("hydration_records").upsert({
                    "run_id": run_id,
                    "user_id": user_id,
                    "date": entry.get("date"),
                    "goal_liters": entry.get("goal"),
                    "intake_liters": entry.get("intake"),
                    "sweat_loss_liters": entry.get("sweat_loss"),
                }, on_conflict="user_id,date").execute()
                loaded += 1
            except Exception as e:
                logger.error("Failed to upsert hydration record: %s", e)
        logger.info("Upserted %d hydration records for %s", loaded, user_id)

    # 8. Recovery indicators — upsert by (user_id, date)
    if garmin_data.recovery_indicators:
        loaded = 0
        for ri in garmin_data.recovery_indicators:
            try:
                row = asdict(ri)
                row["run_id"] = run_id
                row["user_id"] = user_id
                sb.table("recovery_indicators").upsert(
                    row, on_conflict="user_id,date"
                ).execute()
                loaded += 1
            except Exception as e:
                logger.error("Failed to upsert recovery indicator for %s: %s", ri.date, e)
        logger.info("Upserted %d recovery indicators for %s", loaded, user_id)

    # 9. Training status — upsert by user_id (latest snapshot)
    if garmin_data.training_status:
        try:
            ts = garmin_data.training_status
            vo2 = ts.vo2_max or {}
            atl = ts.acute_training_load or {}
            sb.table("training_status").upsert({
                "run_id": run_id,
                "user_id": user_id,
                "vo2_max_value": vo2.get("value"),
                "vo2_max_date": vo2.get("date"),
                "acute_load": atl.get("acute_load"),
                "chronic_load": atl.get("chronic_load"),
                "acwr": atl.get("acwr"),
            }, on_conflict="user_id").execute()
            logger.info("Upserted training status for %s", user_id)
        except Exception as e:
            logger.error("Failed to upsert training status: %s", e)

    # 10. VO2 Max history — upsert by (user_id, sport, date)
    if garmin_data.vo2_max_history:
        loaded = 0
        for sport, entries in garmin_data.vo2_max_history.items():
            rows = [{
                "run_id": run_id,
                "user_id": user_id,
                "sport": sport,
                "date": entry["date"],
                "value": entry["value"],
            } for entry in entries]
            if rows:
                try:
                    sb.table("vo2_max_history").upsert(
                        rows, on_conflict="user_id,sport,date"
                    ).execute()
                    loaded += len(rows)
                except Exception as e:
                    logger.error("Failed to upsert vo2 max history (%s): %s", sport, e)
        logger.info("Upserted %d vo2 max history entries for %s", loaded, user_id)

    # 11. Training load history — upsert by (user_id, date)
    if garmin_data.training_load_history:
        rows = []
        for entry in garmin_data.training_load_history:
            row = {k: v for k, v in entry.items()}
            row["run_id"] = run_id
            row["user_id"] = user_id
            rows.append(row)
        if rows:
            try:
                sb.table("training_load_history").upsert(
                    rows, on_conflict="user_id,date"
                ).execute()
                logger.info("Upserted %d training load history entries for %s", len(rows), user_id)
            except Exception as e:
                logger.error("Failed to upsert training load history: %s", e)

    # 12. Long-term VO2 Max trend — upsert by (user_id, sport, date)
    if garmin_data.long_term_vo2_max_trend:
        loaded = 0
        for sport, entries in garmin_data.long_term_vo2_max_trend.items():
            rows = [{
                "run_id": run_id,
                "user_id": user_id,
                "sport": sport,
                "date": entry["date"],
                "value": entry["value"],
            } for entry in entries]
            if rows:
                try:
                    sb.table("long_term_vo2_max_trend").upsert(
                        rows, on_conflict="user_id,sport,date"
                    ).execute()
                    loaded += len(rows)
                except Exception as e:
                    logger.error("Failed to upsert long-term vo2 trend (%s): %s", sport, e)
        logger.info("Upserted %d long-term vo2 trend entries for %s", loaded, user_id)

    # 13. Long-term training load trend — upsert by (user_id, date)
    if garmin_data.long_term_training_load_trend:
        rows = [{
            "run_id": run_id,
            "user_id": user_id,
            "date": entry["date"],
            "chronic_load": entry.get("chronic_load"),
        } for entry in garmin_data.long_term_training_load_trend]
        if rows:
            try:
                sb.table("long_term_training_load_trend").upsert(
                    rows, on_conflict="user_id,date"
                ).execute()
                logger.info("Upserted %d long-term load trend entries for %s", len(rows), user_id)
            except Exception as e:
                logger.error("Failed to upsert long-term load trend: %s", e)

    logger.info(
        "Load complete: run_id=%s, activities=%d, recovery=%d, load_history=%d",
        run_id,
        len(garmin_data.recent_activities or []),
        len(garmin_data.recovery_indicators or []),
        len(garmin_data.training_load_history or []),
    )

    return run_id
