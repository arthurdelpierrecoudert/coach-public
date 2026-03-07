from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from math import ceil
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, get_current_user_id
from app.config import settings
from app.db.supabase_client import get_supabase

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/admin/analytics",
    tags=["admin_analytics"],
    dependencies=[Depends(get_current_user)],
)


def _fetch_all(base_query: Any, *, batch_size: int = 1000, max_rows: int = 200_000) -> list[dict]:
    """Fetch rows using PostgREST range pagination."""
    out: list[dict] = []
    offset = 0
    batch_size = max(1, min(int(batch_size or 1000), 10_000))
    max_rows = max(1, min(int(max_rows or 200_000), 1_000_000))
    while True:
        resp = base_query.range(offset, offset + batch_size - 1).execute()
        rows = resp.data or []
        if rows:
            out.extend(rows)
        if not rows or len(rows) < batch_size:
            break
        offset += batch_size
        if offset >= max_rows:
            break
    return out


def _parse_iso_date(value: str | None, *, default: date) -> date:
    raw = (value or "").strip()
    if not raw:
        return default
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date: expected YYYY-MM-DD")


def _utc_range_from_dates(start: date, end: date) -> tuple[str, str]:
    """Return [start, end+1day) as UTC ISO strings for TIMESTAMPTZ filters."""
    start_dt = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    end_exclusive = datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=1)
    return start_dt.isoformat(), end_exclusive.isoformat()


def _p95(values: list[int]) -> int | None:
    vals = [int(v) for v in values if isinstance(v, int) or (isinstance(v, float) and v.is_integer())]
    if not vals:
        return None
    vals.sort()
    idx = max(0, min(len(vals) - 1, ceil(0.95 * len(vals)) - 1))
    return int(vals[idx])


def _avg(values: list[int]) -> int | None:
    vals = [int(v) for v in values if isinstance(v, int) or (isinstance(v, float) and v.is_integer())]
    if not vals:
        return None
    return int(round(sum(vals) / len(vals)))


def _week_start_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _safe_float(v: Any) -> float:
    try:
        if v is None:
            return 0.0
        return float(v)
    except Exception:
        return 0.0


Kind = Literal["chat", "activity_analysis", "trends_analysis", "plan_definition"]


class AnalyticsRange(BaseModel):
    start: str
    end: str


class LatencyStats(BaseModel):
    avg_ms: int | None = None
    p95_ms: int | None = None


class AnalyticsSummary(BaseModel):
    wau_by_week: list[dict] = Field(default_factory=list)
    wau_this_week: int = 0
    wau_this_week_start: str | None = None
    total_cost_usd: float = 0.0
    total_cost_usd_by_kind: dict[Kind, float] = Field(default_factory=dict)
    llm_runs_by_kind: dict[Kind, int] = Field(default_factory=dict)
    llm_cost_avg_usd_by_kind: dict[Kind, float] = Field(default_factory=dict)
    latency_by_kind: dict[Kind, LatencyStats] = Field(default_factory=dict)
    sync_attempts_by_week: list[dict] = Field(default_factory=list)


class AnalyticsUserRow(BaseModel):
    user_id: str

    days_used: int = 0
    pageviews: int = 0

    plans_created: int = 0
    has_active_plan: bool = False
    mapped_sessions_pct: float | None = None

    activity_analyses: int = 0
    trends_analyses: int = 0

    threads: int = 0
    messages: int = 0
    thumbs_up: int = 0
    thumbs_down: int = 0

    sync_attempts_ok: int = 0
    sync_attempts_failed: int = 0

    cost_usd_total: float = 0.0
    cost_usd_by_kind: dict[Kind, float] = Field(default_factory=dict)


class CostBucket(BaseModel):
    date: str
    total_cost_usd: float
    by_kind: dict[Kind, float] = Field(default_factory=dict)


class PageViewsByDayBucket(BaseModel):
    date: str
    total_pageviews: int = 0
    by_user: dict[str, int] = Field(default_factory=dict)


class AnalyticsResponse(BaseModel):
    range: AnalyticsRange
    as_of_date: str
    summary: AnalyticsSummary
    users: list[AnalyticsUserRow]
    pageviews_by_day: list[PageViewsByDayBucket] = Field(default_factory=list)
    cost_by_day: list[CostBucket]


