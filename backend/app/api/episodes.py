"""Episode timeline, procedures, observations, instruments, check-ins, questions, education,
medicines, devices, pending results, follow-ups, outcomes, discharge (MOD-004–014, 018, 019)."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app import models as m
from app.api.people import has_consent
from app.core.access import caregiver_scopes, check_episode, check_person
from app.core.audit import audit
from app.core.db import get_db
from app.core.security import CLINICAL_ROLES, Principal, current_principal, require_roles
from app.rules.facts import PROCEDURE_CATALOGUE, Facts
from app.services import clinical as C
from app.services.rules_engine import evaluate_episode

router = APIRouter(prefix="/episodes", tags=["Episodes and clinical data"])
STAFF = tuple(CLINICAL_ROLES)


def _ser(o, fields):
    return {f: getattr(o, f) for f in fields}


def _own(db, model, id_, ep):
    """Fetch a child record only if it belongs to the episode whose access was just checked."""
    o = db.get(model, id_)
    if not o or o.episode_id != ep.id:
        raise HTTPException(404, "Not found")
    return o


class EpisodeIn(BaseModel):
    person_id: str
    diagnosis: str | None = None
    surgery_date: datetime | None = None
    care_team: list[str] = []  # user ids


@router.post("", summary="Create an episode and assign the care team")
def create_episode(body: EpisodeIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("coordinator", "surgeon", "resident"))):
    person = check_person(db, p, body.person_id)
    ep = m.Episode(person_id=person.id, diagnosis=body.diagnosis, surgery_date=body.surgery_date, decision_date=datetime.now(timezone.utc))
    db.add(ep)
    db.flush()
    for uid_ in set(body.care_team + [p.id]):
        u = db.get(m.User, uid_)
        if u:
            db.add(m.CareTeamAssignment(episode_id=ep.id, user_id=u.id, role=u.role))
    audit(db, p, "create", "episode", ep.id, person.id, {})
    db.commit()
    return {"id": ep.id}


@router.get("", summary="Episodes visible to me (staff: assigned; patient/caregiver: own)")
def list_episodes(db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    if p.role in CLINICAL_ROLES:
        eps = db.execute(select(m.Episode).join(m.CareTeamAssignment, m.CareTeamAssignment.episode_id == m.Episode.id)
                         .where(m.CareTeamAssignment.user_id == p.id)).scalars().all()
    elif p.role in ("patient", "caregiver"):
        from app.core.access import person_for_user
        person = person_for_user(db, p)
        eps = db.execute(select(m.Episode).where(m.Episode.person_id == person.id)).scalars().all() if person else []
    else:
        raise HTTPException(403, "Aggregate access only for this role")
    out = []
    for e in eps:
        open_alerts = db.execute(select(m.Alert.tier, func.count()).where(m.Alert.episode_id == e.id, m.Alert.state != "closed").group_by(m.Alert.tier)).all()
        f = Facts(db, e)
        out.append({"id": e.id, "person_id": e.person_id, "name": e.person.full_name if p.role != "caregiver" else e.person.full_name.split(" ")[0],
                    "mrn": e.person.mrn if p.is_staff else None, "status": e.status, "surgery_date": e.surgery_date, "pod": f.pod(),
                    "modules": sorted(f.modules), "families": e.pathway_families, "open_alerts": {t: n for t, n in open_alerts},
                    "open_questions": db.query(m.Question).filter(m.Question.episode_id == e.id, m.Question.status == "open").count(),
                    "top_concern": e.top_concern, **(C.worklist_status(db, e) if p.is_staff else {})})
    tier_rank = {"RED": 0, "AMBER": 1, "BLUE": 2, "GREY": 3}
    out.sort(key=lambda r: (min([tier_rank[t] for t in r["open_alerts"]] or [9]), not r.get("attention")))
    if p.is_staff:  # the patient's own "yes" to the emergency question always comes first
        out.sort(key=lambda r: not r["emergency_open"])
    return out


@router.get("/catalogue/procedures", summary="Procedure catalogue codes")
def catalogue():
    return PROCEDURE_CATALOGUE


@router.get("/{episode_id}", summary="Longitudinal timeline (one continuous patient story)")
def timeline(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan")
    f = Facts(db, ep)
    procs = db.execute(select(m.Procedure).where(m.Procedure.episode_id == ep.id).order_by(m.Procedure.created_at)).scalars().all()
    encs = db.execute(select(m.Encounter).where(m.Encounter.episode_id == ep.id).order_by(m.Encounter.start)).scalars().all()
    mods = db.execute(select(m.ModuleActivation).where(m.ModuleActivation.episode_id == ep.id, m.ModuleActivation.active.is_(True))).scalars().all()
    audit(db, p, "view", "episode", ep.id, ep.person_id, {})
    db.commit()
    out = {"id": ep.id, "status": ep.status, "diagnosis": ep.diagnosis, "stage": ep.stage, "surgery_date": ep.surgery_date, "discharge_date": ep.discharge_date,
           "pod": f.pod(), "families": ep.pathway_families, "top_concern": ep.top_concern, "recovery_goal": ep.recovery_goal,
           "person": {"name": ep.person.full_name, "age": f.age, "sex": ep.person.sex, "mrn": ep.person.mrn if p.is_staff else None,
                      "language": ep.person.language, "channels": ep.person.channels},
           "procedures": [_ser(x, ["id", "kind", "codes", "approach", "bowel_resection", "stoma", "urinary", "prior_pelvic_rt", "feeding_access", "epidural", "end_time", "created_at"]) for x in procs],
           "modules": [{"module": a.module, "reason": a.reason} for a in mods],
           "encounters": [_ser(x, ["id", "type", "start", "end", "reason"]) for x in encs]}
    if p.is_staff:
        links = db.execute(select(m.CaregiverLink).where(m.CaregiverLink.person_id == ep.person_id).order_by(m.CaregiverLink.valid_from)).scalars().all()
        out["caregivers"] = [{"name": c.name, "relationship": c.relationship_, "scopes": c.scopes, "status": c.status} for c in links]
        out["preparation"] = C.preparation_status(db, ep, f)
    return out


class EpisodePatch(BaseModel):
    status: str | None = Field(default=None, pattern="^(preop|admitted|postop|home|closed)$")
    surgery_date: datetime | None = None
    discharge_date: datetime | None = None
    diagnosis: str | None = None
    stage: str | None = None


@router.patch("/{episode_id}", summary="Update episode status/dates")
def patch_episode(episode_id: str, body: EpisodePatch, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(ep, k, v)
    if body.status == "admitted":
        db.add(m.Encounter(episode_id=ep.id, type="admission"))
    audit(db, p, "update", "episode", ep.id, ep.person_id, body.model_dump(exclude_none=True, mode="json"))
    db.commit()
    return {"ok": True, **evaluate_episode(db, ep)}


@router.post("/{episode_id}/readmission", summary="Readmission re-enters the same timeline (RUL-066)")
def readmit(episode_id: str, reason: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    db.add(m.Encounter(episode_id=ep.id, type="readmission", reason=reason))
    db.add(m.Outcome(episode_id=ep.id, type="readmission", description=reason))
    ep.status = "admitted"
    audit(db, p, "create", "encounter", ep.id, ep.person_id, {"readmission": reason})
    db.commit()
    return {"ok": True, "open_items_carried_forward": True}


class ProcedureIn(BaseModel):
    kind: str = Field(pattern="^(planned|actual)$")
    codes: list[str]
    approach: str | None = Field(default=None, pattern="^(open|laparoscopic|robotic|converted)$")
    bowel_resection: str | None = None
    stoma: str | None = Field(default=None, pattern="^(none|loop_ileostomy|end_ileostomy|loop_colostomy|end_colostomy|urostomy)$")
    urinary: str | None = Field(default=None, pattern="^(none|cystotomy_repair|partial_cystectomy|ureteric_repair|ureteric_reimplant|stent|other)$")
    prior_pelvic_rt: str | None = Field(default=None, pattern="^(yes|no|unknown)$")
    feeding_access: str | None = Field(default=None, pattern="^(oral|NG|NJ|jejunostomy|PEG|parenteral)$")
    epidural: bool | None = None
    end_time: datetime | None = None


@router.post("/{episode_id}/procedures", summary="Record planned (RUL-001) or actual (RUL-002) procedure")
def add_procedure(episode_id: str, body: ProcedureIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("surgeon", "resident"))):
    ep = check_episode(db, p, episode_id, write=True)
    bad = set(body.codes) - set(PROCEDURE_CATALOGUE)
    if bad or not body.codes:
        raise HTTPException(422, f"Unknown or empty procedure codes: {bad}")
    if body.kind == "actual" and not body.approach:
        raise HTTPException(422, "Approach is required for the actual procedure")
    pr = m.Procedure(episode_id=ep.id, recorded_by=p.id, **body.model_dump())
    db.add(pr)
    db.flush()
    mods = []
    if body.kind == "planned":
        C.activate_from_planned(db, ep, pr)
    else:
        mods = C.activate_from_actual(db, ep, pr, p)
        if body.end_time:
            ep.surgery_date = body.end_time
        if ep.status in ("preop", "admitted"):
            ep.status = "postop"
    audit(db, p, "create", "procedure", pr.id, ep.person_id, {"kind": body.kind, "codes": body.codes})
    db.commit()
    return {"id": pr.id, "families": ep.pathway_families, "modules": [x for x, _ in mods], **evaluate_episode(db, ep)}


class ObsIn(BaseModel):
    param_id: str = Field(pattern=r"^CLN-\d{3}$")
    value: dict
    unit: str | None = None
    collected_at: datetime | None = None
    idempotency_key: str | None = None


PATIENT_WRITABLE = {"CLN-011", "CLN-012", "CLN-013", "CLN-014", "CLN-015", "CLN-034", "CLN-036", "CLN-037", "CLN-038", "CLN-039", "CLN-040", "CLN-042",
                    "CLN-054", "CLN-056", "CLN-066", "CLN-075", "CLN-081", "CLN-082", "CLN-083", "CLN-084", "CLN-085", "CLN-086", "CLN-087", "CLN-088",
                    "CLN-092", "CLN-093", "CLN-095", "CLN-096", "CLN-097", "CLN-098", "CLN-099", "CLN-100", "CLN-031"}


@router.post("/{episode_id}/observations", summary="Record a clinical value (validated against the data dictionary)")
def add_obs(episode_id: str, body: ObsIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="symptoms", write=True)
    if not p.is_staff:
        if body.param_id not in PATIENT_WRITABLE:
            raise HTTPException(403, f"{body.param_id} is entered by staff")
        if not has_consent(db, ep.person_id):
            raise HTTPException(409, "Remote monitoring consent not active")
    src = "staff" if p.is_staff else ("caregiver" if p.role == "caregiver" else "patient")
    o = C.record(db, ep, body.param_id, body.value, source=src, actor=p, unit=body.unit, collected_at=body.collected_at,
                 idempotency_key=body.idempotency_key, verified=p.is_staff)
    if body.param_id == "CLN-014":
        ep.top_concern = body.value.get("v")
    if body.param_id == "CLN-015":
        ep.recovery_goal = body.value.get("v")
    db.commit()
    res = evaluate_episode(db, ep)
    return {"id": o.id, "param_id": o.param_id, **res}


@router.get("/{episode_id}/observations", summary="Observation history")
def list_obs(episode_id: str, param_id: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="symptoms")
    q = select(m.Observation).where(m.Observation.episode_id == ep.id, m.Observation.superseded_by.is_(None))
    if param_id:
        q = q.where(m.Observation.param_id == param_id)
    rows = db.execute(q.order_by(m.Observation.collected_at.desc()).limit(500)).scalars().all()
    audit(db, p, "view", "observations", ep.id, ep.person_id, {"param": param_id})
    db.commit()
    now = datetime.now(timezone.utc)
    stale_days = {d.id: d.staleness_days for d in db.execute(select(m.ParameterDef).where(m.ParameterDef.staleness_days.is_not(None))).scalars()}
    latest_seen = set()
    out = []
    for o in rows:
        sd = stale_days.get(o.param_id)
        is_latest = o.param_id not in latest_seen
        latest_seen.add(o.param_id)
        stale = bool(is_latest and sd is not None and (now - o.collected_at).days > sd)
        out.append({"id": o.id, "param_id": o.param_id, "value": o.value, "unit": o.unit, "source": o.source, "verified": o.verified,
                    "collected_at": o.collected_at, "version": o.version, "stale": stale,
                    "stale_note": "Value older than the approved staleness window – please update" if stale else None})
    return out


class CorrectIn(BaseModel):
    value: dict
    reason: str = Field(min_length=3)


@router.post("/{episode_id}/observations/{obs_id}/correct", summary="Versioned correction (original kept)")
def correct_obs(episode_id: str, obs_id: str, body: CorrectIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="symptoms", write=True)
    o = db.get(m.Observation, obs_id)
    if not o or o.episode_id != ep.id or o.superseded_by:
        raise HTTPException(404)
    if not p.is_staff and o.source not in ("patient", "caregiver"):
        raise HTTPException(403, "Patients can correct only their own reports; ask the team to correct clinical entries")
    n = C.correct(db, o, body.value, p, body.reason)
    db.commit()
    return {"id": n.id, "version": n.version, "supersedes": o.id}


class InstrIn(BaseModel):
    items: dict


@router.post("/{episode_id}/instruments/{scr_id}", summary="Submit instrument items; server scores (patients never calculate)")
def add_instrument(episode_id: str, scr_id: str, body: InstrIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="symptoms", write=True)
    patient_instruments = {"SCR-007", "SCR-008", "SCR-009", "SCR-014", "SCR-012"}
    if not p.is_staff and scr_id not in patient_instruments:
        raise HTTPException(403, "This instrument is completed by trained staff")
    r = C.record_instrument(db, ep, scr_id, body.items, p)
    db.commit()
    res = evaluate_episode(db, ep)
    show_total = p.is_staff
    return {"id": r.id, "scr_id": scr_id, "complete": r.complete, "total": r.total if show_total else None,
            "result": r.result if show_total else {}, **res}


@router.get("/{episode_id}/instruments", summary="Instrument history (staff)")
def list_instruments(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id)
    rows = db.execute(select(m.InstrumentResponse).where(m.InstrumentResponse.episode_id == ep.id).order_by(m.InstrumentResponse.collected_at.desc())).scalars().all()
    return [{"id": r.id, "scr_id": r.scr_id, "version": r.instrument_version, "items": r.items, "total": r.total, "result": r.result,
             "complete": r.complete, "collected_at": r.collected_at} for r in rows]


# ---------------- check-ins
@router.get("/{episode_id}/checkins", summary="Submitted check-ins, newest first (staff)")
def checkin_history(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id)
    rows = db.execute(select(m.CheckIn).where(m.CheckIn.episode_id == ep.id, m.CheckIn.status == "completed")
                      .order_by(m.CheckIn.completed_at.desc()).limit(60)).scalars().all()
    audit(db, p, "view", "checkins", ep.id, ep.person_id, {})
    db.commit()
    return [{"id": c.id, "at": c.completed_at, "channel": c.channel, "answered_by": c.answered_by, "answers": C.readable_answers(c.answers)} for c in rows]


@router.get("/{episode_id}/checkin", summary="Today's adaptive check-in items (60–90 s)")
def checkin_items(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="symptoms")
    return {"items": C.checkin_items(db, ep), "max_seconds": 90}


class CheckinIn(BaseModel):
    answers: dict
    channel: str = Field(default="app", pattern="^(app|sms|ivr|phone)$")
    client_id: str | None = None  # idempotency for offline retries


@router.post("/{episode_id}/checkin", summary="Submit check-in; rules evaluated immediately")
def checkin_submit(episode_id: str, body: CheckinIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="symptoms", write=True)
    if not has_consent(db, ep.person_id):
        raise HTTPException(409, "Remote monitoring consent not active")
    if body.client_id and db.execute(select(m.Observation).where(m.Observation.idempotency_key.like(f"{body.client_id}:%"))).first():
        again = body.answers.get("redflag") == "yes"  # a retried emergency must still tell the patient to get help
        return {"duplicate": True, "emergency": again, "next_step": _next_step({"patient_instructions": []}, again), "created": [], "patient_instructions": []}
    ck = C.submit_checkin(db, ep, body.answers, p, "caregiver" if p.role == "caregiver" else ("patient" if not p.is_staff else "staff"), body.channel, idem=body.client_id)
    db.commit()
    res = evaluate_episode(db, ep)
    emergency = body.answers.get("redflag") == "yes"
    if emergency:
        C.link_emergency_alert(db, ck, res)
    return {"checkin_id": ck.id, "emergency": emergency, "next_step": _next_step(res, emergency), **res}


def _next_step(res, emergency):
    if emergency:
        return "EMERGENCY: Call 112 or go to the nearest emergency department now. Do not wait for a reply from the app."
    if any(i["tier"] in ("RED", "AMBER") for i in res["patient_instructions"]):
        return "A member of the team needs to speak with you. If you feel worse or cannot reach us, go to the emergency department."
    return "Thank you. Your answers have been saved for your care team."


# ---------------- questions & concerns
class QuestionIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    kind: str = Field(default="question", pattern="^(question|top_concern)$")
    urgent: bool = False


@router.post("/{episode_id}/questions", summary="Ask a question or record a concern (stays visible until answered)")
def ask(episode_id: str, body: QuestionIn, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="messages", write=True)
    q = m.Question(episode_id=ep.id, kind=body.kind, text=body.text, urgent=body.urgent, asked_by=p.role, assigned_role="coordinator")
    db.add(q)
    if body.kind == "top_concern":
        ep.top_concern = body.text
    db.flush()
    db.add(m.Task(episode_id=ep.id, source="RUL-052", title=f"Route {'urgent ' if body.urgent else ''}{body.kind.replace('_', ' ')}: “{body.text[:80]}”", detail=q.id, owner_role="coordinator"))
    audit(db, p, "create", "question", q.id, ep.person_id, {"kind": body.kind})
    db.commit()
    return {"id": q.id, "status": q.status, "message": "Your question has been shared with the team. You will see its status here."}


@router.get("/{episode_id}/questions", summary="Questions and concerns with status")
def questions(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="messages")
    rows = db.execute(select(m.Question).where(m.Question.episode_id == ep.id).order_by(m.Question.created_at.desc())).scalars().all()
    return [_ser(q, ["id", "kind", "text", "urgent", "asked_by", "category", "assigned_role", "status", "answer", "defer_reason", "created_at", "updated_at"]) for q in rows]


class RouteIn(BaseModel):
    category: str
    assigned_role: str


@router.post("/{episode_id}/questions/{qid}/route", summary="Navigator confirms category and assigns (RUL-052)")
def route(episode_id: str, qid: str, body: RouteIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("coordinator", "nurse"))):
    ep = check_episode(db, p, episode_id, write=True)
    q = _own(db, m.Question, qid, ep)
    q.category, q.assigned_role, q.category_confirmed_by = body.category, body.assigned_role, p.id
    for t in db.execute(select(m.Task).where(m.Task.detail == qid, m.Task.status == "open")).scalars():
        t.status, t.completed_by = "done", p.id
    audit(db, p, "update", "question", qid, ep.person_id, body.model_dump())
    db.commit()
    return {"ok": True}


class AnswerIn(BaseModel):
    answer: str | None = None
    defer_reason: str | None = None


@router.post("/{episode_id}/questions/{qid}/answer", summary="Answer or defer with reason")
def answer(episode_id: str, qid: str, body: AnswerIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    q = _own(db, m.Question, qid, ep)
    if body.answer:
        q.status, q.answer, q.answered_by = "answered", body.answer, p.id
    elif body.defer_reason:
        q.status, q.defer_reason = "deferred", body.defer_reason
    else:
        raise HTTPException(422, "Answer or defer reason required")
    audit(db, p, "update", "question", qid, ep.person_id, {"status": q.status})
    db.commit()
    return {"ok": True, "status": q.status}


# ---------------- education
@router.get("/{episode_id}/education", summary="Education items for this episode with progress")
def education(episode_id: str, lang: str = "en", db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan")
    f = Facts(db, ep)
    items = db.execute(select(m.EducationItem).where(m.EducationItem.language == "en", m.EducationItem.status != "retired")).scalars().all()
    prog = {e.edu_id: e for e in f.rows(m.EducationProgress)}
    out = []
    for it in items:
        if it.modules and not (set(it.modules) & f.modules):
            continue
        pr = prog.get(it.edu_id)
        out.append({"edu_id": it.edu_id, "version": it.version, "topic": it.topic, "audience": it.audience, "phase": it.phase, "body": it.body,
                    "teach_back": it.teach_back, "status": it.status, "language_served": "en",
                    "language_note": None if lang == "en" else "Hindi version is awaiting clinical language validation – shown in English.",
                    "completed": bool(pr and pr.completed_at), "teach_back_result": pr.teach_back_result if pr else None})
    return out


@router.post("/{episode_id}/education/{edu_id}/complete", summary="Mark lesson completed")
def edu_complete(episode_id: str, edu_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan", write=True)
    it = db.execute(select(m.EducationItem).where(m.EducationItem.edu_id == edu_id)).scalars().first()
    if not it:
        raise HTTPException(404, "Lesson not found")
    pr = db.execute(select(m.EducationProgress).where(m.EducationProgress.episode_id == ep.id, m.EducationProgress.edu_id == edu_id)).scalars().first()
    if not pr:
        pr = m.EducationProgress(episode_id=ep.id, edu_id=edu_id, content_version=it.version)
        db.add(pr)
    pr.completed_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


class TeachBackIn(BaseModel):
    result: str = Field(pattern="^(clear|partly|not_yet)$")


@router.post("/{episode_id}/education/{edu_id}/teach-back", summary="Record teach-back result (CLN-105)")
def teach_back(episode_id: str, edu_id: str, body: TeachBackIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    it = db.execute(select(m.EducationItem).where(m.EducationItem.edu_id == edu_id)).scalars().first()
    if not it:
        raise HTTPException(404, "Lesson not found")
    pr = db.execute(select(m.EducationProgress).where(m.EducationProgress.episode_id == ep.id, m.EducationProgress.edu_id == edu_id)).scalars().first()
    if not pr:
        pr = m.EducationProgress(episode_id=ep.id, edu_id=edu_id, content_version=it.version)
        db.add(pr)
    pr.teach_back_result, pr.assessed_by, pr.assessed_at = body.result, p.id, datetime.now(timezone.utc)
    if body.result != "clear":
        db.add(m.Task(episode_id=ep.id, source="RUL-044", title=f"Re-teach {edu_id} (teach-back: {body.result}) – change the explanation, not blame the patient", owner_role="nurse"))
    audit(db, p, "update", "teach_back", edu_id, ep.person_id, {"result": body.result})
    db.commit()
    return {"ok": True}


class CompetencyIn(BaseModel):
    task: str
    performer: str = Field(pattern="^(patient|caregiver)$")
    result: str = Field(pattern="^(yes|partly|no)$")


@router.post("/{episode_id}/competencies", summary="Show-me competency (CLN-106)")
def competency(episode_id: str, body: CompetencyIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    db.add(m.Competency(episode_id=ep.id, assessor=p.id, **body.model_dump()))
    if body.result != "yes":
        db.add(m.Task(episode_id=ep.id, source="RUL-045", title=f"Repeat teaching: {body.task} ({body.performer}: {body.result})", owner_role="nurse"))
    db.commit()
    return {"ok": True}


# ---------------- medicines, devices, results, follow-up, outcomes
class MedIn(BaseModel):
    name: str
    dose_text: str | None = None
    purpose_plain: str | None = None
    list_type: str = Field(pattern="^(pre_admission|discharge)$")
    change: str | None = Field(default=None, pattern="^(started|stopped|changed|unchanged)$")
    reason: str | None = None
    is_anticoagulant: bool = False


@router.post("/{episode_id}/medications", summary="Add medicine to pre-admission or discharge list (display only – no prescribing)")
def add_med(episode_id: str, body: MedIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("pharmacist", "resident", "surgeon", "anaesthesiologist"))):
    ep = check_episode(db, p, episode_id, write=True)
    md = m.Medication(episode_id=ep.id, entered_by=p.id, **body.model_dump())
    db.add(md)
    db.commit()
    return {"id": md.id}


@router.get("/{episode_id}/medications", summary="Medicine lists")
def meds(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="medicines")
    rows = db.execute(select(m.Medication).where(m.Medication.episode_id == ep.id).order_by(m.Medication.created_at)).scalars().all()
    return [_ser(x, ["id", "name", "dose_text", "purpose_plain", "list_type", "change", "reason", "is_anticoagulant"]) for x in rows]


class DeviceIn(BaseModel):
    type: str
    side: str | None = None
    planned_removal: datetime | None = None
    owner_role: str | None = None


@router.post("/{episode_id}/devices", summary="Record a device with removal date and owner")
def add_device(episode_id: str, body: DeviceIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    d = m.Device(episode_id=ep.id, inserted_at=datetime.now(timezone.utc), **body.model_dump())
    db.add(d)
    db.commit()
    return {"id": d.id, **evaluate_episode(db, ep)}


@router.get("/{episode_id}/devices", summary="Devices")
def devices(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan")
    return [_ser(d, ["id", "type", "side", "inserted_at", "planned_removal", "removed_at", "owner_role"]) for d in Facts(db, ep).rows(m.Device)]


class PendingIn(BaseModel):
    item: str
    owner_role: str
    due_at: datetime


@router.post("/{episode_id}/pending-results", summary="Pending investigation with named owner (CLN-108)")
def add_pending(episode_id: str, body: PendingIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    r = m.PendingResult(episode_id=ep.id, owner_user_id=p.id, **body.model_dump())
    db.add(r)
    db.commit()
    return {"id": r.id}


@router.post("/{episode_id}/pending-results/{rid}/communicated", summary="Mark result communicated to patient")
def communicated(episode_id: str, rid: str, summary: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    r = _own(db, m.PendingResult, rid, ep)
    r.communicated_at, r.result_summary = datetime.now(timezone.utc), summary
    audit(db, p, "update", "pending_result", rid, ep.person_id, {})
    db.commit()
    return {"ok": True}


@router.get("/{episode_id}/next-steps", summary="Pending results and appointments (patient view respects 'results' scope)")
def next_steps(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan")
    f = Facts(db, ep)
    show_results = p.role != "caregiver" or "results" in caregiver_scopes(db, p)
    return {"pending": [{"item": r.item, "owner_role": r.owner_role, "due_at": r.due_at, "communicated": r.communicated_at is not None,
                         "summary": r.result_summary if show_results else None} for r in f.rows(m.PendingResult)],
            "appointments": [_ser(x, ["id", "when", "place", "purpose", "status"]) for x in f.rows(m.FollowUp)]}


@router.get("/{episode_id}/results", summary="Communicated results (caregivers need the 'results' scope – TST-082)")
def results(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="results")
    audit(db, p, "view", "results", ep.id, ep.person_id, {})
    db.commit()
    return [{"item": r.item, "summary": r.result_summary, "communicated_at": r.communicated_at} for r in Facts(db, ep).rows(m.PendingResult) if r.communicated_at]


class FollowIn(BaseModel):
    when: datetime
    place: str
    purpose: str


@router.post("/{episode_id}/follow-ups", summary="Book follow-up (CLN-109)")
def follow(episode_id: str, body: FollowIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    db.add(m.FollowUp(episode_id=ep.id, **body.model_dump()))
    db.commit()
    return {"ok": True}


class OutcomeIn(BaseModel):
    type: str = Field(pattern="^(complication|unplanned_visit|death|day30_closure|day90_closure)$")
    description: str
    clavien_dindo: str | None = Field(default=None, pattern="^(I|II|IIIa|IIIb|IVa|IVb|V)$")


@router.post("/{episode_id}/outcomes", summary="Record outcome; Clavien–Dindo graded by clinician (never auto-graded)")
def outcome(episode_id: str, body: OutcomeIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("resident", "surgeon"))):
    ep = check_episode(db, p, episode_id, write=True)
    o = m.Outcome(episode_id=ep.id, graded_by=p.id, approved_by=p.id if p.role == "surgeon" else None, **body.model_dump())
    db.add(o)
    db.commit()
    return {"id": o.id, **evaluate_episode(db, ep)}


@router.get("/{episode_id}/outcomes", summary="Outcomes")
def outcomes(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id)
    return [_ser(o, ["id", "type", "description", "clavien_dindo", "graded_by", "approved_by", "occurred_at"]) for o in Facts(db, ep).rows(m.Outcome)]


@router.get("/{episode_id}/discharge", summary="Discharge readiness checklist (RUL-044/045)")
def discharge(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan")
    items = C.discharge_checklist(db, ep)
    return {"items": items, "ready": all(i["complete"] or i["override"] for i in items)}


class OverrideIn(BaseModel):
    item: str
    reason: str = Field(min_length=10)


@router.post("/{episode_id}/discharge/override", summary="Consultant override with reason (audited, reviewed monthly)")
def override(episode_id: str, body: OverrideIn, db: Session = Depends(get_db), p: Principal = Depends(require_roles("surgeon"))):
    ep = check_episode(db, p, episode_id, write=True)
    db.add(m.DischargeOverride(episode_id=ep.id, item=body.item, reason=body.reason, by=p.id))
    audit(db, p, "update", "discharge_override", body.item, ep.person_id, {"reason": body.reason})
    db.commit()
    return {"ok": True}


@router.get("/{episode_id}/tasks", summary="Open tasks for this episode")
def tasks(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id)
    rows = db.execute(select(m.Task).where(m.Task.episode_id == ep.id).order_by(m.Task.created_at.desc())).scalars().all()
    return [_ser(t, ["id", "source", "title", "owner_role", "status", "due_at", "outcome", "created_at"]) for t in rows]


@router.post("/{episode_id}/tasks/{task_id}/complete", summary="Complete a task with outcome")
def complete_task(episode_id: str, task_id: str, outcome: str, db: Session = Depends(get_db), p: Principal = Depends(require_roles(*STAFF))):
    ep = check_episode(db, p, episode_id, write=True)
    t = db.get(m.Task, task_id)
    if not t or t.episode_id != ep.id:
        raise HTTPException(404)
    t.status, t.outcome, t.completed_by = "done", outcome, p.id
    audit(db, p, "update", "task", t.id, ep.person_id, {"outcome": outcome})
    db.commit()
    return {"ok": True}


@router.get("/{episode_id}/patient-view", summary="Patient home: today, next step, plan, open questions, alerts status")
def patient_home(episode_id: str, db: Session = Depends(get_db), p: Principal = Depends(current_principal)):
    ep = check_episode(db, p, episode_id, scope="plan")
    f = Facts(db, ep)
    open_alerts = db.execute(select(m.Alert).where(m.Alert.episode_id == ep.id, m.Alert.state != "closed", m.Alert.tier.in_(["RED", "AMBER"]))).scalars().all()
    today_done = db.execute(select(m.CheckIn).where(m.CheckIn.episode_id == ep.id, m.CheckIn.status == "completed")
                            .order_by(m.CheckIn.completed_at.desc())).scalars().first()
    phase = {"preop": "PREPARE", "admitted": "RECOVER", "postop": "RECOVER", "home": "RECOVER", "closed": "RECONNECT"}[ep.status]
    return {"phase": phase, "status": ep.status, "pod": f.pod(), "surgery_date": ep.surgery_date, "modules": sorted(f.modules),
            "checkin_done_today": bool(today_done and today_done.completed_at and today_done.completed_at.date() == datetime.now(timezone.utc).date()),
            "reports_with_team": [{"title": "Your report is with the care team", "since": a.created_at, "state": a.state} for a in open_alerts],
            "open_questions": db.query(m.Question).filter(m.Question.episode_id == ep.id, m.Question.status == "open").count(),
            "top_concern": ep.top_concern, "recovery_goal": ep.recovery_goal}
