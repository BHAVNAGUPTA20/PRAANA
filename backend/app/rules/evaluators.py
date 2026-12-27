"""Deterministic evaluators for executable Blueprint rules.

Contract: evaluator(f: Facts, p: dict[str, value]) -> list[Finding]
- raise Incomplete([...]) when a required input is missing → evaluation state 'incomplete' (never 'normal'; RUL-072)
- return [] when the rule does not fire
- a Finding's `sig` de-duplicates repeated firings on the same data
Thresholds come ONLY from approved parameters `p` (LOCAL values) or guideline values declared in the catalogue.
"""
from datetime import timedelta

from app import models as m
from app.rules.facts import COLORECTAL, GYN, RECTAL, UPPER_GI, Incomplete


def F(title, trigger, sig, **kw):
    return {"title": title, "trigger": trigger, "sig": sig, **kw}


def _sig(*parts):
    return "|".join(str(x) for x in parts)


def _oid(o):
    return o.id if o else None


# ---------------- pathway
def rul_002(f, p):
    h = f.hours_since_surgery()
    if f.ep.surgery_date is None or h is None or f.procedure("actual"):
        return []
    if h >= p["missing_actual_hours"]:
        return [F("Actual procedure not recorded – post-op pathway unconfirmed", {"hours_since_surgery": round(h, 1)}, _sig("missing_actual", f.ep.id))]
    return []


# ---------------- nutrition
def rul_010(f, p):
    r = f.instrument("SCR-001")
    if not r:
        raise Incomplete(["SCR-001"])
    if not r.complete:
        raise Incomplete(r.result.get("missing", ["SCR-001 components"]))
    if r.total >= 3:
        c = r.result["components"]
        return [F(f"Nutritional risk screen positive (NRS-2002 = {int(r.total)}: status {c['nutritional_status']}, severity {c['disease_severity']}, age point {c['age_point']})",
                  {"SCR-001": r.total, **c}, _sig(r.id))]
    return []


def rul_011(f, p):
    crit = []
    wl = f.latest("CLN-033")
    if wl is not None and wl.value.get("window_months") in (None, 6) and float(wl.value["v"]) > p["weight_loss_cutoff_pct"]:
        crit.append(f"weight loss {wl.value['v']}% in 6 months")
    b = f.val("CLN-032")
    if b is not None and float(b) < p["bmi_cutoff"]:
        crit.append(f"BMI {b}")
    r = f.instrument("SCR-001")
    if r and r.complete and r.total >= p["nrs_cutoff"]:
        crit.append(f"NRS-2002 {int(r.total)}")
    alb = f.val("CLN-045")
    if alb is not None and float(alb) < p["albumin_cutoff"]:
        if f.latest("CLN-045").value.get("hepatic_renal_dysfunction"):
            pass  # exclusion (TST-014)
        else:
            crit.append(f"albumin {alb} g/L")
    if not crit and wl is None and b is None and r is None and alb is None:
        raise Incomplete(["CLN-033", "CLN-032", "SCR-001", "CLN-045"])
    if crit:
        return [F("ESPEN high metabolic risk – pre-op nutrition therapy assessment (Rec 20)", {"criteria": crit}, _sig("hmr", *sorted(crit)))]
    return []


def rul_012(f, p):
    out = []
    if f.val("CLN-046") in (True, "yes", "Yes"):
        out.append(F("No oral intake expected ≥5 days – start nutrition therapy (ESPEN Rec 9)", {"CLN-046": "yes"}, _sig("rec9a", _oid(f.latest("CLN-046")))))
    s = f.series("CLN-035")
    by_day = {}
    for o in s:
        by_day[o.collected_at.date()] = float(o.value["v"])
    days = sorted(by_day)
    run, best, prev = 0, 0, None
    for d in days:
        if by_day[d] < p["intake_pct"]:
            run = run + 1 if (prev is not None and (d - prev).days == 1 and run > 0) else 1
        else:
            run = 0
        prev = d
        best = max(best, run)
    run = best
    if run > p["days"]:
        out.append(F(f"Intake <{p['intake_pct']}% for {run} consecutive days (ESPEN Rec 9)", {"consecutive_days": run}, _sig("rec9b", days[-1])))
    return out


