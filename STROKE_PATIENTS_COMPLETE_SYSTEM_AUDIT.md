# STROKE_PATIENTS_COMPLETE_SYSTEM_AUDIT

**Audit date:** 2026-12-24 (local workspace inspection)  
**Audit type:** Read-only technical audit (no source files modified)  
**Project inspected:** `C:\Users\AIMPIRE\Documents\Sada Assist\stroke-patient-fyp`

## 1. Executive Summary

The inspected project is a working browser-based assistive communication prototype named in UI as **Stroke Patients** (package/folder still named `stroke-patient-fyp`). It is **not** the full connected system requested in the new requirement.

**What exists (verified):**
- FastAPI backend with REST endpoints, a single WebSocket endpoint (`/ws`), and static frontend hosting.
- Patient, Caretaker, Setup, and Home web pages (HTML/CSS/JS).
- 5 Maslow-inspired categories and 30 needs in `data/needs.json` (6 per category), English + Roman Urdu, Yes/No flow, “Something Else”.
- 6 interaction methods in UI/code: Hover Dwell, Voice, Key/Button, Blink Scan, Eye Gaze, Face Switch.
- Browser-local MediaPipe Face Landmarker tracking (`frontend/tracker.js`) for blink/gaze/face gestures.
- Browser SpeechRecognition voice command handling (patient page).
- Real-time patient↔caretaker messaging over WebSocket, caregiver replies, ask-yes/no, request lifecycle stages.
- Gemini/Ollama/template LLM message service with 6-second timeout and safety filter fallback.
- In-memory state only (`StateStore`), persisted only as JSON seed data (`data/needs.json`).

**What does not exist (verified missing):**
- No Admin Dashboard.
- No authentication/login, roles, permissions, sessions, or user accounts.
- No Patient Profile System, no unique Patient ID model, no caregiver assignment, no patient-caregiver authorization.
- No persistent database (no SQLite/Postgres/MySQL/ORM/migrations). State is lost on restart.
- No Android APK / Capacitor / WebView project.
- No push notification service (no FCM/APNs/service worker push).
- No tests, no CI, no Docker, no deployment config.

**Safety/risk highlights:**
- No auth on REST or WebSocket; any client can join as patient/caretaker/setup and read/send events.
- CORS not configured explicitly (same-origin app today).
- API key is server-side env var (`GEMINI_API_KEY`) — not exposed to frontend (good). `.env` file is not present; only `.env.example`.
- In-memory history capped at 50; no audit persistence.
- Caretaker “mobile” is just the web page URL, not an installable secure APK.

**Recommendation:** Keep the existing patient communication flow as the patient-web core, but add a new shared backend domain (auth, users, patients, assignments, events, notifications) and a persistent database before building Admin/Caregiver Android features. Do not rewrite working patient interaction code.

## 2. Complete Project Folder Structure

```text
stroke-patient-fyp/
├── .env.example
├── requirements.txt
├── backend/
│   ├── _init_.py                  (empty; note: not standard __init__.py)
│   ├── __pycache__/               (compiled .pyc artifacts present)
│   ├── llm_service.py
│   ├── main.py
│   └── state_store.py
├── data/
│   └── needs.json
├── frontend/
│   ├── caretaker.html
│   ├── caretaker.js
│   ├── icons.js
│   ├── index.html
│   ├── patient.html
│   ├── patient.js
│   ├── setup.html
│   ├── setup.js
│   ├── styles.css
│   ├── styles.css.bak             (backup file)
│   └── tracker.js
└── screenshots/
    ├── caretaker-desktop.png
    ├── caretaker-mobile.png
    ├── homepage-desktop.png
    ├── homepage-mobile.png
    ├── patient-desktop.png
    ├── patient-mobile.png
    ├── patient-needs.png
    ├── setup-desktop.png
    └── setup-mobile.png
```

**Observed counts (verified):** 4 Python files (incl. empty `_init_.py`), 4 HTML, 5 JS, 1 CSS (+1 .bak), 1 JSON data file, 9 screenshots, 1 requirements file, 1 env example. No test files. No Android/Capacitor project. No DB files/migrations.

