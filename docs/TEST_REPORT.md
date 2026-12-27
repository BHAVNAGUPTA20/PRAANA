# Test execution report

**Run:** 10 Dec 2026 (UTC), build environment (Linux, Python 3.12, PostgreSQL 16.x, Node 20, Chromium via Playwright).
**Data:** synthetic only. **Evidence files:** `docs/test-results.xml` (pytest JUnit), `docs/e2e-report.json` (browser), `frontend/e2e/shots/*.png`, `docs/traceability/PRAANA_Traceability_Matrix.xlsx`.

Every result below comes from an executed run. Nothing is marked passed without being run.

## Summary
| Suite | Passed | Skipped | Failed |
|---|---|---|---|
| Blueprint register tests (TST-001…106, 97 IDs) | 93 | 4 | 0 |
| Engineering tests (security, lifecycle, audit, scoring known answers, IVR, check-in burden) | 26 | 0 | 0 |
| **Backend total** | **119** | **4** | **0** |
| Browser E2E (Playwright, Chromium) | 13 | 0 | 0 |
| Frontend type-check (`tsc --noEmit`) and static build | clean | – | – |

## Skipped, with reasons
| Test | Reason | Covered elsewhere? |
|---|---|---|
| TST-064 offline emergency | Browser behaviour | **Yes.** E2E `TST-064_emergency_info_offline` passed: page reloaded with the network disabled, and the 112 link and emergency signs were visible |
| TST-104 restore drill | Needs the deployment environment | No — to be run in staging |
| TST-105 AI-003 | AI not implemented in MVP | No |
| TST-106 AI-001 | AI not implemented in MVP | No |

## Browser checks
1. Home chooser loads.
2. Patient OTP login reaches Today.
3. **Check-in burden:** a synthetic home stoma patient with no problems finished in **7 taps** (target ≤8; about 2 s of automation; human time not measured).
4. Check-in submits and shows the next step.
5. Question stays visible.
6. Hindi screens show the draft-unvalidated banner.
7. SOS opens the emergency screen.
8. Emergency information works offline.
9. Clinician password + TOTP login reaches the worklist.
10. Patient record and discharge checklist.
11. Alert inbox and detail, with all required alert fields present (ID, triggering data, rule, severity, owner, backup, due, acknowledgement, escalation, outcome, history).
12. Rules library and verbatim rule card.
13. Governance metrics and audit hash chain verified intact.

Note: check 11 uses RUL-010 activated with a synthetic response time in the disposable `praana_e2e` database (`E2E-FIXTURE-NOT-CLINICAL`).

## Defects found and fixed during testing
- Consent purpose column too short for caregiver consents → migration `5a321625a810`.
- The check-in showed 13–18 screens for a stoma patient, which missed the ≤8-tap target. It was redesigned as one symptom screen with follow-ups (see LIMITATIONS §A.4), and two new tests enforce it.
- An E2E selector matched "Almost nothing" as "No". The test was corrected; the app needed no change.
- Production configuration now refuses short JWT secrets and the dev database credentials (verified manually; not yet an automated test).

## Not tested
- Android device or APK (no SDK access here)
- Docker images (Docker Hub not reachable)
- Load and performance
- Penetration testing
- Accessibility audit (WCAG)
- Usability testing with real patients
- Real SMS/IVR delivery
- Backup and restore
