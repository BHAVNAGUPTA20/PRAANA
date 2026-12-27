"""Rule governance lifecycle and evaluation (MOD-015, Part VII).

Lifecycle: DRAFT → REVIEWED → APPROVED → ACTIVE → RETIRED.
- Review and approval must be by different people (separation of duties).
- Approval requires every LOCAL-PROTOCOL-REQUIRED parameter, the protocol document ID and an effective date.
- Activation requires APPROVED status and an effective date that has arrived.
- Changing any parameter creates a new DRAFT version; the active version keeps running until the new one is activated.
"""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app import models as m
from app.core.audit import audit
from app.rules.catalogue import build_definitions
from app.rules.evaluators import EVALUATORS
from app.rules.facts import Facts, Incomplete
from app.services import alerts as alert_svc

GOVERNANCE_ROLES = {"governance_lead"}
REVIEW_ROLES = {"governance_lead", "surgeon", "anaesthesiologist"}


def seed_rules(db: Session) -> int:
    n = 0
    for d in build_definitions():
        exists = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == d["rule_id"])).first()
        if exists:
            continue
        params = d.pop("parameters")
        db.add(m.RuleVersion(rule_id=d["rule_id"], version=1, status="DRAFT", definition=d, parameters=params,
                             change_note="Seeded from Blueprint v4.0 registers"))
        n += 1
    db.commit()
    return n


def latest(db, rule_id) -> m.RuleVersion:
    return db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id).order_by(m.RuleVersion.version.desc())).scalars().first()


def active(db, rule_id) -> m.RuleVersion | None:
    return db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id, m.RuleVersion.status == "ACTIVE")).scalars().first()


def missing_params(rv: m.RuleVersion) -> list[str]:
    return [k for k, v in (rv.parameters or {}).items() if v.get("local") and v.get("value") in (None, "")]


def propose_parameters(db, rule_id, principal, values: dict, note: str) -> m.RuleVersion:
    if principal.role not in GOVERNANCE_ROLES | REVIEW_ROLES:
        raise HTTPException(403, "Not permitted")
    cur = latest(db, rule_id)
    params = {k: dict(v) for k, v in cur.parameters.items()}
    for k, val in values.items():
        if k not in params:
            raise HTTPException(422, f"Unknown parameter {k}")
        if not params[k].get("local"):
            raise HTTPException(422, f"{k} is fixed by the cited guideline; change requires a new evidence review")
        params[k]["value"] = val
    if cur.status == "DRAFT":
        cur.parameters = params
        cur.change_note = note
        rv = cur
    else:
        rv = m.RuleVersion(rule_id=rule_id, version=cur.version + 1, status="DRAFT", definition=cur.definition, parameters=params, change_note=note)
        db.add(rv)
    audit(db, principal, "update", "rule_version", f"{rule_id}", None, {"proposed": values, "note": note})
    db.commit()
    return rv


def review(db, rule_id, principal, version: int):
    if principal.role not in REVIEW_ROLES:
        raise HTTPException(403, "Only clinical reviewers can review rules")
    rv = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id, m.RuleVersion.version == version)).scalar_one()
    if rv.status != "DRAFT":
        raise HTTPException(409, f"Rule is {rv.status}, not DRAFT")
    rv.status, rv.reviewed_by = "REVIEWED", principal.id
    audit(db, principal, "update", "rule_version", f"{rule_id}v{version}", None, {"status": "REVIEWED"})
    db.commit()
    return rv


def approve(db, rule_id, principal, version: int, protocol_id: str, effective_date: datetime):
    if principal.role not in GOVERNANCE_ROLES:
        raise HTTPException(403, "Only the clinical governance lead can approve rules")
    rv = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id, m.RuleVersion.version == version)).scalar_one()
    if rv.status != "REVIEWED":
        raise HTTPException(409, "Rule must be REVIEWED before approval")
    if rv.reviewed_by == principal.id:
        raise HTTPException(409, "Reviewer and approver must be different people")
    miss = missing_params(rv)
    if miss:
        raise HTTPException(409, f"LOCAL-PROTOCOL-REQUIRED values missing: {miss}")
    if not protocol_id:
        raise HTTPException(422, "Protocol document ID required")
    rv.status, rv.approved_by, rv.approval_protocol_id, rv.effective_date = "APPROVED", principal.id, protocol_id, effective_date
    audit(db, principal, "update", "rule_version", f"{rule_id}v{version}", None, {"status": "APPROVED", "protocol": protocol_id})
    db.commit()
    return rv


def activate(db, rule_id, principal, version: int, now=None):
    now = now or datetime.now(timezone.utc)
    if principal.role not in GOVERNANCE_ROLES:
        raise HTTPException(403, "Only the clinical governance lead can activate rules")
    rv = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id, m.RuleVersion.version == version)).scalar_one()
    if rv.status != "APPROVED":
        raise HTTPException(409, "Only APPROVED rules can be activated")
    if missing_params(rv):
        raise HTTPException(409, "LOCAL-PROTOCOL-REQUIRED values missing")
    if rv.effective_date and rv.effective_date > now:
        raise HTTPException(409, "Effective date not reached")
    for old in db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id, m.RuleVersion.status == "ACTIVE")).scalars():
        old.status = "RETIRED"
    rv.status = "ACTIVE"
    audit(db, principal, "update", "rule_version", f"{rule_id}v{version}", None, {"status": "ACTIVE"})
    db.commit()
    return rv


