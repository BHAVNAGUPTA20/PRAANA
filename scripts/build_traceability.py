"""Generate the PRAANA traceability matrix: requirement → module/code → test → executed result.

Inputs : registers/blueprint_registers.json, backend code (introspected), docs/test-results.xml (pytest JUnit),
         frontend/e2e/report.json (Playwright run).
Output : docs/traceability/PRAANA_Traceability_Matrix.xlsx and .csv files.
Results are read from the executed-test reports only; a requirement with no executed test is shown as such.
"""
import csv
import inspect
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.rules.catalogue import IMPL  # noqa: E402
from app.rules.evaluators import EVALUATORS  # noqa: E402

REG = json.loads((ROOT / "registers/blueprint_registers.json").read_text())
OUT = ROOT / "docs/traceability"
OUT.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- executed results
junit = {}
for tc in ET.parse(ROOT / "docs/test-results.xml").getroot().iter("testcase"):
    name = tc.get("name")
    if tc.find("failure") is not None or tc.find("error") is not None:
        st = "FAILED"
    elif tc.find("skipped") is not None:
        st = "SKIPPED: " + (tc.find("skipped").get("message") or "")[:120]
    else:
        st = "PASSED"
    junit[f"{tc.get('classname')}::{name}"] = st
by_tst = {k.split("::")[1].replace("test_TST_", "TST-"): v for k, v in junit.items() if "::test_TST_" in k}
e2e = {}
rep = ROOT / "frontend/e2e/report.json"
if rep.exists():
    for r in json.loads(rep.read_text())["results"]:
        e2e[r["check"]] = r["status"].upper()


def loc(fn):
    f = Path(inspect.getsourcefile(fn)).relative_to(ROOT)
    return f"{f}:{inspect.getsourcelines(fn)[1]}"


