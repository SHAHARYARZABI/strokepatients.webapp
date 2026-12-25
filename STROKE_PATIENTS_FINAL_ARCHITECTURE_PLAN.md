# STROKE PATIENTS — FINAL ARCHITECTURE PLAN

**Document type:** Read-only architecture review and implementation planning  
**Date:** 2026-12-25  
**Project:** Stroke Patients (academic FYP) — "Developing a Language Support System for Stroke Patients Using Large Language Models (LLMs) & Maslow's Model"  
**Project root inspected:** `stroke-patient-fyp/`  
**Companion document (unchanged):** `stroke-patient-fyp/STROKE_PATIENTS_COMPLETE_SYSTEM_AUDIT.md`

**Status labels used in this document:**

| Label | Meaning |
|---|---|
| **VERIFIED** | Directly confirmed in the existing project files or safe read-only checks in this review. |
| **PROPOSED** | Recommended future design. Not implemented. |
| **NOT VERIFIED** | Needs later testing, deployment access, or owner confirmation. |
| **REQUIRES APPROVAL** | The project owner must decide before implementation. |

**Execution rule:** No source code, dependency, configuration, database, deployment, or APK was changed or created by this review. The only new file is this report. Nothing was implemented. The project owner must approve this plan before any phase starts.

---

## 1. Executive Summary

The existing application is a working, single-instance, browser-based assistive communication prototype (**VERIFIED**). It has a FastAPI backend, a WebSocket endpoint, four static web pages, 5 Maslow levels, 30 needs, English/Roman Urdu text, 6 interaction methods, and an LLM service with template fallback. It has **no** database, accounts, roles, patient profiles, assignments, admin dashboard, Android app, push notifications, or automated tests (**VERIFIED**).

The recommended target is a **hybrid, four-part system**:

1. **Admin Dashboard** — web app for patient profiles, caregiver accounts, assignments, device pairing, history, audit logs.
2. **Patient Web App** — the existing patient page, preserved, with a small pairing/session layer added.
3. **Caregiver Android APK** — Capacitor shell around a caregiver UI, with Firebase Cloud Messaging (FCM) for background/closed notifications.
4. **Shared Backend** — existing FastAPI extended with authentication, role-based access control, patient-level authorization, persistent storage, room-scoped WebSocket events, and FCM delivery. Supabase provides PostgreSQL, Auth, and (optionally) Realtime pub/sub. Vercel hosts the static frontends; FastAPI runs on an always-on host.

**Why this design:** it preserves the working patient interaction code and need IDs, puts all authorization on the server, gives every request and reply a durable patient-linked record, and adds a real background notification path for caregivers without trusting the frontend.

**Five critical security problems to solve:**
- No authentication on any REST endpoint or WebSocket.
- Global broadcast means every caretaker receives every patient event.
- No patient identity, patient profile, or assignment data model.
- All state is in memory and is lost on restart.
- No session, device, or audit controls.

**Hosting recommendation:** Vercel for static patient/admin/caregiver web frontends; Supabase for PostgreSQL and Auth; an always-on FastAPI host for REST and WebSockets; FCM for push. Vercel now supports WebSockets for Python Functions (generally available since 20 Oct 2026), but each connection is pinned to one function instance and closes at the function maximum duration (300 s on Hobby, 800 s on Pro, up to 1,800 s in beta). That is acceptable only with reconnect logic and external shared state. For a caregiver alert system, an always-on backend is simpler and safer. **(NOT VERIFIED — no deployment performed.)**

**Owner decisions needed (summary):** hosting choice, Supabase plan, caregiver-created patient policy, multi-caregiver behavior, Android packaging path, FCM/Firebase ownership, admin account bootstrap, and data retention. See Section 26.

---

## 2. Existing Project Assessment

### 2.1 What was inspected in this review

| Item | Action | Result |
|---|---|---|
| `STROKE_PATIENTS_COMPLETE_SYSTEM_AUDIT.md` | Read in full | **VERIFIED** — complete audit read |
| `backend/main.py` | Read in full | **VERIFIED** |
| `backend/state_store.py` | Read in full | **VERIFIED** |
| `backend/llm_service.py` | Read in full | **VERIFIED** |
| `requirements.txt`, `.env.example` | Read in full | **VERIFIED** |
| `frontend/caretaker.js`, `frontend/setup.js`, `frontend/caretaker.html` | Read in full | **VERIFIED** |
| `frontend/patient.js` | Read; output cut at 20k token limit (first half inspected) | **VERIFIED (partial read)** |
| `frontend/index.html`, `patient.html`, `setup.html`, `icons.js`, `tracker.js`, `styles.css` | Not re-read in this review; present and described in prior audit | **VERIFIED PRESENT; details from prior audit** |
| `data/needs.json` | Read in full | **VERIFIED** |
| `screenshots/*.png` (9 files) | Present via file listing | **VERIFIED PRESENT** |
| Python compile | `python -m py_compile` on 3 backend files | **PASS** |
| JS syntax | `node --check` on all 5 JS files | **PASS** |
| `GET /api/health`, `GET /patient` | Attempted read-only check | **Could not connect — server not running at review time** (prior audit verified these when running) |
| Supabase project `https://kccnapwekzrmuqldsbjs.supabase.co` | Not accessed (no credentials requested, read-only task) | **NOT VERIFIED** |
| GitHub repo and Vercel link | Not accessed | **NOT VERIFIED** |

### 2.2 Conclusions

- The project is **not empty** and must **not** be rebuilt (**VERIFIED**).
- The backend currently has one global `StateStore` and one global `ConnectionManager` (**VERIFIED**).
- No database driver, ORM, migration tool, auth library, Firebase, Supabase, Capacitor, or Android code exists in the project (**VERIFIED** — search returned matches only in the audit report itself).
- `backend/_init_.py` is empty; the package imports work because `backend/` is a namespace package or Python path resolves it locally (**VERIFIED** by compile check; runtime import behavior **NOT VERIFIED** in this review because the server was not running).

---

## 3. Verified Current Architecture

```mermaid
flowchart LR
    subgraph Browser["Browser (same origin, no auth)"]
        HOME["/ index.html"]
        PAT["/patient patient.html + patient.js"]
        CARE["/caretaker caretaker.html + caretaker.js"]
        SETUP["/setup setup.html + setup.js"]
        TRACK["tracker.js MediaPipe"]
        VOICE["Browser SpeechRecognition"]
        PAT --- TRACK
        PAT --- VOICE
    end

    subgraph FastAPI["FastAPI single process"]
        STATIC["Static files /static"]
        REST["REST: /api/health, /api/needs, /api/state, /api/order/reset, /api/requests/preview-llm"]
        WS["/ws WebSocket endpoint"]
        STORE["StateStore (in memory)"]
        CM["ConnectionManager (global broadcast)"]
        LLM["llm_service: Gemini / Ollama / template"]
    end

    DATA["data/needs.json (read at startup)"]
    EXT["Optional external LLM APIs"]

    Browser -->|HTTP| STATIC
    Browser -->|HTTP| REST
    Browser -->|WebSocket JSON| WS
    REST --> STORE
    WS --> STORE
    WS --> CM
    STORE --> DATA
    REST --> LLM
    WS --> LLM
    LLM --> EXT
```

**Verified backend behavior (`backend/main.py`, `backend/state_store.py`, `backend/llm_service.py`):**
- Pages served: `/`, `/patient`, `/caretaker`, `/setup`.
- REST: `GET /api/health`, `GET /api/needs`, `GET /api/state`, `POST /api/order/reset`, `POST /api/requests/preview-llm`.
- WebSocket: one endpoint `/ws`. First message is a full `sync`. Inbound message types: `join`, `request`, `ask`, `answer`, `reply`, `request:close`, `request:feedback`, `settings:update`, `order:reset`.
- Outbound message types: `sync`, `request:new`, `request:update`, `ask:new`, `answer:new`, `reply:new`, `order:reset`, `settings:update`, `presence`, `error`.
- `ConnectionManager.broadcast()` sends every payload to **all** connections. `join` sets a role string only; no identity check.
- `StateStore` holds last 50 requests, one global `active_ask`, usage counts, feedback bonus, and one global `settings` object.
- `llm_service` selects Gemini, Ollama, or template with a maximum 6-second budget, a keyword safety filter, and template fallback. The Gemini API key is read from server environment only (**VERIFIED good**).

---

## 4. Existing Functionality Inventory

| # | Capability | Status | Evidence |
|---|---|---|---|
| 1 | 5 Maslow-inspired levels | **VERIFIED** | `data/needs.json` levels: physiological, safety, belonging, esteem, self_actualization |
| 2 | 30 needs (6 per level) | **VERIFIED** | 30 entries in `data/needs.json` |
| 3 | English + Roman Urdu for levels, needs, messages, replies, quick asks | **VERIFIED** | `en` and `ur` fields in `data/needs.json` |
| 4 | Urgency labels (`urgent`, `high`, `normal`) | **VERIFIED** | Need objects in `data/needs.json` |
| 5 | Yes/No ask flow and "Something Else" | **VERIFIED** | `patient.js` renders yes/no tiles; `main.py` handles `ask`/`answer` |
| 6 | Six selection methods | **VERIFIED** | `patient.js` `METHOD_LIST`: pointer_dwell, voice, key_button, blink_scan, eye_gaze, face_switch |
| 7 | Pointer hover dwell selection | **VERIFIED (code)** | `patient.js` `makeTile` hover timer |
| 8 | Keyboard selection (1–8, Space/Enter, arrows, Esc) | **VERIFIED (code)** | `patient.js` keydown handler |
| 9 | Voice commands | **VERIFIED (code); device untested** | Browser `SpeechRecognition` in `patient.js` |
| 10 | Blink scan, eye gaze, face switch | **VERIFIED (code); camera untested** | `patient.js` + `tracker.js` via MediaPipe |
| 11 | Caregiver quick-ask chips and typed question | **VERIFIED** | `caretaker.js`, `caretaker.html` |
| 12 | Caregiver reply, close, feedback | **VERIFIED (code)** | `caretaker.js` sends `reply`/`request:close`; `main.py` handles them |
| 13 | Real-time patient ↔ caretaker flow | **VERIFIED previously; server offline at this check** | Prior audit WS test; `main.py` current code |
| 14 | Setup and calibration page | **VERIFIED (code)** | `setup.js`; auto threshold; reset |
| 15 | Adaptive need ordering and suggestions (advisory only) | **VERIFIED (code)** | `state_store.py` |
| 16 | LLM message generation with timeout and safety fallback | **VERIFIED (code); live providers untested** | `llm_service.py`; `.env` absent |
| 17 | Provider status without secrets | **VERIFIED** | `get_provider_status()` returns booleans and model names only |
| 18 | Caretaker beep + vibration hint | **VERIFIED (code); hardware untested** | `caretaker.js` `beep()` |
| 19 | Responsive Apple-inspired UI and 9 screenshots | **VERIFIED (artifacts present)** | `styles.css`, `screenshots/` |
| 20 | Automated tests, CI, DB, auth, admin, APK, push | **VERIFIED MISSING** | No such files or dependencies |

---

## 5. Identified Problems and Risks

| ID | Problem | Evidence | Risk if unchanged | Status |
|---|---|---|---|---|
| R1 | No authentication on REST endpoints | `main.py` routes have no dependency checks | Anyone with the URL can read state, reset order, call LLM preview | **VERIFIED** |
| R2 | No WebSocket authentication or room isolation | `ConnectionManager.broadcast()` sends to all; `join` role is self-declared | Any client can pose as patient/caretaker/setup, send requests, replies, settings changes | **VERIFIED** |
| R3 | No patient identity | No patient tables or profile fields | Cannot tell which patient a request belongs to | **VERIFIED** |
| R4 | Global caretaker broadcast | All connections stored in one list | Every caretaker sees every patient's messages | **VERIFIED** |
| R5 | In-memory state only | `StateStore` lists/dicts in RAM | Restart loses requests, settings, active ask, usage counts | **VERIFIED** |
| R6 | No user/role model | No users, admins, caregivers, sessions | No admin dashboard or caregiver accounts possible | **VERIFIED** |
| R7 | History capped at 50 and not durable | `MAX_HISTORY = 50` | No audit trail or communication record | **VERIFIED** |
| R8 | No input schema validation | Dicts read with `.get()` and ad-hoc checks | Malformed or oversized payloads possible | **VERIFIED** |
| R9 | No rate limiting | No middleware or limits | Abuse of LLM preview and WS events | **VERIFIED** |
| R10 | No CORS policy | Default FastAPI behavior; same-origin today | Will need explicit allowlist when admin is hosted separately | **VERIFIED** |
| R11 | No session/device revocation | No tokens exist | Cannot remove a lost device or fired caregiver | **VERIFIED** |
| R12 | No persistent audit log | Only console prints | Admin actions untraceable | **VERIFIED** |
| R13 | No Android/APK or push path | No project, no FCM | Caregivers miss alerts when page is closed | **VERIFIED** |
| R14 | No automated tests | No test files | Regressions unnoticed during phases | **VERIFIED** |
| R15 | Secrets management only via `.env` | `.env.example` only; `.env` absent | Needs documented deployment secrets policy; no secret manager | **VERIFIED** |
| R16 | Local-only HTTP run | No TLS or deployment config | Production needs HTTPS/WSS | **VERIFIED** |

