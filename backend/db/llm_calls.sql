-- LLM call telemetry (per OpenAI call attempt)
--
-- One row per OpenAI API call attempt within an `llm_runs` record.
-- Examples: intent classifier call, main chat response call.
--
-- Notes:
-- - `run_id` is a soft link to `llm_runs.id` (no FK to keep MVP schema flexible).
-- - token fields may be null on failures/timeouts.
--
CREATE TABLE IF NOT EXISTS llm_calls (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL,
    user_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    call_name TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    pricing_version TEXT NOT NULL,

    latency_ms INTEGER,

    input_tokens INTEGER,
    output_tokens INTEGER,
    total_tokens INTEGER,
    cost_usd NUMERIC(12,6),

    ok BOOLEAN NOT NULL,
    error_type TEXT,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS llm_calls_run_idx
    ON llm_calls (run_id);

CREATE INDEX IF NOT EXISTS llm_calls_user_time_idx
    ON llm_calls (user_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS llm_calls_user_call_time_idx
    ON llm_calls (user_id, call_name, occurred_at DESC);

