# Installation guide

## 1. Prerequisites
- Python 3.12, Node 20, PostgreSQL 16 (or Docker + Docker Compose).
- For Android: JDK 17 and Android Studio (or the Android command-line SDK, platform 35, build-tools 35).

## 2. Database
```sql
CREATE ROLE praana LOGIN PASSWORD '<choose>';
CREATE DATABASE praana OWNER praana;
CREATE DATABASE praana_test OWNER praana;   -- used by pytest; the tests wipe it on every run
```
Migrations (`backend/alembic/versions`):
1. `a1044630e60c` creates the initial schema.
2. `b2_audit_append_only` adds a trigger that blocks UPDATE, DELETE and TRUNCATE on `audit_events`.
3. `5a321625a810` widens `consents.purpose`.

## 3. Backend
```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp ../infra/.env.example .env      # edit it: PRAANA_ENV, PRAANA_DATABASE_URL, PRAANA_JWT_SECRET, PRAANA_CORS_ORIGINS
alembic upgrade head
python -m app.seed reference       # parameters, rules (all DRAFT), draft notice, draft education
python -m app.seed demo            # development only: synthetic staff and 3 synthetic patients (refuses in production)
uvicorn app.main:app --port 8000
```
- **Real deployment:** do not run `demo`. Create the first administrator with `python -m app.seed admin <username>`. It prints a one-time random password and an MFA enrolment URI once, and refuses if a real administrator already exists. The administrator then creates other staff through `POST /admin/staff`.
- Interactive API docs are at `/docs`. The static spec is `docs/openapi.json` (70 paths, 82 operations).
- Synthetic staff: `nurse1, resident1, surgeon1, anaes1, diet1, physio1, pharm1, nav1, admin1, gov1, dpo1, sec1`. All use the development password `Praana-Demo-2026!`, which exists only in the demo seed and is refused in production. In development the staff login screen has a "Fill dev TOTP" helper (`GET /auth/dev/totp/{username}`). It returns 404 when `PRAANA_ENV=production`.
- Synthetic patients: phones `9990000001` (home, stoma), `9990000002` (preparing), `9990000003` (post-op). In development the OTP is shown on screen and labelled as a development code.

## 4. Frontend (PWA)
```bash
cd frontend
npm ci
cp .env.example .env.local         # NEXT_PUBLIC_API_BASE=http://localhost:8000/api/v1
npm run dev                        # or: npm run build → static site in out/
```
The service worker (`public/sw.js`) caches the app shell and the emergency card. It never caches `/api/` data.

## 5. Android (Capacitor)
The `android/` project is already generated (`npx cap add android`). On a machine with the Android SDK:
```bash
cd frontend
NEXT_PUBLIC_API_BASE=https://<your-host>/api/v1 NEXT_PUBLIC_ENV=production npm run build
npx cap sync android
cd android && ./gradlew assembleDebug        # → app/build/outputs/apk/debug/app-debug.apk
# release: configure signing in android/app/build.gradle with a keystore kept OUTSIDE the repo, then ./gradlew bundleRelease
```
**Not done here:** the build environment's network policy blocks the Android SDK host (dl.google.com), so no APK was produced or tested on a device.

## 6. Tests
```bash
cd backend && pytest -q --junitxml=../docs/test-results.xml      # needs praana_test DB
cd ../frontend && bash e2e/run_e2e.sh                            # rebuilds a disposable praana_e2e DB, starts API + web, runs Playwright
python ../scripts/build_traceability.py                          # regenerates docs/traceability/*
```
`e2e/run_e2e.sh` runs `backend/scripts/e2e_fixture.py`. That script activates **RUL-010 with a synthetic 60-minute response time** so the alert screens can be tested. It refuses any database whose name does not end in `_e2e`.

## 7. Docker
See `docs/DEPLOYMENT.md`.
