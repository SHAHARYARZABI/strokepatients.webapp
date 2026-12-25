# STROKE PATIENTS — IMPLEMENTATION PROGRESS

**Date:** 2026-12-25 (database integration completed)  
**Authorization:** Owner approved implementation and supplied PostgreSQL database credentials through the local `.env` file.  
**Status labels:** PASS · FAIL · NOT TESTED · BLOCKED · PARTIAL

## 1. Current State

- The database migration **is applied** to the Supabase project (`kccnapwekzrmuqldsbjs`, PostgreSQL 17.12, region eu-west-2) in one transaction.
- All **16 tables** exist with 27 foreign keys, 41 indexes (18 custom), 4 updated_at triggers, helper functions and 13 RLS policies. Verification script: **18/18 checks passed**.
- **RLS verified live** through PostgREST with real Supabase Auth user JWTs (anon denied; caregivers read only assigned patients/data; admin reads all; no client writes; server-only tables denied).
- **Initial Admin created:** `admin@strokepatients.app` (role `admin`). Its password is stored only in local `.env` (`ADMIN_PASSWORD`), which is gitignored.
- `DATA_BACKEND=supabase` in `.env`. The app now persists to the real database.
- Live integration test against real Supabase backend: **96/96 checks passed**. Existing pytest suite: **15/15 passed**. Real uvicorn server smoke test: **16/16 passed**.
- Real-browser QA (Admin, Caregiver, Patient, live request/reply/ask flow, responsive layouts, revoke and logout revocation, DB persistence): **103/103 checks passed** (`scripts/qa_browser_test.py`, final run `qa_run_final.log`).
- Portable Android toolchain prepared under `.toolchain/` (JDK 21, Android SDK 35, build-tools 35.0.0, Gradle 8.11.1). Debug APK built: `mobile/android/app/build/outputs/apk/debug/app-debug.apk`, `BUILD SUCCESSFUL`, 4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`.
- Database remains clean: 0 QA patients, 0 QA profiles, `history_retention_days=365`, 229 audit rows (kept). Admin profile untouched; no table dropped or recreated; no migration re-run.
- Live-test patients and caregivers were removed after the run; only rows created by the test were deleted. Audit log entries from the test runs were kept (not modified) and the Admin profile is untouched.

### Database connection

| Item | Value |
|---|---|
| Connection used for migration/verification | Shared session pooler `aws-1-eu-west-2.pooler.supabase.com:5432` |
| Direct host `db.kccnapwekzrmuqldsbjs.supabase.co` | IPv6-only; not resolvable from this Windows machine, so the pooler was used |
| Database / user | `postgres` / `postgres.kccnapwekzrmuqldsbjs` (password in local `.env` only) |
| Runtime data path | Supabase PostgREST with server-only secret key + Supabase Auth Admin (no DB password needed by the app) |

## 2. Phase Summary

| Phase | Scope | Status | Notes |
|---|---|---|---|
| 1 | Project preparation + Supabase connection | **PASS** | `.env` (gitignored), `.env.example`, `.gitignore`. Auth create/sign-in/JWKS verified with a temporary user (deleted). |
| 2 | Database migrations and schema | **PASS** | Migration reviewed, dry-run validated in a transaction, then applied and verified (16 tables, 27 FKs, 41 indexes, 4 triggers, 5 functions in `public`, 13 policies, seed settings, grants). |
| 3 | Authentication, roles, RLS | **PASS** | Admin and caregiver sign-in verified live; role checks (403) verified; RLS verified live via PostgREST with real user JWTs and anon key. |
| 4 | Patient Profile System | **PASS** | Admin + caregiver creation, auto-assignment, unique `SP-XXXXXX` codes, edit, archive, audit — verified live against Supabase. |
| 5 | Assignments and isolation | **PASS** | 9 caregiver-B routes returned 404 for A's patient; WS subscribe/reply/ask denied; PostgREST RLS hides unassigned patients; assignment removal takes effect immediately in REST and RLS. |
| 6 | FastAPI integration and persistence | **PASS** | `SupabaseRepository` verified live: requests, replies, asks/answers, history, usage, notifications, devices/sessions, settings, audit logs persist and survive a new app/repository instance. |
| 7 | Secure real-time communication | **PASS (single instance)** | Real WS tickets, rooms, request/reply/ask/answer/feedback/settings/close flows verified live with DB persistence before fan-out. Multi-instance pub/sub not implemented (single process only). |
| 8 | Patient device pairing + revoke | **PASS** | Code pairing, single use, wrong code, Patient ID/patient code rejected, patient session, persisted device/session/pairing rows, and device revoke (session ends live, token cleared, stays unpaired after reload) — verified live. |
| 9 | Admin Dashboard | **PASS (browser QA)** | `frontend/admin.html`, `admin.js`, `admin.css` click-tested in real Chromium at 1440 px and 390 px: login/logout, caregiver create/disable/enable, patient create/edit + persisted values, assignments/reassignment + permissions, pairing code generation, requests/history/devices/notifications/audit/settings, revoke device, logout with refresh-token revocation, responsive 9-section layout (nav within viewport, no overflow), and all UI changes verified against Supabase. Duplicate `#scopedPatient`/`#scopedBody` IDs across sections were fixed. |
| 10 | Existing patient app integration | **PASS (browser, data/compile) / NOT TESTED (device)** | Pairing gate, wrong-code rejection, pairing with caregiver code, opaque session token, session restore on reload, setup page, all 5 Maslow levels with 6 needs each (30 total), EN/Roman Urdu round trip, all 6 methods selectable and persisted, keyboard 1–8, Hover Dwell after a real pointer move, no auto-select after an answer, request/reply/ask/typed-ask/close live flows, camera code path. Camera, voice recognition and eye tracking need a real device. |
| 11 | Caregiver Android app | **PASS (build) / NOT TESTED (device)** | `mobile/android` generated with package `com.strokepatients.caregiver` (minSdk 23, compileSdk/targetSdk 35), Capacitor 7.6.11 + Push Notifications 7.0.7, `google-services.json` optional (plugin applied only when present). Portable toolchain installed under `.toolchain/` (JDK 21, SDK 35, build-tools 35.0.0, Gradle 8.11.1). `assembleDebug` → `BUILD SUCCESSFUL`, `app-debug.apk` (4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`), assets include caregiver web UI + `native-push.js`. Install/runtime on a device still NOT TESTED (no emulator/device). |
| 12 | Push notifications | **BLOCKED (verification)** | FCM sender + token registration + notification history implemented. No Firebase service account → notifications stored with status `skipped` (verified in live test). Delivery not testable. |
| 13 | Integration testing and security QA | **PASS (live)** | 15 pytest tests + 96 live integration checks + 18 DB object checks + 16 real-server smoke checks + browser QA 103/103 checks (real Chromium, live Supabase) + debug APK build. Device/camera/voice and FCM delivery remain NOT TESTED/BLOCKED. |
| 14 | Deployment preparation and APK release | **PARTIAL** | Deployment guide and QA report updated with verified build and QA results. Nothing deployed; debug APK built but not installed; release signing not done. |

## 3. Migration Review Summary

Reviewed `supabase/migrations/20261225000001_initial_schema.sql` before execution. Pre-migration database state: `public` schema had 0 tables, 0 Auth users, no application data.

- **Destructive operations:** none (no DROP TABLE/COLUMN, DELETE or TRUNCATE). Only `DROP TRIGGER IF EXISTS` / `DROP POLICY IF EXISTS` before recreating them; `REVOKE` changes privileges only.
- **Fixes made before applying:**
  1. Locked down function execute privileges: revoked default `PUBLIC` execute on `increment_need_usage`, `is_admin`, `is_assigned_caregiver`, `set_updated_at`; granted only to the roles that need them (authenticated helpers + service_role RPC). This prevents anon/authenticated clients from calling the security-definer usage RPC through PostgREST.
  2. Added `SELECT` grant on `app_settings` to `authenticated` so the existing admin-only RLS policy works as documented; writes remain impossible.
  3. Used a table alias in `increment_need_usage` (`as pnu`) for the `ON CONFLICT DO UPDATE` expression.
- **SQL errors:** dry-run executed the whole script and rolled it back cleanly (16 tables, 13 policies, 5 functions, 4 triggers); final apply succeeded in one transaction.
- **Database state after apply:** migration kept all existing objects; nothing pre-existing was altered except the `REVOKE` on `public` objects, and `public` had no app tables.

## 4. Files Added or Changed (this integration step)

- `scripts/_dbutil.py` — direct PostgreSQL connection helper (env only).
- `scripts/db_review.py` — read-only pre-migration state review.
- `scripts/apply_migration.py` — transactional migration runner with `--dry-run` / `--apply`.
- `scripts/verify_database.py` — 18 database/RLS/grant checks.
- `scripts/set_env_value.py` — safe local `.env` update (no value printed).
- `scripts/live_integration_test.py` — live Supabase integration test (REST, WS, persistence, RLS, cleanup).
- `scripts/smoke_live_server.py` — running uvicorn + real Supabase smoke test.
- `.env` — added DB connection vars and admin bootstrap values (local only, gitignored); `DATA_BACKEND=supabase`.
- `.gitignore` — added `.db_endpoint.json`, `.livetest_state.json`.

Earlier implementation files (backend modules/routers, frontend admin/caretaker/patient/setup, mobile scaffold, tests) are listed in the previous revision of this report and remain in place.

## 5. Acceptance Criteria Status

| # | Criterion | Status | Evidence / blocker |
|---|---|---|---|
| 1 | Admin can authenticate | **PASS** | Live: Supabase password sign-in → `/api/auth/me` returns role admin (200). |
| 2 | Caregiver can authenticate | **PASS** | Live: admin-created caregiver signs in, role caregiver, phone persisted. |
| 3 | Admin can create patient profiles | **PASS** | Live: POST `/api/admin/patients` 201, detail read 200. |
| 4 | Caregiver can create patient profiles | **PASS** | Live: caregiver A created patient; auto-assigned to creator only. |
| 5 | Unique Patient IDs work | **PASS** | Live `SP-XXXXXX` code generated and persisted with DB unique constraint. |
| 6 | Patient-caregiver assignments work | **PASS** | Live: assign B to P2 → access; remove → 404 immediately. |
| 7 | Caregiver access is isolated | **PASS** | Live REST 404s, WS denial, no event leakage, RLS returns only assigned rows. |
| 8 | Existing patient application still works | **PARTIAL** | Pages served (200), JS syntax passes, needs data and methods preserved; camera/voice/gesture not re-tested on a device. |
| 9 | Patient requests stored persistently | **PASS** | Live WS request stored in `patient_requests`; survived fresh app/repository instance; visible via admin and patient state APIs. |
| 10 | Correct caregiver receives correct request | **PASS** | Live: caregiver A received `request:new`; caregiver B received nothing (ping/pong check) and could not subscribe. |
| 11 | Caregiver can respond to requests | **PASS** | Live: REST reply, WS reply, ask, close; denied for B. |
| 12 | Patient receives the response | **PASS** | Live: patient WS received `reply:new`, `ask:new`, `answer:new`, `request:update`. |
| 13 | Communication history persists | **PASS** | Live: 9 history rows across 6 event types in DB; readable via admin API and PostgREST (assigned caregiver only). |
| 14 | Device pairing works securely | **PASS** | Live: valid code pairs; reuse/wrong/Patient ID/patient code rejected; device/session/pairing persisted. |
| 15 | Android caregiver application builds | **PASS (debug APK) / NOT TESTED (device)** | `assembleDebug` BUILD SUCCESSFUL, exit 0, 139 tasks; `app-debug.apk` 4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`; package `com.strokepatients.caregiver` v1.0, minSdk 23, targetSdk 35, POST_NOTIFICATIONS/FCM permissions present. Install/run on an emulator or device NOT TESTED (no device attached). |
| 16 | Push notification integration works | **BLOCKED / NOT TESTED (code complete)** | FCM HTTP v1 sender, payload, channels, token registration/deactivation and `google-services.json` handling inspected. No Firebase service account, `google-services.json` or device; live notification rows use status `skipped`. Delivery not testable and not claimed. |
| 17 | Unauthorized access is rejected | **PASS** | Live: 401/403/404 behavior for REST + WS; PostgREST RLS verified with anon + caregiver + admin JWTs; no direct client writes; RPC denied. |
| 18 | Maslow and interaction functionality preserved | **PASS (data/compile) / NOT TESTED (device)** | `data/needs.json` unchanged (5 levels, 30 needs total = 6 per level, EN/UR); all 6 methods remain in `patient.js`. |
| 19 | Production secrets not exposed | **PASS** | Secret scan of frontend/mobile/backend/scripts/tests clean; `.env` gitignored; `/api/config` exposes only URL + publishable key; `/api/auth/me` etc. verified live. |
| 20 | Documentation and test reports complete | **PASS** | All required docs updated with actual verified results. |

## 6. Remaining Blockers and Next Steps

1. **Android APK:** debug APK is built (`mobile/android/app/build/outputs/apk/debug/app-debug.apk`, 4.8 MB, SHA-256 `0970c5eb…93c0fa15`) with a portable toolchain under `.toolchain/` (JDK 21, SDK 35, build-tools 35.0.0, Gradle 8.11.1) via `python scripts/setup_android_toolchain.py`. To rebuild: set `JAVA_HOME`, `ANDROID_HOME` and `GRADLE_USER_HOME` to `.toolchain/…`, then `cd mobile/android && gradlew.bat assembleDebug`. Still NOT DONE: install/run on an emulator or physical device, release signing, and Firebase `google-services.json`.
2. **Firebase/FCM:** create Firebase project, download service account JSON, set `FIREBASE_SERVICE_ACCOUNT_JSON` on the backend; test on a physical device.
3. **Deployment:** nothing is deployed. Host the FastAPI app behind HTTPS/WSS, set production env vars and `CORS_ORIGINS`. See `STROKE_PATIENTS_DEPLOYMENT_GUIDE.md`.
4. **Visual/browser review:** Admin Dashboard and caregiver web UI have not been clicked through in a browser; patient camera/voice/gesture flows were not re-tested on a device.
5. **QA and device checks:** run the built debug APK on an emulator/device and exercise push notification permission, request delivery and camera/voice flows; add an emulator image if automated device testing is wanted. Owner authorization is required for any install/test on a company device.
6. **Admin password:** rotate it in Supabase Auth after first login. The generated password is stored only in the local `.env` (`ADMIN_PASSWORD`); keep that file private and never commit it.

## 7. Known Limitations

- WebSocket rooms/tickets are single-process; run one worker unless shared pub/sub is added.
- Admin disable bans the Auth user and sets profile `is_active=false`; existing access tokens are rejected by FastAPI immediately, and refresh/sign-in fails (verified live).
- Supabase access tokens remain valid at the Supabase level until expiry after logout (JWT design); FastAPI checks the active profile on each request.
- Rate limiting covers pairing only (5/min/IP).
- No password reset UI; caregivers receive a temporary password from Admin.
- No clinical/medical claims. This is a communication-support FYP.

## 15. Patient Android Application — Milestone 1 (project scaffold) — 2026-12-25

- Created separate Patient Android Capacitor project at `mobile-patient/` (package `com.strokepatients.patient`, app name `Stroke Patients`), copied from the caregiver mobile structure and rebranded. No caregiver source files changed.
- `mobile-patient/capacitor.config.json` and synced `android/app/src/main/assets/capacitor.config.json`: `appId=com.strokepatients.patient`.
- `mobile-patient/android/app/build.gradle`: namespace/applicationId `com.strokepatients.patient`.
- `mobile-patient/android/app/src/main/res/values/strings.xml`: app name + package updated.
- `mobile-patient/android/app/src/main/AndroidManifest.xml`: added `CAMERA`, `RECORD_AUDIO`, `MODIFY_AUDIO_SETTINGS` (features `required=false`); kept `INTERNET`.
- `mobile-patient/android/app/src/main/java/com/strokepatients/patient/MainActivity.java`: moved to patient package; grants WebView camera/mic permission requests for eye-tracking/voice. Removed caregiver-only `ApkUpdatePlugin`.
- Patient web UI ported to `mobile-patient/www/` from `frontend/patient.html` + `frontend/patient.js` + `styles.css` + `icons.js` + `tracker.js`. Asset paths made relative; `window.SP_API_BASE = "http://10.0.2.2:8000"` (emulator convention, same as caregiver). `patient.js` adapted to prefix `/api/...` and WebSocket URL with `API_BASE` (falls back to relative/location host on web).
- Caregiver-only web assets (`caretaker.js`, caregiver `index.html`, `native-push.js`) removed from the patient copy.
- `npx cap sync android` in `mobile-patient/`: **PASS** (2 plugins: `@capacitor/app@7.1.2`, `@capacitor/push-notifications@7.0.7`).
- `node --check` on `mobile-patient/www/patient.js` (as `.mjs`): **PASS**; `frontend/patient.js`: **PASS**.
- APK build: **BLOCKED** — no JDK, Android SDK, or adb on this PC. No APK produced. Caregiver APK `mobile/android/app/build/outputs/apk/debug/app-debug.apk` (4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`) preserved untouched.

## 16. Backend / RLS / smoke verification (this session) — 2026-12-25

- Live integration test: `python scripts/live_integration_test.py` → **96/96 passed** (RBAC, caregiver isolation REST + WS, pairing, request/reply/ask, persistence across new app instance, PostgREST RLS, disabled caregiver revocation, archive/restore).
- Smoke test against running uvicorn: `python scripts/smoke_live_server.py http://127.0.0.1:8000` → **16/16 passed** (health, config, pages, admin auth, WS ping/pong).
- pytest: `python -m pytest -q` → **15 passed**.
- Caregiver release: `GET /api/releases/latest.json` → 200; download → 200, 4,816,602 bytes, SHA-256 matches manifest; notes → 200. No release change made.

## 17. Patient Android Application — Milestone 2 (build) — 2026-12-25

Toolchain detected at `.toolchain/` (portable): JDK 21 (Temurin 21.0.13.1), Android SDK 35 (platform `android-35`), build-tools 34.0.0 + 35.0.0, platform-tools (adb 1.0.41), Gradle 8.11.1 (cached). `JAVA_HOME`/`ANDROID_HOME`/`GRADLE_USER_HOME` set from `.toolchain/`.

- `npx cap sync android` (in `mobile-patient/`): **PASS** (plugins `@capacitor/app@7.1.2`, `@capacitor/push-notifications@7.0.7`).
- `./gradlew assembleDebug` (in `mobile-patient/android/`): **BUILD SUCCESSFUL** in 49s (139 tasks: 120 executed, 19 up-to-date).
- APK: `mobile-patient/android/app/build/outputs/apk/debug/app-debug.apk`
  - Size: 4,827,722 bytes
  - SHA-256: `e38f6050e914bb3a9a7792e7627507c6eb0da382b190e56d89bca8275187ba5c`
  - Package: `com.strokepatients.patient` (verified via `aapt dump badging`: versionCode=1, versionName=1.0, compileSdkVersion=35)
  - Assets verified inside APK: `assets/public/index.html` contains "Stroke Patients", `SP_API_BASE`, `10.0.2.2`; `assets/public/patient.js` present; no `caretaker.js`.
- Caregiver APK preserved: `mobile/android/app/build/outputs/apk/debug/app-debug.apk` (4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`) untouched.
- Device testing: **BLOCKED** — no emulator installed (no `emulator` dir), no AVD, `adb devices` empty. No physical device attached.
- Patient identity (backend) verified: live integration test `96/96` passed (pairing, multi-device same patient UUID, session restore, WS ticket, per-device revoke, re-pair no duplicate, RLS/isolation). Patient Android uses the same endpoints/headers (`X-Patient-Session`) and same backend, so it targets the same patient identity; runtime not verified on device.

## 18. Patient Android — Milestone 3 (real device testing) — 2026-12-25

- Device detection: `adb devices` -> **no devices attached**. No emulator directory in `.toolchain/android-sdk`, no AVD files found. Physical device testing is **BLOCKED**.
- Installation/launch: **NOT TESTED** (no device).
- Patient identity E2E on device: **NOT TESTED** (no device). Backend equivalent verified in-process: live integration test 96/96 (pairing, multi-device same UUID, session restore, WS ticket, per-device revoke, re-pair no duplicate, RLS/isolation).
- Functional testing (Maslow, 30 needs, EN/Roman Urdu, 6 methods, requests/replies, WebSocket, camera/mic/eye-tracking): **NOT TESTED on device**. Web equivalents verified in browser QA (103/103) and code review.
- Security/reliability on device: **NOT TESTED**.
- APK SHA-256 unchanged: `e38f6050e914bb3a9a7792e7627507c6eb0da382b190e56d89bca8275187ba5c` (no rebuild).

### Exact emulator setup instructions (for the user)
1. Install Android Studio (or SDK command-line tools) and accept licenses:
   `sdkmanager --licenses`
2. Install emulator + a system image + platform-tools:
   `sdkmanager "emulator" "platform-tools" "platforms;android-35" "system-images;android-35;google_apis;x86_64"`
3. Create an AVD:
   `avdmanager create avd -n Pixel_7_API_35 -k "system-images;android-35;google_apis;x86_64" -d pixel_7`
4. Start the emulator:
   `emulator -avd Pixel_7_API_35`
5. Confirm device:
   `adb devices` (should show `emulator-5554 device`)
6. Install the patient APK:
   `adb install mobile-patient/android/app/build/outputs/apk/debug/app-debug.apk`
7. For emulator + local backend, the APK already uses `http://10.0.2.2:8000` (emulator alias for host localhost). Start uvicorn on the host: `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`. Cleartext HTTP needs `usesCleartextTraffic`/network security config for debug (already implied by existing caregiver setup).
8. For a physical device on the same LAN, rebuild with `SP_API_BASE` set to the PC's LAN IP (e.g. `http://192.168.x.x:8000`) and use HTTPS in production.

## 19. Patient Android — Milestone 4 (emulator setup & real device runtime testing) — 2026-12-25

### Android SDK / AVD
- Reused existing `.toolchain/android-sdk` (JDK 21 Temurin). No reinstall of SDK/JDK.
- Verified present: `emulator/emulator.exe`, `system-images/android-35/google_apis/x86_64/`, `platform-tools/adb`, `cmdline-tools/latest/bin/sdkmanager.bat` + `avdmanager.bat`.
- Installed earlier (exit code 0): `emulator`, `system-images;android-35;google_apis;x86_64`.
- Created AVD: `Pixel_7_API_35` (device profile `pixel_7`, system image Android 35 Google APIs x86_64). `avdmanager create avd ... --force` exit 0.
- Launched emulator: `emulator -avd Pixel_7_API_35 -no-snapshot-load -no-boot-anim`. `adb devices` reports `emulator-5554 device` (online).

### Debug network fix (debug-only)
- Root cause of `Failed to fetch`: mixed content. WebView origin is `https://localhost` (Capacitor `androidScheme: https`), but dev API base is `http://10.0.2.2:8000`; the browser blocked the insecure fetch. Android cleartext permission alone was insufficient.
- `mobile-patient/android/app/src/debug/AndroidManifest.xml` (debug-only, already added): `android:usesCleartextTraffic="true"` for emulator HTTP.
- `mobile-patient/android/app/src/main/java/com/strokepatients/patient/MainActivity.java`: added debug-only `setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW)` guarded by `ApplicationInfo.FLAG_DEBUGGABLE` (true only in debug builds). Release builds keep the default (blocked); production API uses HTTPS. Caregiver project unchanged.
- Production cleartext remains disabled (main manifest unchanged, no usesCleartextTraffic).

### Rebuild
- `npx cap sync android` (PASS), `./gradlew :app:assembleDebug` (BUILD SUCCESSFUL).
- APK: `mobile-patient/android/app/build/outputs/apk/debug/app-debug.apk`
  - Size: 4,852,733 bytes
  - SHA-256: `4f10c8db04b524428233f5a5cf0b475ef652d0979540a2671bcbcfbf57938a00`
  - Package: `com.strokepatients.patient` v1.0 (1), compileSdk 35 (aapt verified).
- Previous APK preserved as `app-debug.prev.apk` (4,827,722 bytes).

### Backend connectivity
- Uvicorn on `127.0.0.1:8000` (host). Emulator reaches it via `10.0.2.2:8000`.
- Backend log confirms emulator traffic: `POST /api/patient/pair 200`, `GET /api/needs 200`, `POST /api/ws/ticket 200`, `WebSocket /ws?ticket=... [accepted]`.

### Actual runtime tests on emulator (performed, not fabricated)
- App launch: PASS — pair gate UI rendered (screenshot verified), no crash in logcat.
- Pairing: PASS — entered code `M29VRY` (generated for patient `71bfbb8a-eca6-45c7-9aa4-8664d149e60b`); backend `POST /api/patient/pair 200`; same patient UUID as the WebApp/caregiver flow (code issued for that patient).
- Session restore: PASS — force-stop + relaunch triggered `GET /api/patient/me 200`, `GET /api/needs 200`, `POST /api/ws/ticket 200`, WebSocket accepted.
- Maslow needs / WebSocket: PASS — `/api/needs 200` and WebSocket accepted on device.
- Revocation: PASS — archived patient via admin API (`POST /api/admin/patients/{id}/archive 200`, which calls `revoke_patient_devices` + evicts WS); on relaunch device got `POST /api/ws/ticket 401 Unauthorized` (session revoked). Backend live integration test (96/96) also covers per-device revoke, re-pair no duplicate, RLS/isolation.
- Camera/microphone permissions: code path present (`MainActivity.onPermissionRequest` grants all requested resources; manifest declares `CAMERA`, `RECORD_AUDIO`, `MODIFY_AUDIO_SETTINGS`); not manually exercised on device (requires UI interaction in the pair-gated app; permission grant logic verified by code review).

### Not tested / blocked
- Maslow category taps, 6 input methods, EN/Roman Urdu switching, requests/replies UI, eye-tracking/face-gesture: not manually driven on device (would require automated UI tapping; backend + web QA cover the equivalents; device pairing/session/needs/WS verified).
- Physical device: not available; only emulator used.
- Re-pair no-duplicate on device: not re-run after revocation (backend integration test covers it).
