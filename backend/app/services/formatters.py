"""Formatting utilities for converting raw DB values to human-friendly formats.

DB stores SI units (meters, seconds, m/s). These helpers convert to
display-ready values for the API layer and LLM context builder.
"""


def meters_to_km(meters: float | None, decimals: int = 1) -> float | None:
    """Convert meters to kilometers, rounded to `decimals` places."""
    if meters is None:
        return None
    return round(meters / 1000, decimals)


def seconds_to_duration(seconds: int | float | None) -> str | None:
    """Format seconds as 'H:MM:SS' or 'MM:SS'.

    Examples:
        2535  → '42:15'
        3661  → '1:01:01'
        59    → '0:59'
    """
    if seconds is None:
        return None
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def speed_to_pace(speed_m_per_s: float | None) -> str | None:
    """Convert m/s to pace as 'M:SS' (minutes:seconds per km).

    Examples:
        3.2  → '5:12'
        2.78 → '5:59'
    """
    if not speed_m_per_s or speed_m_per_s <= 0:
        return None
    seconds_per_km = 1000.0 / speed_m_per_s
    minutes = int(seconds_per_km // 60)
    secs = int(round(seconds_per_km % 60))
    if secs == 60:
        minutes += 1
        secs = 0
    return f"{minutes}:{secs:02d}"


def kmh_to_pace(speed_kmh: float | None) -> str | None:
    """Convert km/h to pace as 'M:SS' (minutes:seconds per km).

    Examples:
        11.5 → '5:13'
        12.0 → '5:00'
    """
    if not speed_kmh or speed_kmh <= 0:
        return None
    seconds_per_km = 3600.0 / speed_kmh
    minutes = int(seconds_per_km // 60)
    secs = int(round(seconds_per_km % 60))
    if secs == 60:
        minutes += 1
        secs = 0
    return f"{minutes}:{secs:02d}"
