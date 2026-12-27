# Security and permissions

This describes what the code does in this build. It is **not** a claim of compliance with the DPDP Act, CERT-In rules or any certification. No penetration test or external security review has been performed.

## 1. Authentication
| Actor | Method | Session |
|---|---|---|
| Patient | Phone + 6-digit OTP (HMAC-hashed at rest, attempt limit and lockout, expiry) | JWT, 24 h |
| Caregiver | Own phone + OTP + invitation id issued by the patient | JWT bound to link id and token version; revoking or changing scopes ends existing sessions immediately (TST-081) |
| Staff | Username + bcrypt password + TOTP (RFC 6238) | JWT, 15 min |
| IVR/SMS vendor | Shared channel secret (`x-praana-channel-secret`) | per request |

- Development-only helpers: the on-screen OTP (`dev_code`) and `GET /auth/dev/totp/{username}`. Both exist only when `PRAANA_ENV` is `development` or `test`. In production they are absent and the endpoint returns 404 (verified).
- Production start-up is refused if `PRAANA_JWT_SECRET` is missing or shorter than 32 characters, or if the development database credentials are in use (verified).
- No credentials are hard-coded for production. The synthetic demo password exists only in `app/seed.py demo`, which asserts it never runs in production. The first real administrator is created with `python -m app.seed admin <username>`, which prints a random one-time password and an MFA enrolment URI once.

## 2. Roles
`patient`, `caregiver`, and the staff roles `nurse, resident, surgeon, anaesthesiologist, dietitian, physiotherapist, pharmacist, coordinator` (clinical), plus `administrator, governance_lead, it_security, dpo` (non-clinical).

## 3. Permission matrix (enforced in `app/api/*` and `app/core/access.py`)
| Capability | Patient | Caregiver | Clinical staff (assigned) | Coordinator | Gov. lead | Admin | DPO / IT sec |
|---|---|---|---|---|---|---|---|
| Own record, check-in, questions | ✓ | only with scope | – | – | – | – | – |
| Register patient, assisted consent | – | – | – | ✓ | – | – | – |
| View an episode | own | scoped | ✓ if on care team | ✓ if on care team | – | – | – |
| Record observations | allow-listed self-report items only | with `symptoms` scope | ✓ | ✓ | – | – | – |
| See test results | ✓ | only with `results` scope (off by default) | ✓ | ✓ | – | – | – |
| Acknowledge / record action on alert | – | – | ✓ | ✓ | – | – | – |
| **Close alert** | – | – | ✓ except coordinator | ✗ | – | – | – |
| Discharge override | – | – | surgeon only | – | – | – | – |
| Propose rule values / review | – | – | surgeon, anaesthesiologist (review) | – | ✓ | – | – |
| **Approve / activate / retire rule** | – | – | – | – | ✓ only | – | – |
| Service metrics | – | – | – | – | ✓ | ✓ | – |
| Audit trail and chain verification | own access log | – | – | – | ✓ | – | ✓ |
| Create staff | – | – | – | – | – | ✓ | – |

## 4. Rules that cannot be bypassed in code
- **No AI actor can close an alert.** Sessions with `actor_type == "ai"` are rejected at closure. No AI service exists in this build.
- **Closing an alert needs** a permitted human role, a recorded action, a closure state from the fixed list, and an outcome of at least 5 characters. Viewing an alert is not acknowledging it.
- **Rule lifecycle:** DRAFT → REVIEWED → APPROVED → ACTIVE → RETIRED. Approval needs every local value filled, a protocol ID and an effective date, and the reviewer must be a different person from the approver. A new parameter creates a new DRAFT while the ACTIVE version keeps running.
- **Missing data is never treated as normal.** Rules record `incomplete`, and scorers never fill in missing items.
- **Caregivers never get automatic access.** They need an invitation from the patient, explicit scopes, and `results` is off by default.

## 5. Audit
- Every read of a clinical record and every write, denial, consent change, rule change and alert event creates an `AuditEvent`.
- Each event stores `prev_hash` and `hash` (SHA-256 chain). Writers are serialised with a Postgres advisory lock.
- A database trigger rejects UPDATE, DELETE and TRUNCATE on `audit_events` (tested).
- `GET /governance/audit/verify` re-computes the chain.
- Three or more denials for one account within 10 minutes notify `it_security` (TST-103).

## 6. Transport, storage and hosting — deployment responsibilities
- TLS termination, HSTS and certificate management happen at the reverse proxy.
- Disk and database encryption at rest, backups and restore drills (TST-104 not executed), hosting in India and log retention (180 days per CERT-In) are infrastructure duties outside this code.
- Postgres row-level security policies are **not** implemented. Access control lives in the application layer, with care-team checks on every episode route. Adding RLS is recommended before go-live.
- Security headers (nosniff, frame-deny, no-referrer) are set by the API and by nginx. A Content-Security-Policy still has to be tuned for the final hosting.
