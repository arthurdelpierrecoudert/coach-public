-- LLM run telemetry (aggregated)
--
-- One row per user-triggered "run" that may include multiple OpenAI calls:
-- - Chat message (intent + main)
-- - Activity analysis (Analyze CTA)
-- - 4-week trends analysis (Analyze CTA)
-- - Training plan definition (multi-call plan generation)
--
-- Notes:
-- - Best-effort logging: app should never depend on this table existing.
-- - Store both end-to-end latency and summed OpenAI latency.
-- - Costs are versioned via `pricing_version` so historical totals remain stable.
--
CREATE TABLE IF NOT EXISTS llm_runs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id TEXT NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),

  kind TEXT NOT NULL,
  surface TEXT NOT NULL,

  thread_id UUID,
  user_message_id UUID,
  assistant_message_id UUID,
  garmin_activity_id BIGINT,
  plan_id UUID,
  trends_week_start TEXT,
  trends_week_end TEXT,

  pricing_version TEXT NOT NULL,
  prompt_version TEXT,

  latency_total_ms INTEGER,
  latency_llm_ms INTEGER,

  input_tokens INTEGER,
  output_tokens INTEGER,
  total_tokens INTEGER,
  cost_usd NUMERIC(12,6),

  ok BOOLEAN NOT NULL,
  error_type TEXT,
  error_message TEXT,

  CONSTRAINT llm_runs_kind_check
    CHECK (kind IN ('chat', 'activity_analysis', 'trends_analysis', 'plan_definition')),
  CONSTRAINT llm_runs_surface_check
    CHECK (surface IN ('coach', 'activities', 'trends', 'plan'))
);

CREATE INDEX IF NOT EXISTS llm_runs_user_time_idx
  ON llm_runs (user_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS llm_runs_user_kind_time_idx
  ON llm_runs (user_id, kind, occurred_at DESC);

CREATE INDEX IF NOT EXISTS llm_runs_user_activity_time_idx
  ON llm_runs (user_id, garmin_activity_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS llm_runs_user_trends_end_time_idx
  ON llm_runs (user_id, trends_week_end, occurred_at DESC);

CREATE INDEX IF NOT EXISTS llm_runs_user_plan_time_idx
  ON llm_runs (user_id, plan_id, occurred_at DESC);
