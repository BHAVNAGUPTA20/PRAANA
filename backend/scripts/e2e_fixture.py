"""E2E FIXTURE ONLY – prepares a disposable *_e2e database so the browser test can exercise the alert workflow.

It activates RUL-010 with a SYNTHETIC response time (60 min) through the normal governance API
(gov1 proposes, surgeon1 reviews, gov1 approves "E2E-FIXTURE-NOT-CLINICAL", gov1 activates),
then submits an NRS-2002 for a synthetic patient. This is NOT a clinical approval and must never
be run against a real database: it refuses unless the database name ends with "_e2e".
"""
import os
import sys

from sqlalchemy.engine import make_url

url = os.environ.get("PRAANA_DATABASE_URL", "")
if not make_url(url).database.endswith("_e2e") or os.environ.get("PRAANA_ENV") == "production":
    sys.exit("Refusing: e2e fixture runs only against a database whose name ends with _e2e, outside production.")

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.core.db import SessionLocal  # noqa: E402
from app.models import Episode, Person  # noqa: E402

c = TestClient(app)


def staff(u):
    code = c.get(f"/api/v1/auth/dev/totp/{u}").json()["totp"]
    r = c.post("/api/v1/auth/staff/login", json={"username": u, "password": "Praana-Demo-2026!", "totp": code})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


gov, rev, res = staff("gov1"), staff("surgeon1"), staff("resident1")
r = c.post("/api/v1/rules/RUL-010/parameters", json={"values": {"response_minutes": 60}, "note": "E2E FIXTURE – synthetic value, not clinical"}, headers=gov)
r.raise_for_status()
v = r.json()["version"]
c.post(f"/api/v1/rules/RUL-010/versions/{v}/review", headers=rev).raise_for_status()
c.post(f"/api/v1/rules/RUL-010/versions/{v}/approve", json={"protocol_id": "E2E-FIXTURE-NOT-CLINICAL", "effective_date": "2020-01-01T00:00:00Z"}, headers=gov).raise_for_status()
c.post(f"/api/v1/rules/RUL-010/versions/{v}/activate", headers=gov).raise_for_status()
with SessionLocal() as db:
    ep = db.query(Episode).join(Person).filter(Person.mrn == "SYN-1002").first()
    eid = ep.id
r = c.post(f"/api/v1/episodes/{eid}/instruments/SCR-001", json={"items": {"nutritional_status": 2, "disease_severity": 1}}, headers=res)
r.raise_for_status()
print("fixture ready:", r.json().get("total"), r.json().get("states", {}).get("RUL-010"))
