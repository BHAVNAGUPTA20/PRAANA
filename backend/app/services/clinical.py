"""Clinical data services: observations (RUL-072), derived values, pathway activation (RUL-001/002),
adaptive check-in (Part IX §IX.5), discharge checklist (RUL-044/045)."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models as m
from app.core.audit import audit
from app.rules.facts import COLORECTAL, GI_CODES, GYN, GYN_URO_CODES, UPPER_GI, Facts
from app.scoring import instruments as S
from app.services.validation import ValidationError, validate


# ------------------------------------------------------------------ observations
def record(db: Session, episode: m.Episode, param_id: str, value: dict, *, source: str, actor, unit: str | None = None,
           collected_at: datetime | None = None, idempotency_key: str | None = None, verified: bool = False) -> m.Observation:
    if not db.get(m.ParameterDef, param_id):
        raise HTTPException(422, f"Unknown parameter {param_id}")
    if idempotency_key:
        dup = db.execute(select(m.Observation).where(m.Observation.idempotency_key == idempotency_key)).scalar_one_or_none()
        if dup:
            return dup  # duplicate submission (offline retry) – TST-093
    try:
        value = validate(param_id, value, unit)
    except ValidationError as e:
        raise HTTPException(422, str(e))
    o = m.Observation(episode_id=episode.id, param_id=param_id, value=value, unit=unit, source=source, verified=verified,
                      collected_at=collected_at or datetime.now(timezone.utc), entered_by=getattr(actor, "id", None), idempotency_key=idempotency_key)
    db.add(o)
    db.flush()
    audit(db, actor, "create", "observation", o.id, episode.person_id, {"param": param_id})
    if param_id in ("CLN-030", "CLN-031"):
        _derive_anthropometry(db, episode, actor)
    return o


def correct(db, obs: m.Observation, new_value: dict, actor, reason: str) -> m.Observation:
    """Versioned correction: original retained (TST-099)."""
    try:
        new_value = validate(obs.param_id, new_value, obs.unit)
    except ValidationError as e:
        raise HTTPException(422, str(e))
    n = m.Observation(episode_id=obs.episode_id, param_id=obs.param_id, value={**new_value, "correction_reason": reason}, unit=obs.unit,
                      source=obs.source, collected_at=obs.collected_at, entered_by=getattr(actor, "id", None), version=obs.version + 1)
    db.add(n)
    db.flush()
    obs.superseded_by = n.id
    audit(db, actor, "update", "observation", n.id, None, {"supersedes": obs.id, "reason": reason})
    return n


def _derive_anthropometry(db, ep, actor):
    f = Facts(db, ep)
    h, w = f.latest("CLN-030"), f.series("CLN-031")
    if h and w:
        b = S.bmi(float(w[-1].value["v"]), float(h.value["v"]))
        db.add(m.Observation(episode_id=ep.id, param_id="CLN-032", value={"v": b, "derived": True}, unit="kg/m2", source="staff",
                             collected_at=w[-1].collected_at, entered_by=None))
    if len(w) >= 2:
        cur = w[-1]
        target = cur.collected_at - timedelta(days=182)
        prev = min(w[:-1], key=lambda o: abs((o.collected_at - target).total_seconds()))
        months = round((cur.collected_at - prev.collected_at).days / 30.4)
        if months >= 1:
            db.add(m.Observation(episode_id=ep.id, param_id="CLN-033", value={"v": S.pct_weight_loss(float(prev.value["v"]), float(cur.value["v"])),
                   "window_months": months, "baseline_date": prev.collected_at.date().isoformat(), "derived": True}, unit="%", source="staff",
                   collected_at=cur.collected_at))


def record_instrument(db, episode, scr_id, items: dict, actor) -> m.InstrumentResponse:
    if scr_id not in S.SCORERS:
        raise HTTPException(422, f"Unknown instrument {scr_id}")
    version, fn = S.SCORERS[scr_id]
    try:
        if scr_id == "SCR-001":
            age = Facts(db, episode).age
            total, result, complete = fn(items, age)
        else:
            total, result, complete = fn(items)
    except S.ScoringError as e:
        raise HTTPException(422, str(e))
    r = m.InstrumentResponse(episode_id=episode.id, scr_id=scr_id, instrument_version=version, items=items, total=total, result=result,
                             complete=complete, rater=getattr(actor, "id", None))
    db.add(r)
    db.flush()
    audit(db, actor, "create", "instrument", r.id, episode.person_id, {"scr": scr_id, "complete": complete})
    return r


# ------------------------------------------------------------------ pathway
def families_for(codes: set[str]) -> list[str]:
    fam = []
    if codes & GI_CODES:
        fam.append("GI")
    if codes & GYN_URO_CODES:
        fam.append("GYN_URO")
    return fam


def activate_from_planned(db, ep: m.Episode, proc: m.Procedure):
    """RUL-001."""
    ep.pathway_families = families_for(set(proc.codes or []))


def activate_from_actual(db, ep: m.Episode, proc: m.Procedure, actor):
    """RUL-002 / RUL-031: modules from the operation actually performed; shared questions asked once."""
    for a in db.execute(select(m.ModuleActivation).where(m.ModuleActivation.episode_id == ep.id, m.ModuleActivation.active.is_(True))).scalars():
        a.active = False
    codes = set(proc.codes or [])
    mods = []
    if codes & UPPER_GI:
        mods.append(("PTH-001", "Upper GI resection recorded"))
    if codes & COLORECTAL or proc.bowel_resection not in (None, "none"):
        mods.append(("PTH-002", f"Bowel resection recorded ({proc.bowel_resection or 'colorectal code'})"))
    if proc.stoma not in (None, "none"):
        mods.append(("PTH-003", f"Stoma recorded: {proc.stoma}"))
    if "ovarian_cytoreduction" in codes:
        mods.append(("PTH-004", "Ovarian cytoreduction recorded"))
    if codes & {"hysterectomy_simple", "radical_hysterectomy"}:
        mods.append(("PTH-005", "Endometrial/cervical surgery recorded"))
    if "radical_pelvic_exenteration" in codes:
        mods.append(("PTH-006", "Radical pelvic surgery recorded"))
    if proc.urinary in ("cystotomy_repair", "partial_cystectomy"):
        mods.append(("PTH-007", f"Urinary procedure: {proc.urinary}"))
    if proc.urinary in ("ureteric_repair", "ureteric_reimplant", "stent", "other") or (proc.urinary not in (None, "none") and proc.prior_pelvic_rt == "yes"):
        mods.append(("PTH-008", f"Complex urinary procedure: {proc.urinary}"))
    gi = any(x in ("PTH-001", "PTH-002", "PTH-003") for x, _ in mods)
    uro = any(x in ("PTH-007", "PTH-008") for x, _ in mods)
    if gi and uro:
        mods.append(("PTH-009", "Combined bowel and urinary reconstruction"))
    if proc.feeding_access not in (None, "oral"):
        mods.append(("FEEDING", f"Feeding access: {proc.feeding_access}"))
    for mod, reason in mods:
        db.add(m.ModuleActivation(episode_id=ep.id, module=mod, reason=reason))
        if mod == "PTH-003":
            db.add(m.Task(episode_id=ep.id, source="RUL-002", title="Stoma education and show-me competency (EDU-008, EDU-009)", owner_role="nurse"))
    ep.pathway_families = families_for(codes)
    audit(db, actor, "update", "episode", ep.id, ep.person_id, {"modules": [x for x, _ in mods]})
    return mods


# ------------------------------------------------------------------ adaptive check-in
def Q(id, cln, text, options, kind="choice", show_if=None, why=None):
    return {"id": id, "cln": cln, "text": text, "options": options, "kind": kind, "show_if": show_if, "why": why}


YESNO = [{"v": "no", "label": "No"}, {"v": "yes", "label": "Yes"}]


def checkin_items(db, ep: m.Episode, now=None) -> list[dict]:
    """Red-flag gate ∪ core 4 ∪ active module items ∪ conditional follow-ups (client applies show_if) ∪ weekly rotation."""
    now = now or datetime.now(timezone.utc)
    f = Facts(db, ep, now)
    mods = f.modules
    items = [
        Q("redflag", "CLN-097", "Any new breathlessness, chest pain, fainting, heavy bleeding or confusion?", YESNO, "redflag",
          why="These can be emergencies – we always ask."),
        Q("overall", None, "Overall today, compared with yesterday, you feel…", [{"v": "better", "label": "Better"}, {"v": "same", "label": "Same"}, {"v": "worse", "label": "Worse"}]),
        Q("pain", "CLN-081", "Pain right now (0 = none, 10 = worst)", [{"v": i, "label": str(i)} for i in range(11)], "scale"),
        Q("pain_trend", "CLN-082", "Compared with yesterday, your pain is…", [{"v": "better", "label": "Better"}, {"v": "same", "label": "Same"}, {"v": "worse", "label": "Worse"}],
          show_if={"pain": list(range(1, 11))}),
        Q("eating", "CLN-034", "Compared with usual, how much are you eating?", [{"v": "usual", "label": "Usual"}, {"v": "three_quarters", "label": "About ¾"},
          {"v": "about_half", "label": "About half"}, {"v": "about_quarter", "label": "About ¼"}, {"v": "almost_nothing", "label": "Almost nothing"}]),
        # PAT-003 follow-ups (shown only if eating ≤ half)
        Q("eat_days", "CLN-036", "For how many days have you been eating less?", [{"v": i, "label": str(i) if i < 7 else "7+"} for i in range(1, 8)], show_if={"eating": ["about_half", "about_quarter", "almost_nothing"]}),
        Q("swallow", "CLN-038", "Is swallowing difficult?", [{"v": "none", "label": "No"}, {"v": "solids", "label": "Solids"}, {"v": "liquids", "label": "Liquids too"}], show_if={"eating": ["about_half", "about_quarter", "almost_nothing"]}),
        Q("swelling", "CLN-085", "Is your tummy swollen?", [{"v": "none", "label": "No"}, {"v": "some", "label": "A little"}, {"v": "worse", "label": "Worse than yesterday"}], show_if={"eating": ["about_half", "about_quarter", "almost_nothing"]}),
        Q("food_access", "CLN-042", "Can you get or afford the food you were advised?", [{"v": "no_problem", "label": "Yes"}, {"v": "sometimes", "label": "Sometimes not"}, {"v": "often", "label": "Often not"}], show_if={"eating": ["about_half", "about_quarter", "almost_nothing"]}),
    ]
    # ---- one symptom screen ("Any of these today?") – detail follow-ups appear only for ticked boxes.
    # Keeps a well patient at ≤8 taps (TST target) while every CLN item stays answerable.
    sym = []
    if ep.status in ("home", "postop"):
        sym += [{"v": "wound", "label": "Wound red, leaking or opening"}, {"v": "leg", "label": "One leg swollen or painful"}]
    if "PTH-003" in mods:
        sym += [{"v": "stoma_change", "label": "Stoma looks pale, darker or black"}, {"v": "dizzy", "label": "Dizzy when I stand"}]
    if mods & {"PTH-005", "PTH-006", "PTH-007", "PTH-008", "PTH-004"} or ep.status == "home":
        sym.append({"v": "urine", "label": "Problem passing urine"})
    if mods & {"PTH-007", "PTH-008"}:
        sym.append({"v": "urine_leak", "label": "Blood in urine or fluid leaking from wound/drain"})
    sym.append({"v": "fluids_problem", "label": "Cannot keep fluids down"})
    sym.append({"v": "nausea", "label": "Feeling sick (nausea)"})
    sym.append({"v": "fever", "label": "Fever or chills"})
    if ep.status in ("home", "postop"):
        sym.append({"v": "not_moving", "label": "Could not get out of bed or walk today"})
    items.append(Q("symptoms", None, "Any of these today? Tick all that apply.", sym + [{"v": "none", "label": "None of these"}], "multi",
                   why="Ticking one opens a short follow-up question."))
    on = lambda v: {"symptoms": [v]}  # noqa: E731 – show_if: multi answer contains v
    items.append(Q("fluids", "CLN-037", "Can you keep fluids down?", [{"v": "some", "label": "Some"}, {"v": "no", "label": "No"}], show_if=on("fluids_problem")))
    items.append(Q("vomit", "CLN-040", "How many times have you vomited in the last 24 hours?", [{"v": i, "label": str(i) if i < 5 else "5+"} for i in range(0, 6)], show_if=on("fluids_problem")))
    items.append(Q("nausea", "CLN-039", "How bad is the sick feeling?", [{"v": "mild", "label": "Mild"}, {"v": "moderate", "label": "Moderate"}, {"v": "severe", "label": "Severe"}], show_if=on("nausea")))
    items.append(Q("temp", "CLN-096", "If you have a thermometer, what is your temperature? (°C)", [], "decimal", show_if=on("fever"),
                   why="No thermometer? Tap Next – your team will still see that you have fever or chills."))
    if ep.status in ("home", "postop"):
        items.append(Q("wound", "CLN-095", "Your wound: what is new?", [{"v": "redness", "label": "Red"}, {"v": "spreading_redness", "label": "Redness spreading"},
                       {"v": "pus", "label": "Pus/leaking"}, {"v": "opening", "label": "Opening"}], "multi", show_if=on("wound")))
    if "PTH-003" in mods:
        items.append(Q("stoma_colour", "CLN-087", "What colour is the stoma?", [{"v": "pink", "label": "Pink/red"}, {"v": "pale", "label": "Pale"}, {"v": "dusky", "label": "Dark purple"}, {"v": "black", "label": "Black"}], show_if=on("stoma_change")))
        items.append(Q("stoma_ml", "CLN-086", "Stoma: how much came out in 24 hours? (mL)", [], "number"))
    if any(o["v"] == "urine" for o in sym):
        items.append(Q("urine", "CLN-092", "Passing urine:", [{"v": "difficulty", "label": "With difficulty"}, {"v": "not_at_all", "label": "Not at all"}], show_if=on("urine")))
    if any(o["v"] == "urine_leak" for o in sym):
        items.append(Q("urine_leak", "CLN-093", "How much blood or leaking?", [{"v": "some", "label": "Some"}, {"v": "a_lot", "label": "A lot"}], show_if=on("urine_leak")))
    if now.weekday() == 0:
        items.append(Q("support", "CLN-075", "Would you like to talk to someone about how you are feeling?", [{"v": "no", "label": "No"}, {"v": "yes", "label": "Yes"}, {"v": "not_now", "label": "Not now"}]))
    # free-text "need" is offered on the send screen (no extra tap)
    return items


def submit_checkin(db, ep, answers: dict, actor, answered_by: str, channel: str = "app", now=None, idem: str | None = None):
    now = now or datetime.now(timezone.utc)
    ck = m.CheckIn(episode_id=ep.id, scheduled_for=now, status="completed", channel=channel, answered_by=answered_by, answers=answers, completed_at=now)
    db.add(ck)
    db.flush()
    src = "caregiver" if answered_by == "caregiver" else "patient"
    def rec(cln, val, **extra):
        record(db, ep, cln, {"v": val, **extra}, source=src, actor=actor, collected_at=now, idempotency_key=f"{idem}:{cln}" if idem else None)
    if isinstance(answers.get("symptoms"), list):
        # Explicit negatives: the patient saw an option on the symptom screen and did not tick it.
        ticked = set(answers["symptoms"])
        offered = {o["v"] for it in checkin_items(db, ep, now) if it["id"] == "symptoms" for o in it["options"]}
        neg = {"fluids_problem": ("fluids", "yes"), "leg": ("leg", "no"), "stoma_change": ("stoma_colour", "pink"),
               "urine": ("urine", "normally"), "urine_leak": ("urine_leak", "none"), "nausea": ("nausea", "none"), "wound": ("wound", ["none"])}
        derived = {}
        for opt, (key, val) in neg.items():
            if opt in offered and opt not in ticked and answers.get(key) in (None, ""):
                derived[key] = val
        if "leg" in ticked:
            derived["leg"] = "yes"
        if "dizzy" in ticked:
            derived["dizzy"] = "yes"
        answers = {**answers, **derived}
        ck.answers = answers
    if answers.get("redflag") == "yes":
        rec("CLN-097", "yes", gate="combined red-flag question")
    elif "redflag" in answers:
        rec("CLN-097", "no")
    simple = {"pain": "CLN-081", "pain_trend": "CLN-082", "eating": "CLN-034", "fluids": "CLN-037", "eat_days": "CLN-036", "vomit": "CLN-040", "nausea": "CLN-039",
              "swallow": "CLN-038", "swelling": "CLN-085", "food_access": "CLN-042", "leg": "CLN-098", "stoma_colour": "CLN-087",
              "urine": "CLN-092", "urine_leak": "CLN-093", "support": "CLN-075"}
    for k, cln in simple.items():
        if answers.get(k) not in (None, ""):
            rec(cln, answers[k])
    if "fever" in (answers.get("symptoms") or []) or answers.get("temp") not in (None, ""):
        raw = answers.get("temp")
        try:
            v = float(raw) if raw not in (None, "") else None
        except (TypeError, ValueError):
            raise HTTPException(422, "Temperature must be a number in °C, for example 37.5")
        record(db, ep, "CLN-096", {"v": v, "fever_or_chills": "fever" in (answers.get("symptoms") or []), "no_thermometer": v is None},
               source=src, actor=actor, collected_at=now)
    if answers.get("wound") is not None:
        w = answers["wound"] if isinstance(answers["wound"], list) else [answers["wound"]]
        record(db, ep, "CLN-095", {"v": None, "findings": [x for x in w if x != "none"]}, source=src, actor=actor, collected_at=now)
    if answers.get("stoma_ml") not in (None, ""):
        prev = Facts(db, ep, now).latest("CLN-086")
        ml = int(answers["stoma_ml"])
        record(db, ep, "CLN-086", {"v": ml, "ml": ml, "dizzy": answers.get("dizzy") == "yes", "increased": bool(prev and prev.value.get("ml") is not None and ml > prev.value["ml"])},
               source=src, actor=actor, collected_at=now)
    if answers.get("need"):
        db.add(m.Question(episode_id=ep.id, kind="question", text=str(answers["need"])[:2000], asked_by=src, assigned_role="coordinator"))
    if answers.get("redflag") == "yes":
        _emergency_task(db, ep, ck)
    audit(db, actor, "create", "checkin", ck.id, ep.person_id, {"channel": channel})
    return ck


# ------------------------------------------------------------------ what the patient reported, for staff
# These helpers only repeat and route what the patient said. They contain no thresholds, scores or diagnoses.
ANSWER_LABEL = {"redflag": "Emergency sign (breathlessness, chest pain, fainting, heavy bleeding or confusion)", "overall": "Overall vs yesterday",
                "pain": "Pain (0–10)", "pain_trend": "Pain vs yesterday", "eating": "Eating vs usual", "eat_days": "Days eating less", "swallow": "Difficulty swallowing",
                "swelling": "Tummy swelling", "food_access": "Difficulty getting advised food", "symptoms": "Symptoms ticked", "fluids": "Keeping fluids down",
                "vomit": "Vomiting episodes in 24 h", "nausea": "Nausea", "temp": "Temperature (°C)", "wound": "Wound", "leg": "Leg swollen or painful",
                "stoma_colour": "Stoma colour", "stoma_ml": "Stoma output (mL/24 h)", "dizzy": "Dizzy on standing", "urine": "Passing urine",
                "urine_leak": "Blood in urine or leak", "support": "Wants to talk to someone", "need": "Needs help with"}
SYMPTOM_LABEL = {"wound": "wound problem", "leg": "leg swelling/pain", "stoma_change": "stoma colour change", "dizzy": "dizzy on standing", "urine": "problem passing urine",
                 "urine_leak": "blood in urine or leak", "fluids_problem": "cannot keep fluids down", "nausea": "nausea", "fever": "fever or chills",
                 "not_moving": "not out of bed", "none": "none of these"}


def readable_answers(answers: dict | None) -> list[dict]:
    def text(k, v):
        if k == "symptoms" and isinstance(v, list):
            return ", ".join(SYMPTOM_LABEL.get(x, str(x)) for x in v) or "none ticked"
        return ", ".join(map(str, v)) if isinstance(v, list) else str(v).replace("_", " ")
    a = answers or {}
    return [{"key": k, "label": lbl, "value": text(k, a[k])} for k, lbl in ANSWER_LABEL.items() if a.get(k) not in (None, "")]


def worklist_status(db, ep: m.Episode) -> dict:
    ck = db.execute(select(m.CheckIn).where(m.CheckIn.episode_id == ep.id, m.CheckIn.status == "completed")
                    .order_by(m.CheckIn.completed_at.desc())).scalars().first()
    a = (ck.answers or {}) if ck else {}
    symptoms = [SYMPTOM_LABEL.get(x, str(x)) for x in (a.get("symptoms") or []) if x != "none"]
    urgent = db.query(m.Question).filter(m.Question.episode_id == ep.id, m.Question.status == "open", m.Question.urgent.is_(True)).count()
    alerts = dict(db.execute(select(m.Alert.tier, func.count()).where(m.Alert.episode_id == ep.id, m.Alert.state != "closed",
                                                                      m.Alert.tier.in_(["RED", "AMBER"])).group_by(m.Alert.tier)).all())
    # Stays until a named person completes the task: a later "no" check-in does not clear it.
    emergency = db.execute(select(m.Task.id).where(m.Task.episode_id == ep.id, m.Task.source == REDFLAG_SOURCE, m.Task.status == "open")).first() is not None
    why = []
    if emergency:
        why.append("Answered YES to the emergency question – follow-up not yet recorded")
    for tier in ("RED", "AMBER"):
        if alerts.get(tier):
            why.append(f"{alerts[tier]} open {tier} alert{'s' if alerts[tier] > 1 else ''}")
    if urgent:
        why.append(f"{urgent} urgent question{'s' if urgent > 1 else ''} open")
    if a.get("overall") == "worse":
        why.append("Feels worse than yesterday")
    if symptoms:
        why.append("Reported: " + ", ".join(symptoms))
    return {"last_checkin": {"at": ck.completed_at, "by": ck.answered_by} if ck else None, "emergency_open": emergency, "attention": why}


def preparation_status(db, ep: m.Episode, f: Facts) -> dict:
    from app.api.people import has_consent
    items = [i for i in db.execute(select(m.EducationItem).where(m.EducationItem.language == "en", m.EducationItem.status != "retired")).scalars()
             if not i.modules or set(i.modules) & f.modules]
    done = {e.edu_id for e in f.rows(m.EducationProgress) if e.completed_at}
    pre = [i for i in items if i.phase.lower().startswith(("pre-op", "enrol"))]
    return {"monitoring_consent": has_consent(db, ep.person_id), "planned_procedure_recorded": any(p.kind == "planned" for p in f.rows(m.Procedure)),
            "lessons": [{"edu_id": i.edu_id, "topic": i.topic, "done": i.edu_id in done} for i in sorted(pre, key=lambda x: x.edu_id)],
            "medicines_listed": len(f.rows(m.Medication))}


REDFLAG_SOURCE = "CHECKIN-REDFLAG"


def _emergency_task(db, ep: m.Episode, ck: m.CheckIn) -> None:
    """Never let a "yes" to the emergency question go unseen because no rule has been approved yet. Added in the SAME
    transaction as the check-in: either both are saved or neither is, so a retry can never lose the task."""
    db.add(m.Task(episode_id=ep.id, source=REDFLAG_SOURCE, detail=ck.id, owner_role="nurse",
                  title="Patient answered YES to the emergency question and was told to call 112 – contact the patient now"))
    audit(db, "system", "create", "task", ck.id, ep.person_id, {"source": REDFLAG_SOURCE})


def link_emergency_alert(db, ck: m.CheckIn, res: dict) -> None:
    """If an approved rule raised a RED alert (which has a timer and escalation), that alert replaces the plain task."""
    red = next((c for c in res["created"] if c.get("tier") == "RED"), None)
    if red:
        for t in db.execute(select(m.Task).where(m.Task.source == REDFLAG_SOURCE, m.Task.detail == ck.id, m.Task.status == "open")).scalars():
            t.status, t.outcome = "done", f"Carried by RED alert {red['alt']}"
        db.commit()


# ------------------------------------------------------------------ discharge checklist (RUL-044/045)
HIGH_RISK_TOPICS = ["EDU-014", "EDU-015"]  # medicines; warning signs and whom to call


def discharge_checklist(db, ep: m.Episode) -> list[dict]:
    f = Facts(db, ep)
    items = []
    def add(key, label, ok, owner, rule, detail=""):
        ov = db.execute(select(m.DischargeOverride).where(m.DischargeOverride.episode_id == ep.id, m.DischargeOverride.item == key)).scalars().first()
        items.append({"key": key, "label": label, "complete": bool(ok), "owner": owner, "rule": rule, "detail": detail,
                      "override": {"reason": ov.reason, "by": ov.by} if ov else None})
    meds = f.rows(m.Medication, m.Medication.list_type == "discharge")
    add("medicines", "Discharge medicines reconciled (changes vs pre-admission list)", f.val("CLN-107") in (True, "yes") and meds, "pharmacist", "RUL-044")
    tb = {e.edu_id: e.teach_back_result for e in f.rows(m.EducationProgress)}
    for t in HIGH_RISK_TOPICS:
        add(f"teachback_{t}", f"Teach-back clear: {t}", tb.get(t) == "clear", "nurse", "RUL-044", tb.get(t) or "not assessed")
    for d in f.rows(m.Device):
        if d.removed_at is None:
            comp = [c for c in f.rows(m.Competency) if c.task.lower().startswith(d.type.lower())]
            add(f"competency_{d.id}", f"Show-me competency: {d.type}", comp and comp[-1].result == "yes", "nurse", "RUL-045", comp[-1].result if comp else "not demonstrated")
            add(f"device_{d.id}", f"{d.type}: removal date and owner recorded", d.planned_removal and d.owner_role, "resident", "RUL-033")
    if "PTH-003" in f.modules:
        comp = [c for c in f.rows(m.Competency) if c.task.lower().startswith("stoma")]
        add("competency_stoma", "Show-me competency: stoma care", comp and comp[-1].result == "yes", "stoma nurse", "RUL-045", comp[-1].result if comp else "not demonstrated")
    add("vte_plan", "VTE prophylaxis plan and duration documented", f.latest("CLN-072") is not None, "surgeon", "RUL-042/043")
    add("followup", "Follow-up appointment booked", bool(f.rows(m.FollowUp)), "coordinator", "RUL-059")
    pend = f.rows(m.PendingResult)
    add("pending_owner", "Pending results have a named owner", all(p.owner_role for p in pend), "resident", "RUL-059", f"{len(pend)} pending")
    return items
