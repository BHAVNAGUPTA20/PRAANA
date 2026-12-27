"""Row-level access decisions (Role-Permission Matrix, Blueprint Part VIII; RUL-063).

- Patients: only their own person/episodes.
- Caregivers: only the linked patient, only within granted scopes; checked on every request.
- Clinical staff: only episodes they are assigned to (CareTeamAssignment).
- Governance lead / administrator: aggregate views only via dedicated endpoints.
Every denial is audited (TST-103).
"""
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.core.audit import audit
from app.core.security import CLINICAL_ROLES, Principal

SCOPES = ["reminders", "plan", "medicines", "symptoms", "results", "messages"]


def person_for_user(db: Session, p: Principal) -> m.Person | None:
    if p.role == "patient":
        return db.execute(select(m.Person).where(m.Person.user_id == p.id)).scalar_one_or_none()
    if p.role == "caregiver":
        link = db.get(m.CaregiverLink, p.claims.get("link"))
        return db.get(m.Person, link.person_id) if link else None
    return None


def caregiver_scopes(db: Session, p: Principal) -> list[str]:
    link = db.get(m.CaregiverLink, p.claims.get("link"))
    return list(link.scopes or []) if link and link.status == "active" else []


def check_episode(db: Session, p: Principal, episode_id: str, scope: str | None = None, write: bool = False) -> m.Episode:
    ep = db.get(m.Episode, episode_id)
    if not ep:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Episode not found")
    ok = False
    if p.role == "patient":
        person = person_for_user(db, p)
        ok = person is not None and person.id == ep.person_id
    elif p.role == "caregiver":
        link = db.get(m.CaregiverLink, p.claims.get("link"))
        ok = bool(link and link.status == "active" and link.person_id == ep.person_id and (scope is None or scope in (link.scopes or [])))
    elif p.role in CLINICAL_ROLES:
        ok = db.execute(select(m.CareTeamAssignment).where(m.CareTeamAssignment.episode_id == episode_id,
                                                           m.CareTeamAssignment.user_id == p.id)).first() is not None
    if not ok:
        audit(db, p, "denied", "episode", episode_id, ep.person_id, {"scope": scope, "write": write})
        _security_watch(db, p)
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this record")
    return ep


def check_person(db: Session, p: Principal, person_id: str) -> m.Person:
    person = db.get(m.Person, person_id)
    if not person:
        raise HTTPException(404, "Not found")
    mine = person_for_user(db, p)
    if p.role == "patient" and mine and mine.id == person_id:
        return person
    if p.role == "coordinator":
        return person  # navigator registers and supports onboarding (assisted consent)
    if p.role in CLINICAL_ROLES:
        eps = [e.id for e in db.execute(select(m.Episode).where(m.Episode.person_id == person_id)).scalars()]
        if eps and db.execute(select(m.CareTeamAssignment).where(m.CareTeamAssignment.episode_id.in_(eps),
                                                                 m.CareTeamAssignment.user_id == p.id)).first():
            return person
    audit(db, p, "denied", "person", person_id, person_id, {})
    db.commit()
    raise HTTPException(403, "You do not have access to this record")


def _security_watch(db, p, threshold: int = 3, minutes: int = 10):
    """Notify IT security when one account is repeatedly denied (TST-103)."""
    from datetime import datetime, timedelta, timezone
    from app.services import notify
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    n = db.query(m.AuditEvent).filter(m.AuditEvent.actor_id == p.id, m.AuditEvent.action == "denied", m.AuditEvent.ts >= since).count()
    if n + 1 >= threshold:
        notify.queue(db, channel="inapp", template="security_denials", body=f"Repeated access denials for user {p.id} ({p.role}): {n + 1} in {minutes} min",
                     to_role="it_security")
