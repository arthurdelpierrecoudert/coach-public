"""Training plan generator service (Task 5.3).

Generates a training plan with two LLM calls:
- Call A: program structure (framework + week overviews for entire horizon)
- Call B: detailed sessions for weeks 1–4 only

Outputs are strictly validated with Pydantic, and generations are persisted to:
- `training_plans` (append-only history)
- `training_plan_state` (current plan pointer)

Design decisions (why this looks the way it does):

- Two-call architecture (A=framework, B=detail) is intentional:
  - Call A returns the full-horizon structure + per-week OVERVIEWS so the UI can show the whole plan.
  - Call B returns detailed sessions only for weeks 1–4 to control latency and token size.

- Framework weeks are "overview-only" (no `sessions` key):
  - This prevents the model from dumping session detail too early and keeps Call A small/reliable.
  - Detailed sessions are merged in deterministically for weeks 1–4; later weeks keep `sessions: []`.

- Strict validation with Pydantic + retries:
  - Large structured outputs are failure-prone (truncation / invalid JSON).
  - We validate Call A + Call B outputs strictly and retry once on schema violations.
  - We intentionally keep schemas compact (fewer fields, shorter strings) to reduce truncation risk.

- JSON enforcement via Responses API:
  - `text.format = json_object` is used so the model must output parseable JSON.
  - The input is prefixed with "json" because the API requires it when enforcing json_object output.

- Deterministic intensity definitions:
  - Intensity zones are built server-side from lactate threshold (when available) to reduce LLM output size
    and avoid repeated boilerplate across generations.

- Persistence maps onto the existing Phase-5-v1 DB schema:
  - The current `training_plans` table requires NOT NULL `step1_user_inputs` and `step2_fitness_assessment`.
  - For the redo, we persist `step1_user_inputs = athlete_profile` and `step2_fitness_assessment = training_evidence`.
  - `training_plan_state` is upserted by `user_id` to point to the latest generated plan (history preserved).
  - We persist compact, canonicalized JSON (see below) to reduce storage size and simplify diffs.

- Canonicalization (main optimization for repeats / step trees):
  - The model tends to emit lots of null keys (`r: null`, `steps: null`, `dist: null`, `hr_bpm: null`).
  - We strip all `None` fields from workout/session objects before returning and before persisting.
  - This keeps repeat blocks and targets compact and token-efficient.

Session format (compact, Garmin-like workout steps):
- duration in seconds → `dur`
- distance in meters → `dist`
- targets → `t`
- pace ranges stored as arrays in seconds/km internally: `t.pace = [low, high]`
- steps can have either a duration or a distance, but not both
- repeat blocks: `{ "type": "repeat", "r": 5, "steps": [...] }`
- workout `description` is required free text (e.g. "5x3min @ 5K pace")
- allowed targets are `t.pace` and/or `t.hr_bpm` (no RPE targets)

Example:
{
  "name": "VO2 Max Intervals",
  "description": "5x3min @ 5K pace",
  "sport": "run",
  "steps": [
    { "type": "warmup", "dur": 900, "t": { "pace": [315, 345] } },
    {
      "type": "repeat",
      "r": 5,
      "steps": [
        { "type": "interval", "dur": 180, "t": { "pace": [230, 240] } },
        { "type": "recovery", "dur": 120, "t": { "pace": [330, 360] } }
      ]
    },
    { "type": "cooldown", "dist": 2000, "t": { "pace": [330, 360] } }
  ]
}
"""


from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import uuid4
from time import perf_counter

from app.config import settings
from app.db.supabase_client import get_supabase
from app.services.training_plan_service import build_training_evidence_payload
from app.services.llm_pricing import compute_cost_usd, safe_extract_usage_tokens
from app.services.llm_telemetry import TelemetryCall, TelemetryRun

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

logger = logging.getLogger(__name__)

_PROMPT_VERSION = "training_plan_two_call_v1"
_OPENAI_TIMEOUT_SECONDS = 90.0

_openai_client: OpenAI | None = (
    OpenAI(api_key=settings.OPENAI_API_KEY, timeout=_OPENAI_TIMEOUT_SECONDS) if settings.OPENAI_API_KEY else None
)

DayOfWeek = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

_ORDERED_DAYS: list[DayOfWeek] = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]
_DAY_TO_IDX: dict[DayOfWeek, int] = {d: i for i, d in enumerate(_ORDERED_DAYS)}


def _day_of_week_from_iso(iso_date: str | None) -> DayOfWeek | None:
    """Parse YYYY-MM-DD (or ISO prefix) → canonical weekday label.

    Defensive: returns None on invalid/missing input.
    """
    if not iso_date or not isinstance(iso_date, str):
        return None
    raw = iso_date.strip()
    if not raw:
        return None
    try:
        d = date.fromisoformat(raw[:10])
        # Python: Monday=0..Sunday=6 matches _ORDERED_DAYS order.
        return _ORDERED_DAYS[d.weekday()]
    except Exception:
        return None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _safe_json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

