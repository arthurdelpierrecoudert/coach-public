from __future__ import annotations

import logging
from uuid import UUID

from app.db.supabase_client import get_supabase
from app.services.llm_telemetry import TelemetryRun

logger = logging.getLogger(__name__)

_MAX_ERROR_CHARS = 900


def _truncate(s: str | None, n: int = _MAX_ERROR_CHARS) -> str | None:
    if not s:
        return None
    t = str(s).strip()
    if not t:
        return None
    if len(t) <= n:
        return t
    return t[: n - 1].rstrip() + "…"


def _safe_uuid(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    v = value.strip()
    if not v:
        return None
    try:
        UUID(v)
        return v
    except Exception:
        return None


def persist_llm_telemetry(run: TelemetryRun) -> None:
    """Best-effort persistence of LLM telemetry to Supabase.

    Never raises.
    """
    sb = get_supabase()

    try:
        sb.table("llm_runs").insert(
            {
                "id": run.id,
                "user_id": run.user_id,
                "kind": run.kind,
                "surface": run.surface,
                "thread_id": _safe_uuid(run.thread_id),
                "user_message_id": _safe_uuid(run.user_message_id),
                "assistant_message_id": _safe_uuid(run.assistant_message_id),
                "garmin_activity_id": run.garmin_activity_id,
                "plan_id": _safe_uuid(run.plan_id),
                "trends_week_start": run.trends_week_start,
                "trends_week_end": run.trends_week_end,
                "pricing_version": run.pricing_version,
                "prompt_version": run.prompt_version,
                "latency_total_ms": run.latency_total_ms,
                "latency_llm_ms": run.latency_llm_ms,
                "input_tokens": run.input_tokens,
                "output_tokens": run.output_tokens,
                "total_tokens": run.total_tokens,
                "cost_usd": run.cost_usd,
                "ok": run.ok,
                "error_type": run.error_type,
                "error_message": _truncate(run.error_message),
            }
        ).execute()
    except Exception as e:
        logger.debug("Failed to persist llm_runs telemetry: %s", e)
        return

    if not run.calls:
        return

    try:
        rows = []
        for c in run.calls:
            rows.append(
                {
                    "run_id": run.id,
                    "user_id": run.user_id,
                    "call_name": c.call_name,
                    "model": c.model,
                    "prompt_version": c.prompt_version,
                    "pricing_version": c.pricing_version,
                    "latency_ms": c.latency_ms,
                    "input_tokens": c.input_tokens,
                    "output_tokens": c.output_tokens,
                    "total_tokens": c.total_tokens,
                    "cost_usd": c.cost_usd,
                    "ok": c.ok,
                    "error_type": c.error_type,
                    "error_message": _truncate(c.error_message),
                }
            )
        sb.table("llm_calls").insert(rows).execute()
    except Exception as e:
        logger.debug("Failed to persist llm_calls telemetry: %s", e)

