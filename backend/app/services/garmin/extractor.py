import logging
from datetime import date, timedelta

from app.services.garmin.client import GarminConnectClient
from app.services.garmin.cleaning import _to_float, _to_int, _round, _dg, _deep_get
from app.services.garmin.models import (
    ExtractionConfig,
    UserProfile,
    ActivitySummary,
    Activity,
    DailyStats,
    PhysiologicalMarkers,
    BodyMetrics,
    RecoveryIndicator,
    TrainingStatus,
    GarminData,
)

logger = logging.getLogger(__name__)


class GarminDataExtractor:
    def __init__(self, garmin_client: GarminConnectClient):
        self._gc = garmin_client.client

    # ------------------------------------------------------------------ #
    # Date ranges
    # ------------------------------------------------------------------ #
    def get_date_ranges(self, config: ExtractionConfig) -> dict:
        end_date = date.today()
        return {
            "activities": {
                "start": end_date - timedelta(days=config.activities_range),
                "end": end_date,
            },
            "metrics": {
                "start": end_date - timedelta(days=config.metrics_range),
                "end": end_date,
            },
            "long_term": {
                "start": end_date - timedelta(days=config.long_term_range),
                "end": end_date,
            },
        }

    # ------------------------------------------------------------------ #
    # User profile
    # ------------------------------------------------------------------ #
    def get_user_profile(self) -> UserProfile:
        try:
            raw = self._gc.get_user_profile()
        except Exception as e:
            logger.error("Failed to fetch user profile: %s", e)
            return UserProfile()

        user_data = _dg(raw, "userData") or {}
        user_sleep = _dg(raw, "userSleep") or {}

        lt_speed_raw = _to_float(_dg(user_data, "lactateThresholdSpeed"))
        lt_speed = _round(lt_speed_raw * 10.0, 2) if lt_speed_raw is not None else None

        return UserProfile(
            gender=_dg(user_data, "gender"),
            weight=_to_float(_dg(user_data, "weight")),
            height=_to_float(_dg(user_data, "height")),
            birth_date=_dg(user_data, "birthDate"),
            activity_level=_dg(user_data, "activityLevel"),
            vo2max_running=_to_float(_dg(user_data, "vo2MaxRunning")),
            vo2max_cycling=_to_float(_dg(user_data, "vo2MaxCycling")),
            lactate_threshold_speed=lt_speed,
            lactate_threshold_heart_rate=_to_int(_dg(user_data, "lactateThresholdHeartRate")),
            ftp_auto_detected=_dg(user_data, "ftpAutoDetected"),
            available_training_days=_dg(user_data, "availableTrainingDays"),
            preferred_long_training_days=_dg(user_data, "preferredLongTrainingDays"),
            sleep_time=_dg(user_sleep, "sleepTime"),
            wake_time=_dg(user_sleep, "wakeTime"),
        )

    # ------------------------------------------------------------------ #
    # Daily stats
    # ------------------------------------------------------------------ #
    def _get_sleep_data(self, date_str: str) -> tuple[float | None, int | None]:
        """Fetch sleep duration for a given date. Returns (hours, seconds)."""
        try:
            sleep_data = self._gc.get_sleep_data(date_str)
            sleep_dto = _dg(sleep_data, "dailySleepDTO") or {}
            seconds = _to_float(_dg(sleep_dto, "sleepTimeSeconds"))
            if seconds is not None:
                return _round(seconds / 3600, 2), _to_int(seconds)
        except Exception as e:
            logger.warning("Failed to fetch sleep data for %s: %s", date_str, e)
        return None, None

    def _get_daily_stats_for_day(self, date_obj: date) -> DailyStats:
        """Fetch and build DailyStats for a single day."""
        date_str = date_obj.isoformat()
        try:
            raw = self._gc.get_stats(date_str)
        except Exception as e:
            logger.error("Failed to fetch daily stats for %s: %s", date_str, e)
            return DailyStats(date=date_str)

        raw = raw or {}
        sleeping_hours, sleeping_seconds = self._get_sleep_data(date_str)

        # Duration: milliseconds → hours
        duration_ms = _to_float(_dg(raw, "durationInMilliseconds"))
        duration_in_hours = _round(duration_ms / 3_600_000, 2) if duration_ms is not None else None

        return DailyStats(
            date=_dg(raw, "calendarDate") or date_str,
            total_steps=_to_int(_dg(raw, "totalSteps")),
            total_distance_meters=_to_float(_dg(raw, "totalDistanceMeters")),
            total_calories=_to_int(_dg(raw, "totalKilocalories")),
            active_calories=_to_int(_dg(raw, "activeKilocalories")),
            bmr_calories=_to_int(_dg(raw, "bmrKilocalories")),
            wellness_start_time=_dg(raw, "wellnessStartTimeLocal"),
            wellness_end_time=_dg(raw, "wellnessEndTimeLocal"),
            duration_in_hours=duration_in_hours,
            min_heart_rate=_to_int(_dg(raw, "minHeartRate")),
            max_heart_rate=_to_int(_dg(raw, "maxHeartRate")),
            resting_heart_rate=_to_int(_dg(raw, "restingHeartRate")),
            average_stress_level=_to_float(
                _dg(raw, "averageStressLevel") or _dg(raw, "avgWakingRespirationValue")
            ),
            max_stress_level=_to_int(_dg(raw, "maxStressLevel")),
            stress_duration_seconds=_to_int(_dg(raw, "stressDuration")),
            sleeping_seconds=sleeping_seconds,
            sleeping_hours=sleeping_hours,
            respiration_average=_to_float(
                _dg(raw, "avgWakingRespirationValue") or _dg(raw, "avgRespirationRate")
            ),
            respiration_highest=_to_float(
                _dg(raw, "highestRespirationValue") or _dg(raw, "maxRespirationRate")
            ),
            respiration_lowest=_to_float(
                _dg(raw, "lowestRespirationValue") or _dg(raw, "minRespirationRate")
            ),
        )

    def get_daily_stats(self, start_date: date, end_date: date) -> list[DailyStats]:
        """Fetch daily stats for every day in [start_date, end_date]."""
        stats = []
        current = start_date
        while current <= end_date:
            try:
                ds = self._get_daily_stats_for_day(current)
                stats.append(ds)
            except Exception as e:
                logger.warning("Failed to extract daily stats for %s: %s", current, e)
            current += timedelta(days=1)
        logger.info("Extracted %d daily stats days", len(stats))
        return stats

    # ------------------------------------------------------------------ #
    # Activities
    # ------------------------------------------------------------------ #
    def _extract_activity_type(self, detail: dict) -> str:
        """Extract and normalize activity type with fallbacks."""
        act_type = _deep_get(detail, ["activityType", "typeKey"])
        if not act_type:
            act_type = _deep_get(detail, ["activityTypeDTO", "typeKey"])
        if not act_type:
            act_type = _dg(detail, "activityType")
            if isinstance(act_type, dict):
                act_type = _dg(act_type, "typeKey", "unknown")
            elif not isinstance(act_type, str):
                act_type = "unknown"
        if isinstance(act_type, str):
            act_type = act_type.strip().lower().replace(" ", "_")
        return act_type or "unknown"

    def _extract_start_time(self, detail: dict) -> str:
        """Extract start time with multiple fallbacks."""
        summary = _dg(detail, "summaryDTO") or {}
        start = _dg(summary, "startTimeLocal")
        if not start:
            start = _dg(summary, "startTimeGMT")
        if not start:
            start = _dg(detail, "startTimeLocal")
        if not start:
            start = _dg(detail, "startTimeGMT")
        if not start:
            ts = _to_float(_dg(detail, "beginTimestamp"))
            if ts is not None:
                from datetime import datetime
                start = datetime.fromtimestamp(ts / 1000).isoformat()
        return start or ""

    def _extract_perceived_effort(self, detail: dict, summary_dto: dict) -> int | None:
        """Best-effort extraction of perceived effort / RPE (1..10) if present."""
        candidates = [
            _dg(summary_dto, "perceivedEffort"),
            _dg(summary_dto, "perceivedExertion"),
            _dg(summary_dto, "rpe"),
            _dg(detail, "perceivedEffort"),
            _dg(detail, "perceivedExertion"),
            _dg(detail, "rpe"),
        ]
        for raw in candidates:
            val = _to_int(raw)
            if val is None:
                # Garmin may sometimes return numeric strings or floats; try float->int.
                f = _to_float(raw)
                val = int(round(f)) if f is not None else None
            if val is not None and 1 <= val <= 10:
                return val
        return None

    def _extract_feel(self, detail: dict, summary_dto: dict) -> int | None:
        """Best-effort extraction of feel (1..5) if present.

        Mapping (Coach convention):
        1=very weak, 2=weak, 3=normal, 4=strong, 5=very strong
        """
        candidates = [
            _dg(summary_dto, "feel"),
            _dg(summary_dto, "activityFeel"),
            _dg(summary_dto, "activityFeelKey"),
            _dg(detail, "feel"),
            _dg(detail, "activityFeel"),
            _dg(detail, "activityFeelKey"),
        ]
        mapping = {
            "very_weak": 1,
            "weak": 2,
            "normal": 3,
            "ok": 3,
            "good": 4,
            "strong": 4,
            "very_strong": 5,
        }
        for raw in candidates:
            if raw is None:
                continue
            if isinstance(raw, (int, float)):
                val = _to_int(raw)
                if val is not None and 1 <= val <= 5:
                    return val
                continue
            if isinstance(raw, str):
                key = raw.strip().lower()
                if not key:
                    continue
                key = key.replace(" ", "_").replace("-", "_")
                # Garmin-style enums may come in like VERY_WEAK / VERY_STRONG.
                key = key.lower()
                if key in mapping:
                    return mapping[key]
        return None

    def _extract_summary(self, detail: dict) -> ActivitySummary:
        """Build ActivitySummary from summaryDTO fields."""
        s = _dg(detail, "summaryDTO") or {}
        perceived_effort = self._extract_perceived_effort(detail, s)
        feel = self._extract_feel(detail, s)
        return ActivitySummary(
            distance=_to_float(_dg(s, "distance") or _dg(s, "sumDistance") or _dg(s, "totalDistanceMeters")),
            duration=_to_int(_dg(s, "duration") or _dg(s, "sumDuration")),
            moving_duration=_to_int(_dg(s, "movingDuration") or _dg(s, "sumMovingDuration")),
            elevation_gain=_to_float(_dg(s, "elevationGain") or _dg(s, "sumElevationGain")),
            elevation_loss=_to_float(_dg(s, "elevationLoss") or _dg(s, "sumElevationLoss")),
            average_speed=_to_float(_dg(s, "averageSpeed")),
            max_speed=_to_float(_dg(s, "maxSpeed")),
            calories=_to_int(_dg(s, "calories") or _dg(s, "totalKilocalories")),
            average_hr=_to_int(_dg(s, "averageHR") or _dg(s, "avgHR")),
            max_hr=_to_int(_dg(s, "maxHR")),
            min_hr=_to_int(_dg(s, "minHR")),
            activity_training_load=_to_int(_dg(s, "activityTrainingLoad")),
            moderate_intensity_minutes=_to_int(_dg(s, "moderateIntensityMinutes")),
            vigorous_intensity_minutes=_to_int(_dg(s, "vigorousIntensityMinutes")),
            recovery_heart_rate=_to_int(_dg(s, "recoveryHeartRate")),
            avg_respiration_rate=_to_float(
                _dg(s, "avgRespirationRate") or _dg(s, "avgRespirationValue")
            ),
            min_respiration_rate=_to_float(
                _dg(s, "minRespirationRate") or _dg(s, "lowestRespirationValue")
            ),
            max_respiration_rate=_to_float(
                _dg(s, "maxRespirationRate") or _dg(s, "highestRespirationValue")
            ),
            start_stress=_to_float(_dg(s, "startStress")),
            end_stress=_to_float(_dg(s, "endStress")),
            avg_stress=_to_float(_dg(s, "avgStress") or _dg(s, "averageStressLevel")),
            max_stress=_to_float(_dg(s, "maxStress") or _dg(s, "maxStressLevel")),
            difference_stress=_to_float(_dg(s, "differenceStress")),
            avg_power=_to_float(_dg(s, "avgPower") or _dg(s, "averagePower")),
            max_power=_to_float(_dg(s, "maxPower")),
            normalized_power=_to_float(_dg(s, "normPower") or _dg(s, "normalizedPower")),
            training_stress_score=_to_float(_dg(s, "trainingStressScore")),
            intensity_factor=_to_float(_dg(s, "intensityFactor")),
            aerobic_training_effect=_to_float(_dg(s, "trainingEffect")),
            anaerobic_training_effect=_to_float(_dg(s, "anaerobicTrainingEffect")),
            training_effect_label=_dg(s, "trainingEffectLabel"),
            aerobic_training_effect_message=_dg(s, "aerobicTrainingEffectMessage"),
            anaerobic_training_effect_message=_dg(s, "anaerobicTrainingEffectMessage"),
            feel=feel,
            perceived_effort=perceived_effort,
        )

    def _extract_weather(self, activity_id: int, activity_type: str) -> dict | None:
        """Fetch weather data for an activity (skip meditation)."""
        if activity_type == "meditation":
            return None
        try:
            raw = self._gc.get_activity_weather(activity_id)
            if not raw:
                return None
            return {
                "temp": _to_float(_dg(raw, "temp")),
                "apparent_temp": _to_float(_dg(raw, "apparentTemp")),
                "relative_humidity": _to_float(_dg(raw, "relativeHumidity")),
                "wind_speed": _to_float(_dg(raw, "windSpeed")),
                "weather_type": _deep_get(raw, ["weatherTypeDTO", "desc"]),
            }
        except Exception as e:
            logger.warning("Failed to fetch weather for activity %s: %s", activity_id, e)
            return None

    def _extract_hr_zones(self, activity_id: int) -> list[dict] | None:
        """Fetch HR zones via get_activity_hr_in_timezones API."""
        try:
            zones_raw = self._gc.get_activity_hr_in_timezones(activity_id)
            if not zones_raw or not isinstance(zones_raw, list):
                return None
            zones = []
            for z in zones_raw:
                zones.append({
                    "zone_number": _to_int(_dg(z, "zoneNumber")),
                    "secs_in_zone": _to_int(_dg(z, "secsInZone")),
                    "zone_low_boundary": _to_int(_dg(z, "zoneLowBoundary")),
                })
            return zones if zones else None
        except Exception as e:
            logger.warning("Failed to fetch HR zones for activity %s: %s", activity_id, e)
            return None

    def _extract_laps(self, activity_id: int) -> list[dict] | None:
        """Fetch and process lap data for an activity."""
        try:
            raw_splits = self._gc.get_activity_splits(activity_id)
            if not raw_splits:
                return None

            laps_raw = _dg(raw_splits, "lapDTOs")
            if not laps_raw or not isinstance(laps_raw, list):
                return None

            laps = []
            for lap in laps_raw:
                dist_raw = _to_float(_dg(lap, "distance"))
                dur_raw = _to_float(_dg(lap, "duration"))
                avg_speed_raw = _to_float(_dg(lap, "averageSpeed"))
                max_speed_raw = _to_float(_dg(lap, "maxSpeed"))

                laps.append({
                    "startTime": _dg(lap, "startTimeGMT") or _dg(lap, "startTimeLocal"),
                    "distance": _round(dist_raw / 1000, 2) if dist_raw is not None else None,
                    "duration": _round(dur_raw / 60, 2) if dur_raw is not None else None,
                    "elevationGain": _to_float(_dg(lap, "elevationGain")),
                    "elevationLoss": _to_float(_dg(lap, "elevationLoss")),
                    "averageSpeed": _round(avg_speed_raw * 3.6, 2) if avg_speed_raw is not None else None,
                    "maxSpeed": _round(max_speed_raw * 3.6, 2) if max_speed_raw is not None else None,
                    "averageHR": _to_int(_dg(lap, "averageHR")),
                    "maxHR": _to_int(_dg(lap, "maxHR")),
                    "calories": _to_int(_dg(lap, "calories")),
                    "intensity": _dg(lap, "intensityType") or _dg(lap, "intensity"),
                })
            return laps if laps else None
        except Exception as e:
            logger.warning("Failed to fetch laps for activity %s: %s", activity_id, e)
            return None

    def get_recent_activities(self, start_date: date, end_date: date) -> list[Activity]:
        """Fetch and process all activities in the date range."""
        try:
            activity_list = self._gc.get_activities_by_date(
                start_date.isoformat(), end_date.isoformat()
            )
        except Exception as e:
            logger.error("Failed to fetch activity list: %s", e)
            return []

        if not activity_list:
            logger.info("No activities found in range %s to %s", start_date, end_date)
            return []

        activities = []
        for raw_activity in activity_list:
            activity_id = _dg(raw_activity, "activityId")
            if not activity_id:
                continue

            try:
                detail = self._gc.get_activity(activity_id)
                if not detail:
                    logger.warning("Empty detail for activity %s, skipping", activity_id)
                    continue

                activity_type = self._extract_activity_type(detail)
                activity_name = (
                    _dg(detail, "activityName")
                    or _dg(detail, "name")
                    or activity_type.replace("_", " ").title()
                )

                event_type_key, event_type_id = self._extract_event_type(detail)

                activity = Activity(
                    activity_id=activity_id,
                    activity_type=activity_type,
                    activity_name=activity_name,
                    start_time=self._extract_start_time(detail),
                    event_type_key=event_type_key,
                    event_type_id=event_type_id,
                    summary=self._extract_summary(detail),
                    weather=self._extract_weather(activity_id, activity_type),
                    hr_zones=self._extract_hr_zones(activity_id),
                    laps=self._extract_laps(activity_id),
                )
                activities.append(activity)
                logger.info("Extracted activity: %s (%s)", activity_name, activity_type)

            except Exception as e:
                logger.error("Failed to extract activity %s, skipping: %s", activity_id, e)
                continue

        logger.info("Extracted %d activities total", len(activities))
        return activities

    def _extract_event_type(self, detail: dict) -> tuple[str | None, int | None]:
        """Extract event type metadata (e.g. race) from activity detail."""
        try:
            dto = _dg(detail, "eventTypeDTO") or {}
            if not isinstance(dto, dict):
                return None, None
            type_key = _dg(dto, "typeKey")
            type_id = _to_int(_dg(dto, "typeId"))
            type_key = type_key.strip().lower() if isinstance(type_key, str) and type_key.strip() else None
            return type_key, type_id
        except Exception:
            return None, None

    # ------------------------------------------------------------------ #
    # Physiological markers (Task 1.8)
    # ------------------------------------------------------------------ #
    def get_physiological_markers(self, end_date: date) -> PhysiologicalMarkers:
        """Extract RHR, VO2 max, and HRV data. See guide Section 8.4."""
        date_str = end_date.isoformat()
        rhr = None
        vo2_max = None
        hrv = None

        # Resting heart rate
        try:
            rhr_raw = self._gc.get_rhr_day(date_str)
            rhr_metrics = _deep_get(rhr_raw, ["allMetrics", "metricsMap", "WELLNESS_RESTING_HEART_RATE"])
            if isinstance(rhr_metrics, list) and len(rhr_metrics) > 0:
                rhr = _to_int(_dg(rhr_metrics[0], "value"))
        except Exception as e:
            logger.warning("Failed to fetch RHR for %s: %s", date_str, e)

        # VO2 Max (from training status, not user summary)
        try:
            ts_raw = self._get_training_status_raw(date_str)
            vo2_generic = _deep_get(ts_raw, ["mostRecentVO2Max", "generic"]) or {}
            vo2_max = _to_float(_dg(vo2_generic, "vo2MaxValue"))
        except Exception as e:
            logger.warning("Failed to fetch VO2 max for %s: %s", date_str, e)

        # HRV
        try:
            hrv_raw = self._gc.get_hrv_data(date_str)
            hrv_summary = _dg(hrv_raw, "hrvSummary") or {}
            baseline = _dg(hrv_summary, "baseline") or {}
            hrv = {
                "weekly_avg": _to_float(_dg(hrv_summary, "weeklyAvg")),
                "last_night_avg": _to_float(_dg(hrv_summary, "lastNightAvg")),
                "last_night_5min_high": _to_float(_dg(hrv_summary, "lastNight5MinHigh")),
                "baseline": {
                    "low_upper": _to_float(_dg(baseline, "lowUpper")),
                    "balanced_low": _to_float(_dg(baseline, "balancedLow")),
                    "balanced_upper": _to_float(_dg(baseline, "balancedUpper")),
                },
            }
        except Exception as e:
            logger.warning("Failed to fetch HRV data for %s: %s", date_str, e)

        return PhysiologicalMarkers(
            resting_heart_rate=rhr,
            vo2_max=vo2_max,
            hrv=hrv,
        )

    # ------------------------------------------------------------------ #
    # Body metrics (Task 1.9)
    # ------------------------------------------------------------------ #
    def get_body_metrics(self, start_date: date, end_date: date) -> BodyMetrics:
        """Extract weight history and daily hydration. See guide Section 8.5."""
        weight_data = None
        hydration_list = []

        # Weight from body composition
        try:
            raw = self._gc.get_body_composition(
                start_date.isoformat(), end_date.isoformat()
            )
            date_weight_list = _dg(raw, "dateWeightList") or []
            entries = []
            for entry in date_weight_list:
                raw_weight = _to_float(_dg(entry, "weight"))
                entries.append({
                    "date": _dg(entry, "calendarDate"),
                    "weight": _round(raw_weight / 1000, 2) if raw_weight is not None else None,
                    "source": _dg(entry, "sourceType"),
                })
            total_avg_raw = _to_float(_deep_get(raw, ["totalAverage", "weight"]))
            weight_data = {
                "data": entries,
                "average": _round(total_avg_raw / 1000, 2) if total_avg_raw is not None else None,
            }
        except Exception as e:
            logger.warning("Failed to fetch body composition: %s", e)

        # Hydration per day
        current = start_date
        while current <= end_date:
            try:
                raw = self._gc.get_hydration_data(current.isoformat())
                if raw:
                    hydration_list.append({
                        "date": _dg(raw, "calendarDate") or current.isoformat(),
                        "goal": _round((_to_float(_dg(raw, "goalInML")) or 0) / 1000, 2),
                        "intake": _round((_to_float(_dg(raw, "valueInML")) or 0) / 1000, 2),
                        "sweat_loss": _round((_to_float(_dg(raw, "sweatLossInML")) or 0) / 1000, 2),
                    })
            except Exception as e:
                logger.warning("Failed to fetch hydration for %s: %s", current, e)
            current += timedelta(days=1)

        return BodyMetrics(
            weight=weight_data,
            hydration=hydration_list if hydration_list else None,
        )

    # ------------------------------------------------------------------ #
    # Recovery indicators (Task 1.10)
    # ------------------------------------------------------------------ #
    def get_recovery_indicators(self, start_date: date, end_date: date) -> list[RecoveryIndicator]:
        """Extract daily sleep and stress data. See guide Section 8.6."""
        indicators = []
        current = start_date
        while current <= end_date:
            date_str = current.isoformat()
            try:
                ri = self._extract_recovery_for_day(date_str)
                indicators.append(ri)
            except Exception as e:
                logger.warning("Failed to extract recovery for %s: %s", date_str, e)
            current += timedelta(days=1)
        logger.info("Extracted %d recovery indicator days", len(indicators))
        return indicators

    def _extract_recovery_for_day(self, date_str: str) -> RecoveryIndicator:
        """Extract sleep + stress data for a single day."""
        # Sleep data
        sleep_total = sleep_deep = sleep_light = sleep_rem = sleep_awake = None
        overall_score = deep_score = rem_score = None
        restless = None
        overnight_hrv = None
        rhr = None

        try:
            sleep_raw = self._gc.get_sleep_data(date_str)
            dto = _dg(sleep_raw, "dailySleepDTO") or {}
            sleep_total = _round((_to_float(_dg(dto, "sleepTimeSeconds")) or 0) / 3600, 2)
            sleep_deep = _round((_to_float(_dg(dto, "deepSleepSeconds")) or 0) / 3600, 2)
            sleep_light = _round((_to_float(_dg(dto, "lightSleepSeconds")) or 0) / 3600, 2)
            sleep_rem = _round((_to_float(_dg(dto, "remSleepSeconds")) or 0) / 3600, 2)
            sleep_awake = _round((_to_float(_dg(dto, "awakeSleepSeconds")) or 0) / 3600, 2)
            # These three live at the top level of the sleep response, not inside dailySleepDTO
            restless = _to_int(_dg(sleep_raw, "restlessMomentsCount"))
            overnight_hrv = _to_float(_dg(sleep_raw, "avgOvernightHrv"))
            rhr = _to_int(_dg(sleep_raw, "restingHeartRate"))

            scores = _dg(dto, "sleepScores") or {}
            overall_score = _to_float(_deep_get(scores, ["overall", "value"]))
            deep_score = _to_float(_deep_get(scores, ["deepPercentage", "value"]))
            rem_score = _to_float(_deep_get(scores, ["remPercentage", "value"]))
        except Exception as e:
            logger.warning("Failed to fetch sleep for %s: %s", date_str, e)

        # Stress data
        stress_max = stress_avg = None
        try:
            stress_raw = self._gc.get_stress_data(date_str)
            if stress_raw:
                stress_max = _to_int(_dg(stress_raw, "maxStressLevel"))
                stress_avg = _to_int(_dg(stress_raw, "avgStressLevel"))
        except Exception as e:
            logger.warning("Failed to fetch stress for %s: %s", date_str, e)

        return RecoveryIndicator(
            date=date_str,
            sleep_total=sleep_total,
            sleep_deep=sleep_deep,
            sleep_light=sleep_light,
            sleep_rem=sleep_rem,
            sleep_awake=sleep_awake,
            sleep_overall_score=overall_score,
            sleep_deep_score=deep_score,
            sleep_rem_score=rem_score,
            restless_moments=restless,
            avg_overnight_hrv=overnight_hrv,
            resting_heart_rate=rhr,
            stress_max_level=stress_max,
            stress_avg_level=stress_avg,
        )

    # ------------------------------------------------------------------ #
    # Training status & VO2 Max history (Task 1.11)
    # ------------------------------------------------------------------ #
    def _get_training_status_raw(self, date_str: str) -> dict | None:
        """Fetch training status from Garmin (results are cached per date)."""
        if not hasattr(self, "_ts_cache"):
            self._ts_cache: dict[str, dict | None] = {}
        if date_str in self._ts_cache:
            return self._ts_cache[date_str]
        try:
            raw = self._gc.get_training_status(date_str)
            self._ts_cache[date_str] = raw
            return raw
        except Exception as e:
            logger.warning("Failed to fetch training status for %s: %s", date_str, e)
            self._ts_cache[date_str] = None
            return None

    def get_training_status(self, end_date: date) -> TrainingStatus:
        """Extract current training status snapshot. See guide Section 8.7."""
        raw = self._get_training_status_raw(end_date.isoformat())
        if not raw:
            return TrainingStatus()

        # VO2 Max
        vo2_generic = _deep_get(raw, ["mostRecentVO2Max", "generic"]) or {}
        vo2_max = {
            "value": _to_float(_dg(vo2_generic, "vo2MaxValue")),
            "date": _dg(vo2_generic, "calendarDate"),
        }

        # Acute training load
        # Navigate to acuteTrainingLoadDTO
        training_data = _dg(raw, "mostRecentTrainingStatus") or {}
        latest_data = _dg(training_data, "latestTrainingStatusData") or {}
        # latestTrainingStatusData has sport keys; get the first one
        atl_dto = None
        if isinstance(latest_data, dict):
            for key in latest_data:
                entry = latest_data[key]
                if isinstance(entry, dict):
                    atl_dto = _dg(entry, "acuteTrainingLoadDTO")
                    if atl_dto:
                        break
        # Fallback: try top-level
        if not atl_dto:
            atl_dto = _dg(raw, "acuteTrainingLoadDTO") or {}

        acute_training_load = {
            "acute_load": _to_float(_dg(atl_dto, "dailyTrainingLoadAcute")),
            "chronic_load": _to_float(_dg(atl_dto, "dailyTrainingLoadChronic")),
            "acwr": _to_float(_dg(atl_dto, "dailyAcuteChronicWorkloadRatio")),
        }

        return TrainingStatus(
            vo2_max=vo2_max,
            acute_training_load=acute_training_load,
        )

    def get_vo2_max_history(self, start_date: date, end_date: date) -> dict:
        """Extract VO2 Max history, deduplicated by date. See guide Section 8.8."""
        running = {}
        cycling = {}

        current = start_date
        while current <= end_date:
            raw = self._get_training_status_raw(current.isoformat())
            if raw:
                # Running VO2 Max
                generic = _deep_get(raw, ["mostRecentVO2Max", "generic"]) or {}
                r_date = _dg(generic, "calendarDate")
                r_value = _to_float(_dg(generic, "vo2MaxValue"))
                if r_date and r_value is not None and r_date not in running:
                    running[r_date] = r_value

                # Cycling VO2 Max — try sport-specific sub-dict
                cycling_data = _deep_get(raw, ["mostRecentVO2Max", "cycling"]) or {}
                c_date = _dg(cycling_data, "calendarDate")
                c_value = _to_float(_dg(cycling_data, "vo2MaxValue"))
                if c_date and c_value is not None and c_date not in cycling:
                    cycling[c_date] = c_value

            current += timedelta(days=1)

        return {
            "running": [{"date": d, "value": v} for d, v in sorted(running.items())],
            "cycling": [{"date": d, "value": v} for d, v in sorted(cycling.items())],
        }

    # ------------------------------------------------------------------ #
    # Training load history — derived metrics (Task 1.12)
    # ------------------------------------------------------------------ #
    def _get_daily_activity_loads(self, start_date: date, end_date: date) -> dict[str, float]:
        """Sum activityTrainingLoad per day from activity list."""
        try:
            activities = self._gc.get_activities_by_date(
                start_date.isoformat(), end_date.isoformat()
            )
        except Exception as e:
            logger.warning("Failed to fetch activities for load calc: %s", e)
            return {}

        daily_loads: dict[str, float] = {}
        for act in (activities or []):
            aid = _dg(act, "activityId")
            load = _to_float(_dg(act, "activityTrainingLoad"))
            start_time = _dg(act, "startTimeLocal") or _dg(act, "startTimeGMT") or ""
            day = start_time[:10] if start_time else ""
            if day and load is not None:
                daily_loads[day] = daily_loads.get(day, 0.0) + load
        return daily_loads

    def get_training_load_history(self, start_date: date, end_date: date) -> list[dict]:
        """Compute derived training load metrics. See guide Section 9."""
        from app.services.garmin.training_metrics import TrainingMetricsCalculator

        # Warm-up window: 56 days before start for EWMA stability
        warmup_start = start_date - timedelta(days=56)
        daily_loads = self._get_daily_activity_loads(warmup_start, end_date)

        calculator = TrainingMetricsCalculator(daily_loads)
        return calculator.calculate_metrics(start_date, end_date)

    # ------------------------------------------------------------------ #
    # Long-term trends (Task 1.13)
    # ------------------------------------------------------------------ #
    def get_long_term_vo2_max_trend(
        self, start_date: date, end_date: date, interval: int = 7
    ) -> dict:
        """Sample VO2 Max at regular intervals for long-term trend. See guide Section 5.10."""
        running = {}
        cycling = {}

        current = start_date
        while current <= end_date:
            raw = self._get_training_status_raw(current.isoformat())
            if raw:
                generic = _deep_get(raw, ["mostRecentVO2Max", "generic"]) or {}
                r_date = _dg(generic, "calendarDate")
                r_value = _to_float(_dg(generic, "vo2MaxValue"))
                if r_date and r_value is not None and r_date not in running:
                    running[r_date] = r_value

                cycling_data = _deep_get(raw, ["mostRecentVO2Max", "cycling"]) or {}
                c_date = _dg(cycling_data, "calendarDate")
                c_value = _to_float(_dg(cycling_data, "vo2MaxValue"))
                if c_date and c_value is not None and c_date not in cycling:
                    cycling[c_date] = c_value

            current += timedelta(days=interval)

        return {
            "running": [{"date": d, "value": v} for d, v in sorted(running.items())],
            "cycling": [{"date": d, "value": v} for d, v in sorted(cycling.items())],
        }

    def get_long_term_training_load_trend(
        self, start_date: date, end_date: date, interval: int = 7
    ) -> list[dict]:
        """Sample chronic training load at regular intervals. See guide Section 5.10."""
        results = []
        current = start_date
        while current <= end_date:
            raw = self._get_training_status_raw(current.isoformat())
            if raw:
                atl_dto = None
                training_data = _dg(raw, "mostRecentTrainingStatus") or {}
                latest_data = _dg(training_data, "latestTrainingStatusData") or {}
                if isinstance(latest_data, dict):
                    for key in latest_data:
                        entry = latest_data[key]
                        if isinstance(entry, dict):
                            atl_dto = _dg(entry, "acuteTrainingLoadDTO")
                            if atl_dto:
                                break
                if not atl_dto:
                    atl_dto = _dg(raw, "acuteTrainingLoadDTO") or {}

                chronic = _to_float(_dg(atl_dto, "dailyTrainingLoadChronic"))
                results.append({
                    "date": current.isoformat(),
                    "chronic_load": chronic,
                })
            current += timedelta(days=interval)

        return results

    # ------------------------------------------------------------------ #
    # Main orchestrator
    # ------------------------------------------------------------------ #
    def extract_data(self, config: ExtractionConfig | None = None) -> GarminData:
        config = config or ExtractionConfig()
        date_ranges = self.get_date_ranges(config)

        # Always extracted
        user_profile = self.get_user_profile()
        daily_stats = self.get_daily_stats(
            date_ranges["metrics"]["start"],
            date_ranges["metrics"]["end"],
        )

        # Conditional: activities
        recent_activities = None
        if config.include_detailed_activities:
            recent_activities = self.get_recent_activities(
                date_ranges["activities"]["start"],
                date_ranges["activities"]["end"],
            )

        # Conditional: metrics & physiology
        physiological_markers = None
        body_metrics = None
        recovery_indicators = None
        training_status = None
        vo2_max_history = None
        training_load_history = None

        if config.include_metrics:
            mstart = date_ranges["metrics"]["start"]
            mend = date_ranges["metrics"]["end"]

            physiological_markers = self.get_physiological_markers(mend)
            body_metrics = self.get_body_metrics(mstart, mend)
            recovery_indicators = self.get_recovery_indicators(mstart, mend)
            training_status = self.get_training_status(mend)
            vo2_max_history = self.get_vo2_max_history(mstart, mend)
            training_load_history = self.get_training_load_history(mstart, mend)

        # Conditional: long-term trends
        long_term_vo2_max_trend = None
        long_term_training_load_trend = None

        if config.include_long_term_trends:
            lt_start = date_ranges["long_term"]["start"]
            lt_end = date_ranges["long_term"]["end"]
            lt_interval = config.long_term_interval or 7

            long_term_vo2_max_trend = self.get_long_term_vo2_max_trend(
                lt_start, lt_end, lt_interval
            )
            long_term_training_load_trend = self.get_long_term_training_load_trend(
                lt_start, lt_end, lt_interval
            )

        return GarminData(
            user_profile=user_profile,
            daily_stats=daily_stats,
            recent_activities=recent_activities,
            physiological_markers=physiological_markers,
            body_metrics=body_metrics,
            recovery_indicators=recovery_indicators,
            training_status=training_status,
            vo2_max_history=vo2_max_history,
            training_load_history=training_load_history,
            long_term_vo2_max_trend=long_term_vo2_max_trend,
            long_term_training_load_trend=long_term_training_load_trend,
        )
