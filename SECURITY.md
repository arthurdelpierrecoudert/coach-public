## Security Policy

### Reporting a vulnerability

If you believe you’ve found a security issue, please **do not open a public GitHub issue**.

Instead, email the maintainer with:

- A clear description of the issue and potential impact
- Steps to reproduce (proof-of-concept if possible)
- Any relevant logs/screenshots (please redact tokens/keys)

### Secrets and configuration

- **Never commit** real secrets (`.env`, API keys, passwords, service role keys).
- This repo only commits `.env.example` files with placeholder values.
- Treat these as **secrets** (backend-only):
  - `SUPABASE_SERVICE_ROLE_KEY`
  - `OPENAI_API_KEY`
  - Garmin credentials (`GARMIN_EMAIL`, `GARMIN_PASSWORD`)

### Supabase access model (important)

This app is intended to be **backend-only** for database reads/writes.

- Apply `supabase/lockdown.sql` to revoke table access from `anon` / `authenticated`.
- Never expose the service role key to the browser.

### Production hardening

- Set `COACH_ENV=production` on hosted backends.
- In production, the backend requires auth configuration (`COACH_USERS=...`) unless you explicitly set `COACH_ALLOW_INSECURE_SINGLE_USER=true` (not recommended).

