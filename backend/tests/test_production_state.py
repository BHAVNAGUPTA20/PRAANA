"""Regressions for the production outage of December 2026: patients were provisioned but reference data was not,
so /notice/en failed and the app stayed on "Loading…" after sign-in. Synthetic data only."""
from datetime import datetime

import pytest
from sqlalchemy import select, text

from app import models as m
from app import seed_synthetic_patients as provision
from app.core import db as dbmod
from app.core.config import get_settings

PW = "Local-Test-Only-Passphrase-1"


@pytest.fixture
def empty_db(clean):
    with dbmod.engine().begin() as c:
        tables = [r[0] for r in c.execute(text("select tablename from pg_tables where schemaname='public' and tablename<>'alembic_version'"))]
        c.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        c.execute(text("TRUNCATE " + ",".join(tables) + " RESTART IDENTITY CASCADE"))
        c.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_missing_reference_data_is_reported_not_a_500(empty_db, client):
    r = client.get("/api/v1/notice/en")
    assert r.status_code == 503 and "privacy notice" in r.json()["detail"]
    assert client.get("/api/v1/health/db").json()["reference_data"] == "missing"


def test_provisioning_an_empty_database_gives_three_working_patients(empty_db, h, client, monkeypatch):
    monkeypatch.delenv("PRAANA_DEMO_STAFF_PASSWORD", raising=False)
    provision.main()
    provision.main()  # idempotent
    assert client.get("/api/v1/health/db").json()["reference_data"] == "ok"
    assert h.db.query(m.Episode).count() == 3 and h.db.query(m.User).filter(m.User.role != "patient").count() == 0
    for phone, phase in (("9990000001", "RECOVER"), ("9990000002", "PREPARE"), ("9990000003", "RECOVER")):
        auth = h.patient(phone)
        ep = client.get("/api/v1/me", headers=auth).json()["episodes"][0]["id"]
        assert client.get("/api/v1/consents", headers=auth).json()["consents"] == {}
        n = client.get("/api/v1/notice/en").json()
        assert client.post("/api/v1/consents", json={"decisions": {"care_monitoring": True}, "notice_version": n["version"]}, headers=auth).status_code == 200
        assert client.get(f"/api/v1/episodes/{ep}/patient-view", headers=auth).json()["phase"] == phase
        assert client.get(f"/api/v1/episodes/{ep}/checkin", headers=auth).json()["items"]
        assert client.get(f"/api/v1/episodes/{ep}/education", headers=auth).json()


def test_provisioned_staff_need_a_private_password(empty_db, h, client, monkeypatch):
    import pyotp
    for bad in ("short", "Praana-Demo-2026!"):
        monkeypatch.setenv("PRAANA_DEMO_STAFF_PASSWORD", bad)
        with pytest.raises(SystemExit):
            provision.main()
    monkeypatch.setenv("PRAANA_DEMO_STAFF_PASSWORD", PW)
    provision.main()
    nurse = h.db.query(m.User).filter_by(username="nurse1").one()
    body = {"username": "nurse1", "totp": pyotp.TOTP(nurse.totp_secret).now()}
    assert client.post("/api/v1/auth/staff/login", json={**body, "password": "Praana-Demo-2026!"}).status_code == 401
    tok = client.post("/api/v1/auth/staff/login", json={**body, "password": PW}).json()["token"]
    assert len(client.get("/api/v1/episodes", headers={"Authorization": f"Bearer {tok}"}).json()) == 3


def test_emergency_answer_reaches_staff_even_with_no_active_rules(h, client):
    eid = h.episode("SYN-1001").id
    pt, nurse = h.patient("9990000001"), h.staff("nurse1")
    r = client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "yes"}}, headers=pt).json()
    assert r["emergency"] and "112" in r["next_step"] and not h.alerts(eid)
    tasks = [t for t in client.get("/api/v1/tasks", headers=nurse).json() if t["source"] == "CHECKIN-REDFLAG"]
    assert len(tasks) == 1 and tasks[0]["mine"]
    top = client.get("/api/v1/episodes", headers=nurse).json()[0]
    assert top["id"] == eid and top["emergency_open"] and top["attention"]


