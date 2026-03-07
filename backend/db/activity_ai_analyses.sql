-- Activity AI analyses (persisted coach debriefs)
--
-- Purpose:
-- - Store activity-detail "Analyze" outputs so the user doesn't have to re-run analysis.
-- - Keyed by (user_id, garmin_activity_id, as_of_date, prompt_version) so prompt changes don't
--   silently reuse older-style analyses.
--
-- Notes:
-- - `as_of_date` is stored as TEXT (YYYY-MM-DD) to match other date fields in this schema.
-- - We intentionally do NOT FK to activities.id; the natural key is (user_id, garmin_activity_id).

CREATE TABLE IF NOT EXISTS activity_ai_analyses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    garmin_activity_id BIGINT NOT NULL,
    as_of_date TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    analysis_text TEXT NOT NULL,
    model TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(user_id, garmin_activity_id, as_of_date, prompt_version)
);

CREATE INDEX IF NOT EXISTS idx_activity_ai_analyses_user_activity
    ON activity_ai_analyses(user_id, garmin_activity_id);

CREATE INDEX IF NOT EXISTS idx_activity_ai_analyses_user_asof
    ON activity_ai_analyses(user_id, as_of_date);

