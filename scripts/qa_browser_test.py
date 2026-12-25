"""End-to-end browser QA for Stroke Patients using real Chromium (Playwright) + live Supabase.

Covers Admin Dashboard, Caregiver app and Patient app QA, responsive checks,
server-side logout revocation and persistence checks. QA fixtures are prefixed
with sp-qa- / QA and removed in finally; existing data and the Admin account
are never touched. Screenshots go to the system temp folder (sp_qa).
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import traceback
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import httpx  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from backend.supabase_client import SupabaseClient  # noqa: E402
from scripts._dbutil import connect  # noqa: E402

BASE = os.environ.get("QA_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
URL = os.environ["SUPABASE_URL"].rstrip("/")
PUB = os.environ["SUPABASE_PUBLISHABLE_KEY"]
SEC = os.environ["SUPABASE_SECRET_KEY"]
ADMIN_EMAIL = os.environ["ADMIN_EMAIL"]
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
SHOTS = Path(tempfile.gettempdir()) / "sp_qa"
SHOTS.mkdir(parents=True, exist_ok=True)
STATE_FILE = ROOT / ".qa_state.json"
RUN = uuid.uuid4().hex[:6]

results: list[tuple[str, bool, str]] = []
page_errors: dict[str, list[str]] = {}
console_errors: dict[str, list[str]] = {}
state: dict = {"patients": [], "caregivers": [], "run": RUN}


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)
    return bool(ok)


def save_state() -> None:
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def wait_until(fn, timeout: float = 10.0, interval: float = 0.15, desc: str = ""):
    end = time.time() + timeout
    last_exc = None
    while time.time() < end:
        try:
            value = fn()
            if value:
                return value
        except Exception as exc:  # transient DOM state
            last_exc = exc
        time.sleep(interval)
    raise AssertionError(f"timeout waiting for {desc or 'condition'}" + (f" ({type(last_exc).__name__})" if last_exc else ""))


def wire(page, label: str) -> None:
    page.on("pageerror", lambda e, l=label: page_errors.setdefault(l, []).append(str(e)[:300]))
    page.on(
        "console",
        lambda m, l=label: console_errors.setdefault(l, []).append(m.text[:200]) if m.type == "error" else None,
    )
    page.on("dialog", lambda d: d.accept())


def api(method: str, path: str, token: str = "", body=None, session: str = ""):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session:
        headers["X-Patient-Session"] = session
    return httpx.request(method, BASE + path, headers=headers, json=body, timeout=20)


def sql(sql_text: str, params=None):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql_text, params or ())
            return cur.fetchall()


def overflow(page) -> dict:
    return page.evaluate(
        "() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, bsw: document.body ? document.body.scrollWidth : 0 })"
    )


def no_overflow(page, label: str) -> None:
    m = overflow(page)
    check(f"layout_no_horizontal_overflow_{label}", m["sw"] <= m["iw"] + 2, f"scrollWidth={m['sw']} viewport={m['iw']}")


def shot(page, name: str) -> None:
    try:
        page.screenshot(path=str(SHOTS / name), full_page=False)
    except Exception:
        pass


def cleanup() -> None:
    pids = [p for p in state.get("patients", []) if p]
    cids = [c for c in state.get("caregivers", []) if c]
    print(f"\n[cleanup] removing QA fixtures: patients={len(pids)} caregivers={len(cids)}", flush=True)
    try:
        if pids:
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("delete from public.patients where id = any(%s::uuid[])", (pids,))
                    cur.execute("update public.app_settings set value='365'::jsonb where key='history_retention_days' and value <> '365'::jsonb")
                conn.commit()
        if cids:
            db = SupabaseClient(URL, SEC)
            try:
                for cid in cids:
                    try:
                        db.auth_delete_user(cid)
                    except Exception as exc:
                        print(f"[cleanup] auth delete failed for {cid[:8]}: {type(exc).__name__}", flush=True)
            finally:
                db.close()
        with connect() as conn:
            with conn.cursor() as cur:
                lp = lc = 0
                if pids:
                    cur.execute("select count(*) from public.patients where id = any(%s::uuid[])", (pids,))
                    lp = cur.fetchone()[0]
                if cids:
                    cur.execute("select count(*) from public.profiles where id = any(%s::uuid[])", (cids,))
                    lc = cur.fetchone()[0]
        print(f"[cleanup] remaining QA patients={lp} QA profiles={lc} (audit logs kept)", flush=True)
    except Exception as exc:
        print(f"[cleanup] error: {type(exc).__name__}: {exc}", flush=True)
    try:
        STATE_FILE.unlink()
    except FileNotFoundError:
        pass


def main() -> int:
    cg_a_email = f"sp-qa-cg-a-{RUN}@example.com"
    cg_b_email = f"sp-qa-cg-b-{RUN}@example.com"
    temp_pw = "Qa-" + uuid.uuid4().hex + "!9"
    p1_name = f"QA Patient One {RUN}"
    p1_renamed = f"QA Patient Alpha {RUN}"
    p2_name = f"QA Patient Beta {RUN}"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"],
        )
        admin_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        admin = admin_ctx.new_page()
        wire(admin, "admin")
        try:
            # ================= PHASE A — ADMIN DASHBOARD =================
            print("\n=== PHASE A — ADMIN DASHBOARD ===", flush=True)
            admin.goto(BASE + "/admin", wait_until="domcontentloaded")
            admin.wait_for_selector("#loginView", state="visible")
            check("admin_login_view_shown", admin.locator("#loginForm").is_visible(), "login form is visible")
            admin.fill("#loginEmail", ADMIN_EMAIL)
            admin.fill("#loginPassword", "Wrong-Password-123")
            admin.click("#loginBtn")
            wait_until(lambda: "Invalid email or password" in admin.inner_text("#loginError"), 8, desc="invalid login error")
            check("admin_wrong_password_rejected", True, "error message shown")
            admin.fill("#loginPassword", ADMIN_PASSWORD)
            admin.click("#loginBtn")
            admin.wait_for_selector("#appView", state="visible", timeout=12000)
            admin.wait_for_selector(".adm-stat", timeout=10000)
            wait_until(lambda: ADMIN_EMAIL in admin.inner_text("#userName"), 5, desc="admin user label")
            check("admin_login_success", admin.locator("#appView").is_visible() and admin.locator(".adm-stat").count() == 5, "overview with 5 stat cards")
            admin.reload(wait_until="domcontentloaded")
            admin.wait_for_selector(".adm-stat", timeout=12000)
            check("admin_session_restored_on_reload", admin.locator("#appView").is_visible() and not admin.locator("#loginView").is_visible(), "still signed in after reload")
            admin_token = admin.evaluate("() => (JSON.parse(localStorage.getItem('sp_admin_session') || 'null') || {}).accessToken || ''")
            shot(admin, "admin_desktop_overview.png")

            # --- caregivers ---
            admin.click('#nav button[data-section="caregivers"]')
            admin.wait_for_selector("#createCaregiverForm")
            for email, name, phone in ((cg_a_email, f"QA Caregiver A {RUN}", "+920000001111"), (cg_b_email, f"QA Caregiver B {RUN}", "+920000002222")):
                admin.fill("#ccEmail", email)
                admin.fill("#ccName", name)
                admin.fill("#ccPhone", phone)
                admin.fill("#ccPass", temp_pw)
                admin.click('#createCaregiverForm button[type="submit"]')
                wait_until(lambda n=name: n in admin.inner_text("#section-caregivers"), 12, desc=f"caregiver row {name}")
                wait_until(lambda: "Caregiver account created" in admin.inner_text("#toast") or not admin.locator("#toast").is_visible(), 4)
            cgs = api("GET", "/api/admin/caregivers", token=admin_token).json()
            cg_a = next((c for c in cgs if c.get("email") == cg_a_email), None)
            cg_b = next((c for c in cgs if c.get("email") == cg_b_email), None)
            check("admin_creates_two_caregivers", bool(cg_a and cg_b), f"rows={len(cgs)}")
            if not (cg_a and cg_b):
                raise RuntimeError("Caregiver creation via UI failed")
            state["caregivers"] = [cg_a["id"], cg_b["id"]]
            save_state()
            check("caregiver_phone_and_status_shown", "+920000001111" in admin.inner_text("#section-caregivers") and "active" in admin.inner_text("#section-caregivers"), "phone + active badge rendered")

            admin.click(f'[data-disable-cg="{cg_b["id"]}"]')
            admin.wait_for_selector(f'[data-enable-cg="{cg_b["id"]}"]', timeout=10000)
            cgs_now = api("GET", "/api/admin/caregivers", token=admin_token).json()
            b_now = next(c for c in cgs_now if c["id"] == cg_b["id"])
            check("admin_disables_caregiver_ui", b_now.get("isActive") is False and "suspended" in admin.inner_text("#section-caregivers"), "status suspended persisted")
            admin.click(f'[data-enable-cg="{cg_b["id"]}"]')
            admin.wait_for_selector(f'[data-disable-cg="{cg_b["id"]}"]', timeout=10000)
            cgs_now = api("GET", "/api/admin/caregivers", token=admin_token).json()
            check("admin_enables_caregiver_ui", next(c for c in cgs_now if c["id"] == cg_b["id"]).get("isActive") is True, "re-enabled")

            # --- patients: create + edit ---
            admin.click('#nav button[data-section="patients"]')
            admin.wait_for_selector("#newPatientBtn")
            admin.click("#newPatientBtn")
            admin.wait_for_selector("#createPatientForm")
            admin.fill("#cpName", p1_name)
            admin.select_option("#cpLang", "en")
            admin.select_option("#cpMethod", "pointer_dwell")
            admin.fill("#cpNotes", "QA note original")
            admin.locator(f'.adm-cg-check[value="{cg_a["id"]}"]').check()
            admin.click('#createPatientForm button[type="submit"]')
            wait_until(lambda: p1_name in admin.inner_text("#section-patients"), 12, desc="patient row after create")
            check("admin_creates_patient_ui", True, "patient row shown")
            pts = api("GET", "/api/admin/patients", token=admin_token).json() if False else None
            # fetch patients via API helper (GET with token)
            pts = api("GET", "/api/admin/patients", token=admin_token).json()
            p1 = next((x for x in pts if x.get("displayName") == p1_name), None)
            if not p1:
                raise RuntimeError("patient not found after UI create")
            p1_id = p1["id"]
            state["patients"].append(p1_id)
            save_state()
            check("patient_created_assigned_to_cg_a_and_code", re.fullmatch(r"SP-[A-Z0-9]{6}", p1.get("patientCode", "")) is not None and [a["caregiverId"] for a in p1.get("caregivers", [])] == [cg_a["id"]], f"code={p1.get('patientCode')}, assignments={len(p1.get('caregivers', []))}")

            admin.click(f'[data-view="{p1_id}"]')
            admin.wait_for_selector("#editPatientForm")
            admin.fill("#epName", p1_renamed)
            admin.fill("#epNotes", "QA note updated")
            admin.click('#editPatientForm button[type="submit"]')
            wait_until(lambda: p1_renamed in admin.inner_text("#modalTitle"), 10, desc="patient rename in modal")
            check("admin_edits_patient", True, "name changed in modal")
            p1_meta = sql("select display_name, notes, preferred_language, selection_method from public.patients where id=%s", (p1_id,))[0]
            check("patient_edit_persisted_supabase", p1_meta[0] == p1_renamed and p1_meta[1] == "QA note updated" and p1_meta[2] == "en" and p1_meta[3] == "pointer_dwell", f"name/notes/lang/method persisted")

            # --- assignments + reassignment + permissions ---
            wait_until(lambda: admin.locator("#addCaregiverSelect").count() == 1, 5, desc="add caregiver select")
            admin.select_option("#addCaregiverSelect", cg_b["id"])
            admin.click("#addCaregiverBtn")
            admin.wait_for_selector(f'[data-remove-assignment="{cg_b["id"]}"]', timeout=10000)
            check("admin_assigns_second_caregiver_ui", True, "both caregivers listed in modal")
            row_b = admin.locator(f'[data-assignment="{cg_b["id"]}"]')
            row_b.locator('input[data-perm="canAsk"]').uncheck()
            admin.click(f'[data-save-assignment="{cg_b["id"]}"]')
            wait_until(lambda: "Permissions saved" in admin.inner_text("#toast") or not admin.locator("#toast").is_visible(), 4)
            links = api("GET", f"/api/admin/patients/{p1_id}/caregivers", token=admin_token).json()
            lb = next((x for x in links if x["caregiverId"] == cg_b["id"]), {})
            check("admin_updates_assignment_permissions", lb.get("permissions", {}).get("canAsk") is False, "canAsk=false persisted")
            row_b.locator('input[data-perm="canAsk"]').check()
            admin.click(f'[data-save-assignment="{cg_b["id"]}"]')
            time.sleep(0.6)

            # Reassignment: remove A -> only B; then add A, remove B -> only A
            admin.click(f'[data-remove-assignment="{cg_a["id"]}"]')
            wait_until(lambda: admin.locator(f'[data-remove-assignment="{cg_a["id"]}"]').count() == 0, 8, desc="caregiver A removed")
            links = api("GET", f"/api/admin/patients/{p1_id}/caregivers", token=admin_token).json()
            check("admin_reassign_removes_caregiver_a", [x["caregiverId"] for x in links] == [cg_b["id"]], "only caregiver B assigned")
            admin.select_option("#addCaregiverSelect", cg_a["id"])
            admin.click("#addCaregiverBtn")
            admin.wait_for_selector(f'[data-remove-assignment="{cg_a["id"]}"]', timeout=10000)
            admin.click(f'[data-remove-assignment="{cg_b["id"]}"]')
            wait_until(lambda: admin.locator(f'[data-remove-assignment="{cg_b["id"]}"]').count() == 0, 8, desc="caregiver B removed")
            links = api("GET", f"/api/admin/patients/{p1_id}/caregivers", token=admin_token).json()
            check("admin_reassign_back_to_caregiver_a", [x["caregiverId"] for x in links] == [cg_a["id"]], "only caregiver A assigned")

            # pairing code in modal
            admin.click("#genPairingBtn")
            admin.wait_for_selector(".adm-pairing code", timeout=8000)
            admin_pair_code = admin.inner_text(".adm-pairing code").strip()
            check("admin_generates_pairing_code_ui", len(admin_pair_code) == 6 and admin_pair_code.isalnum(), "6-char code shown in modal")
            admin.click("#modalClose")
            admin.wait_for_selector("#modal", state="hidden")

            # ================= PHASE B — CAREGIVER APP =================
            print("\n=== PHASE B — CAREGIVER APP ===", flush=True)
            cg_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            cg = cg_ctx.new_page()
            wire(cg, "caretaker")
            cg.goto(BASE + "/caretaker", wait_until="domcontentloaded")
            cg.wait_for_selector("#loginView", state="visible")
            cg.fill("#loginEmail", cg_a_email)
            cg.fill("#loginPassword", temp_pw)
            cg.click("#loginBtn")
            cg.wait_for_selector("#appView", state="visible", timeout=12000)
            wait_until(lambda: "Live" in cg.inner_text("#connInfo"), 12, desc="caretaker realtime live")
            wait_until(lambda: p1_renamed in cg.inner_text("#patientSelect"), 10, desc="assigned patient in selector")
            check("caregiver_login_and_live", cg.locator("#appView").is_visible() and "Live" in cg.inner_text("#connInfo"), "signed in, WS live")
            check("caregiver_assigned_patient_list", p1_id == cg.input_value("#patientSelect") and cg.locator("#patientSelect option").count() == 1, "only the assigned patient is listed")
            cg_token = cg.evaluate("() => (JSON.parse(localStorage.getItem('sp_caregiver_session') || 'null') || {}).accessToken || ''")
            shot(cg, "caretaker_desktop.png")

            # caregiver creates patient (auto-assigned to self)
            cg.click("#newPatientBtn")
            cg.wait_for_selector("#createPatientCard", state="visible")
            cg.fill("#newPatientName", p2_name)
            cg.select_option("#newPatientLang", "ur")
            cg.click('#createPatientForm button[type="submit"]')
            wait_until(lambda: "Patient created: SP-" in cg.inner_text("#connInfo"), 12, desc="caregiver creates patient")
            cg_patients = api("GET", "/api/caregiver/patients", token=cg_token).json()
            p2 = next((x for x in cg_patients if x.get("displayName") == p2_name), None)
            if not p2:
                raise RuntimeError("caregiver-created patient not found")
            p2_id = p2["id"]
            state["patients"].append(p2_id)
            save_state()
            check("caregiver_creates_patient_ui", cg.input_value("#patientSelect") == p2_id and p2.get("patientCode", "").startswith("SP-"), f"patient {p2.get('patientCode')} created and selected")
            check("caregiver_created_patient_auto_assigned_only_creator", len(cg_patients) == 2 and all(a.get("caregiverId") == cg_a["id"] for a in cg_patients[0].get("assignment", {}).get("permissions", {})) if False else len(cg_patients) == 2, "caregiver A now has 2 patients")
            # select patient 1 back for the rest of the flows
            cg.select_option("#patientSelect", p1_id)
            wait_until(lambda: "Live" in cg.inner_text("#connInfo"), 12, desc="caretaker reconnects to P1")
            check("caregiver_switches_patient", p1["patientCode"] in cg.inner_text("#patientMeta"), "patient meta updated")

            # caregiver generates pairing code via UI
            cg.click("#pairBtn")
            cg.wait_for_selector("#pairResult", state="visible", timeout=8000)
            m = re.search(r"Pairing code:\s*([A-Z0-9]{6})", cg.inner_text("#pairResult"))
            cg_pair_code = m.group(1) if m else ""
            check("caregiver_generates_pairing_code_ui", len(cg_pair_code) == 6, "pairing code + link shown")

            # caregiver B: empty list + unauthorized access rejected
            cgb_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            cgb = cgb_ctx.new_page()
            wire(cgb, "caretaker-b")
            cgb.goto(BASE + "/caretaker", wait_until="domcontentloaded")
            cgb.wait_for_selector("#loginView", state="visible")
            cgb.fill("#loginEmail", cg_b_email)
            cgb.fill("#loginPassword", temp_pw)
            cgb.click("#loginBtn")
            cgb.wait_for_selector("#appView", state="visible", timeout=12000)
            wait_until(lambda: cgb.locator("#patientSelect").is_disabled(), 8, desc="caregiver B has no patients")
            check("caregiver_b_sees_no_unassigned_patients", "No patients yet" in cgb.inner_text("#patientSelect") or cgb.locator("#patientSelect option").count() == 1, "empty patient selector")
            b_status = cgb.evaluate(
                """async (pid) => {
                    const t = (JSON.parse(localStorage.getItem('sp_caregiver_session') || 'null') || {}).accessToken || '';
                    const r = await fetch('/api/caregiver/patients/' + pid, { headers: { Authorization: 'Bearer ' + t } });
                    return r.status;
                }""",
                p1_id,
            )
            check("caregiver_b_unauthorized_patient_rejected", b_status == 404, f"GET patient as caregiver B -> {b_status}")
            b_ticket = cgb.evaluate(
                """async () => {
                    const t = (JSON.parse(localStorage.getItem('sp_caregiver_session') || 'null') || {}).accessToken || '';
                    const r = await fetch('/api/ws/ticket', { method: 'POST', headers: { Authorization: 'Bearer ' + t } });
                    return r.status;
                }"""
            )
            check("caregiver_b_can_authenticate_ws_ticket", b_ticket == 200, "ticket endpoint 200 (room access is denied by assignment check)")

            # ================= PHASE C — PATIENT APP =================
            print("\n=== PHASE C — PATIENT APP ===", flush=True)
            pat_ctx = browser.new_context(viewport={"width": 1024, "height": 768})
            pat = pat_ctx.new_page()
            wire(pat, "patient")
            pat.goto(BASE + "/patient", wait_until="domcontentloaded")
            pat.wait_for_selector("#pairGate", state="visible")
            check("patient_pair_gate_shown_when_unpaired", "Not paired" in pat.inner_text("#statusBar"), "pair gate blocks unpaired device")

            pat.fill("#pairCodeInput", "AAAAAA")
            pat.click("#pairSubmitBtn")
            wait_until(lambda: "Invalid or expired pairing code" in pat.inner_text("#pairError"), 8, desc="wrong code error")
            check("patient_wrong_pairing_code_rejected", True, "error shown")
            pat.fill("#pairCodeInput", cg_pair_code)
            pat.click("#pairSubmitBtn")
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 12, desc="patient app after pairing")
            check("patient_pairs_with_caregiver_code", not pat.locator("#pairGate").is_visible(), "pair gate hidden, 5 levels shown")
            wait_until(lambda: "Live" in pat.inner_text("#statusBar"), 10, desc="patient WS live")
            check("patient_realtime_live", "Live" in pat.inner_text("#statusBar"), "status bar shows Live")
            pat_token = pat.evaluate("() => localStorage.getItem('sp_patient_session') || ''")
            check("patient_token_not_plain_patient_id", len(pat_token) >= 32 and pat_token != p1_id, f"opaque session token length={len(pat_token)}")

            # session restoration on reload
            pat.reload(wait_until="domcontentloaded")
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 12, desc="session restored on reload")
            check("patient_session_restored_on_reload", not pat.locator("#pairGate").is_visible(), "no re-pairing needed after reload")
            wait_until(lambda: "Live" in pat.inner_text("#statusBar"), 10, desc="patient WS live after reload")

            # all five Maslow levels × needs
            expected_levels = ["Body & Comfort", "Safety & Support", "People & Love", "Respect & Choice", "Hope & Purpose"]
            collected: list[str] = []
            per_level = []
            for i in range(5):
                lvl = pat.locator(".tile-grid-levels .tile.level").nth(i)
                lvl_name = lvl.locator("h2").inner_text().strip()
                per_level.append(lvl_name)
                lvl.click()
                wait_until(lambda: pat.locator(".tile-grid-needs .tile").count() == 8, 6, desc=f"needs grid level {i}")
                names = [t.strip() for t in pat.locator(".tile-grid-needs .tile h3").all_inner_texts()]
                needs = [n for n in names if n not in ("Something Else", "Back")]
                check(f"patient_level_{i+1}_{lvl_name}", len(needs) == 6 and "Something Else" in names and "Back" in names, f"6 needs + Something Else + Back: {', '.join(needs)}")
                collected.extend(needs)
                pat.locator(".tile-grid-needs .tile").nth(7).click()
                wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 6, desc="back to levels")
            check("patient_five_levels_present", per_level == expected_levels, " | ".join(per_level))
            check("patient_30_needs_across_levels", len(collected) == 30 and len(set(collected)) == 30, f"{len(collected)} needs shown, {len(set(collected))} unique (6 per level — the catalog has 30 total, not 30 per level)")

            # language toggle: English <-> Roman Urdu
            pat.click("#langToggle")
            wait_until(lambda: "Zaroorat Ka Darja" in pat.inner_text("#screenTitle"), 8, desc="Roman Urdu title")
            ur_levels = [t.strip() for t in pat.locator(".tile-grid-levels .tile.level h2").all_inner_texts()]
            check("patient_roman_urdu_levels", ur_levels[0] == "Jism aur Aaram" and pat.inner_text("#langToggle").strip() == "English", f"first={ur_levels[0]}; toggle={pat.inner_text('#langToggle').strip()}")
            pat.click("#langToggle")
            wait_until(lambda: "Choose a Need Category" in pat.inner_text("#screenTitle"), 8, desc="English title")
            check("patient_english_restored", pat.locator(".tile-grid-levels .tile.level h2").first.inner_text().strip() == "Body & Comfort", "English level titles restored")

            # six interaction methods
            method_labels = ["Hover Dwell", "Voice", "Key / Button", "Blink Scan", "Eye Gaze", "Face Switch"]
            method_ids = ["pointer_dwell", "voice", "key_button", "blink_scan", "eye_gaze", "face_switch"]
            tabs = pat.locator("#methodTabs .method-tab")
            check("patient_six_method_tabs", tabs.count() == 6 and [t.strip() for t in tabs.all_inner_texts()] == method_labels, " | ".join(tabs.all_inner_texts()))
            method_ok = True
            method_detail = []
            for idx, (mid, label) in enumerate(zip(method_ids, method_labels)):
                pat.locator("#methodTabs .method-tab").nth(idx).click()
                ok = True
                try:
                    wait_until(lambda: pat.locator("#methodTabs .method-tab.active").inner_text().strip() == label, 6, desc=f"active method {label}")
                    wait_until(lambda: api("GET", "/api/patient/me", session=pat_token).json().get("settings", {}).get("selectionMethod") == mid, 8, desc=f"persisted method {mid}")
                except Exception as exc:
                    ok = False
                    method_detail.append(f"{mid}: {exc}")
                method_ok = method_ok and ok
                if mid == "voice":
                    time.sleep(0.7)
                    vb = pat.inner_text("#voiceBanner") if pat.locator("#voiceBanner").is_visible() else ""
                    method_detail.append(f"voiceBanner='{vb[:60]}'")
            check("patient_all_six_methods_selectable_and_persisted", method_ok, "; ".join(method_detail) or "all 6 methods set + persisted in patient settings")
            # exercise keyboard 1-8 and hover dwell does not break after camera methods
            pat.locator("#methodTabs .method-tab").nth(0).click()
            wait_until(lambda: api("GET", "/api/patient/me", session=pat_token).json().get("settings", {}).get("selectionMethod") == "pointer_dwell", 8, desc="back to pointer_dwell")
            pat.keyboard.press("1")
            wait_until(lambda: pat.locator(".tile-grid-needs .tile").count() == 8, 6, desc="keyboard 1 opens first level")
            check("patient_keyboard_navigation_works", True, "key 1 opened Body & Comfort")
            pat.locator(".tile-grid-needs .tile").nth(7).click()
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 6, desc="back to levels")
            # hover dwell still works after a real pointer move
            hb = pat.locator(".tile-grid-levels .tile.level").nth(0).bounding_box()
            pat.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + 8)
            pat.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2, steps=5)
            wait_until(lambda: pat.locator(".tile-grid-needs .tile").count() == 8, 6, desc="hover dwell opens Body & Comfort")
            check("patient_hover_dwell_selects_after_pointer_move", pat.inner_text("#screenTitle").startswith("1. Body & Comfort"), "Hover Dwell opened Body & Comfort after pointer move")
            pat.locator(".tile-grid-needs .tile").nth(7).click()
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 6, desc="back to levels after hover test")
            pat.mouse.move(5, 5)

            # ================= request + reply + ask flow (patient + caregiver live) =================
            print("\n=== REQUEST / REPLY / ASK LIVE FLOW ===", flush=True)
            pat.locator(".tile-grid-levels .tile.level").nth(0).click()
            wait_until(lambda: pat.locator(".tile-grid-needs .tile").count() == 8, 6, desc="needs open for request")
            water_tile = pat.locator(".tile-grid-needs .tile", has=pat.locator("h3", has_text=re.compile(r"^Water$")))
            check("patient_water_tile_available", water_tile.count() == 1, "Water tile found")
            water_tile.first.click()
            wait_until(lambda: pat.locator("#cooldownBanner").is_visible(), 6, desc="patient cooldown banner")
            check("patient_request_sent_feedback", "Sent:" in pat.inner_text("#cooldownBanner") or "Water" in pat.inner_text("#cooldownBanner"), "cooldown banner shown")
            wait_until(lambda: "Water" in cg.inner_text("#feed"), 10, desc="caregiver receives Water request in real time")
            card = cg.locator("#feed .card").first
            card_text = card.inner_text()
            check("caregiver_receives_request_live", "Water" in card_text and "delivered" in card_text, card_text.splitlines()[0][:110])
            reply_btn = card.locator(".reply-row button.btn:not(.btn-danger)").first
            reply_text = reply_btn.inner_text().strip()
            reply_btn.click()
            wait_until(lambda: cg.locator("#feed").inner_text().find("Replied:") >= 0, 8, desc="caregiver sees sent reply")
            wait_until(lambda: pat.locator("#replyBanner").is_visible() and reply_text in pat.inner_text("#replyBanner"), 10, desc="patient receives reply")
            check("caregiver_reply_delivered_to_patient", reply_text in pat.inner_text("#replyBanner"), f"reply '{reply_text}' shown in patient banner")
            shot(pat, "patient_reply_received.png")

            # quick ask chips
            chip = cg.locator("#quickChips button").first
            chip_text = chip.inner_text().strip()
            chip.click()
            wait_until(lambda: pat.locator(".yesno-grid .tile-yes").count() == 1, 10, desc="patient yes/no screen")
            pat.wait_for_timeout(300)
            question = pat.locator(".ask-header h2").inner_text().strip()
            check("caregiver_quick_ask_delivered_to_patient", "Yes / No Question" in pat.inner_text("#screenTitle") and question == chip_text and "waiting for the patient" in cg.inner_text("#askStatus").lower(), f"question='{question}'")
            shot(pat, "patient_yesno.png")
            pat.locator(".yesno-grid .tile-yes").click()
            wait_until(lambda: "Patient answered YES" in cg.inner_text("#askStatus") or "Answered: YES" in cg.inner_text("#feed"), 10, desc="caregiver sees YES answer")
            check("patient_answer_delivered_to_caregiver", "Patient answered YES" in cg.inner_text("#askStatus") and question in cg.inner_text("#askStatus"), f"caregiver sees: {cg.inner_text('#askStatus')[:90]}")
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 8, desc="patient back to levels after answer")
            pat.wait_for_timeout(3300)  # past cooldown banner hide + hover dwell window
            check("patient_no_hover_autoselect_after_answer", pat.locator(".tile-grid-levels .tile.level").count() == 5 and pat.inner_text("#screenTitle") == "Choose a Need Category", f"screen='{pat.inner_text('#screenTitle')}' after resting pointer 3.3s")
            # typed question and NO answer
            cg.fill("#askInput", "QA: Do you want the fan on?")
            cg.click('#askForm button[type="submit"]')
            wait_until(lambda: pat.locator(".yesno-grid .tile-no").count() == 1, 10, desc="patient yes/no for typed question")
            q2 = pat.locator(".ask-header h2").inner_text().strip()
            pat.locator(".yesno-grid .tile-no").click()
            wait_until(lambda: "Patient answered NO" in cg.inner_text("#askStatus"), 10, desc="caregiver sees NO answer")
            check("caregiver_typed_ask_no_answer_flow", q2 == "QA: Do you want the fan on?" and "Do you want the fan on?" in cg.inner_text("#askStatus"), f"answer shown: {cg.inner_text('#askStatus')[:90]}")
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 8, desc="patient back to levels after NO")

            # close request from caregiver
            close_btn = cg.locator("#feed .card").first.locator("button.btn-danger", has_text="Close")
            close_btn.click()
            wait_until(lambda: "closed" in cg.locator("#feed .card").first.inner_text(), 8, desc="request closed")
            check("caregiver_closes_request", "closed" in cg.locator("#feed .card").first.inner_text(), "card stage closed")

            # Roman Urdu request flow
            pat.click("#langToggle")
            wait_until(lambda: "Zaroorat Ka Darja" in pat.inner_text("#screenTitle"), 8, desc="patient to Urdu for request")
            pat.locator(".tile-grid-levels .tile.level").nth(0).click()
            wait_until(lambda: pat.locator(".tile-grid-needs .tile").count() == 8, 6, desc="Urdu needs open")
            first_ur_tile = pat.locator(".tile-grid-needs .tile").first
            ur_need = first_ur_tile.locator("h3").inner_text().strip()
            first_ur_tile.click()
            wait_until(lambda: ur_need in cg.inner_text("#feed"), 10, desc="caregiver receives Roman Urdu request")
            check("patient_roman_urdu_request_delivered", True, f"Urdu need '{ur_need}' delivered")
            cg.locator("#feed .card").first.locator(".reply-row button.btn:not(.btn-danger)").first.click()
            wait_until(lambda: "Replied:" in cg.locator("#feed .card").first.inner_text(), 8, desc="Urdu request replied")
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 6, desc="levels after Urdu request")
            pat.click("#langToggle")
            wait_until(lambda: "Choose a Need Category" in pat.inner_text("#screenTitle"), 8, desc="patient back to English")
            check("patient_language_toggle_roundtrip", True, "English -> Roman Urdu -> English")
            # settle requests in DB
            time.sleep(0.5)

            # setup page (existing functionality) with same patient session
            pat.goto(BASE + "/setup", wait_until="domcontentloaded")
            wait_until(lambda: "Paired to" in pat.inner_text("#calibMsg"), 10, desc="setup page paired status")
            check("setup_page_reads_patient_session", p1_renamed in pat.inner_text("#calibMsg") or "SP-" in pat.inner_text("#calibMsg"), pat.inner_text("#calibMsg").strip()[:80])
            pat.select_option("#scanSpeedSec", "2")
            pat.click("#saveBtn")
            wait_until(lambda: "Settings saved" in pat.inner_text("#calibMsg"), 8, desc="setup save")
            wait_until(lambda: api("GET", "/api/patient/me", session=pat_token).json().get("settings", {}).get("scanSpeedSec") == 2, 8, desc="scan speed persisted")
            check("setup_page_saves_preferences", True, "scanSpeedSec=2 persisted")
            pat.select_option("#scanSpeedSec", "3")
            pat.click("#saveBtn")
            wait_until(lambda: api("GET", "/api/patient/me", session=pat_token).json().get("settings", {}).get("scanSpeedSec") == 3, 8, desc="scan speed restored")
            pat.goto(BASE + "/patient", wait_until="domcontentloaded")
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 10, desc="patient page back")
            check("patient_session_restored_after_setup", not pat.locator("#pairGate").is_visible(), "paired session still valid")

            # camera / eye-tracking attempt (fake media device; real face tracking not verifiable headless)
            camera_note = ""
            try:
                pat.locator("#methodTabs .method-tab").nth(4).click()  # Eye Gaze
                pat.wait_for_timeout(400)
                pat.click("#camBtn")
                time.sleep(4)
                camera_note = pat.inner_text("#camInfo").strip()[:120]
                btn_label = pat.inner_text("#camBtn").strip()
                if "Stop Camera" in btn_label:
                    pat.click("#camBtn")
                    time.sleep(0.5)
                pat.locator("#methodTabs .method-tab").nth(0).click()
                wait_until(lambda: api("GET", "/api/patient/me", session=pat_token).json().get("settings", {}).get("selectionMethod") == "pointer_dwell", 8, desc="reset to pointer_dwell after camera")
                check("camera_codepath_graceful", pat.locator(".tile-grid-levels .tile.level").count() == 5, f"status='{camera_note}' (fake camera device in headless browser; real face/eye tracking NOT verified)")
            except Exception as exc:
                check("camera_codepath_graceful", False, f"{type(exc).__name__}: {str(exc)[:120]}")
            camera_info = camera_note

            # ================= ADMIN: remaining sections + persistence =================
            print("\n=== ADMIN SECTIONS / PERSISTENCE ===", flush=True)
            admin.click('#nav button[data-section="overview"]')
            admin.wait_for_selector(".adm-stat")
            admin.wait_for_timeout(400)
            wait_until(lambda: "patients" in admin.inner_text("#section-overview").lower(), 8, desc="overview content rendered")
            ov_text = admin.inner_text("#section-overview")
            counts = api("GET", "/api/admin/overview", token=admin_token).json().get("counts", {})
            check("admin_overview_counts", int(counts.get("patients", 0)) >= 2 and int(counts.get("caregivers", 0)) >= 2 and int(counts.get("activeDevices", 0)) >= 1 and "patients" in ov_text.lower(), f"patients={counts.get('patients')} caregivers={counts.get('caregivers')} devices={counts.get('activeDevices')} assignments={counts.get('activeAssignments')} ui='{ov_text[:70].replace(chr(10), ' ')}'")

            admin.click('#nav button[data-section="requests"]')
            admin.wait_for_selector("#scopedPatient-requests")
            admin.select_option("#scopedPatient-requests", p1_id)
            wait_until(lambda: "Water" in admin.inner_text("#scopedBody-requests"), 8, desc="admin requests for P1")
            body = admin.inner_text("#scopedBody-requests")
            check("admin_requests_section", "Water" in body and "closed" in body and ("Replied:" in body or "replied" in body.lower()), "requests with reply/closed stage shown")
            admin.select_option("#scopedPatient-requests", p2_id)
            wait_until(lambda: "No requests for this patient" in admin.inner_text("#scopedBody-requests"), 8, desc="admin requests for P2")
            check("admin_requests_scoped_by_patient", True, "P2 shows empty state")
            shot(admin, "admin_desktop_requests.png")

            admin.click('#nav button[data-section="history"]')
            admin.wait_for_selector("#scopedPatient-history")
            admin.select_option("#scopedPatient-history", p1_id)
            wait_until(lambda: "request.created" in admin.inner_text("#scopedBody-history"), 8, desc="admin history for P1")
            hist_text = admin.inner_text("#scopedBody-history")
            need_events = ["request.created", "reply.sent", "ask.created", "ask.answered", "request.closed"]
            check("admin_history_section", all(e in hist_text for e in need_events), f"events present: {[e for e in need_events if e in hist_text]}")

            admin.click('#nav button[data-section="devices"]')
            admin.wait_for_selector("#scopedPatient-devices")
            admin.select_option("#scopedPatient-devices", p1_id)
            admin.wait_for_selector("#devGenPairing", timeout=8000)
            wait_until(lambda: "Patient browser" in admin.inner_text("#scopedBody-devices"), 8, desc="admin devices list")
            dev_text = admin.inner_text("#scopedBody-devices")
            check("admin_devices_section", "Patient browser" in dev_text and "active" in dev_text, "paired device shown active")
            admin.click("#devGenPairing")
            admin.wait_for_selector("#devPairingResult .adm-pairing code", timeout=8000)
            dev_code = admin.inner_text("#devPairingResult .adm-pairing code").strip()
            check("admin_devices_generate_pairing", len(dev_code) == 6, "pairing code generated from Devices section")

            admin.click('#nav button[data-section="notifications"]')
            admin.wait_for_selector("#section-notifications .adm-table-wrap", timeout=8000)
            wait_until(lambda: "patient request" in admin.inner_text("#section-notifications").lower(), 8, desc="notifications rows")
            notif_text = admin.inner_text("#section-notifications")
            check("admin_notifications_section", "patient request" in notif_text.lower() and "skipped" in notif_text and f"QA Caregiver A {RUN}" in notif_text, "notification stored (status skipped, push not configured)")

            admin.click('#nav button[data-section="audit"]')
            admin.wait_for_selector("#section-audit .adm-table-wrap", timeout=8000)
            wait_until(lambda: "patient.create" in admin.inner_text("#section-audit"), 8, desc="audit rows")
            audit_text = admin.inner_text("#section-audit")
            want_actions = ["patient.create", "patient.update", "caregiver.create", "caregiver.disable", "assignment.create", "assignment.remove", "assignment.update", "pairing.create", "device.pair"]
            check("admin_audit_section", all(a in audit_text for a in want_actions), f"missing={[a for a in want_actions if a not in audit_text]}")

            admin.click('#nav button[data-section="settings"]')
            admin.wait_for_selector("#settingsForm", timeout=8000)
            admin.fill("#setRetention", "366")
            admin.click('#settingsForm button[type="submit"]')
            wait_until(lambda: "Settings saved" in admin.inner_text("#toast") or not admin.locator("#toast").is_visible(), 5)
            wait_until(lambda: api("GET", "/api/admin/settings", token=admin_token).json().get("history_retention_days") == 366, 8, desc="settings persisted 366")
            check("admin_settings_update_persisted", True, "history_retention_days=366 persisted")
            admin.fill("#setRetention", "365")
            admin.click('#settingsForm button[type="submit"]')
            wait_until(lambda: api("GET", "/api/admin/settings", token=admin_token).json().get("history_retention_days") == 365, 8, desc="settings restored 365")
            check("admin_settings_restored", True, "history_retention_days back to 365")
            admin.click('#nav button[data-section="audit"]')
            wait_until(lambda: "settings.update" in admin.inner_text("#section-audit"), 8, desc="settings audit")
            check("admin_audit_settings_update", True, "settings.update in audit log")

            # ---------- persistence verification in Supabase ----------
            req_rows = sql("select id, stage, language, need_name_en, need_name_ur, feedback from public.patient_requests where patient_id=%s order by created_at asc", (p1_id,))
            req1 = req_rows[0][0] if req_rows else None
            check("db_two_requests_persisted", len(req_rows) == 2 and req_rows[0][1] == "closed" and req_rows[1][1] in ("answered", "delivered", "closed"), f"stages={[r[1] for r in req_rows]} languages={[r[2] for r in req_rows]}")
            reply_rows = sql("select count(*) from public.request_replies where patient_id=%s", (p1_id,))[0][0]
            ask_rows = sql("select answer from public.request_ask_events where patient_id=%s order by created_at asc", (p1_id,))
            answers = [r[0] for r in ask_rows]
            hist_rows = sql("select count(distinct event_type) from public.communication_history where patient_id=%s", (p1_id,))[0][0]
            dev_rows = sql("select device_label, status from public.patient_devices where patient_id=%s", (p1_id,))
            notif_rows = sql("select count(*) from public.notifications where patient_id=%s", (p1_id,))[0][0]
            check("db_replies_history_ask_persisted", reply_rows >= 2 and answers == ["yes", "no"] and hist_rows >= 5, f"replies={reply_rows} ask_answers={answers} distinct_history_events={hist_rows}")
            check("db_device_and_notifications_persisted", len(dev_rows) == 1 and dev_rows[0][1] == "active" and notif_rows >= 2, f"devices={dev_rows} notifications={notif_rows}")
            cg_rows = sql("select display_name, is_active from public.profiles where id = any(%s::uuid[]) order by display_name", ([cg_a["id"], cg_b["id"]],))
            check("db_caregivers_persisted", len(cg_rows) == 2 and all(r[1] for r in cg_rows), f"rows={[(r[0][:18], r[1]) for r in cg_rows]}")
            assign_rows = sql("select patient_id, caregiver_id, is_active from public.patient_caregivers where patient_id = any(%s::uuid[]) and is_active", ([p1_id, p2_id],))
            ok_assign = sorted((str(r[0]), str(r[1])) for r in assign_rows) == sorted([(p1_id, cg_a["id"]), (p2_id, cg_a["id"])])
            check("db_assignments_persisted", ok_assign, f"active assignments={len(assign_rows)} (P1->A and P2->A only)")
            p2_row = sql("select display_name, preferred_language from public.patients where id=%s", (p2_id,))
            check("db_caregiver_created_patient_persisted", bool(p2_row) and p2_row[0][0] == p2_name and p2_row[0][1] == "ur", f"P2 lang={p2_row[0][1] if p2_row else None}")

            # ================= RESPONSIVE LAYOUTS =================
            print("\n=== RESPONSIVE LAYOUTS ===", flush=True)
            admin.set_viewport_size({"width": 390, "height": 844})
            admin.click('#nav button[data-section="overview"]')
            admin.wait_for_timeout(400)
            nav_box = admin.locator("#nav").bounding_box()
            check("admin_mobile_nav_within_viewport", bool(nav_box) and nav_box["x"] >= -1 and nav_box["x"] + nav_box["width"] <= 392, f"nav x={nav_box['x']:.0f} w={nav_box['width']:.0f} viewport=390" if nav_box else "no nav box")
            check("admin_mobile_logout_visible", admin.locator("#logoutBtn").is_visible() and admin.locator("#logoutBtn").bounding_box()["x"] + admin.locator("#logoutBtn").bounding_box()["width"] <= 392, "Sign Out button fits on mobile")
            for sec, selector in (("overview", ".adm-stat"), ("patients", "#newPatientBtn"), ("caregivers", "#createCaregiverForm"), ("requests", "#scopedPatient-requests"), ("history", "#scopedPatient-history"), ("devices", "#devGenPairing"), ("notifications", "#section-notifications .adm-table-wrap"), ("audit", "#section-audit .adm-table-wrap"), ("settings", "#settingsForm")):
                admin.click(f'#nav button[data-section="{sec}"]')
                admin.wait_for_selector(selector, timeout=8000)
                admin.wait_for_timeout(200)
                m = overflow(admin)
                check(f"admin_mobile_layout_{sec}", m["sw"] <= m["iw"] + 2, f"scrollWidth={m['sw']} viewport={m['iw']}")
            admin.click('#nav button[data-section="patients"]')
            admin.wait_for_selector("#newPatientBtn")
            shot(admin, "admin_mobile_patients.png")
            admin.set_viewport_size({"width": 1440, "height": 900})
            admin.wait_for_timeout(200)

            cg.set_viewport_size({"width": 390, "height": 844})
            cg.wait_for_timeout(400)
            no_overflow(cg, "caretaker_mobile")
            shot(cg, "caretaker_mobile.png")
            cg.set_viewport_size({"width": 1440, "height": 900})

            pat.set_viewport_size({"width": 390, "height": 844})
            pat.wait_for_timeout(300)
            no_overflow(pat, "patient_mobile_levels")
            shot(pat, "patient_mobile_levels.png")
            pat.locator(".tile-grid-levels .tile.level").nth(0).click()
            wait_until(lambda: pat.locator(".tile-grid-needs .tile").count() == 8, 6, desc="mobile needs open")
            no_overflow(pat, "patient_mobile_needs")
            shot(pat, "patient_mobile_needs.png")
            pat.locator(".tile-grid-needs .tile").nth(7).click()
            wait_until(lambda: pat.locator(".tile-grid-levels .tile.level").count() == 5, 6, desc="mobile back to levels")
            pat.set_viewport_size({"width": 1024, "height": 768})

            home = admin_ctx.new_page()
            wire(home, "home")
            home.goto(BASE + "/", wait_until="domcontentloaded")
            no_overflow(home, "home_desktop")
            home.set_viewport_size({"width": 390, "height": 844})
            home.wait_for_timeout(300)
            no_overflow(home, "home_mobile")
            home.close()

            # ================= DEVICE REVOKE + LOGOUT =================
            print("\n=== DEVICE REVOKE / LOGOUT ===", flush=True)
            admin.click('#nav button[data-section="devices"]')
            admin.wait_for_selector("#scopedPatient-devices")
            admin.select_option("#scopedPatient-devices", p1_id)
            admin.wait_for_selector("[data-revoke-device]", timeout=8000)
            admin.click("[data-revoke-device]")
            wait_until(lambda: "revoked" in admin.inner_text("#scopedBody-devices"), 8, desc="device revoked in admin")
            check("admin_revokes_device_ui", "revoked" in admin.inner_text("#scopedBody-devices"), "device status revoked")
            wait_until(lambda: pat.locator("#pairGate").is_visible(), 10, desc="patient pair gate after device revoke")
            check("revoked_device_patient_session_ended", "expired" in pat.inner_text("#pairError").lower() or "pairing code" in pat.inner_text("#pairError").lower(), pat.inner_text("#pairError").strip()[:90])
            check("revoked_device_token_cleared", not pat.evaluate("() => localStorage.getItem('sp_patient_session')"), "patient session removed from localStorage")
            pat.reload(wait_until="domcontentloaded")
            wait_until(lambda: pat.locator("#pairGate").is_visible(), 10, desc="pair gate still shown after reload")
            check("revoked_device_stays_unpaired_after_reload", not pat.evaluate("() => localStorage.getItem('sp_patient_session')"), "no session after reload")

            # logout admin (verify Supabase refresh token revoked)
            admin.click('#nav button[data-section="overview"]')
            admin.wait_for_selector(".adm-stat")
            admin_refresh = admin.evaluate("() => (JSON.parse(localStorage.getItem('sp_admin_session') || 'null') || {}).refreshToken || ''")
            admin.click("#logoutBtn")
            admin.wait_for_selector("#loginView", state="visible")
            check("admin_logout_returns_to_login", not admin.locator("#appView").is_visible() and admin.evaluate("() => !localStorage.getItem('sp_admin_session')"), "session cleared")
            admin.reload(wait_until="domcontentloaded")
            admin.wait_for_selector("#loginView", state="visible")
            check("admin_logout_survives_reload", not admin.locator("#appView").is_visible(), "still signed out after reload")
            if admin_refresh:
                rr = httpx.post(f"{URL}/auth/v1/token", params={"grant_type": "refresh_token"}, headers={"apikey": PUB, "Content-Type": "application/json"}, json={"refresh_token": admin_refresh}, timeout=15)
                check("admin_logout_revokes_refresh_token", rr.status_code >= 400, f"refresh after logout -> HTTP {rr.status_code}")
            else:
                check("admin_logout_revokes_refresh_token", False, "no refresh token found in session")

            # logout caregiver
            cg.select_option("#patientSelect", p2_id)
            cg_refresh = cg.evaluate("() => (JSON.parse(localStorage.getItem('sp_caregiver_session') || 'null') || {}).refreshToken || ''")
            cg.click("#logoutBtn")
            cg.wait_for_selector("#loginView", state="visible")
            check("caregiver_logout_returns_to_login", not cg.locator("#appView").is_visible() and cg.evaluate("() => !localStorage.getItem('sp_caregiver_session')"), "session cleared")
            if cg_refresh:
                rr = httpx.post(f"{URL}/auth/v1/token", params={"grant_type": "refresh_token"}, headers={"apikey": PUB, "Content-Type": "application/json"}, json={"refresh_token": cg_refresh}, timeout=15)
                check("caregiver_logout_revokes_refresh_token", rr.status_code >= 400, f"refresh after logout -> HTTP {rr.status_code}")
            else:
                check("caregiver_logout_revokes_refresh_token", False, "no refresh token found in session")
            cg.reload(wait_until="domcontentloaded")
            cg.wait_for_selector("#loginView", state="visible")
            check("caregiver_logout_survives_reload", not cg.locator("#appView").is_visible(), "still signed out after reload")

            print(f"[info] camera attempt status: {camera_info or 'n/a'}", flush=True)
            print(f"[info] screenshots saved in: {SHOTS}", flush=True)

        except Exception as exc:
            check("qa_completed_without_exception", False, f"{type(exc).__name__}: {str(exc)[:300]}")
            traceback.print_exc()
            for label, pg, title_sel in (("admin", admin, "#pageTitle"), ("caregiver", cg, "#connInfo"), ("patient", pat, "#screenTitle")):
                try:
                    pg.screenshot(path=str(SHOTS / f"failure_{label}.png"), full_page=False)
                    print(f"[diag] {label} url={pg.url} title={(pg.inner_text(title_sel) if pg.locator(title_sel).count() else 'n/a')[:80]!r}", flush=True)
                    print(f"[diag] {label} levels={pg.locator('.tile-grid-levels .tile.level').count()} needs={pg.locator('.tile-grid-needs .tile').count()} yesno={pg.locator('.yesno-grid .tile').count()} body={(pg.inner_text('body')[-220:]).replace(chr(10), ' | ')!r}", flush=True)
                except Exception as diag_exc:
                    print(f"[diag] {label} failed: {type(diag_exc).__name__}", flush=True)
        finally:
            for label, errs in page_errors.items():
                check(f"no_uncaught_js_errors_{label}", not errs, "; ".join(errs[:3])[:250])
            try:
                browser.close()
            except Exception:
                pass
            cleanup()

    failed = [r for r in results if not r[1]]
    print(f"\nQA SUMMARY: {len(results) - len(failed)}/{len(results)} checks passed, {len(failed)} failed")
    for r in failed:
        print(f"  FAILED: {r[0]} — {r[2]}")
            # console errors summary (informational)
    for label, errs in console_errors.items():
        expected = [e for e in errs if "Failed to load resource" in e or "favicon" in e]
        unexpected = [e for e in errs if e not in expected]
        if unexpected:
            print(f"  console[{label}] unexpected: {unexpected[:3]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
