from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelPricing:
    input_usd_per_1m_tokens: Decimal
    output_usd_per_1m_tokens: Decimal


def pricing_version() -> str:
    """Return the active pricing version label stored with telemetry."""
    v = (getattr(settings, "OPENAI_PRICING_VERSION", "") or "").strip()
    return v or "unknown"


def _parse_rates_json(raw: str) -> dict[str, ModelPricing]:
    """Parse OPENAI_PRICING_RATES_JSON into per-model pricing.

    Expected shape:
    {
      "gpt-5.2": {"input_usd_per_1m_tokens": 10.0, "output_usd_per_1m_tokens": 30.0},
      "gpt-5-mini": {"input_usd_per_1m_tokens": 1.0, "output_usd_per_1m_tokens": 3.0}
    }
    """
    s = (raw or "").strip()
    if not s:
        return {}
    try:
        obj = json.loads(s)
    except Exception as e:
        logger.warning("Invalid OPENAI_PRICING_RATES_JSON (not JSON): %s", e)
        return {}
    if not isinstance(obj, dict):
        logger.warning("Invalid OPENAI_PRICING_RATES_JSON (expected object)")
        return {}

    out: dict[str, ModelPricing] = {}
    for model, cfg in obj.items():
        if not isinstance(model, str) or not model.strip():
            continue
        if not isinstance(cfg, dict):
            continue
        inp = cfg.get("input_usd_per_1m_tokens")
        outp = cfg.get("output_usd_per_1m_tokens")
        try:
            inp_d = Decimal(str(inp))
            out_d = Decimal(str(outp))
        except Exception:
            continue
        if inp_d < 0 or out_d < 0:
            continue
        out[model.strip()] = ModelPricing(input_usd_per_1m_tokens=inp_d, output_usd_per_1m_tokens=out_d)
    return out


def _rates() -> dict[str, ModelPricing]:
    raw = (getattr(settings, "OPENAI_PRICING_RATES_JSON", "") or "").strip()
    return _parse_rates_json(raw)


def compute_cost_usd(*, model: str | None, input_tokens: int | None, output_tokens: int | None) -> float | None:
    """Compute cost for a call using configured pricing.

    Returns a float rounded to 6 decimals, or None if pricing/model/tokens are unavailable.
    """
    m = (model or "").strip()
    if not m:
        return None
    if input_tokens is None and output_tokens is None:
        return None

    rates = _rates()
    rate = rates.get(m)
    if rate is None:
        return None

    in_tok = int(input_tokens or 0)
    out_tok = int(output_tokens or 0)
    if in_tok < 0 or out_tok < 0:
        return None

    # USD per 1M tokens
    cost = (Decimal(in_tok) / Decimal(1_000_000)) * rate.input_usd_per_1m_tokens + (
        Decimal(out_tok) / Decimal(1_000_000)
    ) * rate.output_usd_per_1m_tokens

    # Keep DB storage stable at 6 decimals.
    cost_q = cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    try:
        return float(cost_q)
    except Exception:
        return None


def safe_extract_usage_tokens(resp: Any) -> tuple[int | None, int | None, int | None]:
    """Best-effort token usage extraction for OpenAI Responses API objects.

    Returns (input_tokens, output_tokens, total_tokens).
    """
    usage = getattr(resp, "usage", None)
    if usage is None and isinstance(resp, dict):
        usage = resp.get("usage")

    def _get(obj: Any, key: str) -> Any:
        if obj is None:
            return None
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)

    # Responses API (preferred)
    inp = _get(usage, "input_tokens")
    outp = _get(usage, "output_tokens")
    tot = _get(usage, "total_tokens")

    # Fallback (Chat Completions-style naming, defensive)
    if inp is None:
        inp = _get(usage, "prompt_tokens")
    if outp is None:
        outp = _get(usage, "completion_tokens")
    if tot is None:
        tot = _get(usage, "total_tokens")

    def _to_int(v: Any) -> int | None:
        try:
            if v is None:
                return None
            n = int(v)
            return n if n >= 0 else None
        except Exception:
            return None

    return _to_int(inp), _to_int(outp), _to_int(tot)

