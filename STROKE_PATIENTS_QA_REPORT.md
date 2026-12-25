# STROKE PATIENTS — APPLICATION QA AND ANDROID READINESS REPORT

**Date:** 2026-12-25  
**Scope:** Phases A–G — Admin, Caregiver and Patient application QA in a real browser, Android toolchain/APK readiness, Firebase readiness, realtime architecture, documentation.  
**Environment:** Windows, Python 3.12.10, Playwright 1.66.0 (headless Chromium, fake media flags), Node v26.12.0 / npm 12.2.0, live FastAPI server on `127.0.0.1:8000` with `DATA_BACKEND=supabase`, live Supabase project `kccnapwekzrmuqldsbjs`.  
**Status labels:** PASS · FAIL · NOT TESTED · BLOCKED

## 1. Summary

| Area | Result |
|---|---|
| Browser QA (`scripts/qa_browser_test.py`, real Chromium, live server + Supabase) | **PASS — 103/103 checks** (final run, 2026-12-25) |
| Existing automated suite (`python -m pytest tests -q`) | **PASS — 15 passed** |
| Admin logout refresh-token revocation (admin + caregiver) | **PASS** (live check in browser QA) |
| DB persistence checks inside browser QA (requests, replies, asks, history, devices, notifications, caregivers, assignments) | **PASS** |
| Responsive layouts (Admin 9 sections, Caretaker, Patient, Home at desktop + mobile) | **PASS** (no horizontal page overflow; screenshots reviewed) |
| Android toolchain prepared (`scripts/setup_android_toolchain.py`, project-local `.toolchain/`) | **PASS** — JDK 21, Android SDK 35, Gradle 8.11.1, AGP 8.7.2, Capacitor 7.6.11 |
| Debug APK build | see Section 7 |
| FCM push delivery on a real device | **BLOCKED / NOT TESTED** — no Firebase project credentials, no Android device |
| Physical-device camera / eye tracking / voice | **NOT TESTED** — headless browser only |
| User data / Admin account / migration | **Preserved** — no schema change, no data loss |

## 2. Method and Safety

- `scripts/qa_browser_test.py` drives three real Chromium contexts (Admin, Caregiver A/B, Patient) against the running FastAPI server and live Supabase. It uses the `.env` admin account and creates fixtures with `sp-qa-…` emails and `QA …` patient names.
- Fixtures are closed and removed in `finally` (QA patients deleted by SQL, QA caregivers deleted via Supabase Auth Admin). Audit logs written during QA are kept, as required. `history_retention_days` is restored to 365 after the settings test.
- After the final run: remaining QA patients = 0, remaining QA profiles = 0, Admin profile untouched, tables unchanged. No migration was re-run, no table was dropped or recreated, no secret was printed.
- Screenshots were written to the system temp folder (`%TEMP%\sp_qa`) and reviewed for Admin desktop/mobile, Caretaker desktop/mobile, Patient desktop/mobile, Yes/No screen and reply banner.
- QA was run 11 times. Runs 1–10 exposed real defects (Section 3); each was fixed and the final run 11 passed 103/103 with a healthy server after the run.

## 3. Defects Found and Fixed During QA