def _compact_dump(obj: Any) -> Any:
    """Dump Pydantic models without null noise (token-optimized).

    We deliberately exclude None fields so step trees remain compact:
    - no `"r": null`, `"steps": null`, `"dur": null`, `"dist": null`
    - no `"hr_bpm": null` when only pace is present, etc.
    """
    if isinstance(obj, BaseModel):
        return obj.model_dump(exclude_none=True)
    if isinstance(obj, list):
        return [_compact_dump(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _compact_dump(v) for k, v in obj.items() if v is not None}
    return obj


def _extract_json_object(text: str) -> dict | None:
    """Extract the first JSON object from model output (defensive)."""
    if not text:
        return None
    s = text.strip()
    if s.startswith("{") and s.endswith("}"):
        try:
            val = json.loads(s)
            return val if isinstance(val, dict) else None
        except Exception:
            pass
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end < 0 or end <= start:
        return None
    candidate = s[start : end + 1]
    try:
        val = json.loads(candidate)
        return val if isinstance(val, dict) else None
    except Exception:
        return None


def _normalize_day(value: Any) -> DayOfWeek | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    if v in set(_ORDERED_DAYS):
        return v  # type: ignore[return-value]
    return None


class Phase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    start_week: int = Field(ge=1, le=60)
    end_week: int = Field(ge=1, le=60)
    objective: str = Field(min_length=1, max_length=280)
    is_cutback: bool = False
    is_race_week: bool = False


class MacroStructure(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: str = Field(min_length=8, max_length=32, description="ISO date YYYY-MM-DD")
    end_date: str = Field(min_length=8, max_length=32, description="ISO date YYYY-MM-DD")
    total_weeks: int = Field(ge=4, le=60)
    phases: list[Phase] = Field(min_length=1)


class RangeKm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min: float = Field(ge=0, le=400)
    max: float = Field(ge=0, le=400)


class TrainingBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    objective: str = Field(min_length=1, max_length=280)
    start_week: int = Field(ge=1, le=60)
    duration_weeks: int = Field(ge=1, le=12)
    weekly_volume_range_km: RangeKm
    long_run_range_km: RangeKm
    intensity_focus: str = Field(min_length=1, max_length=200)
    progression_logic: str = Field(min_length=1, max_length=280)


class IntensityZone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    definition: str = Field(min_length=1, max_length=140)
    # Optional structured data for UI (deterministic, added server-side).
    # Stored as seconds/km range [min, max] where min <= max.
    pace_seconds_per_km_range: list[float] | None = Field(default=None, min_length=2, max_length=2)


class IntensityDefinitions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Literal["heart_rate", "pace", "mixed"]
    zones: list[IntensityZone] = Field(min_length=3, max_length=8)
    notes: str | None = Field(default=None, max_length=280)
    lt_pace_seconds_per_km: float | None = Field(default=None, ge=120, le=1200)


class IntensityDistribution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    easy_pct: float = Field(ge=0, le=100)
    moderate_pct: float = Field(ge=0, le=100)
    hard_pct: float = Field(ge=0, le=100)


class SessionSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_type: Literal["warmup", "main_set", "recovery", "cooldown", "drills", "strides", "other"]
    repetitions: int | None = Field(default=None, ge=1, le=50)
    duration_minutes: int | None = Field(default=None, ge=0, le=300)
    distance_km: float | None = Field(default=None, ge=0, le=60)
    target: str | None = Field(default=None, max_length=40)


class WorkoutTarget(BaseModel):
    """Compact targets; pace is seconds/km ranges."""

    model_config = ConfigDict(extra="forbid")

    pace: list[int] | None = Field(default=None, min_length=2, max_length=2, description="[low, high] seconds/km")
    hr_bpm: list[int] | None = Field(default=None, min_length=2, max_length=2, description="[low, high] bpm")


class WorkoutStep(BaseModel):
    """Workout step tree (Garmin-like), compact keys.

    - `dur`: seconds (int)
    - `dist`: meters (int)
    - `t`: target object (pace/hr/rpe ranges)
    - `repeat`: nested `steps` repeated `r` times
    """

    model_config = ConfigDict(extra="forbid")

    # Accept "run" as a synonym for a steady main step (model often emits it).
    type: Literal[
        "warmup",
        "run",
        "main",
        "interval",
        "recovery",
        "cooldown",
        "drills",
        "strides",
        "repeat",
        "other",
    ]
    dur: int | None = Field(default=None, ge=1, le=6 * 3600)
    dist: int | None = Field(default=None, ge=1, le=200_000)
    t: WorkoutTarget | None = None
    r: int | None = Field(default=None, ge=1, le=50)
    steps: list["WorkoutStep"] | None = Field(default=None, max_length=12)

    @model_validator(mode="after")
    def _validate_shape(self) -> "WorkoutStep":
        has_dur = self.dur is not None
        has_dist = self.dist is not None
        if has_dur and has_dist:
            raise ValueError("step cannot set both dur and dist")

        if self.type == "repeat":
            if self.r is None or not self.steps:
                raise ValueError("repeat step requires r and nested steps")
            if has_dur or has_dist:
                raise ValueError("repeat step must not set dur/dist")
        else:
            if self.r is not None or self.steps is not None:
                # Only repeat blocks can have r/steps.
                raise ValueError("non-repeat step must not include r/steps")

        return self


WorkoutStep.model_rebuild()


class Workout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    # Free-text, human-readable session prescription (e.g. "5x3min @ 5K pace").
    description: str = Field(min_length=1, max_length=200)
    sport: Literal["run"]
    steps: list[WorkoutStep] = Field(min_length=1, max_length=24)


class PlannedDay(BaseModel):
    """A scheduled day in the training week (deterministic, post-LLM)."""

    model_config = ConfigDict(extra="forbid")

    day: DayOfWeek
    sessions: list[Workout] = Field(default_factory=list, max_length=14)


class WeekSessions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week_number: int = Field(ge=1, le=60)
    sessions: list[Workout] = Field(default_factory=list, max_length=14)


class WeekOverview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week_number: int = Field(ge=1, le=60)
    phase: str = Field(min_length=1, max_length=60)
    week_objective: str = Field(
        min_length=1,
        max_length=240,
        description="1–2 short sentences: what the week focuses on and the main benefit/adaptation it should drive",
    )
    is_cutback_week: bool = False
    is_race_week: bool = False
    total_volume_km: float = Field(ge=0, le=400)
    sessions_count: int = Field(ge=0, le=14)
    rest_days: list[DayOfWeek] = Field(default_factory=list, max_length=7)
    intensity_distribution: IntensityDistribution
    long_run_distance_km: float = Field(ge=0, le=100)
    key_workouts: list[str] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def _validate_week_numbers(self) -> "WeekOverview":
        # Defensive: long run shouldn't exceed weekly volume.
        if self.long_run_distance_km > self.total_volume_km and self.total_volume_km > 0:
            raise ValueError("long_run_distance_km must be <= total_volume_km")
        return self


class WeekPlan(WeekOverview):
    model_config = ConfigDict(extra="forbid")

    sessions: list[Workout] = Field(default_factory=list, max_length=14)
    planned_days: list[PlannedDay] = Field(default_factory=list, max_length=7)


class TrainingPlanFramework(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default="training_plan_framework_v1")
    macro: MacroStructure
    blocks: list[TrainingBlock] = Field(default_factory=list)
    weeks: list[WeekOverview] = Field(min_length=4)
    plan_rationale: str = Field(
        min_length=1,
        max_length=900,
        description="Coach-style rationale explaining why the plan is structured this way (key decisions + intended adaptations)",
    )
    cross_training_integration_notes: str | None = Field(default=None, max_length=400)


class Weeks1to4Sessions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default="training_plan_sessions_1_4_v1")
    weeks: list[WeekSessions] = Field(min_length=1, max_length=4)


class TrainingPlanOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default="training_plan_output_v1")
    macro: MacroStructure
    blocks: list[TrainingBlock] = Field(default_factory=list)
    weeks: list[WeekPlan] = Field(min_length=4)
    intensity_definitions: IntensityDefinitions
    plan_rationale: str = Field(min_length=1, max_length=900)
    cross_training_integration_notes: str | None = None


