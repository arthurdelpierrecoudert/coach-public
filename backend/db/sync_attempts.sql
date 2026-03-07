-- Sync attempts (successful + failed)
--
-- Purpose:
-- - Track user-initiated sync attempts, including failures (which are not represented in extraction_runs).
-- - Support admin analytics (sync/week, failure rate).
--
-- Notes:
-- - Best-effort logging; the app should never depend on this table existing.
-- - `run_id` links to `extraction_runs.id` when available (success path).
--
CREATE TABLE IF NOT EXISTS sync_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ok BOOLEAN NOT NULL,
    force_full BOOLEAN NOT NULL DEFAULT false,
    run_id UUID,
    is_incremental BOOLEAN,
    activities_count INTEGER,
    error_type TEXT,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS sync_attempts_user_time_idx
    ON sync_attempts (user_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS sync_attempts_user_ok_time_idx
    ON sync_attempts (user_id, ok, occurred_at DESC);

