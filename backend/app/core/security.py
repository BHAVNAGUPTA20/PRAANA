"""Authentication: patient/caregiver phone OTP; staff password + TOTP MFA; JWT sessions."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import pyotp
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app import models as m

STAFF_ROLES = {"nurse", "resident", "surgeon", "anaesthesiologist", "dietitian", "physiotherapist", "pharmacist",
               "coordinator", "administrator", "governance_lead", "it_security", "dpo"}
CLINICAL_ROLES = {"nurse", "resident", "surgeon", "anaesthesiologist", "dietitian", "physiotherapist", "pharmacist", "coordinator"}
CLOSE_ALERT_ROLES = {"nurse", "resident", "surgeon", "anaesthesiologist", "dietitian", "physiotherapist", "pharmacist"}


def hash_password(p: str) -> str:
    return bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()


def verify_password(p: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(p.encode(), h.encode())
    except ValueError:
        return False


def hash_otp(code: str, phone: str) -> str:
    return hmac.new(get_settings().jwt_secret.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def new_otp() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def new_totp_secret() -> str:
    return pyotp.random_base32()


def verify_totp(secret: str, code: str) -> bool:
    return bool(secret) and pyotp.TOTP(secret).verify(code, valid_window=1)


def issue_token(user: m.User, extra: dict | None = None) -> str:
    s = get_settings()
    minutes = s.staff_token_minutes if user.role in STAFF_ROLES else s.patient_token_minutes
    payload = {"sub": user.id, "role": user.role, "exp": datetime.now(timezone.utc) + timedelta(minutes=minutes)}
    payload.update(extra or {})
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


bearer = HTTPBearer(auto_error=False)


class Principal:
    def __init__(self, user: m.User, claims: dict):
        self.user = user
        self.id = user.id
        self.role = user.role
        self.claims = claims

    @property
    def is_staff(self):
        return self.role in STAFF_ROLES


def current_principal(cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> Principal:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    s = get_settings()
    try:
        claims = jwt.decode(cred.credentials, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except JWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired session")
    user = db.get(m.User, claims.get("sub"))
    if not user or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account inactive")
    if user.role == "caregiver":
        link = db.get(m.CaregiverLink, claims.get("link"))
        if not link or link.status != "active" or link.token_version != claims.get("tv"):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Caregiver access has ended")
    return Principal(user, claims)


def require_roles(*roles):
    def dep(p: Principal = Depends(current_principal)):
        if p.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not permitted for this role")
        return p
    return dep