def _sum_workout_steps(steps: list[WorkoutStep] | None) -> tuple[int, int]:
    """Return (dur_sec, dist_m) totals including repeat blocks."""
    dur_sec = 0
    dist_m = 0
    for step in steps or []:
        if step.type == "repeat":
            reps = max(1, int(step.r or 1))
            inner_dur, inner_dist = _sum_workout_steps(step.steps or [])
            dur_sec += inner_dur * reps
            dist_m += inner_dist * reps
            continue
        if isinstance(step.dur, int):
            dur_sec += max(0, step.dur)
        if isinstance(step.dist, int):
            dist_m += max(0, step.dist)
    return dur_sec, dist_m


def _preferred_long_run_day(*, allowed_days: list[DayOfWeek]) -> DayOfWeek:
    allowed_set = set(allowed_days)
    if "sunday" in allowed_set:
        return "sunday"
    if "saturday" in allowed_set:
        return "saturday"
    # Fall back to the latest day in the week that is allowed.
    for d in reversed(_ORDERED_DAYS):
        if d in allowed_set:
            return d
    return "monday"


def _build_week_schedule(
    *,
    sessions: list[Workout],
    athlete_profile: dict,
    race_day: DayOfWeek | None = None,
) -> tuple[list[PlannedDay], list[DayOfWeek]]:
    constraints = athlete_profile.get("constraints") if isinstance(athlete_profile, dict) else None
    constraints = constraints if isinstance(constraints, dict) else {}

    days_available_raw = constraints.get("days_available")
    days_available: list[DayOfWeek] | None = None
    if isinstance(days_available_raw, list):
        cleaned = [d for d in (_normalize_day(x) for x in days_available_raw) if d]
        if cleaned:
            # Preserve canonical week order (Mon..Sun), not user input order.
            days_available = [d for d in _ORDERED_DAYS if d in set(cleaned)]

    allowed_days = days_available or list(_ORDERED_DAYS)
    allowed_set = set(allowed_days)

    long_run_day = _normalize_day(constraints.get("long_run_day"))
    if long_run_day is not None and long_run_day not in allowed_set:
        long_run_day = None

    schedule_map: dict[DayOfWeek, list[Workout]] = {d: [] for d in _ORDERED_DAYS}

    if not sessions:
        planned = [PlannedDay(day=d, sessions=[]) for d in _ORDERED_DAYS]
        return planned, list(_ORDERED_DAYS)

    # Choose a "long run" workout deterministically: max distance, then max duration.
    totals: list[tuple[int, int, int]] = []
    # (idx, dist_m, dur_sec)
    for idx, s in enumerate(sessions):
        dur, dist = _sum_workout_steps(s.steps)
        totals.append((idx, dist, dur))
    long_idx, *_ = max(totals, key=lambda t: (t[1], t[2], -t[0]))

    # Race week override: always place the race-like session on the actual objective weekday,
    # regardless of the athlete's preferred long_run_day.
    anchor_idx = long_idx
    anchor_day = long_run_day or _preferred_long_run_day(allowed_days=allowed_days)
    if race_day is not None:
        # Prefer a workout explicitly labeled as a race if present; else fall back to the longest.
        race_idx: int | None = None
        for idx, s in enumerate(sessions):
            name = (s.name or "").strip().lower()
            desc = (s.description or "").strip().lower()
            if "race" in name or "race" in desc:
                race_idx = idx
                break
        anchor_idx = race_idx if race_idx is not None else long_idx
        anchor_day = race_day

    schedule_map[anchor_day].append(sessions[anchor_idx])

    remaining = [s for i, s in enumerate(sessions) if i != anchor_idx]

    other_days = [d for d in _ORDERED_DAYS if d in allowed_set and d != anchor_day]
    # Spread a bit by taking evens then odds (prevents clumping Mon/Tue...).
    day_slots = other_days[::2] + other_days[1::2]
    if not day_slots:
        day_slots = [anchor_day]

    slot_idx = 0
    for s in remaining:
        day = day_slots[slot_idx % len(day_slots)]
        schedule_map[day].append(s)
        slot_idx += 1

    planned_days = [PlannedDay(day=d, sessions=schedule_map[d]) for d in _ORDERED_DAYS]
    rest_days = [d for d in _ORDERED_DAYS if len(schedule_map[d]) == 0]
    return planned_days, rest_days


