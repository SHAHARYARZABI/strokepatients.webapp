"""Live integration test against the real Supabase backend (PostgREST + Auth + Postgres).

Runs the FastAPI app in-process with DATA_BACKEND=supabase and real Supabase Auth
users. Tests RBAC, caregiver isolation, pairing, WebSocket flow, persistence,
"restart" persistence and PostgREST RLS using real signed-in JWTs.

Test fixtures are prefixed with sp-livetest- / LIVETEST- and are removed in
finally (only rows created by this test). The admin account is never touched.
"""
from __future__ import annotations

import json
import os
import re
import sys
import uuid
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["LLM_PROVIDER"] = "template"

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.config import get_settings  # noqa: E402
from backend.main import create_app  # noqa: E402
from backend.supabase_client import SupabaseClient  # noqa: E402
from scripts._dbutil import connect  # noqa: E402

URL = os.environ["SUPABASE_URL"].rstrip("/")
PUB = os.environ["SUPABASE_PUBLISHABLE_KEY"]
SEC = os.environ["SUPABASE_SECRET_KEY"]
STATE_FILE = ROOT / ".livetest_state.json"

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)
    return ok


def sign_in(email: str, password: str) -> str:
    r = httpx.post(
        f"{URL}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": PUB, "Content-Type": "application/json"},
        json={"email": email, "password": password},
        timeout=20,
    )
    if r.status_code != 200:
        raise RuntimeError(f"sign-in failed for {email}: status={r.status_code}")
    return r.json()["access_token"]


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def recv_until(ws, wanted: str, limit: int = 30) -> dict:
    last = None
    for _ in range(limit):
        msg = ws.receive_json()
        last = msg
        if isinstance(msg, dict) and msg.get("type") == wanted:
            return msg
        if isinstance(msg, dict) and msg.get("type") == "error" and wanted != "error":
            raise AssertionError(f"WS error while waiting for {wanted}: {msg}")
    raise AssertionError(f"Did not receive {wanted!r}; last={last!r}")


def pick_need_id(client: TestClient) -> str:
    d = client.get("/api/needs").json()
    needs = d.get("needs")
    if isinstance(needs, list) and needs:
        n = needs[0]
        return str(n.get("id") or n.get("needId") or "")
    if isinstance(needs, dict) and needs:
        k, v = next(iter(needs.items()))
        return str((v.get("id") if isinstance(v, dict) else None) or k)
    levels = d.get("levels") or []
    if levels and isinstance(levels[0], dict):
        for n in levels[0].get("needs", []):
            if isinstance(n, dict) and n.get("id"):
                return str(n["id"])
    raise RuntimeError("Could not find a need id in /api/needs")


def is_denied(resp: httpx.Response | object) -> bool:
    status = getattr(resp, "status_code", 0)
    return status in (401, 403)


def cleanup(state: dict) -> None:
    pids = [p for p in state.get("patientIds", []) if p]
    cids = [c for c in state.get("caregiverIds", []) if c]
    print(f"\n[cleanup] removing live-test fixtures: patients={len(pids)} caregivers={len(cids)}", flush=True)
    if pids:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("delete from public.patients where id = any(%s::uuid[])", (pids,))
            conn.commit()
    db = SupabaseClient(URL, SEC)
    try:
        for cid in cids:
            try:
                db.auth_delete_user(cid)
            except Exception as exc:
                print(f"[cleanup] auth delete failed for {cid[:8]}…: {type(exc).__name__}", flush=True)
    finally:
        db.close()
    with connect() as conn:
        with conn.cursor() as cur:
            if pids:
                cur.execute("select count(*) from public.patients where id = any(%s::uuid[])", (pids,))
                left_p = cur.fetchone()[0]
            else:
                left_p = 0
            if cids:
                cur.execute("select count(*) from public.profiles where id = any(%s::uuid[])", (cids,))
                left_c = cur.fetchone()[0]
            else:
                left_c = 0
    try:
        STATE_FILE.unlink()
    except FileNotFoundError:
        pass
    print(f"[cleanup] remaining test patients={left_p} test profiles={left_c} (audit logs kept)", flush=True)


