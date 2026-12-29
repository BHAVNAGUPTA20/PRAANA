"""Registration (MOD-001), preferences (MOD-002), caregivers (MOD-003), consent & rights (MOD-022)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as m
from app.core.access import SCOPES, check_person, person_for_user
from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import Principal, current_principal, require_roles

router = APIRouter(tags=["People, consent and privacy"])


def _registered(db: Session, p: Principal) -> m.Person:
    person = person_for_user(db, p)
    if not person:
        raise HTTPException(409, "Registration not found – please visit the clinic navigator")
    return person


PURPOSES = {
    "care_monitoring": "Care coordination and remote monitoring by your hospital team",
    "notifications_sms": "Reminders and messages by SMS / voice call",
    "research": "Use of your information in approved research (optional)",
    "quality_analytics": "De-identified quality improvement analysis",
    "aikosh_contribution": "Sharing an anonymised (no names) dataset with IndiaAI/NCG on AIKosh (optional)",
}


class PersonIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    mrn: str | None = None
    dob: date
    sex: str | None = Field(default=None, pattern="^(female|male|other|not_stated)$")
    phone: str = Field(pattern=r"^\+?[0-9]{10,15}$")
    language: str = Field(default="en", pattern="^(en|hi)$")


@router.post("/persons", summary="Register a patient (navigator) – MRN/DOB match check (RUL-060)")
def register(body: PersonIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("coordinator"))):
    age = (date.today() - body.dob).days // 365
    if age < 18:
        raise HTTPException(422, "Adults (18+) only in the MVP – paediatric pathway and verifiable parental consent not built (DPDP-020)")
    if body.mrn:
        clash = db.execute(select(m.Person).where(m.Person.mrn == body.mrn)).scalars().first()
        if clash and (clash.dob != body.dob or clash.full_name.strip().lower() != body.full_name.strip().lower()):
            audit(db, p, "identity_mismatch", "person", clash.id, clash.id, {"mrn": body.mrn})
            db.commit()
            raise HTTPException(409, "MRN exists with different name/DOB – identity reconciliation required (RUL-060); no automatic merge")
        if clash:
            return {"id": clash.id, "existing": True}
    person = m.Person(full_name=body.full_name, mrn=body.mrn, dob=body.dob, sex=body.sex, phone=body.phone, language=body.language,
                      is_synthetic=get_settings().is_dev or p.user.is_synthetic)  # a demo navigator can only create demo patients
    db.add(person)
    db.flush()
    audit(db, p, "create", "person", person.id, person.id, {})
    db.commit()
    return {"id": person.id, "existing": False}


@router.get("/me", summary="Current user's profile and episodes")
def me(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if p.is_staff:
        return {"role": p.role, "name": p.user.display_name, "id": p.id}
    person = person_for_user(db, p)
    if not person:
        return {"role": p.role, "registered": False}
    eps = db.execute(select(m.Episode).where(m.Episode.person_id == person.id).order_by(m.Episode.created_at.desc())).scalars().all()
    out = {"role": p.role, "registered": True, "person": {"id": person.id, "name": person.full_name, "language": person.language,
           "channels": person.channels, "device_access": person.device_access, "reading_support": person.reading_support},
           "episodes": [{"id": e.id, "status": e.status, "surgery_date": e.surgery_date, "diagnosis": e.diagnosis if p.role == "patient" else None} for e in eps]}
    if p.role == "caregiver":
        link = db.get(m.CaregiverLink, p.claims.get("link"))
        out["scopes"] = link.scopes
        out["person"] = {"id": person.id, "name": person.full_name.split(" ")[0], "language": person.language}
    return out


class Prefs(BaseModel):
    language: str | None = Field(default=None, pattern="^(en|hi)$")
    channels: list[str] | None = None
    device_access: str | None = Field(default=None, pattern="^(own_smartphone|shared_smartphone|basic_phone|no_phone)$")
    reading_support: str | None = Field(default=None, pattern="^(none|prefers_audio|needs_reader)$")


@router.patch("/me/preferences", summary="Update language and channel preferences (RUL-062)")
def prefs(body: Prefs, db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(person, k, v)
    if body.device_access in ("basic_phone", "no_phone") and "ivr" not in (person.channels or []):
        person.channels = list(set((person.channels or []) + ["ivr", "phone_call"]))
    audit(db, p, "update", "person", person.id, person.id, {"preferences": body.model_dump(exclude_none=True)})
    db.commit()
    return {"ok": True, "channels": person.channels}


@router.get("/notice/{language}", summary="Current privacy notice (layered)")
def notice(language: str, db: Session = Depends(get_db)):
    n = db.execute(select(m.Notice).where(m.Notice.language == language).order_by(m.Notice.version.desc())).scalars().first() or \
        db.execute(select(m.Notice).where(m.Notice.language == "en").order_by(m.Notice.version.desc())).scalars().first()
    if not n:
        raise HTTPException(503, "The privacy notice has not been loaded on this server yet, so sign-in cannot continue. Please tell the PRAANA team.")
    return {"version": n.version, "language": n.language, "summary": n.summary, "detail": n.detail, "validation_status": n.validation_status,
            "purposes": PURPOSES, "requested_language": language, "fallback": n.language != language}


class ConsentIn(BaseModel):
    person_id: str | None = None
    decisions: dict[str, bool]  # purpose -> given?
    notice_version: str
    language: str = "en"
    given_by: str = Field(default="self", pattern="^(self|assisted|guardian)$")
    witness: str | None = None


@router.post("/consents", summary="Record purpose-specific consent decisions (no bundling; DPDP-004)")
def give_consent(body: ConsentIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if p.role == "patient":
        person = _registered(db, p)
    elif p.role == "coordinator" and body.person_id:
        person = check_person(db, p, body.person_id)
        if body.given_by == "self":
            raise HTTPException(422, "Navigator-recorded consent must be 'assisted' or 'guardian'")
        if not body.witness:
            raise HTTPException(422, "Witness required for assisted consent")
    else:
        raise HTTPException(403, "Not permitted")
    if not person:
        raise HTTPException(409, "Registration not found – please visit the clinic navigator")
    if not db.execute(select(m.Notice).where(m.Notice.version == body.notice_version)).first():
        raise HTTPException(422, "Unknown notice version")
    unknown = set(body.decisions) - set(PURPOSES)
    if unknown:
        raise HTTPException(422, f"Unknown purposes: {unknown}")
    for purpose, given in body.decisions.items():
        db.add(m.Consent(person_id=person.id, purpose=purpose, status="given" if given else "declined", notice_version=body.notice_version,
                         language=body.language, given_by=body.given_by, witness=body.witness, recorded_by=p.id))
    audit(db, p, "consent", "person", person.id, person.id, {"decisions": body.decisions, "notice": body.notice_version, "given_by": body.given_by})
    db.commit()
    return current_consents(db, person.id)


def current_consents(db, person_id):
    rows = db.execute(select(m.Consent).where(m.Consent.person_id == person_id).order_by(m.Consent.created_at)).scalars().all()
    cur = {}
    for c in rows:
        cur[c.purpose] = {"status": c.status, "at": c.created_at, "notice_version": c.notice_version, "given_by": c.given_by}
    return {"person_id": person_id, "consents": cur}


def has_consent(db, person_id, purpose="care_monitoring") -> bool:
    c = current_consents(db, person_id)["consents"].get(purpose)
    return bool(c and c["status"] == "given")


@router.get("/consents", summary="My current consents")
def my_consents(db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    return current_consents(db, _registered(db, p).id)


@router.post("/consents/{purpose}/withdraw", summary="Withdraw consent as easily as it was given (DPDP-005)")
def withdraw(purpose: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    if purpose not in PURPOSES:
        raise HTTPException(404)
    db.add(m.Consent(person_id=person.id, purpose=purpose, status="withdrawn", notice_version="-", language=person.language, recorded_by=p.id))
    msg = None
    if purpose == "care_monitoring":
        eps = db.execute(select(m.Episode).where(m.Episode.person_id == person.id)).scalars().all()
        for e in eps:
            for ck in db.execute(select(m.CheckIn).where(m.CheckIn.episode_id == e.id, m.CheckIn.status == "scheduled")).scalars():
                ck.status = "cancelled_withdrawn"
            db.add(m.Task(episode_id=e.id, source="DPDP-005", title="Patient withdrew remote-monitoring consent – continue usual care; open alerts still handled by staff", owner_role="coordinator"))
        msg = "Remote check-ins have stopped. Your hospital care continues as usual, and the team has been told."
    audit(db, p, "consent", "person", person.id, person.id, {"withdrawn": purpose})
    db.commit()
    return {"withdrawn": purpose, "message": msg}


class CaregiverIn(BaseModel):
    name: str
    relationship: str
    phone: str = Field(pattern=r"^\+?[0-9]{10,15}$")
    scopes: list[str]


@router.post("/caregivers", summary="Invite a caregiver with explicit scopes (results off by default)")
def invite(body: CaregiverIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    bad = set(body.scopes) - set(SCOPES)
    if bad:
        raise HTTPException(422, f"Unknown scopes {bad}")
    person = _registered(db, p)
    link = m.CaregiverLink(person_id=person.id, name=body.name, relationship_=body.relationship, phone=body.phone, scopes=body.scopes)
    db.add(link)
    db.flush()
    db.add(m.Consent(person_id=person.id, purpose=f"caregiver:{link.id}", status="given", notice_version="caregiver-scopes", language=person.language,
                     recorded_by=p.id))
    audit(db, p, "share", "caregiver_link", link.id, person.id, {"scopes": body.scopes})
    db.commit()
    return {"id": link.id, "status": link.status, "scopes": link.scopes, "invite_note": "Caregiver signs in with their own phone OTP using this invitation"}


@router.get("/caregivers", summary="Who can help me")
def list_caregivers(db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    rows = db.execute(select(m.CaregiverLink).where(m.CaregiverLink.person_id == person.id)).scalars().all()
    return [{"id": c.id, "name": c.name, "relationship": c.relationship_, "phone": c.phone, "scopes": c.scopes, "status": c.status} for c in rows]


class ScopeIn(BaseModel):
    scopes: list[str]


@router.patch("/caregivers/{link_id}", summary="Change caregiver scopes")
def change_scopes(link_id: str, body: ScopeIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    link = db.get(m.CaregiverLink, link_id)
    if not link or link.person_id != person.id:
        raise HTTPException(404)
    if set(body.scopes) - set(SCOPES):
        raise HTTPException(422, "Unknown scope")
    link.scopes = body.scopes
    link.token_version += 1  # existing sessions must re-authenticate with new scopes
    audit(db, p, "share", "caregiver_link", link.id, person.id, {"scopes": body.scopes})
    db.commit()
    return {"id": link.id, "scopes": link.scopes}


@router.post("/caregivers/{link_id}/revoke", summary="Revoke caregiver access – sessions end immediately (TST-081)")
def revoke(link_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    link = db.get(m.CaregiverLink, link_id)
    if not link or link.person_id != person.id:
        raise HTTPException(404)
    link.status, link.revoked_at = "revoked", m.now()
    link.token_version += 1
    db.add(m.Consent(person_id=person.id, purpose=f"caregiver:{link.id}", status="withdrawn", notice_version="-", language=person.language, recorded_by=p.id))
    audit(db, p, "share", "caregiver_link", link.id, person.id, {"revoked": True})
    db.commit()
    return {"id": link.id, "status": "revoked", "message": f"{link.name} can no longer see your information."}


class RightsIn(BaseModel):
    type: str = Field(pattern="^(access|correction|erasure|grievance|nomination)$")
    detail: str = Field(min_length=3, max_length=4000)


@router.post("/rights-requests", summary="Access / correction / erasure / grievance / nomination (DPDP-014–017)")
def rights(body: RightsIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    r = m.RightsRequest(person_id=person.id, type=body.type, detail=body.detail)
    db.add(r)
    db.flush()
    audit(db, p, "create", "rights_request", r.id, person.id, {"type": body.type})
    db.commit()
    note = None
    if body.type == "erasure":
        note = "Clinical records the hospital must keep by law cannot be erased; app-only data (reminders, drafts) can. The data-protection officer will explain the decision."
    return {"id": r.id, "status": r.status, "note": note}


@router.get("/rights-requests", summary="My requests / DPO queue")
def rights_list(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if p.role == "patient":
        person = _registered(db, p)
        q = select(m.RightsRequest).where(m.RightsRequest.person_id == person.id)
    elif p.role in ("dpo", "governance_lead"):
        q = select(m.RightsRequest)
    else:
        raise HTTPException(403)
    return [{"id": r.id, "type": r.type, "status": r.status, "detail": r.detail, "decision": r.decision, "created_at": r.created_at}
            for r in db.execute(q.order_by(m.RightsRequest.created_at.desc())).scalars()]


@router.get("/me/data-summary", summary="Access right: summary of my data and who has seen it (DPDP-015)")
def data_summary(db: Session = Depends(get_db), p: Principal = Depends(require_roles("patient"))):
    person = _registered(db, p)
    eps = [e.id for e in db.execute(select(m.Episode).where(m.Episode.person_id == person.id)).scalars()]
    n_obs = db.query(m.Observation).filter(m.Observation.episode_id.in_(eps)).count() if eps else 0
    views = db.execute(select(m.AuditEvent).where(m.AuditEvent.person_id == person.id, m.AuditEvent.action == "view")
                       .order_by(m.AuditEvent.seq.desc()).limit(50)).scalars().all()
    audit(db, p, "view", "data_summary", person.id, person.id, {})
    db.commit()
    return {"person": {"name": person.full_name, "phone": person.phone, "language": person.language}, "episodes": len(eps), "observations": n_obs,
            "consents": current_consents(db, person.id)["consents"],
            "recent_access": [{"when": v.ts, "role": v.actor_role, "what": v.object_type} for v in views]}


@router.get("/public/emergency", summary="Emergency card – no login (cached offline by the app)")
def emergency():
    s = get_settings()
    return {"emergency_number": s.emergency_number, "hospital_emergency_phone": s.hospital_emergency_phone, "service_hours": s.service_hours_text,
            "emergency_signs": ["Severe or sudden breathlessness", "Chest pain", "Fainting or collapse", "Heavy bleeding", "New confusion or very drowsy",
                                "Stoma turning dark purple or black"],
            "urgent_signs": ["Cannot keep fluids down / repeated vomiting", "Swelling of the tummy with pain", "Not passing urine", "New blood in urine or fluid leak",
                             "Wound with pus or opening", "Fever with feeling worse", "One leg swollen or painful", "High stoma output with dizziness"],
            "instruction": "If you have an emergency sign, call 112 or go to the nearest emergency department now. Do not wait for a reply from the app.",
            "content_status": "DRAFT – pending clinical governance approval (EDU-015)"}
