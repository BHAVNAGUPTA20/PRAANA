"""Checks the HOSTED demo in a real browser: new release served, synthetic patient login, consent, dashboard, refresh, bad session.
Uses one synthetic account only (9990000002) and saves that account's demo consent. Never use a real number here."""
import os
import urllib.request

from playwright.sync_api import expect, sync_playwright

WEB = os.environ.get("PRAANA_WEB", "https://praana-rho.vercel.app").rstrip("/")
PHONE = "9990000002"
WAIT = 90_000  # the free server tier may need a minute to wake

sw = urllib.request.urlopen(f"{WEB}/sw.js", timeout=60).read().decode()
assert "praana-v2" in sw, "The site is still serving the old release (service worker praana-v1)."
print("PASS  new release is being served")

with sync_playwright() as p:
    page = p.chromium.launch(executable_path=os.environ.get("E2E_CHROMIUM") or None).new_page(viewport={"width": 390, "height": 844})
    page.goto(f"{WEB}/patient/")
    page.get_by_label("Your mobile number").fill(PHONE)
    page.get_by_role("button", name="Send code").click()
    code = page.locator(".dev b").inner_text(timeout=WAIT)
    page.get_by_label("6-digit code").fill(code)
    page.get_by_role("button", name="Continue", exact=True).click()
    print("PASS  code requested")
    consent, home = page.get_by_role("heading", name="Before we start"), page.get_by_text("Namaste, Ramesh")
    expect(consent.or_(home)).to_be_visible(timeout=WAIT)
    if consent.is_visible():
        page.locator("label.toggle input").first.check()
        page.get_by_role("button", name="Save my choices").click()
        print("PASS  consent notice loaded and saved")
    expect(home).to_be_visible(timeout=WAIT)
    print("PASS  dashboard loaded")
    page.reload()
    expect(home).to_be_visible(timeout=WAIT)
    print("PASS  dashboard survives a refresh")
    page.evaluate("sessionStorage.setItem('praana_patient_token', 'invalid')")
    page.reload()
    expect(page.get_by_text("Your session has ended")).to_be_visible(timeout=WAIT)
    print("PASS  invalid session returns to sign-in")
print("LIVE PATIENT FLOW VERIFIED at", WEB)