def rul_013(f, p):
    eat = f.val("CLN-034")
    if eat is None:
        raise Incomplete(["CLN-034"])
    if eat in ("about_half", "about_quarter", "almost_nothing"):
        d = f.val("CLN-036")
        if d is not None and int(d) >= p["reduced_days"]:
            return [F(f"Reduced eating for {d} days – dietitian review", {"CLN-034": eat, "CLN-036": d}, _sig("rul013", _oid(f.latest("CLN-036"))))]
    return []


def rul_014(f, p):
    if not (f.codes & COLORECTAL):
        return []
    pod = f.pod()
    if pod is None or f.ep.status not in ("postop", "admitted"):
        return []
    today = [o for o in f.series("CLN-035") if o.collected_at.date() == f.now.date()]
    out = []
    if pod >= 1 and not today:
        out.append(F("Daily intake not recorded today (ERAS colorectal 2025)", {"POD": pod}, _sig("intake_missing", f.now.date())))
    if pod >= 5 and today and float(today[-1].value["v"]) < p["insufficient_intake_pct"]:
        out.append(F("POD5 intake insufficient – specialised nutrition review", {"POD": pod, "intake_pct": today[-1].value["v"]}, _sig("pod5", f.now.date())))
    return out


# ---------------- function / anaesthesia
def rul_015(f, p):
    r = f.instrument("SCR-003")
    if not r:
        raise Incomplete(["SCR-003"])
    if r.complete and r.total >= p["ecog_threshold"]:
        return [F(f"ECOG {int(r.total)} – MDT review (local trigger)", {"ECOG": r.total}, _sig(r.id))]
    return []


def rul_016(f, p):
    r = f.instrument("SCR-004")
    out = []
    dts = f.days_to_surgery()
    if not r and dts is not None and dts <= p["asa_due_days_before_surgery"]:
        out.append(F("ASA not recorded before surgery – pre-anaesthesia assessment needed", {"days_to_surgery": round(dts, 1)}, _sig("asa_missing", f.ep.id)))
    if r and r.complete and r.total >= 3:
        out.append(F(f"ASA {r.result['label']} – document optimisation plan", {"ASA": r.result["label"]}, _sig(r.id)))
    return out


def rul_017(f, p):
    age = f.age
    if age is None:
        raise Incomplete(["CLN-003"])
    if age < p["age_cutoff"]:
        return []
    r = f.instrument("SCR-005")
    if not r:
        return [F("Clinical Frailty Scale not recorded (ESPEN Rec 8)", {"age": age}, _sig("cfs_missing", f.ep.id))]
    if r.total >= p["cfs_threshold"]:
        return [F(f"CFS {int(r.total)} – comprehensive review", {"CFS": r.total, "age": age}, _sig(r.id))]
    return []


def rul_018(f, p):
    r = f.instrument("SCR-006")
    if not r:
        raise Incomplete(["SCR-006"])
    out = []
    dep = r.result.get("dependent_in", [])
    if dep:
        out.append(F(f"Dependent in: {', '.join(dep)} – add to discharge support plan", {"dependent_in": dep}, _sig(r.id, "items")))
    if r.total is not None and r.total <= p["katz_total_review"]:
        out.append(F(f"Katz total {int(r.total)} – functional/discharge review", {"Katz": r.total}, _sig(r.id, "total")))
    return out


def rul_019(f, p):
    out = []
    falls = f.val("CLN-054")
    if falls is not None and int(falls) >= 1:
        out.append(F(f"{falls} fall(s) in 6 months – falls precautions and physiotherapy", {"CLN-054": falls}, _sig(_oid(f.latest("CLN-054")))))
    if f.val("CLN-056") == "no":
        out.append(F("Cannot climb one flight of stairs – anaesthesia review of functional capacity", {"CLN-056": "no"}, _sig(_oid(f.latest("CLN-056")))))
    return out


# ---------------- symptoms
def rul_020(f, p):
    fl, vom = f.latest("CLN-037"), f.latest("CLN-040")
    if fl is None and vom is None:
        raise Incomplete(["CLN-037", "CLN-040"])
    trig = {}
    if fl and fl.value["v"] == "no":
        trig["CLN-037"] = "cannot keep fluids down"
    if vom and int(vom.value["v"]) >= p["vomiting_episodes_24h"]:
        trig["CLN-040"] = vom.value["v"]
    if not trig:
        return []
    swelling = f.val("CLN-085") == "worse"
    title = "Cannot keep fluids down / repeated vomiting" + (" – possible obstruction/ileus: clinical assessment" if swelling else "")
    return [F(title, trig, _sig(_oid(fl), _oid(vom)))]


