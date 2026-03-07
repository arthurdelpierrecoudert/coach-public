"""
Regression test: race day placement must respect objective date weekday.

Scenario:
- Athlete prefers long run on Saturday.
- Objective (race) date is a Sunday.
- In race week, the Race session must land on Sunday regardless of long_run_day.

This test is DB/LLM-free: it exercises only deterministic scheduling helpers.
"""

from __future__ import annotations

from app.services.training_plan_generator_service import (
    Workout,
    WorkoutStep,
    _build_week_schedule,
    _day_of_week_from_iso,
)


def _names_for_day(planned_days: list[dict], day: str) -> list[str]:
    for row in planned_days:
        if row.get("day") == day:
            sessions = row.get("sessions") or []
            out: list[str] = []
            for s in sessions:
                name = (s.get("name") if isinstance(s, dict) else None) or ""
                out.append(str(name))
            return out
    return []


def main() -> None:
    athlete_profile = {
        "objective": {"date": "2026-03-08", "distance": "Half Marathon", "time": None, "total_ascent": None},
        "constraints": {
            "sessions_per_week": 3,
            "days_available": ["tuesday", "thursday", "saturday", "sunday"],
            "long_run_day": "saturday",
        },
    }

    race_day = _day_of_week_from_iso(athlete_profile["objective"]["date"])
    assert race_day == "sunday", f"expected objective race weekday sunday, got {race_day!r}"

    # Make long run longer than race to ensure we don't just pick "longest".
    long_run = Workout(
        name="Long run",
        description="Easy long run",
        sport="run",
        steps=[WorkoutStep(type="run", dist=24_000)],
    )
    race = Workout(
        name="Race",
        description="Goal race effort",
        sport="run",
        steps=[WorkoutStep(type="run", dist=21_097)],
    )
    easy = Workout(
        name="Easy run",
        description="Easy aerobic",
        sport="run",
        steps=[WorkoutStep(type="run", dist=8_000)],
    )

    planned_days_models, rest_days = _build_week_schedule(
        sessions=[long_run, race, easy],
        athlete_profile=athlete_profile,
        race_day=race_day,
    )

    planned_days = [d.model_dump(exclude_none=True) for d in planned_days_models]

    sunday_names = _names_for_day(planned_days, "sunday")
    assert "Race" in sunday_names, f"Race must be on Sunday; sunday sessions={sunday_names!r}"

    # Ensure this doesn't break long-run preference for non-race sessions.
    # We don't require Long run to be on Saturday in race week, but it must still be scheduled somewhere.
    all_names = [n for day in planned_days for n in _names_for_day(planned_days, day["day"])]
    assert "Long run" in all_names, "Long run session disappeared"
    assert "Easy run" in all_names, "Easy run session disappeared"

    # Sanity: rest_days should still be a subset of week days.
    assert all(d in {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"} for d in rest_days)

    print("OK: race week scheduling pins Race to objective weekday (Sunday).")


if __name__ == "__main__":
    main()

