-- Chat messages (persisted coach chat turns)
--
-- Purpose:
-- - Store each message in a thread as a separate row (scales better than a single JSON blob).
-- - Allow thumbs up/down feedback on assistant messages.
--
-- Notes:
-- - `thread_id` is not a foreign key to keep this MVP schema simple.
-- - Thumbs are stored directly on the assistant message row (single-user MVP).

CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    thumb TEXT CHECK (thumb IN ('up', 'down')),
    thumb_updated_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_thread_created
    ON chat_messages(thread_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_chat_messages_user_thread
    ON chat_messages(user_id, thread_id);

