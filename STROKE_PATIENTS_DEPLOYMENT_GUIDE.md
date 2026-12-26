# STROKE PATIENTS — DEPLOYMENT GUIDE

**Date:** 2026-12-25  
**Status:** The database migration and Admin bootstrap are **done** for Supabase project `kccnapwekzrmuqldsbjs`. Backend hosting, APK build and FCM are **not done**. Nothing was deployed.  
**Important:** The frontend currently calls relative paths (`/api/...`, `/ws`, `/static/...`). The simplest reliable deployment is therefore one FastAPI service (HTTPS/WSS) that serves the pages, REST API and WebSocket together. Vercel can host static pages only if API/WS routing is added; see Section 6.

## 1. Prerequisites

- Supabase project `https://kccnapwekzrmuqldsbjs.supabase.co` (exists; Auth + JWKS verified).
- Supabase database connection (already in local `.env`): session pooler `aws-1-eu-west-2.pooler.supabase.com:5432`, user `postgres.kccnapwekzrmuqldsbjs`, database `postgres`, password only in `.env`. Direct host `db.<ref>.supabase.co` is IPv6-only and did not resolve on this machine.
- An always-on host for FastAPI with WebSocket support (e.g., Render, Railway, Fly.io, or a university VPS with a reverse proxy).
- Optional: Firebase project for FCM; JDK 17 + Android SDK for the APK; Vercel account for static hosting.

## 2. Environment Variables (names only)

