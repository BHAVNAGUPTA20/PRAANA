# PRAANA — Prepare · Recover · Reconnect

An evidence-traceable perioperative cancer-surgery companion and clinical-continuity platform. It has a patient PWA, a clinician portal, a FastAPI backend with a versioned rules engine and an append-only audit trail, plus a Capacitor Android shell.

> **Status: working build for testing with synthetic data only. Not approved for clinical use.**
> No clinical rule is active in any real deployment. Every local threshold, response time and all education and notice text need approval by the institution's clinical governance (see `docs/LIMITATIONS.md`).

## What is in this repository

| Path | Contents |
|---|---|
| `backend/` | FastAPI app (`app/`), Alembic migrations, scorers, rules engine, tests (`tests/`), synthetic seed, E2E fixture script |
| `frontend/` | Next.js 15 static-export PWA: `/patient`, `/clinician`, `/emergency`; service worker; Capacitor `android/` project; Playwright E2E (`e2e/`) |
| `registers/blueprint_registers.json` | Machine-readable Blueprint v4 registers (REF, P/CLN, RULES, SCR, ALT, PAT, PTH, EDU, DPDP, MOD, TST …). IDs are preserved |
| `infra/` | `docker-compose.yml`, nginx config, `.env.example` (no secrets) |
| `scripts/build_traceability.py` | Builds the requirement → code → test → result matrix from the executed reports |
| `docs/` | Install, deployment, admin, clinician and patient guides; security and permissions; limitations; test report; progress log; `openapi.json`; traceability matrix |

## Verified state (executed in this build environment)

- Backend: **119 passed, 4 skipped** (`docs/test-results.xml`). 93 of the 97 Blueprint register tests (TST) pass. The 4 skipped tests have documented reasons.
- Browser E2E (Playwright, Chromium): **13 of 13 checks passed** (`frontend/e2e/report.json`, screenshots in `frontend/e2e/shots/`). This includes offline emergency information (TST-064) and a 7-tap check-in for a well stoma patient.
- Frontend: `tsc --noEmit` clean; `next build` static export succeeds.
- Android: the Capacitor project is generated. **No APK has been built**, because the Android SDK cannot be downloaded in this environment. See `docs/INSTALL.md` §5.

## Quick start (development, synthetic data)

```bash
# backend
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
cp ../infra/.env.example .env   # then set PRAANA_ENV=development and a local database URL
alembic upgrade head && python -m app.seed demo
uvicorn app.main:app --port 8000          # API docs: http://localhost:8000/docs

# frontend
cd ../frontend && npm ci && npm run build && npx serve out -l 3000   # or: npm run dev
```

Full instructions are in `docs/INSTALL.md`.
