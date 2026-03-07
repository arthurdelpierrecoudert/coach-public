from typing import Any


def _to_float(v: Any) -> float | None:
    """Safely convert to float. Returns None for None, booleans, or unconvertible values."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except Exception:
        return None


def _to_int(v: Any) -> int | None:
    """Safely convert to int. Returns None for None, booleans, or unconvertible values."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except Exception:
        return None


def _round(v: Any, ndigits: int = 2) -> float | None:
    """Convert to float and round. Returns None if conversion fails."""
    f = _to_float(v)
    return round(f, ndigits) if f is not None else None


def _dg(d: dict | None, key: str, default=None):
    """Safe dict.get() that handles None dicts."""
    return d.get(key, default) if isinstance(d, dict) else default


def _deep_get(d: dict | None, path: list[str], default=None):
    """Navigate nested dicts by key path. Returns default if any key is missing."""
    cur = d
    for k in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
    return cur if cur is not None else default


def safe_divide_and_round(numerator, denominator, decimal_places=2):
    """Safe division with rounding. Returns None if either value is None or denominator is 0."""
    n = _to_float(numerator)
    d = _to_float(denominator)
    if n is None or d is None or d == 0.0:
        return None
    return round(n / d, decimal_places)