Server-side only (never put in frontend, mobile, or public Vercel env):
- `SUPABASE_URL`
- `SUPABASE_PUBLISHABLE_KEY` (public-safe, also returned by `/api/config`)
- `SUPABASE_SECRET_KEY` (secret — server only)
- `SUPABASE_JWKS_URL`
- `SUPABASE_JWT_AUD` (default `authenticated`)
- `DATA_BACKEND=supabase`
- `CORS_ORIGINS` (comma-separated production origins; empty → `*` in dev)
- `WS_TICKET_TTL_SEC`, `PAIRING_TTL_MIN`, `PATIENT_SESSION_DAYS`
- `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `OLLAMA_URL`, `OLLAMA_MODEL`, `LLM_TIMEOUT_SEC`
- `FIREBASE_SERVICE_ACCOUNT_JSON` (path or inline JSON; optional)
- `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` (only for the one-time admin bootstrap script; remove after use)
- `SUPABASE_DB_HOST`, `SUPABASE_DB_PORT`, `SUPABASE_DB_USER`, `SUPABASE_DB_NAME`, `SUPABASE_DB_PASSWORD` (migration/verification scripts only; the FastAPI runtime does not use them)

Local: copy `.env.example` to `.env`. `.env` is gitignored.

## 3. Step 1 — Apply the Database Migration

**Done for this project on 2026-12-25.** Reproduce on a new environment with:
```bash
python scripts/db_review.py                 # read-only pre-check
python scripts/apply_migration.py --dry-run # execute + rollback
python scripts/apply_migration.py --apply   # single transaction
python scripts/verify_database.py           # expect 18/18 checks passed
```
Alternatively, run the SQL file in Supabase Dashboard → SQL Editor. Live status: 16 tables, 27 FKs, 41 indexes, 4 triggers, 13 RLS policies, RLS enabled on all 16 tables.

## 4. Step 2 — Create the First Admin

**Done for this project:** `admin@strokepatients.app` exists with role `admin`. Its generated 24-character password is stored only in local `.env` (`ADMIN_PASSWORD`). Do not commit `.env`; rotate the password in Supabase Auth after first sign-in.

To bootstrap another environment:
```bash
# set ADMIN_EMAIL and ADMIN_PASSWORD (≥10 chars) in local .env
python scripts/create_admin.py
```
The script creates the Supabase Auth user (email confirmed), inserts `profiles` with role `admin`, writes an audit row, and removes the Auth user again if the profile insert fails.

## 5. Step 3 — Run the Backend

```bash
pip install -r requirements.txt
# .env already has DATA_BACKEND=supabase
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
# live smoke test: python scripts/smoke_live_server.py http://127.0.0.1:8000
```
In production, run behind a TLS reverse proxy (HTTPS/WSS required for camera, microphone and tokens). Start one worker unless shared pub/sub is added (WS rooms/tickets are in-process).

Health check: `GET /api/health` → `{ok:true, dataBackend:"supabase", ...}`.

Local demo without Supabase tables: set `DATA_BACKEND=memory` in `.env`. This is NOT persistent and must not be used for production.

## 6. Step 4 — Frontend Hosting

- **Recommended:** let the same FastAPI host serve `/`, `/patient`, `/caretaker`, `/setup`, `/admin` (as today). Set `CORS_ORIGINS` only if extra origins are used.
- **Vercel (optional):** Vercel hosts static files well, but the pages use relative `/api` and `/ws`. To host them separately you must either (a) add `vercel.json` rewrites for `/api/*` and `/ws` to the backend (WebSocket upgrades through third-party rewrites are not guaranteed), or (b) inject an API base URL into each page and enable CORS on the backend. This adaptation is NOT implemented; document the chosen approach before enabling.
- Never put `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY` or Firebase credentials into Vercel public env vars.

## 7. Step 5 — Caregiver Android APK

Current blocker on this machine: **resolved for a debug build** — a portable toolchain now exists under `.toolchain/` (JDK 21, platform-tools, platform 35, build-tools 35.0.0) and `assembleDebug` succeeds (`BUILD SUCCESSFUL`, exit 0; output `mobile/android/app/build/outputs/apk/debug/app-debug.apk`, 4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`). Install/runtime on an emulator or device is **not tested** (no emulator image or device).

Reproduce the portable build on this machine (no admin rights):
```bash
python scripts/setup_android_toolchain.py      # JDK 21 + SDK 35 + build-tools 35.0.0 + Gradle wrapper; reuses downloads
cd mobile
npm install
python ../scripts/sync_mobile_web.py --api-base http://10.0.2.2:8000
npx cap sync android
export JAVA_HOME="$PWD/.toolchain/jdk" ANDROID_HOME="$PWD/.toolchain/android-sdk" GRADLE_USER_HOME="$PWD/.toolchain/gradle-home"
cd android && gradlew.bat assembleDebug
# output: android/app/build/outputs/apk/debug/app-debug.apk
```
(On Windows with the repo path containing spaces, run `gradlew.bat` from `mobile/android` so the `.bat` is found; pass a quoted `--sdk_root` if you invoke `sdkmanager.bat` with absolute paths.)

Build with Android Studio/SDK on a machine:
```bash
cd mobile
npm install
npx cap add android
# place google-services.json in mobile/android/app/ (required for FCM)
python ../scripts/sync_mobile_web.py --api-base https://<your-backend-host>
npx cap sync android
cd android && gradlew.bat assembleDebug
# output: android/app/build/outputs/apk/debug/app-debug.apk
```
- For emulator + local backend use `--api-base http://10.0.2.2:8000`; cleartext HTTP needs an Android `network_security_config`/`usesCleartextTraffic` for debug only. Production must use HTTPS.
- Release builds require the owner's signing keystore; signing credentials are not included and must not be committed (`.gitignore` excludes `*.jks`, `*.keystore`, `google-services.json`, `*.apk`).
- Debug APK: **built** (`app-debug.apk`, 4,816,602 bytes, SHA-256 `0970c5eb…93c0fa15`, badging: `com.strokepatients.caregiver` v1.0, targetSdk 35, INTERNET/POST_NOTIFICATIONS/ACCESS_NETWORK_STATE/FCM permissions). **Install/run on an emulator or device: not tested** — no emulator image or device was attached (`adb devices` empty). Release signing and Firebase `google-services.json` remain owner actions.

## 8. Step 6 — Firebase Cloud Messaging (optional)

1. Owner creates a Firebase project + Android app `com.strokepatients.caregiver`.
2. Download `google-services.json` → `mobile/android/app/` (not committed).
3. Download a service account JSON → set `FIREBASE_SERVICE_ACCOUNT_JSON=/path/service-account.json` on the backend (not committed).
4. Restart backend → `/api/health` shows `pushConfigured: true`.
5. Install the APK, sign in as caregiver, accept notification permission → token registered in `caregiver_device_tokens`.
6. Test foreground, background and closed-app delivery on a physical device. Android battery optimization/OEM policies may delay or block closed-app delivery; this is expected and documented to users.

## 9. Verification Checklist After Deployment

- [x] Migration applied and verified (16 tables, RLS live-verified).
- [x] Admin bootstrap completed; admin sign-in and `/api/auth/me` verified live; `/admin` page returns 200 (browser visual review still to do).
- [ ] Caregiver account created in Admin Dashboard; caregiver can sign in on `/caretaker`.
- [ ] Caregiver creates a patient; unique code shown; Admin sees it.
- [ ] Admin assigns/removes a caregiver; removed caregiver loses access immediately.
- [ ] Pairing code works on patient device; second use fails; device appears in Admin.
- [ ] Patient request appears only on assigned caregiver's screen; reply reaches patient.
- [ ] Communication history and audit logs contain the events.
- [ ] Secret scan: no secret in frontend/mobile/public env.
- [ ] HTTPS/WSS enabled; CORS restricted to production origins.
- [ ] Supabase backup policy confirmed; test restore once.
- [ ] APK debug build installed; push tested to the extent possible.

## 10. Rollback and Backups

- Database: Supabase automated backups (plan dependent). Before a schema change, create a manual backup/snapshot. The migration only creates objects and seeds two settings; rollback is dropping the new objects in a maintenance window (requires owner approval).
- Backend: keep the previous release deployable; do not run schema-breaking migrations during a demo.
- APK: keep the previous APK version available for caregivers.
- Secrets rotation: rotate Supabase secret key / Firebase service account / Gemini key immediately if exposed; update backend env only.

## 11. Split Hosting: Vercel Frontend + Render Backend (prepared 2026-12-26)

- `render.yaml` (repo root) defines the Render Blueprint: Python runtime, root directory `.`, build `pip install -r requirements.txt`, start `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`, health check `/api/health`, single worker, plan `free`, region `frankfurt`.
- `.python-version` pins Python `3.12.10`.
- Secrets (`SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `SUPABASE_JWKS_URL`, `CORS_ORIGINS`) use `sync: false` in `render.yaml`. Enter their values in the Render Dashboard; source values from local `.env`.
- `CORS_ORIGINS` must be the final Vercel origin (for example `https://<project>.vercel.app`) with no trailing slash.
- `frontend/config.js` holds public runtime URLs. Leave `SP_API_BASE` empty when FastAPI serves the frontend. For split hosting set `window.SP_API_BASE = "https://<render-service>.onrender.com"`. `SP_WS_BASE` is optional and defaults to `SP_API_BASE`.
- `vercel.json` has no `/api/*` or `/ws` rewrites. The browser calls the Render URL directly (REST and WSS); Vercel does not proxy WebSockets.
- Render free plan sleeps after 15 minutes without traffic, takes about 1 minute to wake, and loses in-memory WebSocket tickets on sleep or restart. Upgrade to Starter ($7/month) only with owner approval.
- Steps: (1) `render login` then `render blueprints create`, or Dashboard > New > Blueprint. (2) Enter env values and wait for `/api/health` to return `ok: true` and `dataBackend: "supabase"`. (3) `vercel login` then `vercel --prod` from repo root. (4) Put the Render URL in `frontend/config.js`, set `CORS_ORIGINS` to the Vercel URL, commit and redeploy both.
