"""Idempotently provision PRAANA's three synthetic patient demo identities.

Also loads the shared reference data (privacy notice, lessons, data dictionary, rules – all DRAFT). Without it a
patient can sign in but cannot pass the consent screen, which is what broke the first production demo.

If PRAANA_DEMO_STAFF_PASSWORD is set, a synthetic care team is created and assigned to these three patients only.
The password is never stored in the repository and the well-known development password is refused.
No caregiver links, consents or real patient data are created.
It is permitted in production only when PRAANA_DEMO_MODE=true.
"""
import os
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app import models as m
from app.core.config import get_settings
from app.core import security as sec
from app.core.db import SessionLocal
from app.seed import DEMO_PASSWORD, STAFF, seed_reference
from app.services.clinical import activate_from_actual, activate_from_planned

# phone → (procedure codes, approach, stoma, urinary); mirrors the development seed
DEMO_PROCEDURES = {
    "9990000001": (["right_hemicolectomy", "ileostomy_formation"], "laparoscopic", "loop_ileostomy", "none"),
    "9990000002": (["gastrectomy"], None, None, None),
    "9990000003": (["ovarian_cytoreduction", "sigmoid_colectomy"], "open", "none", "ureteric_reimplant"),
}
CARE_TEAM = {"nurse", "resident", "surgeon", "anaesthesiologist", "dietitian", "physiotherapist", "pharmacist", "coordinator"}

DEMO_PATIENTS = [
    ("Sita Devi (synthetic)", "9990000001", date(1962, 4, 2), "female", "SYN-1001", "home", -3),
    ("Ramesh Kumar (synthetic)", "9990000002", date(1958, 9, 15), "male", "SYN-1002", "preop", 12),
    ("Kamla Negi (synthetic)", "9990000003", date(1970, 1, 20), "female", "SYN-1003", "postop", -1),
]


def _staff(db, password: str) -> list[m.User]:
    if len(password) < 14 or password == DEMO_PASSWORD:
        raise SystemExit("PRAANA_DEMO_STAFF_PASSWORD must be at least 14 characters and must not be the published development password.")
    if db.execute(select(m.Person.id).where(m.Person.is_synthetic.is_(False))).first():
        raise SystemExit("Refusing to create demo staff: this database contains non-synthetic patients.")
    team = []
    for username, name, role in STAFF:
        if role not in CARE_TEAM:
            continue
        u = db.execute(select(m.User).where(m.User.username == username)).scalar_one_or_none()
        if u and not u.is_synthetic:
            raise SystemExit(f"Refusing to modify non-synthetic staff account {username}.")
        if not u:
            u = m.User(username=username, display_name=name, role=role, totp_secret=sec.new_totp_secret(), is_synthetic=True)
            db.add(u)
        if not u.password_hash or not sec.verify_password(password, u.password_hash):
            u.password_hash = sec.hash_password(password)
        team.append(u)
    db.flush()
    return team


def _complete_episode(db, ep: m.Episode, phone: str, team: list[m.User]) -> None:
    """Add the operation and care team if absent; never changes anything already recorded."""
    if not db.execute(select(m.Procedure).where(m.Procedure.episode_id == ep.id)).first():
        codes, approach, stoma, urinary = DEMO_PROCEDURES[phone]
        planned = m.Procedure(episode_id=ep.id, kind="planned", codes=codes)
        db.add(planned)
        activate_from_planned(db, ep, planned)
        if approach:
            actual = m.Procedure(episode_id=ep.id, kind="actual", codes=codes, approach=approach, stoma=stoma, urinary=urinary, end_time=ep.surgery_date, epidural=False)
            db.add(actual)
            db.flush()
            activate_from_actual(db, ep, actual, None)
    have = set(db.execute(select(m.CareTeamAssignment.user_id).where(m.CareTeamAssignment.episode_id == ep.id)).scalars())
    for u in team:
        if u.id not in have:
            db.add(m.CareTeamAssignment(episode_id=ep.id, user_id=u.id, role=u.role))


def main():
    settings = get_settings()
    if settings.env == "production" and not settings.demo_mode:
        raise SystemExit("Refusing synthetic provisioning: PRAANA_DEMO_MODE must be true.")
    db = SessionLocal()
    created_users = created_people = created_episodes = 0
    password = os.environ.get("PRAANA_DEMO_STAFF_PASSWORD", "")
    try:
        reference = seed_reference(db)
        team = _staff(db, password) if password else []
        now = datetime.now(timezone.utc)
        for name, phone, dob, sex, mrn, status, day_offset in DEMO_PATIENTS:
            user = db.execute(select(m.User).where(m.User.phone == phone)).scalar_one_or_none()
            if user and not user.is_synthetic:
                raise SystemExit(f"Refusing to modify non-synthetic account for demo phone ending {phone[-4:]}.")
            if not user:
                user = m.User(role="patient", display_name=name, phone=phone, is_synthetic=True)
                db.add(user)
                db.flush()
                created_users += 1
            person = db.execute(select(m.Person).where(m.Person.user_id == user.id)).scalar_one_or_none()
            if person and not person.is_synthetic:
                raise SystemExit(f"Refusing to modify non-synthetic person for demo phone ending {phone[-4:]}.")
            if not person:
                person = db.execute(select(m.Person).where(m.Person.phone == phone)).scalars().first()
                if person and not person.is_synthetic:
                    raise SystemExit(f"Refusing to modify non-synthetic person for demo phone ending {phone[-4:]}.")
                if not person:
                    person = m.Person(
                        user_id=user.id, full_name=name, phone=phone, phone_verified=True,
                        dob=dob, sex=sex, mrn=mrn, language="en", channels=["app"], is_synthetic=True
                    )
                    db.add(person)
                    db.flush()
                    created_people += 1
                elif person.user_id is None:
                    person.user_id = user.id
            episodes = db.execute(select(m.Episode).where(m.Episode.person_id == person.id)).scalars().all()
            if not episodes:
                ep = m.Episode(
                    person_id=person.id, status=status, diagnosis="Synthetic demonstration record",
                    surgery_date=now + timedelta(days=day_offset),
                    decision_date=now - timedelta(days=20),
                    top_concern="I am worried about how I will manage at home." if status == "home" else None,
                    pathway_families=["GI"],
                )
                db.add(ep)
                db.flush()
                created_episodes += 1
                episodes = [ep]
            for ep in episodes:
                _complete_episode(db, ep, phone, team)
        db.commit()
        print({
            "reference_data": reference,
            "synthetic_staff_ready": len(team),
            "created_synthetic_users": created_users,
            "created_synthetic_people": created_people,
            "created_synthetic_episodes": created_episodes,
            "demo_patient_count": len(DEMO_PATIENTS),
            "real_patient_records_modified": 0,
        })
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