def rul_021(f, p):
    out = []
    sw, vom = f.latest("CLN-085"), f.latest("CLN-040")
    pain_worse = f.val("CLN-082") == "worse"
    if sw and sw.value["v"] == "worse" and (pain_worse or (vom and int(vom.value["v"]) >= 1)):
        out.append(F("Worsening abdominal swelling with pain or vomiting", {"CLN-085": "worse", "pain_worse": pain_worse, "CLN-040": vom.value["v"] if vom else None}, _sig(_oid(sw))))
    if f.codes & UPPER_GI and f.val("CLN-038") == "liquids":
        out.append(F("Upper GI: cannot swallow liquids", {"CLN-038": "liquids"}, _sig(_oid(f.latest("CLN-038")))))
    return out


def rul_022(f, p):
    hb = f.latest("CLN-060")
    if not hb:
        raise Incomplete(["CLN-060"])
    sex = (f.person.sex or "").lower()
    if sex not in ("female", "male"):
        raise Incomplete(["CLN-004 (sex needed for anaemia definition)"])
    thr = p["hb_threshold_female"] if sex == "female" else p["hb_threshold_male"]
    if float(hb.value["v"]) < thr:
        return [F(f"Haemoglobin {hb.value['v']} g/dL below local anaemia definition – cause and plan", {"CLN-060": hb.value["v"]}, _sig(hb.id))]
    return []


def rul_023(f, p):
    pain = f.latest("CLN-081")
    if not pain:
        raise Incomplete(["CLN-081"])
    trig = {}
    if int(pain.value["v"]) >= p["pain_rest_threshold"]:
        trig["pain"] = pain.value["v"]
    trend = [o.value["v"] for o in f.series("CLN-082")][-int(p["worse_checkins"]):]
    if len(trend) >= p["worse_checkins"] and all(t == "worse" for t in trend):
        trig["trend"] = "worse x" + str(len(trend))
    return [F("Pain worsening / above local threshold", trig, _sig(pain.id))] if trig else []


def rul_024(f, p):
    a = f.latest("CLN-063")
    if a and float(a.value["v"]) >= p["hba1c_threshold"]:
        return [F(f"HbA1c {a.value['v']}% – review (PRAANA never changes insulin)", {"CLN-063": a.value["v"]}, _sig(a.id))]
    return []


def rul_025(f, p):
    out = []
    cr = f.series("CLN-064")
    if len(cr) >= 2 and float(cr[-1].value["v"]) - float(cr[0].value["v"]) >= p["creatinine_rise"]:
        out.append(F("Creatinine rise from baseline", {"baseline": cr[0].value["v"], "latest": cr[-1].value["v"]}, _sig(cr[-1].id)))
    el = f.latest("CLN-065")
    if el:
        k, na = el.value.get("k"), el.value.get("na")
        if k is not None and not (p["k_low"] <= k <= p["k_high"]):
            out.append(F(f"Potassium {k} outside local range", {"k": k}, _sig(el.id, "k")))
        if na is not None and not (p["na_low"] <= na <= p["na_high"]):
            out.append(F(f"Sodium {na} outside local range", {"na": na}, _sig(el.id, "na")))
    return out


def rul_026(f, p):
    s = f.latest("CLN-066")
    if s and s.value["v"] == "current":
        return [F("Current smoker – offer cessation support", {"CLN-066": "current"}, _sig(s.id))]
    return []


def rul_027(f, p):
    a = f.latest("CLN-067")
    if a and a.value.get("positive") is True:
        if f.codes & GYN:
            advice = "stop 4–8 weeks before surgery (ERAS gynae-oncology 2026, strong – per source manual, verify DSC-006)"
        else:
            advice = "stop 4 weeks before surgery (ERAS colorectal 2025, weak recommendation, low evidence)"
        return [F(f"Alcohol screen positive ({p['screening_tool']}) – support/referral; advice: {advice}", {"CLN-067": a.value, "advice": advice}, _sig(a.id))]
    return []


def rul_028(f, p):
    a = f.latest("CLN-069")
    if a and a.value["v"] in (True, "yes") and not a.value.get("plan_documented"):
        return [F("Anticoagulant/antiplatelet without documented peri-operative plan", {"drug": a.value.get("drug")}, _sig(a.id))]
    return []


