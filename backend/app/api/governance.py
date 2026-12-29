"""Alerts (MOD-016), rules governance (MOD-015), registers, audit, admin, IVR/SMS channel webhook (MOD-020)."""
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as m
from app.api.people import has_consent
from app.core import security as sec
from app.core.access import check_episode
from app.core.audit import audit, verify_chain
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import CLINICAL_ROLES, Principal, current_principal, require_roles
from app.services import alerts as A
from app.services import clinical as C
from app.services import rules_engine as R

router = APIRouter(tags=["Alerts, rules and governance"])
REG = json.loads((Path(__file__).resolve().parents[3] / "registers" / "blueprint_registers.json").read_text())


def _alert_out(db, a: m.Alert, events=True):
    ep = db.get(m.Episode, a.episode_id)
    out = {"id": a.id, "alt_id": a.alt_id, "rule_id": a.rule_id, "rule_version": a.rule_version, "tier": a.tier, "title": a.title,
           "trigger_data": {k: v for k, v in a.trigger_data.items() if k != "_sig"}, "owner_role": a.owner_role, "backup_role": a.backup_role,
           "owner_user_id": a.owner_user_id, "state": a.state, "escalation_level": a.escalation_level, "escalated_to": A.ladder(a)[a.escalation_level],
           "due_at": a.due_at, "acknowledged_by": a.acknowledged_by, "acknowledged_at": a.acknowledged_at, "outcome": a.outcome,
           "closure_state": a.closure_state, "closed_by": a.closed_by, "closed_at": a.closed_at, "created_at": a.created_at,
           "patient_message": a.patient_message, "clinician_message": a.clinician_message, "episode_id": a.episode_id,
           "patient": ep.person.full_name, "mrn": ep.person.mrn}
    if events:
        out["history"] = [{"type": e.type, "actor": e.actor, "detail": e.detail, "at": e.created_at}
                          for e in db.execute(select(m.AlertEvent).where(m.AlertEvent.alert_id == a.id).order_by(m.AlertEvent.created_at)).scalars()]
        rv = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == a.rule_id, m.RuleVersion.version == a.rule_version)).scalar_one_or_none()
        if rv:
            c = rv.definition["card"]
            out["rule"] = {"name": c["name"], "evidence_class": c["cls"], "refs": c["refs"], "locator": c["locator"], "grade": c["grade"],
                           "logic": c["logic"], "action": c["action"], "owner": c["owner"], "escalation": c["esc"], "closure": c["closure"],
                           "parameters": rv.parameters, "approved_by": rv.approved_by, "protocol": rv.approval_protocol_id}
    return out


@router.get("/alerts", summary="Alert inbox – assigned episodes, ordered by tier then due time")
def inbox(state: str = "open", db: Session = Depends(get_db), p: Principal = Depends(require_roles(*CLINICAL_ROLES))):
    q = select(m.Alert).join(m.CareTeamAssignment, m.CareTeamAssignment.episode_id == m.Alert.episode_id).where(m.CareTeamAssignment.user_id == p.id)
    if state == "open":
        q = q.where(m.Alert.state != "closed")
    rows = db.execute(q).scalars().all()
    rank = {"RED": 0, "AMBER": 1, "BLUE": 2, "GREY": 3}
    rows.sort(key=lambda a: (rank.get(a.tier, 9), a.due_at or datetime.max.replace(tzinfo=timezone.utc)))
    return [_alert_out(db, a, events=False) for a in rows]


@router.get("/alerts/{alert_id}", summary="Alert detail with trigger data, rule, history (viewing ≠ acknowledging)")
def detail(alert_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*CLINICAL_ROLES))):
    a = db.get(m.Alert, alert_id)
    if not a:
        raise HTTPException(404)
    check_episode(db, p, a.episode_id)
    db.add(m.AlertEvent(alert_id=a.id, type="viewed", actor=p.id))
    audit(db, p, "view", "alert", a.id, None, {})
    db.commit()
    return _alert_out(db, a)


