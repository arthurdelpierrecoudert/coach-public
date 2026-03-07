"""Active training plan digest for LLM context.

Goal: give the coach enough plan context (phase objective + current week + next days)
without sending the full `training_plan_output` blob to the LLM.

Constraints:
- Deterministic (no LLM calls)
- Null-safe (never crash if plan is missing/partial)
- Token-efficient (hard size caps + truncation)
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.config import settings
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

DayOfWeek = str
_ORDERED_DAYS: list[DayOfWeek] = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY_TO_IDX: dict[DayOfWeek, int] = {d: i for i, d in enumerate(_ORDERED_DAYS)}

_MAX_DIGEST_CHARS = 9000


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _parse_json(value: Any) -> dict | list | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError, ValueError):
            return None
    return None


def _clamp(n: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, n))


def _date_from_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _truncate(s: str | None, max_len: int) -> str | None:
    if s is None:
        return None
    txt = str(s).strip()
    if not txt:
        return None
    if len(txt) <= max_len:
        return txt
    return txt[: max_len - 1].rstrip() + "…"


def _normalize_workout_name(name: str | None) -> str:
    if not name:
        return ""
    s = str(name).strip().lower()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^0-9a-z ]+", "", s)
    return s


def _safe_json_dumps(obj: Any) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    except Exception:
        return "{}"


def _find_current_week_number(*, start_date_iso: str | None, total_weeks: int | None, today: date) -> int:
    start = _date_from_iso(start_date_iso)
    if start is None or not total_weeks:
        return 1
    diff_days = (today - start).days
    if diff_days < 0:
        return 1
    # Week 1 is start_date..start_date+6
    return _clamp(diff_days // 7 + 1, 1, int(total_weeks))


def _phase_for_week(phases: list[dict], week_number: int) -> tuple[int | None, dict | None]:
    if not phases:
        return None, None
    for idx, p in enumerate(phases):
        if not isinstance(p, dict):
            continue
        try:
            start_w = int(p.get("start_week") or 0)
            end_w = int(p.get("end_week") or 0)
        except (TypeError, ValueError):
            continue
        if start_w <= week_number <= end_w:
            return idx, p
    return None, None


def _extract_week(weeks: list[dict], week_number: int) -> dict | None:
    for w in weeks or []:
        if not isinstance(w, dict):
            continue
        try:
            if int(w.get("week_number") or 0) == int(week_number):
                return w
        except (TypeError, ValueError):
            continue
    return None


def _week_start_date(*, plan_start: date, week_number: int) -> date:
    return plan_start + timedelta(days=7 * (max(1, int(week_number)) - 1))


def _planned_days_index(week: dict | None) -> dict[DayOfWeek, list[dict]]:
    if not week or not isinstance(week, dict):
        return {}
    raw = week.get("planned_days")
    if not isinstance(raw, list):
        return {}
    out: dict[DayOfWeek, list[dict]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        day = item.get("day")
        if not isinstance(day, str):
            continue
        d = day.strip().lower()
        if d not in _DAY_TO_IDX:
            continue
        sessions = item.get("sessions")
        if not isinstance(sessions, list):
            sessions = []
        out[d] = [s for s in sessions if isinstance(s, dict)]
    return out


def _summarize_session(session: dict, *, key_names: set[str], include_description: bool = True) -> dict:
    name = session.get("name") if isinstance(session.get("name"), str) else None
    description = session.get("description") if isinstance(session.get("description"), str) else None
    sport = session.get("sport") if isinstance(session.get("sport"), str) else None

    tags: list[str] = []
    if _normalize_workout_name(name) in key_names:
        tags.append("key")
    if isinstance(name, str) and "long" in name.lower():
        tags.append("long_run")

    return {
        "name": _truncate(name, 80),
        "description": _truncate(description, 160) if include_description else None,
        "sport": sport,
        "tags": tags,
    }


def build_active_plan_digest(
    user_id: str,
    *,
    horizon_days: int = 10,
    max_chars: int = _MAX_DIGEST_CHARS,
    today_override: date | None = None,
) -> dict | None:
    """Return a compact active plan digest for LLM context (or None if no active plan)."""
    user_id = user_id or settings.DEFAULT_USER_ID
    horizon_days = _clamp(int(horizon_days or 10), 3, 21)
    max_chars = _clamp(int(max_chars or _MAX_DIGEST_CHARS), 1500, 25_000)

    sb = get_supabase()

    # 1) Resolve current plan id
    plan_id: str | None = None
    try:
        resp = sb.table("training_plan_state").select("current_plan_id").eq("user_id", user_id).limit(1).execute()
        if resp.data:
            val = (resp.data[0] or {}).get("current_plan_id")
            plan_id = val if isinstance(val, str) and val.strip() else None
    except Exception as e:
        logger.error("Failed to read training_plan_state for %s: %s", user_id, e)
        return None

    if not plan_id:
        return None

    # 2) Load plan row
    row: dict | None = None
    try:
        resp = (
            sb.table("training_plans")
            .select("id, created_at, training_plan_output, step1_user_inputs")
            .eq("user_id", user_id)
            .eq("id", plan_id)
            .limit(1)
            .execute()
        )
        row = resp.data[0] if resp.data else None
    except Exception as e:
        logger.error("Failed to read training_plans row for %s plan_id=%s: %s", user_id, plan_id, e)
        return None

    if not row:
        return None

    output = _parse_json(row.get("training_plan_output"))
    if not isinstance(output, dict):
        return None

    macro = output.get("macro") if isinstance(output.get("macro"), dict) else {}
    weeks = output.get("weeks") if isinstance(output.get("weeks"), list) else []
    phases = (macro.get("phases") if isinstance(macro.get("phases"), list) else []) or []

    start_date_iso = macro.get("start_date") if isinstance(macro.get("start_date"), str) else None
    end_date_iso = macro.get("end_date") if isinstance(macro.get("end_date"), str) else None
    total_weeks = macro.get("total_weeks")
    try:
        total_weeks_int = int(total_weeks) if total_weeks is not None else None
    except (TypeError, ValueError):
        total_weeks_int = None

    today = today_override or _utc_today()
    today_source = "override" if today_override else "utc"
    current_week_number = _find_current_week_number(start_date_iso=start_date_iso, total_weeks=total_weeks_int, today=today)

    current_week = _extract_week(weeks, current_week_number) or {}
    phase_idx, phase = _phase_for_week(phases=[p for p in phases if isinstance(p, dict)], week_number=current_week_number)

    # Nearby phases (prev/current/next)
    phases_dicts = [p for p in phases if isinstance(p, dict)]
    nearby: list[dict] = []
    if phase_idx is not None:
        for j in (phase_idx - 1, phase_idx, phase_idx + 1):
            if 0 <= j < len(phases_dicts):
                p = phases_dicts[j]
                nearby.append(
                    {
                        "name": _truncate(p.get("name"), 60) if isinstance(p.get("name"), str) else None,
                        "start_week": p.get("start_week"),
                        "end_week": p.get("end_week"),
                        "objective": _truncate(p.get("objective"), 220) if isinstance(p.get("objective"), str) else None,
                        "is_race_week": bool(p.get("is_race_week")) if p.get("is_race_week") is not None else False,
                        "is_cutback": bool(p.get("is_cutback")) if p.get("is_cutback") is not None else False,
                    }
                )

    key_workouts = current_week.get("key_workouts") if isinstance(current_week.get("key_workouts"), list) else []
    key_names = {_normalize_workout_name(x) for x in key_workouts if isinstance(x, str) and x.strip()}

    def _mapping_key(*, week_number: int, day: str, session_index: int) -> str:
        return f"{int(week_number)}:{str(day).strip().lower()}:{int(session_index)}"

    def _fetch_mappings_by_session_key(
        *, plan_id: str, start_date: date, end_date: date
    ) -> dict[str, dict]:
        """Fetch compact mapping info for sessions by (week_number, day, session_index)."""
        try:
            mresp = (
                sb.table("training_session_activity_mappings")
                .select(
                    "week_number, day, session_index, planned_date, garmin_activity_id, garmin_activity_name, source"
                )
                .eq("user_id", user_id)
                .eq("plan_id", plan_id)
                .gte("planned_date", start_date.isoformat())
                .lte("planned_date", end_date.isoformat())
                .limit(500)
                .execute()
            )
            rows = mresp.data or []
        except Exception as e:
            logger.warning("Failed to load training session mappings for %s plan_id=%s: %s", user_id, plan_id, e)
            return {}

        activity_ids: list[int] = []
        for r in rows:
            gid = r.get("garmin_activity_id")
            try:
                activity_ids.append(int(gid))
            except (TypeError, ValueError):
                continue

        activity_by_id: dict[int, dict] = {}
        if activity_ids:
            try:
                aresp = (
                    sb.table("activities")
                    .select("garmin_activity_id, activity_name, start_time, distance")
                    .eq("user_id", user_id)
                    .in_("garmin_activity_id", activity_ids)
                    .limit(len(activity_ids))
                    .execute()
                )
                for a in aresp.data or []:
                    gid = a.get("garmin_activity_id")
                    if gid is None:
                        continue
                    try:
                        activity_by_id[int(gid)] = a
                    except (TypeError, ValueError):
                        continue
            except Exception:
                activity_by_id = {}

        out: dict[str, dict] = {}
        for r in rows:
            day_raw = r.get("day")
            day = str(day_raw).strip().lower() if isinstance(day_raw, str) else ""
            if day not in _DAY_TO_IDX:
                continue
            try:
                wnum = int(r.get("week_number") or 0)
                sidx = int(r.get("session_index") or 0)
                gid = int(r.get("garmin_activity_id"))
            except (TypeError, ValueError):
                continue

            a = activity_by_id.get(gid) or {}
            name = a.get("activity_name") or r.get("garmin_activity_name") or "Activity"
            start_time = a.get("start_time") if isinstance(a.get("start_time"), str) else None
            dist_m = a.get("distance")
            try:
                dist_km = round(float(dist_m) / 1000.0, 2) if dist_m is not None else None
            except (TypeError, ValueError):
                dist_km = None

            src_raw = str(r.get("source") or "manual").strip().lower()
            source = "auto" if src_raw == "auto" else "manual"

            out[_mapping_key(week_number=wnum, day=day, session_index=sidx)] = {
                "planned_date": str(r.get("planned_date") or "")[:10] or None,
                "source": source,
                "mapped_activity": {
                    "garmin_activity_id": gid,
                    "activity_name": str(name),
                    "start_time": start_time,
                    "distance_km": dist_km,
                },
            }
        return out

    # Next days schedule (prefer planned_days; if absent, still include the weekly targets + key workout names)
    next_days: list[dict] = []
    plan_start = _date_from_iso(start_date_iso)
    mappings_by_key: dict[str, dict] = {}
    current_week_days: list[dict] = []
    if plan_start is not None:
        week_start = _week_start_date(plan_start=plan_start, week_number=current_week_number)
        # Load mappings covering the current week plus the upcoming horizon.
        mappings_by_key = _fetch_mappings_by_session_key(
            plan_id=str(plan_id),
            start_date=week_start,
            end_date=max(week_start + timedelta(days=6), today + timedelta(days=horizon_days + 1)),
        )

        # Current week (full Mon..Sun), including past days, so the coach can assess "this week so far".
        idx_current = _planned_days_index(current_week)
        for day in _ORDERED_DAYS:
            d_iso = (week_start + timedelta(days=_DAY_TO_IDX[day])).isoformat()
            sessions_raw = idx_current.get(day, [])
            summarized: list[dict] = []
            for sidx, sess_raw in enumerate(sessions_raw):
                sess = _summarize_session(sess_raw, key_names=key_names, include_description=False)
                if not (sess.get("name") or sess.get("description")):
                    continue
                mk = _mapping_key(week_number=current_week_number, day=day, session_index=sidx)
                mapped = mappings_by_key.get(mk)
                status = "done" if mapped else ("unmapped" if d_iso < today.isoformat() else "planned")
                sess.update(
                    {
                        "session_index": sidx,
                        "status": status,
                        "mapped_activity": (mapped or {}).get("mapped_activity"),
                    }
                )
                summarized.append(sess)

            current_week_days.append(
                {
                    "date": d_iso,
                    "day": day,
                    "week_number": current_week_number,
                    "sessions": summarized,
                }
            )

        remaining = horizon_days
        for wnum in range(current_week_number, current_week_number + 3):
            if total_weeks_int is not None and wnum > total_weeks_int:
                break
            w = _extract_week(weeks, wnum)
            idx = _planned_days_index(w)
            w_start = _week_start_date(plan_start=plan_start, week_number=wnum)

            for day in _ORDERED_DAYS:
                if remaining <= 0:
                    break
                d_iso = (w_start + timedelta(days=_DAY_TO_IDX[day])).isoformat()
                if d_iso < today.isoformat():
                    continue

                sessions_raw = idx.get(day, [])
                summarized: list[dict] = []
                for sidx, sess_raw in enumerate(sessions_raw):
                    sess = _summarize_session(sess_raw, key_names=key_names, include_description=True)
                    if not (sess.get("name") or sess.get("description")):
                        continue
                    mk = _mapping_key(week_number=wnum, day=day, session_index=sidx)
                    mapped = mappings_by_key.get(mk)
                    sess.update(
                        {
                            "session_index": sidx,
                            "status": "done" if mapped else "planned",
                            "mapped_activity": (mapped or {}).get("mapped_activity"),
                        }
                    )
                    summarized.append(sess)
                next_days.append({"date": d_iso, "day": day, "week_number": wnum, "sessions": summarized})
                remaining -= 1
            if remaining <= 0:
                break

    # Current week summary (keep compact)
    intensity = current_week.get("intensity_distribution") if isinstance(current_week.get("intensity_distribution"), dict) else {}
    current_week_summary = {
        "week_number": current_week_number,
        "phase": _truncate(current_week.get("phase"), 80) if isinstance(current_week.get("phase"), str) else None,
        "week_objective": _truncate(current_week.get("week_objective"), 260)
        if isinstance(current_week.get("week_objective"), str)
        else None,
        "is_cutback_week": bool(current_week.get("is_cutback_week")) if current_week.get("is_cutback_week") is not None else False,
        "is_race_week": bool(current_week.get("is_race_week")) if current_week.get("is_race_week") is not None else False,
        "volume_km": current_week.get("total_volume_km"),
        "long_run_km": current_week.get("long_run_distance_km"),
        "sessions_count": current_week.get("sessions_count"),
        "rest_days": current_week.get("rest_days") if isinstance(current_week.get("rest_days"), list) else [],
        "intensity_distribution": {
            "easy_pct": intensity.get("easy_pct"),
            "moderate_pct": intensity.get("moderate_pct"),
            "hard_pct": intensity.get("hard_pct"),
        }
        if intensity
        else None,
        "key_workouts": [_truncate(x, 80) for x in key_workouts if isinstance(x, str) and x.strip()][:6],
    }

    digest = {
        "schema_version": "active_plan_digest_v1",
        "generated_at": _utc_now_iso(),
        "today": today.isoformat(),
        "today_source": today_source,
        "plan_id": row.get("id") or plan_id,
        "created_at": row.get("created_at"),
        "macro": {
            "start_date": start_date_iso,
            "end_date": end_date_iso,
            "total_weeks": total_weeks_int,
        },
        "current_week": current_week_summary,
        "current_week_days": current_week_days,
        "phases_nearby": nearby,
        "next_days": next_days,
    }

    # Enforce size budget (progressive degradation)
    s0 = _safe_json_dumps(digest)
    if len(s0) <= max_chars:
        return digest

    # 1) Remove descriptions from next_days sessions
    for day in digest.get("next_days") or []:
        if not isinstance(day, dict):
            continue
        sessions = day.get("sessions")
        if not isinstance(sessions, list):
            continue
        for sess in sessions:
            if isinstance(sess, dict):
                sess["description"] = None
    s1 = _safe_json_dumps(digest)
    if len(s1) <= max_chars:
        return digest

    # 2) Drop next_days entirely; keep only a compact list of upcoming key session names (if any)
    next_key_sessions: list[dict] = []
    for day in next_days:
        if not isinstance(day, dict):
            continue
        for sess in day.get("sessions") or []:
            if not isinstance(sess, dict):
                continue
            tags = sess.get("tags") or []
            if isinstance(tags, list) and "key" in tags:
                next_key_sessions.append(
                    {"date": day.get("date"), "day": day.get("day"), "name": sess.get("name"), "tags": tags}
                )
    digest["next_days"] = []
    digest["next_key_sessions"] = next_key_sessions[:6]
    s2 = _safe_json_dumps(digest)
    if len(s2) <= max_chars:
        return digest

    # 3) Drop long phase objectives
    for p in digest.get("phases_nearby") or []:
        if isinstance(p, dict):
            p["objective"] = None
    s3 = _safe_json_dumps(digest)
    if len(s3) <= max_chars:
        return digest

    # 4) Last resort: only keep macro + current week + plan_id
    return {
        "schema_version": "active_plan_digest_v1",
        "generated_at": digest.get("generated_at"),
        "plan_id": digest.get("plan_id"),
        "created_at": digest.get("created_at"),
        "macro": digest.get("macro"),
        "current_week": digest.get("current_week"),
    }