def rul_029(f, p):
    r = f.instrument("SCR-015")
    if r and r.complete and r.total >= p["stopbang_threshold"]:
        return [F(f"STOP-Bang {int(r.total)} – anaesthesia review", {"STOP-Bang": r.total}, _sig(r.id))]
    return []


# ---------------- devices / urinary
def rul_030(f, p):
    pr = f.procedure("actual")
    if not pr or (pr.urinary not in (None, "none")) or f.latest("CLN-089"):
        return []  # RUL-031 exclusion or already removed
    h = f.hours_since_surgery()
    if h is None:
        return []
    codes = set(pr.codes or [])
    mis = pr.approach in ("laparoscopic", "robotic")
    target = None
    if codes & GYN:
        target = p["gyn_mis_h"] if mis else p["gyn_open_h"]
    elif codes & RECTAL and mis:
        target = p["rectal_mis_h"]
    elif codes & COLORECTAL and mis and not pr.epidural:
        target = p["colon_mis_no_epidural_h"]
    elif not mis and pr.epidural:
        target = p["open_epidural_h"]
    if target is None:
        return []
    if h >= target - p["remind_before_h"]:
        return [F(f"Catheter removal target {target} h after surgery (reminder only – not an order)", {"target_h": target, "hours_since_surgery": round(h, 1)}, _sig("cath", f.ep.id))]
    return []


def rul_032(f, p):
    pr = f.procedure("actual")
    if not pr or pr.urinary in (None, "none"):
        return []
    if pr.urinary in ("cystotomy_repair", "partial_cystectomy"):
        msg = f"Urinary repair recorded – document catheter plan (minimum {p['min_catheter_days']} days)"
    else:
        msg = "Ureteric reconstruction/complex repair – consider 2–4 week drainage and imaging plan"
    if pr.prior_pelvic_rt == "yes":
        msg += "; prior pelvic radiotherapy"
    return [F(msg, {"urinary": pr.urinary, "prior_rt": pr.prior_pelvic_rt}, _sig(pr.id))]


def rul_033(f, p):
    out = []
    h = f.hours_since_surgery()
    if h is not None and f.ep.status in ("postop", "admitted") and not f.latest("CLN-083") and h >= p["flatus_hours"]:
        out.append(F("No flatus/stool recorded by expected milestone – resident review (no automatic diagnosis)", {"hours": round(h, 1)}, _sig("flatus", f.ep.id)))
    for d in f.rows(m.Device):
        if d.planned_removal and not d.removed_at and d.planned_removal < f.now:
            out.append(F(f"{d.type} removal overdue", {"device": d.type, "planned": d.planned_removal.isoformat()}, _sig("dev", d.id)))
    return out


def rul_034(f, p):
    if not (f.modules & {"PTH-003"}):
        return []
    o = f.latest("CLN-086")
    if not o:
        raise Incomplete(["CLN-086"])
    vol = o.value.get("ml")
    dizzy = o.value.get("dizzy") is True or f.val("CLN-092") == "difficulty"
    if vol is not None and vol >= p["high_output_ml"]:
        return [F(f"High stoma output {vol} mL/24 h", {"ml": vol, "dizzy": dizzy}, _sig(o.id))]
    if o.value.get("increased") and dizzy:
        return [F("Stoma output increased with dizziness/reduced urine", {"dizzy": True}, _sig(o.id, "sym"))]
    return []


def rul_035(f, p):
    o = f.latest("CLN-087")
    if o and o.value["v"] in ("dusky", "black"):
        return [F(f"Stoma colour {o.value['v']} – immediate surgical assessment", {"CLN-087": o.value["v"]}, _sig(o.id))]
    return []


def rul_036(f, p):
    s = f.series("CLN-084")
    days = sorted({o.collected_at.date() for o in s if int(o.value["v"]) <= 2})
    if len(days) >= p["constipation_days"]:
        return [F("Hard stools (Bristol 1–2) persisting – symptom follow-up", {"days": len(days)}, _sig("bristol", days[-1]))]
    return []