---

## 6. Recommended Complete System Architecture

**PROPOSED** target architecture:

- **Supabase** = PostgreSQL database, Auth (admin + caregiver accounts), optional Realtime broadcast as shared pub/sub, optional Storage later. Service-role/secret keys stay on the FastAPI server only. The publishable (anon) key may be used in browsers only for Supabase Auth sign-in, with RLS active on all tables.
- **FastAPI** = the single business API and authorization boundary. It verifies Supabase access tokens, enforces role and patient-assignment checks, persists requests/replies, runs the LLM service, manages WebSocket rooms, sends FCM push, and writes audit logs.
- **Vercel** = static hosting for the existing patient pages, admin dashboard, and caregiver web UI.
- **Always-on FastAPI host** = REST + WebSocket server (Section 21).
- **Firebase Cloud Messaging** = push delivery to caregiver Android devices.
- **Caregiver Android APK** = Capacitor wrapper over a caregiver web UI + native FCM plugin + secure session storage.
- **Patient Web App** = existing UI and interaction code preserved; a small pairing/session bootstrap is added.

### 6.1 Roles and separation

| Actor | Authenticates via | Primary channel | Notes |
|---|---|---|---|
| Admin | Supabase Auth email + password | Admin web dashboard | Full management of patients, caregivers, assignments, devices, audit |
| Caregiver | Supabase Auth email + password | Android APK (and optional existing caretaker web page) | Sees only assigned patients |
| Patient device | One-time pairing code/QR → opaque device session | Existing patient web page | No typed password for the patient |
| System/Backend | Server-only credentials | Internal | All DB writes after authorization checks |

### 6.2 Architectural principles

1. **Server-side authorization is mandatory.** Hiding buttons in the frontend is not security.
2. **Persist first, then broadcast.** A request/reply is saved to Postgres before any WebSocket or push event.
3. **Deny by default.** Any patient ID not actively assigned to the caller returns `403`/`404`.
4. **Minimal push payloads.** Push carries IDs and urgency, not full sensitive messages.
5. **Keep working patient code.** Need IDs, levels, interaction methods, and UI stay unchanged.
6. **Stateless API processes.** All shared state lives in Postgres and shared pub/sub so multiple backend instances can run.

---

## 7. Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        AD["Admin Dashboard (web on Vercel)"]
        PW["Patient Web App (Vercel, existing UI + pairing)"]
        CA["Caregiver Android APK (Capacitor + FCM)"]
        CW["Caregiver Web Page (existing, optional)"]
    end

    subgraph Backend["FastAPI Server (always-on host)"]
        AUTH["JWT verification + RBAC + assignment checks"]
        PAPI["Patient Profile API"]
        CAPI["Assignment / Device / Pairing API"]
        RAPI["Request + Communication API"]
        WSM["WebSocket Room Manager"]
        LLM["Existing llm_service"]
        PUSH["FCM Sender"]
        AUD["Audit Logger"]
    end

    SB["Supabase Auth"]
    PG[("Supabase PostgreSQL + RLS")]
    RT["Shared Pub/Sub (Postgres LISTEN/NOTIFY or Supabase Realtime Broadcast)"]
    ST["Supabase Storage (optional, later)"]
    FCM["Firebase Cloud Messaging"]
    VERCEL["Vercel CDN (static frontends)"]

    AD -->|"Supabase Auth login"| SB
    CA -->|"Supabase Auth login"| SB
    AD -->|"HTTPS REST + Bearer JWT"| AUTH
    CA -->|"HTTPS REST + Bearer JWT"| AUTH
    CW -->|"HTTPS + JWT"| AUTH
    PW -->|"Pairing code / device session"| AUTH
    VERCEL --> AD
    VERCEL --> PW
    VERCEL --> CW

    AUTH --> PAPI
    AUTH --> CAPI
    AUTH --> RAPI
    RAPI --> LLM
    RAPI --> PG
    PAPI --> PG
    CAPI --> PG
    RAPI --> AUD
    PAPI --> AUD
    CAPI --> AUD
    RAPI --> WSM
    RAPI --> PUSH
    WSM --> RT
    RT --> WSM
    PUSH --> FCM
    FCM --> CA
    PG --> ST
