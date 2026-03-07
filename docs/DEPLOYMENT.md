## Deployment (Vercel + Render + Supabase)

This app is designed for two modes:

- **Local dev** (single-user, no auth required by backend): `COACH_ENV=development`
- **Hosted** (secure-by-default): `COACH_ENV=production` requires multi-user/auth mode (`COACH_USERS=...`)

### 1) Supabase (required)

#### Create a project

Create a new Supabase project (this is your database + auth provider).

#### Apply DB schema

In Supabase Dashboard → **SQL Editor**, run:

1. `supabase/schema.sql`
2. `supabase/lockdown.sql` (recommended: keeps DB access backend-only)

#### Configure Supabase Auth redirects

In Supabase Dashboard → **Authentication**:

- Enable Email auth (password or magic link).
- Add redirect URLs:
  - Local: `http://localhost:3000/auth/callback`
  - Vercel: `https://<your-vercel-app>.vercel.app/auth/callback`

### 2) Backend (Render)

Create a new **Web Service** from this repo.

- **Root directory**: `backend`
- **Build command**:

```bash
pip install -r requirements.txt
```

- **Start command**:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

#### Render environment variables

Set these in Render (do not commit them):

- **Required**
  - `COACH_ENV=production`
  - `SUPABASE_URL`
  - `SUPABASE_SERVICE_ROLE_KEY` (secret)
  - `OPENAI_API_KEY` (secret)
- **Garmin**
  - `GARMIN_TOKEN_ROOT=/var/data/garmin_tokens` (recommended)
  - For multi-user mode, set per-user Garmin credentials (see below)
- **CORS**
  - `CORS_ALLOW_ORIGINS=https://<your-vercel-app>.vercel.app`
- **Multi-user auth-required mode**
  - `COACH_USERS=alice` (comma-separated user_ids)
  - For each user in `COACH_USERS`, set:
    - `COACH_USER_<USERID>_SUPABASE_UID`
    - `COACH_USER_<USERID>_GARMIN_EMAIL`
    - `COACH_USER_<USERID>_GARMIN_PASSWORD`
  - Optional:
    - `COACH_ADMIN_USER_IDS=alice`

Notes:

- In production, the backend will refuse to start unless `COACH_USERS` is configured (unless you intentionally set `COACH_ALLOW_INSECURE_SINGLE_USER=true`, which is not recommended).

### 3) Frontend (Vercel)

Create a new Vercel project from this repo.

- **Root directory**: `frontend`

#### Vercel environment variables

Set these in Vercel:

- `NEXT_PUBLIC_API_URL=https://<your-render-service>.onrender.com`
- `NEXT_PUBLIC_SUPABASE_URL=https://<your-project>.supabase.co`
- `NEXT_PUBLIC_SUPABASE_ANON_KEY=<your anon key>`

### Smoke test (hosted)

1. Backend health: `GET https://<your-render-service>.onrender.com/health` returns `{"status":"ok"}`
2. Frontend loads and login works
3. Trigger a sync in the UI and verify activities appear