| # | Defect (found in) | Cause | Fix | Verification |
|---|---|---|---|---|
| 1 | Admin login could not be clicked in a real browser (run 1) | CSS class rules (`.adm-modal{display:flex}`, `.adm-login`, `.adm-shell`) override the HTML `hidden` attribute, so an empty modal overlay covered the login page and all admin views | Added `.adm-body [hidden] { display: none !important; }` in `frontend/admin.css` | Admin login, reload and every section pass in browser |
| 2 | Admin logout did not revoke the Supabase refresh token (code review before QA) | `/api/auth/logout` cleared only the server-side session and did not call Supabase Auth logout | `backend/repository.py: logout_access_token()` calls `db.auth_logout(token, publishable_key)`; `backend/main.py` passes the publishable key | Browser QA checks: refresh token rejected (HTTP >= 400) after admin and caregiver logout |
| 3 | Caregiver got no visible feedback for answers to quick/typed Yes/No questions (run 2) | `answer:new` without a linked request (`request: null`) was ignored by `caretaker.js`; only request cards were rendered | Added `#askStatus` status banner in `caretaker.html`; `caretaker.js` has `sendAsk()` ("Question sent — waiting…") and handles `answer:new` with or without a request | YES and NO answers shown live on the caregiver screen; typed ask verified too |
| 4 | Caregiver screen ignored the patient's language switch (run 3) | `caretaker.js` did not handle `settings:update` and used its cached language for card titles | Handles `settings:update` (re-renders chips/feed/meta) and renders each request in `req.language` | Roman Urdu request appears in Urdu on the caregiver feed |
| 5 | Duplicate element IDs in Admin sections (run 5) | Requests, History and Devices each rendered `#scopedPatient` / `#scopedBody`; hidden sections kept old copies, so labels/selectors could target the wrong (hidden) element | Unique per-section IDs (`#scopedPatient-<section>`, `#scopedBody-<section>`) in `frontend/admin.js` | Requests/History/Devices flows pass; selectors unambiguous |
| 6 | **Server hung at 100% CPU after device revoke** (run 7; reproduced with probe) | Starlette 1.11.2 raises `WebSocketDisconnected` (a `RuntimeError`) when `receive_json()` is called after another task closed the socket. The WS endpoint caught it as "invalid message format" and looped forever, blocking the event loop and every API request | `backend/realtime.py`: receive loop now checks `client_state`/`application_state` and breaks on `WebSocketDisconnect`/`WebSocketDisconnected` or a closed socket | Probe: DELETE device returns 200 in 1.3 s, patient session ends live, token cleared, reload works, `/api/health` stays 200; QA verifies revoke + reload; pytest 15/15 |
| 7 | **Patient could select a level by accident after answering YES/NO** (runs 4 and 9; reproduced with probe) | When the cooldown banner hid (~2.4 s after answering), the layout shifted under the resting pointer. Chromium fired a synthetic `mouseenter` on the new tile, which started Hover Dwell and opened a level (e.g. "4. Respect & Choice") with no user input | `frontend/patient.js`: Hover Dwell now selects only if a real pointer move happened since the last render (`hoverArmed` set by `pointermove`, cleared in `render()`), and a real hover entering during the short reading pause counts after the pause ends | QA: `patient_no_hover_autoselect_after_answer` passes (resting pointer 3.3 s → still "Choose a Need Category"); `patient_hover_dwell_selects_after_pointer_move` passes |
| 8 | Admin mobile layout clipped the navigation (visual review of run 8 screenshots) | Mobile media query laid the sidebar out as a wrapped row; labels were cut off at 390 px | `frontend/admin.css` (≤900 px): stacked top bar, horizontally scrollable nav strip, compact Sign Out row, tighter modal/heading spacing | `admin_mobile_nav_within_viewport` (x=14, w=361 of 390) and `admin_mobile_logout_visible` pass; all 9 sections show scrollWidth=390; screenshot reviewed |

Other failures during iteration were test-side expectation mistakes and were corrected in the QA script, not in the app (e.g. CSS uppercases the overview stat labels so `inner_text` returns "PATIENTS"; UUID objects from psycopg need `str()` comparison; distinct history event types are 5, not 6; a probe consumed a one-time pairing code before the browser).

## 4. Phase A — Admin Dashboard QA (PASS)

Verified in the browser: login form, wrong-password error, successful sign-in, session restore on reload; create two caregivers, disable/enable caregiver (status suspended/active persisted); create patient with caregiver assignment, `SP-XXXXXX` code, edit name/notes persisted in Supabase; assign a second caregiver, update assignment permissions, remove caregiver A then re-assign; generate pairing code from the patient modal and from Devices & Pairing; overview stats and recent activity; Requests (reply/closed stage, scoped by patient, empty state for the second patient); Communication History (request.created, reply.sent, ask.created, ask.answered, request.closed); Devices (active device, generate pairing code, revoke device → status revoked); Notifications; Audit Logs (including `settings.update`); Settings (retention 366 → persisted → restored to 365); logout returns to login and survives reload.