## 3. Actual Technology Stack

| Layer | Actual (verified) | Notes |
|---|---|---|
| Backend runtime | Python 3.12.10 (`python --version`) | Local machine check |
| Web framework | FastAPI 0.115.6 | `requirements.txt`, `backend/main.py` |
| ASGI server | Uvicorn 0.32.1 (`uvicorn[standard]`) | `requirements.txt` |
| Realtime | FastAPI WebSocket endpoint + `websockets==13.1` | `/ws` in `main.py` |
| HTTP client | `httpx==0.28.1` | Gemini/Ollama calls |
| Config | `python-dotenv==1.0.1`, `.env.example` | `.env` not present |
| Validation | `pydantic==2.10.3` in requirements | Not actively used in inspected code |
| Data/storage | JSON file + in-memory Python objects | `data/needs.json`, `StateStore` |
| Frontend | Static HTML + CSS + vanilla JS (ES modules) | Served by FastAPI `/static` |
| Icons | Inline SVG map | `frontend/icons.js` |
| Face/eye tracking | MediaPipe Tasks Vision Face Landmarker (browser CDN, WASM/model remote) | `frontend/tracker.js` |
| Voice input | Browser `SpeechRecognition` / `webkitSpeechRecognition` | `frontend/patient.js` |
| Voice output | Browser `speechSynthesis` not used; audio beep via Web Audio | caretaker beep only |
| LLM providers | Gemini API (optional), Ollama local (optional), template fallback | `backend/llm_service.py` |
| Android/APK | None | No Capacitor/Gradle/Android project found |
| DB/Auth/Push | None | No dependencies or code |

## 4. Existing Functionality Audit

| Feature | Status | Evidence |
|---|---|---|
| 5 Maslow-inspired need categories | **Verified** | `data/needs.json` has 5 levels: physiological, safety, belonging, esteem, self_actualization |
| 30 patient needs | **Verified** | `data/needs.json` has 30 needs, 6 per level |
| English and Roman Urdu | **Verified** | All level/need/message/reply/quickAsk text has `en` and `ur`; language toggle in patient/setup |
| Yes / No / Something Else | **Verified** | Patient renders Yes/No screen for active ask; “Something Else” tile sends `isSomethingElse` request |
| Eye tracking and blink detection | **Partially verified (code present, hardware not tested)** | `tracker.js` computes blink (blendshapes + EAR), gaze mapping; patient uses blink_scan/eye_gaze. No live webcam test performed |
| Facial gestures | **Partially verified (code present)** | Face Switch uses brow/mouth/smile/blink signals; threshold/calibration UI exists |
| Voice commands | **Partially verified (code present)** | Patient uses browser SpeechRecognition; number/yes/no/back/cancel parsing. No mic test performed |
| Touch and pointer dwell | **Verified (code/UI), device behavior partially tested** | Pointer dwell hover timer + click handlers; touch not physically tested on mobile device |
| Keyboard interaction | **Verified (code present)** | Keys 1–8, Space/Enter select, Escape cancel, arrows navigate |
| Patient-to-caregiver communication | **Verified** | WS `request` creates record and broadcasts `request:new`; caretaker feed renders it |
| Caregiver replies | **Verified** | WS `reply` updates request and broadcasts `reply:new`; patient shows reply banner |
| Setup and calibration | **Verified (UI/API path)** | Setup page updates settings via WS; auto-threshold uses local tracker samples; reset endpoint exists |
| Gemini/Ollama AI assistance and fallback | **Partially verified** | Code paths exist; timeout/safety/template fallback implemented. Live Gemini/Ollama not tested (not configured) |
| Real-time WebSocket communication | **Verified** | `/ws` accepts connections; local WS test received sync/join/request/ask events |
| Adaptive ordering/suggestions | **Verified (logic present)** | `StateStore` usage counts + weighted suggestions; reset endpoint clears |
| Sound/vibration alerts | **Partially verified (code present)** | Caretaker beep + `navigator.vibrate`; no device vibration/audio hardware test |

