# API reference

- Machine-readable spec: `docs/openapi.json` (OpenAPI 3; 70 paths, 82 operations). Generated from the running code with `app.openapi()`.
- Interactive docs: `http://<host>:8000/docs` (Swagger UI) and `/redoc`.
- Base path: `/api/v1`. Auth: `Authorization: Bearer <JWT>` from `/auth/otp/verify` (patients and caregivers) or `/auth/staff/login` (staff).
- Groups: auth · people, consent and rights · episodes (procedures, observations, instruments, check-in, questions, education, competencies, medicines, devices, pending results, follow-ups, outcomes, discharge, tasks) · alerts, rules and governance · registers (read-only Blueprint registers) · admin · channels (IVR webhook) · public emergency card.
- Errors: JSON `{"detail": ...}`. 401 means the session is invalid, expired or revoked. 403 means the role, assignment or scope does not allow it (audited). 409 means a conflict, such as an identity mismatch. 422 means validation failed.