Supabase assertions after the UI flows: 2 requests (closed, languages en + ur), ≥2 replies, ask answers `["yes","no"]`, 5 distinct history event types, 1 revoked device, ≥2 notifications, 2 active caregivers, exactly the expected active assignments (P1→A and P2→A), caregiver-created patient persisted with language `ur`.

## 5. Phase B — Caregiver Application QA (PASS)

Caregiver A login and live WebSocket; assigned patient list contains only the assigned patient; patient creation by caregiver (auto-assigned to creator, language `ur`); patient switch; pairing code from UI; Caregiver B sees no unassigned patients, gets 404 on caregiver A's patient API and cannot receive events (WS ticket 200, room access denied by assignment check); logout clears session, survives reload and revokes refresh token.

Live request/ask flow across Caregiver A and the patient: patient sends "Water" request → caregiver receives it live (high · physiological · template · delivered) → caregiver replies "Bringing water now" → patient sees the reply banner → quick-chip Yes/No question → patient answers YES → caregiver sees "Patient answered YES" → typed question → patient answers NO → caregiver sees "Patient answered NO" → caregiver closes the request (stage closed). Roman Urdu request after language switch is shown in Urdu on the caregiver feed. Persistence confirmed by SQL (Section 4).

## 6. Phase C — Patient Application QA (PASS)

- Pairing gate shown when unpaired; wrong code rejected ("Invalid or expired pairing code"); valid caregiver code pairs the device; session token is opaque (not the patient ID); session restored after reload; setup page reads the session and saves preferences (session still valid afterwards).
- Maslow catalog: all 5 levels (`Body & Comfort`, `Safety & Support`, `People & Love`, `Respect & Choice`, `Hope & Purpose`); 6 needs + "Something Else" + "Back" per level; **30 needs total (6 per level)**. Note: the task text says "30 needs per level"; the existing catalog `data/needs.json` has 5 levels × 6 needs = 30 needs total. Data was not changed.
- English ↔ Roman Urdu toggle: level titles change to Roman Urdu and back; persisted; a Roman Urdu request is delivered and displayed in Urdu.
- All 6 interaction methods present and selectable with persistence to the patient settings: Hover Dwell, Voice, Key / Button, Blink Scan, Eye Gaze, Face Switch. Keyboard 1–8 opens a level. Hover Dwell selects after a real pointer move (and does not fire on synthetic pointer events — defect 7).
- Camera code path: with headless Chromium and fake media flags, clicking Start Camera after selecting Eye Gaze shows camera controls and keeps the 5 levels rendered; the status stayed at "Requesting local camera access..." in the final run (it reached "Tracking locally in browser." in an earlier run). Real webcam, blink, gaze and face-gesture tracking on a physical device are **NOT TESTED**.
- Voice recognition: selecting Voice shows the listening banner ("Listening — say tile number (1–8), "Yes/No", or "Back"."). Actual microphone speech recognition is **NOT TESTED** (headless).
- Server-side authorization: caregiver B cannot read patient data (404) or join the patient's realtime room.

## 7. Phase D — Android Toolchain (APK STATUS: see below)

Environment before this phase: no Java/JDK, no Gradle, no Android SDK, no `ANDROID_HOME`; Node v26.12.0 and npm 12.2.0 available; 56 GB free disk. Network access to Adoptium, Google Android repository, Gradle distributions and npm registry was available.

Portable, project-local toolchain installed under `.toolchain/` (no admin rights, no system settings changed):
| Component | Version / path |
|---|---|
| JDK | Eclipse Temurin 21.0.13.1 LTS → `.toolchain/jdk` |
| Android command-line tools | `commandlinetools-win-13114758_latest.zip` → `.toolchain/android-sdk/cmdline-tools/latest` |
| Android SDK packages | `platform-tools` (adb 37.0.3), `platforms;android-35`, `build-tools;35.0.0` |
| Gradle | 8.11.1 (wrapper), cache in `.toolchain/gradle-home` |
| Android Gradle Plugin | 8.7.2 (from Capacitor 7 template) |
| Capacitor | `@capacitor/core`, `@capacitor/android`, `@capacitor/cli` 7.6.11; `@capacitor/app` 7.1.2; `@capacitor/push-notifications` 7.0.7 |
| Android project | `mobile/android` (generated with `npx cap add android`) |
| Package / app identity | `com.strokepatients.caregiver` / "Stroke Patients Caregiver" |
| SDK levels | minSdk 23, compileSdk 35, targetSdk 35; versionCode 1, versionName "1.0" |
| Web assets | `python scripts/sync_mobile_web.py` → `mobile/www` → `npx cap sync android` (API base `http://10.0.2.2:8000` for emulator/local backend; set `--api-base https://<backend>` for production) |

