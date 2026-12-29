from datetime import datetime, timedelta, timezone

import pyotp
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as m
from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core import security as sec
from app.services import notify

router = APIRouter(prefix="/auth", tags=["Authentication"])
PHONE = r"^\+?[0-9]{10,15}$"


class OtpRequest(BaseModel):
    phone: str = Field(pattern=PHONE)


class OtpVerify(BaseModel):
    phone: str = Field(pattern=PHONE)
    code: str = Field(pattern=r"^[0-9]{6}$")
    as_caregiver_for: str | None = None  # caregiver link id when signing in as a caregiver


DEMO_CAREGIVER_PREFIX = "99900001"  # 9990000100–9990000199: reserved for synthetic caregivers in demonstrations


def _is_demo_phone(db: Session, phone: str) -> bool:
    """True only for synthetic accounts, or a reserved demo-caregiver number invited by a synthetic patient."""
    users = db.execute(select(m.User.is_synthetic).where(m.User.phone == phone)).scalars().all()
    people = db.execute(select(m.Person.is_synthetic).where(m.Person.phone == phone)).scalars().all()
    if not all(users) or not all(people):
        return False
    if users:
        return True
    if len(phone) != 10 or not phone.startswith(DEMO_CAREGIVER_PREFIX):
        return False
    return db.execute(select(m.CaregiverLink.id).join(m.Person, m.Person.id == m.CaregiverLink.person_id).where(
        m.CaregiverLink.phone == phone, m.CaregiverLink.status != "revoked", m.Person.is_synthetic.is_(True))).first() is not None


@router.post("/otp/request", summary="Request a one-time passcode (patient or caregiver)")
def otp_request(body: OtpRequest, db: Session = Depends(get_db)):
    s = get_settings()
    recent = db.execute(select(func.count()).select_from(m.OtpChallenge).where(
        m.OtpChallenge.phone == body.phone, m.OtpChallenge.expires_at > datetime.now(timezone.utc))).scalar_one()
    if recent >= s.otp_max_requests:
        raise HTTPException(429, "Too many codes requested for this number. Please wait a few minutes and try again.")
    code = sec.new_otp()
    db.add(m.OtpChallenge(phone=body.phone, code_hash=sec.hash_otp(code, body.phone), expires_at=datetime.now(timezone.utc) + timedelta(seconds=s.otp_ttl_seconds)))
    notify.queue(db, channel="sms", template="otp", body=f"Your PRAANA code is {code}. It expires in 5 minutes.", to_phone=body.phone)
    db.commit()
    out = {"sent": True, "expires_in": s.otp_ttl_seconds}
    if s.is_dev:
        out["dev_code"] = code  # DEVELOPMENT ONLY – never returned in production
    elif s.demo_mode and _is_demo_phone(db, body.phone):
        out["dev_code"] = code  # DEMO DEPLOYMENT – synthetic accounts only; real phone numbers never get a code here
    elif s.sms_provider == "console":
        out["delivery"] = "not_configured"  # be honest: no SMS vendor is connected, so nothing was delivered
    return out


@router.post("/otp/verify", summary="Verify passcode and start a session")
def otp_verify(body: OtpVerify, db: Session = Depends(get_db)):
    s = get_settings()
    ch = db.execute(select(m.OtpChallenge).where(m.OtpChallenge.phone == body.phone, m.OtpChallenge.used.is_(False))
                    .order_by(m.OtpChallenge.expires_at.desc())).scalars().first()
    if not ch or ch.expires_at < datetime.now(timezone.utc) or ch.attempts >= s.otp_max_attempts:
        raise HTTPException(401, "Code expired – request a new one")
    ch.attempts += 1
    if sec.hash_otp(body.code, body.phone) != ch.code_hash:
        db.commit()
        raise HTTPException(401, "Incorrect code")
    ch.used = True
    if body.as_caregiver_for:
        link = db.get(m.CaregiverLink, body.as_caregiver_for)
        if not link or link.phone != body.phone or link.status == "revoked":
            raise HTTPException(403, "No active caregiver invitation for this phone")
        user = db.get(m.User, link.caregiver_user_id) if link.caregiver_user_id else None
        if not user:
            user = m.User(role="caregiver", display_name=link.name, phone=None)
            db.add(user)
            db.flush()
            link.caregiver_user_id = user.id
        link.status = "active"
        audit(db, user, "login", "caregiver_link", link.id, link.person_id, {})
        db.commit()
        return {"token": sec.issue_token(user, {"link": link.id, "tv": link.token_version}), "role": "caregiver"}
    user = db.execute(select(m.User).where(m.User.phone == body.phone, m.User.role == "patient")).scalar_one_or_none()
    if not user:
        user = m.User(role="patient", display_name="", phone=body.phone)
        db.add(user)
        db.flush()
    person = db.execute(select(m.Person).where(m.Person.user_id == user.id)).scalar_one_or_none()
    if not person:  # link a navigator-registered record with the same phone
        person = db.execute(select(m.Person).where(m.Person.phone == body.phone, m.Person.user_id.is_(None))).scalars().first()
        if person:
            person.user_id = user.id
            user.display_name = person.full_name
    if person:
        person.phone_verified = True
    audit(db, user, "login", "user", user.id, person.id if person else None, {})
    db.commit()
    return {"token": sec.issue_token(user), "role": "patient", "registered": person is not None}


class StaffLogin(BaseModel):
    username: str = Field(max_length=60)
    password: str
    totp: str = Field(pattern=r"^[0-9]{6}$")


@router.post("/staff/login", summary="Staff login with password and MFA (TOTP)")
def staff_login(body: StaffLogin, db: Session = Depends(get_db)):
    u = db.execute(select(m.User).where(m.User.username == body.username)).scalar_one_or_none()
    names = [body.username] + ([u.id] if u else [])
    failures = db.execute(select(func.count()).select_from(m.AuditEvent).where(
        m.AuditEvent.action == "login_failed", m.AuditEvent.object_id.in_(names),
        m.AuditEvent.ts > datetime.now(timezone.utc) - timedelta(minutes=15))).scalar_one()
    if failures >= get_settings().staff_login_max_failures:
        raise HTTPException(429, "Too many failed sign-ins for this account. Please wait 15 minutes.")
    if not u or u.role not in sec.STAFF_ROLES or not u.active or not sec.verify_password(body.password, u.password_hash or ""):
        audit(db, None, "login_failed", "user", body.username, None, {})
        db.commit()
        raise HTTPException(401, "Invalid credentials")
    if not sec.verify_totp(u.totp_secret, body.totp):
        audit(db, u, "login_failed", "user", u.id, None, {"reason": "mfa"})
        db.commit()
        raise HTTPException(401, "Invalid MFA code")
    audit(db, u, "login", "user", u.id, None, {})
    db.commit()
    return {"token": sec.issue_token(u), "role": u.role, "name": u.display_name, "session_minutes": get_settings().staff_token_minutes}


@router.get("/dev/totp/{username}", summary="DEVELOPMENT ONLY: current TOTP for a synthetic staff account")
def dev_totp(username: str, db: Session = Depends(get_db)):
    if not get_settings().demo_helpers:
        raise HTTPException(404)
    u = db.execute(select(m.User).where(m.User.username == username, m.User.is_synthetic.is_(True))).scalar_one_or_none()
    if not u:
        raise HTTPException(404)
    return {"totp": pyotp.TOTP(u.totp_secret).now(), "warning": "Development helper for synthetic accounts only"}
