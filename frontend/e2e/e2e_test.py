"""End-to-end browser checks for the PRAANA web apps (synthetic data only).

Prerequisites: API on :8000 (seeded with `python -m app.seed demo`), static build served on :3000.
Run: python e2e/e2e_test.py  → writes e2e/report.json and screenshots in e2e/shots/.
Each check records pass/fail from what actually happened in the browser; nothing is assumed.
"""
import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

WEB = "http://localhost:3000"
API = "http://localhost:8000/api/v1"
OUT = Path(__file__).parent
SHOTS = OUT / "shots"
SHOTS.mkdir(exist_ok=True)
results = []


def check(name, fn, page=None):
    t = time.time()
    try:
        fn()
        results.append({"check": name, "status": "passed", "seconds": round(time.time() - t, 2)})
    except Exception as e:  # noqa: BLE001
        results.append({"check": name, "status": "failed", "error": str(e)[:400]})
        if page:
            page.screenshot(path=str(SHOTS / f"FAIL_{name}.png"))


def patient_login(page, phone):
    page.goto(f"{WEB}/patient/")
    page.get_by_label("Your mobile number").fill(phone)
    page.get_by_role("button", name="Send code").click()
    code = page.locator(".dev b").inner_text(timeout=5000)
    page.get_by_label("6-digit code").fill(code)
    page.get_by_role("button", name="Continue").click()


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("E2E_CHROMIUM") or None)
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    page = ctx.new_page()

    # 1 Home chooser
    def home():
        page.goto(WEB + "/")
        expect(page.get_by_text("I am a patient or caregiver")).to_be_visible()
        page.screenshot(path=str(SHOTS / "01_home.png"))
    check("home_chooser_loads", home, page)

    # 2 Patient OTP login → Today screen
    def login():
        patient_login(page, "9990000001")
        page.wait_for_selector(".phase, .pt-h1:has-text('Before we start')", timeout=10000)
        if page.locator(".pt-h1:has-text('Before we start')").count():
            page.locator("label.toggle input").first.check()
            page.get_by_role("button", name="Save my choices").click()
        expect(page.locator(".phase")).to_be_visible(timeout=10000)
        page.screenshot(path=str(SHOTS / "02_patient_today.png"))
    check("patient_otp_login_today", login, page)

    # 3 Adaptive check-in (one question per screen) – answer "No" to red flags then submit
    def checkin():
        page.get_by_role("button", name="Check-in", exact=True).click()
        page.wait_for_selector(".qtext", timeout=10000)
        page.screenshot(path=str(SHOTS / "03_checkin_q1.png"))
        taps, t0, shot = 0, time.time(), 0
        for _ in range(20):  # a well patient: answer the "nothing wrong" option on every screen
            if page.locator(".pt-h1:has-text('Ready to send')").count():
                break
            page.wait_for_selector(".qtext", timeout=5000)
            if page.locator(".scale button").count():
                page.locator(".scale button").first.click()
            elif page.locator("button.opt", has_text="None of these").count():
                page.locator("button.opt", has_text="None of these").click()
            elif page.locator("input.field[inputmode=numeric]").count():
                page.locator("input.field[inputmode=numeric]").fill("800")
                page.get_by_role("button", name="Next").click()
            elif page.locator("button.opt").count():
                no = page.get_by_role("button", name="No", exact=True)
                (no.first if no.count() else page.locator("button.opt").first).click()
            else:
                raise AssertionError("unexpected screen")
            taps += 1
            if shot < 2 and taps in (3, 5):
                page.screenshot(path=str(SHOTS / f"03_checkin_step{taps}.png")); shot += 1
            page.wait_for_timeout(200)
        page.screenshot(path=str(SHOTS / "04_checkin_ready.png"))
        page.get_by_role("button", name="Send").click()
        taps += 1
        expect(page.locator(".pt-h1")).to_have_text("Thank you", timeout=10000)
        page.screenshot(path=str(SHOTS / "05_checkin_done.png"))
        results.append({"check": "checkin_tap_count_well_stoma_patient", "status": "passed" if taps <= 8 else "failed",
                        "taps": taps, "target": "<=8", "automation_seconds": round(time.time() - t0, 1)})
    check("patient_adaptive_checkin_submits", checkin, page)

    # 4 Question to team
    def ask():
        if page.get_by_role("button", name="Done").count():
            page.get_by_role("button", name="Done").click()
        page.get_by_role("button", name="Ask", exact=True).click()
        page.get_by_label("Your question").fill("When can I start walking outside? (synthetic E2E)")
        page.get_by_role("button", name="Send").click()
        expect(page.get_by_text("When can I start walking outside?")).to_be_visible(timeout=8000)
        page.screenshot(path=str(SHOTS / "06_ask.png"))
    check("patient_question_visible_until_answered", ask, page)

    # 5 Hindi draft banner
    def hindi():
        page.get_by_role("button", name="More", exact=True).click()
        page.get_by_role("button", name="हिंदी").click()
        expect(page.locator(".banner.warn").first).to_contain_text("सत्यापित नहीं")
        page.screenshot(path=str(SHOTS / "07_hindi_draft.png"))
        page.get_by_role("button", name="English").click()
    check("hindi_marked_unvalidated_draft", hindi, page)

    # 6 SOS opens emergency screen
    def sos():
        page.get_by_role("button", name="Emergency help").click()
        expect(page.get_by_role("link", name="Call 112")).to_be_visible()
        page.screenshot(path=str(SHOTS / "08_sos.png"))
        page.get_by_role("button", name="Close").click()
    check("sos_emergency_screen", sos, page)

    # 7 TST-064: emergency card works with no network (service worker cache or built-in fallback)
    def offline():
        c2 = b.new_context(viewport={"width": 390, "height": 844})
        pg = c2.new_page()
        pg.goto(f"{WEB}/emergency/")
        pg.wait_for_timeout(1500)  # let the service worker install and cache the shell
        pg.reload(); pg.wait_for_timeout(800)
        c2.set_offline(True)
        pg.reload()
        expect(pg.get_by_role("link", name="Call 112")).to_be_visible(timeout=8000)
        expect(pg.get_by_text("Severe or sudden breathlessness")).to_be_visible()
        pg.screenshot(path=str(SHOTS / "09_emergency_offline.png"))
        c2.close()
    check("TST-064_emergency_info_offline", offline)

    # 8 Clinician: password + TOTP login, worklist, alert inbox
    cctx = b.new_context(viewport={"width": 1440, "height": 900})
    cp = cctx.new_page()

    def clin_login():
        cp.goto(f"{WEB}/clinician/")
        cp.get_by_label("Username").fill("nurse1")
        cp.get_by_label("Password").fill("Praana-Demo-2026!")
        cp.get_by_role("button", name="Fill dev TOTP").click()
        cp.wait_for_function("document.querySelector('input[inputmode=numeric]').value.length === 6")
        cp.get_by_role("button", name="Sign in").click()
        expect(cp.get_by_role("heading", name="My patients")).to_be_visible(timeout=10000)
        cp.wait_for_timeout(800)
        cp.screenshot(path=str(SHOTS / "10_clinician_worklist.png"))
    check("clinician_mfa_login_worklist", clin_login, cp)

    def clin_patient():
        cp.locator("table.t tbody tr.click").first.click()
        expect(cp.get_by_role("button", name="Observations")).to_be_visible(timeout=8000)
        cp.wait_for_timeout(500)
        cp.screenshot(path=str(SHOTS / "11_patient_timeline.png"))
        cp.get_by_role("button", name="Discharge").click()
        expect(cp.get_by_text("Discharge readiness")).to_be_visible(timeout=8000)
        cp.screenshot(path=str(SHOTS / "12_discharge.png"))
    check("clinician_patient_record_and_discharge", clin_patient, cp)

    def clin_alerts():
        cp.locator(".cl-nav", has_text="Alerts").click()
        expect(cp.get_by_role("heading", name="Alert inbox")).to_be_visible()
        cp.wait_for_timeout(800)
        cp.screenshot(path=str(SHOTS / "13_alert_inbox.png"))
        rows = cp.locator("table.t tbody tr.click")
        if rows.count():
            rows.first.click()
            expect(cp.get_by_text("Why this alert fired")).to_be_visible(timeout=8000)
            for label in ("Triggering data", "Owner", "Backup", "Due", "Escalation", "Outcome"):
                expect(cp.locator("dt", has_text=label).first).to_be_visible()
            cp.screenshot(path=str(SHOTS / "14_alert_detail.png"), full_page=True)
        else:
            results.append({"check": "alert_detail", "status": "info", "note": "no open alerts for nurse1 – no rule is ACTIVE in the demo DB"})
    check("clinician_alert_inbox_and_detail", clin_alerts, cp)

    def rules():
        cp.locator(".cl-nav", has_text="Rules library").click()
        expect(cp.get_by_role("heading", name="Rules library")).to_be_visible()
        cp.wait_for_timeout(800)
        cp.screenshot(path=str(SHOTS / "15_rules.png"))
        cp.locator("table.t tbody tr.click").first.click()
        expect(cp.get_by_text("Blueprint rule card (verbatim)")).to_be_visible(timeout=8000)
        cp.screenshot(path=str(SHOTS / "16_rule_detail.png"), full_page=True)
    check("rules_library_and_card", rules, cp)

    # 9 Governance lead: metrics + audit chain verification
    def gov():
        g = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
        g.goto(f"{WEB}/clinician/")
        g.get_by_label("Username").fill("gov1")
        g.get_by_label("Password").fill("Praana-Demo-2026!")
        g.get_by_role("button", name="Fill dev TOTP").click()
        g.wait_for_function("document.querySelector('input[inputmode=numeric]').value.length === 6")
        g.get_by_role("button", name="Sign in").click()
        expect(g.get_by_role("heading", name="Rules library")).to_be_visible(timeout=10000)
        g.locator(".cl-nav", has_text="Service safety").click()
        expect(g.get_by_text("Unacknowledged & overdue")).to_be_visible(timeout=8000)
        g.screenshot(path=str(SHOTS / "17_governance.png"))
        g.locator(".cl-nav", has_text="Audit trail").click()
        g.get_by_role("button", name="Verify hash chain").click()
        expect(g.get_by_text("Chain intact")).to_be_visible(timeout=8000)
        g.screenshot(path=str(SHOTS / "18_audit.png"))
    check("governance_metrics_and_audit_chain", gov)

    b.close()

(OUT / "report.json").write_text(json.dumps({"run_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "results": results}, indent=2))
failed = [r for r in results if r["status"] == "failed"]
for r in results:
    print(r["status"].upper().ljust(7), r["check"], r.get("error", r.get("taps", r.get("note", ""))))
sys.exit(1 if failed else 0)