Reproduce: `python scripts/setup_android_toolchain.py`, then build with `JAVA_HOME=.toolchain/jdk`, `ANDROID_HOME=.toolchain/android-sdk`, `GRADLE_USER_HOME=.toolchain/gradle-home` and `.\gradlew.bat assembleDebug` in `mobile/android`. See `STROKE_PATIENTS_DEPLOYMENT_GUIDE.md` Section 7.

**APK build result:** **PASS** — `assembleDebug` completed with `BUILD SUCCESSFUL`, exit code 0, 139 tasks executed. Output: `mobile/android/app/build/outputs/apk/debug/app-debug.apk` (4,816,602 bytes, SHA-256 `0970c5eb6b9c9f2ec0d5f94bb7f2c49645f6dd2adfa8034b397f42bb93c0fa15`).

## 8. Phase E — Firebase Readiness (code inspected; delivery NOT TESTED)

- `backend/push.py`: FCM HTTP v1 sender. Configured only when `FIREBASE_SERVICE_ACCOUNT_JSON` holds a path or inline JSON with `project_id`, `private_key`, `client_email`. OAuth2 access token via RS256 JWT assertion (`https://oauth2.googleapis.com/token`), scope `https://www.googleapis.com/auth/firebase.messaging`. Message: `token`, `notification {title, body}`, `data {requestId, patientId, patientCode, urgency}`, `android.priority` high for urgent else normal, `android.notification.channel_id` = `urgent_requests` or `general_requests`. HTTP 404 / `UNREGISTERED` / `NOT_FOUND` deactivates the token. Never raises.
- `backend/services.py` `notify_new_request`: creates one notification row per assigned caregiver with `can_receive_requests` (dedupe key `request:<id>:caregiver:<profile>`), title "Urgent patient request" / "New patient request", body "New request from <patient name>", data payload above. If push is not configured or no token exists, rows are stored with status `skipped`; after sending, rows become `sent` or `failed`.
- Token registration: `POST /api/caregiver/device-tokens` (caregiver auth) upserts `{token, platform}` into `caregiver_device_tokens`; `DELETE /api/caregiver/device-tokens/{id}` deactivates. The caregiver web UI exposes `window.SP_CAREGIVER_REGISTER_PUSH`, and `mobile/native-push.js` calls it on Capacitor `registration`.
- `mobile/native-push.js`: on `sp:caregiver-ready` it attaches `registration`, `registrationError` and `pushNotificationActionPerformed` listeners, checks/requests permission, creates Android channels `urgent_requests` (importance 5, vibration) and `general_requests` (importance 3), then calls `register()`. A tap dispatches `sp:open-patient` with the notification data; `caretaker.js` opens the matching patient if it is in the assigned list. Errors never break the caregiver UI.
- Android project: `mobile/android/build.gradle` already has `classpath 'com.google.gms:google-services:4.4.2'`; `mobile/android/app/build.gradle` applies the Google Services plugin **only when `google-services.json` exists** (standard Capacitor template logic). Manifest merged from the plugin adds the notification permission; INTERNET is present in the app manifest.
- Current live state: `FIREBASE_SERVICE_ACCOUNT_JSON` is not set → `/api/health` returns `pushConfigured: false`; live notifications in QA/live tests were stored with status `skipped`. No `google-services.json` exists.
- Required Firebase setup (owner action, not done here): create a Firebase project, add Android app `com.strokepatients.caregiver`, download `google-services.json` to `mobile/android/app/` (not committed), create a service account key and set `FIREBASE_SERVICE_ACCOUNT_JSON` on the backend (not committed), restart the backend and confirm `pushConfigured: true`, rebuild the APK, install on a physical device, sign in as caregiver, accept notifications, confirm a row in `caregiver_device_tokens`, then test foreground, background and closed-app delivery.
- **NOT TESTED / NOT PASSED:** real FCM token registration on a device, real push delivery, notification tap wake-up, and closed-app behavior. No push success is claimed.