def _call_llm_json(
    *,
    model: str,
    instructions: str,
    input_payload: dict,
    max_output_tokens: int,
    telemetry: TelemetryRun | None = None,
    call_name: str = "plan_framework",
) -> tuple[str, dict | None]:
    if _openai_client is None:
        raise RuntimeError("OpenAI client not configured (missing OPENAI_API_KEY)")
    t0 = perf_counter()
    try:
        resp = _openai_client.responses.create(
            model=model,
            instructions=instructions,
            # API requires the input to mention "json" when enforcing json_object output.
            input="json\n" + _safe_json_dumps(input_payload),
            reasoning={"effort": "low"},
            # Enforce valid JSON output (no markdown / no prose).
            text={"format": {"type": "json_object"}},
            max_output_tokens=max_output_tokens,
        )
    except Exception as e:
        if telemetry is not None:
            latency_ms = int(round((perf_counter() - t0) * 1000))
            telemetry.add_call(
                TelemetryCall(
                    call_name=call_name,  # type: ignore[arg-type]
                    model=model,
                    prompt_version=_PROMPT_VERSION,
                    pricing_version=telemetry.pricing_version,
                    latency_ms=latency_ms,
                    ok=False,
                    error_type=type(e).__name__,
                    error_message=str(e),
                )
            )
            telemetry.mark_failure(error_type=type(e).__name__, error_message=str(e))
        raise

    latency_ms = int(round((perf_counter() - t0) * 1000))
    in_tok, out_tok, tot_tok = safe_extract_usage_tokens(resp)
    cost = compute_cost_usd(model=model, input_tokens=in_tok, output_tokens=out_tok)
    if telemetry is not None:
        telemetry.add_call(
            TelemetryCall(
                call_name=call_name,  # type: ignore[arg-type]
                model=model,
                prompt_version=_PROMPT_VERSION,
                pricing_version=telemetry.pricing_version,
                latency_ms=latency_ms,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                cost_usd=cost,
                ok=True,
            )
        )
    text = (resp.output_text or "").strip()
    return text, _extract_json_object(text)


def _framework_system_prompt() -> str:
    return "\n".join(
        [
            "You are generating a running training plan framework.",
            "Output ONLY valid JSON (no markdown, no prose).",
            "CRITICAL: Your output MUST match this schema exactly (no extra keys):",
            "{",
            '  "schema_version": "training_plan_framework_v1",',
            '  "macro": { "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD", "total_weeks": 4-60,',
            '            "phases": [{"name": string, "start_week": int, "end_week": int, "objective": string, "is_cutback": bool, "is_race_week": bool}, ...] },',
            '  "blocks": [],',
            '  "weeks": [',
            "    {",
            '      "week_number": int, "phase": string, "is_cutback_week": bool, "is_race_week": bool,',
            '      "week_objective": string,',
            '      "total_volume_km": float, "sessions_count": int, "rest_days": ["monday"|...],',
            '      "intensity_distribution": {"easy_pct": float, "moderate_pct": float, "hard_pct": float},',
            '      "long_run_distance_km": float, "key_workouts": [string, ...]',
            "    }, ...",
            "  ],",
            '  "plan_rationale": string,',
            '  "cross_training_integration_notes": string|null',
            "}",
            "RULES:",
            "- weeks MUST have length == macro.total_weeks.",
            "- weeks MUST be OVERVIEWS ONLY: do NOT include per-session details and do NOT include a 'sessions' key.",
            "- Keep blocks as an empty list to minimize output size.",
            "- total_volume_km and long_run_distance_km MUST be numbers for every week (never null).",
            "- week_objective MUST be 1–2 short sentences: (1) the objective/focus for the week, (2) the main benefit/adaptation it should bring.",
            "- week_objective MUST be <=240 characters (be concrete; no fluff).",
            "- plan_rationale MUST be written like a running coach speaking directly to the athlete (use 'I' voice).",
            "- plan_rationale MUST emphasize the WHY behind the structure: why the starting volume, why the long run progression, why the intensity split, and why cutbacks/taper/race-week choices (if present).",
            "- plan_rationale MUST reference the input evidence/constraints when relevant (days available, sessions/week, recent volume/long run, race date/distance). Do not invent details.",
            "- plan_rationale MUST be <=900 characters. It can use 2–5 short sentences and may include line breaks.",
            "- Keep other strings short (<120 chars).",
            "- Use only data provided in the input; do not invent races/metrics.",
            "- macro.start_date MUST equal athlete_profile.objective.plan_start_date (provided in the input).",
            "- macro.end_date MUST equal athlete_profile.objective.date (provided in the input).",
            "- macro.total_weeks MUST match the calendar span from start_date to end_date (inclusive): total_weeks = floor((end_date-start_date)/7)+1.",
            "- If athlete_profile.constraints.custom_text is provided, treat it as a HARD constraint and reflect it in scheduling (rest_days, sessions_count) and progression.",
        ]
    )


