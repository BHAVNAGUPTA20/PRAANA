# Known limitations and unresolved governance

## A. Clinical governance — blocks any clinical use
1. **No rule is active.** All 65 rules are seeded as DRAFT version 1. Executable rules need local values (response times, and for class-D or local rules the thresholds themselves) taken from the institution's approved protocols. Approval and activation go through the governance console. PRAANA supplies no clinical thresholds of its own. Values proposed in the Blueprint (for example, the ECOG ≥2 trigger in RUL-015) are marked `proposed` and still require approval.
2. **RUL-010 in the E2E database only** is activated with a synthetic 60-minute response time, labelled `E2E-FIXTURE-NOT-CLINICAL`. This is done by `backend/scripts/e2e_fixture.py` so the alert screens can be tested, and it refuses any non-`_e2e` database. Pytest likewise activates rules with "TEST FIXTURE – synthetic values" in `praana_test`.
3. **All patient-facing content is DRAFT:** the 19 education items, the privacy notice (`0.1-draft`), the emergency card (content status shown on screen), and check-in wording. Each needs clinical, legal and DPO approval.
4. **Check-in symptom screen.** To meet the ≤8-tap target, module symptoms are asked on one "Any of these today?" screen. An option the patient sees but does not tick is recorded as an explicit negative (for example, stoma colour is recorded as "pink" with the patient as source). This design needs clinical sign-off. A follow-up that was never shown is never recorded, so missing data stays missing.
5. **Instrument scoring needs verification against licensed or official versions:** QoR-15 reverse items, NEWS2 Scale 2 (requires clinician documentation), and Caprini version. EORTC QLQ responses are stored unscored until a licence is in place.
6. **The service-hours text is a DEMO VALUE and the hospital emergency number is a visible placeholder** until the institution configures them.

7. **Check-in additions of December 2026** (nausea, fever or chills with optional temperature, "could not get out of bed or walk") use existing dictionary items and DRAFT wording. They need the same clinical sign-off as the rest of the check-in.
8. **Emergency answers with no active rule** create a nurse task (`CHECKIN-REDFLAG`) and put the patient at the top of the worklist. Nobody is paged: a task has no timer or escalation until RUL-048 is approved and activated.
9. **No structured fasting or medication instructions.** The app shows only the medicine list staff enter. Procedure-specific instructions need approved content first.

10. **Check-ins waiting to be sent** are kept unencrypted on the phone until PRAANA can be reached, including after sign-out. Review this before use on shared phones.

## B. Features not built
| Item | Status |
|---|---|
| AI services (MOD-021; AI-001…) | Not implemented. TST-105 and TST-106 are skipped |
| HIS / LIS / FHIR integration (MOD-024) | Not implemented. Data is entered in PRAANA |
| Real SMS / IVR vendor | Console provider only, so **no real phone can receive a code**. The app now says so; the IVR webhook and channel secret are implemented and tested |
| Android APK | Project generated; build blocked here because the Android SDK host is not reachable from this environment |
| Postgres row-level security | Not implemented (application-layer checks only) |
| Automated erasure (DPDP-012) | Erasure requests are logged to the DPO queue; deletion is manual |
| Change-password / staff MFA reset flows | Not implemented; the admin re-creates the account |
| Ward board, role-specific dashboards | Clinician views are shared, with role-based actions |
| PROM schedules, day-30 and day-90 automation | Outcomes are recorded manually |
| Garhwali and Kumaoni | Not implemented. Needs a human translator and clinical language validation; no machine translation is shown to patients |
| Validated Hindi | UI strings are marked draft-unvalidated; clinical content shows in English with a notice |

## C. Partially met register tests
- **TST-078** (identity mismatch): the API returns 409 and writes an audit entry. No task record is created, because tasks require an episode.
- **TST-097** (Hindi notice): falls back to the English draft, flagged `fallback: true`.
- **TST-101** (erasure): produces a note and DPO queue item only.
- **TST-104** (restore drill): infrastructure task, not executed.
- **TST-064** (offline emergency): covered by the browser E2E test, which passed. The backend test is skipped by design.

## D. Organisational items (DPDP and operations)
- Privacy impact assessment, processor contracts, breach-notification process, DPO contact, grievance SLAs, CERT-In reporting process and log retention, hosting location, and ethics committee approval for any evaluation. See the DPDP sheet of the traceability matrix.
- No penetration test or accessibility audit (WCAG) has been done. Usability testing with patients and caregivers has not been done.