## 9. Phase F — Realtime Architecture Assessment

- Current design: `backend/security.py TicketStore` (one-time 60-second tickets) + `backend/ws_manager.py ConnectionManager` (in-memory `Connection` set; `room(patient_id)` = the patient's device connection(s) plus subscribed caregiver/admin connections; no global broadcasts). `backend/realtime.py` authorizes every WS message against the ticket identity: patients can act only on their own session; caregivers/admins must have an active assignment (and the specific permission where relevant) before subscribing or acting. Events are persisted before fan-out.
- Single-process limitation: rooms and tickets live in process memory. With more than one uvicorn worker or more than one instance, a patient connected to worker A and a caregiver connected to worker B would not see each other's events; tickets would also fail on another worker.
- Recommendation: keep **one worker / one instance** for the FYP deployment (documented in the deployment guide). Shared pub/sub is not required for the current single-instance deployment and the environment has no Redis/message broker provisioned, so no pub/sub code was added. The revoke path was fixed (defect 6) so a device revoke immediately closes the patient socket and the server stays healthy.
- If multi-instance is needed later: use Redis pub/sub (or a managed equivalent) with one channel per patient room, keep room membership and per-message authorization in `realtime.py` (never broadcast globally), route `send_to_patient` through pub/sub, and store tickets in Redis with the same TTL and single-use semantics. This is not implemented.

## 10. Phase G — Documentation Updated

- This report (`STROKE_PATIENTS_QA_REPORT.md`).
- `STROKE_PATIENTS_IMPLEMENTATION_PROGRESS.md` — phase statuses, defects fixed, Android/FCM/QA results, remaining blockers.
- `STROKE_PATIENTS_DEPLOYMENT_GUIDE.md` — portable Android build steps, APK location, Firebase steps, single-worker WebSocket requirement, QA verification checklist.
- `STROKE_PATIENTS_TEST_REPORT.md` — browser QA 103/103, unit tests 15/15, build result, FCM/device status.
- `.gitignore` — adds `.toolchain/`, QA artifacts.

## 11. Untested Features and Remaining Work

| Item | Status | Reason / next step |
|---|---|---|
| Real camera, eye tracking (MediaPipe), blink scan, face switch on a device | **NOT TESTED** | Headless Chromium with fake media only; MediaPipe loads from CDN and needs a real webcam. Test on a tablet/laptop with a camera over HTTPS. |
| Real microphone / voice recognition | **NOT TESTED** | SpeechRecognition is not exercised meaningfully headless. Test on a device with microphone permission (HTTPS). |
| FCM push delivery (foreground / background / closed app, tap action) | **BLOCKED / NOT TESTED** | No Firebase project/service account and no `google-services.json`; no physical Android device. |
| APK install and run on emulator/device | _to fill_ | _see build result_ |
| Production deployment (HTTPS/WSS, CORS, secrets) | NOT DONE | Requires owner authorization and hosting; nothing was deployed. |
| Multi-instance WebSocket / Redis pub/sub | NOT IMPLEMENTED | Not needed for single-instance; documented upgrade path only. |
| Android release signing | NOT DONE | Owner keystore required; not part of this task. |
| Password reset / MFA | NOT IMPLEMENTED | Out of scope; Admin can disable accounts and create new ones. |

## 12. Reproduce the QA

```bash
cd stroke-patient-fyp
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000   # terminal 1 (DATA_BACKEND=supabase in .env)
python -m pytest tests -q                                          # 15 passed
python scripts/qa_browser_test.py                                  # 103/103 checks; creates and removes its own QA fixtures
```

No result in this report is claimed for a feature that was not executed. Device features (camera, eye tracking, voice, FCM push, APK runtime) are marked NOT TESTED / BLOCKED.
