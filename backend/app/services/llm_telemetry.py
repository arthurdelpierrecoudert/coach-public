from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4


RunKind = Literal["chat", "activity_analysis", "trends_analysis", "plan_definition"]
RunSurface = Literal["coach", "activities", "trends", "plan"]
CallName = Literal["intent", "main", "plan_framework", "plan_sessions_chunk"]


@dataclass
class TelemetryCall:
    call_name: CallName
    model: str | None = None
    prompt_version: str | None = None

    latency_ms: int | None = None

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float | None = None

    pricing_version: str = "unknown"

    ok: bool = True
    error_type: str | None = None
    error_message: str | None = None


@dataclass
class TelemetryRun:
    user_id: str
    kind: RunKind
    surface: RunSurface
    pricing_version: str

    id: str = field(default_factory=lambda: str(uuid4()))

    # Linkage (optional)
    thread_id: str | None = None
    user_message_id: str | None = None
    assistant_message_id: str | None = None
    garmin_activity_id: int | None = None
    plan_id: str | None = None
    trends_week_start: str | None = None
    trends_week_end: str | None = None

    # Optional "run-level" label (activity prompt version etc.)
    prompt_version: str | None = None

    # Latency: total (route), and summed OpenAI calls
    latency_total_ms: int | None = None
    latency_llm_ms: int | None = None

    # Aggregated usage + cost
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float | None = None

    ok: bool = True
    error_type: str | None = None
    error_message: str | None = None

    calls: list[TelemetryCall] = field(default_factory=list)

    def has_any_llm_call(self) -> bool:
        return len(self.calls) > 0

    def add_call(self, call: TelemetryCall) -> None:
        self.calls.append(call)
        self._recompute_aggregates()

    def mark_failure(self, *, error_type: str | None, error_message: str | None) -> None:
        self.ok = False
        self.error_type = error_type
        self.error_message = error_message

    def set_latency_total_ms(self, ms: int | None) -> None:
        self.latency_total_ms = ms

    def _recompute_aggregates(self) -> None:
        llm_ms = 0
        llm_ms_any = False
        in_tok = 0
        out_tok = 0
        tot_tok = 0
        tok_any = False
        cost = 0.0
        cost_any = False

        for c in self.calls:
            if isinstance(c.latency_ms, int):
                llm_ms_any = True
                llm_ms += max(0, c.latency_ms)

            if isinstance(c.input_tokens, int) or isinstance(c.output_tokens, int) or isinstance(c.total_tokens, int):
                tok_any = True
                in_tok += max(0, int(c.input_tokens or 0))
                out_tok += max(0, int(c.output_tokens or 0))
                tot_tok += max(0, int(c.total_tokens or 0))

            if isinstance(c.cost_usd, (int, float)):
                cost_any = True
                cost += float(c.cost_usd)

        self.latency_llm_ms = llm_ms if llm_ms_any else None
        self.input_tokens = in_tok if tok_any else None
        self.output_tokens = out_tok if tok_any else None
        self.total_tokens = tot_tok if tok_any else None
        self.cost_usd = round(cost, 6) if cost_any else None

