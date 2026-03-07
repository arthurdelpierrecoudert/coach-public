## Coach (Running Coach MVP)

Monorepo: **FastAPI backend** (`backend/`) + **Next.js frontend** (`frontend/`) with **Supabase (Postgres + Auth)**.

### What you get

- **On-demand Garmin sync** (server-side) into Supabase tables
- **Activities + summaries** in a clean UI
- **Coach chat** backed by OpenAI (telemetry tables like `llm_calls` enabled by default)

### Quickstart (local)

#### Prereqs

- **Python** 3.12+
- **Node.js** 20+
- A **Supabase project** (free tier is fine)
- Optional but recommended: **Docker Desktop** (only if you want to use the Supabase CLI locally)

#### 1) Clone

```bash
git clone <your-fork-url>
cd coach
```

#### 2) Create Supabase project + apply schema

1. Create a new Supabase project.
2. In Supabase Dashboard → **SQL Editor**, run:
   - `supabase/schema.sql`
   - then `supabase/lockdown.sql` (recommended: keeps DB access backend-only)
3. In Supabase Dashboard → **Authentication**:
   - Enable **Email** provider (password or magic link).
   - Add redirect URLs:
     - `http://localhost:3000/auth/callback`

#### 3) Backend (FastAPI)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Edit `backend/.env` and fill:

- **Required**: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `OPENAI_API_KEY`
- **Garmin**: `GARMIN_EMAIL`, `GARMIN_PASSWORD`
- **Local dev**: leave `COACH_ENV=development`

Run the API:

```bash
uvicorn app.main:app --reload --app-dir backend --port 8000
```

Health check: `GET http://localhost:8000/health`

#### 4) Frontend (Next.js)

```bash
cd frontend
npm install
cp .env.example .env.local
```

Edit `frontend/.env.local`:

- `NEXT_PUBLIC_SUPABASE_URL`
- `NEXT_PUBLIC_SUPABASE_ANON_KEY`
- `NEXT_PUBLIC_API_URL=http://localhost:8000`

Run:

```bash
npm run dev
```

Open `http://localhost:3000`

### Deploy (Vercel + Render)

- **Frontend**: Vercel (`frontend/`)
- **Backend**: Render (`backend/`)

See `docs/DEPLOYMENT.md` for the exact env var lists and Supabase Auth redirect URLs to configure.

### Security notes (read before hosting)

- **Never** put `SUPABASE_SERVICE_ROLE_KEY` in the frontend or any `NEXT_PUBLIC_*` variable.
- Hosted deployments should run with **auth required**:
  - Set `COACH_ENV=production`
  - Configure `COACH_USERS` + per-user env vars (see `backend/.env.example`)
- `supabase/lockdown.sql` revokes direct browser access to tables so data access stays **backend-only**.

### Architecture

If you want the “how it works” overview, start here:

- `docs/ARCHITECTURE.md`
- `docs/VALUE_PROPOSITION.md`

