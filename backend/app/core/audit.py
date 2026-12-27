"""Append-only, hash-chained audit log (Blueprint §X.5; DPDP-009/010)."""
import hashlib
import json

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import models as m


def _digest(prev: str, ev: dict) -> str:
    return hashlib.sha256((prev + json.dumps(ev, sort_keys=True, default=str)).encode()).hexdigest()


def audit(db: Session, actor, action: str, object_type: str, object_id: str | None = None,
          person_id: str | None = None, detail: dict | None = None):
    # serialise writers so the chain is linear
    db.execute(text("SELECT pg_advisory_xact_lock(424242)"))
    last = db.execute(select(m.AuditEvent.hash).order_by(m.AuditEvent.seq.desc()).limit(1)).scalar()
    prev = last or "0" * 64
    ev = m.AuditEvent(actor_id=getattr(actor, "id", actor), actor_role=getattr(actor, "role", None), action=action,
                      object_type=object_type, object_id=object_id, person_id=person_id, detail=detail or {}, prev_hash=prev)
    ev.ts = m.now()
    ev.hash = _digest(prev, {"ts": ev.ts.isoformat(), "actor": ev.actor_id, "action": action, "type": object_type,
                             "id": object_id, "person": person_id, "detail": ev.detail})
    db.add(ev)
    return ev


def verify_chain(db: Session) -> dict:
    prev = "0" * 64
    n = 0
    for ev in db.execute(select(m.AuditEvent).order_by(m.AuditEvent.seq)).scalars():
        expect = _digest(prev, {"ts": ev.ts.isoformat(), "actor": ev.actor_id, "action": ev.action, "type": ev.object_type,
                                "id": ev.object_id, "person": ev.person_id, "detail": ev.detail})
        if ev.prev_hash != prev or ev.hash != expect:
            return {"valid": False, "broken_at_seq": ev.seq, "checked": n}
        prev = ev.hash
        n += 1
    return {"valid": True, "checked": n}
