"""Browser checks for the hosted-demo state. Run through production_state.sh. Synthetic data only."""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

WEB, API = "http://localhost:3000", "**/api/v1"
SHOTS = Path(os.environ.get("E2E_SHOTS", Path(__file__).parent / "shots"))
SHOTS.mkdir(parents=True, exist_ok=True)
failed = []


def check(name, fn, page):
    t = time.time()
    try:
        fn()
        print(f"PASS  {name}  ({time.time() - t:.1f}s)")
    except Exception as e:  # noqa: BLE001
        failed.append(name)
        page.screenshot(path=str(SHOTS / f"FAIL_{name}.png"))
        print(f"FAIL  {name}: {str(e)[:500]}")


def login(page, phone, invite=None):
    page.goto(f"{WEB}/patient/")
    page.get_by_label("Your mobile number").fill(phone)
    page.get_by_role("button", name="Send code").click()
    code = page.locator(".dev b").inner_text(timeout=8000)
    page.get_by_label("6-digit code").fill(code)
    if invite:
        page.get_by_text("I am a caregiver with an invitation").click()
        page.get_by_placeholder("Invitation code").fill(invite)
    page.get_by_role("button", name="Continue", exact=True).click()


def consent(page):
    expect(page.get_by_role("heading", name="Before we start")).to_be_visible(timeout=10000)
    page.locator("label.toggle input").first.check()
    page.get_by_role("button", name="Save my choices").click()
    expect(page.locator(".phase")).to_be_visible(timeout=10000)


