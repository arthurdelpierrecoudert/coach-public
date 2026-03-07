-- Page view analytics (MVP)
--
-- Store simple route-level page views attributed to the resolved internal `user_id`.
-- Intended for lightweight product analytics (best-effort logging from the frontend).

CREATE TABLE IF NOT EXISTS page_views (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Client-local calendar date (YYYY-MM-DD) for correct "days used" and Monday-based weekly WAU.
    occurred_local_date TEXT,
    -- Client timezone offset (JS Date.getTimezoneOffset()) for debugging / auditing only.
    client_tz_offset_minutes INTEGER,
    pathname TEXT NOT NULL,
    search TEXT,
    referrer TEXT,
    session_id UUID,
    user_agent TEXT
);

CREATE INDEX IF NOT EXISTS page_views_user_time_idx
    ON page_views (user_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS page_views_user_path_time_idx
    ON page_views (user_id, pathname, occurred_at DESC);

CREATE INDEX IF NOT EXISTS page_views_user_local_date_idx
    ON page_views (user_id, occurred_local_date);

