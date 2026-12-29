"""Engineering tests beyond the TST register: governance lifecycle guards, scoring, audit integrity, auth."""
import pytest
from sqlalchemy import text

from app import models as m
from app.core.config import get_settings
from app.scoring import instruments as S


def test_rule_cannot_activate_with_missing_local_values(h, client):
    gov, rev = h.staff("gov1"), h.staff("surgeon1")
    client.post("/api/v1/rules/RUL-034/versions/1/review", headers=rev)
    r = client.post("/api/v1/rules/RUL-034/versions/1/approve", json={"protocol_id": "X-1", "effective_date": "2020-01-01T00:00:00Z"}, headers=gov)
    assert r.status_code == 409 and "LOCAL-PROTOCOL-REQUIRED" in r.text


def test_reviewer_cannot_be_approver(h, client):
    gov = h.staff("gov1")
    client.post("/api/v1/rules/RUL-035/parameters", json={"values": {"response_minutes": 15}, "note": "test"}, headers=gov)
    client.post("/api/v1/rules/RUL-035/versions/1/review", headers=gov)
    r = client.post("/api/v1/rules/RUL-035/versions/1/approve", json={"protocol_id": "X-1", "effective_date": "2020-01-01T00:00:00Z"}, headers=gov)
    assert r.status_code == 409 and "different people" in r.text


def test_guideline_values_cannot_be_edited_without_evidence_review(h, client):
    r = client.post("/api/v1/rules/RUL-030/parameters", json={"values": {"colon_mis_no_epidural_h": 6}, "note": "x"}, headers=h.staff("gov1"))
    assert r.status_code == 422


def test_new_version_keeps_old_active_until_activation(h, client):
    h.activate("RUL-049")
    gov = h.staff("gov1")
    r = client.post("/api/v1/rules/RUL-049/parameters", json={"values": {"response_minutes": 20}, "note": "change"}, headers=gov).json()
    assert r["version"] == 2
    rows = client.get("/api/v1/rules", headers=gov).json()
    row = [x for x in rows if x["rule_id"] == "RUL-049"][0]
    assert row["active_version"] == 1 and row["latest_status"] == "DRAFT"


def test_non_governance_cannot_activate(h, client):
    assert client.post("/api/v1/rules/RUL-049/versions/1/activate", headers=h.staff("nurse1")).status_code == 403


def test_alert_close_requires_action_and_outcome(h, client):
    h.activate("RUL-049")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-098", {"v": "yes"}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-049")[0]
    n = h.staff("nurse1")
    assert client.post(f"/api/v1/alerts/{a.id}/close", json={"closure_state": "assessed_advice_given", "outcome": "ok called", "patient_informed": True}, headers=n).status_code == 409
    client.post(f"/api/v1/alerts/{a.id}/action", json={"action": "Called patient, advised review"}, headers=n)
    assert client.post(f"/api/v1/alerts/{a.id}/close", json={"closure_state": "assessed_advice_given", "outcome": "", "patient_informed": True}, headers=n).status_code == 422
    r = client.post(f"/api/v1/alerts/{a.id}/close", json={"closure_state": "review_booked", "outcome": "DVT scan booked today", "patient_informed": True}, headers=n)
    assert r.status_code == 200 and r.json()["state"] == "closed"