## 5. Frontend Redesign Status

**Status:** Redesigned/polished UI is present (as per prior project state), but this audit did not change it.

**Verified observations:**
- Branding visible as “Stroke Patients” across `index.html`, `patient.html`, `caretaker.html`, `setup.html`.
- Temporary text brand mark “SP” (`.brand-mark`) is used; no logo image asset integrated.
- Shared design system in `frontend/styles.css` (Inter font, white/blue/black palette, responsive rules, reduced-motion rule, focus-visible styles).
- Mobile nav toggle exists on all pages.
- Screenshots exist (9 PNGs) at 1440x1000 desktop and 390x844 mobile.
- `styles.css.bak` exists (leftover backup file).

**Not re-verified in this audit:** Full responsive pass at all required widths and browser console checks (prior summary reported pass; no new browser automation run in this audit).

## 6. Backend Assessment

**Strengths (verified):**
- Simple, readable FastAPI app with clear message types.
- WebSocket broadcast model supports real-time caregiver updates.
- LLM service isolates provider selection, timeout cap (`<=6s`), safety filter, and template fallback.
- Request lifecycle stages exist (`created`, `delivered`, `answered`, `closed`).
- Provider status endpoint does not expose secrets.

**Gaps / risks:**
- No authentication or authorization on any endpoint/WS.
- No input schema validation beyond ad-hoc checks.
- No rate limiting / abuse protection.
- No persistence; restart loses requests, settings, usage counts, active ask.
- No user/patient/caregiver entities.
- Single global state for all connected users (no tenant/patient separation).
- `ConnectionManager.broadcast` catches all exceptions broadly.
- `datetime.utcnow()`-style behavior avoided (uses UTC aware) but no timezone/user locale model.
- No logging/audit trail beyond console print.
- No tests.

## 7. Database Assessment

**Current state:** **No database.**

**Verified evidence:**
- `requirements.txt` has no DB driver/ORM (no SQLAlchemy, asyncpg, psycopg, sqlite libs beyond stdlib unused).
- Code has no DB imports/queries/migrations.
- Only persistent data file: `data/needs.json` (static catalog).
- Runtime state in memory: `StateStore.requests`, `active_ask`, `usage_counts`, `feedback_bonus`, `settings`.

**Impact:**
- Cannot support patient profiles, caregiver accounts, assignments, audit history, multi-device continuity, or secure APK login.
- Data loss on server restart/process crash.
- Cannot enforce patient-caregiver authorization safely.

## 8. Patient Profile System Architecture

**Current state:** Not implemented.

**Target architecture (proposed, not implemented):**

```mermaid
flowchart LR
    A[Admin Dashboard] -->|HTTPS/JWT| API[FastAPI Backend]
    C[Caregiver Android APK] -->|HTTPS/JWT + FCM token| API
    P[Patient Web App] -->|HTTPS + Patient session/link code| API
    API --> DB[(PostgreSQL)]
    API --> WS[WebSocket Manager]
    API --> PUSH[FCM Push Service]
    WS --> C
    WS --> P
    PUSH --> C
    DB --> API
```

**Proposed Patient Profile domain (minimum):**
- `patients`: id (UUID), patient_code (human unique ID), name, DOB/age range (optional), language, profile_status, notes (non-clinical), created_by, created_at.
- `patient_preferences`: preferred_language, default_selection_method, accessibility settings.
- `patient_caregiver_links`: patient_id, caregiver_id, relationship, permission_level, active.
- `patient_devices`: patient_id, device_type (web/tablet), last_seen, active session.
- `requests` / `communication_events`: immutable event log linked to patient_id.

## 9. Admin Permissions

**Current state:** No admin role/auth.

**Proposed Admin permissions (RBAC):**
- `admin.users.create/read/update/disable` (admins/caregivers).
- `admin.patients.create/read/update/archive`.
- `admin.assignments.create/read/update/remove`.
- `admin.devices.read/revoke`.
- `admin.requests.read` (all, audit).
- `admin.settings.manage` (global/non-secret).
- `admin.audit.read`.
- Must not view secrets/API keys in plaintext.

