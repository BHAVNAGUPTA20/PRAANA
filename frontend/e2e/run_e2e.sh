#!/usr/bin/env bash
# Rebuild a disposable E2E database, start API + static web, run the browser checks. Synthetic data only.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export PRAANA_ENV=development
export PRAANA_DATABASE_URL="${E2E_DATABASE_URL:-postgresql+psycopg://praana:praana_dev@localhost:5432/praana_e2e}"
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
alembic upgrade head >/dev/null
python -m app.seed demo >/dev/null
PYTHONPATH=. python scripts/e2e_fixture.py
python -m uvicorn app.main:app --port 8000 >/tmp/praana_api_e2e.log 2>&1 & API=$!
(cd "$ROOT/frontend/out" && python3 -m http.server 3000 >/tmp/praana_web_e2e.log 2>&1) & WEB=$!
trap 'kill $API $WEB 2>/dev/null || true' EXIT
sleep 4
cd "$ROOT/frontend" && python3 e2e/e2e_test.py