def rul_037(f, p):
    out = []
    vt, pvr = f.latest("CLN-090"), f.latest("CLN-091")
    if vt and vt.value["v"] == "failed":
        out.append(F("Voiding trial failed", {"CLN-090": "failed"}, _sig(vt.id)))
    if pvr and int(pvr.value["v"]) >= p["pvr_ml"]:
        out.append(F(f"PVR {pvr.value['v']} mL above local threshold", {"CLN-091": pvr.value["v"]}, _sig(pvr.id)))
    rem = f.latest("CLN-089")
    if rem and not vt and (f.now - rem.collected_at).total_seconds() / 3600 >= p["void_hours"]:
        out.append(F("No void recorded after catheter removal", {"hours": p["void_hours"]}, _sig(rem.id, "void")))
    return out


def rul_038(f, p):
    out = []
    u, h = f.latest("CLN-092"), f.latest("CLN-093")
    if u and u.value["v"] == "not_at_all":
        out.append(F("Not passing urine at home", {"CLN-092": "not_at_all"}, _sig(u.id)))
    if h and h.value["v"] in ("some", "a_lot"):
        out.append(F(f"New blood in urine / fluid leak ({h.value['v']})", {"CLN-093": h.value["v"]}, _sig(h.id)))
    return out


def rul_039(f, p):
    h = f.hours_since_surgery()
    if h is None or f.ep.status not in ("postop", "admitted"):
        return []
    mob = f.series("CLN-094")
    out = []
    if not mob and h >= p["first_mobilisation_hours"]:
        out.append(F("No mobilisation recorded within 24 h of surgery", {"hours": round(h, 1)}, _sig("mob0", f.ep.id)))
    if f.codes & COLORECTAL and f.pod() and f.pod() >= 1:
        today = [o for o in mob if o.collected_at.date() == f.now.date()]
        mins = sum(float(o.value.get("minutes", 0)) for o in today)
        if today and mins < p["daily_minutes_colorectal"] and f.now.hour >= 20:
            out.append(F(f"Out of bed {int(mins)} min today (< 3 h target)", {"minutes": mins}, _sig("mob", f.now.date())))
    return out


# ---------------- VTE
def rul_040(f, p):
    r = f.instrument("SCR-011")
    if (r is None or not r.complete) and f.ep.status == "preop":
        return [F("VTE risk assessment (Caprini) incomplete – never inferred as low risk", {}, _sig("caprini_incomplete", f.ep.id))]
    return []


def rul_041(f, p):
    r = f.instrument("SCR-011")
    if r and r.complete and not f.val("CLN-072"):
        ext = r.total >= p["extended_prompt_score"]
        return [F(f"Caprini {int(r.total)} ({r.result['version']}) – document prophylaxis plan" + ("; consider extended prophylaxis" if ext else ""), {"score": r.total, "factors": r.result["factors"]}, _sig(r.id))]
    return []


def rul_042(f, p):
    pr = f.procedure("actual")
    if pr and set(pr.codes or []) & GYN and pr.approach in ("open", "converted"):
        plan = f.latest("CLN-072")
        if not plan or int(plan.value.get("duration_days", 0)) < p["days"] and not plan.value.get("contraindication_reason"):
            return [F(f"Open gynae-oncology surgery – document {p['days']}-day VTE prophylaxis plan (blocking at discharge)", {"approach": pr.approach}, _sig(pr.id))]
    return []


def rul_043(f, p):
    r = f.instrument("SCR-011")
    if f.codes & COLORECTAL and r and r.complete and r.total >= p["at_risk_caprini"]:
        plan = f.latest("CLN-072")
        if not plan:
            return [F("At-risk colorectal patient – extended prophylaxis plan up to 4 weeks (or contraindication + mechanical plan)", {"Caprini": r.total}, _sig(r.id))]
        if plan.value.get("contraindication_reason") and not plan.value.get("mechanical_plan"):
            return [F("Bleeding contraindication recorded – mechanical alternative required", {}, _sig(plan.id))]
    return []


# ---------------- home red flags
def rul_046(f, p):
    w = f.latest("CLN-095")
    if not w:
        return []
    s = set(w.value.get("findings", []))
    fever = (f.val("CLN-096") is not None) or w.value.get("fever") is True
    if s & {"pus", "opening", "spreading_redness"} or ("redness" in s and fever):
        return [F("Concerning wound report – same-day review", {"findings": sorted(s)}, _sig(w.id))]
    return []