def _deterministic_intensity_definitions(*, lactate_threshold: dict | None) -> IntensityDefinitions:
    """Build deterministic zone definitions for UI.

    Preference:
    - If LT pace (seconds/km) is available, emit pace zones (Z1..Z5) as ranges.
    - Else if LTHR is available, emit HR zones (Z1..Z5) anchored to LTHR.
    - Else emit a small mixed (RPE-style) fallback.
    """

    def _format_pace_seconds(seconds_per_km: float) -> str:
        s = max(0, int(round(seconds_per_km)))
        m = s // 60
        sec = s % 60
        return f"{m}:{sec:02d}"

    lt = lactate_threshold or {}
    lthr = lt.get("hr_bpm")
    lt_pace_s = lt.get("pace_seconds_per_km")
    lt_pace_label = lt.get("pace")

    try:
        lt_pace_s = float(lt_pace_s) if lt_pace_s is not None else None
    except (TypeError, ValueError):
        lt_pace_s = None

    if isinstance(lt_pace_s, float) and lt_pace_s > 0:
        # Zone definitions relative to lactate threshold pace:
        # Z1: 20–30% slower, Z2: 10–20% slower, Z3: 5–10% slower,
        # Z4: ±5%, Z5: 5–10% faster.
        multipliers: list[tuple[str, tuple[float, float]]] = [
            ("Z1", (1.20, 1.30)),
            ("Z2", (1.10, 1.20)),
            ("Z3", (1.05, 1.10)),
            ("Z4 (LT)", (0.95, 1.05)),
            ("Z5", (0.90, 0.95)),
        ]
        zones: list[IntensityZone] = []
        for name, (a, b) in multipliers:
            lo = min(a, b) * lt_pace_s
            hi = max(a, b) * lt_pace_s
            # Ensure structured range is min..max (seconds/km).
            pace_range = [round(min(lo, hi), 1), round(max(lo, hi), 1)]
            definition = f"{_format_pace_seconds(pace_range[0])}–{_format_pace_seconds(pace_range[1])}/km"
            zones.append(IntensityZone(name=name, definition=definition, pace_seconds_per_km_range=pace_range))

        notes = f"Anchored to LT pace={_format_pace_seconds(lt_pace_s)}/km."
        if isinstance(lthr, (int, float)) and lthr:
            notes = notes + f" LTHR={int(lthr)} bpm."
        elif isinstance(lt_pace_label, str) and lt_pace_label.strip():
            # Preserve original Garmin-provided LT pace label if present.
            notes = notes + f" (Garmin LT pace {lt_pace_label.strip()}/km)"

        return IntensityDefinitions(
            method="pace",
            zones=zones,
            notes=notes,
            lt_pace_seconds_per_km=round(float(lt_pace_s), 1),
        )

    if isinstance(lthr, (int, float)) and lthr > 0:
        z1 = int(round(lthr * 0.80))
        z2 = int(round(lthr * 0.88))
        z3 = int(round(lthr * 0.95))
        z4 = int(round(lthr * 1.02))
        notes = f"Anchored to LTHR={int(lthr)} bpm" + (f" and LT pace={lt_pace_label}." if lt_pace_label else ".")
        zones = [
            IntensityZone(name="Z1", definition=f"<{z1} bpm"),
            IntensityZone(name="Z2", definition=f"{z1}–{z2} bpm"),
            IntensityZone(name="Z3", definition=f"{z2}–{z3} bpm"),
            IntensityZone(name="Z4 (LT)", definition=f"{z3}–{z4} bpm"),
            IntensityZone(name="Z5", definition=f">{z4} bpm"),
        ]
        return IntensityDefinitions(method="heart_rate", zones=zones, notes=notes)

    # Null-safe fallback: generic RPE-style zones
    zones = [
        IntensityZone(name="Easy", definition="Conversational effort"),
        IntensityZone(name="Steady", definition="Comfortably hard"),
        IntensityZone(name="Hard", definition="Very hard intervals"),
    ]
    return IntensityDefinitions(method="mixed", zones=zones, notes="No lactate threshold HR available.")