def test_fever_nausea_and_mobility_are_recorded_and_visible(h, client):
    eid = h.episode("SYN-1003").id
    pt, nurse = h.patient("9990000003"), h.staff("nurse1")
    a = {"redflag": "no", "pain": 3, "symptoms": ["fever", "nausea", "not_moving"], "nausea": "moderate", "temp": "38.2"}
    assert client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": a}, headers=pt).status_code == 200
    obs = {o["param_id"]: o["value"] for o in client.get(f"/api/v1/episodes/{eid}/observations", headers=nurse).json()}
    assert obs["CLN-096"]["v"] == 38.2 and obs["CLN-039"]["v"] == "moderate"
    shown = client.get(f"/api/v1/episodes/{eid}/checkins", headers=nurse).json()[0]["answers"]
    assert "not out of bed" in next(x["value"] for x in shown if x["key"] == "symptoms")
    assert client.get(f"/api/v1/episodes/{eid}/checkins", headers=pt).status_code == 403
    r = client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"symptoms": ["fever"], "temp": "hot"}}, headers=pt)
    assert r.status_code == 422


def test_questions_and_results_cannot_be_changed_through_another_patient(h, client):
    e1, (_, e2) = h.episode("SYN-1001").id, h.new_patient()
    q = client.post(f"/api/v1/episodes/{e1}/questions", json={"text": "Synthetic question"}, headers=h.patient("9990000001")).json()["id"]
    nurse = h.staff("nurse1")
    assert client.post(f"/api/v1/episodes/{e2}/questions/{q}/answer", json={"answer": "wrong patient"}, headers=nurse).status_code == 404
    assert client.post(f"/api/v1/episodes/{e2}/questions/{q}/route", json={"category": "x", "assigned_role": "nurse"}, headers=nurse).status_code == 404
    assert client.post(f"/api/v1/episodes/{e1}/questions/{q}/answer", json={"answer": "ok"}, headers=nurse).status_code == 200


def test_demo_caregiver_codes_only_for_reserved_invited_numbers(h, client, monkeypatch):
    pt = h.patient("9990000001")
    for phone in ("9990000101", "9876543210"):
        client.post("/api/v1/caregivers", json={"name": "Synthetic", "relationship": "son", "phone": phone, "scopes": ["reminders"]}, headers=pt)
    s = get_settings()
    monkeypatch.setattr(s, "env", "production")
    monkeypatch.setattr(s, "demo_mode", True)
    ask = lambda n: client.post("/api/v1/auth/otp/request", json={"phone": n}).json()  # noqa: E731
    assert "dev_code" in ask("9990000101")
    assert "dev_code" not in ask("9876543210") and ask("9876543210")["delivery"] == "not_configured"  # invited, but could be a real phone
    assert "dev_code" not in ask("9990000102")  # reserved, but nobody invited it
    h.db.add(m.Person(full_name="Real", phone="9990000101", dob=datetime(1970, 1, 1).date(), is_synthetic=False))
    h.db.commit()
    assert "dev_code" not in ask("9990000101")  # belongs to a non-synthetic person: never show


