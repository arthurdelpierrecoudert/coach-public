from __future__ import annotations


def running_activity_types(*, include_trail_running: bool) -> list[str]:
    """Return the list of activity_type values considered "running" in the app."""
    types = ["running"]
    if include_trail_running:
        types.append("trail_running")
    return types