def _sessions_system_prompt() -> str:
    return "\n".join(
        [
            "You are generating detailed Garmin-like running workout sessions for the requested weeks only.",
            "Output ONLY valid JSON (no markdown, no prose).",
            "Use this compact workout structure (keys are intentionally short):",
            "- dur = duration in seconds (int)",
            "- dist = distance in meters (int)",
            "- pace targets use seconds/km internally: t.pace = [low, high]",
            "- targets may only be: t.pace or t.hr_bpm (do NOT use rpe)",
            "- repeat blocks: {type:\"repeat\", r:<int>, steps:[...] }",
            "A step can have dur OR dist (not both). Repeat steps have no dur/dist.",
            "IMPORTANT: Omit any key entirely if it would be null. Do NOT include lots of nulls.",
            "CRITICAL: Your output MUST match this schema exactly (no extra keys):",
            "{",
            '  "schema_version": "training_plan_sessions_1_4_v1",',
            '  "weeks": [',
            "    {",
            '      "week_number": 1-60,',
            '      "sessions": [',
            "        {",
            '          "name": string,',
            '          "description": string (required free text like "5x3min @ 5K pace"),',
            '          "sport": "run",',
            '          "steps": [',
            '            {"type": "warmup"|"run"|"interval"|"recovery"|"cooldown"|"strides"|"repeat", "dur": int, "dist": int, "t": {"pace":[int,int]}|{"hr_bpm":[int,int]}, "r": int, "steps": [...]},',
            "            ...",
            "          ]",
            "        }, ...",
            "      ]",
            "    }, ...",
            "  ]",
            "}",
            "RULES:",
            "- Return weeks only for the requested range (provided in the input as `weeks`).",
            "- Respect framework sessions_count and rest_days for each week.",
            "- Keep output SMALL: per workout use <=3 top-level steps; only use repeat blocks for intervals.",
            "- Description MUST be present and non-empty for every workout; keep it short and concrete.",
            "- Prefer pace targets only for hard work; easy runs can omit t or use a broad pace range.",
            "- If athlete_profile.constraints.custom_text is provided in the input, treat it as a HARD constraint when selecting workout types, surfaces, hills, and scheduling.",
        ]
    )