# ---------------------------------------------------------------- module → code mapping (maintained by hand; reviewed)
MOD_MAP = {
    "MOD-001": ("Implemented", "backend/app/api/people.py (persons, notice, consents); api/auth.py; frontend Consent + Login", "TST-077, TST-078, TST-079, TST-080; test_engineering (OTP lockout, MFA)", "No HIS MRN lookup – identity check is MRN/DOB match only"),
    "MOD-002": ("Partial", "api/people.py PATCH /me/preferences; frontend lib/i18n.ts", "TST-096, TST-097", "Hindi UI strings are an unvalidated draft; clinical content English only"),
    "MOD-003": ("Implemented", "api/people.py caregivers; core/access.py scopes + token_version", "TST-081, TST-082", ""),
    "MOD-004": ("Implemented", "api/episodes.py questions (ask/route/answer); patient Ask tab; clinician Questions tab", "TST-087, TST-088", ""),
    "MOD-005": ("Implemented", "services/clinical.py activate_from_planned/actual; rules/facts.py", "TST-001…TST-005", ""),
    "MOD-006": ("Engine implemented; rules inactive", "rules/evaluators.py RUL-013…029", "see Rules sheet", "Local thresholds require governance approval"),
    "MOD-007": ("Engine implemented; rules inactive", "scoring/instruments.py nrs2002/bmi; evaluators RUL-010…012, 067, 068", "TST-010…TST-016", ""),
    "MOD-008": ("Engine implemented; rules inactive", "scoring ecog/cfs/katz; evaluators", "see Rules sheet", ""),
    "MOD-009": ("Engine implemented; rules inactive", "scoring gad7/phq9; evaluators RUL-053…055 (self-harm terms → RED)", "see Rules sheet", "PHQ-9 item 9 always surfaced"),
    "MOD-010": ("Partial", "api/episodes.py education + teach-back; seed EDU items (status draft)", "TST-091 area", "All education text is DRAFT pending clinical approval"),
    "MOD-011": ("Partial", "clinician Patient record (timeline, observations, instruments)", "e2e clinician_patient_record_and_discharge", "No dedicated ward board view"),
    "MOD-012": ("Implemented", "clinical.py PTH activation; check-in stoma items; evaluators RUL-030…043", "TST-006…TST-009, TST-030 area", ""),
    "MOD-013": ("Implemented", "clinical.py discharge_checklist; override (surgeon, audited)", "TST-044 area; e2e discharge", "PRAANA shows gaps; it never decides fitness"),
    "MOD-014": ("Implemented", "clinical.py checkin_items/submit_checkin; patient CheckIn (offline queue)", "test_checkin_tap_budget…; e2e checkin_tap_count", "≤8 taps verified for a well stoma patient"),
    "MOD-015": ("Implemented", "services/rules_engine.py lifecycle + evaluate_episode; rules/catalogue.py", "test_engineering lifecycle guards; all TST", ""),
    "MOD-016": ("Implemented", "services/alerts.py; api/governance.py alerts; clinician Alert inbox/detail", "test_engineering close rules; e2e alert detail", ""),
    "MOD-017": ("Partial", "clinician portal: worklist, alerts, tasks, governance", "e2e clinician_*", "Role-specific dashboards are filtered views, not separate designs"),
    "MOD-018": ("Implemented", "api/episodes.py pending-results, results (scope-gated), follow-ups", "TST-082", ""),
    "MOD-019": ("Partial", "api/episodes.py outcomes (Clavien–Dindo clinician-graded); qor15; EORTC stored unscored", "test_engineering scoring", "PROM schedules not automated; EORTC licence needed"),
    "MOD-020": ("Partial", "services/notify.py (console provider); api/governance.py IVR webhook", "test_engineering IVR secret + emergency", "No real SMS/IVR vendor connected"),
    "MOD-021": ("Not implemented", "—", "TST-105, TST-106 skipped", "AI features deliberately not built in MVP"),
    "MOD-022": ("Implemented (erasure manual)", "core/audit.py hash chain + DB trigger; rights requests; data-summary", "TST-099…TST-103; test_engineering audit", "Erasure is a logged request, not automated"),
    "MOD-023": ("Implemented", "api/governance.py rules lifecycle, metrics, staff admin; clinician Rules + Service safety", "e2e rules + governance", ""),
    "MOD-024": ("Not implemented", "—", "—", "No HIS/LIS/FHIR integration yet"),
}
DPDP_MAP = {
    "DPDP-001": ("Partial", "Per-purpose consent; observation writes need care_monitoring consent (people.has_consent)", "Legitimate-use path not modelled separately"),
    "DPDP-002": ("Partial", "Purpose catalogue (PURPOSES)", "Writes are not tagged with purpose_id"),
    "DPDP-003": ("Partial", "Layered notice endpoint + UI", "Notice text is a draft pending legal review"),
    "DPDP-004": ("Implemented", "Separate toggles per purpose; no bundling", ""),
    "DPDP-005": ("Implemented", "POST /consents/{purpose}/withdraw; cancels check-ins, creates team task", ""),
    "DPDP-006": ("Not applicable", "No consent manager used", ""),
    "DPDP-007": ("Implemented", "Validation, versioned corrections, staleness flag", ""),
    "DPDP-008": ("Organisational", "Field justification lives in the P register", "Not enforced in code"),
    "DPDP-009": ("Partial", "bcrypt, TOTP MFA, RBAC, care-team assignment, denial monitoring", "TLS/at-rest encryption are deployment duties; no Postgres RLS"),
    "DPDP-010": ("Implemented", "Append-only hash-chained audit with DB trigger", "Retention period is a policy decision"),
    "DPDP-011": ("Not implemented", "—", "Breach-notification process is organisational"),
    "DPDP-012": ("Partial", "Erasure request logged to DPO queue", "No automated erasure"),
    "DPDP-013": ("Partial", "Config placeholder", "DPO contact must be set"),
    "DPDP-014": ("Partial", "Grievance request type", "No SLA timers"),
    "DPDP-015": ("Implemented", "/me/data-summary incl. who viewed", ""),
    "DPDP-016": ("Partial", "Staff versioned correction; patient request logged", ""),
    "DPDP-017": ("Partial", "Nomination request logged", "No nominee account flow"),
    "DPDP-018": ("Organisational", "—", "Processor contracts"),
    "DPDP-019": ("Deployment", "—", "Hosting location decision"),
    "DPDP-020": ("Implemented (exclusion)", "Registration rejects age <18 (422)", "No parental-consent flow; children excluded"),
    "DPDP-021": ("Partial", "Assisted/guardian consent with witness", "Guardianship evidence not captured"),
    "DPDP-022": ("Organisational", "—", ""),
    "DPDP-023": ("Partial", "Research consent is a separate purpose", "No de-identified export"),
    "DPDP-024": ("Organisational", "—", ""),
    "DPDP-025": ("Organisational", "—", ""),
    "DPDP-026": ("Partial", "Logs exist", "CERT-In 6-hour process and 180-day retention are organisational"),
    "DPDP-027": ("Organisational", "—", "PIA required before go-live"),
    "DPDP-028": ("Organisational", "—", "Ethics approval required for any study"),
}