## 10. Caregiver Permissions

**Current state:** No caregiver role/auth.

**Proposed Caregiver permissions (least privilege):**
- `caregiver.self.read/update` (own profile/password/device token).
- `caregiver.patients.read_assigned` only.
- `caregiver.patients.create` (optional, if allowed by policy) but auto-linked to creator and auditable.
- `caregiver.requests.read_assigned`.
- `caregiver.requests.reply_assigned`.
- `caregiver.requests.close_assigned`.
- `caregiver.ask.send_assigned`.
- `caregiver.connections.manage_assigned` (only assigned patient links/devices, if enabled).
- Deny by default for all non-assigned patient IDs.

## 11. Patient-Caregiver Relationships

**Current state:** No relationship model. All caretakers receive all broadcasts.

**Proposed model:**

```mermaid
erDiagram
    USERS ||--o{ CAREGIVER_PROFILES : has
    USERS ||--o{ ADMIN_PROFILES : has
    USERS ||--o{ AUDIT_LOGS : performs
    CAREGIVER_PROFILES ||--o{ PATIENT_CAREGIVER_LINKS : assigned
    PATIENTS ||--o{ PATIENT_CAREGIVER_LINKS : linked
    PATIENTS ||--o{ PATIENT_SESSIONS : has
    PATIENTS ||--o{ REQUESTS : generates
    REQUESTS ||--o{ REQUEST_REPLIES : receives
    REQUESTS ||--o{ REQUEST_ASKS : triggers
    CAREGIVER_PROFILES ||--o{ DEVICE_TOKENS : owns

    USERS {
      uuid id PK
      string email
      string password_hash
      string role
      bool is_active
      datetime created_at
    }
    PATIENTS {
      uuid id PK
      string patient_code UK
      string display_name
      string preferred_language
      string status
      datetime created_at
    }
    PATIENT_CAREGIVER_LINKS {
      uuid id PK
      uuid patient_id FK
      uuid caregiver_id FK
      string relationship_type
      bool can_receive_alerts
      bool can_reply
      bool is_active
    }
    REQUESTS {
      uuid id PK
      uuid patient_id FK
      string need_id
      string level
      string message_text
      string stage
      datetime created_at
    }
```

## 12. Patient Web App Integration

**Current state:** Patient web app works but is anonymous/global.

**Required integration (proposed):**
- Add patient identity bootstrap: QR/link/code login (no typed password for impaired patient) resolves to `patient_id` + short-lived patient session token.
- Bind WebSocket join to authenticated patient session and patient room.
- Keep existing UI/interaction methods and need IDs unchanged.
- Store selected language/method/settings per patient profile (with local fallback).
- Send requests with `patient_id`, `patient_code`, device/session metadata.
- Caregiver replies/asks route only to authorized linked caregivers and that patient session.

**Preservation note:** Existing `needId`s, levels, messages, and interaction methods can remain unchanged; add identity/context around them.

## 13. Android APK Architecture

**Current state:** No Android project.

**Evaluation (for caregiver-only APK):**

| Option | Fit | Pros | Cons | Recommendation |
|---|---|---|---|---|
| Capacitor (wrap web caregiver UI) | Medium-high | Reuses existing JS/HTML/CSS; fast MVP; easy API/WebSocket reuse | Push/background requires native plugins; WebSocket background limits on Android; must secure auth/session storage | **Best MVP path** if caregiver UI is reused |
| Android WebView (custom native shell) | Medium | Lightweight wrapper control; easier native hooks than pure browser | More manual Android work than Capacitor; still WebView constraints | Good if minimal native shell needed |
| Native Kotlin app | High long-term | Best push/background/security/UX control | Highest effort; duplicates frontend logic | Best phase-2/production path |
| React Native/Flutter | Medium | Cross-platform native app | New stack; does not reuse existing vanilla frontend directly | Not ideal for this existing codebase |

**Recommended architecture (MVP):** Capacitor-based caregiver app using existing caregiver UI/components where possible + native FCM plugin + secure token storage + deep link to patient request.
**Required native capabilities:** FCM token registration, notification tap handling, secure storage, offline/session expiry handling.