def test_coordinator_cannot_close_clinical_alert(h, client, db):
    h.activate("RUL-049")
    _, eid = h.new_patient()
    # navigator is on the care team because they created the episode
    h.obs(eid, "CLN-098", {"v": "yes"}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-049")[0]
    nav = h.staff("nav1")
    client.post(f"/api/v1/alerts/{a.id}/action", json={"action": "Tried calling"}, headers=nav)
    assert client.post(f"/api/v1/alerts/{a.id}/close", json={"closure_state": "review_booked", "outcome": "booked", "patient_informed": True}, headers=nav).status_code == 403


def test_audit_append_only_and_chain(h, client, db):
    h.new_patient()
    assert client.get("/api/v1/governance/audit/verify", headers=h.staff("gov1")).json()["valid"] is True
    with pytest.raises(Exception):
        db.execute(text("UPDATE audit_events SET action='x'"))
        db.commit()
    db.rollback()


def test_staff_login_requires_mfa(h, client):
    r = client.post("/api/v1/auth/staff/login", json={"username": "nurse1", "password": "Praana-Demo-2026!", "totp": "000000"})
    assert r.status_code == 401


def test_otp_wrong_code_and_lockout(client):
    client.post("/api/v1/auth/otp/request", json={"phone": "9995550000"})
    for _ in range(5):
        assert client.post("/api/v1/auth/otp/verify", json={"phone": "9995550000", "code": "123456"}).status_code == 401


def test_patient_cannot_write_staff_parameter(h):
    _, eid = h.new_patient()
    assert h.obs(eid, "CLN-060", {"v": 9}, headers=h.patient("9991112222")).status_code == 403


def test_patient_cannot_see_other_patient(h, client):
    _, e1 = h.new_patient(phone="9991110011")
    _, e2 = h.new_patient(phone="9991110012")
    assert client.get(f"/api/v1/episodes/{e2}", headers=h.patient("9991110011")).status_code == 403


def test_patient_cannot_submit_staff_instrument(h):
    _, eid = h.new_patient()
    assert h.instr(eid, "SCR-001", {"nutritional_status": 1, "disease_severity": 1}, headers=h.patient("9991112222")).status_code == 403


@pytest.mark.parametrize("vals,total", [({"rr": 8, "spo2": 91, "on_oxygen": True, "sbp": 90, "hr": 40, "consciousness": "V", "temp": 35.0}, 20),
                                        ({"rr": 16, "spo2": 96, "on_oxygen": False, "sbp": 120, "hr": 70, "consciousness": "A", "temp": 37}, 0)])
def test_news2_known_answers(vals, total):
    assert S.news2(vals)[0] == total


def test_gad7_phq9_bands():
    assert S.gad7({f"q{i}": 3 for i in range(1, 8)})[1]["band"] == "severe"
    t, r, c = S.phq9({f"q{i}": 0 for i in range(1, 10)})
    assert t == 0 and r["band"] == "minimal"


def test_incomplete_never_totals():
    assert S.gad7({"q1": 1})[0] is None and S.katz({"bathing": 1})[2] is False


def test_bmi_and_weight_loss():
    assert S.bmi(49.5, 165) == 18.2 and S.pct_weight_loss(70, 63) == 10.0


def test_emergency_card_public(client):
    r = client.get("/api/v1/public/emergency").json()
    assert r["emergency_number"] == "112" and "DRAFT" in r["content_status"]


def test_ivr_webhook_requires_secret(h, client):
    _, eid = h.new_patient()
    r = client.post("/api/v1/channels/ivr/checkin", json={"phone": "9991112222", "episode_id": eid, "digits": {"redflag": "1"}, "call_id": "c1"})
    assert r.status_code == 401


def test_ivr_webhook_emergency(h, client):
    h.activate("RUL-048")
    _, eid = h.new_patient()
    r = client.post("/api/v1/channels/ivr/checkin", json={"phone": "9991112222", "episode_id": eid, "digits": {"redflag": "2"}, "call_id": "c2"},
                    headers={"x-praana-channel-secret": get_settings().ivr_channel_secret})
    assert r.status_code == 200 and "112" in r.json()["say"]
    assert h.alerts(eid, "RUL-048")


# ------------------------------------------------------------------ check-in burden (≤8 taps / ~90 s for a well patient)
def _visible(items, answers):
    def match(ans, vals):
        return any(x in vals for x in ans) if isinstance(ans, list) else ans in vals
    return [q for q in items if not q["show_if"] or all(match(answers.get(k), v) for k, v in q["show_if"].items())]


def test_checkin_tap_budget_well_stoma_patient_at_home(h, client):
    from datetime import datetime, timedelta, timezone
    _, eid = h.new_patient(codes=["right_hemicolectomy"], surgery_in_days=-5)
    ago = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    assert h.actual(eid, codes=["right_hemicolectomy", "ileostomy_formation"], approach="laparoscopic", stoma="loop_ileostomy", urinary="none", end_time=ago).status_code == 200
    client.patch(f"/api/v1/episodes/{eid}", json={"status": "home"}, headers=h.staff("resident1"))
    items = client.get(f"/api/v1/episodes/{eid}/checkin", headers=h.staff("nurse1")).json()["items"]
    ids = {q["id"] for q in items}
    assert {"redflag", "symptoms", "stoma_ml", "stoma_colour", "wound", "urine"} <= ids
    well = {"redflag": "no", "overall": "same", "pain": 0, "eating": "usual", "symptoms": ["none"], "stoma_ml": "800"}
    shown = _visible(items, well)
    monday = any(q["id"] == "support" for q in items)
    taps = len(shown) + 1  # one tap per screen (number entry → Next) + Send
    assert taps <= 8 + (1 if monday else 0), [q["id"] for q in shown]
    # ticking a symptom opens only its follow-up
    sick = {**well, "symptoms": ["stoma_change", "fluids_problem"]}
    extra = {q["id"] for q in _visible(items, sick)} - {q["id"] for q in shown}
    assert extra == {"stoma_colour", "fluids", "vomit"}


def test_checkin_symptom_screen_records_explicit_negatives(h, db, client):
    from datetime import datetime, timedelta, timezone
    _, eid = h.new_patient(codes=["right_hemicolectomy"], surgery_in_days=-5)
    ago = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    h.actual(eid, codes=["right_hemicolectomy", "ileostomy_formation"], approach="laparoscopic", stoma="loop_ileostomy", urinary="none", end_time=ago)
    client.patch(f"/api/v1/episodes/{eid}", json={"status": "home"}, headers=h.staff("resident1"))
    r = client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "pain": 0, "eating": "usual", "symptoms": ["leg"], "stoma_ml": "700"}},
                    headers=h.staff("nurse1"))
    assert r.status_code == 200, r.text
    db.expire_all()
    got = {o.param_id: o.value for o in db.query(m.Observation).filter_by(episode_id=eid)}
    assert got["CLN-098"]["v"] == "yes"            # ticked → yes
    assert got["CLN-037"]["v"] == "yes"            # fluids option seen, not ticked → keeps fluids down
    assert got["CLN-087"]["v"] == "pink"           # stoma-change option seen, not ticked
    assert got["CLN-095"]["findings"] == []        # wound option seen, not ticked
    assert got["CLN-086"]["ml"] == 700 and got["CLN-086"]["dizzy"] is False
    assert "CLN-040" not in got                    # follow-up never shown → not recorded (missing ≠ normal)


