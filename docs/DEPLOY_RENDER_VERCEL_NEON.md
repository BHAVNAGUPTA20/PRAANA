# Deploying PRAANA on Render + Vercel + Neon (free tiers)

Synthetic demo deployment only. Never put real patient data in a deployment with `PRAANA_DEMO_MODE=true`.

## 1. Neon (one-time, run from your own laptop – Render free tier has no shell)

1. In the Neon console open **Connection details**, choose the *pooled* or *direct* string, click **Show password**, copy it.
   It looks like `postgresql://USER:PASSWORD@ep-xxxx.REGION.aws.neon.tech/neondb?sslmode=require`.
   Do **not** reset the password. If the password contains `@ : / ? # %`, it must be URL-encoded (Neon's copy button already does this).
2. From the repo:
   ```bash
   cd backend
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   export PRAANA_ENV=development
   export PRAANA_DATABASE_URL='<the Neon URL from step 1>'
   alembic upgrade head          # creates the schema (idempotent)
   python -m app.seed demo       # reference rules + synthetic demo accounts (idempotent)
   unset PRAANA_DATABASE_URL
   ```
   `postgres://` and `postgresql://` are both accepted; the app converts them to `postgresql+psycopg://`.

## 2. Render (backend web service)

Environment → set exactly these keys (the `PRAANA_` prefix is required):

| Key | Value |
|---|---|
| `PRAANA_ENV` | `production` |
| `PRAANA_DATABASE_URL` | the Neon URL from step 1 (must include `?sslmode=require`) |
| `PRAANA_JWT_SECRET` | a random string of 32+ characters (`python -c "import secrets;print(secrets.token_urlsafe(48))"`) |
| `PRAANA_CORS_ORIGINS` | `https://praana-rho.vercel.app` (no trailing slash; comma-separate extra origins) |
| `PRAANA_DEMO_MODE` | `true` (shows OTP/TOTP codes on screen **for synthetic accounts only**) |

Save → **Manual Deploy → Deploy latest commit**.

## 3. Vercel (frontend)

Project → Settings → Environment Variables (scope **Production**, and Preview if you use it):

| Key | Value |
|---|---|
| `NEXT_PUBLIC_API_BASE` | `https://praana-smcf.onrender.com/api/v1` |
| `NEXT_PUBLIC_ENV` | `demo` |

These are baked in at build time: **Deployments → … → Redeploy** (untick "use existing build cache").
The build now fails loudly if `NEXT_PUBLIC_API_BASE` is missing, points at localhost, or lacks `/api/v1`.

## 4. Load data without a laptop

GitHub → Actions → **PRAANA provision synthetic demo patients** → Run workflow. It is idempotent and adds only what is missing:
the privacy notice, lessons, data dictionary and DRAFT rules, then the three synthetic patients. To use the clinician portal, first add a
repository secret `PRAANA_DEMO_STAFF_PASSWORD` (14+ characters, not the development password in `seed.py`). In demo mode the
authenticator code is shown on screen, so this password is the only thing protecting the demo staff accounts.

## 5. Verify

1. `https://praana-smcf.onrender.com/api/v1/health` → `"env":"production"` (first call after idle can take ~50 s).
2. `https://praana-smcf.onrender.com/api/v1/health/db` → `"database":"ok"`, `"reference_data":"ok"`, `"rules_seeded":65`, `"synthetic_users"` ≥ 15,
   `"demo_mode":true`, `"cors_origins":["https://praana-rho.vercel.app"]`.
   If it says `"database":"error"`, the `kind` tells you why:
   `authentication_failed` (wrong/masked password in the URL), `host_not_found`, `database_not_found` (Neon default DB is `neondb`),
   `schema_missing` (run step 1), `ssl_error` (add `?sslmode=require`), `bad_url_scheme`, `timeout`.
3. `https://praana-smcf.onrender.com/api/v1/notice/en` → JSON privacy notice (no error).
4. Patient app: phone `9990000001` → Send OTP → the code appears on screen → Verify.
5. Clinician portal: `nurse1` + the password you set in `PRAANA_DEMO_STAFF_PASSWORD` (or the `seed.py` password if you seeded with `app.seed demo`) → "Fill dev TOTP" → Sign in.

## Notes
- Vercel *preview* URLs (`praana-git-…vercel.app`) are not in CORS; add them to `PRAANA_CORS_ORIGINS` if needed.
- Server errors now keep their CORS headers, so the browser shows the real error instead of "Failed to fetch".
- Turn `PRAANA_DEMO_MODE` off (or delete it) before any non-synthetic use.
