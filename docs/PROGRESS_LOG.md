# Development progress log and implementation checklist

Continue from this log and the repository. Do not restart or replace working modules without checking their dependencies (`docs/traceability`).

## Log
| # | Step | Result / evidence |
|---|---|---|
| 1 | Repository scaffold; Blueprint v4 registers exported to `registers/blueprint_registers.json` (IDs preserved) | Done |
| 2 | PostgreSQL schema (FHIR-aligned resources, versioned observations, append-only hash-chained audit) + 3 Alembic migrations | Applied to `praana`, `praana_test`, `praana_e2e` |
| 3 | Auth: patient/caregiver OTP; staff password + TOTP; token versioning for caregiver revocation | Tested |
| 4 | Data dictionary validation (100 CLN parameters), unit aliases, versioned corrections, staleness | Tested |
| 5 | 16 instruments: deterministic scorers; EORTC stored unscored | Known-answer tests pass |
| 6 | Rules engine: 65 rules, JSON definitions with verbatim Blueprint cards, lifecycle DRAFT→…→RETIRED, `incomplete` state | Tested; **0 rules active by default** |
| 7 | Alerts (26 ALT), tasks, escalation ladder, human-only closure | Tested |
| 8 | Pathways PTH-001…009, check-in (PAT items), questions, education, discharge checklist, pending results, outcomes | Tested |
| 9 | DPDP features: layered notice, per-purpose consent, withdrawal, rights requests, data summary, denial monitoring | Tested (erasure manual) |
| 10 | IVR webhook with channel secret | Tested |
| 11 | Backend register + engineering tests | 117 passed / 4 skipped (first full run) |
| 12 | Next.js PWA: patient app, clinician portal, offline emergency page, service worker, manifest, icons | Build + tsc clean |
| 13 | Capacitor Android project generated | APK **not** built (SDK host blocked) |
| 14 | Playwright E2E with disposable DB + fixture | 12/12 first run; then check-in burden failed (16 taps) |
| 15 | Check-in redesigned to screen + follow-ups; tap-budget tests added | 119 passed / 4 skipped; E2E 13/13, 7 taps |
| 16 | Production hardening: secret length and dev-credential guard; admin bootstrap command | Verified manually |
| 17 | OpenAPI export, Dockerfiles, compose, nginx, `.env.example`, docs, traceability matrix | Written; Docker build **not executed** (registry blocked) |

## Implementation checklist
- [x] Patient PWA (login, consent, Today, check-in, Learn, Ask, caregivers, privacy, language, SOS, offline queue)
- [x] Clinician portal (worklist, alerts, tasks, patient record, discharge, rules governance, service safety, audit)
- [x] Backend REST API + OpenAPI (70 paths / 82 operations)
- [x] Rules engine with governance lifecycle; no invented thresholds
- [x] Append-only audit with chain verification
- [x] Tests executed with reports; traceability matrix generated from results
- [ ] Android APK build and device test — needs a machine with the Android SDK
- [ ] Docker image build and staging deployment — needs registry access
- [ ] Real SMS/IVR vendor adapter
- [ ] HIS/FHIR integration gateway
- [ ] Postgres RLS policies
- [ ] Change-password / MFA reset flows
- [ ] Governance approval of rules, content, notice; PIA; ethics
- [ ] Hindi validation; accessibility and usability testing with patients
- [ ] AI services (deliberately deferred)