def rul_047(f, p):
    t = f.latest("CLN-096")
    if t and t.value.get("v") is not None and float(t.value["v"]) >= p["temp_c"]:
        return [F(f"Temperature {t.value['v']} °C at home", {"CLN-096": t.value["v"]}, _sig(t.id))]
    if t and t.value.get("no_thermometer") and t.value.get("chills") and t.value.get("feels_worse"):
        return [F("Feels feverish with chills and feeling worse (no thermometer)", t.value, _sig(t.id, "sym"))]
    return []


def rul_048(f, p):
    out = []
    for c, label in (("CLN-097", "breathlessness/chest pain/fainting"), ("CLN-099", "heavy bleeding"), ("CLN-100", "new confusion/drowsiness")):
        o = f.latest(c)
        if o and o.value["v"] in (True, "yes"):
            out.append(F(f"EMERGENCY red flag reported: {label}", {c: "yes"}, _sig(o.id)))
    return out


def rul_049(f, p):
    o = f.latest("CLN-098")
    if o and o.value["v"] in (True, "yes"):
        return [F("One-sided leg swelling/pain – urgent assessment", {"CLN-098": "yes"}, _sig(o.id))]
    return []


# ---------------- social / support
def rul_050(f, p):
    out = []
    t = f.latest("CLN-011")
    if t and int(t.value["v"]) >= p["travel_minutes"]:
        out.append(F(f"Travel time {t.value['v']} min – navigator logistics plan", {"CLN-011": t.value["v"]}, _sig(t.id)))
    a = f.latest("CLN-012")
    if a and a.value["v"] == "yes":
        out.append(F("Accommodation needed near hospital", {"CLN-012": "yes"}, _sig(a.id)))
    return out


def rul_051(f, p):
    out = []
    fin = f.latest("CLN-013")
    if fin and fin.value["v"] in ("some", "major"):
        out.append(F(f"Financial concern ({fin.value['v']}) – financial counselling referral", {"CLN-013": fin.value["v"]}, _sig(fin.id)))
    food = f.latest("CLN-042")
    if food and food.value["v"] in ("sometimes", "often"):
        out.append(F("Food access/affordability problem – social work + affordable food plan", {"CLN-042": food.value["v"]}, _sig(food.id)))
    return out


def rul_053(f, p):
    out = []
    for q in f.rows(m.Question, m.Question.status == "open"):
        hrs = (f.now - q.created_at).total_seconds() / 3600
        if hrs >= p["sla_hours"]:
            out.append(F(f"Question open {int(hrs)} h: “{q.text[:80]}”", {"question_id": q.id, "assigned_role": q.assigned_role}, _sig(q.id), owner_role=q.assigned_role))
    return out


SELF_HARM_TERMS = ["kill myself", "end my life", "suicide", "want to die", "self harm", "self-harm", "hurt myself", "no reason to live",
                   "marna chahta", "marna chahti", "jeena nahi", "aatmahatya", "khudkushi"]  # screening aid only – human review decides


def rul_054(f, p):
    out = []
    o = f.latest("CLN-075")
    if o and o.value["v"] == "yes":
        out.append(F("Patient requests emotional support", {"CLN-075": "yes"}, _sig(o.id)))
    texts = [(q.id, q.text) for q in f.rows(m.Question)] + ([("concern", f.ep.top_concern)] if f.ep.top_concern else [])
    for qid, t in texts:
        if any(term in t.lower() for term in SELF_HARM_TERMS):
            out.append(F("Possible self-harm language in free text – same-day human review (RUL-057 pathway)", {"source": qid}, _sig("sh", qid), tier="RED"))
    return out


def _screen(f, scr, p, name):
    r = f.instrument(scr)
    if not r or not r.complete:
        return []
    if r.total >= p["priority"]:
        return [F(f"{name} {int(r.total)} – priority review", {name: r.total}, _sig(r.id), tier="AMBER")]
    if r.total >= p["review"]:
        return [F(f"{name} {int(r.total)} – clinician review", {name: r.total}, _sig(r.id))]
    return []


def rul_055(f, p):
    return _screen(f, "SCR-007", p, "GAD-7")


def rul_056(f, p):
    return _screen(f, "SCR-008", p, "PHQ-9")


def rul_057(f, p):
    r = f.instrument("SCR-008")
    if r and r.items.get("q9") not in (None, 0):
        return [F("PHQ-9 item 9 positive – same-day human safety assessment", {"item9": r.items.get("q9"), "total": r.total}, _sig(r.id))]
    return []