@router.post("/alerts/{alert_id}/acknowledge", summary="Acknowledge (named person)")
def ack(alert_id: str, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    a = db.get(m.Alert, alert_id)
    if not a:
        raise HTTPException(404)
    if p.role in CLINICAL_ROLES:
        check_episode(db, p, a.episode_id)
    A.acknowledge(db, a, p)
    db.commit()
    return _alert_out(db, a)


class ActionIn(BaseModel):
    action: str = Field(min_length=3)
    unable_to_contact: bool = False


@router.post("/alerts/{alert_id}/action", summary="Record action taken / unable to contact")
def action(alert_id: str, body: ActionIn, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    a = db.get(m.Alert, alert_id)
    if not a:
        raise HTTPException(404)
    if p.role in CLINICAL_ROLES:
        check_episode(db, p, a.episode_id)
    A.record_action(db, a, p, body.action, body.unable_to_contact)
    db.commit()
    return _alert_out(db, a)


class CloseIn(BaseModel):
    closure_state: str
    outcome: str
    patient_informed: bool


@router.post("/alerts/{alert_id}/close", summary="Human closure with documented outcome (AI cannot close)")
def close(alert_id: str, body: CloseIn, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    a = db.get(m.Alert, alert_id)
    if not a:
        raise HTTPException(404)
    if p.role in CLINICAL_ROLES:
        check_episode(db, p, a.episode_id)
    A.close(db, a, p, body.closure_state, body.outcome, body.patient_informed)
    db.commit()
    return _alert_out(db, a)


@router.get("/alerts-meta/closure-states")
def closure_states():
    return A.CLOSURE_STATES


@router.post("/system/escalations/run", summary="Run escalation ladder now (also runs on a background timer)")
def run_esc(db: Session = Depends(get_db), p: Principal = Depends(require_roles("administrator", "governance_lead"))):
    return {"escalated": [a.id for a in A.run_escalations(db)]}


# ---------------- tasks inbox
@router.get("/tasks", summary="My open tasks (role-based, assigned episodes)")
def my_tasks(db: Session = Depends(get_db), p: Principal = Depends(require_roles(*CLINICAL_ROLES))):
    q = (select(m.Task).join(m.CareTeamAssignment, m.CareTeamAssignment.episode_id == m.Task.episode_id)
         .where(m.CareTeamAssignment.user_id == p.id, m.Task.status == "open"))
    rows = db.execute(q.order_by(m.Task.created_at)).scalars().all()
    return [{"id": t.id, "episode_id": t.episode_id, "patient": db.get(m.Episode, t.episode_id).person.full_name, "source": t.source, "title": t.title,
             "owner_role": t.owner_role, "mine": t.owner_role == p.role, "created_at": t.created_at} for t in rows]


# ---------------- rules governance
@router.get("/rules", summary="Rule library summary (status, active version, missing local values)")
def rules(db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    if not p.is_staff:
        raise HTTPException(403)
    return R.rule_summary(db)


@router.get("/rules/{rule_id}", summary="All versions of a rule with Blueprint card")
def rule(rule_id: str, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    if not p.is_staff:
        raise HTTPException(403)
    rows = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id).order_by(m.RuleVersion.version)).scalars().all()
    if not rows:
        raise HTTPException(404)
    return [{"version": r.version, "status": r.status, "definition": r.definition, "parameters": r.parameters, "reviewed_by": r.reviewed_by,
             "approved_by": r.approved_by, "protocol": r.approval_protocol_id, "effective_date": r.effective_date, "note": r.change_note,
             "missing_local_values": R.missing_params(r)} for r in rows]


class ParamIn(BaseModel):
    values: dict
    note: str = Field(min_length=3)


@router.post("/rules/{rule_id}/parameters", summary="Propose local values (creates/updates DRAFT version)")
def set_params(rule_id: str, body: ParamIn, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    rv = R.propose_parameters(db, rule_id, p, body.values, body.note)
    return {"version": rv.version, "status": rv.status, "missing": R.missing_params(rv)}


@router.post("/rules/{rule_id}/versions/{version}/review", summary="DRAFT → REVIEWED")
def rev(rule_id: str, version: int, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    return {"status": R.review(db, rule_id, p, version).status}


class ApproveIn(BaseModel):
    protocol_id: str = Field(min_length=3)
    effective_date: datetime


@router.post("/rules/{rule_id}/versions/{version}/approve", summary="REVIEWED → APPROVED (governance lead; local values required)")
def appr(rule_id: str, version: int, body: ApproveIn, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    return {"status": R.approve(db, rule_id, p, version, body.protocol_id, body.effective_date).status}


@router.post("/rules/{rule_id}/versions/{version}/activate", summary="APPROVED → ACTIVE")
def act(rule_id: str, version: int, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    return {"status": R.activate(db, rule_id, p, version).status}


@router.post("/rules/{rule_id}/versions/{version}/retire", summary="→ RETIRED")
def ret(rule_id: str, version: int, db: Session = Depends(get_db), p: Principal = Depends(sec.current_principal)):
    return {"status": R.retire(db, rule_id, p, version).status}


@router.get("/rules/{rule_id}/evaluations", summary="Evaluation log")
def evals(rule_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles("governance_lead"))):
    rows = db.execute(select(m.RuleEvaluation).where(m.RuleEvaluation.rule_id == rule_id).order_by(m.RuleEvaluation.created_at.desc()).limit(200)).scalars().all()
    return [{"episode_id": e.episode_id, "version": e.rule_version, "state": e.state, "inputs": e.inputs, "detail": e.detail, "at": e.created_at} for e in rows]


# ---------------- governance dashboard
@router.get("/governance/metrics", summary="Service safety metrics (aggregate)")
def metrics(db: Session = Depends(get_db), p: Principal = Depends(require_roles("governance_lead", "administrator"))):
    now = datetime.now(timezone.utc)
    by_state = dict(db.execute(select(m.Alert.state, func.count()).group_by(m.Alert.state)).all())
    by_tier = dict(db.execute(select(m.Alert.tier, func.count()).where(m.Alert.state != "closed").group_by(m.Alert.tier)).all())
    overdue = db.query(m.Alert).filter(m.Alert.state == "delivered", m.Alert.due_at < now).count()
    escalated = db.query(m.Alert).filter(m.Alert.escalation_level > 0).count()
    closed = db.execute(select(m.Alert).where(m.Alert.state == "closed")).scalars().all()
    ttc = sorted([(a.acknowledged_at - a.created_at).total_seconds() / 60 for a in closed if a.acknowledged_at])
    rule_status = dict(db.execute(select(m.RuleVersion.status, func.count()).group_by(m.RuleVersion.status)).all())
    return {"alerts_by_state": by_state, "open_by_tier": by_tier, "unacknowledged_overdue": overdue, "ever_escalated": escalated,
            "median_minutes_to_acknowledge": ttc[len(ttc) // 2] if ttc else None,
            "false_positive_closures": sum(1 for a in closed if a.closure_state == "false_positive_with_reason"),
            "discharge_overrides": db.query(m.DischargeOverride).count(), "rule_versions_by_status": rule_status,
            "patients": db.query(m.Person).count(), "episodes": db.query(m.Episode).count()}


@router.get("/governance/audit/verify", summary="Verify the audit hash chain")
def audit_verify(db: Session = Depends(get_db), p: Principal = Depends(require_roles("governance_lead", "it_security", "dpo"))):
    return verify_chain(db)


@router.get("/governance/audit", summary="Audit trail (governance / security / DPO)")
def audit_list(person_id: str | None = None, limit: int = 200, db: Session = Depends(get_db), p: Principal = Depends(require_roles("governance_lead", "it_security", "dpo"))):
    q = select(m.AuditEvent)
    if person_id:
        q = q.where(m.AuditEvent.person_id == person_id)
    rows = db.execute(q.order_by(m.AuditEvent.seq.desc()).limit(min(limit, 1000))).scalars().all()
    audit(db, p, "view", "audit", person_id, person_id, {})
    db.commit()
    return [{"seq": r.seq, "ts": r.ts, "actor_role": r.actor_role, "actor": r.actor_id, "action": r.action, "object": r.object_type, "object_id": r.object_id,
             "person_id": r.person_id, "detail": r.detail} for r in rows]


@router.get("/registers/{name}", summary="Read-only Blueprint registers (traceability)")
def registers(name: str, p: Principal = Depends(sec.current_principal)):
    key = name.upper()
    if key not in REG or key in ("AUD",):
        raise HTTPException(404, f"Available: {sorted(k for k in REG if k != 'AUD')}")
    return REG[key]


# ---------------- admin
class StaffIn(BaseModel):
    username: str = Field(min_length=3)
    display_name: str
    role: str
    password: str = Field(min_length=12)


@router.post("/admin/staff", summary="Create staff account (returns MFA enrolment secret once)")
def create_staff(body: StaffIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("administrator"))):
    if body.role not in sec.STAFF_ROLES:
        raise HTTPException(422, "Unknown role")
    secret = sec.new_totp_secret()
    u = m.User(username=body.username, display_name=body.display_name, role=body.role, password_hash=sec.hash_password(body.password), totp_secret=secret)
    if db.execute(select(m.User.id).where(m.User.username == body.username)).first():
        raise HTTPException(409, "Username already exists")
    db.add(u)
    db.flush()
    audit(db, p, "create", "user", u.id, None, {"role": body.role})
    db.commit()
    return {"id": u.id, "mfa_enrolment_uri": f"otpauth://totp/PRAANA:{body.username}?secret={secret}&issuer=PRAANA"}


@router.get("/admin/staff", summary="Staff list")
def staff(db: Session = Depends(get_db), p: Principal = Depends(require_roles("administrator", "coordinator", "governance_lead"))):
    return [{"id": u.id, "username": u.username, "name": u.display_name, "role": u.role, "active": u.active}
            for u in db.execute(select(m.User).where(m.User.role.in_(sec.STAFF_ROLES))).scalars()]


@router.get("/admin/notifications", summary="Notification outbox (delivery status)")
def outbox(db: Session = Depends(get_db), p: Principal = Depends(require_roles("administrator", "it_security"))):
    rows = db.execute(select(m.Notification).order_by(m.Notification.created_at.desc()).limit(200)).scalars().all()
    return [{"channel": n.channel, "template": n.template, "to_role": n.to_role, "status": n.status, "at": n.created_at,
             "body": n.body if n.template != "otp" else "[OTP redacted]"} for n in rows]


# ---------------- non-smartphone channel webhook (IVR keypad / SMS replies)
class IvrIn(BaseModel):
    phone: str
    episode_id: str
    digits: dict  # question id -> keypad digit, per IVR script
    call_id: str


IVR_MAP = {"redflag": {"1": "no", "2": "yes"}, "overall": {"1": "better", "2": "same", "3": "worse"}, "pain_trend": {"1": "better", "2": "same", "3": "worse"},
           "eating": {"1": "usual", "2": "three_quarters", "3": "about_half", "4": "about_quarter", "5": "almost_nothing"}, "fluids": {"1": "yes", "2": "some", "3": "no"},
           "leg": {"1": "no", "2": "yes"}, "urine": {"1": "normally", "2": "difficulty", "3": "not_at_all"}}


@router.post("/channels/ivr/checkin", summary="IVR/SMS provider webhook – keypad answers → same check-in pipeline (requires shared secret)")
def ivr(body: IvrIn, x_praana_channel_secret: str = Header(default=""), db: Session = Depends(get_db)):
    if not hmac.compare_digest(x_praana_channel_secret.encode(), get_settings().ivr_channel_secret.encode()):
        raise HTTPException(401, "Invalid channel secret")
    ep = db.get(m.Episode, body.episode_id)
    if not ep or ep.person.phone != body.phone:
        raise HTTPException(404, "Episode/phone mismatch")
    if not has_consent(db, ep.person_id):
        raise HTTPException(409, "Remote monitoring consent not active")
    answers = {}
    for q, d in body.digits.items():
        if q == "pain":
            answers["pain"] = int(d)
        elif q in IVR_MAP and str(d) in IVR_MAP[q]:
            answers[q] = IVR_MAP[q][str(d)]
        if q == "call_me" and str(d) == "9":
            db.add(m.Question(episode_id=ep.id, text="Patient pressed 9 on IVR: please call me", urgent=True, asked_by="patient", assigned_role="nurse"))
    user = db.get(m.User, ep.person.user_id) if ep.person.user_id else None
    ck = C.submit_checkin(db, ep, answers, user, "patient", "ivr", idem=f"ivr-{body.call_id}")
    db.commit()
    res = R.evaluate_episode(db, ep)
    if answers.get("redflag") == "yes":
        C.link_emergency_alert(db, ck, res)
    return {"checkin_id": ck.id, "say": "Thank you. If you have an emergency, hang up and dial 112." if answers.get("redflag") != "yes"
            else "This may be serious. Hang up and dial 112 now, or go to the nearest emergency department.", **res}