def test_otp_requests_and_staff_failures_are_limited(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "otp_max_requests", 3)
    codes = [client.post("/api/v1/auth/otp/request", json={"phone": "9995551234"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    monkeypatch.setattr(s, "staff_login_max_failures", 2)
    body = {"username": "nurse1", "password": "wrong", "totp": "000000"}
    assert [client.post("/api/v1/auth/staff/login", json=body).status_code for _ in range(3)] == [401, 401, 429]


def test_otp_is_not_kept_in_the_outbox(h, client):
    client.post("/api/v1/auth/otp/request", json={"phone": "9995551234"})
    assert [n.body for n in h.db.execute(select(m.Notification).where(m.Notification.template == "otp")).scalars()] == ["[OTP redacted]"]


def test_ivr_secret_does_not_reveal_the_signing_key():
    s = get_settings()
    assert s.jwt_secret not in s.ivr_channel_secret


def test_unregistered_phone_gets_plain_answers_not_500(h, client):
    auth = h.patient("9995557777")
    assert client.get("/api/v1/me", headers=auth).json()["registered"] is False
    for path in ("/consents", "/caregivers", "/me/data-summary"):
        assert client.get(f"/api/v1{path}", headers=auth).status_code == 409


def test_staff_record_shows_caregivers_without_phone_and_preparation(h, client):
    eid = h.episode("SYN-1002").id
    client.post("/api/v1/caregivers", json={"name": "Asha", "relationship": "wife", "phone": "9990000101", "scopes": ["plan"]}, headers=h.patient("9990000002"))
    rec = client.get(f"/api/v1/episodes/{eid}", headers=h.staff("nurse1")).json()
    assert rec["caregivers"] == [{"name": "Asha", "relationship": "wife", "scopes": ["plan"], "status": "invited"}]
    assert rec["preparation"]["monitoring_consent"] and rec["preparation"]["lessons"]
    assert "caregivers" not in client.get(f"/api/v1/episodes/{eid}", headers=h.patient("9990000002")).json()


def _redflag(h, client, answers, client_id=None):
    eid = h.episode("SYN-1001").id
    return eid, client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": answers, "client_id": client_id}, headers=h.patient("9990000001"))


def test_emergency_stays_flagged_until_a_person_completes_the_task(h, client):
    eid, _ = _redflag(h, client, {"redflag": "yes"})
    _redflag(h, client, {"redflag": "no", "pain": 1})
    nurse = h.staff("nurse1")
    row = lambda: next(r for r in client.get("/api/v1/episodes", headers=nurse).json() if r["id"] == eid)  # noqa: E731
    assert row()["emergency_open"]
    [t] = h.tasks(eid, "CHECKIN-REDFLAG")
    assert client.post(f"/api/v1/episodes/{eid}/tasks/{t.id}/complete", params={"outcome": "Called patient (synthetic)"}, headers=nurse).status_code == 200
    assert not row()["emergency_open"]


def test_emergency_task_survives_a_crash_and_retry(h, client, monkeypatch):
    from fastapi.testclient import TestClient
    from app.api import episodes as api
    from app.main import app
    real = api.evaluate_episode
    def boom(*a, **k):
        raise RuntimeError("simulated crash after the check-in was saved")
    monkeypatch.setattr(api, "evaluate_episode", boom)
    eid, r = _redflag(h, TestClient(app, raise_server_exceptions=False), {"redflag": "yes"}, "ck-1")
    assert r.status_code == 500
    monkeypatch.setattr(api, "evaluate_episode", real)
    _, r = _redflag(h, client, {"redflag": "yes"}, "ck-1")
    assert r.json()["duplicate"] and r.json()["emergency"] and "112" in r.json()["next_step"]
    assert len(h.tasks(eid, "CHECKIN-REDFLAG")) == 1


def test_active_emergency_rule_replaces_the_plain_task(h, client):
    h.activate("RUL-048")
    eid, _ = _redflag(h, client, {"redflag": "yes"})
    assert h.alerts(eid, "RUL-048") and [t.status for t in h.tasks(eid, "CHECKIN-REDFLAG")] == ["done"]
    row = next(r for r in client.get("/api/v1/episodes", headers=h.staff("nurse1")).json() if r["id"] == eid)
    assert any("RED alert" in w for w in row["attention"])


def test_patient_and_caregiver_cannot_reach_another_patients_data(h, client):
    other = h.episode("SYN-1002").id
    link = client.post("/api/v1/caregivers", json={"name": "A", "relationship": "son", "phone": "9990000101", "scopes": ["plan", "symptoms", "messages", "medicines", "results"]},
                       headers=h.patient("9990000001")).json()["id"]
    code = client.post("/api/v1/auth/otp/request", json={"phone": "9990000101"}).json()["dev_code"]
    tok = client.post("/api/v1/auth/otp/verify", json={"phone": "9990000101", "code": code, "as_caregiver_for": link}).json()["token"]
    for auth in (h.patient("9990000001"), {"Authorization": f"Bearer {tok}"}):
        for path in ("", "/patient-view", "/checkin", "/observations", "/questions", "/medications", "/education", "/next-steps", "/discharge", "/devices"):
            assert client.get(f"/api/v1/episodes/{other}{path}", headers=auth).status_code == 403, path
        for path in ("/checkins", "/tasks", "/instruments"):
            assert client.get(f"/api/v1/episodes/{other}{path}", headers=auth).status_code == 403, path
        assert client.post(f"/api/v1/episodes/{other}/checkin", json={"answers": {"redflag": "no"}}, headers=auth).status_code == 403


def test_provisioning_never_touches_real_records(empty_db, h, monkeypatch):
    monkeypatch.setenv("PRAANA_DEMO_STAFF_PASSWORD", PW)
    h.db.add(m.Person(full_name="Not synthetic", phone="9876500000", dob=datetime(1970, 1, 1).date(), is_synthetic=False))
    h.db.commit()
    with pytest.raises(SystemExit):
        provision.main()
    assert h.db.query(m.User).count() == 0 and h.db.query(m.Person).count() == 1
    monkeypatch.delenv("PRAANA_DEMO_STAFF_PASSWORD")
    h.db.add(m.Person(full_name="Holds a demo number", phone="9990000001", dob=datetime(1970, 1, 1).date(), is_synthetic=False))
    h.db.commit()
    with pytest.raises(SystemExit):
        provision.main()
    assert h.db.query(m.Episode).count() == 0
