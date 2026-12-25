# STROKE PATIENTS — TEST REPORT

**Date:** 2026-12-25 (updated after live database integration)  
**Environment:** Windows, Python 3.12.10, Node v26.12.0, pytest 8.2.1, PyJWT 2.15.1, psycopg 3.3.6  
**Supabase:** project `kccnapwekzrmuqldsbjs`, PostgreSQL 17.12 (eu-west-2 pooler), schema applied and live

## 1. Executed Checks

| # | Check | Command | Result |
|---|---|---|---|
| 1 | Migration dry-run (execute + rollback) | `python scripts/apply_migration.py --dry-run` | **PASS** — 16 tables, 13 policies, 5 functions, 4 triggers; rolled back |
| 2 | Migration apply | `python scripts/apply_migration.py --apply` | **PASS** — committed in one transaction |
| 3 | Database object/RLS/grant verification | `python scripts/verify_database.py` | **PASS — 18/18 checks** |
| 4 | Admin bootstrap | `python scripts/create_admin.py` | **PASS** — admin `admin@strokepatients.app` created (password only in `.env`) |
| 5 | Live Supabase integration test | `python scripts/live_integration_test.py` | **PASS — 96/96 checks** (first run 91/95: 4 failures were test-harness assertion bugs — `ask_public` uses `askId`, and Patient ID as code returns 422 not 400; test fixed, app unchanged; rerun 96/96) |
| 6 | Existing automated suite | `python -m pytest tests -q` | **PASS — 15 passed** |
| 7 | Real uvicorn server + real Supabase smoke | `uvicorn backend.main:app` on `127.0.0.1:8012` + `python scripts/smoke_live_server.py` | **PASS — 16/16 checks** (health backend=supabase, pages 200, admin sign-in/me/overview, WS ticket + real WebSocket ping/pong) |
| 8 | Python compile | `python -m py_compile backend/*.py backend/routers/*.py scripts/*.py` | **PASS** |
| 9 | JS syntax | `node --check frontend/*.js` and `mobile/www/*.js` | **PASS** |
| 10 | Secret scan | secret values searched across `frontend mobile backend tests scripts` | **PASS** — no secret or DB password in code; `.env` gitignored; `/api/config` checked live (only URL + publishable key) |
| 11 | Real-browser QA — Admin, Caregiver, Patient, live flows, persistence, responsive, revoke/logout | `python scripts/qa_browser_test.py` (Playwright, headless Chromium, live Supabase) | **PASS — 103/103 checks** (final run; runs 1–10 found and fixed 8 real defects — see report §3) |
| 12 | Portable Android toolchain setup | `python scripts/setup_android_toolchain.py` | **PASS** — Temurin JDK 21.0.13.1, platform-tools 37.0.3, platform 35, build-tools 35.0.0, project-local `.toolchain/` |
| 13 | Android debug APK build | `cmd //c \\

## 2. Database Verification Detail (live PostgreSQL)

`verify_database.py` — 18/18 passed:

- Tables: 16/16 (`profiles`, `caregivers`, `patients`, `patient_caregivers`, `patient_pairing_codes`, `patient_devices`, `device_sessions`, `patient_requests`, `request_replies`, `request_ask_events`, `communication_history`, `notifications`, `caregiver_device_tokens`, `patient_need_usage`, `audit_logs`, `app_settings`); no extra tables.
- RLS enabled on all 16 tables; 13 SELECT-only policies for `authenticated`; 0 write policies.
- Triggers: 4 updated_at triggers (`profiles`, `patients`, `patient_requests`, `app_settings`) using `set_updated_at`.
- Functions in `public`: `set_updated_at`, `increment_need_usage`, `is_admin`, `is_assigned_caregiver` (+ Supabase's `rls_auto_enable`). The three security-definer functions have fixed `search_path`.
- Foreign keys: 27. Indexes: 41 total, all 18 custom named indexes present. Sequences: 2 identity sequences.
- Grants: `anon` has no table grants; `authenticated` has SELECT on 13 tables only; `service_role` has all privileges on 16 tables; sequence grants correct; function execute privileges locked down (anon cannot execute any; authenticated cannot execute `increment_need_usage` or `set_updated_at`).
- Seed: `default_language="en"`, `history_retention_days=365`.

## 3. Live Integration Test Detail (real Supabase Auth, PostgREST, PostgreSQL, WS)

96/96 checks passed. Summary of what was exercised with real credentials and real data:

- **Admin auth:** Supabase password sign-in with publishable key → `/api/auth/me` role admin; `/api/health` reports `dataBackend=supabase`; `/api/config` contains no secret.
- **Auth negatives:** missing token → 401; invalid token → 401.
- **Caregiver lifecycle:** admin creates caregivers A and B (real Auth users + profiles + caregiver rows); duplicate email → 409; both sign in; `/api/auth/me` returns role caregiver and persisted phone; disable B → `/api/auth/me` 403 and sign-in fails; enable works.
- **Patient lifecycle:** caregiver A creates patient P1 → `SP-XXXXXX`, auto-assigned to A only; admin creates unassigned patient P2; admin detail shows assignment; audit written.
- **Isolation (REST):** caregiver B cannot list P1; 404 on 9 routes for P1 (get, state, requests, history, settings, devices, patch, pairing code, ask); A gets 404 for unassigned P2; caregiver calling 7 admin endpoints → all 403.
- **Assignment lifecycle:** assign B to P2 → B gets 200; remove assignment → B gets 404 immediately.
- **Pairing:** caregiver generates code; Patient ID (UUID) → 422, patient code → 400 (both rejected, no token); valid code → 200 with 43-char opaque patient token; reuse → 400; wrong code → 400; `/api/patient/me` works with session.
- **WebSocket (live data):** staff/patient tickets; patient initial sync; caregiver A subscribe; caregiver B subscribe denied and receives no patient events (next message after error was pong to a ping); patient request → `request:ack` + `request:new` to A only; B reply/ask denied; A REST reply → patient `reply:new`; A WS reply → patient `reply:new` + A `reply:ack`; ask → patient `ask:new` + A `ask:ack`; patient answer yes → `answer:ack` + A `answer:new`; feedback → `request:update`; settings update (UR, scan 4) → persisted; close request → stage closed.
- **Persistence (PostgreSQL):** request closed/helpful; 2 replies; ask answer `yes`; 9 history rows including `request.created`, `reply.sent`, `ask.created`, `ask.answered`, `request.feedback`, `request.closed`; usage_count ≥1; notification row created for A (status `skipped`, push not configured); settings UR/4 persisted; 1 active device, 1 session, used pairing code; audit rows ≥3.
- **Restart persistence:** closed first app/repository client, created a fresh app + repository client: admin reads patient detail (request + device + assignment), history (≥7 rows), caregiver A reads state (request + UR setting), patient session still valid.
- **RLS through PostgREST with real JWTs:** anon read patients → 401; caregiver A sees only assigned patient; A cannot read P2; B cannot read P1 or P2 (after removal); admin sees all; caregiver reads only own profile; A reads assigned requests/history; B reads no requests; caregiver reads no audit logs/settings; admin reads settings, audit logs, profiles; no access to `patient_pairing_codes`, `device_sessions`, `patient_need_usage` (403); no insert/update/delete on patients or requests (403); `increment_need_usage` RPC denied to anon, authenticated caregiver and authenticated admin (401/403); denied PATCH did not change data.
- **Cleanup:** test patients deleted from PostgreSQL; test Auth users deleted via Auth Admin (cascades profiles/caregivers); remaining test patients = 0, test profiles = 0. Audit log entries from the test runs were kept. Admin account untouched.

## 4. Existing Automated Tests (15)

`tests/test_api_authz.py` (11) and `tests/test_websocket.py` (4) run with an isolated in-memory repository and template LLM; all 15 pass after the live changes (no backend route, schema or auth code changed during live integration).

## 5. Not Tested / Blocked

| Item | Status | Reason |
|---|---|---|
| Browser click-through of Admin, Caregiver and Patient apps + responsive layouts + persistence + revoke/logout | **PASS** | `scripts/qa_browser_test.py` real Chromium: 103/103 checks; screenshots reviewed. Defects fixed: hidden-modal CSS blocking clicks, duplicate section IDs, caregiver answer/ask status and language update, patient hover auto-select after answer, and a 100% CPU server hang when revoking a device (real-time receive loop). |
| Admin/caregiver visual review on a real phone/tablet | **NOT TESTED** | Desktop + mobile browser viewports only. |
| Patient camera blink/gaze/face switch, microphone, touch on a physical device | **NOT TESTED** | Requires a physical device and permissions; existing code untouched. |
| Android debug APK build | **PASS** | `assembleDebug` → `BUILD SUCCESSFUL`, exit 0, `app-debug.apk` (4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`); badging confirms `com.strokepatients.caregiver` v1.0, targetSdk 35 and required permissions. |
| APK install / run on emulator or device | **NOT TESTED** | No emulator image or device attached (`adb devices` empty). |
| Android emulator image | **NOT DONE** | Optional later; owner can create an AVD (API 35) and install the debug APK. |
| FCM push foreground/background/closed app | **BLOCKED** | No Firebase service account and no Android device; DB rows verified with status `skipped`. |
| Production deployment (HTTPS/WSS host, CORS) | **NOT TESTED** | No hosting access used; nothing deployed. |
| Multi-instance WebSocket / load test | **NOT TESTED** | Rooms and tickets are single-process by design. |
| Password reset / MFA flows | **NOT IMPLEMENTED** | Not in the requested scope; admin can disable accounts. |

## 6. How to Reproduce

```bash
cd stroke-patient-fyp
python -m pytest tests -q
python scripts/verify_database.py
python scripts/live_integration_test.py        # creates and removes its own test data
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# then: python scripts/smoke_live_server.py http://127.0.0.1:8000
```

Local admin login: email `admin@strokepatients.app`; password is in local `.env` (`ADMIN_PASSWORD`). Keep `.env` private.

**No test result in this report is claimed for a feature that was not executed.**