def _require_admin(user_id: str) -> None:
    if not settings.is_admin_user_id(user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")


@router.get("", response_model=AnalyticsResponse)
async def get_admin_analytics(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    user_id: str = Depends(get_current_user_id),
):
    _require_admin(user_id)

    today_utc = datetime.now(timezone.utc).date()
    default_end = today_utc
    default_start = today_utc - timedelta(days=27)

    start_d = _parse_iso_date(start, default=default_start)
    end_d = _parse_iso_date(end, default=default_end)
    if end_d < start_d:
        raise HTTPException(status_code=400, detail="Invalid range: end must be >= start")

    start_ts, end_ts_excl = _utc_range_from_dates(start_d, end_d)
    as_of_date = today_utc.isoformat()

    sb = get_supabase()

    # 1) Page views → WAU + days used + pageviews
    pv_rows: list[dict] = []
    try:
        # Filter by occurred_at so we include legacy rows where occurred_local_date is null.
        base = (
            sb.table("page_views")
            .select("user_id, occurred_local_date, occurred_at, user_agent")
            .gte("occurred_at", start_ts)
            .lt("occurred_at", end_ts_excl)
        )
        pv_rows = _fetch_all(base, batch_size=2000, max_rows=500_000)
    except Exception as e:
        logger.error("Failed to load page views: %s", e)
        pv_rows = []

    days_used_by_user: dict[str, set[str]] = {}
    pageviews_by_user: dict[str, int] = {}
    pageviews_by_day_by_user: dict[str, dict[str, int]] = {}
    users_seen: set[str] = set()
    wau_users_by_week: dict[str, set[str]] = {}

    for r in pv_rows:
        ua = r.get("user_agent")
        if isinstance(ua, str) and "cursor" in ua.lower():
            continue
        uid = (r.get("user_id") or "").strip()
        ld = (r.get("occurred_local_date") or "").strip()
        if not ld:
            oa = r.get("occurred_at")
            if isinstance(oa, str) and oa:
                ld = oa[:10]
        if not uid:
            continue
        users_seen.add(uid)
        pageviews_by_user[uid] = pageviews_by_user.get(uid, 0) + 1
        if ld:
            days_used_by_user.setdefault(uid, set()).add(ld[:10])
            try:
                d = date.fromisoformat(ld[:10])
                if start_d <= d <= end_d:
                    day_key = d.isoformat()
                    pageviews_by_day_by_user.setdefault(day_key, {})
                    pageviews_by_day_by_user[day_key][uid] = pageviews_by_day_by_user[day_key].get(uid, 0) + 1
                wk = _week_start_monday(d).isoformat()
                wau_users_by_week.setdefault(wk, set()).add(uid)
            except ValueError:
                pass

    wau_by_week = [{"week_start": wk, "wau": len(uids)} for wk, uids in sorted(wau_users_by_week.items())]
    this_week_start = _week_start_monday(today_utc).isoformat()
    wau_this_week = len(wau_users_by_week.get(this_week_start) or set())

    # 2) Plans created
    plans_created_by_user: dict[str, int] = {}
    try:
        base = (
            sb.table("training_plans")
            .select("user_id, created_at")
            .gte("created_at", start_ts)
            .lt("created_at", end_ts_excl)
        )
        for r in _fetch_all(base, batch_size=2000, max_rows=200_000):
            uid = (r.get("user_id") or "").strip()
            if not uid:
                continue
            users_seen.add(uid)
            plans_created_by_user[uid] = plans_created_by_user.get(uid, 0) + 1
    except Exception as e:
        logger.error("Failed to load training_plans: %s", e)

    # 3) Active plan pointer
    active_plan_by_user: dict[str, str] = {}
    try:
        base = sb.table("training_plan_state").select("user_id, current_plan_id")
        for r in _fetch_all(base, batch_size=2000, max_rows=200_000):
            uid = (r.get("user_id") or "").strip()
            pid = (r.get("current_plan_id") or "").strip() if isinstance(r.get("current_plan_id"), str) else None
            if not uid:
                continue
            users_seen.add(uid)
            if pid:
                active_plan_by_user[uid] = pid
    except Exception as e:
        logger.error("Failed to load training_plan_state: %s", e)

    # 4) Mapping % (as of today, active plan only)
    mapped_pct_by_user: dict[str, float | None] = {}

    def _count_planned_sessions_due(plan_output: dict, *, plan_start: date, as_of: date) -> int:
        weeks = plan_output.get("weeks")
        if not isinstance(weeks, list):
            return 0
        day_to_idx = {
            "monday": 0,
            "tuesday": 1,
            "wednesday": 2,
            "thursday": 3,
            "friday": 4,
            "saturday": 5,
            "sunday": 6,
        }
        due = 0
        for w in weeks:
            if not isinstance(w, dict):
                continue
            try:
                wnum = int(w.get("week_number") or 0)
            except (TypeError, ValueError):
                continue
            planned_days = w.get("planned_days")
            if not isinstance(planned_days, list):
                continue
            for pd in planned_days:
                if not isinstance(pd, dict):
                    continue
                day = str(pd.get("day") or "").strip().lower()
                if day not in day_to_idx:
                    continue
                sessions = pd.get("sessions")
                if not isinstance(sessions, list):
                    continue
                d = plan_start + timedelta(days=7 * (max(1, wnum) - 1) + day_to_idx[day])
                if d > as_of:
                    continue
                for s in sessions:
                    if isinstance(s, dict):
                        due += 1
        return due

    for uid, plan_id in active_plan_by_user.items():
        try:
            plan_resp = (
                sb.table("training_plans")
                .select("training_plan_output")
                .eq("user_id", uid)
                .eq("id", plan_id)
                .limit(1)
                .execute()
            )
            row = plan_resp.data[0] if plan_resp.data else None
            if not isinstance(row, dict):
                mapped_pct_by_user[uid] = None
                continue
            output = row.get("training_plan_output")
            if isinstance(output, str):
                # Supabase may return JSONB as string depending on client config
                import json

                try:
                    output = json.loads(output)
                except Exception:
                    output = None
            if not isinstance(output, dict):
                mapped_pct_by_user[uid] = None
                continue

            macro = output.get("macro")
            start_iso = macro.get("start_date") if isinstance(macro, dict) else None
            if not isinstance(start_iso, str):
                mapped_pct_by_user[uid] = None
                continue
            try:
                plan_start = date.fromisoformat(start_iso[:10])
            except ValueError:
                mapped_pct_by_user[uid] = None
                continue

            due = _count_planned_sessions_due(output, plan_start=plan_start, as_of=today_utc)

            mapped_rows = (
                sb.table("training_session_activity_mappings")
                .select("id")
                .eq("user_id", uid)
                .eq("plan_id", plan_id)
                .lte("planned_date", as_of_date)
                .limit(100_000)
                .execute()
            )
            mapped = len(mapped_rows.data or [])

            if due <= 0:
                mapped_pct_by_user[uid] = None
            else:
                mapped_pct_by_user[uid] = round((mapped / due) * 100.0, 1)
        except Exception as e:
            logger.debug("Failed to compute mapping pct for %s: %s", uid, e)
            mapped_pct_by_user[uid] = None

    # 5) LLM runs → cost/latency + analyses counts
    llm_rows: list[dict] = []
    try:
        base = (
            sb.table("llm_runs")
            .select("user_id, kind, occurred_at, cost_usd, latency_total_ms, ok")
            .eq("ok", True)
            .gte("occurred_at", start_ts)
            .lt("occurred_at", end_ts_excl)
        )
        llm_rows = _fetch_all(base, batch_size=2000, max_rows=500_000)
    except Exception as e:
        logger.error("Failed to load llm_runs: %s", e)
        llm_rows = []

    cost_by_user: dict[str, float] = {}
    cost_by_user_kind: dict[str, dict[str, float]] = {}
    total_cost_by_kind: dict[str, float] = {}
    llm_runs_by_kind: dict[str, int] = {}
    latency_by_kind: dict[str, list[int]] = {"chat": [], "activity_analysis": [], "trends_analysis": [], "plan_definition": []}
    activity_analyses_by_user: dict[str, int] = {}
    trends_analyses_by_user: dict[str, int] = {}

    cost_by_day: dict[str, dict[str, float]] = {}

    for r in llm_rows:
        uid = (r.get("user_id") or "").strip()
        kind = (r.get("kind") or "").strip()
        if not uid or kind not in latency_by_kind:
            continue
        users_seen.add(uid)
        llm_runs_by_kind[kind] = llm_runs_by_kind.get(kind, 0) + 1
        c = _safe_float(r.get("cost_usd"))
        cost_by_user[uid] = cost_by_user.get(uid, 0.0) + c
        cost_by_user_kind.setdefault(uid, {})
        cost_by_user_kind[uid][kind] = cost_by_user_kind[uid].get(kind, 0.0) + c
        total_cost_by_kind[kind] = total_cost_by_kind.get(kind, 0.0) + c

        # Latency
        lt = r.get("latency_total_ms")
        if isinstance(lt, int):
            latency_by_kind[kind].append(lt)
        else:
            try:
                if lt is not None:
                    latency_by_kind[kind].append(int(lt))
            except Exception:
                pass

        if kind == "activity_analysis":
            activity_analyses_by_user[uid] = activity_analyses_by_user.get(uid, 0) + 1
        elif kind == "trends_analysis":
            trends_analyses_by_user[uid] = trends_analyses_by_user.get(uid, 0) + 1

        # Day bucket (UTC date; OK for spend reporting)
        occurred_at = r.get("occurred_at")
        day_key: str | None = None
        if isinstance(occurred_at, str) and occurred_at:
            day_key = occurred_at[:10]
        if day_key:
            cost_by_day.setdefault(day_key, {})
            cost_by_day[day_key]["__total__"] = cost_by_day[day_key].get("__total__", 0.0) + c
            cost_by_day[day_key][kind] = cost_by_day[day_key].get(kind, 0.0) + c

    latency_stats: dict[Kind, LatencyStats] = {}
    for k in ("chat", "activity_analysis", "trends_analysis", "plan_definition"):
        vals = latency_by_kind.get(k) or []
        latency_stats[k] = LatencyStats(avg_ms=_avg(vals), p95_ms=_p95(vals))  # type: ignore[arg-type]

    cost_buckets: list[CostBucket] = []
    for day_key in sorted(cost_by_day.keys()):
        d = cost_by_day[day_key]
        by_kind: dict = {}
        for k in ("chat", "activity_analysis", "trends_analysis", "plan_definition"):
            if k in d:
                by_kind[k] = round(float(d.get(k) or 0.0), 6)
        cost_buckets.append(
            CostBucket(
                date=day_key,
                total_cost_usd=round(float(d.get("__total__") or 0.0), 6),
                by_kind=by_kind,  # type: ignore[arg-type]
            )
        )

    # 6) Chat threads/messages + thumbs
    threads_by_user: dict[str, int] = {}
    messages_by_user: dict[str, int] = {}
    thumbs_up_by_user: dict[str, int] = {}
    thumbs_down_by_user: dict[str, int] = {}
    try:
        base = (
            sb.table("chat_threads")
            .select("user_id, created_at")
            .gte("created_at", start_ts)
            .lt("created_at", end_ts_excl)
        )
        for r in _fetch_all(base, batch_size=2000, max_rows=500_000):
            uid = (r.get("user_id") or "").strip()
            if not uid:
                continue
            users_seen.add(uid)
            threads_by_user[uid] = threads_by_user.get(uid, 0) + 1
    except Exception as e:
        logger.error("Failed to load chat_threads: %s", e)

    try:
        base = (
            sb.table("chat_messages")
            .select("user_id, created_at, thumb")
            .gte("created_at", start_ts)
            .lt("created_at", end_ts_excl)
        )
        for r in _fetch_all(base, batch_size=2000, max_rows=500_000):
            uid = (r.get("user_id") or "").strip()
            if not uid:
                continue
            users_seen.add(uid)
            messages_by_user[uid] = messages_by_user.get(uid, 0) + 1
            thumb = (r.get("thumb") or "").strip().lower()
            if thumb == "up":
                thumbs_up_by_user[uid] = thumbs_up_by_user.get(uid, 0) + 1
            elif thumb == "down":
                thumbs_down_by_user[uid] = thumbs_down_by_user.get(uid, 0) + 1
    except Exception as e:
        logger.error("Failed to load chat_messages: %s", e)

    # 7) Sync attempts (ok + failed)
    sync_ok_by_user: dict[str, int] = {}
    sync_fail_by_user: dict[str, int] = {}
    sync_by_week: dict[str, dict[str, int]] = {}
    try:
        base = (
            sb.table("sync_attempts")
            .select("user_id, occurred_at, ok")
            .gte("occurred_at", start_ts)
            .lt("occurred_at", end_ts_excl)
        )
        for r in _fetch_all(base, batch_size=2000, max_rows=500_000):
            uid = (r.get("user_id") or "").strip()
            if not uid:
                continue
            users_seen.add(uid)
            ok = bool(r.get("ok"))
            occurred_at = r.get("occurred_at")
            week_key: str | None = None
            if isinstance(occurred_at, str) and occurred_at:
                try:
                    d = date.fromisoformat(occurred_at[:10])
                    week_key = _week_start_monday(d).isoformat()
                except ValueError:
                    week_key = None
            if week_key:
                sync_by_week.setdefault(week_key, {"ok": 0, "failed": 0})
            if ok:
                sync_ok_by_user[uid] = sync_ok_by_user.get(uid, 0) + 1
                if week_key:
                    sync_by_week[week_key]["ok"] += 1
            else:
                sync_fail_by_user[uid] = sync_fail_by_user.get(uid, 0) + 1
                if week_key:
                    sync_by_week[week_key]["failed"] += 1
    except Exception as e:
        logger.error("Failed to load sync_attempts: %s", e)

    # Build per-user rows
    all_users = sorted(users_seen)
    out_users: list[AnalyticsUserRow] = []
    for uid in all_users:
        has_active = uid in active_plan_by_user
        out_users.append(
            AnalyticsUserRow(
                user_id=uid,
                days_used=len(days_used_by_user.get(uid) or set()),
                pageviews=pageviews_by_user.get(uid, 0),
                plans_created=plans_created_by_user.get(uid, 0),
                has_active_plan=has_active,
                mapped_sessions_pct=mapped_pct_by_user.get(uid) if has_active else None,
                activity_analyses=activity_analyses_by_user.get(uid, 0),
                trends_analyses=trends_analyses_by_user.get(uid, 0),
                threads=threads_by_user.get(uid, 0),
                messages=messages_by_user.get(uid, 0),
                thumbs_up=thumbs_up_by_user.get(uid, 0),
                thumbs_down=thumbs_down_by_user.get(uid, 0),
                sync_attempts_ok=sync_ok_by_user.get(uid, 0),
                sync_attempts_failed=sync_fail_by_user.get(uid, 0),
                cost_usd_total=round(cost_by_user.get(uid, 0.0), 6),
                cost_usd_by_kind={k: round(v, 6) for k, v in (cost_by_user_kind.get(uid) or {}).items()}  # type: ignore[arg-type]
                or {},
            )
        )

    sync_attempts_by_week = [
        {"week_start": wk, "ok": counts.get("ok", 0), "failed": counts.get("failed", 0)}
        for wk, counts in sorted(sync_by_week.items())
    ]

    llm_cost_avg_by_kind: dict[str, float] = {}
    for k in ("chat", "activity_analysis", "trends_analysis", "plan_definition"):
        runs = int(llm_runs_by_kind.get(k, 0) or 0)
        s = float(total_cost_by_kind.get(k, 0.0) or 0.0)
        llm_cost_avg_by_kind[k] = round((s / runs) if runs > 0 else 0.0, 6)

    summary = AnalyticsSummary(
        wau_by_week=wau_by_week,
        wau_this_week=wau_this_week,
        wau_this_week_start=this_week_start,
        total_cost_usd=round(sum(cost_by_user.values() or [0.0]), 6),
        total_cost_usd_by_kind={k: round(v, 6) for k, v in total_cost_by_kind.items()} or {},
        llm_runs_by_kind={k: int(llm_runs_by_kind.get(k, 0) or 0) for k in ("chat", "activity_analysis", "trends_analysis", "plan_definition")},  # type: ignore[arg-type]
        llm_cost_avg_usd_by_kind={k: float(llm_cost_avg_by_kind.get(k, 0.0) or 0.0) for k in ("chat", "activity_analysis", "trends_analysis", "plan_definition")},  # type: ignore[arg-type]
        latency_by_kind=latency_stats,  # type: ignore[arg-type]
        sync_attempts_by_week=sync_attempts_by_week,
    )

    pageviews_buckets: list[PageViewsByDayBucket] = []
    d = start_d
    while d <= end_d:
        day_key = d.isoformat()
        by_user = pageviews_by_day_by_user.get(day_key) or {}
        total = sum(int(v) for v in by_user.values() if isinstance(v, int))
        pageviews_buckets.append(PageViewsByDayBucket(date=day_key, total_pageviews=total, by_user=by_user))
        d += timedelta(days=1)

    return AnalyticsResponse(
        range=AnalyticsRange(start=start_d.isoformat(), end=end_d.isoformat()),
        as_of_date=as_of_date,
        summary=summary,
        users=out_users,
        pageviews_by_day=pageviews_buckets,
        cost_by_day=cost_buckets,
    )

