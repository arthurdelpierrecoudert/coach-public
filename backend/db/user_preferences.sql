-- User preferences (app-level settings per user)
--
-- Purpose:
-- - Persist lightweight per-user toggles that affect query semantics across the app.
-- - Keep this separate from `user_profiles` because that table is written by the Garmin pipeline
--   and may have stricter constraints (e.g. `run_id`).
--
-- Current preferences:
-- - include_trail_running: when true, treat Garmin `activity_type = 'trail_running'` as part of "running"
--   everywhere the app shows running-only views and derived summaries.
--
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY,
    include_trail_running BOOLEAN NOT NULL DEFAULT true,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_user_preferences_updated_at
    ON user_preferences(updated_at DESC);