## 14. Shared Backend Architecture

**Proposed target (not implemented):**

```mermaid
flowchart TB
    subgraph Clients
      AD[Admin Dashboard Web]
      CW[Caregiver Web]
      CA[Caregiver Android APK]
      PW[Patient Web App]
    end

    subgraph Backend[FastAPI Backend]
      AUTH[Auth/RBAC]
      PAT[Patient Profile API]
      REQ[Request/Communication API]
      WSM[WebSocket Rooms]
      NOTIF[Notification Service]
      LLM[LLM Service existing]
    end

    subgraph Data
      PG[(PostgreSQL)]
      REDIS[(Redis optional: presence/pubsub)]
    end

    FCM[Firebase Cloud Messaging]

    AD --> AUTH
    CW --> AUTH
    CA --> AUTH
    PW --> AUTH
    AUTH --> PAT
    AUTH --> REQ
    REQ --> LLM
    REQ --> PG
    PAT --> PG
    REQ --> WSM
    REQ --> NOTIF
    NOTIF --> FCM
    WSM --> REDIS
    FCM --> CA
    WSM --> CW
    WSM --> PW
```

## 15. Proposed Database Schema

**Minimum tables (proposed):**
- `users` (id, email/phone, password_hash, role, is_active, created_at, last_login_at)
- `admin_profiles` (user_id FK, name)
- `caregiver_profiles` (user_id FK, name, phone, status)
- `patients` (id, patient_code UNIQUE, display_name, language, status, created_by, created_at, updated_at)
- `patient_preferences` (patient_id FK, language, selection_method, face_threshold, dwell_ms, scan_speed, sound_enabled, vibration_enabled)
- `patient_caregiver_links` (id, patient_id FK, caregiver_id FK, relationship_type, permissions JSON/flags, active, created_at)
- `patient_sessions` (id, patient_id FK, session_token_hash, device_type, created_at, expires_at, revoked_at)
- `caregiver_device_tokens` (id, caregiver_id FK, platform, fcm_token, last_seen_at, active)
- `communication_requests` (id, patient_id FK, need_id, level, need_label_en/ur, message_text, source, urgency, stage, selection_method, created_at)
- `request_replies` (id, request_id FK, caregiver_id FK, reply_text, created_at)
- `request_ask_events` (id, request_id FK nullable, patient_id FK, question, answer, asked_by, created_at, answered_at)
- `audit_logs` (id, actor_user_id, action, entity_type, entity_id, metadata_json, created_at)

**Key constraints/indexes:** unique `patients.patient_code`; unique active link `(patient_id, caregiver_id)`; indexes on `communication_requests(patient_id, created_at)`, `patient_caregiver_links(caregiver_id, active)`, `caregiver_device_tokens(caregiver_id, active)`.

## 16. Proposed API Endpoints

**Auth (new):**
- `POST /api/auth/login`
- `POST /api/auth/logout`
- `POST /api/auth/refresh`
- `GET /api/auth/me`

**Admin (new):**
- `POST /api/admin/caregivers`
- `GET /api/admin/caregivers`
- `PATCH /api/admin/caregivers/{id}`
- `POST /api/admin/patients`
- `GET /api/admin/patients`
- `GET /api/admin/patients/{id}`
- `PATCH /api/admin/patients/{id}`
- `POST /api/admin/patients/{id}/assign-caregiver`
- `DELETE /api/admin/patients/{id}/assign-caregiver/{caregiverId}`
- `GET /api/admin/audit-logs`

**Caregiver (new):**
- `GET /api/caregiver/patients` (assigned only)
- `POST /api/caregiver/patients` (optional policy-controlled)
- `GET /api/caregiver/patients/{id}`
- `GET /api/caregiver/patients/{id}/requests`
- `POST /api/caregiver/patients/{id}/replies`
- `POST /api/caregiver/patients/{id}/ask`
- `POST /api/caregiver/device-tokens`