def tab(page, name):
    page.locator("nav.tabbar").get_by_role("button", name=name).click()


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get("E2E_CHROMIUM") or None)
    new = lambda w=390, h=844, **k: b.new_context(viewport={"width": w, "height": h}, **k)  # noqa: E731
    ctx = new(); page = ctx.new_page()
    crashes = []
    page.on("pageerror", lambda e: crashes.append(str(e)))

    def no_session():
        page.goto(f"{WEB}/patient/")
        expect(page.get_by_label("Your mobile number")).to_be_visible()
    check("login_screen_without_session", no_session, page)

    def sita():
        login(page, "9990000001"); page.wait_for_selector("text=Before we start"); page.screenshot(path=str(SHOTS / "consent.png"))
        consent(page); expect(page.get_by_text("Namaste, Sita")).to_be_visible(); page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "dashboard.png"))
    check("patient_login_consent_dashboard", sita, page)

    def refresh():
        page.reload(); expect(page.locator(".phase")).to_be_visible(timeout=10000)
        page.reload(); expect(page.locator(".phase")).to_be_visible(timeout=10000)
    check("refresh_keeps_session", refresh, page)

    def screens():
        tab(page, "Learn"); expect(page.locator(".card").first).to_be_visible()
        tab(page, "Ask"); page.get_by_label("Your question").fill("Synthetic question"); page.get_by_role("button", name="Send", exact=True).click()
        expect(page.get_by_text("“Synthetic question”")).to_be_visible()
        tab(page, "More"); page.get_by_role("button", name="My medicines").click()
        expect(page.get_by_text("has not recorded any medicines")).to_be_visible(); page.get_by_role("button", name="← Back").click()
        page.get_by_role("button", name="Privacy").click(); expect(page.get_by_text("What PRAANA holds about you")).to_be_visible()
    check("learn_ask_medicines_privacy", screens, page)

    def api_down():
        page.route(f"{API}/**", lambda r: r.abort()); page.reload()
        expect(page.get_by_text("Cannot reach the PRAANA server")).to_be_visible(timeout=10000)
        page.unroute(f"{API}/**"); page.get_by_role("button", name="Try again").click()
        expect(page.locator(".phase")).to_be_visible(timeout=10000)
    check("server_unreachable_shows_error_then_recovers", api_down, page)

    def part_fails():
        page.route(f"{API}/episodes/*/patient-view", lambda r: r.fulfill(status=500, json={"detail": "Internal error"})); page.reload()
        expect(page.get_by_text("We could not load this.")).to_be_visible(timeout=10000)
        page.screenshot(path=str(SHOTS / "error.png")); page.unroute(f"{API}/episodes/*/patient-view")
    check("dashboard_500_shows_error_not_spinner", part_fails, page)

    def bad_token():
        page.evaluate("sessionStorage.setItem('praana_patient_token','expired.or.invalid')"); page.reload()
        expect(page.get_by_text("Your session has ended")).to_be_visible(timeout=10000)
        expect(page.get_by_label("Your mobile number")).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('praana_patient_token')") is None
    check("invalid_session_returns_to_login", bad_token, page)

    def notice_fails():
        c = new(); g = c.new_page()
        g.route(f"{API}/notice/*", lambda r: r.fulfill(status=503, json={"detail": "The privacy notice has not been loaded"}))
        login(g, "9990000003"); expect(g.get_by_text("The privacy notice has not been loaded")).to_be_visible(timeout=10000)
        g.get_by_role("button", name="Sign out").click(); expect(g.get_by_label("Your mobile number")).to_be_visible(); c.close()
    check("original_outage_now_shows_error", notice_fails, page)

    def decline():
        c = new(); g = c.new_page(); login(g, "9990000003"); expect(g.get_by_role("heading", name="Before we start")).to_be_visible()
        g.get_by_role("button", name="Save my choices").click(); expect(g.get_by_text("Remote check-ins are off")).to_be_visible()
        g.get_by_role("button", name="Review my choices").click(); consent(g); expect(g.get_by_text("Namaste, Kamla")).to_be_visible(); c.close()
    check("declining_consent_is_respected_and_reversible", decline, page)

    def preop():
        c = new(); g = c.new_page(); login(g, "9990000002"); consent(g)
        expect(g.get_by_text("Getting ready")).to_be_visible(timeout=10000); expect(g.get_by_text("PREPARE ·")).to_be_visible(); c.close()
    check("preoperative_patient_dashboard", preop, page)

    def real_number():
        c = new(); g = c.new_page(); g.goto(f"{WEB}/patient/"); g.get_by_label("Your mobile number").fill("9876543210")
        g.get_by_role("button", name="Send code").click(); expect(g.get_by_text("no code was sent")).to_be_visible(timeout=8000)
        assert g.locator(".dev b").count() == 0; c.close()
    check("real_number_never_gets_a_code_on_screen", real_number, page)

    def caregiver():
        login(page, "9990000001"); expect(page.locator(".phase")).to_be_visible(timeout=10000)
        tab(page, "More"); page.get_by_role("button", name="Who can help me").click()
        page.get_by_label("Name", exact=True).fill("Asha Synthetic"); page.get_by_label("Relationship").fill("daughter"); page.get_by_label("Their mobile").fill("9990000101")
        page.get_by_role("button", name="Create invitation").click()
        inv = page.locator(".banner.ok b.mono").inner_text(timeout=8000)
        c = new(); g = c.new_page(); login(g, "9990000101", inv)
        expect(g.get_by_text("You are signed in as a caregiver")).to_be_visible(timeout=10000)  # default scope: reminders only
        assert g.locator("nav.tabbar button").count() == 1
        g.screenshot(path=str(SHOTS / "caregiver.png"))
        page.get_by_role("button", name="Remove access").click(); expect(page.get_by_text("revoked")).to_be_visible()
        g.reload(); expect(g.get_by_text("Your session has ended")).to_be_visible(timeout=10000); c.close()
        page.get_by_role("button", name="← Back").click(); page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_label("Your mobile number")).to_be_visible()
    check("caregiver_invite_limited_view_revoke_then_logout", caregiver, page)

    def emergency():
        c = new(); g = c.new_page(); login(g, "9990000003"); expect(g.locator(".phase")).to_be_visible(timeout=10000)
        g.get_by_role("button", name="Start today's check-in").click(); g.locator("button.opt", has_text="Yes").click()
        expect(g.get_by_role("link", name="Call 112")).to_be_visible(); g.wait_for_timeout(1500); c.close()
    check("emergency_answer_opens_call_112", emergency, page)

    cc = new(1440, 900); cp = cc.new_page()

    def clinician():
        cp.goto(f"{WEB}/clinician/"); cp.get_by_label("Username").fill("nurse1"); cp.get_by_label("Password").fill(os.environ["PRAANA_DEMO_STAFF_PASSWORD"])
        cp.get_by_role("button", name="Fill dev TOTP").click(); cp.wait_for_function("document.querySelector('input[inputmode=numeric]').value.length === 6")
        cp.get_by_role("button", name="Sign in").click()
        expect(cp.get_by_role("heading", name="Patients requiring attention")).to_be_visible(timeout=10000)
        first = cp.locator("table.t tbody tr").first
        expect(first).to_contain_text("Kamla"); assert cp.locator("table.t tbody tr").count() == 3
        cp.screenshot(path=str(SHOTS / "clinician.png"))
        cp.get_by_role("button", name="Open record").first.click()
        expect(cp.get_by_role("heading", name="Preparation")).to_be_visible(timeout=8000); expect(cp.get_by_text("Caregivers chosen by the patient")).to_be_visible()
        cp.screenshot(path=str(SHOTS / "record.png"))
        cp.get_by_role("button", name="Check-ins").click(); expect(cp.get_by_text("Emergency sign (")).to_be_visible(timeout=8000)
        cp.locator(".cl-nav", has_text="Tasks").click(); expect(cp.get_by_text("answered YES to the emergency question")).to_be_visible(timeout=8000)
    check("clinician_sees_emergency_answer", clinician, cp)

    def clinician_down():
        cp.route(f"{API}/alerts?*", lambda r: r.abort()); cp.locator(".cl-nav", has_text="Alerts").click()
        expect(cp.get_by_text("We could not load this.")).to_be_visible(timeout=8000); assert not cp.get_by_text("No alerts.").count()
        cp.unroute(f"{API}/alerts?*")
    check("alerts_failure_is_not_shown_as_no_alerts", clinician_down, cp)
    b.close()

    # Returning visitor whose browser still holds the previous (cache-first) release. OLD_OUT = a build of that release.
    old = os.environ.get("OLD_OUT")
    if old:
        import functools, http.server, threading
        root = {"dir": old}

        class H(http.server.SimpleHTTPRequestHandler):
            def translate_path(self, path):
                self.directory = root["dir"]
                return super().translate_path(path)

            def end_headers(self):
                self.send_header("Cache-Control", "public, max-age=0, must-revalidate")  # what Vercel sends
                super().end_headers()

            def log_message(self, *a): ...
        srv = http.server.ThreadingHTTPServer(("localhost", 3001), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        b = p.chromium.launch(executable_path=os.environ.get("E2E_CHROMIUM") or None); g = b.new_context().new_page()

        def upgrade():
            loaded = "performance.getEntriesByType('resource').map(r => r.name).filter(n => n.includes('/app/patient/page-')).join()"
            g.goto("http://localhost:3001/patient/"); g.wait_for_function("navigator.serviceWorker.controller"); g.reload(); g.wait_for_timeout(1000)
            before = g.evaluate(loaded)
            assert before, "old release did not load"
            root["dir"] = str(Path(__file__).parents[1] / "out")
            g.reload()  # the visitor simply opens the page again; everything after this must happen by itself
            for _ in range(30):
                g.wait_for_timeout(500)
                try:
                    after, keys = g.evaluate(loaded), g.evaluate("caches.keys()")
                except Exception:  # noqa: BLE001 – the page is navigating
                    continue
                if after and after != before and keys == ["praana-v2"]:
                    return
            raise AssertionError(f"still running the old release: {before}")
        check("returning_browser_moves_off_stale_release_by_itself", upgrade, g)
        b.close()
    if crashes:
        failed.append("browser_errors"); print("FAIL  browser errors:", crashes[:3])
print("ALL PASSED" if not failed else f"FAILED: {failed}")
sys.exit(bool(failed))