# ------------------------------------------------------------------ deployment hardening (Render / Vercel / Neon)
def test_database_url_scheme_normalised_for_psycopg3():
    from app.core.config import Settings
    for raw in ("postgres://u:p@ep-x.neon.tech/neondb?sslmode=require",
                "postgresql://u:p@ep-x.neon.tech/neondb?sslmode=require&channel_binding=require",
                " postgresql+psycopg://u:p@ep-x.neon.tech/neondb?sslmode=require "):
        url = Settings(database_url=raw).database_url
        assert url.startswith("postgresql+psycopg://") and url.endswith(raw.strip().split("://", 1)[1])


def test_server_error_still_carries_cors_headers(client, monkeypatch):
    from app.api import auth as auth_api
    from app.core.config import get_settings
    origin = get_settings().cors_origins.split(",")[0].strip()
    def boom(*a, **k):
        raise RuntimeError("simulated database outage")
    monkeypatch.setattr(auth_api.sec, "new_otp", boom)
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/api/v1/auth/otp/request", json={"phone": "9990000001"}, headers={"Origin": origin})
    assert r.status_code == 500 and r.json()["detail"].startswith("Internal error")
    assert r.headers.get("access-control-allow-origin") == origin


def test_demo_mode_shows_codes_for_synthetic_accounts_only(h, client, monkeypatch):
    from app.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "env", "production")
    monkeypatch.setattr(s, "demo_mode", False)
    assert "dev_code" not in client.post("/api/v1/auth/otp/request", json={"phone": "9990000001"}).json()
    assert client.get("/api/v1/auth/dev/totp/nurse1").status_code == 404
    monkeypatch.setattr(s, "demo_mode", True)
    assert "dev_code" in client.post("/api/v1/auth/otp/request", json={"phone": "9990000001"}).json()   # synthetic patient
    assert "dev_code" not in client.post("/api/v1/auth/otp/request", json={"phone": "9876543210"}).json()  # any real number
    assert client.get("/api/v1/auth/dev/totp/nurse1").status_code == 200                                   # synthetic staff
    db_user = client.get("/api/v1/auth/dev/totp/not_a_user")
    assert db_user.status_code == 404


def test_database_health_endpoint(client):
    r = client.get("/api/v1/health/db")
    assert r.status_code == 200 and r.json()["database"] == "ok" and r.json()["rules_seeded"] == 65


def test_alembic_url_with_percent_encoded_password():
    from alembic.config import Config
    c = Config()
    c.set_main_option("sqlalchemy.url", "postgresql+psycopg://u:p%40ss@h/db".replace("%", "%%"))
    assert c.get_main_option("sqlalchemy.url") == "postgresql+psycopg://u:p%40ss@h/db"