def generate_and_persist_training_plan(
    user_id: str,
    *,
    telemetry: TelemetryRun | None = None,
    evidence_payload_override: dict | None = None,
    persist: bool = True,
) -> dict:
    """Generate a plan (2 calls), validate, persist (optional), and return {plan_id, training_plan_output}."""
    user_id = user_id or settings.DEFAULT_USER_ID
    if telemetry is not None and not telemetry.prompt_version:
        telemetry.prompt_version = _PROMPT_VERSION

    evidence_payload = evidence_payload_override or build_training_evidence_payload(user_id)
    athlete_profile = evidence_payload.get("athlete_profile") or {}
    insufficient = evidence_payload.get("insufficient_data") or {}
    objective = athlete_profile.get("objective") if isinstance(athlete_profile, dict) else None
    objective = objective if isinstance(objective, dict) else {}
    race_name = str(objective.get("race_name") or "").strip()

    plan_start_date_raw = str(objective.get("plan_start_date") or "").strip()
    race_date_raw = str(objective.get("date") or "").strip()
    if not plan_start_date_raw:
        raise ValueError("Objective plan_start_date is missing. Set a training plan start date (Monday) before generating.")
    if not race_date_raw:
        raise ValueError("Objective date is missing. Set a race date before generating.")
    try:
        plan_start_d = date.fromisoformat(plan_start_date_raw[:10])
    except Exception:
        raise ValueError("Invalid training plan start date. Use YYYY-MM-DD.")
    try:
        race_d = date.fromisoformat(race_date_raw[:10])
    except Exception:
        raise ValueError("Invalid race date. Use YYYY-MM-DD.")
    if plan_start_d.weekday() != 0:
        raise ValueError("Training plan start date must be a Monday.")
    if plan_start_d > race_d:
        raise ValueError("Training plan start date must be on or before the race date.")

    # LLM must not see race_name: it's display-only metadata applied after generation.
    athlete_profile_llm = athlete_profile if isinstance(athlete_profile, dict) else {}
    if isinstance(athlete_profile_llm, dict):
        obj_llm = athlete_profile_llm.get("objective")
        obj_llm = obj_llm if isinstance(obj_llm, dict) else {}
        obj_llm = dict(obj_llm)
        obj_llm.pop("race_name", None)
        athlete_profile_llm = dict(athlete_profile_llm)
        athlete_profile_llm["objective"] = obj_llm
    objective_race_day = _day_of_week_from_iso(objective.get("date"))

    if insufficient.get("missing_athlete_profile"):
        raise ValueError("Athlete profile is missing. Create it before generating a plan.")
    if not (athlete_profile.get("objective") and isinstance(athlete_profile.get("objective"), dict)):
        raise ValueError("Athlete profile objective is missing. Set objective (date, distance, time?) before generating.")

    # Compact LLM inputs
    llm_input = {
        "athlete_profile": athlete_profile_llm,
        "training_evidence": evidence_payload.get("training_evidence") or {},
        "insufficient_data": insufficient,
    }

    model = "gpt-5.2"
    generated_at = _utc_now_iso()

    # Call A — framework
    framework: TrainingPlanFramework | None = None
    a_text: str | None = None
    a_json: dict | None = None
    for attempt in (1, 2):
        a_text, a_json = _call_llm_json(
            model=model,
            instructions=_framework_system_prompt()
            + (
                "\nRETRY_NOTE: Previous output violated schema. Ensure total_volume_km and long_run_distance_km are numbers (never null)."
                if attempt == 2
                else ""
            ),
            input_payload={"schema": "TrainingPlanFramework", "input": llm_input},
            max_output_tokens=5200,
            telemetry=telemetry,
            call_name="plan_framework",
        )
        if not a_json:
            logger.error("Call A returned non-JSON output (attempt %d): %s", attempt, (a_text or "")[:2000])
            if attempt == 2:
                raise RuntimeError("Call A returned non-JSON output")
            continue
        try:
            framework = TrainingPlanFramework.model_validate(a_json)
            break
        except ValidationError as e:
            logger.error("Call A validation failed (attempt %d): %s raw=%s", attempt, e, a_text)
            if attempt == 2:
                raise

    assert framework is not None

    # Enforce macro dates deterministically (avoid model drift).
    if str(framework.macro.start_date or "")[:10] != plan_start_date_raw[:10]:
        raise ValueError("Framework start_date mismatch: must equal objective.plan_start_date")
    if str(framework.macro.end_date or "")[:10] != race_date_raw[:10]:
        raise ValueError("Framework end_date mismatch: must equal objective.date")

    expected_total_weeks = (race_d - plan_start_d).days // 7 + 1
    if int(framework.macro.total_weeks) != int(expected_total_weeks):
        raise ValueError(
            f"Framework total_weeks mismatch: got {framework.macro.total_weeks} expected {expected_total_weeks}"
        )

    total_weeks = framework.macro.total_weeks
    if len(framework.weeks) != total_weeks:
        raise ValueError(f"Framework weeks length mismatch: got {len(framework.weeks)} expected {total_weeks}")

    intensity_definitions = _deterministic_intensity_definitions(
        lactate_threshold=(evidence_payload.get("training_evidence") or {}).get("garmin_performance_metrics", {}).get("lactate_threshold")
    )

    # Call B — sessions for all weeks, generated in 4-week chunks (retry once per chunk on schema violations)
    b_text: str | None = None
    b_json: dict | None = None
    detail_by_week: dict[int, WeekSessions] = {}
    chunk_size = 4
    for start_week in range(1, total_weeks + 1, chunk_size):
        requested_weeks = list(range(start_week, min(start_week + chunk_size, total_weeks + 1)))
        requested_set = set(requested_weeks)

        sessions_chunk: Weeks1to4Sessions | None = None
        for attempt in (1, 2):
            b_text, b_json = _call_llm_json(
                model=model,
                instructions=_sessions_system_prompt()
                + (
                    "\nRETRY_NOTE: Previous output violated schema. Ensure every workout has a non-null, non-empty description string."
                    if attempt == 2
                    else ""
                ),
                input_payload={
                    "schema": "Weeks1to4Sessions",
                    "framework": framework.model_dump(),
                    "input": llm_input,
                    "weeks": requested_weeks,
                },
                max_output_tokens=6000,
                telemetry=telemetry,
                call_name="plan_sessions_chunk",
            )
            if not b_json:
                logger.error(
                    "Call B returned non-JSON output (weeks %s attempt %d): %s",
                    requested_weeks,
                    attempt,
                    (b_text or "")[:2000],
                )
                if attempt == 2:
                    raise RuntimeError("Call B returned non-JSON output")
                continue
            try:
                sessions_chunk = Weeks1to4Sessions.model_validate(b_json)
                returned_weeks = [w.week_number for w in sessions_chunk.weeks]
                returned_set = set(returned_weeks)
                if returned_set != requested_set:
                    raise ValueError(
                        f"Call B must return exactly requested weeks {requested_weeks}; got {sorted(returned_set)}"
                    )
                break
            except (ValidationError, ValueError) as e:
                logger.error(
                    "Call B validation failed (weeks %s attempt %d): %s raw=%s",
                    requested_weeks,
                    attempt,
                    e,
                    b_text,
                )
                if attempt == 2:
                    raise

        assert sessions_chunk is not None
        for w in sessions_chunk.weeks:
            if w.week_number in detail_by_week:
                raise ValueError(f"Duplicate week returned by Call B: {w.week_number}")
            if w.week_number < 1 or w.week_number > total_weeks:
                raise ValueError(f"Call B returned out-of-range week_number: {w.week_number}")
            detail_by_week[w.week_number] = w

    missing_weeks = [wn for wn in range(1, total_weeks + 1) if wn not in detail_by_week]
    if missing_weeks:
        raise ValueError(f"Call B missing detailed sessions for weeks: {missing_weeks}")

    merged_weeks: list[WeekPlan] = []
    for w in framework.weeks:
        if w.week_number in detail_by_week:
            detailed = detail_by_week[w.week_number]
            sessions = detailed.sessions or []
            if w.sessions_count != len(sessions):
                raise ValueError(
                    f"Week {w.week_number} sessions_count mismatch: overview={w.sessions_count} detail={len(sessions)}"
                )
            planned_days, rest_days = _build_week_schedule(
                sessions=sessions,
                athlete_profile=athlete_profile,
                race_day=(objective_race_day if w.is_race_week else None),
            )
            # Post-process: apply optional race_name only at the end (display/naming only).
            if w.is_race_week and race_name:
                dist = str(objective.get("distance") or "").strip()
                dl = dist.lower()
                if "half" in dl:
                    dist_label = "21.1K"
                elif "marathon" in dl:
                    dist_label = "42.2K"
                elif "10" in dl:
                    dist_label = "10K"
                elif "5" in dl:
                    dist_label = "5K"
                else:
                    dist_label = dist
                race_label = f"{race_name} ({dist_label})"
                # Rename the race-like session.
                # Prefer one containing "race" in name/description; else fall back to the longest workout
                # (distance first, then duration) to ensure deterministic naming even when the model omits "race".
                race_idx: int | None = None
                for idx, s in enumerate(sessions):
                    nm = (s.name or "").strip().lower()
                    desc = (s.description or "").strip().lower()
                    if "race" in nm or "race" in desc:
                        race_idx = idx
                        break
                if race_idx is None and sessions:
                    totals: list[tuple[int, int, int]] = []
                    for idx, s in enumerate(sessions):
                        dur, dist_m = _sum_workout_steps(s.steps)
                        totals.append((idx, dist_m, dur))
                    race_idx = max(totals, key=lambda t: (t[1], t[2], -t[0]))[0]
                if race_idx is not None and 0 <= int(race_idx) < len(sessions):
                    sessions[int(race_idx)].name = race_label

                # Update key_workouts label if it includes a race marker.
                key_workouts = list(w.key_workouts or [])
                updated_keys: list[str] = []
                for k in key_workouts:
                    ks = str(k or "")
                    if "race" in ks.strip().lower():
                        updated_keys.append(race_label)
                    else:
                        updated_keys.append(ks)
                # Ensure the race label is visible even when the model doesn't say "race".
                updated_keys.append(race_label)
                # Ensure deterministic: de-dup while preserving order.
                seen: set[str] = set()
                deduped: list[str] = []
                for k in updated_keys:
                    kk = k.strip()
                    if not kk:
                        continue
                    if kk in seen:
                        continue
                    seen.add(kk)
                    deduped.append(kk)
                w_dict = w.model_dump()
                w_dict["key_workouts"] = deduped[:6]
            else:
                w_dict = w.model_dump()
            merged = WeekPlan.model_validate(
                {
                    **w_dict,
                    "sessions": [_compact_dump(s) for s in sessions],
                    # Override rest_days to match actual schedule (and user constraints).
                    "rest_days": rest_days,
                    "planned_days": [_compact_dump(d) for d in planned_days],
                }
            )
            merged_weeks.append(merged)
        else:
            # Keep overview; ensure sessions empty for later weeks.
            planned_days, rest_days = _build_week_schedule(sessions=[], athlete_profile=athlete_profile)
            merged_weeks.append(
                WeekPlan.model_validate(
                    {**w.model_dump(), "sessions": [], "rest_days": rest_days, "planned_days": [_compact_dump(d) for d in planned_days]}
                )
            )

    final_output = TrainingPlanOutput(
        macro=framework.macro,
        blocks=framework.blocks,
        weeks=merged_weeks,
        intensity_definitions=intensity_definitions,
        plan_rationale=framework.plan_rationale,
        cross_training_integration_notes=framework.cross_training_integration_notes,
    )

    plan_id = str(uuid4())
    if not persist:
        return {"plan_id": plan_id, "training_plan_output": _compact_dump(final_output)}

    # Persist
    sb = get_supabase()

    source_data_snapshot = {
        "athlete_profile_snapshot": athlete_profile,
        "evidence_time_ranges": (evidence_payload.get("training_evidence") or {}).get("time_ranges") or {},
        "insufficient_data": insufficient,
        "generated_at": generated_at,
    }
    llm_metadata = {
        "prompt_version": _PROMPT_VERSION,
        "generated_at": generated_at,
        "model": model,
        "call_a": {"output": a_json},
        "call_b": {"output": b_json},
    }

    try:
        sb.table("training_plans").insert(
            {
                "id": plan_id,
                "user_id": user_id,
                "created_at": generated_at,
                # Existing schema (Phase 5 v1) uses these NOT NULL fields.
                # Map them to the new Phase 5 redo inputs deterministically.
                "step1_user_inputs": athlete_profile,
                "step2_fitness_assessment": evidence_payload.get("training_evidence") or {},
                "source_data_snapshot": source_data_snapshot,
                "training_plan_output": _compact_dump(final_output),
                "llm_metadata": llm_metadata,
            }
        ).execute()
    except Exception as e:
        logger.error("Failed to insert training_plans row for %s: %s", user_id, e)
        raise

    try:
        sb.table("training_plan_state").upsert(
            {"user_id": user_id, "current_plan_id": plan_id, "updated_at": generated_at},
            on_conflict="user_id",
        ).execute()
    except Exception as e:
        logger.error("Failed to upsert training_plan_state for %s: %s", user_id, e)
        raise

    # Post-step: refresh deterministic race-time predictions so the UI can show an objective prediction
    # immediately after plan generation.
    try:
        from app.services.race_time_prediction_service import upsert_race_time_predictions

        upsert_race_time_predictions(user_id=user_id)
    except Exception as e:
        # Plan generation should still succeed even if predictions fail (schema missing, no data, etc.).
        logger.warning("Post-plan prediction refresh failed for %s: %s", user_id, e)

    return {"plan_id": plan_id, "training_plan_output": _compact_dump(final_output)}