def rul_058(f, p):
    if p["institution_adopts_news2"] is not True:
        return []
    r = f.instrument("SCR-010")
    if not r or not r.complete:
        return []
    t = r.total
    if t >= 7:
        return [F(f"NEWS2 {int(t)} – emergency response", {"NEWS2": t, "parts": r.result["parts"]}, _sig(r.id), tier="RED")]
    if t >= 5:
        return [F(f"NEWS2 {int(t)} – urgent response", {"NEWS2": t, "parts": r.result["parts"]}, _sig(r.id))]
    if r.result.get("any_single_3"):
        return [F("NEWS2 single parameter scored 3 – urgent ward-based review", {"NEWS2": t, "parts": r.result["parts"]}, _sig(r.id))]
    return []


def rul_059(f, p):
    out = []
    for pr in f.rows(m.PendingResult):
        if pr.communicated_at is None and pr.due_at < f.now:
            out.append(F(f"Pending result overdue: {pr.item}", {"due": pr.due_at.isoformat()}, _sig(pr.id), owner_role=pr.owner_role))
    if f.ep.status == "home" and not f.rows(m.FollowUp):
        out.append(F("Follow-up appointment not booked", {}, _sig("fu", f.ep.id), owner_role="coordinator"))
    return out


def rul_061(f, p):
    out = []
    for c in f.rows(m.CheckIn, m.CheckIn.status.in_(["scheduled", "missed"])):
        if (f.now - c.scheduled_for).total_seconds() / 3600 >= p["retry_hours"]:
            out.append(F("Check-in missed – retry by SMS/IVR then call (silence is not 'well')", {"scheduled_for": c.scheduled_for.isoformat()}, _sig(c.id)))
    return out


def rul_064(f, p):
    rs = f.instruments("SCR-009")
    rs = [r for r in rs if r.complete]
    if len(rs) >= 2 and rs[-2].total - rs[-1].total >= p["mcid"]:
        return [F(f"QoR-15 fell {int(rs[-2].total - rs[-1].total)} points", {"prev": rs[-2].total, "latest": rs[-1].total}, _sig(rs[-1].id))]
    return []


def rul_065(f, p):
    out = []
    for o in f.rows(m.Outcome, m.Outcome.type == "complication"):
        if o.clavien_dindo in ("IIIa", "IIIb", "IVa", "IVb", "V"):
            out.append(F(f"Clavien–Dindo {o.clavien_dindo} – governance review" + (" (mortality review)" if o.clavien_dindo == "V" else ""), {"grade": o.clavien_dindo}, _sig(o.id), owner_role="governance_lead"))
    return out


def rul_067(f, p):
    exp = f.latest("CLN-035")
    low = exp is not None and exp.value.get("expected_next7_below50") is True
    upper = bool(f.codes & UPPER_GI) and exp is not None and float(exp.value["v"]) < 50
    mal = f.val("CLN-044") in (True,)
    if f.ep.status in ("postop", "admitted") and (low or upper or mal):
        return [F("Assess early enteral nutrition within 24 h (ESPEN Rec 28)", {"expected_low": low, "upper_gi": upper, "high_metabolic_risk": mal}, _sig("rec28", exp.id if exp else f.ep.id))]
    return []


def rul_068(f, p):
    if f.val("CLN-044") is True and f.val("CLN-026") in ("NG", "NJ", "jejunostomy", "PEG", "parenteral"):
        return [F("Refeeding risk – clinician-approved initiation and electrolyte monitoring plan (ESPEN Rec 31)", {}, _sig("refeed", f.ep.id))]
    return []


def rul_069(f, p):
    r = f.instrument("SCR-016")
    return [F(f"Apfel risk factors: {int(r.total)} – PONV prophylaxis checklist (no prescription)", {"Apfel": r.total}, _sig(r.id))] if r and r.complete else []


def rul_070(f, p):
    dts = f.days_to_surgery()
    if dts is None or dts > p["days_before_surgery"] or dts < 0:
        return []
    done = {e.edu_id for e in f.rows(m.EducationProgress) if e.completed_at}
    core = {"EDU-001", "EDU-003", "EDU-004"}
    left = sorted(core - done)
    return [F(f"{len(left)} core lesson(s) incomplete before surgery", {"incomplete": left}, _sig("edu", f.now.date()))] if left else []


EVALUATORS = {k: v for k, v in globals().items() if k.startswith("rul_")}