def main() -> int:
    s = get_settings()
    if s.data_backend != "supabase":
        print("DATA_BACKEND is not supabase; aborting live test.")
        return 2
    admin_email = os.environ["ADMIN_EMAIL"]
    admin_password = os.environ["ADMIN_PASSWORD"]
    run = uuid.uuid4().hex[:6]
    password = "Lt-" + uuid.uuid4().hex + "!9"
    state: dict = {"patientIds": [], "caregiverIds": [], "run": run}
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")

    first_client: TestClient | None = None
    second_client: TestClient | None = None
    try:
        # ---------- 1. Admin auth via real Supabase Auth + FastAPI ----------
        admin_token = sign_in(admin_email, admin_password)
        check("admin_sign_in_supabase_auth", bool(admin_token), "password grant with publishable key")

        app = create_app()
        first_client = TestClient(app)
        client = first_client.__enter__()
        health = client.get("/api/health").json()
        check("health_backend_supabase", health.get("ok") is True and health.get("dataBackend") == "supabase", f"dataBackend={health.get('dataBackend')}")
        cfg = client.get("/api/config").json()
        check("config_no_secret", SEC not in json.dumps(cfg) and cfg.get("supabasePublishableKey") == PUB, "config exposes only URL + publishable key")

        r = client.get("/api/auth/me", headers=bearer(admin_token))
        check("admin_me", r.status_code == 200 and r.json().get("role") == "admin" and r.json().get("email") == admin_email, f"status={r.status_code} role={r.json().get('role') if r.status_code == 200 else 'n/a'}")
        check("unauthenticated_admin_denied", client.get("/api/admin/patients").status_code == 401, "401 without token")
        check("invalid_token_denied", client.get("/api/auth/me", headers=bearer("not-a-jwt")).status_code == 401, "401 with invalid token")

        # ---------- 2. Create caregivers (real Auth users + profiles) ----------
        cg_a_email = f"sp-livetest-cg-a-{run}@example.com"
        cg_b_email = f"sp-livetest-cg-b-{run}@example.com"
        r = client.post("/api/admin/caregivers", headers=bearer(admin_token), json={
            "email": cg_a_email, "displayName": f"LIVETEST Caregiver A {run}", "phone": "+920000000001",
            "temporaryPassword": password, "canCreatePatients": True,
        })
        check("admin_creates_caregiver_a", r.status_code == 201, f"status={r.status_code}")
        cg_a = r.json() if r.status_code == 201 else {}
        if cg_a.get("id"):
            state["caregiverIds"].append(cg_a["id"]); STATE_FILE.write_text(json.dumps(state), encoding="utf-8")

        r = client.post("/api/admin/caregivers", headers=bearer(admin_token), json={
            "email": cg_b_email, "displayName": f"LIVETEST Caregiver B {run}", "phone": "+920000000002",
            "temporaryPassword": password, "canCreatePatients": True,
        })
        check("admin_creates_caregiver_b", r.status_code == 201, f"status={r.status_code}")
        cg_b = r.json() if r.status_code == 201 else {}
        if cg_b.get("id"):
            state["caregiverIds"].append(cg_b["id"]); STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
        if not (cg_a.get("id") and cg_b.get("id")):
            raise RuntimeError("Caregiver setup failed; stopping before dependent checks")

        dup = client.post("/api/admin/caregivers", headers=bearer(admin_token), json={
            "email": cg_a_email, "displayName": "Dup", "temporaryPassword": password, "canCreatePatients": True,
        })
        check("duplicate_caregiver_email_409", dup.status_code == 409, f"status={dup.status_code}")

        cg_a_token = sign_in(cg_a_email, password)
        cg_b_token = sign_in(cg_b_email, password)
        me_a = client.get("/api/auth/me", headers=bearer(cg_a_token))
        me_b = client.get("/api/auth/me", headers=bearer(cg_b_token))
        check("caregiver_sign_in_and_me", me_a.status_code == 200 and me_a.json().get("role") == "caregiver" and me_b.status_code == 200 and me_b.json().get("role") == "caregiver", "both caregivers sign in and resolve as caregiver")
        check("caregiver_profile_phone_persisted", me_a.json().get("phone") == "+920000000001", f"phone={me_a.json().get('phone')}")

        # ---------- 3. Patient creation + isolation ----------
        r = client.post("/api/caregiver/patients", headers=bearer(cg_a_token), json={
            "displayName": f"LIVETEST Patient A {run}", "preferredLanguage": "en", "selectionMethod": "pointer_dwell", "notes": "live test patient",
        })
        check("caregiver_a_creates_patient", r.status_code == 201, f"status={r.status_code}")
        if r.status_code != 201:
            print(r.text[:300])
            raise RuntimeError("patient creation failed")
        created = r.json()
        p1 = created["patient"]
        state["patientIds"].append(p1["id"]); STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
        check("patient_code_format", bool(re.fullmatch(r"SP-[A-Z0-9]{6}", p1.get("patientCode", ""))), f"patientCode={p1.get('patientCode')}")
        assign_a = created.get("assignments") or []
        check("creator_auto_assigned_only", len(assign_a) == 1 and assign_a[0].get("caregiverId") == cg_a["id"], f"assignments={[(a.get('caregiverId') == cg_a['id']) for a in assign_a]}")

        # Admin creates an unassigned patient P2
        r = client.post("/api/admin/patients", headers=bearer(admin_token), json={
            "displayName": f"LIVETEST Patient B {run}", "preferredLanguage": "ur", "selectionMethod": "key_button", "caregiverIds": [],
        })
        check("admin_creates_patient", r.status_code == 201, f"status={r.status_code}")
        if r.status_code != 201:
            print(r.text[:300])
            raise RuntimeError("admin patient creation failed")
        p2 = r.json()["patient"]
        state["patientIds"].append(p2["id"]); STATE_FILE.write_text(json.dumps(state), encoding="utf-8")

        detail = client.get(f"/api/admin/patients/{p1['id']}", headers=bearer(admin_token))
        d = detail.json() if detail.status_code == 200 else {}
        check("admin_patient_detail", detail.status_code == 200 and d.get("patient", {}).get("id") == p1["id"] and len(d.get("assignments", [])) == 1, f"status={detail.status_code}")

        # Caregiver B isolation on REST
        b_list = client.get("/api/caregiver/patients", headers=bearer(cg_b_token))
        check("caregiver_b_list_excludes_p1", b_list.status_code == 200 and all(x.get("id") != p1["id"] for x in b_list.json()), f"count={len(b_list.json()) if b_list.status_code == 200 else 'n/a'}")
        denied_checks = [
            ("get_patient", client.get(f"/api/caregiver/patients/{p1['id']}", headers=bearer(cg_b_token)), 404),
            ("state", client.get(f"/api/caregiver/patients/{p1['id']}/state", headers=bearer(cg_b_token)), 404),
            ("requests", client.get(f"/api/caregiver/patients/{p1['id']}/requests", headers=bearer(cg_b_token)), 404),
            ("history", client.get(f"/api/caregiver/patients/{p1['id']}/history", headers=bearer(cg_b_token)), 404),
            ("settings", client.get(f"/api/caregiver/patients/{p1['id']}/settings", headers=bearer(cg_b_token)), 404),
            ("devices", client.get(f"/api/caregiver/patients/{p1['id']}/devices", headers=bearer(cg_b_token)), 404),
            ("patch", client.patch(f"/api/caregiver/patients/{p1['id']}", headers=bearer(cg_b_token), json={"displayName": "HACK"}), 404),
            ("pairing_code", client.post(f"/api/caregiver/patients/{p1['id']}/pairing-codes", headers=bearer(cg_b_token), json={}), 404),
            ("ask", client.post(f"/api/caregiver/patients/{p1['id']}/ask", headers=bearer(cg_b_token), json={"question": "hi", "language": "en"}), 404),
        ]
        bad = [(n, rr.status_code) for n, rr, want in denied_checks if rr.status_code != want]
        check("caregiver_b_cannot_touch_p1_rest", not bad, f"{len(denied_checks)} routes checked; wrong={bad}")

        a_list = client.get(f"/api/caregiver/patients/{p1['id']}", headers=bearer(cg_a_token))
        check("caregiver_a_can_touch_p1", a_list.status_code == 200, f"status={a_list.status_code}")
        check("caregiver_a_cannot_touch_unassigned_p2", client.get(f"/api/caregiver/patients/{p2['id']}", headers=bearer(cg_a_token)).status_code == 404, "404 for unassigned patient")

        # Caregiver role cannot use admin endpoints
        admin_tries = [
            client.get("/api/admin/patients", headers=bearer(cg_a_token)),
            client.post("/api/admin/patients", headers=bearer(cg_a_token), json={"displayName": "X", "preferredLanguage": "en"}),
            client.post("/api/admin/caregivers", headers=bearer(cg_a_token), json={"email": f"sp-livetest-x-{run}@example.com", "displayName": "X", "temporaryPassword": password, "canCreatePatients": True}),
            client.get("/api/admin/audit-logs", headers=bearer(cg_a_token)),
            client.get("/api/admin/settings", headers=bearer(cg_a_token)),
            client.patch("/api/admin/settings", headers=bearer(cg_a_token), json={"settings": {"default_language": "ur"}}),
            client.post(f"/api/admin/patients/{p1['id']}/archive", headers=bearer(cg_a_token)),
        ]
        check("caregiver_cannot_use_admin_endpoints", all(rr.status_code == 403 for rr in admin_tries), f"statuses={[rr.status_code for rr in admin_tries]}")

        # Assignment lifecycle: assign B to P2, verify access, then remove and verify revocation
        r = client.post(f"/api/admin/patients/{p2['id']}/caregivers", headers=bearer(admin_token), json={"caregiverId": cg_b["id"], "relationshipLabel": "Nurse"})
        check("admin_assigns_b_to_p2", r.status_code == 201, f"status={r.status_code}")
        check("caregiver_b_sees_p2_after_assignment", client.get(f"/api/caregiver/patients/{p2['id']}", headers=bearer(cg_b_token)).status_code == 200, "200 while assigned")
        r = client.delete(f"/api/admin/patients/{p2['id']}/caregivers/{cg_b['id']}", headers=bearer(admin_token))
        check("admin_removes_b_from_p2", r.status_code == 200, f"status={r.status_code}")
        check("caregiver_b_loses_p2_immediately", client.get(f"/api/caregiver/patients/{p2['id']}", headers=bearer(cg_b_token)).status_code == 404, "404 after removal")

        # ---------- 4. Pairing ----------
        r = client.post(f"/api/caregiver/patients/{p1['id']}/pairing-codes", headers=bearer(cg_a_token), json={"ttlMinutes": 10})
        check("caregiver_generates_pairing_code", r.status_code == 201, f"status={r.status_code}")
        pairing = r.json() if r.status_code == 201 else {}
        code = pairing.get("code", "")
        check("pairing_code_shape", bool(re.fullmatch(r"[A-Z0-9]{6}", code)), f"code length={len(code)}")
        r_uuid = client.post("/api/patient/pair", json={"code": p1["id"]})
        r_pcode = client.post("/api/patient/pair", json={"code": p1["patientCode"]})
        check("patient_id_alone_denied", r_uuid.status_code in (400, 422) and r_pcode.status_code in (400, 422) and "patientToken" not in r_uuid.text and "patientToken" not in r_pcode.text, f"statuses={r_uuid.status_code},{r_pcode.status_code} (Patient ID and patient code rejected)")
        r = client.post("/api/patient/pair", json={"code": code, "deviceLabel": "LIVETEST Tablet"})
        check("patient_pairs_with_code", r.status_code == 200 and r.json().get("patient", {}).get("id") == p1["id"], f"status={r.status_code}")
        paired = r.json() if r.status_code == 200 else {}
        patient_token = paired.get("patientToken", "")
        check("patient_token_issued", len(patient_token) >= 32, f"token length={len(patient_token)}")
        check("pairing_code_single_use", client.post("/api/patient/pair", json={"code": code}).status_code == 400, "400 on reuse")
        bad_code = "ZZZZZZ" if code != "ZZZZZZ" else "YYYYYY"
        check("wrong_pairing_code_rejected", client.post("/api/patient/pair", json={"code": bad_code}).status_code == 400, "400 on wrong code")
        r = client.get("/api/patient/me", headers={"X-Patient-Session": patient_token})
        check("patient_session_me", r.status_code == 200 and r.json().get("patient", {}).get("id") == p1["id"], f"status={r.status_code}")

        # ---------- 5. WebSocket flow (real JWT -> tickets, live persistence) ----------
        need_id = pick_need_id(client)
        check("need_id_available", bool(need_id), f"needId={need_id}")
        ta = client.post("/api/ws/ticket", headers=bearer(cg_a_token)).json()
        tb = client.post("/api/ws/ticket", headers=bearer(cg_b_token)).json()
        tp = client.post("/api/ws/ticket", headers={"X-Patient-Session": patient_token}).json()
        check("ws_tickets_issued", ta.get("role") == "caregiver" and tb.get("role") == "caregiver" and tp.get("role") == "patient", "staff + patient tickets")

        request_id = None
        ask_id = None
        with ExitStack() as stack:
            ws_p = stack.enter_context(client.websocket_connect(f"/ws?ticket={tp['ticket']}"))
            sync_p = recv_until(ws_p, "sync")
            check("patient_ws_initial_sync", sync_p.get("patient", {}).get("id") == p1["id"], "scoped sync for patient")

            ws_a = stack.enter_context(client.websocket_connect(f"/ws?ticket={ta['ticket']}"))
            connected_a = ws_a.receive_json()
            check("caregiver_a_ws_connected", connected_a.get("type") == "connected" and connected_a.get("role") == "caregiver", f"type={connected_a.get('type')}")
            ws_a.send_json({"type": "subscribe", "patientId": p1["id"]})
            sync_a = recv_until(ws_a, "sync")
            check("caregiver_a_subscribes", sync_a.get("patient", {}).get("id") == p1["id"], "sync received")

            ws_b = stack.enter_context(client.websocket_connect(f"/ws?ticket={tb['ticket']}"))
            connected_b = ws_b.receive_json()
            ws_b.send_json({"type": "subscribe", "patientId": p1["id"]})
            err_b = recv_until(ws_b, "error")
            check("caregiver_b_ws_subscribe_denied", "Not authorized" in err_b.get("message", ""), f"message={err_b.get('message')}")
            # confirm B's queue is otherwise empty (no broadcast leak)
            ws_b.send_json({"type": "ping"})
            pong_b = ws_b.receive_json()
            check("caregiver_b_receives_no_patient_events", pong_b.get("type") == "pong", f"next message after error was {pong_b.get('type')}")

            ws_p.send_json({"type": "request", "needId": need_id, "language": "en", "selectionMethod": "key_button"})
            ack = recv_until(ws_p, "request:ack")
            request_id = ack.get("requestId")
            new_req = recv_until(ws_a, "request:new")
            req = new_req.get("request") or {}
            check("patient_request_ack_and_delivery", bool(request_id) and req.get("id") == request_id and req.get("stage") in ("delivered", "created"), f"requestId={request_id} stage={req.get('stage')}")
            recv_until(ws_p, "request:new")

            # Caregiver B attempts to reply/ask over WS
            ws_b.send_json({"type": "reply", "requestId": request_id, "replyText": "HACK"})
            eb1 = recv_until(ws_b, "error")
            ws_b.send_json({"type": "ask", "patientId": p1["id"], "question": "HACK?", "language": "en"})
            eb2 = recv_until(ws_b, "error")
            check("caregiver_b_ws_actions_denied", "Not authorized" in eb1.get("message", "") and "Not authorized" in eb2.get("message", ""), f"{eb1.get('message')} / {eb2.get('message')}")

            # REST reply by B must be 404; REST reply and ask by A must work
            rb = client.post(f"/api/caregiver/patients/{p1['id']}/requests/{request_id}/replies", headers=bearer(cg_b_token), json={"replyText": "HACK"})
            check("caregiver_b_rest_reply_denied", rb.status_code == 404, f"status={rb.status_code}")
            ra = client.post(f"/api/caregiver/patients/{p1['id']}/requests/{request_id}/replies", headers=bearer(cg_a_token), json={"replyText": "LIVETEST REST reply from A"})
            check("caregiver_a_rest_reply", ra.status_code == 201, f"status={ra.status_code}")
            p_rest = recv_until(ws_p, "reply:new")
            check("patient_ws_receives_rest_reply", p_rest.get("replyText") == "LIVETEST REST reply from A", f"replyText={p_rest.get('replyText')}")

            # WS reply by A
            ws_a.send_json({"type": "reply", "requestId": request_id, "replyText": "LIVETEST WS reply from A"})
            p_reply = recv_until(ws_p, "reply:new")
            a_reply_ack = recv_until(ws_a, "reply:ack")
            check("ws_reply_patient_receives", p_reply.get("replyText") == "LIVETEST WS reply from A" and a_reply_ack.get("requestId") == request_id, "reply:new to patient, reply:ack to caregiver")

            # Ask + answer
            ws_a.send_json({"type": "ask", "patientId": p1["id"], "question": "LIVETEST: Are you comfortable?", "language": "en", "requestId": request_id})
            p_ask = recv_until(ws_p, "ask:new")
            a_ask_ack = recv_until(ws_a, "ask:ack")
            ask_obj = p_ask.get("ask") or {}
            ask_id = ask_obj.get("askId") or ask_obj.get("id")
            check("ws_ask_delivered", bool(ask_id) and a_ask_ack.get("askId") == ask_id, f"askId={ask_id} question={ask_obj.get('question')}")
            ws_p.send_json({"type": "answer", "askId": ask_id, "value": "yes"})
            ans_ack = recv_until(ws_p, "answer:ack")
            a_ans = recv_until(ws_a, "answer:new")
            check("ws_answer_flow", ans_ack.get("askId") == ask_id and (a_ans.get("ask") or {}).get("answer") == "yes", f"ack={ans_ack.get('askId') == ask_id} answer={(a_ans.get('ask') or {}).get('answer')}")

            # Feedback, settings, reset order, close
            ws_p.send_json({"type": "request:feedback", "requestId": request_id, "feedback": "helpful"})
            p_fb = recv_until(ws_p, "request:update")
            check("ws_feedback", (p_fb.get("request") or {}).get("feedback") == "helpful", f"feedback={(p_fb.get('request') or {}).get('feedback')}")
            ws_p.send_json({"type": "settings:update", "settings": {"language": "ur", "scanSpeedSec": 4}})
            p_set = recv_until(ws_p, "settings:update")
            check("ws_settings_update", (p_set.get("settings") or {}).get("language") == "ur" and (p_set.get("settings") or {}).get("scanSpeedSec") == 4, f"language={(p_set.get('settings') or {}).get('language')} scanSpeedSec={(p_set.get('settings') or {}).get('scanSpeedSec')}")
            ws_p.send_json({"type": "request:feedback", "requestId": request_id, "feedback": "needs_edit"})
            recv_until(ws_p, "request:update")
            ws_p.send_json({"type": "request:feedback", "requestId": request_id, "feedback": "helpful"})
            recv_until(ws_p, "request:update")

            ws_a.send_json({"type": "request:close", "requestId": request_id})
            p_close = recv_until(ws_p, "request:update")
            check("ws_close_request", (p_close.get("request") or {}).get("stage") == "closed", f"stage={(p_close.get('request') or {}).get('stage')}")

        # ---------- 6. Persistence checks in PostgreSQL ----------
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select stage, feedback, message_text, source from public.patient_requests where id=%s", (request_id,))
                row = cur.fetchone()
                check("db_request_persisted", bool(row) and row[0] == "closed" and row[1] == "helpful" and len(row[2]) >= 1, f"stage={row[0] if row else None} feedback={row[1] if row else None} source={row[3] if row else None}")
                cur.execute("select count(*) from public.request_replies where request_id=%s", (request_id,))
                replies_n = cur.fetchone()[0]
                check("db_replies_persisted", replies_n == 2, f"replies={replies_n} (REST + WS)")
                cur.execute("select answer from public.request_ask_events where id=%s and patient_id=%s", (ask_id, p1["id"]))
                arow = cur.fetchone()
                check("db_ask_answer_persisted", bool(arow) and arow[0] == "yes", f"answer={arow[0] if arow else None}")
                cur.execute("select count(*) from public.communication_history where patient_id=%s and request_id=%s", (p1["id"], request_id))
                hist_n = cur.fetchone()[0]
                cur.execute("select distinct event_type from public.communication_history where patient_id=%s", (p1["id"],))
                events = sorted(r[0] for r in cur.fetchall())
                check("db_history_persisted", hist_n >= 7 and {"request.created", "reply.sent", "ask.created", "ask.answered", "request.feedback", "request.closed"} <= set(events), f"rows={hist_n} events={events}")
                cur.execute("select usage_count from public.patient_need_usage where patient_id=%s and need_id=%s", (p1["id"], need_id))
                urow = cur.fetchone()
                check("db_need_usage_persisted", bool(urow) and urow[0] >= 1, f"usage_count={urow[0] if urow else None}")
                cur.execute("select status from public.notifications where request_id=%s and recipient_profile_id=%s", (request_id, cg_a["id"]))
                nrow = cur.fetchone()
                check("db_notification_persisted", bool(nrow), f"notification status={nrow[0] if nrow else None} (skipped when push not configured)")
                cur.execute("select preferred_language, scan_speed_sec from public.patients where id=%s", (p1["id"],))
                prow = cur.fetchone()
                check("db_settings_persisted", bool(prow) and prow[0] == "ur" and prow[1] == 4, f"language={prow[0] if prow else None} scanSpeed={prow[1] if prow else None}")
                cur.execute("select count(*) from public.patient_devices where patient_id=%s and status='active'", (p1["id"],))
                dev_n = cur.fetchone()[0]
                cur.execute("select count(*) from public.device_sessions ds join public.patient_devices d on d.id=ds.patient_device_id where d.patient_id=%s and ds.revoked_at is null", (p1["id"],))
                sess_n = cur.fetchone()[0]
                cur.execute("select count(*) from public.patient_pairing_codes where patient_id=%s and used_at is not null", (p1["id"],))
                used_n = cur.fetchone()[0]
                check("db_pairing_persisted", dev_n == 1 and sess_n == 1 and used_n >= 1, f"devices={dev_n} sessions={sess_n} used_codes={used_n}")
                cur.execute("select count(*) from public.audit_logs where entity_id=%s or metadata->>'patientId'=%s", (p1["id"], p1["id"]))
                audit_n = cur.fetchone()[0]
                check("db_audit_persisted", audit_n >= 3, f"audit rows for patient={audit_n}")

        # ---------- 7. "Restart" persistence: fresh app + fresh repository client ----------
        first_client.__exit__(None, None, None)
        first_client = None
        app2 = create_app()
        second_client = TestClient(app2)
        client2 = second_client.__enter__()
        r = client2.get(f"/api/admin/patients/{p1['id']}", headers=bearer(admin_token))
        d2 = r.json() if r.status_code == 200 else {}
        r_ok = r.status_code == 200 and len(d2.get("requests", [])) >= 1 and d2["requests"][0].get("id") == request_id and d2["requests"][0].get("stage") == "closed" and len(d2.get("devices", [])) == 1 and len(d2.get("assignments", [])) == 1
        check("restart_admin_reads_persisted_patient", r_ok, f"status={r.status_code} requests={len(d2.get('requests', []))}")
        r = client2.get(f"/api/admin/patients/{p1['id']}/history", headers=bearer(admin_token))
        check("restart_admin_reads_history", r.status_code == 200 and len(r.json()) >= 7, f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
        r = client2.get(f"/api/caregiver/patients/{p1['id']}/state", headers=bearer(cg_a_token))
        st = r.json() if r.status_code == 200 else {}
        check("restart_caregiver_reads_state", r.status_code == 200 and any(x.get("id") == request_id for x in st.get("requests", [])) and st.get("settings", {}).get("language") == "ur", f"status={r.status_code}")
        r = client2.get("/api/patient/me", headers={"X-Patient-Session": patient_token})
        check("restart_patient_session_still_valid", r.status_code == 200 and r.json().get("patient", {}).get("id") == p1["id"], f"status={r.status_code}")

        # ---------- 8. Live PostgREST RLS with real user JWTs ----------
        rest = f"{URL}/rest/v1"
        h_anon = {"apikey": PUB}
        h_a = {"apikey": PUB, "Authorization": f"Bearer {cg_a_token}"}
        h_b = {"apikey": PUB, "Authorization": f"Bearer {cg_b_token}"}
        h_adm = {"apikey": PUB, "Authorization": f"Bearer {admin_token}"}
        with httpx.Client(timeout=20) as hc:
            r = hc.get(f"{rest}/patients", params={"select": "id,patient_code"}, headers=h_anon)
            check("rls_anon_cannot_read_patients", is_denied(r), f"status={r.status_code}")

            r = hc.get(f"{rest}/patients", params={"select": "id,patient_code"}, headers=h_a)
            ids_a = {x["id"] for x in r.json()} if r.status_code == 200 else None
            check("rls_caregiver_a_sees_only_assigned", r.status_code == 200 and ids_a == {p1["id"]}, f"status={r.status_code} visible={len(ids_a) if ids_a is not None else 'n/a'}")

            r = hc.get(f"{rest}/patients", params={"select": "id", "id": f"eq.{p2['id']}"}, headers=h_a)
            check("rls_caregiver_a_cannot_read_p2", r.status_code == 200 and r.json() == [], f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
            r = hc.get(f"{rest}/patients", params={"select": "id", "id": f"eq.{p1['id']}"}, headers=h_b)
            check("rls_caregiver_b_cannot_read_p1", r.status_code == 200 and r.json() == [], f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
            r = hc.get(f"{rest}/patients", params={"select": "id", "id": f"eq.{p2['id']}"}, headers=h_b)
            check("rls_caregiver_b_cannot_read_p2_after_removal", r.status_code == 200 and r.json() == [], f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")

            r = hc.get(f"{rest}/patients", params={"select": "id"}, headers=h_adm)
            ids_admin = {x["id"] for x in r.json()} if r.status_code == 200 else set()
            check("rls_admin_sees_all_patients", r.status_code == 200 and {p1["id"], p2["id"]} <= ids_admin, f"status={r.status_code} visible={len(ids_admin)}")

            r = hc.get(f"{rest}/profiles", params={"select": "id,email"}, headers=h_a)
            own = r.json() if r.status_code == 200 else None
            check("rls_caregiver_reads_only_own_profile", r.status_code == 200 and len(own) == 1 and own[0]["id"] == cg_a["id"], f"status={r.status_code} rows={len(own) if own is not None else 'n/a'}")
            r = hc.get(f"{rest}/profiles", params={"select": "id,email"}, headers=h_b)
            own_b = r.json() if r.status_code == 200 else None
            check("rls_caregiver_b_reads_only_own_profile", r.status_code == 200 and len(own_b) == 1 and own_b[0]["id"] == cg_b["id"], f"status={r.status_code}")

            r = hc.get(f"{rest}/patient_requests", params={"select": "id,stage"}, headers=h_a)
            check("rls_caregiver_reads_assigned_requests", r.status_code == 200 and any(x["id"] == request_id for x in r.json()), f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
            r = hc.get(f"{rest}/patient_requests", params={"select": "id"}, headers=h_b)
            check("rls_caregiver_b_reads_no_requests", r.status_code == 200 and r.json() == [], f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")

            r = hc.get(f"{rest}/communication_history", params={"select": "id"}, headers=h_a)
            check("rls_caregiver_reads_assigned_history", r.status_code == 200 and len(r.json()) >= 7, f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
            r = hc.get(f"{rest}/audit_logs", params={"select": "id"}, headers=h_a)
            check("rls_caregiver_cannot_read_audit", r.status_code == 200 and r.json() == [], f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
            r = hc.get(f"{rest}/app_settings", params={"select": "key,value"}, headers=h_a)
            check("rls_caregiver_cannot_read_settings", r.status_code == 200 and r.json() == [], f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")

            r = hc.get(f"{rest}/app_settings", params={"select": "key,value"}, headers=h_adm)
            keys = {x["key"] for x in r.json()} if r.status_code == 200 else set()
            check("rls_admin_reads_settings", r.status_code == 200 and {"default_language", "history_retention_days"} <= keys, f"status={r.status_code} keys={sorted(keys)}")
            r = hc.get(f"{rest}/audit_logs", params={"select": "id,action", "order": "created_at.desc", "limit": "5"}, headers=h_adm)
            check("rls_admin_reads_audit", r.status_code == 200 and len(r.json()) > 0, f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")
            r = hc.get(f"{rest}/profiles", params={"select": "id,email"}, headers=h_adm)
            check("rls_admin_reads_profiles", r.status_code == 200 and len(r.json()) >= 3, f"status={r.status_code} rows={len(r.json()) if r.status_code == 200 else 'n/a'}")

            # Server-only tables and writes must be denied for authenticated
            for table in ("patient_pairing_codes", "device_sessions", "patient_need_usage"):
                r = hc.get(f"{rest}/{table}", params={"select": "*"}, headers=h_a)
                check(f"rls_caregiver_no_access_{table}", is_denied(r), f"status={r.status_code}")
            r = hc.post(f"{rest}/patients", headers={**h_a, "Prefer": "return=minimal"}, json={"patient_code": "SP-ZZZZZZ", "display_name": "HACK"})
            check("rls_caregiver_cannot_insert_patient", is_denied(r), f"status={r.status_code}")
            r = hc.patch(f"{rest}/patients", params={"id": f"eq.{p1['id']}"}, headers={**h_a, "Prefer": "return=minimal"}, json={"display_name": "HACK"})
            check("rls_caregiver_cannot_update_patient", is_denied(r), f"status={r.status_code}")
            r = hc.delete(f"{rest}/patients", params={"id": f"eq.{p1['id']}"}, headers={**h_a, "Prefer": "return=minimal"})
            check("rls_caregiver_cannot_delete_patient", is_denied(r), f"status={r.status_code}")
            r = hc.post(f"{rest}/rpc/increment_need_usage", headers=h_a, json={"p_patient": p1["id"], "p_need": need_id})
            check("rls_caregiver_cannot_call_increment_rpc", is_denied(r), f"status={r.status_code}")
            r = hc.post(f"{rest}/rpc/increment_need_usage", headers=h_anon, json={"p_patient": p1["id"], "p_need": need_id})
            check("rls_anon_cannot_call_increment_rpc", is_denied(r), f"status={r.status_code}")
            r = hc.post(f"{rest}/patients", headers={**h_adm, "Prefer": "return=minimal"}, json={"patient_code": "SP-ZZZZZY", "display_name": "HACK"})
            check("rls_admin_cannot_insert_directly", is_denied(r), f"status={r.status_code}")
            r = hc.post(f"{rest}/rpc/increment_need_usage", headers={**h_adm, "X-Client-Info": "x"}, json={"p_patient": p1["id"], "p_need": need_id})
            check("rls_authenticated_admin_cannot_call_increment_rpc", is_denied(r), f"status={r.status_code}")

            # RLS reflects assignment removal immediately
            r = hc.post(f"{rest}/patient_requests", headers={**h_a, "Prefer": "return=minimal"}, json={"patient_id": p1["id"], "level": "physiological", "need_name_en": "x", "need_name_ur": "x", "message_text": "x"})
            check("rls_caregiver_cannot_insert_request", is_denied(r), f"status={r.status_code}")

        # Confirm patient settings unchanged by denied PATCH attempt
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("select display_name from public.patients where id=%s", (p1["id"],))
                name_now = cur.fetchone()[0]
        check("denied_patch_did_not_change_data", name_now == f"LIVETEST Patient A {run}", "patient name unchanged")

        # ---------- 9. Disable caregiver -> login/session revoked ----------
        r = client2.post(f"/api/admin/caregivers/{cg_b['id']}/disable", headers=bearer(admin_token))
        check("admin_disables_caregiver_b", r.status_code == 200, f"status={r.status_code}")
        r = client2.get("/api/auth/me", headers=bearer(cg_b_token))
        check("disabled_caregiver_blocked", r.status_code in (401, 403), f"status={r.status_code}")
        r = client2.post("/api/auth/logout", headers=bearer(cg_b_token))
        r = httpx.post(
            f"{URL}/auth/v1/token",
            params={"grant_type": "password"},
            headers={"apikey": PUB, "Content-Type": "application/json"},
            json={"email": cg_b_email, "password": password},
            timeout=20,
        )
        check("disabled_caregiver_cannot_sign_in", r.status_code >= 400, f"auth status={r.status_code}")
        r = client2.post(f"/api/admin/caregivers/{cg_b['id']}/enable", headers=bearer(admin_token))
        check("admin_enables_caregiver_b", r.status_code == 200, f"status={r.status_code}")

    except Exception as exc:
        check("live_test_completed_without_exception", False, f"{type(exc).__name__}: {str(exc)[:300]}")
    finally:
        for c in (second_client, first_client):
            if c is not None:
                try:
                    c.__exit__(None, None, None)
                except Exception:
                    pass
        cleanup(state)

    failed = [r for r in results if not r[1]]
    print(f"\nLIVE SUMMARY: {len(results) - len(failed)}/{len(results)} checks passed, {len(failed)} failed")
    for r in failed:
        print(f"  FAILED: {r[0]} — {r[2]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