**Patient (new, identity-bound):**
- `POST /api/patient/session/bootstrap` (code/QR/link token)
- `GET /api/patient/me`
- `GET /api/patient/needs` (can reuse existing catalog)
- `POST /api/patient/requests`
- `POST /api/patient/answers`

**Existing endpoints to preserve/compat-wrap:**
- `GET /api/health`, `GET /api/needs`, `GET /api/state` (scope by auth/patient), `POST /api/order/reset` (scope by patient), `POST /api/requests/preview-llm` (scope/auth).

## 17. Proposed WebSocket Events

**Keep existing event names/payloads for compatibility where possible** (`sync`, `join`, `request`, `ask`, `answer`, `reply`, `request:update`, `request:close`, `request:feedback`, `settings:update`, `order:reset`, `presence`).

**Add identity-scoped events/fields (proposed):**
- `join` add: `authToken`/session, `patientId`, `deviceType`.
- Server room key: `patient:{patientId}`.
- All request/ask/reply payloads include `patientId`, `patientCode`.
- New: `auth:error`, `patient:assigned`, `patient:profile:update`, `notification:ack`.
- New caregiver APK events: `device:register`, `presence:caregiver`.

**Authorization rule:** server validates role + assignment before joining room or accepting request/reply/ask events.

## 18. Push Notification Architecture

**Current state:** No push notifications. Caretaker alerts only while web page is connected and foregrounded.

**Limitation:** WebSocket alone cannot deliver alerts when APK is closed/backgrounded reliably on Android.

**Proposed design:**
- Keep WebSocket for live in-app updates.
- Add FCM for caregiver APK background/closed notifications.
- On `request:new` (urgent/normal policy): persist event → send WS to connected assigned caregivers → send FCM to active caregiver device tokens.
- Notification payload contains minimal data (request id, patient code/name, urgency, short text); app fetches full details via authenticated API.
- Track delivery/ack: `sent`, `delivered` (FCM response), `opened`, `answered`.

```mermaid
sequenceDiagram
    participant P as Patient Web
    participant B as FastAPI
    participant DB as PostgreSQL
    participant WS as WS Room
    participant F as FCM
    participant C as Caregiver APK

    P->>B: POST/WS request (patient session)
    B->>DB: Insert communication_request
    B->>WS: Broadcast request:new to patient room
    B->>F: Send push to assigned caregiver tokens
    F-->>C: Notification (background/closed)
    C->>B: Open app + GET request details (JWT)
    C->>B: Reply/Ask action
    B->>DB: Store reply
    B->>WS: Broadcast reply:new
```

## 19. Security Assessment

| Area | Current status | Risk |
|---|---|---|
| Authentication | **Missing** | Anyone with URL can use all screens |
| Authorization/RBAC | **Missing** | No admin/caregiver/patient separation |
| Patient-caregiver isolation | **Missing** | Global broadcast/state |
| WebSocket auth | **Missing** | Any client can send `join/request/reply/settings` |
| Data persistence | **Missing** | No audit/history durability |
| Secrets handling | **Partial** | Gemini key server-side env; no `.env` committed found; but no secret manager |
| Transport security | **Unknown/dev** | Local HTTP; production TLS not configured |
| Input validation | **Basic** | Ad-hoc checks only |
| Rate limiting | **Missing** | WS/HTTP abuse possible |
| Session/device management | **Missing** | No tokens, no revocation |
| PII/privacy controls | **Missing** | Patient profiles/history not designed yet; future PII risk |
| Dependency/security scanning | **Not present** | No audit pipeline |

## 20. Testing Results

### Executed (safe, non-destructive)

