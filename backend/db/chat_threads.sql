-- Chat threads (persisted coach chat history)
--
-- Purpose:
-- - Store a user's coach chat sessions so they can resume past conversations.
-- - Keep thread metadata for a fast "History" list in the UI.
--
-- Notes:
-- - No foreign keys to keep the MVP schema flexible (and consistent with other tables here).
-- - Threads are always scoped by `user_id` in the API.

CREATE TABLE IF NOT EXISTS chat_threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    title TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_message_at TIMESTAMPTZ,
    last_message_preview TEXT
);

CREATE INDEX IF NOT EXISTS idx_chat_threads_user_updated
    ON chat_threads(user_id, updated_at DESC);