```

---

## 8. Database ER Diagram

```mermaid
erDiagram
    PROFILES ||--o| CAREGIVERS : "is a"
    PROFILES ||--o{ PATIENTS : "creates"
    PROFILES ||--o{ PATIENT_CAREGIVERS : "assigned as"
    PATIENTS ||--o{ PATIENT_CAREGIVERS : "has"
    PATIENTS ||--o{ PATIENT_DEVICES : "paired"
    PATIENTS ||--o{ PATIENT_PAIRING_CODES : "issued"
    PATIENTS ||--o{ DEVICE_SESSIONS : "sessions"
    PATIENTS ||--o{ PATIENT_REQUESTS : "creates"
    PATIENTS ||--o{ REQUEST_ASK_EVENTS : "subject"
    PATIENTS ||--o{ COMMUNICATION_HISTORY : "has"
    PATIENTS ||--o{ NOTIFICATIONS : "generates"
    PATIENT_REQUESTS ||--o{ REQUEST_REPLIES : "receives"
    PATIENT_REQUESTS ||--o{ REQUEST_ASK_EVENTS : "may have"
    PATIENT_REQUESTS ||--o{ NOTIFICATIONS : "triggers"
    PATIENTS ||--o{ REQUEST_REPLIES : "context"
    CAREGIVERS ||--o{ PATIENT_CAREGIVERS : "assigned"
    PROFILES ||--o{ CAREGIVER_DEVICE_TOKENS : "owns"
    PROFILES ||--o{ REQUEST_REPLIES : "authors"
    PROFILES ||--o{ DEVICE_SESSIONS : "sessions"
    PROFILES ||--o{ NOTIFICATIONS : "receives"
    PROFILES ||--o{ AUDIT_LOGS : "performs"
    PROFILES ||--o{ APP_SETTINGS : "updates"

    PROFILES {
      uuid id PK
      text email UK
      text display_name
      user_role role
      bool is_active
      timestamptz created_at
      timestamptz updated_at
    }
    CAREGIVERS {
      uuid id PK
      uuid profile_id FK
      text phone
      bool can_create_patients
      bool is_active
      timestamptz created_at
    }
    PATIENTS {
      uuid id PK
      text patient_code UK
      text display_name
      text preferred_language
      text selection_method
      patient_status status
      uuid created_by FK
      timestamptz created_at
      timestamptz updated_at
    }
    PATIENT_CAREGIVERS {
      uuid id PK
      uuid patient_id FK
      uuid caregiver_id FK
      text relationship_label
      bool can_receive_requests
      bool can_reply
      bool can_ask
      bool can_manage_devices
      bool is_active
      uuid assigned_by FK
      timestamptz assigned_at
      timestamptz removed_at
    }
    PATIENT_DEVICES {
      uuid id PK
      uuid patient_id FK
      text device_label
      text device_token_hash
      text status
      timestamptz last_seen_at
      timestamptz revoked_at
      timestamptz created_at
    }
    PATIENT_PAIRING_CODES {
      uuid id PK
      uuid patient_id FK
      text code_hash UK
      timestamptz expires_at
      timestamptz used_at
      uuid created_by FK
      timestamptz created_at
    }
    DEVICE_SESSIONS {
      uuid id PK
      uuid patient_device_id FK
      uuid profile_id FK
      text refresh_token_hash
      text user_agent
      timestamptz created_at
      timestamptz expires_at
      timestamptz last_seen_at
      timestamptz revoked_at
    }
    PATIENT_REQUESTS {
      uuid id PK
      uuid patient_id FK
      text need_id
      text level
      text message_text
      text language
      text selection_method
      text source
      text urgency
      request_stage stage
      uuid created_by_device_id FK
      timestamptz created_at
      timestamptz updated_at
      timestamptz closed_at
    }
    REQUEST_REPLIES {
      uuid id PK
      uuid request_id FK
      uuid patient_id FK
      uuid caregiver_id FK
      text reply_text
      timestamptz created_at
    }
    REQUEST_ASK_EVENTS {
      uuid id PK
      uuid request_id FK
      uuid patient_id FK
      uuid asked_by FK
      text question
      text language
      text answer
      timestamptz created_at
      timestamptz answered_at
    }
    COMMUNICATION_HISTORY {
      bigint id PK
      uuid patient_id FK
      uuid request_id FK
      text actor_type
      uuid actor_id FK
      text event_type
      jsonb payload
      timestamptz created_at
    }
    NOTIFICATIONS {
      uuid id PK
      uuid recipient_profile_id FK
      uuid patient_id FK
      uuid request_id FK
      text title
      text body
      jsonb data
      text status
      text dedupe_key UK
      timestamptz created_at
      timestamptz sent_at
      timestamptz opened_at
    }
    CAREGIVER_DEVICE_TOKENS {
      uuid id PK
      uuid profile_id FK
      text platform
      text fcm_token
      bool is_active
      timestamptz last_seen_at
      timestamptz created_at
    }
    AUDIT_LOGS {
      bigint id PK
      uuid actor_profile_id FK
      text actor_role
      text action
      text entity_type
      uuid entity_id
      jsonb metadata
      timestamptz created_at
    }
    APP_SETTINGS {
      text key PK
      jsonb value
      uuid updated_by FK
      timestamptz updated_at
    }
```

---

## 9. Database Schema

**PROPOSED** normalized schema for Supabase PostgreSQL. All tables live in `public`, have RLS enabled, and are only written by the FastAPI server after an authorization check. Enums: `user_role = ('admin','caregiver')`, `patient_status = ('pending_assignment','active','suspended','archived')`, `request_stage = ('created','delivered','answered','closed','cancelled')`, `notification_status = ('pending','sent','delivered','failed','opened')`, `device_status = ('active','revoked')`.

### 9.1 Tables

| # | Table | Purpose | Primary key | Foreign keys | Important columns | Access summary |
|---|---|---|---|---|---|---|
| 1 | `profiles` | One row per admin/caregiver account; mirrors `auth.users` | `id uuid` (same as `auth.users.id`) | `id → auth.users.id` | email, display_name, role, is_active, created_at, updated_at | Self read; admin read/update all; created by trigger or server; never stores passwords |
| 2 | `caregivers` | Caregiver-specific data and policy flags | `id uuid` | `profile_id → profiles.id` unique | phone (optional), can_create_patients, is_active | Admin all; caregiver own row |
| 3 | `patients` | Patient profile and communication preferences | `id uuid` | `created_by → profiles.id` | `patient_code` (unique, human-readable), display_name, preferred_language (`en`/`ur`), selection_method, status, optional non-clinical notes, created_at, updated_at | Admin all; caregiver only when actively assigned; patient device via server only |
| 4 | `patient_caregivers` | Many-to-many assignment with permissions | `id uuid` | `patient_id`, `caregiver_id`, `assigned_by → profiles.id` | relationship_label, can_receive_requests, can_reply, can_ask, can_manage_devices, is_active, assigned_at, removed_at | Admin all; caregiver reads own assignments; write via server |
| 5 | `patient_devices` | Registered patient devices | `id uuid` | `patient_id → patients.id` | device_label, device_token_hash, status, last_seen_at, revoked_at, created_at | Admin + assigned caregiver see metadata; token hash never sent to clients |
| 6 | `patient_pairing_codes` | Short-lived one-time pairing codes/tokens | `id uuid` | `patient_id`, `created_by → profiles.id` | `code_hash`, expires_at, used_at, created_at | Server only; admins/assigned caregivers create via API; never selected by clients |
| 7 | `device_sessions` | Refresh/session records for patients and staff devices | `id uuid` | `patient_device_id`, `profile_id` | refresh_token_hash, user_agent, ip_hash, created_at, expires_at, last_seen_at, revoked_at | Own sessions / admin; server writes |
| 8 | `patient_requests` | One row per patient need request or "Something Else" call | `id uuid` | `patient_id`, `created_by_device_id` | need_id, level, need names, message_text, language, selection_method, source, urgency, stage, timestamps | Admin read; caregiver read if assigned; patient device reads/writes own via server |
| 9 | `request_replies` | Caregiver replies to a request | `id uuid` | `request_id`, `patient_id`, `caregiver_id → caregivers.id` (or profiles.id) | reply_text, created_at | Admin read; assigned caregiver read own/assigned; write via server |
| 10 | `request_ask_events` | Yes/No questions asked to the patient and answers | `id uuid` | `request_id` (nullable), `patient_id`, `asked_by` | question, language, answer (`yes`/`no`/null), created_at, answered_at | Admin read; assigned caregiver read/create via server; patient device answers own |
| 11 | `communication_history` | Append-only event ledger for every patient communication event | `bigint generated always as identity` | `patient_id`, `request_id` (nullable), `actor_id` (nullable) | actor_type, event_type, payload jsonb, created_at | Admin read; assigned caregiver read; server insert only; no update/delete |
| 12 | `notifications` | Notification queue and delivery history | `id uuid` | `recipient_profile_id`, `patient_id`, `request_id` | title, body, data jsonb, status, `dedupe_key` unique, created_at, sent_at, opened_at | Recipient read own via API; admin read; server writes |
| 13 | `caregiver_device_tokens` | FCM tokens per caregiver device | `id uuid` | `profile_id → profiles.id` | platform (`android`), fcm_token, is_active, last_seen_at, created_at | Caregiver manages own via API; admin sees count/status only; server-only reads for sending |
| 14 | `audit_logs` | Immutable record of sensitive/admin actions | `bigint generated always as identity` | `actor_profile_id` | actor_role, action, entity_type, entity_id, metadata jsonb, created_at | Admin read; server insert only; no update/delete |
| 15 | `app_settings` | Authorized non-secret system settings (e.g., default language, request history retention, quick-ask overrides) | `key text` | `updated_by → profiles.id` | value jsonb, updated_at | Admin read/write; public-safe subset readable by server for clients |

### 9.2 Justified additions to the original 10-table list

- `patient_pairing_codes` — needed for secure, expiring device pairing (Section 16).
- `caregiver_device_tokens` — needed for FCM token registration/refresh (Section 17).
- `request_replies` and `request_ask_events` — separate reply/question-answer records instead of JSON blobs, so communication history is queryable and auditable.
- `app_settings` — bounded admin-managed settings without touching code or secrets.
- Optional split later: `patient_preferences` if preference count grows. Not needed now.

### 9.3 Key constraints and indexes

- `patients.patient_code` unique; format proposed as `SP-` + 6 characters (e.g., `SP-4K7Q2M`), generated server-side.
- Unique partial index on `patient_caregivers (patient_id, caregiver_id) WHERE is_active`.
- Unique index on `caregiver_device_tokens (fcm_token)` (or `(profile_id, fcm_token)`).
- Unique `notifications.dedupe_key` (e.g., `request:{request_id}:caregiver:{profile_id}`).
- Indexes: `patient_requests (patient_id, created_at DESC)`, `patient_caregivers (caregiver_id) WHERE is_active`, `communication_history (patient_id, created_at DESC)`, `communication_history (request_id)`, `notifications (recipient_profile_id, created_at DESC)`, `request_ask_events (patient_id, created_at DESC)`.
- All timestamps `timestamptz` with UTC. All IDs `uuid` except ledger `bigint`.
- No medical diagnosis, treatment, or medication fields. Patient notes are free-text communication notes only.

### 9.4 Mandatory vs optional patient profile fields

| Field | Required | Default / Rule |
|---|---|---|
| `id` (UUID) | Mandatory (system) | Generated by database |
| `patient_code` (unique Patient ID) | Mandatory (system) | Generated server-side; visible to caregivers/admin; used in pairing and support |
| `display_name` | Mandatory | Entered by admin or caregiver |
| `preferred_language` | Mandatory | `en` or `ur`; default `en` |
| `selection_method` | Optional | Default `pointer_dwell` on web; area of existing settings |
| `status` | Mandatory (system) | Default `pending_assignment` |
| `created_by` | Mandatory (system) | Authenticated admin or caregiver profile ID |
| `created_at`, `updated_at` | Mandatory (system) | Automatic |
| `age_range` (optional, e.g., `adult`, `older_adult`) | Optional | Avoid exact date of birth unless needed |
| Communication notes | Optional | Non-clinical; length limit (e.g., 500 chars); visible to assigned caregivers/admin |
| Assigned caregiver(s) | Mandatory before activation | Caregiver-created patient: auto-assigned to creator. Admin-created: assigned by admin. |
| Connected patient device | Optional until pairing | A patient can exist before a device is paired |
| Patient session info | System-managed | Derived from `device_sessions` |
| Request/communication history | System-managed | Derived from related tables |

### 9.5 Migrations

- **PROPOSED:** keep SQL migrations in a versioned `supabase/migrations/` folder using the Supabase CLI migration format.
- No migration files are created in this review.

---

## 10. Authentication and Permission Model

### 10.1 Authentication

- **Admin and caregiver accounts:** Supabase Auth email + password (**PROPOSED**). Account creation is done by Admin only (via backend/server; no public sign-up). MFA can be added later for admin.
- **Token verification:** FastAPI verifies the Supabase access token (JWT) on every REST request and on WebSocket authentication. It then loads `profiles` and checks `is_active` and `role`. Token expiry and refresh session behavior follow Supabase Auth settings; the exact signing method (asymmetric JWKS vs legacy secret) must be checked in the Supabase dashboard later **(NOT VERIFIED)**.
- **Account disablement:** set `profiles.is_active = false`, revoke `device_sessions`, disable the auth user via Admin API, and disconnect active WebSockets.
- **Patient devices:** no Supabase Auth account. They use a pairing flow (Section 16) that returns an opaque device credential and a short-lived session token. FastAPI issues and verifies these tokens itself.
- **WebSocket auth (PROPOSED):** client first calls `POST /api/ws/ticket` (authenticated for staff, device-session-authenticated for patients) and receives a single-use, 60-second ticket. It connects to `/ws?ticket=...`. The server validates the ticket before accepting any events. Unauthenticated connections are rejected. This avoids putting long-lived JWTs in query strings.

### 10.2 Role-based access control (RBAC) matrix

| Action | Admin | Caregiver | Patient device |
|---|---|---|---|
| Create patient profile | Yes | Yes, if `can_create_patients` (default true) | No |
| View patient profile | All | Assigned only | Own only |
| Edit patient profile | All | Assigned only (limited fields) | Preferences for own session only (language/method) |
| Archive patient | Yes | No (optional: own-created, pending only) | No |
| Create caregiver account | Yes | No | No |
| Disable/deactivate caregiver | Yes | No | No |
| Assign / remove caregiver | Yes | Auto-link self on create; cannot assign others | No |
| Generate pairing code / QR | Yes | Assigned patient only | No |
| Revoke patient device | Yes | Assigned patient only, if `can_manage_devices` | No |
| Read requests / history | All | Assigned patient only | Own requests |
| Reply / ask yes-no | Optional read-only; no reply by default | Assigned patient only | Answer own active ask only |
| Register FCM token | Own only | Own only | N/A |
| View audit logs | Yes | No | No |
| Manage app settings | Yes | No | No |
| Read `needs.json` catalog | Yes | Yes | Yes (public static catalog) |

**Notes:**
- Caregivers reply only for assigned patients; admin read-only history by default unless owner approves admin reply.
- A caregiver never gets access to all patients. Every caregiver endpoint validates an active `patient_caregivers` link for `(patient_id, auth.uid())`.
- Patient-level checks happen in FastAPI on every REST call and every WebSocket event.

### 10.3 Permission enforcement rules

1. Resolve caller identity from the verified token. Never trust `role`, `patientId`, or `caregiverId` sent in the body for authorization.
2. For any caregiver route with `{patientId}`, run one check: active link exists AND permission flag for the action is true. Otherwise return `404` (not `403`) where ownership should not be revealed.
3. Apply the same check inside WebSocket message handling before routing to a room or writing to the database.
4. On assignment removal or caregiver disablement: revoke sessions, mark FCM tokens inactive, and evict that caregiver's WebSocket connections from the patient room immediately.
5. Audit every profile, assignment, pairing, device revocation, and setting change.

---

## 11. RLS Policy Design

**PROPOSED.** RLS is enabled on every table. Two layers are expected:

- **Layer 1 (primary):** FastAPI enforces authorization. It connects using server-only credentials.
- **Layer 2 (defense in depth):** RLS protects any direct Supabase client access (including Auth SDK sessions and Realtime channels). No browser should query tables directly with the publishable key.

**Important caveat (VERIFIED concept):** If FastAPI connects with the Supabase `service_role` key or the database owner, RLS is bypassed. Keep that key server-side only. Do not expose it in Vercel public environment variables, frontend code, or the APK. If direct per-user DB access is desired later, use the user's JWT with PostgREST or set request claims per transaction.

### 11.1 Helper functions (security definer, fixed search_path)

| Function | Returns | Use |
|---|---|---|
| `public.is_admin()` | boolean | True if `auth.uid()` is an active profile with role `admin` |
| `public.is_assigned_caregiver(p_patient uuid)` | boolean | True if active `patient_caregivers` row exists for `(p_patient, auth.uid())` |
| `public.has_caregiver_permission(p_patient uuid, p_perm text)` | boolean | True if assigned and the named permission flag is true |

### 11.2 Policy table

| Table | SELECT | INSERT | UPDATE | DELETE |
|---|---|---|---|---|
| `profiles` | Own `id = auth.uid()` OR `is_admin()` | None for clients (server/trigger only) | `is_admin()` OR own limited fields | None |
| `caregivers` | Own OR `is_admin()` | Server only | Own limited fields OR `is_admin()` | None |
| `patients` | `is_admin()` OR `is_assigned_caregiver(id)` | Server only (after FastAPI check) | `is_admin()` OR (`is_assigned_caregiver(id)` and limited columns) | None (use status `archived`) |
| `patient_caregivers` | `is_admin()` OR `caregiver_id = auth.uid()` | Server only | Server only | None (soft remove `is_active=false`) |
| `patient_devices` | `is_admin()` OR `is_assigned_caregiver(patient_id)` | Server only | Server only | None |
| `patient_pairing_codes` | None for clients (server only) | Server only | Server only | Server only (cleanup) |
| `device_sessions` | Own `profile_id = auth.uid()` OR `is_admin()`; patient devices never direct | Server only | Server only | None (revoke via `revoked_at`) |
| `patient_requests` | `is_admin()` OR `is_assigned_caregiver(patient_id)` | Server only | Server only | None |
| `request_replies` | `is_admin()` OR `is_assigned_caregiver(patient_id)` | Server only | Server only | None |
| `request_ask_events` | `is_admin()` OR `is_assigned_caregiver(patient_id)` | Server only | Server only | None |
| `communication_history` | `is_admin()` OR `is_assigned_caregiver(patient_id)` | Server only | None | None |
| `notifications` | `recipient_profile_id = auth.uid()` OR `is_admin()` | Server only | Server only | None |
| `caregiver_device_tokens` | Own `profile_id = auth.uid()` OR `is_admin()` | Server only (API) | Server only (API) | Server only (API) |
| `audit_logs` | `is_admin()` | Server only | None | None |
| `app_settings` | `is_admin()`; non-secret keys may be exposed via API only | Server only (admin API) | Server only (admin API) | Server only (admin API) |

### 11.3 Additional database hardening

- Revoke all privileges on tables from `anon` and `authenticated`; grant only what policies require. No direct writes from clients.
- Mark `communication_history` and `audit_logs` as append-only (no UPDATE/DELETE grants).
- Enforce `CHECK` constraints for enum-like text columns, message length (`<= 500`), question length (`<= 220`), reply length (`<= 220`).
- Enable SSL, daily automated backups (check Supabase plan), and periodic restore tests **(NOT VERIFIED)**.
- Optional future: private Storage bucket for attachments. Not part of the first implementation.

---

## 12. Patient Profile Lifecycle

**PROPOSED** lifecycle:

```mermaid
stateDiagram-v2
    [*] --> pending_assignment: Admin creates patient (no caregiver) OR caregiver creates (auto-assigned)
    pending_assignment --> active: Active caregiver assigned AND device paired (or pairing not required for web use)
    active --> suspended: Admin suspends (e.g., device lost, access review)
    suspended --> active: Admin reactivates
    active --> archived: Admin archives
    suspended --> archived: Admin archives
    pending_assignment --> archived: Admin archives
    archived --> [*]
```

### 12.1 Creation by Admin

1. Admin logs in to dashboard.
2. Admin opens "New Patient".
3. Admin enters mandatory fields: display name, preferred language. Optional: notes, selection method, initial caregiver selection.
4. Server generates `id` and unique `patient_code`, stores `created_by = admin id`, sets status `pending_assignment` if no caregiver link, else `active`.
5. Server writes audit log `patient.create`.
6. Response shows patient code and next step: generate pairing code or QR.

### 12.2 Creation by Caregiver

1. Caregiver logs in on the Android app (or web caregiver page).
2. Caregiver opens "New Patient".
3. Caregiver enters mandatory fields only.
4. Server checks `caregivers.can_create_patients = true`.
5. In one transaction: create `patients` row with `created_by = caregiver profile id`; create `patient_caregivers` row with `caregiver_id = creator`, all standard permissions, `assigned_by = creator`; write `audit_logs` entry `patient.create` with `metadata.source = caregiver`.
6. Patient gets status `pending_assignment` until a device is paired; the creator is already the assigned caregiver.
7. The new patient appears immediately in the creator's assigned list and in the Admin dashboard.
8. Admin can later add another caregiver, change permissions, reassign, suspend, or archive. The caregiver cannot remove other caregivers or access unassigned patients.

### 12.3 Editing and modification timestamps

- Every update sets `updated_at` and writes an audit log with changed field names (not sensitive values).
- `created_by`, `patient_code`, and creation timestamp are immutable.
- Caregiver-editable fields (limited): display_name, preferred_language, selection_method, non-clinical notes, own preferences.

### 12.4 Archive vs delete

- Default is **archive** (`status = 'archived'`): hidden from active lists; devices revoked; sessions revoked; history retained for audit.
- Hard delete is not exposed in the first implementation. Future purge can be an admin-only, audited, approved operation **(REQUIRES APPROVAL)**.

---

## 13. Patient-Caregiver Assignment Workflow

```mermaid
sequenceDiagram
    participant C as Caregiver App
    participant B as FastAPI
    participant DB as PostgreSQL
    participant A as Admin Dashboard

    C->>B: POST /api/caregiver/patients (JWT)
    B->>B: Verify JWT, role=caregiver, can_create_patients
    B->>DB: INSERT patients + INSERT patient_caregivers (self assignment)
    B->>DB: INSERT audit_logs
    B-->>C: 201 patient + assignment
    A->>B: GET /api/admin/patients
    B-->>A: Includes new patient + creator
    A->>B: POST /api/admin/patients/{id}/caregivers {caregiverId, permissions}
    B->>DB: INSERT patient_caregivers (or reactivate) + audit log
    B-->>A: 201 assignment
    A->>B: DELETE /api/admin/patients/{id}/caregivers/{caregiverId}
    B->>DB: UPDATE is_active=false, removed_at, revoke sessions/tokens
    B->>B: Evict caregiver WS connections from patient room
    B->>DB: INSERT audit_logs
```

### 13.1 Rules

- One active link per `(patient_id, caregiver_id)`; removal is soft (`is_active = false`, `removed_at`).
- Multiple active caregivers per patient are allowed. All active caregivers with `can_receive_requests` receive the request; first reply is shown to the patient; replies are stored per caregiver.
- Permission flags per link: `can_receive_requests`, `can_reply`, `can_ask`, `can_manage_devices`. Default all true for creator and admin-created assignments.
- Only Admin can assign an additional caregiver or change another caregiver's access.
- A caregiver-created patient is always visible to the creating caregiver until an Admin removes that link.
- A patient with no active caregiver: requests are still stored, but no caregiver is notified. Admin dashboard shows such patients as needing assignment.
- Every assignment change is audited (`assignment.create`, `assignment.update`, `assignment.remove`).

---

## 14. API Architecture

**PROPOSED** routes. Existing routes are marked **[EXISTING]** and preserved. Authorization header: `Authorization: Bearer <supabase_access_token>` for staff; patient device uses `X-Patient-Session` (or Bearer patient session token). All responses are JSON. All errors use `{ "detail": "..." }`.

### 14.1 Existing routes: keep, extend, or scope

| Existing route | Decision | Change |
|---|---|---|
| `GET /`, `/patient`, `/caretaker`, `/setup` | Keep | Serve existing pages; `/patient` adds pairing bootstrap; `/caretaker` remains as optional web caregiver UI using login |
| `GET /api/health` | Keep | Public minimal health only (no presence/provider internals unless safe) |
| `GET /api/needs` | Keep | Public read; unchanged catalog |
| `GET /api/state` | Replace/scope | Do not expose global state. Add patient-scoped `GET /api/patient/state` and caregiver-scoped `GET /api/caregiver/patients/{patientId}/state`; keep `/api/state` only for compatibility if authenticated and scoped, else return 401/410 |
| `POST /api/order/reset` | Scope | Move to admin-only or assigned-caregiver action for one patient; existing global reset must not be public |
| `POST /api/requests/preview-llm` | Keep but protect | Require auth, validate input, rate limit; still server-side key only |

### 14.2 Auth and session routes

| Method | Route | Caller | Request | Response |
|---|---|---|---|---|
| POST | `/api/auth/login` | Admin/caregiver (or use Supabase Auth SDK directly) | `{ "email": "...", "password": "..." }` | `{ "accessToken", "refreshToken", "expiresIn", "profile": { id, email, displayName, role } }` — recommended to let clients use Supabase Auth SDK, in which case this route is optional |
| POST | `/api/auth/logout` | Staff | `{ "refreshToken" }` | `{ "ok": true }` — revokes Supabase session |
| GET | `/api/auth/me` | Staff | — | `{ "id", "email", "displayName", "role", "isActive" }` |
| POST | `/api/ws/ticket` | Staff or patient device | — | `{ "ticket", "expiresIn": 60 }` |

### 14.3 Admin routes (role = admin)

| Method | Route | Request body / params | Response |
|---|---|---|---|
| GET | `/api/admin/caregivers` | `?status=active` | `[{ id, displayName, email, phone, isActive, patientCount, createdAt }]` |
| POST | `/api/admin/caregivers` | `{ "email", "displayName", "phone?", "temporaryPassword" }` | `201 { caregiver }` — creates Supabase Auth user + profile + caregiver row |
| PATCH | `/api/admin/caregivers/{caregiverId}` | `{ "displayName?", "phone?", "canCreatePatients?" }` | `{ caregiver }` |
| POST | `/api/admin/caregivers/{caregiverId}/disable` | `{ "reason?" }` | `{ ok: true }` — deactivates profile, revokes sessions |
| POST | `/api/admin/caregivers/{caregiverId}/enable` | — | `{ ok: true }` |
| GET | `/api/admin/patients` | `?status=&q=` | `[{ id, patientCode, displayName, preferredLanguage, status, caregivers: [...], lastActivityAt }]` |
| POST | `/api/admin/patients` | `{ "displayName", "preferredLanguage": "en"|"ur", "selectionMethod?", "caregiverIds?": [], "notes?" }` | `201 { patient }` |
| GET | `/api/admin/patients/{patientId}` | — | `{ patient, caregivers, devices, latestRequests }` |
| PATCH | `/api/admin/patients/{patientId}` | Any allowed profile fields | `{ patient }` |
| POST | `/api/admin/patients/{patientId}/archive` | `{ "reason?" }` | `{ ok: true }` — revokes devices/sessions |
| GET | `/api/admin/patients/{patientId}/caregivers` | — | `[{ caregiverId, displayName, permissions, active, assignedAt }]` |
| POST | `/api/admin/patients/{patientId}/caregivers` | `{ "caregiverId", "permissions?": {...}, "relationshipLabel?" }` | `201 { assignment }` |
| PATCH | `/api/admin/patients/{patientId}/caregivers/{caregiverId}` | `{ "permissions": {...} }` | `{ assignment }` |
| DELETE | `/api/admin/patients/{patientId}/caregivers/{caregiverId}` | — | `{ ok: true }` (soft remove) |
| POST | `/api/admin/patients/{patientId}/pairing-codes` | `{ "ttlMinutes?": 15 }` | `{ "code": "7K2Q9M", "expiresAt", "pairUrl", "qrPayload" }` |
| GET | `/api/admin/patients/{patientId}/devices` | — | `[{ id, deviceLabel, status, lastSeenAt, createdAt }]` |
| DELETE | `/api/admin/devices/{deviceId}` | — | `{ ok: true }` — revoke device + sessions |
| GET | `/api/admin/patients/{patientId}/requests` | `?stage=&limit=&before=` | `[{ request }]` |
| GET | `/api/admin/patients/{patientId}/history` | `?limit=&before=` | `[{ event }]` |
| GET | `/api/admin/audit-logs` | `?actorId=&action=&from=&to=&limit=` | `[{ auditLog }]` |
| GET | `/api/admin/settings` | — | `{ settings }` (non-secret) |
| PATCH | `/api/admin/settings` | `{ "key": "value" }` | `{ settings }` |
| GET | `/api/admin/overview` | — | `{ patientCount, caregiverCount, activeDevices, openRequests, recentAudit }` |

### 14.4 Caregiver routes (role = caregiver)

All `{patientId}` routes enforce an active assignment link first.

| Method | Route | Request body / params | Response |
|---|---|---|---|
| GET | `/api/caregiver/patients` | — | `[{ id, patientCode, displayName, preferredLanguage, status, permissions, lastActivityAt, openRequestCount }]` |
| POST | `/api/caregiver/patients` | `{ "displayName", "preferredLanguage", "selectionMethod?", "notes?" }` | `201 { patient, assignment }` |
| GET | `/api/caregiver/patients/{patientId}` | — | `{ patient, permissions, devices, latestRequests }` |
| PATCH | `/api/caregiver/patients/{patientId}` | Allowed profile fields only | `{ patient }` |
| GET | `/api/caregiver/patients/{patientId}/state` | — | `{ requests, activeAsk, usageCounts, orderedNeedIds, suggestions, settings }` |
| GET | `/api/caregiver/patients/{patientId}/requests` | `?stage=&limit=&before=` | `[{ request }]` |
| POST | `/api/caregiver/patients/{patientId}/requests/{requestId}/replies` | `{ "replyText", "closeRequest?": false }` | `{ reply, request }` |
| POST | `/api/caregiver/patients/{patientId}/ask` | `{ "question", "language", "requestId?" }` | `{ askEvent }` |
| GET | `/api/caregiver/patients/{patientId}/history` | `?limit=&before=` | `[{ event }]` |
| POST | `/api/caregiver/patients/{patientId}/pairing-codes` | `{ "ttlMinutes?": 15 }` | `{ code, expiresAt, pairUrl, qrPayload }` |
| GET | `/api/caregiver/patients/{patientId}/devices` | — | `[{ id, deviceLabel, status, lastSeenAt }]` |
| DELETE | `/api/caregiver/devices/{deviceId}` | — | `{ ok: true }` (checked against assigned patient and permission) |
| POST | `/api/caregiver/device-tokens` | `{ "token", "platform": "android" }` | `{ ok: true, tokenId }` |
| DELETE | `/api/caregiver/device-tokens/{tokenId}` | — | `{ ok: true }` |
| GET | `/api/caregiver/notifications` | `?limit=&before=` | `[{ notification }]` |

### 14.5 Patient session routes (patient device)

| Method | Route | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/api/patient/pair` | One-time pairing code or token | `{ "code": "7K2Q9M", "deviceLabel?": "Ward Tablet" }` or `{ "pairToken" }` | `{ patientToken, expiresAt, patient: { id, patientCode, displayName, preferredLanguage }, settings, activeAsk }` |
| POST | `/api/patient/session/refresh` | Patient token | — | `{ patientToken, expiresAt }` |
| GET | `/api/patient/me` | Patient token | — | `{ patient, deviceId, settings }` |
| GET | `/api/patient/state` | Patient token | — | Patient-scoped sync payload (same shape as current `_sync_payload`, without other patients) |
| PATCH | `/api/patient/preferences` | Patient token | `{ "language?", "selectionMethod?", "faceThreshold?", ... }` | `{ settings }` (validated; writes to own profile) |
| POST | `/api/patient/requests` | Patient token | `{ "needId?", "level", "isSomethingElse?", "language", "selectionMethod" }` | `201 { request }` |
| POST | `/api/patient/ask-answers` | Patient token | `{ "askId", "requestId?", "value": "yes"\|"no" }` | `{ request? }` |

### 14.6 Shared validation rules

- Use Pydantic request models for every route (dependency already in `requirements.txt`, not used today).
- Enforce length caps: question ≤ 220, reply ≤ 220, notes ≤ 500, display name ≤ 100.
- Reject unknown need IDs unless `isSomethingElse` is true.
- Rate limits: pairing attempts (e.g., 5/min per IP), login (Supabase Auth limits), `preview-llm` (per user), WS messages (e.g., 30/min per connection).
- CORS allowlist only the exact frontend origins.

---

## 15. WebSocket / Realtime Architecture

### 15.1 Option comparison

| Option | How it works | Pros | Cons | Verdict |
|---|---|---|---|---|
| A. Existing FastAPI WebSockets | Keep `/ws`, add auth + rooms + DB | Reuses current code/event names; full server-side authorization; simplest mental model; one backend for REST + WS | Single process unless shared pub/sub is added; host must keep long connections open | **Base choice (extended)** |
| B. Supabase Realtime only | Clients subscribe to channels/Postgres changes | Managed fan-out; RLS authorization on private channels | Business authorization must be duplicated in SQL policies; server-side lifecycle (LLM, push, persistence) still needs backend; harder to keep current event protocol; Caregiver APK + FCM still needs server | Not sufficient alone |
| C. Hybrid: FastAPI WS rooms + shared pub/sub | FastAPI authenticates and authorizes; events published through Postgres LISTEN/NOTIFY or Supabase Realtime Broadcast; each instance forwards to its local connections; FCM for background | Keeps existing protocol; server-side checks; works with multiple instances; scales horizontally | More moving parts; needs disconnect/reconnect handling; LISTEN connection management | **RECOMMENDED** |

### 15.2 Recommended WebSocket flow

1. Client calls `POST /api/ws/ticket` with its normal credential.
2. Server verifies identity, creates a one-time ticket (60 s, stored in Postgres or signed with short TTL).
3. Client opens `wss://<api-host>/ws?ticket=...`.
4. Server validates the ticket, derives role and identity, and registers the connection in memory with `role`, `profileId` or `patientId`/`deviceId`, and joined rooms.
5. Patient device joins exactly one room: `patient:{patientId}`.
6. Caregiver joins no patient room on connect. The client may send `subscribe` for a specific patient; the server checks the assignment link, then adds the connection to `patient:{patientId}`. Or the server auto-subscribes the caregiver to all assigned patients on connect.
7. Admin dashboard does not use `/ws` in the first version; it uses REST with polling or refreshes on demand. Optional read-only room join later.

### 15.3 Event handling

| Event | Direction | Auth rule | Persistence | Fan-out |
|---|---|---|---|---|
| `join` | client → server | Uses the role from the ticket only; any `role` field in the message is ignored | Update `device_sessions.last_seen_at` | Reply with patient-scoped `sync` |
| `request` | patient → server | Patient device session only; devices can only act for their linked patient | Insert `patient_requests` + `communication_history`; update usage counts | `request:new` to `patient:{patientId}` room (assigned caregivers + patient). Send FCM to assigned caregivers |
| `ask` | caregiver → server | Active assignment + `can_ask`; only for that patient | Insert `request_ask_events` + update request | `ask:new` to that patient's room |
| `answer` | patient → server | Own active ask only | Update `request_ask_events` + request stage | `answer:new` to that patient's room |
| `reply` | caregiver → server | Active assignment + `can_reply` | Insert `request_replies` + update request stage + history | `reply:new` to that patient's room |
| `request:close` | caregiver → server | Active assignment + `can_reply` | Update request + history | `request:update` to that patient's room |
| `request:feedback` | patient → server | Own request only | Update feedback + history | `request:update` to that patient's room |
| `settings:update` | patient → server | Own patient only | Update patient preferences | `settings:update` to that patient's room |
| `order:reset` | patient/setup → server | Own patient only (or assigned caregiver) | Clear per-patient usage for that patient | `order:reset` to that patient's room |
| `presence` | server → client | Room-scoped only | None | Only to that patient's room |

**Key change:** `ConnectionManager.broadcast()` is replaced by `send_to_room(room, payload)`. No global broadcast remains. Every inbound message runs the same authorization helper used by REST.

### 15.4 Persistence of per-patient state

Current global `StateStore` fields become patient-scoped:

| Current global | Proposed storage |
|---|---|
| `settings` | `patients` columns (`preferred_language`, `selection_method`, and additive preference columns) |
| `requests` | `patient_requests` rows |
| `active_ask` | Latest unanswered row in `request_ask_events` for that patient |
| `usage_counts` | `patient_need_usage (patient_id, need_id, usage_count)` table or computed from `patient_requests`; recommended: aggregate query or small cache table |
| `feedback_bonus` | `patient_feedback (patient_id, need_id, bonus)` or derived from feedback |
| Adaptive ordering/suggestions | Same algorithms in `state_store.py`, refactored to load per-patient data |

The LLM service remains unchanged as a module, called from request creation.

### 15.5 Reconnect and synchronization

- Clients reconnect with a new ticket (current auto-reconnect every 2 s is kept; add backoff).
- On reconnect, the server sends a fresh patient-scoped `sync` snapshot from the database.
- Events include server-generated `eventId` and `timestamp`. Clients use `sync` snapshots as the source of truth; duplicate events are ignored by `eventId`/`request.id`.
- Multi-instance: publish events through shared pub/sub; each instance forwards to local sockets in the matching room. If only one backend instance is run initially, the same interface still allows adding instances later.
- Heartbeat ping/pong and idle timeout close dead connections.

---

## 16. Patient-Device Pairing Design

**Goal:** connect a patient tablet/browser to the right patient profile without asking the patient to manage accounts.

**PROPOSED primary flow (pairing code + QR):**

1. Admin or an assigned caregiver opens the patient profile and selects **Pair device**.
2. Server generates:
   - a short one-time code (6 characters, unambiguous alphabet, e.g., `7K2Q9M`), and
   - a one-time random token embedded in a pairing URL/QR: `https://<patient-host>/patient?pair=<token>`.
   Both are stored **hashed** in `patient_pairing_codes` with `expires_at` (default 15 minutes) and `used_at = null`.
3. Staff gives the code to the caregiver/device operator, or shows the QR.
4. Patient device opens `/patient?pair=<token>` (QR scan) or opens `/patient` and enters the code on a one-time pairing screen (existing setup page or a small pairing view).
5. `POST /api/patient/pair` validates the code/token: exists, not expired, not used, patient not suspended/archived. Rate-limited.
6. Server marks the code used, creates a `patient_devices` row, returns an opaque device token (stored hashed) and a short-lived patient session. The device token is kept in browser `localStorage` for an FCM-less web device (acceptable for MVP; note XSS risk and keep tokens short-lived/rotatable).
7. The patient page enters normal operation with the existing UI and joins the `patient:{patientId}` room.

**Device lifecycle:**

| Case | Behavior |
|---|---|
| Pairing expiry | Code invalid after 15 minutes; staff generates a new one |
| Code reuse | Code is single-use; second attempt fails |
| Reconnect | Device uses its stored credential + refresh endpoint; no code needed |
| Replaced device | Staff generate a new code for the new device; old device revoked |
| Lost device | Admin/assigned caregiver revokes device; all its sessions end; WS connection is closed |
| Multiple devices per patient | Not allowed in MVP (one active patient device). Optional later **(REQUIRES APPROVAL)** |
| Patient archived/suspended | Pairing and sessions rejected; existing device connections closed |

**Why code + QR:** QR is fastest for staff; the code is a fallback for any browser/tablet. Both are one-time and expire. No password or account management is needed from the patient.

---

## 17. Push Notification Architecture

**PROPOSED.** Use **Firebase Cloud Messaging (FCM)** for the caregiver Android APK. FCM is free, works on Android, and supports background/closed delivery subject to OS limits.

```mermaid
sequenceDiagram
    participant P as Patient Web App
    participant B as FastAPI
    participant DB as PostgreSQL
    participant WS as WS Room
    participant F as FCM
    participant C as Caregiver APK

    P->>B: WS request (patient session)
    B->>DB: Check assignment; INSERT patient_requests + history
    B->>WS: request:new to patient:{id} room
    B->>DB: INSERT notifications (pending, dedupe_key)
    B->>F: Send minimal data + notification to active caregiver tokens
    F-->>B: Per-token success/failure
    B->>DB: Update notification sent/failed; deactivate invalid tokens
    F-->>C: Push (foreground / background / closed if OS allows)
    C->>B: GET request detail (JWT) when opened
    C->>B: Reply or ask (JWT)
    B->>DB: Store reply + history
    B->>WS: reply:new to patient room
```

### 17.1 Delivery states

| State | Meaning | Stored in |
|---|---|---|
| Foreground | App open and connected: WS event updates UI; push may be suppressed or shown in-app | `notifications` (status `sent`/`opened`) |
| Background | App not visible: FCM notification shown by Android notification tray | `notifications` (`sent`/`delivered`) |
| Closed | App process not running: FCM may deliver unless force-stopped or restricted by OS/battery policy | `notifications` (`sent`/`failed`) |
| Opened | User taps notification: app opens request detail; app reports opened | `notifications.opened_at` |
| Failed | Token invalid/unregistered or FCM error | `status = failed`; token deactivated if invalid |

### 17.2 Token registration and refresh

- Caregiver APK registers its FCM token after login via `POST /api/caregiver/device-tokens`.
- On token refresh event, the app calls the same endpoint with the new token; the old token is deactivated.
- On logout, the app calls `DELETE /api/caregiver/device-tokens/{id}` and removes local push registration.
- Server sends only to `is_active = true` tokens of active caregivers with an active assignment and `can_receive_requests`.

### 17.3 Payload security and content

- Notification payload contains only: `notificationId`, `requestId`, `patientCode` (or short display label), `urgency`, and generic text (e.g., "New request from a patient"). Full message is fetched through the authenticated API.
- Use `data` fields for the app + a generic `notification` block for system tray.
- Do not include diagnosis, notes, full message text, or device tokens in logs.
- Android notification channels: `urgent_requests` (high importance) and `general_requests` (default).

### 17.4 Duplicate prevention and reliability

- One `notifications` row per `(request, recipient)` with a unique `dedupe_key`.
- Retry FCM transient errors with bounded attempts; record failure.
- Do not assume delivery is guaranteed. The app must show open requests when it opens, and the patient page must keep the request stored even if no caregiver is reachable.
- If the backend runs multiple instances, sending is triggered once by the instance that handled the request; the DB row prevents duplicate sends.

### 17.5 Prerequisites

- A Firebase project owned by the project owner; `google-services.json` for the APK; a server-side service account credential stored only in backend secrets.
- No Firebase credentials exist in the project today **(VERIFIED)**.

---

## 18. Frontend Architecture

**Principle:** preserve existing UI and interaction logic. Do not redesign.

```mermaid
flowchart LR
    subgraph Existing["Existing frontend (preserved)"]
        IDX["index.html"]
        PAT["patient.html + patient.js"]
        CARE["caretaker.html + caretaker.js"]
        SETUP["setup.html + setup.js"]
        SHARED["styles.css + icons.js + tracker.js"]
    end
    NEWPAIR["Pairing bootstrap (new small module)"]
    ADMIN["Admin Dashboard (new static web app)"]
    ANDROID["Caregiver UI for Capacitor (reuses caregiver flows)"]

    PAT --> NEWPAIR
    PAT --> SHARED
    CARE --> SHARED
    SETUP --> SHARED
    ADMIN -->|REST + Supabase Auth SDK| API[FastAPI]
    ANDROID -->|REST + FCM plugin| API
    PAT -->|Pairing + WS| API
    CARE -->|REST/WS if kept as web caregiver| API
```

### 18.1 Patient Web App

- Keep `patient.html`, `patient.js` tile rendering, all 6 methods, keyboard, voice, blink/gaze/face logic, and `styles.css` unchanged where possible.
- Add a small bootstrap module loaded by `patient.html`:
  - If URL has `?pair=<token>` or no valid stored device credential, show a simple pairing screen (code entry or auto-submit token).
  - On success, store device/session token and connect with `POST /api/ws/ticket`.
  - Send `request`/`answer`/`settings:update` through the authenticated WS; keep existing message names and payload fields (`needId`, `level`, `language`, `selectionMethod`, `isSomethingElse`).
  - On reconnect, use the new `sync` payload scoped to this patient.
- Remove reliance on `/api/state` global fetch. The patient page currently gets state through WS `sync`; keep that.
- Local fallback: if the backend is temporarily unavailable, the UI can still show the stored last `needs.json` catalog; sending is disabled with a clear message.

### 18.2 Caregiver web page

- Existing `/caretaker` page can remain available as an optional web caregiver interface behind login, or be retired for caregivers in favor of the APK **(REQUIRES APPROVAL)**. Recommendation: keep it, protected by login and scoped to assigned patients, because it reuses working code.

### 18.3 Admin web app

- New static app (served at `/admin` by FastAPI or as a separate Vercel project). Vanilla JS or a light framework is acceptable; prefer plain JS/HTML/CSS to match the existing stack, or a small framework if the owner prefers **(REQUIRES APPROVAL)**.
- Uses Supabase Auth SDK only for login/session. All data goes through `/api/admin/*` with the access token.
- Do not import or need the Supabase service-role key.

### 18.4 Environment and build

- Existing static pages can be deployed on Vercel as static files or continue to be served by FastAPI. If served by FastAPI, Vercel is not needed for the patient page. Recommended split for the FYP: Vercel hosts static pages + admin; FastAPI provides API + WS only. Both are acceptable; decide once **(REQUIRES APPROVAL)**.

---

## 19. Admin Dashboard Architecture

**PROPOSED** screens and permissions:

| Screen | Contents | Key actions |
|---|---|---|
| Login | Email/password via Supabase Auth | Sign in, forgot password (Supabase email flow) |
| Overview | Counts: patients, caregivers, active devices, open requests; recent audit | Open patient/caregiver lists |
| Patients list | Search/filter by status; patient code, name, language, assigned caregivers, last activity | Create patient, open profile, archive |
| Patient detail | Profile fields, status, assigned caregivers, devices, pairing, request history, communication history | Edit, assign/remove caregiver, change permissions, generate pairing code/QR, revoke device, archive |
| Caregivers list | Name, email, active status, assigned patient count | Create caregiver account, disable/enable, open assigned patients |
| Caregiver detail | Profile, assignments, device tokens (status only) | Edit, disable, view assignments |
| Devices / pairing | Active patient devices, last seen, revoked devices | Revoke device, generate pairing code |
| Requests / history | Per-patient requests, stages, replies, ask events; global filter | View only (default) |
| Audit logs | Timestamp, actor, action, entity, metadata | Filter/search |
| Settings | Non-secret settings (defaults, retention) | Edit with audit |

**UI principles:**
- Server enforces all permissions; UI only hides unavailable actions.
- Never display token hashes or secrets.
- Empty states and clear error messages.
- Responsive layout; keyboard accessible.
- No real-time requirement for v1; REST refresh is enough, optional WS later.

---

## 20. Caregiver Android APK Architecture

**PROPOSED** approach: **Capacitor** wrapper around a caregiver web UI, packaged as an Android APK. Reuses existing `caretaker.js` logic and styles.

```mermaid
flowchart TB
    subgraph APK["Caregiver Android APK (Capacitor)"]
        UI["Web UI: login, assigned patients, create patient, request feed, reply, ask, history"]
        AUTH["Supabase Auth session (encrypted storage)"]
        WS["Foreground WebSocket (patient rooms)"]
        PUSHPLUGIN["@capacitor/push-notifications"]
        APPP["@capacitor/app (resume/open events)"]
        SEC["Secure storage plugin"]
    end
    API["FastAPI REST + /ws"]
    FCM["FCM"]
    UI --> AUTH
    UI --> WS
    AUTH --> API
    WS --> API
    PUSHPLUGIN -->|token| API
    FCM --> PUSHPLUGIN
    APPP --> UI
```

### 20.1 Features

| Feature | Implementation |
|---|---|
| Secure login | Supabase Auth email/password; session stored via secure storage plugin, not plain localStorage |
| Assigned patient list | `GET /api/caregiver/patients`; pull-to-refresh |
| Create patient | Form → `POST /api/caregiver/patients`; shows new patient code and pairing code option |
| Patient detail | `GET /api/caregiver/patients/{id}`; limited info; no cross-patient data |
| Receive requests | Foreground: WS room events. Background/closed: FCM notification |
| Reply / ask | `POST .../replies`, `POST .../ask`; same permission checks as web |
| History | `GET .../requests`, `GET .../history` |
| Notification handling | Channel setup, token registration/refresh, tap → open patient/request screen, foreground in-app banner |
| Logout | Clear local session, delete FCM token server-side, deregister |
| Offline | Show cached assigned list; disable actions with a clear message; resync on resume |
| Minimum Android version | Decide (e.g., Android 8+/API 26 or higher) **(REQUIRES APPROVAL)** |

### 20.2 Alternatives considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| Capacitor + web caregiver UI | Fastest reuse of existing JS/CSS; native push via plugin; one codebase | Needs plugin care; WebView performance for large lists | **Recommended MVP** |
| Native Kotlin | Best native control and performance | Full rewrite of caregiver UI; longer timeline | Future option if needed |
| React Native / Flutter | Cross-platform native | New stack; no reuse of existing code | Not recommended now |
| PWA only | No store/sideload APK | Limited closed-app push on Android, no APK deliverable | Does not meet APK requirement |

### 20.3 Build/distribution

- Debug APK for testing; release APK signed with an owner-held keystore. Distribution by sideload or Play Store is an owner decision.
- Signing key handling and Play Store data-safety forms are outside this planning task **(NOT VERIFIED)**.

---

## 21. Hosting and Deployment Architecture

### 21.1 Vercel capabilities (checked 2026-12-25)

**VERIFIED from Vercel documentation:**
- Vercel Functions now support WebSockets, generally available since **20 October 2026** (open beta from 22 June 2026; Python support 23 July 2026). FastAPI ASGI WebSockets work.
- Requirements/limits: Fluid compute is required; a connection stays pinned to the function instance that accepted it; the connection closes when the function reaches its maximum duration (300 s Hobby, 800 s Pro/Enterprise default; 1,800 s extended maximum is still beta); idle connections count toward billed instance memory; clients must reconnect and reload state; durable state must live in an external store (e.g., Redis).
- Sources: `https://vercel.com/docs/functions/websockets`, `https://vercel.com/kb/guide/do-vercel-serverless-functions-support-websocket-connections`, `https://vercel.com/changelog/websocket-support-is-now-generally-available`.

**Therefore:** Vercel can host the static sites with no issue. Vercel can also host FastAPI REST + WebSockets, **but** a caregiver alert system that holds long-lived sockets would need forced reconnects every ≤5–13 minutes (plan-dependent), external pub/sub, and careful serverless connection handling. That adds failure points for an FYP with no dedicated ops time.

### 21.2 Recommended deployment

| Component | Host | Reason |
|---|---|---|
| Patient web, admin dashboard, caregiver web UI | **Vercel** (static) | Already connected to GitHub; fast CDN; no server needed |
| FastAPI REST + WebSockets | **Always-on container host** (e.g., Render, Railway, Fly.io, or a university VPS with HTTPS/WSS) | Persistent WebSocket connections, simple single-process start, predictable behavior |
| Database, Auth, optional Realtime pub/sub | **Supabase** (`kccnapwekzrmuqldsbjs.supabase.co`) | Managed PostgreSQL, Auth, RLS, backups; fits the owner's existing project |
| Push | **FCM** | Android push, free |
| LLM | Existing Gemini/Ollama/template | No change; keys server-side |

- Frontends call the FastAPI base URL configured at build time (`VITE_API_BASE`-style public setting or a small runtime config file). API CORS allowlist: Vercel production domain + local dev + Capacitor origin (`https://localhost` / custom scheme).
- If the owner prefers a single Vercel deployment: FastAPI on Vercel is possible with reconnect + Supabase Realtime broadcast; mark this as an alternative **(REQUIRES APPROVAL)**.
- No deployment was performed. **(NOT VERIFIED — no live hosting tested.)**

### 21.3 Environments and secrets

| Environment | Frontend | Backend | Database |
|---|---|---|---|
| Local dev | Existing FastAPI static serving or local Vite/dev server | Local Uvicorn | Supabase dev project or local Postgres (decide) |
| Production | Vercel | Always-on host | Supabase production project |

**Backend-only secrets (never in frontend, APK, Vercel public vars, or git):**
- Supabase service-role key (if used server-side) or dedicated database password
- Supabase JWT secret / JWKS config (as required by chosen verification method)
- `GEMINI_API_KEY`, `OLLAMA_URL` (existing)
- Firebase service account JSON / FCM credentials

**Public config (safe):** Supabase project URL, Supabase publishable/anon key (only for Supabase Auth on clients), FastAPI base URL, VAPID/web origins if used.

### 21.4 Deployment, monitoring, backups

- Health endpoint for uptime checks; structured server logs without secrets or full patient messages.
- Error tracking (e.g., Sentry or host logs) optional.
- Supabase automated backups; test a restore before final demo **(NOT VERIFIED)**.
- Migration procedure: run SQL migrations before deploying new backend version.
- Rollback plan: keep previous backend release; DB migrations should be backward-compatible for one release.

---

## 22. Security Assessment

### 22.1 Existing verified controls

| Control | Status | Evidence |
|---|---|---|
| LLM API key kept server-side | **VERIFIED** | `GEMINI_API_KEY` read from env in `llm_service.py`; not in frontend |
| Provider status hides secrets | **VERIFIED** | `get_provider_status()` returns booleans/model names |
| Output safety filter + length limit | **VERIFIED (code)** | `_passes_safety_filter`, blocked terms, 6–220 chars |
| Strict LLM timeout | **VERIFIED (code)** | 6-second cap with template fallback |
| Ollama URL scheme check | **VERIFIED (code)** | Only `http`/`https` accepted |
| Request ID idempotency in store | **VERIFIED (code)** | `add_request` checks duplicate IDs |

### 22.2 Missing controls

- Authentication and authorization on REST and WebSocket.
- Patient-level isolation and caregiver assignment.
- Persistent sessions, device revocation, audit logs.
- Input schema validation, rate limiting, CORS allowlist, HTTPS enforcement.
- Durable data and backups.
- Push notification security (does not exist).

### 22.3 Threat-oriented review of the proposed architecture

| Area | Threat | Proposed control | Status / test need |
|---|---|---|---|
| Authentication | Stolen staff password | Supabase Auth, strong password policy, optional MFA, session revocation on disable | **PROPOSED — test** |
| Authorization | Caregiver guesses another patient UUID | Every caregiver route checks active assignment; return 404; automated negative tests | **PROPOSED — test** |
| Patient isolation | WS room leak across patients | Room keyed by `patient:{id}`; server joins only authorized connections; no global broadcast | **PROPOSED — test** |
| Admin permissions | Caregiver calls admin API | Role check in FastAPI before handler; RLS denies direct access; automated tests | **PROPOSED — test** |
| API security | Malformed/oversized payloads | Pydantic schemas + length limits + DB checks | **PROPOSED — test** |
| WebSocket auth | Long-lived token in URL logs | Single-use 60-second ticket; first-message auth alternative; WSS only in production | **PROPOSED — test** |
| Device pairing | Brute-force code guessing | 6-char code, 15-min expiry, single use, strict rate limit and lockout per IP | **PROPOSED — test** |
| Device theft | Access from stolen tablet | Revocable device, short session, admin revoke closes socket and sessions | **PROPOSED — test** |
| Secret management | Service key leaked in frontend/APK/Vercel | Backend-only env vars; no NEXT_PUBLIC/VITE prefix for server secrets; repo secret scan | **PROPOSED — verify** |
| RLS | Direct PostgREST queries with anon key | RLS on all tables; revoke anon/authenticated write grants; only Auth used from clients | **PROPOSED — test with anon key** |
| Input validation | Prompt injection / unsafe LLM output | Existing safety filter; preserve and add server-side max input lengths; never show diagnosis | **PARTIAL — existing code, test** |
| Rate limiting | LLM cost abuse, request spam | Per-user/IP limits on `preview-llm`, pairing, login, WS messages | **PROPOSED — test** |
| Session revocation | Disabled caregiver still connected | On disable: deactivate profile, revoke sessions/tokens, close WS connections; short token TTL | **PROPOSED — test** |
| Audit logs | Admin action untraceable | Append-only `audit_logs`; server inserts on sensitive actions | **PROPOSED — test** |
| Notification security | Push exposes message/PHI on lock screen | Minimal payload; generic notification text; fetch detail after auth; no notes in push | **PROPOSED — test** |
| Backup/recovery | Data loss | Supabase backups + documented restore test | **NOT VERIFIED** |
| Transport | Eavesdropping | HTTPS/WSS only in production; HSTS; CORS allowlist | **NOT VERIFIED** |
| Dependency security | Vulnerable packages | Pin versions; periodic pip/npm audit; keep Supabase/Firebase SDKs current | **NOT VERIFIED** |

### 22.4 Explicit non-claims

This is a communication-support tool. It is **not** a medical device, not clinically validated, not hospital-approved, and has no regulatory certification. Do not claim HIPAA/GDPR/other compliance unless independently verified. Patient information is still sensitive and must be protected as described.

---

## 23. Testing Strategy

**PROPOSED.** No tests exist today **(VERIFIED)**.

### 23.1 Test levels

| Level | Scope | Tools (suggested) | Examples |
|---|---|---|---|
| Unit | Auth helpers, permission checks, pairing logic, state computations | pytest | Caregiver A cannot read patient B; expired code rejected |
| API integration | FastAPI routes against a test database | pytest + httpx/FastAPI TestClient | CRUD flows, 401/403/404 behavior, validation |
| WebSocket | Ticket auth, room isolation, reconnect sync | pytest + websockets client | Patient A event not delivered to patient B's caregiver |
| Database/RLS | Policies with real Supabase anon/user JWTs | SQL/pytest | Anon key cannot read patients; caregiver sees only assigned |
| Frontend | Syntax + basic browser checks | node --check, manual/Playwright optional | Patient pairing flow; admin CRUD |
| Android | Install, login, push foreground/background/closed | Emulator + physical device | FCM token refresh, notification tap |
| Regression of existing features | All 6 interaction methods, 30 needs, EN/UR, LLM fallback | Manual checklist + automated unit for state ordering | Existing patient flow unchanged |
| Security | Negative authorization, rate limits, revocation | pytest + manual | Removed caregiver loses access immediately |
| Load/reconnect | Concurrent patients/caregivers, network drop | Locust/k6 optional | Reconnect restores correct state |

### 23.2 Required security test cases (must pass before release)

1. Unauthenticated request to every REST route → `401`.
2. Caregiver token on admin route → `403`.
3. Caregiver A requests patient assigned only to B → `404`.
4. Caregiver A uses WS `subscribe` for patient B → rejected.
5. Caregiver A sends `reply` for patient B → rejected, no DB row.
6. Patient device token for patient A sends answer for patient B's ask → rejected.
7. Pairing code after expiry, after use, or for archived patient → rejected.
8. Disabled caregiver token → rejected; active socket closed.
9. Revoked patient device token → rejected; active socket closed.
10. Anon key direct table read → no rows / denied by RLS.
11. Oversized question/reply/note → `422`.
12. Rate limit exceeded on pairing and `preview-llm` → `429`.
13. Audit log written for create/assign/remove/pair/revoke/settings.

### 23.3 Manual device checks (cannot be automated easily)

- Webcam blink/gaze/face switch on target tablet.
- Microphone voice commands in English and Roman Urdu.
- Touch dwell on the physical patient device.
- Caregiver APK push: foreground, background, app closed, battery saver on, Wi-Fi off.
- Notification tap opens the correct patient request.

---

## 24. Phased Implementation Roadmap

**All phases are PROPOSED and NOT EXECUTED.** The owner must approve each phase. Phase order is adjusted slightly from the suggested list because patient integration needs the scoped WebSocket layer; real-time persistence is built in Phase 3 and hardened in Phase 7.

### Phase 0 — Audit Review and Architecture Approval

- **Objective:** Owner reviews and approves this plan and resolves open decisions.
- **Tasks:** Review report; decide hosting, Supabase plan, policies, Android path, FCM ownership; confirm branding/scope.
- **Files/modules:** This report only.
- **Dependencies:** None.
- **Risks:** Unresolved decisions block later phases.
- **Acceptance criteria:** Owner approves architecture and answers Section 26 items.
- **Testing:** None (document review).
- **Deliverables:** Signed-off architecture plan.

### Phase 1 — Database and Authentication Foundation

- **Objective:** Persistent Supabase PostgreSQL schema, Auth for admin/caregiver, FastAPI token verification, audit logging.
- **Tasks:** Create migrations for all tables/enums/indexes; RLS enabled with helper functions and policies; trigger to mirror `auth.users` into `profiles`; FastAPI config module; JWT verification dependency; role dependency; CORS allowlist; Pydantic base models; audit helper; create first admin account (manual, secure); disable public sign-up; add environment variable documentation (names only); add pytest skeleton.
- **Files/modules affected:** New `supabase/migrations/*`, new `backend/config.py`, `backend/auth.py`, `backend/db.py`, `backend/audit.py`, `backend/schemas.py`; `backend/main.py` (dependency wiring only); `.env.example` (new variable names, placeholders); `requirements.txt` (add DB/Supabase client, pytest; exact packages chosen during implementation).
- **Dependencies:** Approved Supabase project; owner-provided access during implementation.
- **Risks:** RLS/policy mistakes; service key mishandling; Supabase plan limits (pausing/backups).
- **Acceptance criteria:** Migrations apply cleanly; unauthenticated calls rejected; admin and caregiver tokens verified; roles resolved; audit row written on test action; secrets remain server-side.
- **Testing requirements:** Migration up/down check on dev; unit/integration tests for 401/403; RLS tests with anon key; config tests.
- **Deliverables:** Migration set, auth layer, tested config, updated env template.

### Phase 2 — Patient Profile System

- **Objective:** Create, read, update, archive patient profiles by Admin and Caregiver with correct ownership.
- **Tasks:** Implement `/api/patients` domain under admin/caregiver routes; patient code generator; create-by-caregiver auto-assignment transaction; caregiver list/create/disable endpoints; validation; audit events.
- **Files/modules:** New `backend/routers/admin.py`, `backend/routers/caregiver.py`, `backend/services/patients.py`; tests.
- **Dependencies:** Phase 1.
- **Risks:** Caregiver-created patient ownership bugs; duplicate patient codes; missing audit.
- **Acceptance criteria:** Admin creates patients; caregiver creates patient and is auto-assigned; caregiver never sees unassigned patients; archive revokes access; all actions audited.
- **Testing:** CRUD integration tests; negative tests; audit assertions.
- **Deliverables:** Patient profile API + tests.

### Phase 3 — Patient-Caregiver Assignment, Isolation, and Scoped Real-Time Persistence

- **Objective:** Enforce assignments everywhere; replace global broadcast with room-scoped WebSocket; persist requests/replies/asks/history per patient.
- **Tasks:** Assignment endpoints and permissions; assignment-aware authorization dependency; WebSocket ticket auth; room manager with `patient:{id}` rooms; refactor `StateStore` into per-patient DB-backed service; persist requests/replies/asks/feedback/settings; add `usage_counts`/feedback per patient; remove global broadcast; add `communication_history` writes; rate limit WS; keep event names/payload compatibility where possible.
- **Files/modules:** `backend/main.py`, `backend/state_store.py`, new `backend/ws_manager.py`, `backend/services/requests.py`, `backend/services/state.py`; tests.
- **Dependencies:** Phases 1–2.
- **Risks:** Breaking existing WS event flow; reconnect state bugs; performance of per-patient queries.
- **Acceptance criteria:** No global broadcast; caregiver receives events only for assigned patients; requests and replies survive restart; reconnect returns correct patient-scoped `sync`; existing event names still work for the patient page.
- **Testing:** WS room isolation tests; persistence tests; reconnect tests; existing-flow regression tests.
- **Deliverables:** Scoped real-time backend + tests.

### Phase 4 — Existing Patient Application Integration and Pairing

- **Objective:** Connect the existing patient page to its patient profile without changing UI or interaction methods.
- **Tasks:** Pairing code/QR endpoints; `/api/patient/pair`, session refresh, `/api/patient/me`, `/api/patient/state`; small pairing bootstrap module; device token/session handling; WS ticket client; store per-patient preferences; revoke device flows; update `patient.html`/`patient.js` minimally to use scoped state and authenticated WS; keep `needs.json` IDs and rendering intact.
- **Files/modules:** `frontend/patient.html`, new `frontend/pairing.js` (or similar), `frontend/patient.js` (minimal connection/bootstrap changes), backend patient router; tests.
- **Dependencies:** Phases 1–3.
- **Risks:** Regression in camera/voice/dwell interaction; token storage on shared tablet; pairing UX for staff.
- **Acceptance criteria:** Paired tablet loads correct patient profile; all 6 methods and 30 needs work as before; requests are stored under that patient; revoked device loses access; no patient can access another patient's state.
- **Testing:** Browser pairing test; regression checklist for 6 methods; WS isolation; device revoke test; manual camera/mic checks.
- **Deliverables:** Integrated patient app + pairing.

### Phase 5 — Admin Dashboard

- **Objective:** Complete admin web application.
- **Tasks:** Static admin app; Supabase Auth login; overview, patients, patient detail, caregivers, assignments, devices/pairing (code + QR), requests/history, audit logs, settings; consistent UI; error/empty states.
- **Files/modules:** New `frontend/admin/*` (or separate Vercel project); static serving route `/admin`.
- **Dependencies:** Phases 1–4 for data.
- **Risks:** Permission UI exposing wrong actions; QR generation; history volume/pagination.
- **Acceptance criteria:** Admin can complete every listed management task from Section 19; all actions enforced server-side; no secrets shown.
- **Testing:** Manual UI flows + API tests; negative role tests; responsive check.
- **Deliverables:** Working admin dashboard.

### Phase 6 — Caregiver Android Application and Push Notifications

- **Objective:** Caregiver APK with login, assigned patients, requests, replies, history, and FCM push.
- **Tasks:** Firebase project setup and credentials (owner); Capacitor project; caregiver UI for app; secure session storage; login/logout; assigned patient list/detail; create patient; request feed; reply/ask; history; notification channels; FCM token register/refresh/delete; `POST /api/caregiver/device-tokens`; backend FCM sender; `notifications` table writes with dedupe; tap handling; build debug APK; release signing later.
- **Files/modules:** New `mobile/` Capacitor project, new `backend/services/push.py`, notification routes; tests.
- **Dependencies:** Phase 3 (and 2), Firebase account, Android build tools.
- **Risks:** FCM closed-app behavior varies by device/battery settings; token lifecycle bugs; secure storage mistakes; WebView/background limits.
- **Acceptance criteria:** Caregiver logs in, sees only assigned patients, receives foreground/background push, notification opens the right request, replies persist; invalid tokens deactivated; logout removes token.
- **Testing:** Emulator + at least one physical Android device; push in all 3 states; negative isolation tests; token refresh simulation.
- **Deliverables:** Tested debug APK + backend push service.

### Phase 7 — Real-Time Hardening and Multi-Instance

- **Objective:** Reliable reconnect, shared state for multiple backend instances, and optional caregiver web page protection.
- **Tasks:** Shared pub/sub (Postgres LISTEN/NOTIFY or Supabase Realtime Broadcast); reconnect with backoff; heartbeats; per-connection rate limits; per-patient state caching; protect existing `/caretaker` page or retire it per owner decision; admin optional live view.
- **Files/modules:** `backend/ws_manager.py`, `backend/pubsub.py`, `frontend/caretaker.js` (if kept), `frontend/setup.js` (auth/scoping).
- **Dependencies:** Phase 3; Phase 5/6 for clients.
- **Risks:** Pub/sub reconnection and message duplication; complexity for a small FYP.
- **Acceptance criteria:** Two backend instances deliver events to the right rooms; reconnect restores state; duplicate events ignored; no global broadcasts.
- **Testing:** Two-instance integration test; network drop test; load test.
- **Deliverables:** Hardened real-time layer.

### Phase 8 — Testing and Quality Assurance

- **Objective:** Verify integration, security, mobile, responsive, reconnect, and multi-user behavior.
- **Tasks:** Complete automated test suite; security negative tests; RLS tests; APK device tests; responsive checks at target widths; accessibility checks; regression checklist; fix defects; verify LLM fallback with and without providers; audit log review.
- **Files/modules:** `tests/`, test config, QA checklist.
- **Dependencies:** Phases 1–7.
- **Risks:** Time for physical device testing; FCM device variability.
- **Acceptance criteria:** All Section 23.2 security tests pass; critical user flows pass on web and Android; no unresolved critical/high defects.
- **Testing:** Full suite + manual device tests.
- **Deliverables:** Test report, QA sign-off checklist.

### Phase 9 — Deployment and Release

- **Objective:** Deploy to production and release the APK.
- **Tasks:** Production Supabase config; run migrations; configure backend host secrets; deploy FastAPI; configure Vercel builds/env; connect domains; TLS/WSS verify; CORS check; backups; monitoring; create production admin; build signed release APK; write short user/admin guide; final smoke test.
- **Files/modules:** Deployment configs (host-specific), docs; no business logic changes.
- **Dependencies:** Phase 8, owner accounts (Supabase/Vercel/host/Firebase), domain.
- **Risks:** Misconfigured env vars; CORS/WSS issues; key leakage; store/signing delays.
- **Acceptance criteria:** Production URLs work over HTTPS/WSS; patient app pairs and communicates; admin and caregiver APK flows work; backups configured; secrets absent from frontend/APK.
- **Testing:** Production smoke tests; security header check; push test on installed APK.
- **Deliverables:** Live system + release APK + handover notes.

**Critical path:** Phase 1 → 2 → 3 → 4/5/6 (5 depends on 2; 6 depends on 2–3) → 7 → 8 → 9.

---

## 25. Acceptance Criteria (System-Level)

| # | Criterion | Verification |
|---|---|---|
| 1 | Existing patient features still work: 5 levels, 30 needs, EN/UR, 6 methods, yes/no, "Something Else", LLM fallback | Regression checklist + tests |
| 2 | Admin can log in, create/edit/archive patients, create/disable caregivers, assign/remove caregivers, manage devices, view history and audit logs | Manual + API tests |
| 3 | Caregiver can log in on APK, create a patient (auto-assigned to self), see only assigned patients, reply, ask yes/no, view history | Manual + API/WS tests |
| 4 | Caregiver A cannot read, write, subscribe to, or reply for a patient not assigned to A | Automated negative tests (REST + WS + RLS) |
| 5 | Patient device pairs with a one-time expiring code/QR and reaches only its own profile | Pairing tests |
| 6 | A request is persisted before notification; survives backend restart | Restart test |
| 7 | A patient request reaches only actively assigned caregivers; patient receives replies/asks correctly | Multi-user WS test |
| 8 | Caregiver APK receives push with app foreground, background, and closed (where OS allows) and opens the correct request | Physical device test |
| 9 | Device revocation and caregiver disablement cut off access immediately | Revocation test |
| 10 | No secret key appears in frontend code, APK, git, or public env config | Manual review + secret scan |
| 11 | RLS blocks direct anon-key table access | Supabase policy tests |
| 12 | Audit log records all administrative and access-changing actions | Test + admin UI |
| 13 | All pages and key flows work on mobile widths | Responsive check |
| 14 | Production deployment runs on HTTPS/WSS with backups configured | Deployment smoke test **(after approval)** |

---

## 26. Open Technical Questions and Decisions Requiring Owner Approval

| # | Decision | Options | Recommendation | Status |
|---|---|---|---|---|
| 1 | Backend hosting | (a) Always-on host for FastAPI + Vercel static; (b) FastAPI on Vercel with reconnect + Supabase Realtime | (a) Always-on host | **REQUIRES APPROVAL** |
| 2 | Frontend hosting split | (a) Vercel hosts static pages + admin, FastAPI API only; (b) FastAPI keeps serving static pages | (a) for production; either for local dev | **REQUIRES APPROVAL** |
| 3 | Supabase plan | Free vs paid (limits, backups, project pausing) | Check limits; free for FYP if acceptable | **REQUIRES APPROVAL** |
| 4 | Admin account bootstrap | Manual creation via Supabase dashboard/script; no public sign-up | Manual, documented setup | **REQUIRES APPROVAL** |
| 5 | Caregiver-created patient policy | (a) All caregivers can create; (b) permission per caregiver; (c) admin only | (a) with per-caregiver flag default true | **REQUIRES APPROVAL** |
| 6 | Multiple caregivers per patient | Single vs multiple | Multiple, allowed by default | **REQUIRES APPROVAL** |
| 7 | Admin reply to patient | Admin read-only vs can reply | Read-only by default | **REQUIRES APPROVAL** |
| 8 | Existing `/caretaker` web page | Keep behind login vs retire | Keep behind login | **REQUIRES APPROVAL** |
| 9 | Real-time transport | Existing FastAPI WS + pub/sub (hybrid) vs Supabase Realtime only | Hybrid | **REQUIRES APPROVAL** |
| 10 | Shared pub/sub | Postgres LISTEN/NOTIFY vs Supabase Realtime Broadcast | Supabase Realtime Broadcast if already on Supabase; LISTEN/NOTIFY otherwise | **REQUIRES APPROVAL** |
| 11 | Caregiver Android path | Capacitor vs native Kotlin | Capacitor | **REQUIRES APPROVAL** |
| 12 | Firebase/FCM ownership | Owner creates Firebase project; service account for backend | Owner creates; keys stay server-side | **REQUIRES APPROVAL** |
| 13 | APK distribution | Sideload vs Play Store | Sideload for FYP demo; Play later | **REQUIRES APPROVAL** |
| 14 | Patient device model | Web browser on tablet/PC; single active device | Single active device; web browser | **REQUIRES APPROVAL** |
| 15 | Patient pairing | Code + QR with 15-min expiry | Recommended approach | **REQUIRES APPROVAL** |
| 16 | Patient session lifetime | e.g., 7–30 days with refresh; revocable | 14 days with refresh | **REQUIRES APPROVAL** |
| 17 | Admin dashboard tech | Vanilla HTML/CSS/JS matching current stack vs small framework | Vanilla JS for consistency | **REQUIRES APPROVAL** |
| 18 | Branding | Keep "Stroke Patients" vs "Sada Assist" (code comments/banners still say Sada Assist) | Keep "Stroke Patients" UI brand | **REQUIRES APPROVAL** |
| 19 | Logo integration | Still pending from earlier work | Owner provides logo file | **REQUIRES APPROVAL** |
| 20 | Data retention | How long to keep requests/history; archive vs delete | Keep indefinitely for FYP; retention setting later | **REQUIRES APPROVAL** |
| 21 | LLM in production | Keep 6 s timeout + template fallback; configure Gemini or Ollama | Keep fallback; configure Gemini for demo | **REQUIRES APPROVAL** |
| 22 | Tests tooling | pytest + httpx; optional Playwright | pytest first | **REQUIRES APPROVAL** |
| 23 | Setup page (`/setup`) | Keep as local calibration page; protect under auth/scoped patient | Keep, scoped to patient/admin | **REQUIRES APPROVAL** |
| 24 | Supabase JWT verification method | JWKS asymmetric vs legacy secret | Use current Supabase recommendation after checking project settings | **NOT VERIFIED / REQUIRES APPROVAL** |

---

## Appendix A — Preservation Impact Matrix

For every proposed change: what exists, what is missing, what changes, what stays untouched, risk, and test.

| Area | Exists today | Missing today | Change proposed | Stays untouched | Risk | Test |
|---|---|---|---|---|---|---|
| `data/needs.json` | **VERIFIED** 5 levels, 30 needs, 6 quick asks, EN/UR | Nothing needed | None | Entire file | None | Existing regression check |
| `backend/llm_service.py` | **VERIFIED** providers, timeout, safety, fallback | Nothing required | No functional change; optional input length guard before call | Provider logic, timeout, filter | Low | Unit test with unconfigured providers → template |
| `backend/state_store.py` | **VERIFIED** in-memory store, ordering, suggestions | DB-backed per-patient persistence | Refactor into per-patient DB service while keeping scoring logic | Scoring formulas and defaults | Medium | Ordering/suggestion unit tests |
| `backend/main.py` | **VERIFIED** routes, WS handler, manager | Auth, scoping, validation | Add auth dependencies, routers, WS rooms; remove global broadcast | Existing event names and page routes | High (touches core) | Full WS/API regression |
| Patient page files | **VERIFIED** working UI + 6 methods | Pairing/session bootstrap | Minimal connection/auth bootstrap; no UI redesign | Tiles, methods, tracker, keyboard, voice | Medium | Manual interaction checklist |
| Caretaker page files | **VERIFIED** working web page | Login + assigned filtering | Optional keep behind login; Android app reuses logic | Beep, feed UI logic | Medium | Web caregiver regression |
| Setup page | **VERIFIED** settings + calibration | Auth/scoping | Protect/scoped settings | Calibration UI | Low | Calibration manual test |
| `styles.css` | **VERIFIED** design system | Admin/mobile styles | Add styles only where needed | Existing classes | Low | Visual check |
| Screenshots | **VERIFIED** 9 files | Admin/APK screenshots later | None | All existing | None | — |
| `.env.example` | **VERIFIED** LLM variables | New variable names | Add placeholder names only | Existing variables | Low (no secrets) | Review |
| `requirements.txt` | **VERIFIED** 6 packages | DB/auth/test packages | Add pinned packages during implementation | Existing pins | Low–Medium | Install + compile |
| Audit report | **VERIFIED** | — | None; do not modify | Entire file | None | — |
| DB / Auth / Admin / APK / FCM | **VERIFIED MISSING** | All | Build in Phases 1–9 | — | Medium–High | Per-phase tests |

## Appendix B — Existing vs Proposed Summary

| Capability | Current state | Target state |
|---|---|---|
| Patient needs catalog | **VERIFIED** | **VERIFIED** (unchanged) |
| Patient interaction (6 methods) | **VERIFIED code, partly device-untested** | Preserved + integration tested |
| Real-time messaging | **VERIFIED** global broadcast | **PROPOSED** room-scoped, persisted, authenticated |
| Persistence | **VERIFIED missing** | **PROPOSED** Supabase PostgreSQL |
| Accounts/auth | **VERIFIED missing** | **PROPOSED** Supabase Auth + RBAC |
| Patient profiles | **VERIFIED missing** | **PROPOSED** Admin + Caregiver creation |
| Assignment/isolation | **VERIFIED missing** | **PROPOSED** `patient_caregivers` + server checks + RLS |
| Admin dashboard | **VERIFIED missing** | **PROPOSED** web app |
| Caregiver APK | **VERIFIED missing** | **PROPOSED** Capacitor + FCM |
| Push notifications | **VERIFIED missing** | **PROPOSED** FCM + `notifications` table |
| Tests | **VERIFIED missing** | **PROPOSED** pytest + manual device QA |
| Hosting | **VERIFIED local only** | **PROPOSED** Vercel + always-on FastAPI + Supabase + FCM |

---

## Final Statement

This is a **read-only architecture review and plan**. No source code was edited. No dependencies were installed. No database tables or migrations were created. No Supabase, GitHub, or Vercel setting was changed. No Android or Capacitor project was created. No APK was generated. Nothing was committed or pushed.

**Implementation has not started. Waiting for explicit owner approval before Phase 0/Phase 1.**

---

## Implementation Update — 2026-12-25 (Owner-Approved Implementation)

After owner approval, implementation started. This section records where the implemented system differs from the original plan. See `STROKE_PATIENTS_IMPLEMENTATION_PROGRESS.md`, `STROKE_PATIENTS_DATABASE_SCHEMA.md`, `STROKE_PATIENTS_API_DOCUMENTATION.md`, `STROKE_PATIENTS_SECURITY_REPORT.md`, `STROKE_PATIENTS_TEST_REPORT.md` and `STROKE_PATIENTS_DEPLOYMENT_GUIDE.md` for details.

### Corrections and clarifications

1. **Database access method (corrected):** the supplied credentials are a Supabase publishable key, a secret key and the JWKS URL. They cannot run DDL or open a direct PostgreSQL connection. The backend therefore uses the Supabase Data API (PostgREST) with the server-only secret key, and Supabase Auth Admin for account management. The secret key maps to `service_role` and bypasses RLS, so FastAPI is the primary authorization layer; RLS remains a second layer for browser roles. The migration file is complete but NOT applied yet (blocker).
2. **Caregiver key model (simplified):** `caregivers.id` equals `profiles.id`. `patient_caregivers.caregiver_id`, `request_replies.caregiver_id` and `caregiver_device_tokens.profile_id` reference the caregiver/profile id.
3. **Implemented schema additions:** `patient_pairing_codes`, `request_replies`, `request_ask_events`, `patient_need_usage`, `caregiver_device_tokens`, `app_settings` are implemented (16 tables total). Per-patient adaptive ordering moved from the old global in-memory store into `patient_need_usage`.
4. **WebSocket tickets (single process):** `POST /api/ws/ticket` issues one-time 60-second tickets kept in process memory. Rooms are patient-scoped and no global broadcast exists. Shared pub/sub for multiple instances remains future work (planned Phase 7 hardening), as stated in the plan.
5. **Notifications:** push delivery is optional; without Firebase credentials notifications are recorded with status `skipped`. Payloads are minimal.
6. **Dependency correction:** `PyJWT[crypto]` is required for ES256 JWKS verification (added to `requirements.txt`).
7. **JWT verification verified:** Supabase Auth create/sign-in and JWKS ES256 verification passed with a temporary user that was deleted afterwards. `profiles` table is still missing because the migration is not applied.
8. **Frontend state during blocker:** `.env` is set to `DATA_BACKEND=memory` for local demo/tests only. Set `DATA_BACKEND=supabase` after applying the migration and creating the admin account.
9. **Existing data:** `data/needs.json` contains 30 needs total (6 per Maslow level), not 30 per level. It was preserved unchanged.
10. **Deployment note:** because pages use relative `/api` and `/ws` paths, the simplest reliable deployment is a single FastAPI HTTPS/WSS host serving pages and API. Vercel-only hosting of pages needs routing/API-base adaptation that is not implemented.

**Current status:** local implementation and automated tests are complete; live Supabase schema, RLS verification, APK build, FCM tests and deployment remain blocked as listed in the progress report.

### Database Integration Completed — 2026-12-25

- Owner supplied the PostgreSQL database password through local `.env`; connection succeeds through the shared session pooler `aws-1-eu-west-2.pooler.supabase.com:5432` (direct `db.<ref>.supabase.co` is IPv6-only and did not resolve on this machine).
- Migration `20261225000001_initial_schema.sql` was reviewed, dry-run validated and applied in one transaction. Pre-apply state: 0 tables in `public`, 0 Auth users, no application data. Fixes before apply: revoked default PUBLIC execute on helper/RPC functions, granted SELECT on `app_settings` to authenticated (admin RLS policy), added alias in `increment_need_usage`.
- Live verification: `verify_database.py` 18/18 checks (16 tables, 27 FKs, 41 indexes, 4 triggers, 13 RLS SELECT policies, 16/16 RLS enabled, grants correct).
- Initial Admin created (`admin@strokepatients.app`, role `admin`); password only in local `.env`.
- `DATA_BACKEND=supabase` is now active. Live integration test against real Supabase backend passed 96/96 checks (Auth, RBAC, caregiver isolation REST + WS + PostgREST RLS, pairing, request/reply/ask flow, persistence across fresh app instance, disabled caregiver revocation). Existing pytest suite passes 15/15; real uvicorn + Supabase smoke passes 16/16.
- Live-test patients/caregivers were removed after the run; only audit log rows from the verification were kept, alongside the Admin profile.
- Remaining blockers: Android APK build (no JDK/Android SDK), FCM verification (no Firebase service account/device), deployment (not done), browser visual/device interaction review (not done).
