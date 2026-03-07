## Architecture digest

This is a short, contributor-friendly overview of how Coach works.

### Big picture

- **Frontend** (`frontend/`): Next.js app that handles UI + Supabase Auth session.
- **Backend** (`backend/`): FastAPI API that:
  - validates the Supabase access token (hosted mode),
  - pulls data from Garmin on demand,
  - reads/writes the Supabase database using the **service role key**,
  - calls OpenAI for “explanations” (chat + analyses), not for business logic.
- **Supabase**: Postgres + Auth. DB schema is in `supabase/schema.sql`.

### Security model (intended)

- The browser only receives:
  - `NEXT_PUBLIC_SUPABASE_ANON_KEY` (public key)
  - Supabase access tokens for the signed-in user (short-lived)
- The browser should **not** have direct table access.
  - After applying schema, run `supabase/lockdown.sql` to revoke `anon/authenticated` table privileges.
- The backend holds privileged credentials:
  - `SUPABASE_SERVICE_ROLE_KEY`
  - `OPENAI_API_KEY`
  - Garmin credentials

### User identity and scoping

- Supabase Auth provides a **UID** (JWT `sub`).
- The backend maps that UID to an internal `user_id` via an env allowlist registry (`COACH_USERS=...` + per-user vars).
- All DB reads/writes are scoped by `user_id`.

### Core flows

#### Garmin sync (on demand)

1. User clicks “Sync”
2. Frontend calls `POST /api/sync`
3. Backend logs into Garmin (using configured credentials), extracts activities + metrics, and upserts rows to Supabase.

#### Activities + trends

- Activities are stored as one row per Garmin activity (plus JSONB for laps/zones/weather).
- The UI lists activities and shows details, plus a 4-week summary view.

#### AI surfaces (chat + analyses)

- Chat is persisted as `chat_threads` + `chat_messages` so users can resume conversations.
- Activity and trend analyses can be generated on demand and persisted for reuse.
- LLM telemetry is recorded in `llm_runs` / `llm_calls` (enabled by default).

### Why there are two “modes”

- **Local**: simple setup (`COACH_ENV=development`), allows running single-user without auth-required backend enforcement.
- **Hosted**: secure-by-default (`COACH_ENV=production`), requires auth configuration (`COACH_USERS=...`) unless explicitly overridden.