# ---------------------------------------------------------------- sheets
rules_rows = []
for r in REG["RULES"]:
    impl = IMPL.get(r["id"], {})
    ev = EVALUATORS.get(r["id"])
    tsts = [t.strip() for t in str(r.get("tst", "")).replace(",", ";").split(";") if t.strip().startswith("TST")]
    res = [f"{t}: {by_tst.get(t, 'not executed')}" for t in tsts]
    rules_rows.append([r["id"], r["name"], r["cls"], impl.get("status", "—"), loc(ev) if ev else ("services/rules_engine.py (service rule)" if impl.get("status") == "service" else "—"),
                       impl.get("alt") or "task", "; ".join(tsts) or "—", " | ".join(res) or "no linked test",
                       "Inactive until governance approves local values"])
tst_rows = []
for t in REG["TST"]:
    key = f"tests.test_register::test_TST_{t[0][4:]}"
    tst_rows.append([t[0], t[1], t[2], t[3], t[4], t[5], "backend/tests/test_register.py::test_TST_" + t[0][4:], by_tst.get(t[0], "not executed")])
mod_rows = [[m[0], m[1], *MOD_MAP.get(m[0], ("?", "", "", ""))] for m in REG["MOD"]]
dpdp_rows = [[d[0], d[1], *DPDP_MAP.get(d[0], ("?", "", ""))] for d in REG["DPDP"]]
eng_rows = [[k.split("::")[1], k.split("::")[0], v] for k, v in junit.items() if "test_register" not in k]
e2e_rows = [[k, v] for k, v in e2e.items()]

sheets = [
    ("Rules", ["Rule", "Name", "Evidence class", "Implementation", "Code location", "Output (ALT / task)", "Linked tests", "Executed result", "Runtime status"], rules_rows),
    ("Register tests", ["TST", "Rule", "Type", "Scenario", "Input", "Expected", "Test function", "Executed result"], tst_rows),
    ("Modules", ["MOD", "Module", "Status", "Code", "Tests", "Limitation"], mod_rows),
    ("DPDP", ["DPDP", "Requirement", "Status", "Implementation", "Gap / owner"], dpdp_rows),
    ("Engineering tests", ["Test", "File", "Executed result"], eng_rows),
    ("Browser E2E", ["Check", "Executed result"], e2e_rows),
]
wb = Workbook()
wb.remove(wb.active)
head = PatternFill("solid", fgColor="0F5257")
for name, cols, rows in sheets:
    ws = wb.create_sheet(name)
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = head
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name="Arial", size=10, color="B42318" if isinstance(c.value, str) and c.value.startswith("FAILED") else "000000")
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, _ in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = 14 if i == 1 else 34
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    with open(OUT / f"{name.replace(' ', '_').lower()}.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(rows)

summary = wb.create_sheet("Summary", 0)
cnt = lambda rows, idx, pre: sum(1 for r in rows if str(r[idx]).startswith(pre))  # noqa: E731
summary.append(["PRAANA traceability matrix – generated from executed test reports (synthetic data only)"])
summary.append([])
for label, val in [
    ("Register tests (TST) passed", cnt(tst_rows, 7, "PASSED")), ("Register tests skipped", cnt(tst_rows, 7, "SKIPPED")),
    ("Register tests failed", cnt(tst_rows, 7, "FAILED")), ("Register tests not executed", cnt(tst_rows, 7, "not executed")),
    ("Engineering tests passed", cnt(eng_rows, 2, "PASSED")), ("Engineering tests failed", cnt(eng_rows, 2, "FAILED")),
    ("Browser E2E checks passed", cnt(e2e_rows, 1, "PASSED")), ("Browser E2E checks failed", cnt(e2e_rows, 1, "FAILED")),
    ("Rules with an executable evaluator", sum(1 for r in rules_rows if r[3] == "executable")),
    ("Rules ACTIVE in a clinical deployment", "0 – none approved by governance"),
]:
    summary.append([label, val])
summary["A1"].font = Font(name="Arial", bold=True, size=13)
for row in summary.iter_rows(min_row=3):
    for c in row:
        c.font = Font(name="Arial", size=11)
summary.column_dimensions["A"].width = 48
summary.column_dimensions["B"].width = 34
wb.save(OUT / "PRAANA_Traceability_Matrix.xlsx")
print({r[0].value: r[1].value for r in summary.iter_rows(min_row=3) if r[0].value})
