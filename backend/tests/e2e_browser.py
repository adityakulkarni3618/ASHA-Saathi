"""End-to-end Playwright browser verification across ASHA, Officer, and Admin journeys."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BACKEND = str(Path(__file__).resolve().parents[1])
TMP = tempfile.mkdtemp()
DB_PATH = os.path.join(TMP, "e2e.db")
PORT = "8767"
BASE = f"http://127.0.0.1:{PORT}"
ENV = {
    **os.environ,
    "DATABASE_URL": f"sqlite:///{DB_PATH}",
    "SEED_ON_START": "true",
    "RUN_BACKGROUND_WORKER": "false",
    "SECRET_KEY": "e2e-secret-key-that-is-long-enough-123456",
}


def main():
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", PORT],
        cwd=BACKEND,
        env=ENV,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"{BASE}/readyz", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Server did not become ready")

        with sync_playwright() as p:
            browser = p.chromium.launch()

            # 1. ASHA flow: Consent registration + offline voice dictation + PIN encryption + offline sync + PNC/preventive
            ctx_asha = browser.new_context()
            page = ctx_asha.new_page()
            page.goto(f"{BASE}/", wait_until="networkidle")
            assert page.evaluate("getComputedStyle(document.querySelector('.login-hero')).borderRadius") == "20px"
            # Mobile-first check on Login at 360px phone width
            page.set_viewport_size({"width": 360, "height": 780})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Login must not overflow 360px mobile"
            page.set_viewport_size({"width": 1280, "height": 720})
            # Face ID checkbox defaults unchecked; plain Sign in must NOT trigger a face scan prompt
            assert not page.locator("input[type='checkbox']").first.is_checked()
            page.fill("input[autocomplete='username']", "asha1")
            page.fill("input[autocomplete='current-password']", "demo1234")
            page.click("button:has-text('लॉग इन'), button:has-text('Sign in')")
            page.wait_for_selector("text=Demo ASHA One")
            page.wait_for_load_state("networkidle")
            assert page.locator("header .btn-signout").is_visible()
            assert page.locator(".bio-card").count() == 0

            # Verify single-row compact header + Worker Profile modal opens from ≡ menu
            assert page.evaluate("document.querySelector('header.top').getBoundingClientRect().height <= 60"), "Header must stay single-row"
            page.click("button.btn-menu")
            page.click("button.btn-profile")
            page.wait_for_selector("dialog .profile-role-badge")
            page.wait_for_selector("dialog >> text=@asha1")
            page.locator("dialog input[type='checkbox']").first.check()
            assert page.evaluate("document.documentElement.dataset.lowdata") == "1"
            page.locator("dialog input[type='checkbox']").first.uncheck()
            assert page.evaluate("document.documentElement.dataset.lowdata") == "0"
            page.click("dialog button:has-text('बंद करा'), dialog button:has-text('Close'), dialog button:has-text('बंद करें')")

            # Language selector dropdown (EN) & icon-only theme toggle (light -> dark)
            page.click("button.lang-cycle")
            page.click(".hdr-menu button:has-text('English')")
            page.wait_for_selector("text=New visit")
            assert page.locator(".facility-card").count() >= 1
            page.click("button.btn-tour")
            page.wait_for_selector("dialog.tour-dialog >> text=1 / 4", timeout=5000)
            page.click("dialog.tour-dialog button:has-text('Close')")
            assert page.evaluate("document.getElementById('conn').offsetWidth < 120"), "Online dot badge must stay ultra-compact"
            assert page.locator(".btn-theme svg path").count() >= 1, "Theme icon SVG paths missing"
            assert page.locator(".lang-cycle svg path").count() == 1, "Language chevron SVG path missing"
            assert page.locator(".btn-signout svg path").count() >= 1, "Signout icon SVG paths missing"
            assert page.locator(".btn-menu svg path").count() == 3, "Hamburger menu three-line SVG paths missing"
            page.set_viewport_size({"width": 360, "height": 780})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "ASHA Home must not overflow 360px mobile"
            assert page.evaluate("document.querySelector('header.top').getBoundingClientRect().height <= 60"), "360px header must stay single-row"
            assert page.evaluate("document.querySelector('.brand').getBoundingClientRect().right < document.querySelector('.hdr-actions').getBoundingClientRect().left"), "360px brand must not touch header action buttons"
            assert page.evaluate("getComputedStyle(document.querySelector('.mini-stats')).gridTemplateColumns.trim().split(/\\s+/).length === 1")
            page.set_viewport_size({"width": 1280, "height": 720})
            page.click("button.mini-stat-btn:has-text('Attention')")
            page.wait_for_selector(".seg-btn.on:has-text('Attention')")
            page.click("nav.bottom a[href='#/']")
            page.wait_for_selector("text=New visit")
            page.wait_for_selector(".claims-card")
            page.click("button.btn-pocket-guide")
            page.wait_for_selector("text=Offline Clinical Pocket Reference")
            page.click("dialog button:has-text('Close')")
            page.click("button.btn-claim-register")
            page.wait_for_selector("text=Monthly ASHA NHM Claim Voucher")
            page.click("dialog button:has-text('Close')")
            page.click("nav.bottom a[href='#/beat']")
            page.wait_for_selector("text=Today's Village Beat")
            page.click("nav.bottom a[href='#/sync']")
            page.wait_for_selector("button.btn-restore-queue", timeout=5000)
            page.click("nav.bottom a[href='#/']")
            page.wait_for_selector("text=New visit")
            page.click("button.btn-theme")
            assert page.evaluate("document.documentElement.dataset.theme") == "dark"

            # Register woman with consent
            page.click("button:has-text('Register a woman')")
            cbs = page.locator("input[type='checkbox']")
            cbs.nth(0).check()
            cbs.nth(1).check()
            page.click("button:has-text('Continue')")
            page.locator("input").nth(0).fill("KavyaE2E")
            page.locator("input[type='number']").nth(0).fill("26")
            page.click("button:has-text('Save and give her code')")
            page.wait_for_selector("text=Registered")

            # Record high-risk ANC visit using quick-phrase chip + offline dictation box
            page.click("button:has-text('New visit')")
            page.wait_for_selector(".sym-ico", timeout=5000)
            assert page.locator(".sym-ico").count() >= 5, "Pictorial symptom icons missing"
            page.click(".voice .chip-toggle:has-text('BP 150/100')")
            page.wait_for_selector("text=BP 150/100")
            page.click("button:has-text('No, speak again')")
            page.locator("input[placeholder*='BP 150/100']").fill("BP 155/102 Hb 8.2 34 weeks headache")
            page.click("button:has-text('Read values')")
            page.wait_for_selector("text=BP 155/102")
            page.click("button:has-text('Yes, use this')")
            page.locator("textarea[name='notes']").fill("Ankle oedema noted on home visit")
            page.click("button:has-text('Save visit')")
            page.wait_for_selector("text=High risk")
            page.wait_for_selector("text=Call 108")
            page.wait_for_selector("text=Sent to the PHC")
            page.click("button.btn-slip")
            page.wait_for_selector("dialog.print-slip svg", timeout=5000)
            page.click("dialog.print-slip button:has-text('Close')")

            # Enable 4-digit Lock PIN, verify raw IndexedDB is AES-GCM encrypted, lock and unlock
            page.click("button:has-text('Back to home')")
            page.click("button.btn-menu")
            page.click(".hdr-menu button:has-text('Lock PIN')")
            page.locator("dialog input[type='password']").fill("1234")
            page.click("dialog button:has-text('Save')")
            page.wait_for_selector("text=Lock PIN enabled")

            raw_dump = page.evaluate("""() => new Promise((res, rej) => {
              const r = indexedDB.open('asha-saathi', 1);
              r.onsuccess = () => {
                const tx = r.result.transaction('women', 'readonly');
                const g = tx.objectStore('women').getAll();
                g.onsuccess = () => res(JSON.stringify(g.result));
              };
              r.onerror = () => rej(r.error);
            })""")
            assert '"__enc":1' in raw_dump and "KavyaE2E" not in raw_dump, "IndexedDB women must be AES-GCM sealed"

            page.click("button.btn-menu")
            page.click(".hdr-menu button:has-text('Lock PIN')")
            page.click("dialog button:has-text('Lock screen now')")
            page.wait_for_selector("text=Screen locked")
            page.locator("main input[type='password']").fill("1234")
            page.click("main button:has-text('Unlock')")
            page.wait_for_selector("text=Demo ASHA One")
            page.wait_for_load_state("networkidle")

            # Go offline and record a second visit with Preventive Care (IFA, Calcium, Td-1)
            ctx_asha.set_offline(True)
            page.click("button:has-text('New visit')")
            kavya_val = page.locator("select").nth(0).locator("option:has-text('KavyaE2E')").first.get_attribute("value")
            page.locator("select").nth(0).select_option(kavya_val)
            page.locator("input[name='weeks']").fill("24")
            page.locator("input[name='sys']").fill("116")
            page.locator("input[name='dia']").fill("74")
            page.click("summary:has-text('Preventive care')")
            page.locator("input[name='ifa_given']").fill("30")
            page.locator("details input[type='checkbox']").check()
            page.locator("select[name='td_dose']").select_option("td1")
            page.click("button:has-text('Save visit')")
            page.wait_for_selector("text=Saved on this phone")

            # Come back online and verify queue drains automatically
            ctx_asha.set_offline(False)
            page.evaluate("window.dispatchEvent(new Event('online'))")
            page.click("a[href='#/sync']")
            page.wait_for_selector("text=Nothing waiting.", timeout=10000)

            # Record delivery outcome & birth weight on KavyaE2E, then confirm New visit auto-switches to PNC
            page.click("a[href='#/women']")
            page.click("button.woman-card:has-text('KavyaE2E')")
            page.click("button:has-text('Record delivery')")
            page.locator("dialog input[type='number']").fill("2.4")
            page.click("dialog button:has-text('Save')")
            page.wait_for_selector("text=Low birth weight: 2.4 kg")
            page.click("button:has-text('New visit')")
            page.wait_for_selector("input[name='postpartum_days']")

            # Record the auto-switched PNC (postnatal) visit + newborn birth doses
            page.locator("input[name='postpartum_days']").fill("4")
            page.locator("input[name='sys']").fill("118")
            page.locator("input[name='dia']").fill("76")
            page.click("summary:has-text('Preventive care')")
            page.click("button.chip-toggle:has-text('BCG')")
            page.click("button.chip-toggle:has-text('OPV-0')")
            page.click("button:has-text('Save visit')")
            page.wait_for_selector("text=Low risk")
            page.wait_for_selector("text=Sent to the PHC")
            assert page.locator(".care-pulse").count() >= 1, "Liquid Care Pulse should appear on saved result"

            # Verify rolled-up preventive care + LBW chips on woman profile
            page.click("button:has-text('Back to home')")
            page.click("a[href='#/women']")
            page.wait_for_selector(".seg.has-glide .glide-pill")
            page.click("button.woman-card:has-text('KavyaE2E')")
            page.wait_for_selector("text=IFA: 30 tabs")
            page.wait_for_selector("text=Td: Td-1")
            page.wait_for_selector("text=BCG, OPV-0")
            page.wait_for_selector("text=Low birth weight: 2.4 kg")
            page.wait_for_selector("text=Ankle oedema noted on home visit")
            assert page.locator(".spark").count() >= 1, "ASHA woman profile should display vitals trend chart"

            # Hold-to-confirm safety guard: quick click must NOT erase data; Cancel exits safely
            page.click("button:has-text('Take back permission')")
            page.wait_for_selector("button.btn-hold")
            page.click("button.btn-hold")
            assert page.locator("dialog[open]").count() == 1, "Single tap must not trigger hold-to-confirm erasure"
            page.click("dialog button:has-text('Cancel')")

            # 2. Officer flow: Live SSE stream + referral approval + outcome + audit verify + PHC stats
            ctx_off = browser.new_context()
            opage = ctx_off.new_page()
            opage.goto(f"{BASE}/", wait_until="networkidle")
            opage.fill("input[autocomplete='username']", "officer1")
            opage.fill("input[autocomplete='current-password']", "demo1234")
            opage.click("button:has-text('लॉग इन'), button:has-text('Sign in')")
            opage.wait_for_selector("text=Review queue")
            opage.wait_for_selector("text=● Live", timeout=10000)
            opage.wait_for_selector("text=Shift Handover CSV")
            opage.wait_for_selector("select[aria-label='Filter by village']")
            opage.click("button.btn-duty-toggle")
            opage.wait_for_selector("button.btn-duty-toggle:has-text('Away')", timeout=5000)
            opage.click("button.btn-duty-toggle")
            opage.wait_for_selector("button.btn-duty-toggle:has-text('On Duty')", timeout=5000)
            opage.wait_for_selector("text=KavyaE2E")

            opage.click("button.case-card:has-text('KavyaE2E')")
            opage.wait_for_selector("text=Ankle oedema noted on home visit")
            assert opage.locator(".spark").count() >= 1
            opage.click("button:has-text('Approve referral')")
            opage.click("dialog button:has-text('Approve referral')")
            opage.wait_for_selector("text=Referral approved")

            opage.click("a[href='#/referred']")
            opage.wait_for_selector("text=KavyaE2E")
            opage.click("button.case-card:has-text('KavyaE2E')")
            opage.wait_for_selector("text=Teleconsult & FRU Arrival Pass")
            opage.click("button:has-text('En Route')")
            opage.wait_for_selector("text=Transport stage updated")
            opage.click("button:has-text('Save outcome')")
            opage.wait_for_selector("text=Outcome saved")

            opage.click("a[href='#/fru']")
            opage.wait_for_selector("text=CHC / FRU Receiving Desk", timeout=10000)

            opage.click("a[href='#/watch']")
            opage.wait_for_selector("text=ASHA Leave / Village Reassignment", timeout=10000)

            opage.click("a[href='#/audit']")
            opage.wait_for_selector("text=Chain verified:", timeout=15000)

            opage.click("a[href='#/stats']")
            opage.wait_for_selector("text=30-Day NHM & HBNC Claim Activity", timeout=10000)
            opage.wait_for_selector("button:has-text('HMIS Monthly CSV')", timeout=5000)
            opage.wait_for_selector("text=PHC & Block Performance", timeout=10000)
            assert opage.locator("svg.trend-chart").count() == 1
            assert opage.locator(".sla-gauge-card").count() == 1
            opage.set_viewport_size({"width": 360, "height": 780})
            assert opage.evaluate("getComputedStyle(document.querySelector('.stats')).gridTemplateColumns.trim().split(/\\s+/).length === 1")
            opage.set_viewport_size({"width": 768, "height": 1024})
            assert opage.evaluate("getComputedStyle(document.querySelector('.stats')).gridTemplateColumns.trim().split(/\\s+/).length === 2")
            opage.set_viewport_size({"width": 1200, "height": 800})
            assert opage.evaluate("getComputedStyle(document.querySelector('.stats')).gridTemplateColumns.trim().split(/\\s+/).length === 3")

            # 3. Admin Phone Simulator flow
            ctx_adm = browser.new_context()
            apage = ctx_adm.new_page()
            apage.goto(f"{BASE}/", wait_until="networkidle")
            apage.fill("input[autocomplete='username']", "admin")
            apage.fill("input[autocomplete='current-password']", "demo1234")
            apage.click("button:has-text('लॉग इन'), button:has-text('Sign in')")
            apage.click("a[href='#/simulator']")
            apage.wait_for_selector("text=Basic-Phone Simulator")
            apage.wait_for_selector("text=WhatsApp Bot Channel")
            apage.click("button:has-text('Send WhatsApp Message')")
            apage.wait_for_selector("text=VISIT <CODE>", timeout=5000)
            apage.locator("select").nth(0).select_option("en")
            apage.click("button:has-text('Run IVR (JSON)')")
            apage.wait_for_selector("text=Welcome to ASHA Saathi", timeout=10000)

            apage.click("a[href='#/admin']")
            apage.wait_for_selector("text=Offline Sync Batch Diagnostics", timeout=10000)
            apage.wait_for_selector("text=System Readiness & Adapters", timeout=10000)
            apage.click("button:has-text('DLT SMS Check')")
            apage.wait_for_selector("text=DLT SMS Template Validator", timeout=5000)
            apage.click("dialog button:has-text('Close')")
            apage.click("button:has-text('Run Live Adapter Probe')")
            apage.wait_for_selector("text=SMS (mock)", timeout=5000)
            apage.click("tr:has-text('asha2') button:has-text('Revoke')")
            apage.wait_for_selector("text=Revoked active sessions for asha2", timeout=5000)

            # Generate PHC invite code and activate a fresh ASHA account from Login
            apage.click("button:has-text('Generate Invite Code')")
            apage.wait_for_selector(".invite-banner strong", timeout=5000)
            invite_code = apage.locator(".invite-banner strong").inner_text().strip()

            ctx_new = browser.new_context()
            npage = ctx_new.new_page()
            npage.goto(f"{BASE}/", wait_until="networkidle")
            npage.click("button:has-text('PHC'), button:has-text('Activate account')")
            npage.wait_for_selector("dialog input[placeholder='PHC-XXXX-YYYY']")
            npage.locator("dialog input").nth(0).fill(invite_code)
            npage.locator("dialog input").nth(1).fill("Onboarded ASHA E2E")
            npage.locator("dialog input").nth(2).fill("asha_onboard_e2e")
            npage.locator("dialog input").nth(3).fill("9876543211")
            npage.locator("dialog input[type='password']").fill("OnboardPass99")
            npage.click("dialog button:has-text('Activate'), dialog button:has-text('सक्रिय')")
            npage.wait_for_selector("text=Onboarded ASHA E2E", timeout=10000)
            npage.click("header .btn-signout")
            npage.wait_for_selector("input[autocomplete='username']", timeout=5000)

            browser.close()

        # 4. Prometheus /metrics & static module Cache-Control sanity check
        with urllib.request.urlopen(f"{BASE}/metrics", timeout=3) as mr:
            mbody = mr.read().decode()
            assert mr.status == 200 and "asha_women_total" in mbody and "KavyaE2E" not in mbody
        with urllib.request.urlopen(f"{BASE}/js/ui.js", timeout=3) as jsr:
            assert jsr.headers.get("Cache-Control") == "no-cache", jsr.headers.get("Cache-Control")

        print("PLAYWRIGHT_E2E_OK")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
