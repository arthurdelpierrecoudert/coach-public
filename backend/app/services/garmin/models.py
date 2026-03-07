from dataclasses import dataclass, field
from typing import Any


@dataclass
class ExtractionConfig:
    activities_range: int = 28
    metrics_range: int = 56
    include_detailed_activities: bool = True
    include_metrics: bool = True
    include_long_term_trends: bool = True
    long_term_range: int = 360
    long_term_interval: int = 7


@dataclass
class UserProfile:
    gender: str | None = None
    weight: float | None = None
    height: float | None = None
    birth_date: str | None = None
    activity_level: str | None = None
    vo2max_running: float | None = None
    vo2max_cycling: float | None = None
    lactate_threshold_speed: float | None = None
    lactate_threshold_heart_rate: int | None = None
    ftp_auto_detected: bool | None = None
    available_training_days: list[str] | None = None
    preferred_long_training_days: list[str] | None = None
    sleep_time: str | None = None
    wake_time: str | None = None


@dataclass
class ActivitySummary:
    distance: float | None = None
    duration: int | None = None
    moving_duration: int | None = None
    elevation_gain: float | None = None
    elevation_loss: float | None = None
    average_speed: float | None = None
    max_speed: float | None = None
    calories: int | None = None
    average_hr: int | None = None
    max_hr: int | None = None
    min_hr: int | None = None
    activity_training_load: int | None = None
    moderate_intensity_minutes: int | None = None
    vigorous_intensity_minutes: int | None = None
    recovery_heart_rate: int | None = None
    avg_respiration_rate: float | None = None
    min_respiration_rate: float | None = None
    max_respiration_rate: float | None = None
    start_stress: float | None = None
    end_stress: float | None = None
    avg_stress: float | None = None
    max_stress: float | None = None
    difference_stress: float | None = None
    avg_power: float | None = None
    max_power: float | None = None
    normalized_power: float | None = None
    training_stress_score: float | None = None
    intensity_factor: float | None = None
    aerobic_training_effect: float | None = None
    anaerobic_training_effect: float | None = None
    training_effect_label: str | None = None
    aerobic_training_effect_message: str | None = None
    anaerobic_training_effect_message: str | None = None
    # Subjective user inputs (if Garmin exposes them in activity detail).
    # feel: 1..5 (1=very weak, 5=very strong)
    # perceived_effort: 1..10 (1=none, 10=max)
    feel: int | None = None
    perceived_effort: int | None = None


@dataclass
class Activity:
    activity_id: int = 0
    activity_type: str = ""
    activity_name: str = ""
    start_time: str = ""
    event_type_key: str | None = None
    event_type_id: int | None = None
    summary: ActivitySummary | None = None
    weather: dict | None = None
    hr_zones: list[dict] | None = None
    laps: list[dict] | None = None


@dataclass
class DailyStats:
    date: str = ""
    total_steps: int | None = None
    total_distance_meters: float | None = None
    total_calories: int | None = None
    active_calories: int | None = None
    bmr_calories: int | None = None
    wellness_start_time: str | None = None
    wellness_end_time: str | None = None
    duration_in_hours: float | None = None
    min_heart_rate: int | None = None
    max_heart_rate: int | None = None
    resting_heart_rate: int | None = None
    average_stress_level: float | None = None
    max_stress_level: int | None = None
    stress_duration_seconds: int | None = None
    sleeping_seconds: int | None = None
    sleeping_hours: float | None = None
    respiration_average: float | None = None
    respiration_highest: float | None = None
    respiration_lowest: float | None = None


@dataclass
class PhysiologicalMarkers:
    resting_heart_rate: int | None = None
    vo2_max: float | None = None
    hrv: dict | None = None


@dataclass
class BodyMetrics:
    weight: dict | None = None
    hydration: list[dict] | None = None


@dataclass
class RecoveryIndicator:
    date: str = ""
    sleep_total: float | None = None
    sleep_deep: float | None = None
    sleep_light: float | None = None
    sleep_rem: float | None = None
    sleep_awake: float | None = None
    sleep_overall_score: float | None = None
    sleep_deep_score: float | None = None
    sleep_rem_score: float | None = None
    restless_moments: int | None = None
    avg_overnight_hrv: float | None = None
    resting_heart_rate: int | None = None
    stress_max_level: int | None = None
    stress_avg_level: int | None = None


@dataclass
class TrainingStatus:
    vo2_max: dict | None = None
    acute_training_load: dict | None = None


@dataclass
class GarminData:
    user_profile: UserProfile | None = None
    daily_stats: list[DailyStats] | None = None
    recent_activities: list[Activity] | None = None
    physiological_markers: PhysiologicalMarkers | None = None
    body_metrics: BodyMetrics | None = None
    recovery_indicators: list[RecoveryIndicator] | None = None
    training_status: TrainingStatus | None = None
    vo2_max_history: dict | None = None
    training_load_history: list[dict] | None = None
    long_term_vo2_max_trend: dict | None = None
    long_term_training_load_trend: list[dict] | None = None
