def test_health(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_seeded_rules_all_draft(h, client):
    r = client.get("/api/v1/rules", headers=h.staff("gov1"))
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 65
    assert all(x["latest_status"] == "DRAFT" and x["active_version"] is None for x in rows)


def test_new_patient_and_rule(h):
    pid, eid = h.new_patient(codes=["right_hemicolectomy"])
    h.activate("RUL-048")
    r = h.obs(eid, "CLN-097", {"v": "yes"}, headers=h.patient("9991112222"))
    assert r.status_code == 200, r.text
    assert any(c["alt"] == "ALT-001" for c in r.json()["created"])
