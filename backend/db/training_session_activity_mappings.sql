-- Training session ↔ Garmin activity mappings
--
-- Purpose:
-- - Persist the user's mapping of a planned training session (from a specific generated plan)
--   to a completed Garmin activity.
-- - Enable "DONE / MISSED / PLANNED" status in the Training "Program this week" UI.
--
-- Design:
-- - Scoped to a specific training plan (plan_id) so mappings do NOT carry across plan regenerations.
-- - Natural session key supports future expansion (multiple sessions per day, partial plan edits):
--   (user_id, plan_id, week_number, day, session_index, planned_date)
-- - Enforce 1:1 mapping between a Garmin activity and a planned session within a plan:
--   UNIQUE(user_id, plan_id, garmin_activity_id)
--
CREATE TABLE IF NOT EXISTS training_session_activity_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    plan_id UUID NOT NULL,
    week_number INT NOT NULL,
    day TEXT NOT NULL,
    session_index INT NOT NULL DEFAULT 0,
    planned_date TEXT NOT NULL,
    garmin_activity_id BIGINT NOT NULL,
    garmin_activity_name TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual', -- 'manual' | 'auto'
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(user_id, plan_id, week_number, day, session_index),
    UNIQUE(user_id, plan_id, garmin_activity_id)
);

CREATE INDEX IF NOT EXISTS idx_ts_activity_mappings_user_plan
    ON training_session_activity_mappings(user_id, plan_id);

CREATE INDEX IF NOT EXISTS idx_ts_activity_mappings_user_plan_week
    ON training_session_activity_mappings(user_id, plan_id, week_number);

CREATE INDEX IF NOT EXISTS idx_ts_activity_mappings_user_plan_date
    ON training_session_activity_mappings(user_id, plan_id, planned_date);