def retire(db, rule_id, principal, version: int):
    if principal.role not in GOVERNANCE_ROLES:
        raise HTTPException(403, "Only the clinical governance lead can retire rules")
    rv = db.execute(select(m.RuleVersion).where(m.RuleVersion.rule_id == rule_id, m.RuleVersion.version == version)).scalar_one()
    rv.status = "RETIRED"
    audit(db, principal, "update", "rule_version", f"{rule_id}v{version}", None, {"status": "RETIRED"})
    db.commit()
    return rv


def _pv(rv):
    return {k: v.get("value") for k, v in (rv.parameters or {}).items()}


def evaluate_episode(db: Session, episode: m.Episode, now: datetime | None = None, only: set[str] | None = None) -> dict:
    """Evaluate all ACTIVE executable rules for an episode. Returns created alerts/tasks and patient instructions."""
    now = now or datetime.now(timezone.utc)
    facts = Facts(db, episode, now)
    created, instructions, states = [], [], {}
    actives = db.execute(select(m.RuleVersion).where(m.RuleVersion.status == "ACTIVE")).scalars().all()
    # emergency rules first (precedence, Part VII.1)
    actives.sort(key=lambda r: 0 if r.definition["implementation"].get("tier") == "RED" else 1)
    for rv in actives:
        impl = rv.definition["implementation"]
        ev_name = impl.get("evaluator")
        if not ev_name or (only and rv.rule_id not in only):
            continue
        fn = EVALUATORS[ev_name]
        params = _pv(rv)
        try:
            findings = fn(facts, params)
            state = "fired" if findings else "not_fired"
            detail = None
        except Incomplete as e:
            findings, state, detail = [], "incomplete", f"missing: {e.missing}"
        evaluation = m.RuleEvaluation(episode_id=episode.id, rule_id=rv.rule_id, rule_version=rv.version, state=state,
                                      inputs={"findings": [f["trigger"] for f in findings]}, detail=detail, created_at=now)
        db.add(evaluation)
        db.flush()
        states[rv.rule_id] = state
        card = rv.definition["card"]
        for fd in findings:
            sig = f"{rv.rule_id}|{fd['sig']}"
            if impl.get("alt"):
                dup = db.execute(select(m.Alert).where(m.Alert.episode_id == episode.id, m.Alert.rule_id == rv.rule_id,
                                                       m.Alert.trigger_data["_sig"].astext == sig)).first()
                if dup:
                    continue
                tier = fd.get("tier") or impl.get("tier", "BLUE")
                a = alert_svc.create_alert(db, episode=episode, alt_id=impl["alt"], rule_id=rv.rule_id, rule_version=rv.version,
                                           evaluation_id=evaluation.id, tier=tier, title=fd["title"], trigger={**fd["trigger"], "_sig": sig},
                                           owner_role=fd.get("owner_role") or impl.get("owner_role", "nurse"), backup_role=impl.get("backup_role"),
                                           response_minutes=params.get("response_minutes"),
                                           patient_message=card.get("pmsg") if card.get("pmsg") not in (None, "—") else None,
                                           clinician_message=card.get("cmsg"), now=now)
                created.append({"type": "alert", "id": a.id, "alt": a.alt_id, "tier": tier, "title": a.title})
                if a.patient_message:
                    instructions.append({"rule": rv.rule_id, "tier": tier, "message": a.patient_message, "emergency": tier == "RED"})
            else:
                dup = db.execute(select(m.Task).where(m.Task.episode_id == episode.id, m.Task.source == rv.rule_id, m.Task.detail == sig)).first()
                if dup:
                    continue
                t = m.Task(episode_id=episode.id, source=rv.rule_id, title=fd["title"], detail=sig,
                           owner_role=fd.get("owner_role") or impl.get("owner_role", "nurse"))
                db.add(t)
                db.flush()
                created.append({"type": "task", "id": t.id, "title": t.title})
    db.commit()
    return {"created": created, "patient_instructions": instructions, "states": states}


def rule_summary(db) -> list[dict]:
    out = []
    for rid in sorted({r for (r,) in db.execute(select(m.RuleVersion.rule_id)).all()}):
        rv = latest(db, rid)
        act = active(db, rid)
        out.append({"rule_id": rid, "name": rv.definition["name"], "evidence_class": rv.definition["evidence_class"],
                    "latest_version": rv.version, "latest_status": rv.status, "active_version": act.version if act else None,
                    "implementation": rv.definition["implementation"].get("status"), "missing_local_values": missing_params(rv)})
    return out
