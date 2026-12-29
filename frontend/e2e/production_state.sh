#!/usr/bin/env bash
# Browser test against the same state as the hosted demo: PRAANA_ENV=production, demo mode on, database filled ONLY by the
# provisioning script. Catches "works on a developer seed, hangs in production". Synthetic data, disposable *_e2e database.
# Needs frontend/out built with NEXT_PUBLIC_API_BASE=http://localhost:8000/api/v1 NEXT_PUBLIC_ENV=demo
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export PRAANA_ENV=production PRAANA_DEMO_MODE=true PRAANA_CORS_ORIGINS=http://localhost:3000
export PRAANA_DATABASE_URL="${E2E_DATABASE_URL:-postgresql+psycopg://praana:local_e2e@localhost:5432/praana_prod_e2e}"
export PRAANA_JWT_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
export PRAANA_DEMO_STAFF_PASSWORD="$(python -c 'import secrets;print(secrets.token_urlsafe(18))')"
export PRAANA_OTP_MAX_REQUESTS=50
cd "$ROOT/backend"
python - <<'PY'
import os
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
u = make_url(os.environ["PRAANA_DATABASE_URL"]); assert u.database.endswith("_e2e"), "refusing: not an _e2e database"
e = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
with e.connect() as c:
    c.execute(text(f'DROP DATABASE IF EXISTS "{u.database}" WITH (FORCE)')); c.execute(text(f'CREATE DATABASE "{u.database}"'))
PY
alembic upgrade head >/dev/null 2>&1
python -m app.seed_synthetic_patients
python -m uvicorn app.main:app --port 8000 >/tmp/praana_api_e2e.log 2>&1 & API=$!
python -m http.server 3000 --directory "$ROOT/frontend/out" >/tmp/praana_web_e2e.log 2>&1 & WEB=$!
trap 'kill $API $WEB 2>/dev/null || true' EXIT
sleep 5
python "$ROOT/frontend/e2e/production_state.py"
PRAANA_WEB=http://localhost:3000 python "$ROOT/frontend/e2e/live_check.py"  # keeps the live check itself tested
