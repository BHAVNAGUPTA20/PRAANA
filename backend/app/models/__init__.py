"""PRAANA relational data model (FHIR-aligned where practical).

Conventions
- Primary keys are UUID strings.
- Clinical values are stored as versioned `Observation` rows keyed by Blueprint parameter IDs (CLN-xxx);
  corrections create a new version and mark the old one superseded (never overwritten).
- `AuditEvent` is append-only (UPDATE/DELETE blocked by a database trigger in the initial migration).
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Index)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def uid() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


TS = DateTime(timezone=True)


# ---------------------------------------------------------------- identity & access
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    role: Mapped[str] = mapped_column(String(40), index=True)  # patient|caregiver|nurse|resident|surgeon|anaesthesiologist|dietitian|physiotherapist|pharmacist|coordinator|administrator|governance_lead|it_security
    display_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    username: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    code_hash: Mapped[str] = mapped_column(String(200))
    expires_at: Mapped[datetime] = mapped_column(TS)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Person(Base):
    """The patient (FHIR Patient). CLN-001..015."""
    __tablename__ = "persons"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)  # CLN-001
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, unique=True)
    mrn: Mapped[str | None] = mapped_column(String(40), index=True)  # CLN-002
    full_name: Mapped[str] = mapped_column(String(200))
    dob: Mapped[datetime | None] = mapped_column(Date, nullable=True)  # CLN-003
    sex: Mapped[str | None] = mapped_column(String(20))  # CLN-004
    language: Mapped[str] = mapped_column(String(10), default="en")  # CLN-005
    channels: Mapped[list] = mapped_column(JSONB, default=list)  # CLN-006
    phone: Mapped[str] = mapped_column(String(20), index=True)  # CLN-007
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    device_access: Mapped[str | None] = mapped_column(String(40))  # CLN-008
    reading_support: Mapped[str | None] = mapped_column(String(40))  # CLN-009
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class CaregiverLink(Base):
    """CLN-010: caregiver permission scope granted by the patient."""
    __tablename__ = "caregiver_links"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    person_id: Mapped[str] = mapped_column(ForeignKey("persons.id"), index=True)
    caregiver_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    relationship_: Mapped[str] = mapped_column("relationship", String(60))
    phone: Mapped[str] = mapped_column(String(20))
    scopes: Mapped[list] = mapped_column(JSONB, default=list)  # reminders|plan|medicines|symptoms|results|messages
    status: Mapped[str] = mapped_column(String(20), default="invited")  # invited|active|revoked
    valid_from: Mapped[datetime] = mapped_column(TS, default=now)
    revoked_at: Mapped[datetime | None] = mapped_column(TS, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=1)  # bump to end sessions on revocation


class Notice(Base):
    """Versioned privacy notice (DPDP-003)."""
    __tablename__ = "notices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    version: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(10))
    summary: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
    validation_status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|legal_approved|language_validated
    __table_args__ = (UniqueConstraint("version", "language"),)


class Consent(Base):
    """DPDP-004/005: one row per purpose per decision; withdrawals are new rows."""
    __tablename__ = "consents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    person_id: Mapped[str] = mapped_column(ForeignKey("persons.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(80))  # care_monitoring|caregiver:<link_id>|notifications|research|quality_analytics|aikosh_contribution
    status: Mapped[str] = mapped_column(String(20))  # given|withdrawn|declined
    notice_version: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(10))
    given_by: Mapped[str] = mapped_column(String(20), default="self")  # self|assisted|guardian
    witness: Mapped[str | None] = mapped_column(String(200), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    channel: Mapped[str] = mapped_column(String(20), default="app")
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


# ---------------------------------------------------------------- episode & pathway
class Episode(Base):
    __tablename__ = "episodes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    person_id: Mapped[str] = mapped_column(ForeignKey("persons.id"), index=True)
    pathway_families: Mapped[list] = mapped_column(JSONB, default=list)  # GI|GYN_URO
    status: Mapped[str] = mapped_column(String(30), default="preop")  # preop|admitted|postop|home|closed
    diagnosis: Mapped[str | None] = mapped_column(String(200))  # CLN-016
    stage: Mapped[str | None] = mapped_column(String(60))  # CLN-017
    decision_date: Mapped[datetime | None] = mapped_column(TS)
    surgery_date: Mapped[datetime | None] = mapped_column(TS)  # CLN-028
    discharge_date: Mapped[datetime | None] = mapped_column(TS)
    top_concern: Mapped[str | None] = mapped_column(Text)  # CLN-014 (original words)
    recovery_goal: Mapped[str | None] = mapped_column(Text)  # CLN-015
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    person = relationship("Person")


class Encounter(Base):
    __tablename__ = "encounters"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))  # clinic|admission|readmission|emergency
    start: Mapped[datetime] = mapped_column(TS, default=now)
    end: Mapped[datetime | None] = mapped_column(TS)
    reason: Mapped[str | None] = mapped_column(Text)


class Procedure(Base):
    """CLN-018..027."""
    __tablename__ = "procedures"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # planned|actual
    codes: Mapped[list] = mapped_column(JSONB, default=list)  # procedure catalogue codes
    approach: Mapped[str | None] = mapped_column(String(20))  # open|laparoscopic|robotic|converted
    bowel_resection: Mapped[str | None] = mapped_column(String(30))
    stoma: Mapped[str | None] = mapped_column(String(30))
    urinary: Mapped[str | None] = mapped_column(String(40))
    prior_pelvic_rt: Mapped[str | None] = mapped_column(String(10))
    feeding_access: Mapped[str | None] = mapped_column(String(30))
    epidural: Mapped[bool | None] = mapped_column(Boolean)
    end_time: Mapped[datetime | None] = mapped_column(TS)
    recorded_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class ModuleActivation(Base):
    __tablename__ = "module_activations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    module: Mapped[str] = mapped_column(String(20))  # PTH-xxx or internal module key
    reason: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class CareTeamAssignment(Base):
    """Row-level access: staff see only episodes they are assigned to (or their unit)."""
    __tablename__ = "care_team_assignments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(40))
    __table_args__ = (UniqueConstraint("episode_id", "user_id"),)


class Device(Base):
    """CLN-027 devices at discharge."""
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    side: Mapped[str | None] = mapped_column(String(20))
    inserted_at: Mapped[datetime | None] = mapped_column(TS)
    planned_removal: Mapped[datetime | None] = mapped_column(TS)
    removed_at: Mapped[datetime | None] = mapped_column(TS)
    owner_role: Mapped[str | None] = mapped_column(String(40))


# ---------------------------------------------------------------- clinical data
class ParameterDef(Base):
    """Seeded from the Blueprint data dictionary (CLN register)."""
    __tablename__ = "parameter_defs"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)  # CLN-xxx
    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(40))
    definition: Mapped[str] = mapped_column(Text)
    data_type: Mapped[str] = mapped_column(String(60))
    unit: Mapped[str | None] = mapped_column(String(60))
    allowed: Mapped[str] = mapped_column(Text)
    validation: Mapped[dict] = mapped_column(JSONB, default=dict)  # machine-readable: {min,max,enum,unit}
    collected_by: Mapped[str] = mapped_column(String(200))
    owner_role: Mapped[str] = mapped_column(String(200))
    timing: Mapped[str] = mapped_column(Text)
    rules: Mapped[str] = mapped_column(Text)
    reference: Mapped[str] = mapped_column(Text)
    evidence_class: Mapped[str] = mapped_column(String(10))
    staleness_days: Mapped[int | None] = mapped_column(Integer, nullable=True)  # LOCAL-PROTOCOL-REQUIRED (null = not approved)


class Observation(Base):
    __tablename__ = "observations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    param_id: Mapped[str] = mapped_column(ForeignKey("parameter_defs.id"), index=True)
    value: Mapped[dict] = mapped_column(JSONB)  # {"v": <value>} or structured
    unit: Mapped[str | None] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(20))  # patient|caregiver|staff|device|import
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    collected_at: Mapped[datetime] = mapped_column(TS, default=now)
    entered_at: Mapped[datetime] = mapped_column(TS, default=now)
    entered_by: Mapped[str | None] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer, default=1)
    superseded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    __table_args__ = (Index("ix_obs_ep_param_time", "episode_id", "param_id", "collected_at"),)


class InstrumentResponse(Base):
    __tablename__ = "instrument_responses"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    scr_id: Mapped[str] = mapped_column(String(20))  # SCR-xxx
    instrument_version: Mapped[str] = mapped_column(String(60))
    items: Mapped[dict] = mapped_column(JSONB)
    total: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict] = mapped_column(JSONB, default=dict)  # derived fields, e.g., band, components
    complete: Mapped[bool] = mapped_column(Boolean, default=True)
    rater: Mapped[str | None] = mapped_column(String(36))
    collected_at: Mapped[datetime] = mapped_column(TS, default=now)


class CheckIn(Base):
    __tablename__ = "checkins"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    scheduled_for: Mapped[datetime] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled|completed|partial|missed
    channel: Mapped[str | None] = mapped_column(String(10))
    answered_by: Mapped[str | None] = mapped_column(String(20))
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)
    completed_at: Mapped[datetime | None] = mapped_column(TS)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)


# ---------------------------------------------------------------- rules, alerts, tasks
class RuleVersion(Base):
    __tablename__ = "rule_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    rule_id: Mapped[str] = mapped_column(String(20), index=True)  # RUL-xxx
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")  # DRAFT|REVIEWED|APPROVED|ACTIVE|RETIRED
    definition: Mapped[dict] = mapped_column(JSONB)  # full Blueprint rule card + implementation spec
    parameters: Mapped[dict] = mapped_column(JSONB, default=dict)  # local values {name:{value,unit,local,description}}
    reviewed_by: Mapped[str | None] = mapped_column(String(36))
    approved_by: Mapped[str | None] = mapped_column(String(36))
    approval_protocol_id: Mapped[str | None] = mapped_column(String(80))
    effective_date: Mapped[datetime | None] = mapped_column(TS)
    change_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    __table_args__ = (UniqueConstraint("rule_id", "version"),)


class RuleEvaluation(Base):
    __tablename__ = "rule_evaluations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(20))
    rule_version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20))  # fired|not_fired|incomplete|stale|error
    inputs: Mapped[dict] = mapped_column(JSONB, default=dict)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    alt_id: Mapped[str] = mapped_column(String(20))  # ALT-xxx
    rule_id: Mapped[str] = mapped_column(String(20))
    rule_version: Mapped[int] = mapped_column(Integer)
    evaluation_id: Mapped[str | None] = mapped_column(String(36))
    tier: Mapped[str] = mapped_column(String(10))  # RED|AMBER|BLUE|GREY
    title: Mapped[str] = mapped_column(String(300))
    trigger_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    patient_message: Mapped[str | None] = mapped_column(Text)
    clinician_message: Mapped[str | None] = mapped_column(Text)
    owner_role: Mapped[str] = mapped_column(String(40))
    backup_role: Mapped[str | None] = mapped_column(String(40))
    owner_user_id: Mapped[str | None] = mapped_column(String(36))
    state: Mapped[str] = mapped_column(String(30), default="delivered")  # delivered|acknowledged|action_recorded|unable_to_contact|closed
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime | None] = mapped_column(TS)
    response_minutes: Mapped[int | None] = mapped_column(Integer)
    acknowledged_by: Mapped[str | None] = mapped_column(String(36))
    acknowledged_at: Mapped[datetime | None] = mapped_column(TS)
    outcome: Mapped[str | None] = mapped_column(Text)
    closure_state: Mapped[str | None] = mapped_column(String(60))
    closed_by: Mapped[str | None] = mapped_column(String(36))
    closed_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class AlertEvent(Base):
    __tablename__ = "alert_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))  # created|viewed|acknowledged|action|unable_to_contact|escalated|closed|notification
    actor: Mapped[str | None] = mapped_column(String(36))
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    source: Mapped[str] = mapped_column(String(40))  # RUL-xxx | discharge | manual
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str | None] = mapped_column(Text)
    owner_role: Mapped[str] = mapped_column(String(40))
    due_at: Mapped[datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|done|cancelled
    outcome: Mapped[str | None] = mapped_column(Text)
    completed_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Question(Base):
    """CLN-014 / CLN-114: concerns and questions; original wording immutable."""
    __tablename__ = "questions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="question")  # top_concern|question
    text: Mapped[str] = mapped_column(Text)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    asked_by: Mapped[str] = mapped_column(String(20))  # patient|caregiver
    category: Mapped[str | None] = mapped_column(String(40))
    category_confirmed_by: Mapped[str | None] = mapped_column(String(36))
    assigned_role: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|answered|deferred
    answer: Mapped[str | None] = mapped_column(Text)
    answered_by: Mapped[str | None] = mapped_column(String(36))
    defer_reason: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    updated_at: Mapped[datetime] = mapped_column(TS, default=now, onupdate=now)


# ---------------------------------------------------------------- education, medicines, continuity
class EducationItem(Base):
    __tablename__ = "education_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    edu_id: Mapped[str] = mapped_column(String(20), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    language: Mapped[str] = mapped_column(String(10), default="en")
    topic: Mapped[str] = mapped_column(String(200))
    audience: Mapped[str] = mapped_column(String(100))
    phase: Mapped[str] = mapped_column(String(100))
    body: Mapped[str] = mapped_column(Text)
    teach_back: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(100))
    approver_role: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|clinically_approved|language_validated|retired
    modules: Mapped[list] = mapped_column(JSONB, default=list)
    approved_by: Mapped[str | None] = mapped_column(String(36))


class EducationProgress(Base):
    __tablename__ = "education_progress"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    edu_id: Mapped[str] = mapped_column(String(20))
    content_version: Mapped[int] = mapped_column(Integer)
    completed_at: Mapped[datetime | None] = mapped_column(TS)
    teach_back_result: Mapped[str | None] = mapped_column(String(20))  # clear|partly|not_yet (CLN-105)
    assessed_by: Mapped[str | None] = mapped_column(String(36))
    assessed_at: Mapped[datetime | None] = mapped_column(TS)


class Competency(Base):
    """CLN-106 caregiver/patient show-me competency."""
    __tablename__ = "competencies"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    task: Mapped[str] = mapped_column(String(100))
    performer: Mapped[str] = mapped_column(String(20))  # patient|caregiver
    result: Mapped[str] = mapped_column(String(20))  # yes|partly|no
    assessor: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Medication(Base):
    __tablename__ = "medications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    dose_text: Mapped[str | None] = mapped_column(String(200))
    purpose_plain: Mapped[str | None] = mapped_column(Text)
    list_type: Mapped[str] = mapped_column(String(20))  # pre_admission|discharge
    change: Mapped[str | None] = mapped_column(String(20))  # started|stopped|changed|unchanged
    reason: Mapped[str | None] = mapped_column(Text)
    is_anticoagulant: Mapped[bool] = mapped_column(Boolean, default=False)
    entered_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class PendingResult(Base):
    """CLN-108 investigations / results with a named owner."""
    __tablename__ = "pending_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    item: Mapped[str] = mapped_column(String(200))
    owner_user_id: Mapped[str | None] = mapped_column(String(36))
    owner_role: Mapped[str] = mapped_column(String(40))
    due_at: Mapped[datetime] = mapped_column(TS)
    communicated_at: Mapped[datetime | None] = mapped_column(TS)
    result_summary: Mapped[str | None] = mapped_column(Text)


class FollowUp(Base):
    """CLN-109 appointments."""
    __tablename__ = "follow_ups"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    when: Mapped[datetime] = mapped_column(TS)
    place: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="booked")


class Outcome(Base):
    """CLN-112/113 complications and readmissions."""
    __tablename__ = "outcomes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))  # complication|readmission|unplanned_visit|death|day30_closure|day90_closure
    description: Mapped[str] = mapped_column(Text)
    clavien_dindo: Mapped[str | None] = mapped_column(String(5))
    graded_by: Mapped[str | None] = mapped_column(String(36))
    approved_by: Mapped[str | None] = mapped_column(String(36))
    occurred_at: Mapped[datetime] = mapped_column(TS, default=now)


class DischargeOverride(Base):
    __tablename__ = "discharge_overrides"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    item: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(Text)
    by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


# ---------------------------------------------------------------- privacy, notifications, audit
class RightsRequest(Base):
    __tablename__ = "rights_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    person_id: Mapped[str] = mapped_column(ForeignKey("persons.id"), index=True)
    type: Mapped[str] = mapped_column(String(20))  # access|correction|erasure|grievance|nomination
    detail: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="received")
    decision: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    to_user_id: Mapped[str | None] = mapped_column(String(36))
    to_phone: Mapped[str | None] = mapped_column(String(20))
    to_role: Mapped[str | None] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(10))  # push|sms|ivr|inapp
    template: Mapped[str] = mapped_column(String(60))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|sent|delivered|failed
    related_alert_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(TS, default=now)
    actor_id: Mapped[str | None] = mapped_column(String(36))
    actor_role: Mapped[str | None] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(60))  # view|create|update|export|share|consent|alert_state|login|denied
    object_type: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[str | None] = mapped_column(String(64))
    person_id: Mapped[str | None] = mapped_column(String(36), index=True)
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
