"""Notification outbox with pluggable SMS/IVR/push providers (MOD-020).

The 'console' provider records messages in the outbox and logs them; real providers (DLT-registered SMS,
IVR vendor, FCM push) implement `send(notification)` and are selected by PRAANA_SMS_PROVIDER / PRAANA_IVR_PROVIDER.
Wording is neutral so a shared phone does not disclose diagnosis (GAP-030).
"""
import logging

from sqlalchemy.orm import Session

from app import models as m
from app.core.config import get_settings

log = logging.getLogger("praana.notify")


class ConsoleProvider:
    name = "console"

    def send(self, n: m.Notification) -> str:
        log.info("[%s → %s%s] %s", n.channel, n.to_phone or n.to_role or n.to_user_id, "", "[OTP redacted]" if n.template == "otp" else n.body)
        return "sent"


PROVIDERS = {"console": ConsoleProvider()}


def queue(db: Session, *, channel: str, template: str, body: str, to_user_id=None, to_phone=None, to_role=None, alert_id=None) -> m.Notification:
    n = m.Notification(channel=channel, template=template, body=body, to_user_id=to_user_id, to_phone=to_phone, to_role=to_role, related_alert_id=alert_id)
    db.add(n)
    s = get_settings()
    provider = PROVIDERS.get(s.sms_provider if channel in ("sms",) else s.ivr_provider if channel == "ivr" else "console", PROVIDERS["console"])
    try:
        n.status = provider.send(n)
    except Exception as e:  # delivery failure is recorded, never silent
        n.status = "failed"
        log.error("notification failed: %s", type(e).__name__)
    if template == "otp":
        n.body = "[OTP redacted]"  # delivered above; the outbox table must not hold usable codes
    return n
