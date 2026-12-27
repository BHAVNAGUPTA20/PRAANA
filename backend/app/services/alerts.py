"""Closed-loop alerts (ALT register, Figure 4) and escalation ladder (RUL-071).

States: delivered → acknowledged → action_recorded / unable_to_contact → closed.
- Opening an alert is NOT acknowledgement (TST-091).
- Only authenticated human clinical staff may close; closure requires an outcome (AI-013).
- Unacknowledged alerts escalate at each deadline: owner → backup → supervisor (surgeon) → service lead (governance).
"""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.core.audit import audit
from app.core.security import CLOSE_ALERT_ROLES
from app.services import notify

LADDER_EXTRA = ["surgeon", "governance_lead"]
CLOSURE_STATES = ["assessed_advice_given", "review_booked", "admitted", "directed_to_emergency_services", "false_positive_with_reason",
                  "plan_documented", "unable_to_contact_after_retries"]


def _event(db, alert, type_, actor=None, **detail):
    db.add(m.AlertEvent(alert_id=alert.id, type=type_, actor=getattr(actor, "id", actor), detail=detail))


def create_alert(db: Session, *, episode: m.Episode, alt_id: str, rule_id: str, rule_version: int, evaluation_id: str, tier: str,
                 title: str, trigger: dict, owner_role: str, backup_role: str | None, response_minutes: int | None,
                 patient_message: str | None, clinician_message: str | None, now: datetime | None = None) -> m.Alert:
    now = now or datetime.now(timezone.utc)
    a = m.Alert(episode_id=episode.id, alt_id=alt_id, rule_id=rule_id, rule_version=rule_version, evaluation_id=evaluation_id, tier=tier,
                title=title, trigger_data=trigger, owner_role=owner_role, backup_role=backup_role, response_minutes=response_minutes,
                due_at=now + timedelta(minutes=response_minutes) if response_minutes else None, patient_message=patient_message,
                clinician_message=clinician_message, created_at=now)
    db.add(a)
    db.flush()
    _event(db, a, "created", None, owner_role=owner_role, due_at=a.due_at.isoformat() if a.due_at else None)
    ch = "sms" if tier in ("RED", "AMBER") else "inapp"
    notify.queue(db, channel=ch, template="staff_alert", body=f"PRAANA {tier} alert {alt_id}: {title}", to_role=owner_role, alert_id=a.id)
    _event(db, a, "notification", None, channel=ch, to_role=owner_role)
    audit(db, "system", "create", "alert", a.id, episode.person_id, {"alt": alt_id, "rule": rule_id, "tier": tier})
    return a


def _ensure_staff(principal):
    if principal is None or not getattr(principal, "is_staff", False):
        raise HTTPException(403, "Only authenticated clinical staff can act on alerts")
    if principal.claims.get("actor_type") == "ai":
        raise HTTPException(403, "AI services cannot acknowledge, downgrade or close alerts")


def acknowledge(db, alert: m.Alert, principal):
    _ensure_staff(principal)
    if alert.state == "closed":
        raise HTTPException(409, "Alert already closed")
    if alert.acknowledged_at is None:
        alert.state, alert.acknowledged_by, alert.acknowledged_at = "acknowledged", principal.id, datetime.now(timezone.utc)
        alert.owner_user_id = principal.id
        _event(db, alert, "acknowledged", principal)
        audit(db, principal, "alert_state", "alert", alert.id, None, {"state": "acknowledged"})
    return alert


def record_action(db, alert, principal, action: str, unable_to_contact: bool = False):
    _ensure_staff(principal)
    if alert.acknowledged_at is None:
        acknowledge(db, alert, principal)
    alert.state = "unable_to_contact" if unable_to_contact else "action_recorded"
    _event(db, alert, "unable_to_contact" if unable_to_contact else "action", principal, text=action)
    audit(db, principal, "alert_state", "alert", alert.id, None, {"state": alert.state})
    return alert


def close(db, alert, principal, closure_state: str, outcome: str, patient_informed: bool):
    _ensure_staff(principal)
    if principal.role not in CLOSE_ALERT_ROLES:
        raise HTTPException(403, "This role cannot close clinical alerts")
    if closure_state not in CLOSURE_STATES:
        raise HTTPException(422, f"closure_state must be one of {CLOSURE_STATES}")
    if not outcome or len(outcome.strip()) < 5:
        raise HTTPException(422, "A documented outcome is required to close an alert")
    if alert.state not in ("action_recorded", "unable_to_contact"):
        raise HTTPException(409, "Record the action taken before closing")
    alert.state, alert.closure_state, alert.outcome = "closed", closure_state, outcome
    alert.closed_by, alert.closed_at = principal.id, datetime.now(timezone.utc)
    _event(db, alert, "closed", principal, closure_state=closure_state, patient_informed=patient_informed)
    audit(db, principal, "alert_state", "alert", alert.id, None, {"state": "closed", "closure": closure_state})
    return alert


def ladder(alert: m.Alert):
    seq = [alert.owner_role]
    if alert.backup_role and alert.backup_role not in seq:
        seq.append(alert.backup_role)
    for r in LADDER_EXTRA:
        if r not in seq:
            seq.append(r)
    return seq


def run_escalations(db: Session, now: datetime | None = None) -> list[m.Alert]:
    """RUL-071. Called by the background loop and by tests with a controlled clock."""
    now = now or datetime.now(timezone.utc)
    out = []
    q = select(m.Alert).where(m.Alert.state == "delivered", m.Alert.due_at.is_not(None), m.Alert.due_at <= now)
    for a in db.execute(q).scalars():
        seq = ladder(a)
        nxt = min(a.escalation_level + 1, len(seq) - 1)
        if nxt == a.escalation_level and a.escalation_level == len(seq) - 1:
            # top of ladder: repeat notification each interval
            pass
        a.escalation_level = nxt
        a.due_at = now + timedelta(minutes=a.response_minutes or 60)
        role = seq[nxt]
        _event(db, a, "escalated", None, to_role=role, level=nxt)
        notify.queue(db, channel="sms", template="staff_escalation", body=f"PRAANA ESCALATED {a.alt_id}: {a.title} (unacknowledged)", to_role=role, alert_id=a.id)
        audit(db, "system", "alert_state", "alert", a.id, None, {"escalated_to": role, "level": nxt})
        out.append(a)
    db.commit()
    return out
