"""Reference-data and synthetic-demo seeding.

python -m app.seed reference   → data dictionary (100 CLN), rules (65, all DRAFT), notices, education items (DRAFT)
python -m app.seed demo        → SYNTHETIC staff and patients for development (never run in production)
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone

import pyotp
from sqlalchemy import select

from app import models as m
from app.core import security as sec
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.rules.catalogue import REG
from app.services.rules_engine import seed_rules

EDU_MODULES = {"EDU-008": ["PTH-003"], "EDU-009": ["PTH-003"], "EDU-010": ["PTH-005", "PTH-007", "PTH-008"], "EDU-011": ["PTH-008"]}

NOTICE_EN_SUMMARY = (
    "PRAANA helps your hospital team prepare you for surgery and stay in touch after you go home. "
    "We collect your contact details, the answers you give in check-ins, and information your care team records. "
    "We use it only for your care, and for other purposes only if you agree. Your care team can see it; caregivers only see what you allow. "
    "You can withdraw consent, ask to see or correct your data, or complain at any time. PRAANA is not an emergency service.")
NOTICE_EN_DETAIL = (
    "Data we collect: name, date of birth, phone, language and channel preferences; symptoms, eating, pain, stoma/urine information and concerns you report; "
    "assessments, procedures, test results and plans recorded by staff. Purposes: (1) care coordination and remote monitoring; (2) reminders by SMS/voice; "
    "(3) optional approved research; (4) de-identified quality improvement; (5) optional contribution of an anonymised dataset (no names or contact details) to IndiaAI/NCG on AIKosh. "
    "Who sees it: your assigned care team by role; caregivers within the scopes you choose; technology providers under contract. Storage: in India, encrypted. "
    "Retention: as required for medical records; app-only data can be erased on request. Your rights: access, correction, erasure (subject to law), grievance, nomination. "
    "Contact: [Data Protection Officer contact – set by institution]. You may also complain to the Data Protection Board of India. "
    "STATUS: DRAFT – requires legal and data-protection review (DPDP-003).")


def seed_reference(db):
    D = json.loads(REG.read_text())
    n = 0
    for r in D["P"]:
        if db.get(m.ParameterDef, r[0]):
            continue
        db.add(m.ParameterDef(id=r[0], name=r[1], domain=r[2], definition=r[3], data_type=r[4], unit=None if r[5] == "—" else r[5], allowed=r[6],
                              collected_by=r[7], owner_role=r[8], timing=r[9], rules=r[10], reference=r[12], evidence_class=r[13]))
        n += 1
    db.commit()
    if not db.execute(select(m.Notice)).first():
        db.add(m.Notice(version="0.1-draft", language="en", summary=NOTICE_EN_SUMMARY, detail=NOTICE_EN_DETAIL, validation_status="draft"))
        db.commit()
    if not db.execute(select(m.EducationItem)).first():
        for e in D["EDU"]:
            db.add(m.EducationItem(edu_id=e[0], topic=e[1], audience=e[2], phase=e[3], body=e[5], teach_back=None if e[6] == "—" else e[6],
                                   source=e[7], approver_role=e[8], status="draft", modules=EDU_MODULES.get(e[0], [])))
        db.commit()
    rules = seed_rules(db)
    return {"parameters": n, "rules": rules}


STAFF = [("nurse1", "Nurse Asha (synthetic)", "nurse"), ("resident1", "Dr Rohan – Resident (synthetic)", "resident"),
         ("surgeon1", "Dr Meera – Surgical Oncologist (synthetic)", "surgeon"), ("anaes1", "Dr Kabir – Anaesthesiologist (synthetic)", "anaesthesiologist"),
         ("diet1", "Priya – Dietitian (synthetic)", "dietitian"), ("physio1", "Arjun – Physiotherapist (synthetic)", "physiotherapist"),
         ("pharm1", "Neha – Pharmacist (synthetic)", "pharmacist"), ("nav1", "Sunil – Navigator (synthetic)", "coordinator"),
         ("admin1", "Admin (synthetic)", "administrator"), ("gov1", "Dr Rao – Governance Lead (synthetic)", "governance_lead"),
         ("dpo1", "DPO (synthetic)", "dpo"), ("sec1", "Security (synthetic)", "it_security")]
DEMO_PASSWORD = "Praana-Demo-2026!"  # synthetic development accounts only


_HASH = None


def seed_demo(db):
    global _HASH
    assert get_settings().env != "production", "Never seed synthetic data in production"
    _HASH = _HASH or sec.hash_password(DEMO_PASSWORD)
    users = {}
    for un, name, role in STAFF:
        u = db.execute(select(m.User).where(m.User.username == un)).scalar_one_or_none()
        if not u:
            u = m.User(username=un, display_name=name, role=role, password_hash=_HASH, totp_secret=pyotp.random_base32(), is_synthetic=True)
            db.add(u)
            db.flush()
        users[role] = u
    db.commit()
    if db.execute(select(m.Person).where(m.Person.is_synthetic.is_(True))).first():
        return {"staff": len(users), "patients": "already seeded"}
    team = [users[r] for r in ("nurse", "resident", "surgeon", "anaesthesiologist", "dietitian", "physiotherapist", "pharmacist", "coordinator")]
    now = datetime.now(timezone.utc)
    demo = [("Sita Devi (synthetic)", "9990000001", date(1962, 4, 2), "female", "SYN-1001", "home", -3, ["right_hemicolectomy", "ileostomy_formation"], "laparoscopic", "loop_ileostomy", "none"),
            ("Ramesh Kumar (synthetic)", "9990000002", date(1958, 9, 15), "male", "SYN-1002", "preop", 12, ["gastrectomy"], None, None, None),
            ("Kamla Negi (synthetic)", "9990000003", date(1970, 1, 20), "female", "SYN-1003", "postop", -1, ["ovarian_cytoreduction", "sigmoid_colectomy"], "open", "none", "ureteric_reimplant")]
    for name, phone, dob, sex, mrn, status, days, codes, approach, stoma, urinary in demo:
        u = m.User(role="patient", display_name=name, phone=phone, is_synthetic=True)
        db.add(u)
        db.flush()
        p = m.Person(user_id=u.id, full_name=name, phone=phone, phone_verified=True, dob=dob, sex=sex, mrn=mrn, language="en", channels=["app"], is_synthetic=True)
        db.add(p)
        db.flush()
        for purpose in ("care_monitoring", "notifications_sms"):
            db.add(m.Consent(person_id=p.id, purpose=purpose, status="given", notice_version="0.1-draft", language="en", given_by="self"))
        ep = m.Episode(person_id=p.id, status=status, diagnosis="Synthetic diagnosis", surgery_date=now + timedelta(days=days),
                       decision_date=now - timedelta(days=20), top_concern="I am worried about how I will manage at home." if status == "home" else None)
        db.add(ep)
        db.flush()
        for t in team:
            db.add(m.CareTeamAssignment(episode_id=ep.id, user_id=t.id, role=t.role))
        db.add(m.Procedure(episode_id=ep.id, kind="planned", codes=codes))
        if status != "preop":
            from app.services.clinical import activate_from_actual
            pr = m.Procedure(episode_id=ep.id, kind="actual", codes=codes, approach=approach, stoma=stoma, urinary=urinary, end_time=now + timedelta(days=days), epidural=False)
            db.add(pr)
            db.flush()
            activate_from_actual(db, ep, pr, None)
        ep.pathway_families = ["GI"] if status != "postop" else ["GI", "GYN_URO"]
    db.commit()
    return {"staff": len(users), "patients": len(demo), "password_for_all_synthetic_staff": DEMO_PASSWORD}


def bootstrap_admin(db, username: str) -> dict:
    """Create the first administrator for a real deployment. Prints a one-time random password and MFA enrolment URI."""
    import secrets
    if db.execute(select(m.User).where(m.User.role == "administrator", m.User.is_synthetic.is_(False))).first():
        raise SystemExit("A non-synthetic administrator already exists – create further staff from the admin API.")
    pw = secrets.token_urlsafe(18)
    secret = pyotp.random_base32()
    db.add(m.User(username=username, display_name=username, role="administrator", password_hash=sec.hash_password(pw), totp_secret=secret, is_synthetic=False))
    db.commit()
    return {"username": username, "one_time_password": pw, "mfa_enrolment_uri": f"otpauth://totp/PRAANA:{username}?secret={secret}&issuer=PRAANA",
            "note": "Shown once. Enrol MFA now and change the password (rotate by re-creating the account until a change-password endpoint exists)."}


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "reference"
    db = SessionLocal()
    print(seed_reference(db))
    if what == "demo":
        print(seed_demo(db))
    elif what == "admin":
        print(bootstrap_admin(db, sys.argv[2] if len(sys.argv) > 2 else "admin"))
