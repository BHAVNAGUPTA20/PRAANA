"""Builds version-1 JSON definitions for all 65 Blueprint rules.

Each definition = the full Blueprint rule card (unchanged, from registers/blueprint_registers.json)
+ an implementation block describing HOW the software executes it
+ parameters that the institution must approve (LOCAL-PROTOCOL-REQUIRED values start as null).

Every rule is seeded as DRAFT. Nothing is ACTIVE until the governance workflow approves it
(DRAFT → REVIEWED → APPROVED → ACTIVE → RETIRED). Rules with a null local parameter cannot be activated.
"""
import json
from pathlib import Path

REG = Path(__file__).resolve().parents[3] / "registers" / "blueprint_registers.json"


def L(desc, unit=None):  # a LOCAL-PROTOCOL-REQUIRED parameter (value must be approved)
    return {"value": None, "local": True, "unit": unit, "description": desc}


def G(value, desc, unit=None, source=None):  # value fixed by the cited guideline/instrument
    return {"value": value, "local": False, "unit": unit, "description": desc, "source": source}


RESP = lambda: L("Response deadline for the generated alert/task (minutes) – set to match real staffing", "minutes")

# implementation status:
#   executable – deterministic evaluator in app/rules/evaluators.py
#   service    – enforced inside a service/API workflow (pointer given)
#   system     – platform behaviour (alert ladder, data guards)
IMPL = {
 "RUL-001": dict(status="service", where="services/pathway.py:activate_from_planned", output="activation"),
 "RUL-002": dict(status="service", where="services/pathway.py:activate_from_actual + evaluator rul_002 (missing actual)", output="task", evaluator="rul_002", alt="ALT-020",
                 params={"response_minutes": RESP(), "missing_actual_hours": G(24, "Actual procedure expected within 24 h of surgery (Blueprint proposal; still requires approval)", "hours")}),
 "RUL-010": dict(status="executable", evaluator="rul_010", output="task", alt="ALT-010", params={"response_minutes": RESP()}),
 "RUL-011": dict(status="executable", evaluator="rul_011", output="task", alt="ALT-011",
                 params={"response_minutes": RESP(), "weight_loss_cutoff_pct": L("ESPEN range >10–15% in 6 months – choose one value (DSC-004)", "%"),
                         "bmi_cutoff": G(18.5, "BMI <18.5", "kg/m2", "REF-001"), "nrs_cutoff": G(5, "NRS ≥5", None, "REF-001"), "albumin_cutoff": G(30, "Albumin <30 g/L", "g/L", "REF-001")}),
 "RUL-012": dict(status="executable", evaluator="rul_012", output="alert", alt="ALT-012", params={"response_minutes": RESP(), "intake_pct": G(50, "<50% of energy", "%", "REF-001 Rec 9"), "days": G(7, ">7 days", "days", "REF-001 Rec 9")}),
 "RUL-013": dict(status="executable", evaluator="rul_013", output="task", alt="ALT-013", params={"response_minutes": RESP(), "reduced_days": L("Days of patient-reported reduced intake before dietitian review", "days")}),
 "RUL-014": dict(status="executable", evaluator="rul_014", output="task", alt="ALT-013", params={"response_minutes": RESP(), "insufficient_intake_pct": L("Definition of 'insufficient' intake at POD5", "%")}),
 "RUL-015": dict(status="executable", evaluator="rul_015", output="task", alt="ALT-014", params={"response_minutes": RESP(), "ecog_threshold": {"value": 2, "local": True, "unit": None, "description": "Proposed PRAANA trigger ECOG ≥2 (class D – approval required)", "proposed": True}}),
 "RUL-016": dict(status="executable", evaluator="rul_016", output="task", alt="ALT-015", params={"response_minutes": RESP(), "asa_due_days_before_surgery": L("Days before surgery by which ASA must be recorded", "days")}),
 "RUL-017": dict(status="executable", evaluator="rul_017", output="task", alt="ALT-014", params={"response_minutes": RESP(), "age_cutoff": L("Age from which CFS is required (commonly 65)", "years"), "cfs_threshold": G(5, "CFS ≥5 living with frailty", None, "REF-008")}),
 "RUL-018": dict(status="executable", evaluator="rul_018", output="task", alt="ALT-016", params={"response_minutes": RESP(), "katz_total_review": L("Katz total at or below which functional review is triggered (commonly 4)")}),
 "RUL-019": dict(status="executable", evaluator="rul_019", output="task", alt="ALT-016", params={"response_minutes": RESP()}),
 "RUL-020": dict(status="executable", evaluator="rul_020", output="alert", alt="ALT-002", params={"response_minutes": RESP(), "vomiting_episodes_24h": L("Vomiting episodes in 24 h that trigger urgent review", "episodes")}),
 "RUL-021": dict(status="executable", evaluator="rul_021", output="alert", alt="ALT-002", params={"response_minutes": RESP()}),
 "RUL-022": dict(status="executable", evaluator="rul_022", output="task", alt="ALT-017", params={"response_minutes": RESP(), "hb_threshold_female": L("Anaemia definition – female", "g/dL"), "hb_threshold_male": L("Anaemia definition – male", "g/dL")}),
 "RUL-023": dict(status="executable", evaluator="rul_023", output="alert", alt="ALT-003", params={"response_minutes": RESP(), "pain_rest_threshold": L("Pain score at rest", "0-10"), "worse_checkins": L("Consecutive 'worse' trend answers", "check-ins")}),
 "RUL-024": dict(status="executable", evaluator="rul_024", output="task", alt="ALT-017", params={"response_minutes": RESP(), "hba1c_threshold": L("HbA1c review threshold", "%")}),
 "RUL-025": dict(status="executable", evaluator="rul_025", output="alert", alt="ALT-004", params={"response_minutes": RESP(), "creatinine_rise": L("Creatinine rise from baseline", "mg/dL"), "k_low": L("K low", "mmol/L"), "k_high": L("K high", "mmol/L"), "na_low": L("Na low", "mmol/L"), "na_high": L("Na high", "mmol/L")}),
 "RUL-026": dict(status="executable", evaluator="rul_026", output="task", alt=None, params={"response_minutes": RESP()}),
 "RUL-027": dict(status="executable", evaluator="rul_027", output="task", alt=None, params={"response_minutes": RESP(), "screening_tool": L("Alcohol screening tool and positive cut-off (e.g., AUDIT-C ≥ n)")}),
 "RUL-028": dict(status="executable", evaluator="rul_028", output="task", alt="ALT-017", params={"response_minutes": RESP()}),
 "RUL-029": dict(status="executable", evaluator="rul_029", output="task", alt="ALT-015", params={"response_minutes": RESP(), "stopbang_threshold": L("STOP-Bang score for anaesthesia review")}),
 "RUL-030": dict(status="executable", evaluator="rul_030", output="reminder", alt="ALT-021",
                 params={"response_minutes": RESP(), "colon_mis_no_epidural_h": G(24, "Colon MIS without epidural ≤24 h (strong)", "hours", "REF-002"),
                         "rectal_mis_h": G(48, "Rectal MIS without retention risk ≤48 h (weak)", "hours", "REF-002"),
                         "open_epidural_h": G(48, "Open with epidural – may remove after 2 days (weak)", "hours", "REF-002"),
                         "gyn_mis_h": G(12, "Gynae-onc MIS: same day (implemented as 12 h)", "hours", "REF-003"),
                         "gyn_open_h": G(24, "Gynae-onc laparotomy ≤POD1", "hours", "REF-003"), "remind_before_h": G(2, "Remind 2 h before target (Blueprint)", "hours")}),
 "RUL-031": dict(status="service", where="evaluators.rul_030 exclusion + rul_032 activation", output="activation"),
 "RUL-032": dict(status="executable", evaluator="rul_032", output="task", alt="ALT-020", params={"response_minutes": RESP(), "min_catheter_days": G(7, "≥7 days after cystotomy/partial cystectomy", "days", "REF-003")}),
 "RUL-033": dict(status="executable", evaluator="rul_033", output="task", alt="ALT-022", params={"response_minutes": RESP(), "flatus_hours": L("Hours by which flatus is expected (per procedure)", "hours")}),
 "RUL-034": dict(status="executable", evaluator="rul_034", output="alert", alt="ALT-005", params={"response_minutes": RESP(), "high_output_ml": L("High-output threshold", "mL/24 h")}),
 "RUL-035": dict(status="executable", evaluator="rul_035", output="alert", alt="ALT-006", params={"response_minutes": RESP()}),
 "RUL-036": dict(status="executable", evaluator="rul_036", output="task", alt=None, params={"response_minutes": RESP(), "constipation_days": L("Days of Bristol 1–2", "days")}),
 "RUL-037": dict(status="executable", evaluator="rul_037", output="alert", alt="ALT-007", params={"response_minutes": RESP(), "pvr_ml": L("PVR threshold (no universal value; DSC-009)", "mL"), "void_hours": L("Hours to first void after removal", "hours")}),
 "RUL-038": dict(status="executable", evaluator="rul_038", output="alert", alt="ALT-007", params={"response_minutes": RESP()}),
 "RUL-039": dict(status="executable", evaluator="rul_039", output="task", alt="ALT-016", params={"response_minutes": RESP(), "first_mobilisation_hours": G(24, "First mobilisation within 24 h", "hours", "REF-002; REF-003"), "daily_minutes_colorectal": G(180, "≥3 h/day from POD1 (colorectal)", "minutes", "REF-002")}),
 "RUL-040": dict(status="executable", evaluator="rul_040", output="task", alt="ALT-018", params={"response_minutes": RESP()}),
 "RUL-041": dict(status="executable", evaluator="rul_041", output="task", alt="ALT-018", params={"response_minutes": RESP(), "extended_prompt_score": G(5, "Caprini ≥5 → consider extended prophylaxis", None, "REF-014")}),
 "RUL-042": dict(status="executable", evaluator="rul_042", output="task", alt="ALT-018", params={"response_minutes": RESP(), "days": G(28, "28-day extended prophylaxis (per source manual; verify DSC-014)", "days", "REF-003")}),
 "RUL-043": dict(status="executable", evaluator="rul_043", output="task", alt="ALT-018", params={"response_minutes": RESP(), "at_risk_caprini": L("Local definition of 'at-risk' colorectal patient (Caprini score)")}),
 "RUL-044": dict(status="service", where="services/discharge.py:checklist", output="checklist"),
 "RUL-045": dict(status="service", where="services/discharge.py:checklist (competency items)", output="checklist"),
 "RUL-046": dict(status="executable", evaluator="rul_046", output="alert", alt="ALT-008", params={"response_minutes": RESP()}),
 "RUL-047": dict(status="executable", evaluator="rul_047", output="alert", alt="ALT-008", params={"response_minutes": RESP(), "temp_c": L("Home temperature threshold", "°C")}),
 "RUL-048": dict(status="executable", evaluator="rul_048", output="alert", alt="ALT-001", params={"response_minutes": RESP()}, always_show_patient_instruction=True),
 "RUL-049": dict(status="executable", evaluator="rul_049", output="alert", alt="ALT-002", params={"response_minutes": RESP()}),
 "RUL-050": dict(status="executable", evaluator="rul_050", output="task", alt="ALT-024", params={"response_minutes": RESP(), "travel_minutes": L("Travel time triggering navigator task", "minutes")}),
 "RUL-051": dict(status="executable", evaluator="rul_051", output="task", alt="ALT-024", params={"response_minutes": RESP()}),
 "RUL-052": dict(status="service", where="services/questions.py:create (top concern routing)", output="task", alt="ALT-025", params={"response_minutes": RESP()}),
 "RUL-053": dict(status="executable", evaluator="rul_053", output="alert", alt="ALT-025", params={"response_minutes": RESP(), "sla_hours": L("Hours a question may stay open before reminder", "hours")}),
 "RUL-054": dict(status="executable", evaluator="rul_054", output="task", alt="ALT-026", params={"response_minutes": RESP()}),
 "RUL-055": dict(status="executable", evaluator="rul_055", output="task", alt="ALT-026", params={"response_minutes": RESP(), "review": G(10, "GAD-7 ≥10", None, "REF-010"), "priority": G(15, "GAD-7 ≥15", None, "REF-010")}),
 "RUL-056": dict(status="executable", evaluator="rul_056", output="task", alt="ALT-026", params={"response_minutes": RESP(), "review": G(10, "PHQ-9 ≥10", None, "REF-011"), "priority": G(15, "PHQ-9 ≥15", None, "REF-011")}),
 "RUL-057": dict(status="executable", evaluator="rul_057", output="alert", alt="ALT-001", params={"response_minutes": RESP()}, always_show_patient_instruction=True),
 "RUL-058": dict(status="executable", evaluator="rul_058", output="alert", alt="ALT-009", params={"response_minutes": RESP(), "institution_adopts_news2": L("Institution confirms NEWS2 adoption for inpatients (true/false)")}),
 "RUL-059": dict(status="executable", evaluator="rul_059", output="task", alt="ALT-024", params={"response_minutes": RESP()}),
 "RUL-060": dict(status="service", where="services/registration.py (MRN/DOB match check)", output="task"),
 "RUL-061": dict(status="executable", evaluator="rul_061", output="alert", alt="ALT-019", params={"response_minutes": RESP(), "retry_hours": L("Hours after a missed check-in before SMS/IVR retry", "hours")}),
 "RUL-062": dict(status="service", where="services/checkins.py:channel_plan", output="configuration"),
 "RUL-063": dict(status="service", where="core/access.py + core/security.py (scope check, revocation)", output="enforcement"),
 "RUL-064": dict(status="executable", evaluator="rul_064", output="task", alt=None, params={"response_minutes": RESP(), "mcid": L("QoR-15 minimal clinically important decrease (protocol-defined)", "points")}),
 "RUL-065": dict(status="executable", evaluator="rul_065", output="task", alt=None, params={"response_minutes": RESP()}),
 "RUL-066": dict(status="service", where="api/episodes.py:readmission (same episode timeline)", output="linkage"),
 "RUL-067": dict(status="executable", evaluator="rul_067", output="task", alt="ALT-012", params={"response_minutes": RESP()}),
 "RUL-068": dict(status="executable", evaluator="rul_068", output="task", alt="ALT-012", params={"response_minutes": RESP()}),
 "RUL-069": dict(status="executable", evaluator="rul_069", output="display", alt=None),
 "RUL-070": dict(status="executable", evaluator="rul_070", output="task", alt=None, params={"response_minutes": RESP(), "days_before_surgery": L("Days before surgery by which core education must be complete", "days")}),
 "RUL-071": dict(status="system", where="services/alerts.py:run_escalations", output="escalation"),
 "RUL-072": dict(status="system", where="services/observations.py:validate (missing/invalid/duplicate/stale)", output="guard"),
}