| Check | Result | Evidence |
|---|---|---|
| Python compile (`backend/main.py`, `llm_service.py`, `state_store.py`) | **PASS** | `python -m py_compile ...` exited OK |
| JS syntax (`frontend/*.js`) | **PASS** | `node --check` OK for caretaker.js, icons.js, patient.js, setup.js, tracker.js |
| Backend startup | **PASS (already running)** | Port 8000 already in use; health endpoint responded |
| Health endpoint | **PASS** | `GET /api/health` => `{"ok":true,...}` |
| Needs endpoint | **PASS** | `GET /api/needs` returned 5 levels, 30 needs, 6 quickAsk |
| State endpoint | **PASS** | `GET /api/state` returned expected keys including requests/settings/orderedNeedIds/providerStatus |
| Page availability | **PASS** | `/`, `/patient`, `/caretaker`, `/setup` returned HTTP 200 |
| WebSocket basic flow | **PASS** | WS connect received sync; join/request/ask events produced server messages |
| Screenshot artifacts present | **PASS** | 9 PNGs exist; dimensions verified (1440x1000 and 390x844) |

### Not executed / not possible in this audit

| Check | Status | Reason |
|---|---|---|
| Full responsive browser pass at 320/360/375/390/430/768/1024/1280/1366/1440/1920 | **Not re-run** | No browser automation run in this audit; prior summary reported pass |
| Browser console/page-error check on all pages | **Not re-run** | No browser automation run in this audit |
| Real webcam blink/gaze/gesture | **Untested** | Requires camera/human interaction |
| Real microphone voice commands | **Untested** | Requires mic/browser permission/human speech |
| Mobile vibration/sound behavior | **Untested** | Requires physical device |
| Live Gemini generation | **Untested** | `GEMINI_API_KEY` not configured |
| Live Ollama generation | **Untested** | `OLLAMA_URL` not configured; local Ollama not verified |
| Two-device real-time round trip | **Partially untested** | WS protocol tested locally; no physical second device test |
| Existing automated tests | **N/A** | No tests found |

## 21. Missing Features

**Requested but missing:**
- Admin Dashboard (web).
- Caregiver Android APK.
- Secure login/authentication (admin/caregiver/patient session).
- Patient Profile System with unique Patient ID.
- Caregiver account management.
- Patient-caregiver assignment/authorization model.
- Shared persistent database.
- Push notifications (FCM) for background/closed APK.
- Device/session management.
- Audit logs and durable communication history.
- Role-based access control.
- Admin/caregiver CRUD APIs for profiles/assignments.

**Project-quality gaps:**
- No automated tests.
- No migration system.
- No CI/CD.
- No production deployment/TLS config.
- No observability (structured logs/metrics).

## 22. Development Roadmap

### Phase 0 — Safety baseline (no behavior break)
- Add DB (PostgreSQL recommended) and migration tool (Alembic).
- Add config separation for dev/prod; keep secrets server-side.
- Add structured logging and audit table.
- Add automated tests for existing request/WS flows.

### Phase 1 — Identity & authorization core
- Implement users/roles (admin, caregiver) + JWT/session auth.
- Implement Patient Profile System (`patient_code` unique, profile fields, status).
- Implement patient-caregiver assignment and RBAC enforcement.
- Scope all existing request/state/WS events by patient.

### Phase 2 — Admin dashboard
- Admin login.
- Patient CRUD + caregiver CRUD + assignment UI.
- System status and communication audit views.

### Phase 3 — Caregiver Android APK (MVP)
- Choose Capacitor (recommended MVP) or native Kotlin (phase-2).
- Reuse caregiver flows: login, assigned patient list, request feed, reply/ask.
- Add FCM token registration and push handling.
- Add secure token storage and session expiry.

### Phase 4 — Patient web integration
- Patient bootstrap via code/QR/link.
- Persist patient preferences/history.
- Keep all existing interaction methods/needs unchanged.

### Phase 5 — Notifications, QA, hardening
- FCM background/closed notifications + in-app WS sync.
- Permission tests (no unauthorized patient access).
- Load/reconnect tests, offline handling, audit review.
- Pilot/UAT with caregivers.

**Suggested implementation order (critical path):** DB + Auth/RBAC + Patient Profile/Assignment → scoped APIs/WS → Admin dashboard → Caregiver APK + FCM → QA/hardening.

## Stop / Approval Gate

This audit is complete. **No source files were modified, no dependencies installed, no features implemented, and no APK generated.**

Waiting for your explicit approval before making any code changes. 
