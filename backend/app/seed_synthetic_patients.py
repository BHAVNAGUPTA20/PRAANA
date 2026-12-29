"""Idempotently provision PRAANA's three synthetic patient demo identities.

This deliberately does not seed staff accounts, passwords, caregiver links, or real patient data.
It is permitted in production only when PRAANA_DEMO_MODE=true.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app import models as m
from app.core.config import get_settings
from app.core.db import SessionLocal

DEMO_PATIENTS = [
    ("Sita Devi (synthetic)", "9990000001", date(1962, 4, 2), "female", "SYN-1001", "home", -3),
    ("Ramesh Kumar (synthetic)", "9990000002", date(1958, 9, 15), "male", "SYN-1002", "preop", 12),
    ("Kamla Negi (synthetic)", "9990000003", date(1970, 1, 20), "female", "SYN-1003", "postop", -1),
]


def main():
    settings = get_settings()
    if settings.env == "production" and not settings.demo_mode:
        raise SystemExit("Refusing synthetic provisioning: PRAANA_DEMO_MODE must be true.")
    db = SessionLocal()
    created_users = created_people = created_episodes = 0
    try:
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
                db.add(m.Episode(
                    person_id=person.id, status=status, diagnosis="Synthetic demonstration record",
                    surgery_date=now + timedelta(days=day_offset),
                    decision_date=now - timedelta(days=20),
                    top_concern="I am worried about how I will manage at home." if status == "home" else None,
                    pathway_families=["GI"],
                ))
                created_episodes += 1
        db.commit()
        print({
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
