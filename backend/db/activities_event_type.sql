-- Add Garmin event type fields to activities.
--
-- Garmin get_activity() can include `eventTypeDTO`, e.g.:
--   { "typeId": 1, "typeKey": "race", "sortOrder": 5 }
--
-- We store the normalized key so the UI can mark race activities.

ALTER TABLE activities
    ADD COLUMN IF NOT EXISTS event_type_key TEXT,
    ADD COLUMN IF NOT EXISTS event_type_id INT;

CREATE INDEX IF NOT EXISTS idx_activities_event_type
    ON activities(user_id, event_type_key);