# owner/backup/tier come from the Alert register; tasks without an ALT use the rule owner text
ALERT_TIER = {"RED": "RED", "AMBER": "AMBER", "BLUE": "BLUE", "GREY": "GREY"}


def _tier(alt_row):
    t = alt_row[2].upper()
    for k in ("RED", "AMBER", "BLUE", "GREY"):
        if t.startswith(k):
            return k
    return "BLUE"


ROLE_MAP = {"on-call nurse": "nurse", "ward nurse": "nurse", "nurse": "nurse", "resident": "resident", "dietitian": "dietitian",
            "surgeon": "surgeon", "operating surgeon": "surgeon", "anaesthesiologist": "anaesthesiologist", "physiotherapist": "physiotherapist",
            "pharmacist": "pharmacist", "navigator": "coordinator", "coordinator": "coordinator", "stoma nurse": "nurse",
            "designated clinician": "nurse", "on-call clinician": "resident", "surgical on-call": "surgeon", "discharge nurse": "nurse",
            "assigned role": "coordinator", "resident / device owner": "resident", "anaesthesia / mdt": "anaesthesiologist",
            "anaesthesia / surgeon": "anaesthesiologist", "surgeon + dietitian": "dietitian", "navigator / social worker / owner": "coordinator"}


def map_role(text: str | None, default="nurse"):
    if not text:
        return default
    t = text.lower().strip()
    if t in ROLE_MAP:
        return ROLE_MAP[t]
    for k, v in ROLE_MAP.items():
        if t.startswith(k):
            return v
    return default


def build_definitions():
    D = json.loads(REG.read_text())
    alts = {a[0]: a for a in D["ALT"]}
    defs = []
    for card in D["RULES"]:
        rid = card["id"]
        impl = dict(IMPL[rid])
        params = impl.pop("params", {})
        alt = impl.get("alt")
        if alt and alt in alts:
            a = alts[alt]
            impl.update(tier=_tier(a), owner_role=map_role(a[4]), backup_role=map_role(a[5], "resident"), alt_title=a[1])
        else:
            impl.update(tier="BLUE" if impl.get("output") not in ("display",) else "GREY", owner_role=map_role(card["owner"].split("/")[0].split("→")[0].split("(")[0]),
                        backup_role="resident")
        has_local = any(p.get("local") and p.get("value") is None for p in params.values())
        defs.append({
            "rule_id": rid, "name": card["name"], "evidence_class": card["cls"], "severity": card["sev"],
            "card": card,  # verbatim Blueprint fields
            "implementation": impl,
            "requires_local_values": has_local,
            "parameters": params,
        })
    return defs
