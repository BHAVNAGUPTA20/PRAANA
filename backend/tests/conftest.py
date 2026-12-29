import os

os.environ["PRAANA_ENV"] = "test"
os.environ["PRAANA_DATABASE_URL"] = os.environ.get("PRAANA_TEST_DATABASE_URL", "postgresql+psycopg://praana:praana_dev@localhost:5432/praana_test")
os.environ["PRAANA_OTP_MAX_REQUESTS"] = "1000"  # helpers sign in repeatedly; the limit has its own test
os.environ["PRAANA_JWT_SECRET"] = "test-secret-not-for-production"

from datetime import datetime, timedelta, timezone  # noqa: E402

import pyotp  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()
from app.core import db as dbmod  # noqa: E402
from app import models as m  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_demo, seed_reference  # noqa: E402

HERE = os.path.dirname(os.path.dirname(__file__))


@pytest.fixture(scope="session", autouse=True)
def migrated():
    eng = dbmod.reset_engine(os.environ["PRAANA_DATABASE_URL"])
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def clean(migrated):
    eng = dbmod.engine()
    with eng.begin() as c:
        tables = [r[0] for r in c.execute(text("select tablename from pg_tables where schemaname='public' and tablename<>'alembic_version'"))]
        c.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        c.execute(text("TRUNCATE " + ",".join(tables) + " RESTART IDENTITY CASCADE"))
        c.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
    db = dbmod.SessionLocal()
    seed_reference(db)
    seed_demo(db)
    db.close()
    yield


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    s = dbmod.SessionLocal()
    yield s
    s.close()


class H:
    """Test helpers – all data synthetic."""

    def __init__(self, client, db):
        self.c, self.db = client, db
        self._tok = {}

    def staff(self, username):
        if username not in self._tok:
            u = self.db.query(m.User).filter_by(username=username).one()
            r = self.c.post("/api/v1/auth/staff/login", json={"username": username, "password": "Praana-Demo-2026!", "totp": pyotp.TOTP(u.totp_secret).now()})
            assert r.status_code == 200, r.text
            self._tok[username] = {"Authorization": f"Bearer {r.json()['token']}"}
        return self._tok[username]

    def patient(self, phone):
        r = self.c.post("/api/v1/auth/otp/request", json={"phone": phone})
        code = r.json()["dev_code"]
        r = self.c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": code})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def episode(self, mrn):
        self.db.expire_all()
        p = self.db.query(m.Person).filter_by(mrn=mrn).one()
        return self.db.query(m.Episode).filter_by(person_id=p.id).one()

    def new_patient(self, name="Test Patient (synthetic)", phone="9991112222", dob="1960-01-01", sex="female", mrn=None, codes=None, consent=True, surgery_in_days=10):
        nav = self.staff("nav1")
        r = self.c.post("/api/v1/persons", json={"full_name": name, "phone": phone, "dob": dob, "sex": sex, "mrn": mrn or f"T-{phone}"}, headers=nav)
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        team = [u.id for u in self.db.query(m.User).filter(m.User.username.in_(["nurse1", "resident1", "surgeon1", "anaes1", "diet1", "physio1", "pharm1"])).all()]
        sd = (datetime.now(timezone.utc) + timedelta(days=surgery_in_days)).isoformat()
        r = self.c.post("/api/v1/episodes", json={"person_id": pid, "surgery_date": sd, "care_team": team}, headers=nav)
        assert r.status_code == 200, r.text
        eid = r.json()["id"]
        if consent:
            r = self.c.post("/api/v1/consents", json={"person_id": pid, "decisions": {"care_monitoring": True}, "notice_version": "0.1-draft",
                                                       "given_by": "assisted", "witness": "Synthetic witness"}, headers=nav)
            assert r.status_code == 200, r.text
        if codes:
            r = self.c.post(f"/api/v1/episodes/{eid}/procedures", json={"kind": "planned", "codes": codes}, headers=self.staff("surgeon1"))
            assert r.status_code == 200, r.text
        return pid, eid

    def activate(self, rule_id, **values):
        """Run the full governance lifecycle with SYNTHETIC TEST VALUES (not clinical thresholds)."""
        gov, rev = self.staff("gov1"), self.staff("surgeon1")
        keys = self.c.get(f"/api/v1/rules/{rule_id}", headers=gov).json()[-1]["parameters"].keys()
        if "response_minutes" in keys:
            values.setdefault("response_minutes", 60)
        if values:
            r = self.c.post(f"/api/v1/rules/{rule_id}/parameters", json={"values": values, "note": "TEST FIXTURE – synthetic values"}, headers=gov)
            assert r.status_code == 200, r.text
            v = r.json()["version"]
        else:
            v = self.c.get(f"/api/v1/rules/{rule_id}", headers=gov).json()[-1]["version"]
        assert self.c.post(f"/api/v1/rules/{rule_id}/versions/{v}/review", headers=rev).status_code == 200
        r = self.c.post(f"/api/v1/rules/{rule_id}/versions/{v}/approve", json={"protocol_id": "TEST-PROTOCOL", "effective_date": "2020-01-01T00:00:00Z"}, headers=gov)
        assert r.status_code == 200, r.text
        r = self.c.post(f"/api/v1/rules/{rule_id}/versions/{v}/activate", headers=gov)
        assert r.status_code == 200, r.text

    def obs(self, eid, param, value, headers=None, **kw):
        r = self.c.post(f"/api/v1/episodes/{eid}/observations", json={"param_id": param, "value": value, **kw}, headers=headers or self.staff("nurse1"))
        return r

    def instr(self, eid, scr, items, headers=None):
        return self.c.post(f"/api/v1/episodes/{eid}/instruments/{scr}", json={"items": items}, headers=headers or self.staff("resident1"))

    def actual(self, eid, **body):
        body.setdefault("kind", "actual")
        return self.c.post(f"/api/v1/episodes/{eid}/procedures", json=body, headers=self.staff("surgeon1"))

    def alerts(self, eid, rule=None):
        self.db.expire_all()
        q = self.db.query(m.Alert).filter_by(episode_id=eid)
        if rule:
            q = q.filter_by(rule_id=rule)
        return q.all()

    def tasks(self, eid, rule=None):
        self.db.expire_all()
        q = self.db.query(m.Task).filter_by(episode_id=eid)
        if rule:
            q = q.filter_by(source=rule)
        return q.all()


@pytest.fixture
def h(client, db):
    return H(client, db)
