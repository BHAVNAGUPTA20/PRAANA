# Administrator and governance guide

## 1. First set-up
1. Deploy (see `DEPLOYMENT.md`) and run `alembic upgrade head`, then `python -m app.seed reference`.
2. Create the first administrator with `python -m app.seed admin <username>`. Store the printed password safely and enrol the TOTP URI in an authenticator app.
3. Create staff with `POST /api/v1/admin/staff` (`username`, `display_name`, `role`, `password`). The response returns the MFA enrolment URI **once**. Give it to the staff member in person.
4. Set the local service values in the environment: hospital emergency number, service hours text and CORS origin. Until they are set, patients see a visible placeholder and a "DEMO VALUE" label.

## 2. Rule governance (governance lead)
Open **Rules library** in the clinician portal. Each rule shows its Blueprint card verbatim, its versions and any missing local values.

1. **Propose values** (governance lead, surgeon or anaesthesiologist). Enter each local value from your approved protocol, with a change note citing the protocol section. This creates or updates a DRAFT version.
2. **Review** (governance lead, surgeon or anaesthesiologist): DRAFT → REVIEWED.
3. **Approve** (governance lead only, and a different person from the reviewer). Enter the protocol ID and effective date. Approval is refused while any local value is empty.
4. **Activate** (governance lead): APPROVED → ACTIVE. From this moment the rule is evaluated for every episode in its population.
5. **Retire** stops a version. Changing a parameter later creates a new DRAFT; the ACTIVE version keeps running until the new one is activated.

Guidance:
- Activate in small groups, starting with workflow rules (RUL-001/002) and red-flag rules. Watch **Service safety** for overdue acknowledgements and false-positive closures before adding more.
- `GET /rules/{id}/evaluations` (governance lead) shows every evaluation (fired, not_fired or incomplete) with its inputs, for audit and calibration.

## 3. Service safety (governance lead, administrator)
The **Service safety** page shows:
- open alerts by tier and by state
- unacknowledged overdue alerts and alerts ever escalated
- median time to acknowledge
- false-positive closures and discharge overrides
- rule versions by status

**Run escalation ladder now** triggers the same job that runs in the background (every 30 seconds by default, `PRAANA_ESCALATION_LOOP_SECONDS`). The ladder is owner → backup → surgeon → governance lead.

## 4. Audit (governance lead, DPO, IT security)
**Audit trail** lists recent events. **Verify hash chain** re-computes the SHA-256 chain and reports `valid` and the number of events checked. The database refuses edits and deletes on the audit table. Viewing the audit trail is itself audited.

## 5. Rights requests (DPO)
`GET /api/v1/rights-requests` lists access, correction, erasure, grievance and nomination requests. Erasure is manual in this build; record the outcome on the request.

## 6. Notifications
`GET /api/v1/admin/notifications` shows the outbox and delivery status. With the `console` provider, messages are only logged. A real SMS or IVR adapter must be added in `app/services/notify.py` and contracted with a vendor. The IVR webhook needs the channel secret header.

## 7. Routine checks
- Daily: overdue and escalated alerts; failed notifications.
- Weekly: audit chain verification; repeated-denial notifications to IT security.
- Monthly: discharge overrides review (RUL-044/045), rule evaluation sample, false-positive closures.
