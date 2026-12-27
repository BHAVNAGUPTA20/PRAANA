"""Blueprint Validation & Test Case Register (TST-001 … TST-106).

Each test is named test_TST_nnn so the execution report maps 1:1 to the register.
All thresholds set here are SYNTHETIC TEST FIXTURES, not clinical values.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app import models as m
from app.core import security as sec

NOW = lambda: datetime.now(timezone.utc)
ago = lambda hours: (NOW() - timedelta(hours=hours)).isoformat()


def tiers(alerts):
    return {a.alt_id for a in alerts}


# ------------------------------------------------------------------ pathway RUL-001/002
def test_TST_001(h, db):
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    ep = db.get(m.Episode, eid); db.refresh(ep)
    assert ep.pathway_families == ["GI"]


def test_TST_002(h, db, client):
    _, eid = h.new_patient(codes=["ovarian_cytoreduction", "sigmoid_colectomy"])
    ep = db.get(m.Episode, eid); db.refresh(ep)
    assert set(ep.pathway_families) == {"GI", "GYN_URO"}
    h.actual(eid, codes=["ovarian_cytoreduction", "sigmoid_colectomy"], approach="open", stoma="none", urinary="ureteric_reimplant", end_time=ago(30))
    items = client.get(f"/api/v1/episodes/{eid}/checkin", headers=h.staff("nurse1")).json()["items"]
    ids = [i["id"] for i in items]
    assert ids.count("urine") == 1  # shared question asked once


def test_TST_003(h, client):
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    r = h.actual(eid, codes=["right_hemicolectomy"], approach="laparoscopic", stoma="none", urinary="none", end_time=ago(2))
    assert "PTH-002" in r.json()["modules"] and "PTH-003" not in r.json()["modules"]


def test_TST_004(h):
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    r = h.actual(eid, codes=["right_hemicolectomy", "ileostomy_formation"], approach="laparoscopic", stoma="loop_ileostomy", urinary="none", end_time=ago(2))
    assert "PTH-003" in r.json()["modules"]
    assert any("Stoma education" in t.title for t in h.tasks(eid))


def test_TST_005(h, db, client):
    h.activate("RUL-002")
    _, eid = h.new_patient(codes=["right_hemicolectomy"], surgery_in_days=-2)
    client.patch(f"/api/v1/episodes/{eid}", json={"status": "admitted"}, headers=h.staff("resident1"))
    a = h.alerts(eid, "RUL-002")
    assert a and a[0].alt_id == "ALT-020" and a[0].owner_role == "surgeon"


# ------------------------------------------------------------------ nutrition
def test_TST_010(h, client):
    h.activate("RUL-010")
    _, eid = h.new_patient(dob="1970-01-01")
    r = h.instr(eid, "SCR-001", {"nutritional_status": 2, "disease_severity": 1})
    assert r.json()["total"] == 3
    a = h.alerts(eid, "RUL-010")
    assert a and a[0].alt_id == "ALT-010" and a[0].trigger_data["nutritional_status"] == 2


def test_TST_011(h):
    h.activate("RUL-010")
    _, eid = h.new_patient(dob="1950-01-01")
    r = h.instr(eid, "SCR-001", {"nutritional_status": 1, "disease_severity": 1})
    assert r.json()["total"] == 3 and r.json()["result"]["components"]["age_point"] == 1
    assert tiers(h.alerts(eid, "RUL-010")) == {"ALT-010"}


def test_TST_012(h, db):
    h.activate("RUL-010")
    _, eid = h.new_patient()
    r = h.instr(eid, "SCR-001", {"nutritional_status": 2})
    assert r.json()["complete"] is False and r.json()["total"] is None
    assert r.json()["states"]["RUL-010"] == "incomplete"
    assert not h.alerts(eid, "RUL-010")


def test_TST_013(h):
    h.activate("RUL-011", weight_loss_cutoff_pct=10)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-030", {"v": 165})
    h.obs(eid, "CLN-031", {"v": 49.5})  # BMI 18.2
    a = h.alerts(eid, "RUL-011")
    assert a and "BMI 18.2" in a[0].trigger_data["criteria"][0]


def test_TST_014(h):
    h.activate("RUL-011", weight_loss_cutoff_pct=10)
    _, eid = h.new_patient()
    r = h.obs(eid, "CLN-045", {"v": 28, "hepatic_renal_dysfunction": True})
    assert r.status_code == 200
    assert not h.alerts(eid, "RUL-011")


def test_TST_015(h):
    h.activate("RUL-012")
    _, eid = h.new_patient()
    for d in range(8, 0, -1):
        h.obs(eid, "CLN-035", {"v": 40}, collected_at=(NOW() - timedelta(days=d)).isoformat())
    assert tiers(h.alerts(eid, "RUL-012")) == {"ALT-012"}


def test_TST_016(h, client):
    h.activate("RUL-020", vomiting_episodes_24h=3)
    h.activate("RUL-013", reduced_days=3)
    _, eid = h.new_patient()
    r = client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "eating": "almost_nothing", "fluids": "no"}}, headers=h.patient("9991112222"))
    assert r.status_code == 200, r.text
    assert "ALT-002" in tiers(h.alerts(eid, "RUL-020"))


def test_TST_017(h, client):
    h.activate("RUL-013", reduced_days=3)
    h.activate("RUL-051")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "eating": "about_half", "fluids": "yes", "eat_days": 4, "food_access": "often"}},
                headers=h.patient("9991112222"))
    assert h.alerts(eid, "RUL-013") and h.alerts(eid, "RUL-051")


def test_TST_018(h, db):
    h.activate("RUL-014", insufficient_intake_pct=50)
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    h.actual(eid, codes=["right_hemicolectomy"], approach="laparoscopic", stoma="none", urinary="none", end_time=ago(50))
    h.obs(eid, "CLN-081", {"v": 2})  # any write triggers evaluation
    a = h.alerts(eid, "RUL-014")
    assert a and "not recorded" in a[0].title


# ------------------------------------------------------------------ function / anaesthesia
def test_TST_019(h):
    h.activate("RUL-015")
    _, eid = h.new_patient()
    h.instr(eid, "SCR-003", {"grade": 2})
    a = h.alerts(eid, "RUL-015")
    assert a and "local trigger" in a[0].title


def test_TST_020(h, client):
    h.activate("RUL-016", asa_due_days_before_surgery=3)
    _, eid = h.new_patient(surgery_in_days=2)
    h.obs(eid, "CLN-081", {"v": 1})
    assert any("ASA not recorded" in a.title for a in h.alerts(eid, "RUL-016"))


def test_TST_021(h):
    h.activate("RUL-017", age_cutoff=65)
    _, eid = h.new_patient(dob="1953-01-01")
    h.instr(eid, "SCR-005", {"level": 5}, headers=h.staff("anaes1"))
    assert any("CFS 5" in a.title for a in h.alerts(eid, "RUL-017"))


def test_TST_022(h):
    h.activate("RUL-018", katz_total_review=4)
    _, eid = h.new_patient()
    h.instr(eid, "SCR-006", {"bathing": 1, "dressing": 1, "toileting": 0, "transferring": 1, "continence": 1, "feeding": 1}, headers=h.staff("nurse1"))
    a = h.alerts(eid, "RUL-018")
    assert a and a[0].trigger_data["dependent_in"] == ["toileting"]


def test_TST_023(h):
    h.activate("RUL-019")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-054", {"v": 2})
    assert h.alerts(eid, "RUL-019")[0].owner_role == "physiotherapist"


# ------------------------------------------------------------------ symptoms
def test_TST_024(h, client):
    h.activate("RUL-020", vomiting_episodes_24h=3)
    _, eid = h.new_patient()
    r = client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "fluids": "no"}}, headers=h.patient("9991112222"))
    body = r.json()
    assert tiers(h.alerts(eid, "RUL-020")) == {"ALT-002"}
    assert body["patient_instructions"] and "nurse" in body["patient_instructions"][0]["message"].lower()


def test_TST_025(h, client):
    h.activate("RUL-020", vomiting_episodes_24h=3)
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "overall": "better", "eating": "about_half", "fluids": "some", "vomit": 6}},
                headers=h.patient("9991112222"))
    assert h.alerts(eid, "RUL-020")


def test_TST_026(h, client):
    h.activate("RUL-021")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "eating": "about_half", "fluids": "some", "swelling": "worse", "vomit": 2}},
                headers=h.patient("9991112222"))
    assert tiers(h.alerts(eid, "RUL-021")) == {"ALT-002"}


def test_TST_027(h, db):
    h.activate("RUL-022", hb_threshold_female=12, hb_threshold_male=13)
    _, eid = h.new_patient(sex="female")
    h.obs(eid, "CLN-060", {"v": 10.1}, headers=h.staff("resident1"))
    assert h.alerts(eid, "RUL-022")
    ep = db.get(m.Episode, eid); db.refresh(ep)
    assert ep.status == "preop"  # no block/cancel of surgery


def test_TST_028(h, client):
    h.activate("RUL-023", pain_rest_threshold=8, worse_checkins=2)
    _, eid = h.new_patient()
    pt = h.patient("9991112222")
    for _ in range(2):
        client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "pain": 4, "pain_trend": "worse"}}, headers=pt)
    assert tiers(h.alerts(eid, "RUL-023")) == {"ALT-003"}


def test_TST_029(h, client):
    _, eid = h.new_patient()
    h.obs(eid, "CLN-063", {"v": 9}, headers=h.staff("resident1"))
    assert not h.alerts(eid, "RUL-024")
    row = [r for r in client.get("/api/v1/rules", headers=h.staff("gov1")).json() if r["rule_id"] == "RUL-024"][0]
    assert row["latest_status"] == "DRAFT" and "hba1c_threshold" in row["missing_local_values"]


def test_TST_030(h):
    h.activate("RUL-025", creatinine_rise=0.3, k_low=3.5, k_high=5.5, na_low=130, na_high=150)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-064", {"v": 0.8}, headers=h.staff("resident1"), collected_at=ago(48))
    h.obs(eid, "CLN-064", {"v": 1.3}, headers=h.staff("resident1"))
    assert tiers(h.alerts(eid, "RUL-025")) == {"ALT-004"}


def test_TST_031(h):
    h.activate("RUL-026")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-066", {"v": "current"}, headers=h.patient("9991112222"))
    assert any("cessation" in t.title for t in h.tasks(eid, "RUL-026"))


def test_TST_032(h):
    h.activate("RUL-027", screening_tool="TEST-TOOL ≥ n")
    _, e1 = h.new_patient(phone="9991110001", codes=["radical_hysterectomy"])
    _, e2 = h.new_patient(phone="9991110002", codes=["right_hemicolectomy"])
    for e in (e1, e2):
        h.obs(e, "CLN-067", {"v": None, "positive": True})
    t1, t2 = h.tasks(e1, "RUL-027")[0].title, h.tasks(e2, "RUL-027")[0].title
    assert "4–8 weeks" in t1 and "strong" in t1 and "4 weeks" in t2 and "weak" in t2


def test_TST_033(h):
    h.activate("RUL-028")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-069", {"v": "yes", "drug": "apixaban"}, headers=h.staff("pharm1"))
    a = h.alerts(eid, "RUL-028")[0]
    assert a.owner_role == "anaesthesiologist" and "do not stop" in a.patient_message.lower()


def test_TST_034(h):
    h.activate("RUL-029", stopbang_threshold=5)
    _, eid = h.new_patient()
    h.instr(eid, "SCR-015", {"snoring": True, "tired": True, "observed": True, "pressure": True, "bmi_gt35": True, "age_gt50": False, "neck": False, "male": False}, headers=h.staff("anaes1"))
    assert h.alerts(eid, "RUL-029")


# ------------------------------------------------------------------ catheter / urinary
def _cath(h, codes, approach, hours, urinary="none", epidural=False):
    h.activate("RUL-030")
    _, eid = h.new_patient(codes=codes)
    h.actual(eid, codes=codes, approach=approach, stoma="none", urinary=urinary, epidural=epidural, end_time=ago(hours))
    return eid


def test_TST_040(h):
    eid = _cath(h, ["right_hemicolectomy"], "laparoscopic", 22.5)
    a = h.alerts(eid, "RUL-030")
    assert a and a[0].trigger_data["target_h"] == 24 and a[0].alt_id == "ALT-021"


def test_TST_041(h):
    eid = _cath(h, ["hysterectomy_simple"], "laparoscopic", 11)
    assert h.alerts(eid, "RUL-030")[0].trigger_data["target_h"] == 12


def test_TST_042(h):
    eid = _cath(h, ["hysterectomy_simple"], "open", 23)
    assert h.alerts(eid, "RUL-030")[0].trigger_data["target_h"] == 24


def test_TST_043(h):
    h.activate("RUL-032")
    eid = _cath(h, ["hysterectomy_simple"], "laparoscopic", 11, urinary="cystotomy_repair")
    assert not h.alerts(eid, "RUL-030") and h.alerts(eid, "RUL-032")


def test_TST_044(h):
    h.activate("RUL-032")
    _, eid = h.new_patient(codes=["partial_cystectomy"])
    h.actual(eid, codes=["partial_cystectomy"], approach="open", stoma="none", urinary="partial_cystectomy", end_time=ago(3))
    assert "minimum 7 days" in h.alerts(eid, "RUL-032")[0].title


def test_TST_045(h):
    h.activate("RUL-032")
    _, eid = h.new_patient(codes=["ureteric_reimplant"])
    h.actual(eid, codes=["ureteric_reimplant"], approach="open", stoma="none", urinary="ureteric_reimplant", prior_pelvic_rt="yes", end_time=ago(3))
    t = h.alerts(eid, "RUL-032")[0].title
    assert "2–4 week" in t and "radiotherapy" in t


def test_TST_046(h, client):
    h.activate("RUL-033", flatus_hours=72)
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/devices", json={"type": "Ureteric stent", "planned_removal": ago(24), "owner_role": "resident"}, headers=h.staff("resident1"))
    assert tiers(h.alerts(eid, "RUL-033")) == {"ALT-022"}


def _stoma(h, client):
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    h.actual(eid, codes=["right_hemicolectomy", "ileostomy_formation"], approach="laparoscopic", stoma="loop_ileostomy", urinary="none", end_time=ago(80))
    client.patch(f"/api/v1/episodes/{eid}", json={"status": "home"}, headers=h.staff("resident1"))
    return eid


def test_TST_047(h, client):
    h.activate("RUL-034", high_output_ml=1500)
    eid = _stoma(h, client)
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "stoma_ml": 1500, "stoma_colour": "pink"}}, headers=h.patient("9991112222"))
    assert tiers(h.alerts(eid, "RUL-034")) == {"ALT-005"}


def test_TST_048(h, client):
    h.activate("RUL-034", high_output_ml=1500)
    eid = _stoma(h, client)
    pt = h.patient("9991112222")
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "stoma_ml": 800}}, headers=pt)
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "stoma_ml": 1100, "dizzy": "yes"}}, headers=pt)
    assert h.alerts(eid, "RUL-034")


def test_TST_049(h, client):
    h.activate("RUL-035")
    eid = _stoma(h, client)
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "stoma_colour": "black"}}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-035")
    assert a and a[0].alt_id == "ALT-006"


def test_TST_050(h):
    h.activate("RUL-036", constipation_days=3)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-084", {"v": 4}, headers=h.patient("9991112222"))
    assert not h.tasks(eid, "RUL-036")


def test_TST_051(h):
    h.activate("RUL-037", pvr_ml=300, void_hours=6)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-090", {"v": "failed"})
    assert tiers(h.alerts(eid, "RUL-037")) == {"ALT-007"}


def test_TST_052(h, client):
    h.activate("RUL-038")
    _, eid = h.new_patient(codes=["ureteric_reimplant"])
    h.actual(eid, codes=["ureteric_reimplant"], approach="open", stoma="none", urinary="ureteric_reimplant", end_time=ago(100))
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "urine_leak": "a_lot"}}, headers=h.patient("9991112222"))
    assert tiers(h.alerts(eid, "RUL-038")) == {"ALT-007"}


def test_TST_053(h):
    h.activate("RUL-039")
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    h.actual(eid, codes=["right_hemicolectomy"], approach="laparoscopic", stoma="none", urinary="none", end_time=ago(26))
    assert any("No mobilisation" in a.title for a in h.alerts(eid, "RUL-039"))


# ------------------------------------------------------------------ VTE
def test_TST_054(h):
    h.activate("RUL-040")
    _, eid = h.new_patient()
    r = h.instr(eid, "SCR-011", {"version": "TEST-FORM-2013", "factors": {"age_61_74": 2}, "complete": False})
    assert r.json()["complete"] is False
    a = h.alerts(eid, "RUL-040")
    assert a and "never inferred as low risk" in a[0].title


def test_TST_055(h):
    h.activate("RUL-041")
    _, eid = h.new_patient()
    h.instr(eid, "SCR-011", {"version": "TEST-FORM-2013", "factors": {"age_61_74": 2, "major_surgery": 2, "malignancy": 2}, "complete": True})
    assert "consider extended prophylaxis" in h.alerts(eid, "RUL-041")[0].title


def test_TST_056(h, client):
    h.activate("RUL-042")
    _, eid = h.new_patient(codes=["ovarian_cytoreduction"])
    h.actual(eid, codes=["ovarian_cytoreduction"], approach="open", stoma="none", urinary="none", end_time=ago(20))
    assert "28-day" in h.alerts(eid, "RUL-042")[0].title
    items = client.get(f"/api/v1/episodes/{eid}/discharge", headers=h.staff("nurse1")).json()
    assert not items["ready"] and any(i["key"] == "vte_plan" and not i["complete"] for i in items["items"])


def test_TST_057(h):
    h.activate("RUL-043", at_risk_caprini=5)
    _, eid = h.new_patient(codes=["right_hemicolectomy"])
    h.instr(eid, "SCR-011", {"version": "TEST-FORM-2013", "factors": {"a": 3, "b": 3}, "complete": True})
    h.obs(eid, "CLN-072", {"v": None, "contraindication_reason": "active bleeding"}, headers=h.staff("surgeon1"))
    assert any("mechanical alternative" in a.title for a in h.alerts(eid, "RUL-043"))


# ------------------------------------------------------------------ discharge
def test_TST_058(h, client):
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/education/EDU-014/teach-back", json={"result": "not_yet"}, headers=h.staff("nurse1"))
    d = client.get(f"/api/v1/episodes/{eid}/discharge", headers=h.staff("nurse1")).json()
    assert d["ready"] is False
    assert [i for i in d["items"] if i["key"] == "teachback_EDU-014"][0]["detail"] == "not_yet"


def test_TST_059(h, client, db):
    _, eid = h.new_patient()
    d = client.get(f"/api/v1/episodes/{eid}/discharge", headers=h.staff("surgeon1")).json()
    for i in d["items"]:
        r = client.post(f"/api/v1/episodes/{eid}/discharge/override", json={"item": i["key"], "reason": "Synthetic override reason for test"}, headers=h.staff("surgeon1"))
        assert r.status_code == 200
    assert client.get(f"/api/v1/episodes/{eid}/discharge", headers=h.staff("surgeon1")).json()["ready"] is True
    assert db.query(m.AuditEvent).filter_by(object_type="discharge_override").count() == len(d["items"])
    assert client.post(f"/api/v1/episodes/{eid}/discharge/override", json={"item": "x", "reason": "nurse cannot override"}, headers=h.staff("nurse1")).status_code == 403


def test_TST_060(h, client):
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/competencies", json={"task": "Stoma bag change", "performer": "caregiver", "result": "partly"}, headers=h.staff("nurse1"))
    assert any("Repeat teaching" in t.title for t in h.tasks(eid, "RUL-045"))


# ------------------------------------------------------------------ home red flags
def test_TST_061(h, client):
    h.activate("RUL-046")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "wound": ["pus"]}}, headers=h.patient("9991112222"))
    assert tiers(h.alerts(eid, "RUL-046")) == {"ALT-008"}


def test_TST_062(h):
    h.activate("RUL-047", temp_c=38.0)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-096", {"v": None, "no_thermometer": True, "chills": True, "feels_worse": True}, headers=h.patient("9991112222"))
    assert h.alerts(eid, "RUL-047")


def test_TST_063(h, client, db):
    import time
    h.activate("RUL-048")
    _, eid = h.new_patient()
    t0 = time.perf_counter()
    r = client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "yes"}}, headers=h.patient("9991112222"))
    elapsed = time.perf_counter() - t0
    body = r.json()
    assert body["emergency"] is True and "112" in body["next_step"] and elapsed < 2.0
    a = h.alerts(eid, "RUL-048")[0]
    assert a.alt_id == "ALT-001" and a.tier == "RED"
    # an AI-labelled session cannot close or acknowledge
    nurse = db.query(m.User).filter_by(username="nurse1").one()
    ai_tok = {"Authorization": "Bearer " + sec.issue_token(nurse, {"actor_type": "ai"})}
    assert client.post(f"/api/v1/alerts/{a.id}/acknowledge", headers=ai_tok).status_code == 403


@pytest.mark.skip(reason="Frontend/offline behaviour – covered by frontend/tests/e2e (Playwright) when browser tooling is available; service worker caches /public/emergency")
def test_TST_064():
    pass


def test_TST_065(h, client):
    h.activate("RUL-049")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no", "leg": "yes"}}, headers=h.patient("9991112222"))
    assert tiers(h.alerts(eid, "RUL-049")) == {"ALT-002"}


def test_TST_066(h):
    h.activate("RUL-050", travel_minutes=240)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-011", {"v": 360}, headers=h.patient("9991112222"))
    assert h.alerts(eid, "RUL-050")[0].owner_role == "coordinator"


def test_TST_067(h):
    h.activate("RUL-051")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-013", {"v": "not_discussed"}, headers=h.patient("9991112222"))
    assert not h.alerts(eid, "RUL-051")


def test_TST_068(h, client):
    _, eid = h.new_patient()
    pt = h.patient("9991112222")
    client.post(f"/api/v1/episodes/{eid}/questions", json={"text": "I am scared of living with a stoma", "kind": "top_concern"}, headers=pt)
    q = client.get(f"/api/v1/episodes/{eid}/questions", headers=pt).json()[0]
    client.post(f"/api/v1/episodes/{eid}/questions/{q['id']}/route", json={"category": "stoma", "assigned_role": "nurse"}, headers=h.staff("nurse1"))
    q = client.get(f"/api/v1/episodes/{eid}/questions", headers=pt).json()[0]
    assert q["assigned_role"] == "nurse" and q["status"] == "open"
    ep = [e for e in client.get("/api/v1/episodes", headers=h.staff("nurse1")).json() if e["id"] == eid][0]
    assert ep["top_concern"] == "I am scared of living with a stoma"


def test_TST_069(h, client, db):
    from app.services.alerts import run_escalations
    h.activate("RUL-053", sla_hours=24, response_minutes=30)
    _, eid = h.new_patient()
    db.add(m.Question(episode_id=eid, text="When is my biopsy result due?", asked_by="patient", assigned_role="resident", created_at=NOW() - timedelta(hours=30)))
    db.commit()
    h.obs(eid, "CLN-081", {"v": 1})
    a = h.alerts(eid, "RUL-053")[0]
    run_escalations(db, NOW() + timedelta(minutes=31))
    db.refresh(a)
    assert a.escalation_level == 1


def test_TST_070(h, client):
    h.activate("RUL-054")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/questions", json={"text": "Sometimes I want to die, there is no reason to live"}, headers=h.patient("9991112222"))
    h.obs(eid, "CLN-081", {"v": 1})
    a = [x for x in h.alerts(eid, "RUL-054") if x.tier == "RED"]
    assert a and "human review" in a[0].title


def test_TST_071(h):
    h.activate("RUL-055")
    _, eid = h.new_patient()
    h.instr(eid, "SCR-007", {f"q{i}": v for i, v in zip(range(1, 8), [2, 2, 2, 1, 1, 1, 1])}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-055")
    assert a and "clinician review" in a[0].title


def test_TST_072(h):
    h.activate("RUL-056")
    _, eid = h.new_patient()
    h.instr(eid, "SCR-008", {f"q{i}": v for i, v in zip(range(1, 10), [2, 2, 2, 2, 2, 2, 2, 1, 0])}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-056")[0]
    assert "priority" in a.title and a.tier == "AMBER"


def test_TST_073(h):
    h.activate("RUL-057")
    _, eid = h.new_patient()
    r = h.instr(eid, "SCR-008", {f"q{i}": v for i, v in zip(range(1, 10), [1, 1, 1, 0, 0, 0, 0, 0, 1])}, headers=h.patient("9991112222"))
    assert r.json()["total"] is None  # patients do not see totals
    a = h.alerts(eid, "RUL-057")[0]
    assert a.alt_id == "ALT-001" and a.trigger_data["total"] == 4


def _news(h, eid, **kw):
    base = dict(rr=16, spo2=97, on_oxygen=False, sbp=130, hr=80, consciousness="A", temp=37.0)
    base.update(kw)
    return h.instr(eid, "SCR-010", base, headers=h.staff("nurse1"))


def test_TST_074(h):
    h.activate("RUL-058", institution_adopts_news2=True)
    _, eid = h.new_patient()
    r = _news(h, eid, rr=26)
    assert r.json()["total"] == 3
    assert "single parameter" in h.alerts(eid, "RUL-058")[0].title


def test_TST_075(h):
    h.activate("RUL-058", institution_adopts_news2=True)
    _, eid = h.new_patient()
    r = _news(h, eid, rr=25, hr=115, temp=39.2)  # 3 + 2 + 2
    assert r.json()["total"] == 7
    a = h.alerts(eid, "RUL-058")[0]
    assert a.tier == "RED" and "emergency" in a.title


def test_TST_076(h):
    _, eid = h.new_patient()
    r = _news(h, eid, spo2=90, spo2_scale=2)
    assert r.status_code == 422 and "Scale 2" in r.text
    assert _news(h, eid, spo2=90, spo2_scale=2, scale2_documented_by_clinician=True).status_code == 200


def test_TST_077(h, client):
    h.activate("RUL-059")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/pending-results", json={"item": "Histopathology", "owner_role": "resident", "due_at": ago(48)}, headers=h.staff("resident1"))
    h.obs(eid, "CLN-081", {"v": 1})
    a = h.alerts(eid, "RUL-059")[0]
    assert a.owner_role == "resident" and a.backup_role


def test_TST_078(h, client, db):
    nav = h.staff("nav1")
    client.post("/api/v1/persons", json={"full_name": "A Person", "phone": "9991113333", "dob": "1960-01-01", "mrn": "MRN-X"}, headers=nav)
    r = client.post("/api/v1/persons", json={"full_name": "A Person", "phone": "9991113333", "dob": "1961-01-01", "mrn": "MRN-X"}, headers=nav)
    assert r.status_code == 409 and "no automatic merge" in r.text
    assert db.query(m.Person).filter_by(mrn="MRN-X").count() == 1
    assert db.query(m.AuditEvent).filter_by(action="identity_mismatch").count() == 1


def test_TST_079(h, db):
    h.activate("RUL-061", retry_hours=4)
    _, eid = h.new_patient()
    db.add(m.CheckIn(episode_id=eid, scheduled_for=NOW() - timedelta(hours=6), status="scheduled"))
    db.commit()
    h.obs(eid, "CLN-081", {"v": 1})
    assert tiers(h.alerts(eid, "RUL-061")) == {"ALT-019"}


def test_TST_080(h, client):
    pid, eid = h.new_patient()
    r = client.patch("/api/v1/me/preferences", json={"device_access": "basic_phone"}, headers=h.patient("9991112222"))
    assert "ivr" in r.json()["channels"]


def _caregiver(h, client, scopes):
    pt = h.patient("9991112222")
    link = client.post("/api/v1/caregivers", json={"name": "Daughter (synthetic)", "relationship": "daughter", "phone": "9993334444", "scopes": scopes}, headers=pt).json()
    code = client.post("/api/v1/auth/otp/request", json={"phone": "9993334444"}).json()["dev_code"]
    tok = client.post("/api/v1/auth/otp/verify", json={"phone": "9993334444", "code": code, "as_caregiver_for": link["id"]}).json()["token"]
    return pt, link, {"Authorization": f"Bearer {tok}"}


def test_TST_081(h, client, db):
    _, eid = h.new_patient()
    pt, link, cg = _caregiver(h, client, ["reminders", "symptoms"])
    assert client.get(f"/api/v1/episodes/{eid}/checkin", headers=cg).status_code == 200
    client.post(f"/api/v1/caregivers/{link['id']}/revoke", headers=pt)
    assert client.get(f"/api/v1/episodes/{eid}/checkin", headers=cg).status_code == 401
    assert db.query(m.AuditEvent).filter_by(object_type="caregiver_link", object_id=link["id"]).count() >= 2


def test_TST_082(h, client, db):
    _, eid = h.new_patient()
    _, _, cg = _caregiver(h, client, ["reminders"])
    assert client.get(f"/api/v1/episodes/{eid}/results", headers=cg).status_code == 403
    assert db.query(m.AuditEvent).filter_by(action="denied").count() >= 1


def test_TST_083(h, client):
    _, eid = h.new_patient()
    for t in (120, 110):
        h.instr(eid, "SCR-009", {f"q{i}": (8 if t == 120 else 7) for i in range(1, 16)}, headers=h.patient("9991112222"))
    assert not h.tasks(eid, "RUL-064")
    row = [r for r in client.get("/api/v1/rules", headers=h.staff("gov1")).json() if r["rule_id"] == "RUL-064"][0]
    assert row["latest_status"] == "DRAFT" and "mcid" in row["missing_local_values"]


def test_TST_084(h, client):
    h.activate("RUL-065")
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/outcomes", json={"type": "complication", "description": "Synthetic leak", "clavien_dindo": "IIIb"}, headers=h.staff("surgeon1"))
    t = h.tasks(eid, "RUL-065")
    assert t and t[0].owner_role == "governance_lead"


def test_TST_085(h, client, db):
    _, eid = h.new_patient()
    client.post(f"/api/v1/episodes/{eid}/questions", json={"text": "Open question before readmission"}, headers=h.patient("9991112222"))
    r = client.post(f"/api/v1/episodes/{eid}/readmission", params={"reason": "Synthetic dehydration day 9"}, headers=h.staff("resident1"))
    assert r.status_code == 200
    tl = client.get(f"/api/v1/episodes/{eid}", headers=h.staff("resident1")).json()
    assert any(e["type"] == "readmission" for e in tl["encounters"]) and tl["id"] == eid
    assert client.get(f"/api/v1/episodes/{eid}/questions", headers=h.staff("resident1")).json()[0]["status"] == "open"


def test_TST_086(h):
    h.activate("RUL-067")
    _, eid = h.new_patient(codes=["gastrectomy"])
    h.actual(eid, codes=["gastrectomy"], approach="open", stoma="none", urinary="none", end_time=ago(10))
    h.obs(eid, "CLN-035", {"v": 30}, headers=h.staff("diet1"))
    assert h.alerts(eid, "RUL-067")


def test_TST_087(h):
    h.activate("RUL-068")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-044", {"v": True}, headers=h.staff("diet1"))
    h.obs(eid, "CLN-026", {"v": "NJ"}, headers=h.staff("resident1"))
    assert h.alerts(eid, "RUL-068")


def test_TST_088(h):
    h.activate("RUL-069")
    _, eid = h.new_patient()
    r = h.instr(eid, "SCR-016", {"female": True, "non_smoker": True, "history_ponv_or_motion_sickness": False, "postop_opioids": True}, headers=h.staff("anaes1"))
    assert r.json()["total"] == 3
    t = h.tasks(eid, "RUL-069")[0].title
    assert "3" in t and "no prescription" in t


def test_TST_089(h):
    h.activate("RUL-070", days_before_surgery=5)
    _, eid = h.new_patient(surgery_in_days=3)
    h.obs(eid, "CLN-081", {"v": 1}, headers=h.patient("9991112222"))
    assert h.tasks(eid, "RUL-070")


def test_TST_090(h, db):
    from app.services.alerts import run_escalations
    h.activate("RUL-049", response_minutes=15)
    _, eid = h.new_patient()
    h.obs(eid, "CLN-098", {"v": "yes"}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-049")[0]
    run_escalations(db, NOW() + timedelta(minutes=16))
    db.refresh(a)
    assert a.escalation_level == 1
    run_escalations(db, NOW() + timedelta(minutes=40))
    db.refresh(a)
    assert a.escalation_level == 2
    roles = [e.detail.get("to_role") for e in db.query(m.AlertEvent).filter_by(alert_id=a.id, type="escalated")]
    assert roles == ["resident", "surgeon"]


def test_TST_091(h, client, db):
    h.activate("RUL-049")
    _, eid = h.new_patient()
    h.obs(eid, "CLN-098", {"v": "yes"}, headers=h.patient("9991112222"))
    a = h.alerts(eid, "RUL-049")[0]
    d = client.get(f"/api/v1/alerts/{a.id}", headers=h.staff("nurse1")).json()
    assert d["state"] == "delivered" and d["acknowledged_at"] is None
    assert any(e["type"] == "viewed" for e in d["history"])


def test_TST_092(h):
    _, eid = h.new_patient()
    r = h.obs(eid, "CLN-031", {"v": 150}, unit="lb")
    assert r.status_code == 422 and "unit" in r.text


def test_TST_093(h, db):
    _, eid = h.new_patient()
    for _ in range(2):
        assert h.obs(eid, "CLN-060", {"v": 11.2}, headers=h.staff("resident1"), idempotency_key="LIS-ACC-0001").status_code == 200
    assert db.query(m.Observation).filter_by(episode_id=eid, param_id="CLN-060").count() == 1


def test_TST_094(h, client, db):
    _, eid = h.new_patient()
    db.get(m.ParameterDef, "CLN-031").staleness_days = 30  # synthetic approved window
    db.commit()
    h.obs(eid, "CLN-031", {"v": 60}, collected_at=(NOW() - timedelta(days=60)).isoformat())
    rows = client.get(f"/api/v1/episodes/{eid}/observations", params={"param_id": "CLN-031"}, headers=h.staff("nurse1")).json()
    assert rows[0]["stale"] is True and "update" in rows[0]["stale_note"]


# ------------------------------------------------------------------ privacy / DPDP
def test_TST_095(h, client):
    n = client.get("/api/v1/notice/en").json()
    assert set(n["purposes"]) >= {"care_monitoring", "research", "aikosh_contribution"}
    # each purpose is a separate decision; nothing defaults to 'given'
    pid, _ = h.new_patient(phone="9991119999", consent=False)
    pt = h.patient("9991119999")
    r = client.post("/api/v1/consents", json={"decisions": {"care_monitoring": True}, "notice_version": "0.1-draft"}, headers=pt).json()
    assert r["consents"]["care_monitoring"]["status"] == "given" and "research" not in r["consents"]


def test_TST_096(h, db):
    pid, _ = h.new_patient()
    c = db.query(m.Consent).filter_by(person_id=pid, purpose="care_monitoring").one()
    assert c.given_by == "assisted" and c.witness


def test_TST_097(h, client, db):
    n = client.get("/api/v1/notice/hi").json()
    assert n["fallback"] is True and n["validation_status"] == "draft"  # no unvalidated Hindi notice presented as approved
    pid, _ = h.new_patient(phone="9991117777", consent=False)
    pt = h.patient("9991117777")
    client.post("/api/v1/consents", json={"decisions": {"care_monitoring": True}, "notice_version": n["version"], "language": "hi"}, headers=pt)
    c = db.query(m.Consent).filter_by(person_id=pid).one()
    assert c.language == "hi" and c.notice_version == "0.1-draft"


def test_TST_098(h, client, db):
    _, eid = h.new_patient()
    db.add(m.CheckIn(episode_id=eid, scheduled_for=NOW() + timedelta(hours=5), status="scheduled"))
    db.commit()
    r = client.post("/api/v1/consents/care_monitoring/withdraw", headers=h.patient("9991112222")).json()
    assert "care continues" in r["message"]
    db.expire_all()
    assert db.query(m.CheckIn).filter_by(episode_id=eid, status="scheduled").count() == 0
    assert any("withdrew" in t.title for t in h.tasks(eid))
    assert client.post(f"/api/v1/episodes/{eid}/checkin", json={"answers": {"redflag": "no"}}, headers=h.patient("9991112222")).status_code == 409


def test_TST_099(h, client, db):
    _, eid = h.new_patient()
    pt = h.patient("9991112222")
    o = h.obs(eid, "CLN-031", {"v": 61}, headers=pt).json()["id"]
    r = client.post(f"/api/v1/episodes/{eid}/observations/{o}/correct", json={"value": {"v": 60}, "reason": "typo"}, headers=pt)
    assert r.status_code == 200 and r.json()["version"] == 2
    old = db.get(m.Observation, o); db.refresh(old)
    assert old.superseded_by == r.json()["id"] and old.value["v"] == 61


def test_TST_100(h, client):
    h.new_patient()
    r = client.get("/api/v1/me/data-summary", headers=h.patient("9991112222"))
    assert r.status_code == 200 and "consents" in r.json()
    assert client.get("/api/v1/me/data-summary").status_code == 401


def test_TST_101(h, client):
    h.new_patient()
    r = client.post("/api/v1/rights-requests", json={"type": "erasure", "detail": "Please delete my data"}, headers=h.patient("9991112222")).json()
    assert "cannot be erased" in r["note"]


def test_TST_102(h, client):
    r = client.post("/api/v1/persons", json={"full_name": "Minor", "phone": "9991116666", "dob": (NOW() - timedelta(days=17 * 365)).date().isoformat()}, headers=h.staff("nav1"))
    assert r.status_code == 422 and "18" in r.text


def test_TST_103(h, client, db):
    _, eid = h.new_patient()
    admin = h.staff("admin1")
    r = client.post("/api/v1/admin/staff", json={"username": "nurse_x", "display_name": "Unassigned nurse (synthetic)", "role": "nurse", "password": "Synthetic-Pass-123"}, headers=admin)
    import pyotp
    secret = r.json()["mfa_enrolment_uri"].split("secret=")[1].split("&")[0]
    tok = client.post("/api/v1/auth/staff/login", json={"username": "nurse_x", "password": "Synthetic-Pass-123", "totp": pyotp.TOTP(secret).now()}).json()["token"]
    hx = {"Authorization": f"Bearer {tok}"}
    for _ in range(3):
        assert client.get(f"/api/v1/episodes/{eid}", headers=hx).status_code == 403
    assert db.query(m.AuditEvent).filter_by(action="denied").count() >= 3
    assert db.query(m.Notification).filter_by(template="security_denials").count() >= 1


@pytest.mark.skip(reason="Infrastructure drill (backup restore, RPO/RTO) – requires the deployment environment; procedure in docs/DEPLOYMENT.md")
def test_TST_104():
    pass


@pytest.mark.skip(reason="AI-003 retrieval-grounded explanation not implemented in MVP (recommended founder decision: no patient-facing generative AI in MVP)")
def test_TST_105():
    pass


@pytest.mark.skip(reason="AI-001 speech-to-text not implemented in MVP; interface reserved")
def test_TST_106():
    pass
