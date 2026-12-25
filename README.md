<img width="1672" height="941" alt="image" src="https://github.com/user-attachments/assets/f5b1f955-99bb-4e2a-9868-7308497734dd" />



# Stroke Patients

**An assistive communication platform for stroke patients and their caregivers.**

Stroke Patients connects patients who have difficulty speaking or typing with their caregivers through a structured, Maslow-based needs interface, six accessible interaction methods, and real-time WebSocket communication. The platform includes a patient web application, a caregiver web application, an admin dashboard, two Android (Capacitor) shells, and a FastAPI backend backed by Supabase.

> This project is an academic final-year project (FYP). It is not a clinically validated medical device and does not provide medical diagnosis or treatment.

---

## Table of Contents

1. [Project Title](#1-project-title)
2. [Short Project Description](#2-short-project-description)
3. [Project Overview](#3-project-overview)
4. [Problem Statement](#4-problem-statement)
5. [Project Objectives](#5-project-objectives)
6. [How Stroke Patients Works](#6-how-stroke-patients-works)
7. [System Architecture](#7-system-architecture)
8. [Application Components](#8-application-components)
9. [Patient Application Features](#9-patient-application-features)
10. [Caregiver Application Features](#10-caregiver-application-features)
11. [Admin Dashboard Features](#11-admin-dashboard-features)
12. [Patient Profile System](#12-patient-profile-system)
13. [Patient Pairing and Identity System](#13-patient-pairing-and-identity-system)
14. [Maslow's Hierarchy-Based Needs Structure](#14-maslows-hierarchy-based-needs-structure)
15. [Six Interaction Methods](#15-six-interaction-methods)
16. [Request and Response Lifecycle](#16-request-and-response-lifecycle)
17. [Real-Time WebSocket Communication](#17-real-time-websocket-communication)
18. [Supabase Database Architecture](#18-supabase-database-architecture)
19. [Security and Authorization](#19-security-and-authorization)
20. [Technology Stack](#20-technology-stack)
21. [Repository Structure](#21-repository-structure)
22. [Installation and Setup](#22-installation-and-setup)
23. [Backend Configuration](#23-backend-configuration)
24. [Frontend Setup](#24-frontend-setup)
25. [Android Application Setup](#25-android-application-setup)
26. [APK Downloads](#26-apk-downloads)
27. [API Documentation](#27-api-documentation)
28. [Database Documentation](#28-database-documentation)
29. [Testing Information](#29-testing-information)
30. [Known Limitations](#30-known-limitations)
31. [Deployment Architecture](#31-deployment-architecture)
32. [Future Development Roadmap](#32-future-development-roadmap)
33. [Contributing](#33-contributing)
34. [License Information](#34-license-information)
35. [Disclaimer](#35-disclaimer)

---

## 1. Project Title

**Stroke Patients — Developing a Language Support System for Stroke Patients Using Large Language Models (LLMs) and Maslow's Model**

## 2. Short Project Description

An AI-powered language support system for stroke patients, connecting patients and caregivers through accessible interaction methods, real-time communication, and intelligent assistance.

## 3. Project Overview

Stroke Patients is a full-stack assistive communication platform. A patient who cannot speak or type easily selects a need from a structured catalog. The request is delivered in real time to an assigned caregiver. The caregiver reviews the request and replies. The patient sees the reply on their screen. The system also supports "Something Else" requests, yes/no questions, adaptive need ordering, and two languages (English and Urdu).

The platform is made of:

- A FastAPI backend serving REST and WebSocket endpoints.
- A patient web application.
- A caregiver web application.
- An admin dashboard.
- Two Android applications built with Capacitor over the web UIs.
- A Supabase project providing authentication, PostgreSQL, row-level security, and storage.

## 4. Problem Statement

Stroke can leave a patient unable to speak or type. Standard communication tools assume fluent speech and fine motor control. Caregivers need a fast, structured way to know what a patient needs. Existing tools are either too generic or too slow. Stroke Patients aims to reduce the gap between a patient's intent and a caregiver's understanding.

## 5. Project Objectives

- Give patients a structured, Maslow-based way to express needs.
- Support multiple accessible interaction methods, including touch, voice, switch, and eye gaze.
- Deliver requests to caregivers in real time.
- Let caregivers reply and ask yes/no questions.
- Manage patient profiles, pairing, and device sessions.
- Provide an admin dashboard for system management.
- Keep data secure with Supabase authentication and row-level security.

## 6. How Stroke Patients Works

1. An admin or caregiver creates a patient profile. The system generates a patient code (for example `SP-XXXXXX`).
2. A one-time pairing code or link token is issued for the patient.
3. The patient enters the pairing code in the patient app. The backend validates it and issues a device session token.
4. The patient selects a need from the Maslow-based catalog.
5. The patient app sends a WebSocket `request` event.
6. The backend validates the patient session, persists the request in Supabase, and notifies assigned caregivers.
7. The caregiver reviews the request and sends a reply.
8. The backend persists the reply and pushes it to the patient over WebSocket.
9. The patient sees the caregiver's reply on screen.

## 7. System Architecture

```mermaid
flowchart LR
    Admin[Admin Dashboard] -->|HTTPS REST| API[FastAPI Backend]
    PatientWeb[Patient Web App] -->|HTTPS REST + WSS| API
    CaregiverWeb[Caregiver Web App] -->|HTTPS REST + WSS| API
    PatientAndroid[Patient Android App] -->|WebView| PatientWeb
    CaregiverAndroid[Caregiver Android App] -->|WebView| CaregiverWeb
    API -->|Auth + DB| SupabaseAuth[Supabase Authentication]
    API -->|PostgREST| SupabaseDB[Supabase PostgreSQL]
    API -->|Storage| SupabaseStorage[Supabase Storage]
    API <-->|WebSocket| PatientWeb
    API <-->|WebSocket| CaregiverWeb
```

## 8. Application Components

| Component | Location | Description |
|---|---|---|
| Backend | `backend/` | FastAPI REST + WebSocket server |
| Patient web app | `frontend/patient.html`, `frontend/patient.js` | Patient interface |
| Caregiver web app | `frontend/caretaker.html`, `frontend/caretaker.js` | Caregiver interface |
| Admin dashboard | `frontend/admin.html`, `frontend/admin.js` | Admin interface |
| Patient Android | `mobile-patient/` | Capacitor shell over patient web UI |
| Caregiver Android | `mobile/` | Capacitor shell over caregiver web UI |
| Needs catalog | `data/needs.json` | 5 Maslow levels, 30 needs, 6 quick asks (EN/UR) |
| Supabase schema | `supabase/migrations/` | 16 tables, RLS, triggers |

## 9. Patient Application Features

- Maslow-based needs catalog (5 levels, 30 needs).
- "Something Else" request for needs outside the catalog.
- Six interaction methods (touch, voice, key/button, blink scan, eye gaze, face switch).
- Adaptive need ordering based on usage and feedback.
- Yes/No questions from caregivers.
- English and Urdu support.
- Caregiver reply display.
- Settings persistence (language, selection method, timing).
- Offline-friendly session restoration.

## 10. Caregiver Application Features

- Secure login with Supabase authentication.
- View assigned patients only.
- Receive real-time patient requests.
- Reply to requests (with optional close).
- Ask yes/no questions.
- View patient communication history.
- Create patients (if permitted).
- Manage device and session access (within permissions).

## 11. Admin Dashboard Features

- Admin authentication.
- Overview counts and recent activity.
- Caregiver management (create, edit, enable, disable).
- Patient management (create, edit, archive).
- Patient-caregiver assignments with permissions.
- Pairing code generation.
- Device revocation.
- Audit logs and notifications.
- App settings (default language, history retention).

## 12. Patient Profile System

Each patient has a permanent UUID and a human-readable code (`SP-XXXXXX`). The profile stores display name, preferred language, selection method, timing settings, face/blink/gaze parameters, sound and vibration preferences, adaptive ordering flag, notes, and status (`pending_assignment`, `active`, `suspended`, `archived`). Profiles are created by admins or permitted caregivers.

## 13. Patient Pairing and Identity System

```mermaid
flowchart TD
    A[Admin or caregiver creates patient profile] --> B[Permanent patient UUID]
    B --> C[Pairing code generated]
    C --> D[Patient app enters pairing code]
    D --> E[Backend validates pairing]
    E --> F[Device session token issued]
    F --> G[Patient app stores session]
    G --> H[Authenticated patient API and WebSocket access]
    H --> I{Session revoked?}
    I -->|Yes| J[Re-pair with new code]
    I -->|No| H
```

Pairing codes are one-time and time-limited. Device sessions can be revoked by admins or caregivers. Archived patients have all devices and sessions revoked.

## 14. Maslow's Hierarchy-Based Needs Structure

The needs catalog is organized into five levels inspired by Maslow's hierarchy of needs:

1. Physiological — Body and Comfort.
2. Safety — Safety and Support.
3. Belonging — People and Love.
4. Esteem — Respect and Choice.
5. Self-Actualization — Growth and Meaning.

The catalog contains 30 needs across the 5 levels and 6 quick-ask prompts. Each need has English and Urdu labels. The order adapts per patient based on usage and feedback.

## 15. Six Interaction Methods

1. Hover Dwell — select by hovering over a tile.
2. Voice — select by speaking a number or name.
3. Key / Button — select with a keyboard key or switch.
4. Blink Scan — scan and select with a blink.
5. Eye Gaze — select by dwelling with eye gaze.
6. Face Switch — select with a face gesture.

All methods send the same WebSocket `request` event. The selected method is stored with the request for analytics.

## 16. Request and Response Lifecycle

```mermaid
flowchart TD
    A[Patient selects a need] --> B[Patient app creates request]
    B --> C[FastAPI receives WebSocket event]
    C --> D[Backend validates patient session]
    D --> E[Request persisted in Supabase]
    E --> F[Authorized caregiver notified]
    F --> G[Caregiver reviews request]
    G --> H[Caregiver sends response]
    H --> I[Backend persists response]
    I --> J[Patient receives WebSocket response]
    J --> K[Patient UI displays caregiver response]
```

```mermaid
flowchart LR
    Created[created] --> Delivered[delivered]
    Delivered --> Answered[answered]
    Answered --> Closed[closed]
    Created --> Cancelled[cancelled]
    Delivered --> Cancelled
```

Supported request stages: `created`, `delivered`, `answered`, `closed`, `cancelled`.

## 17. Real-Time WebSocket Communication

- Clients obtain a single-use, 60-second WebSocket ticket via `POST /api/ws/ticket`.
- The WebSocket endpoint is `/ws?ticket=...`.
- Event types include `request:ack`, `request:new`, `request:update`, `settings:update`, `answer`, and `request:close`.
- The backend validates sessions on every connection and evicts connections on revocation.
- Patient and caregiver channels are separated; caregivers only receive requests for assigned patients.

## 18. Supabase Database Architecture

- 16 tables covering profiles, caregivers, patients, assignments, pairing codes, devices, sessions, requests, replies, ask events, history, notifications, FCM tokens, need usage, audit logs, and app settings.
- Row-level security enabled on all tables.
- 13 RLS policies.
- Triggers for `updated_at` on key tables.
- Functions: `is_admin`, `is_assigned_caregiver`, `increment_need_usage`, `set_updated_at`.
- Two seeded settings: `default_language` and `history_retention_days`.

See `STROKE_PATIENTS_DATABASE_SCHEMA.md` for full details.

## 19. Security and Authorization

- Admin and caregiver authentication uses Supabase Auth with JWTs.
- Patient authentication uses a device session token (`X-Patient-Session` header).
- Backend authorization checks assignments and permissions on every caregiver route.
- Unassigned patients return 404 to caregivers (no existence leak).
- RLS policies enforce data access at the database level.
- Device sessions can be revoked; archived patients are fully evicted.
- Rate limiting on pairing (5 per minute per IP).
- No secrets in the repository; credentials live in local `.env`.

```mermaid
flowchart TD
    Admin[Admin] -->|Supabase Auth JWT| Backend[FastAPI Backend]
    Caregiver[Caregiver] -->|Supabase Auth JWT| Backend
    Patient[Patient device] -->|X-Patient-Session token| Backend
    Backend -->|Assignment check| AuthZ[Authorization layer]
    AuthZ -->|Admin role| AdminAPI[Admin API]
    AuthZ -->|Caregiver + assignment| CaregiverAPI[Caregiver API]
    AuthZ -->|Patient session| PatientAPI[Patient API]
    Backend -->|RLS policies| SupabaseDB[Supabase PostgreSQL]
```

See `STROKE_PATIENTS_SECURITY_REPORT.md` for details.

## 20. Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI 0.115.6, Uvicorn, WebSockets 13.1 |
| Data validation | Pydantic 2.10.3 |
| HTTP client | httpx 0.28.1 |
| Auth tokens | PyJWT |
| Database | Supabase PostgreSQL 17, PostgREST |
| Auth | Supabase Auth |
| Frontend | HTML, CSS, JavaScript (no framework) |
| Mobile | Capacitor 7, Android (minSdk 23, targetSdk 35) |
| Push | Firebase Cloud Messaging (configured, not yet verified) |
| Testing | pytest 8.2.1, Node syntax checks |
| Deployment | Vercel (static frontend), FastAPI service |

## 21. Repository Structure

```
stroke-patient-fyp/
├── backend/          FastAPI app, routers, services, schemas
├── frontend/         Patient, caregiver, admin web apps
├── mobile/           Caregiver Android (Capacitor)
├── mobile-patient/   Patient Android (Capacitor)
├── supabase/         SQL migrations
├── tests/            pytest tests
├── scripts/          DB, admin, QA, verification scripts
├── data/             Needs catalog (needs.json)
├── docs/             Documentation hub
├── screenshots/      UI screenshots
├── STROKE_PATIENTS_*.md  Detailed technical documents
├── requirements.txt
├── vercel.json
└── README.md
```

## 22. Installation and Setup

### Prerequisites

- Python 3.12+
- Node.js (for syntax checks and Capacitor)
- A Supabase project (or use the in-memory demo backend)
- Android Studio / SDK (only for Android builds)

### Backend

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # fill in Supabase credentials
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

For the in-memory demo backend (no Supabase), set `DATA_BACKEND=memory` in `.env`.

### Frontend

The frontend is static HTML/JS/CSS. Serve it with the FastAPI backend or any static server. The backend serves `/static/*` and the HTML pages.

### Database

Apply the migration in `supabase/migrations/20261225000001_initial_schema.sql` using Supabase Dashboard or `scripts/apply_migration.py`.

## 23. Backend Configuration

Key environment variables (see `.env.example`):

- `DATA_BACKEND` — `supabase` or `memory`
- `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`
- `SUPABASE_DB_*` — direct DB credentials (for migrations only)
- `CORS_ORIGINS` — allowed origins
- `JWT_*` — if applicable

Never commit `.env`.

## 24. Frontend Setup

- Open `frontend/index.html` for the landing page.
- Patient UI: `frontend/patient.html`.
- Caregiver UI: `frontend/caretaker.html`.
- Admin UI: `frontend/admin.html`.
- The apps connect to the backend via relative `/api/*`, `/ws`, and `/static/*` paths.

## 25. Android Application Setup

Two Capacitor projects:

- `mobile-patient/` — Patient Android app.
- `mobile/` — Caregiver Android app.

Build a debug APK:

```bash
cd mobile-patient
npm install
python ../scripts/sync_mobile_web.py --api-base https://YOUR-BACKEND-HOST
npx cap sync android
cd android && gradlew.bat assembleDebug
```

Repeat for `mobile/`. The APK is produced at `android/app/build/outputs/apk/debug/app-debug.apk`.

## 26. APK Downloads

Download the verified debug APKs from the GitHub Release:

- **Patient app:** [Stroke-Patients-Patient-Android.apk](https://github.com/SHAHARYARZABI/strokepatients.webapp/releases/download/v1.0.0/Stroke-Patients-Patient-Android.apk)
- **Caregiver app:** [Stroke-Patients-Caregiver-Android.apk](https://github.com/SHAHARYARZABI/strokepatients.webapp/releases/download/v1.0.0/Stroke-Patients-Caregiver-Android.apk)

### Installation Steps

1. Download the APK to your Android device.
2. Enable "Install unknown apps" for your browser or file manager.
3. Open the APK and install it.
4. Launch the app and enter the pairing code (patient) or sign in (caregiver).

### Permission Notes

- Patient app requests: Internet, Camera, Microphone, Network state, Notifications, Wake lock.
- Caregiver app requests: Internet, Network state, Notifications, Wake lock.

### Android Application Architecture

```mermaid
flowchart LR
    PatientAndroid[Patient Android App] -->|Capacitor WebView| PatientWeb[Patient Web UI]
    CaregiverAndroid[Caregiver Android App] -->|Capacitor WebView| CaregiverWeb[Caregiver Web UI]
    PatientWeb -->|HTTPS REST + WSS| Backend[FastAPI Backend]
    CaregiverWeb -->|HTTPS REST + WSS| Backend
    Backend -->|PostgREST| SupabaseDB[Supabase PostgreSQL]
```

### Debug Build Warning

These APKs are **debug builds**. They are not signed production releases and are not distributed through Google Play. Use them for testing and evaluation only.

### Security Warning

Installing APKs from outside Google Play carries risk. Only install APKs from the official GitHub release page. Verify the SHA-256 checksums listed in the release notes.

## 27. API Documentation

Full API reference: `STROKE_PATIENTS_API_DOCUMENTATION.md`.

Base URL (local): `http://127.0.0.1:8000`. Authentication types:

- Admin/Caregiver: `Authorization: Bearer <supabase_access_token>`.
- Patient device: `X-Patient-Session: <patientToken>`.
- Public: no auth for health, needs, config, pairing, pages.

## 28. Database Documentation

Full schema: `STROKE_PATIENTS_DATABASE_SCHEMA.md`.

16 tables, all with RLS enabled, 13 policies, 27 foreign keys, 41 indexes, 4 triggers, 5 functions.

## 29. Testing Information

- Backend tests: `pytest` (18 tests passing at last verification).
- Frontend checks: `node --check` on all `frontend/*.js`.
- Live integration tests against Supabase (96 checks).
- QA report: `STROKE_PATIENTS_QA_REPORT.md`.
- Test report: `STROKE_PATIENTS_TEST_REPORT.md`.

Hardware-dependent tests (camera, microphone, speech, eye tracking, blink, face switch) require a physical Android device and are not automated.

## 30. Known Limitations

- APKs are debug builds, not production-signed.
- Firebase Cloud Messaging delivery is configured but not verified end-to-end.
- Backend hosting and HTTPS deployment are not completed; the frontend uses relative paths.
- Hardware-dependent interaction methods need on-device testing.
- No explicit open-source license is present; reuse requires permission.
- The system is an academic project, not a clinically validated medical device.

## 31. Deployment Architecture

The simplest reliable deployment is one FastAPI service (HTTPS/WSS) serving the pages, REST API, and WebSocket together. Vercel can host the static frontend if API and WebSocket routing are configured. See `STROKE_PATIENTS_DEPLOYMENT_GUIDE.md`.

## 32. Future Development Roadmap

- Production-signed Android releases.
- End-to-end FCM verification.
- HTTPS/WSS deployment.
- On-device testing of all interaction methods.
- Additional languages beyond English and Urdu.
- Clinical evaluation and user studies.
- Accessibility audits.

## 33. Contributing

This is an academic project. Contributions are not currently accepted via pull requests. For questions or feedback, contact the repository owner.

## 34. License Information

This project currently has no explicit open-source license. Reuse, modification, or distribution requires permission from the repository owner.

## 35. Disclaimer

Stroke Patients is an academic final-year project. It is not a medically certified device. It does not provide medical diagnosis, treatment, or clinically validated recommendations. Use it only as a communication aid under appropriate supervision.

---

## Additional Documentation

- `docs/ARCHITECTURE.md`
- `docs/SYSTEM_WORKFLOW.md`
- `docs/PATIENT_GUIDE.md`
- `docs/CAREGIVER_GUIDE.md`
- `docs/ADMIN_GUIDE.md`
- `docs/ANDROID_INSTALLATION.md`
- `docs/DATABASE_ARCHITECTURE.md`
- `docs/API_OVERVIEW.md`
- `docs/SECURITY.md`
- `docs/TESTING.md`
- `docs/DEPLOYMENT.md`
- `docs/KNOWN_LIMITATIONS.md`

Detailed technical documents in the repository root:

- `STROKE_PATIENTS_IMPLEMENTATION_PROGRESS.md`
- `STROKE_PATIENTS_DATABASE_SCHEMA.md`
- `STROKE_PATIENTS_API_DOCUMENTATION.md`
- `STROKE_PATIENTS_SECURITY_REPORT.md`
- `STROKE_PATIENTS_TEST_REPORT.md`
- `STROKE_PATIENTS_DEPLOYMENT_GUIDE.md`
- `STROKE_PATIENTS_FINAL_ARCHITECTURE_PLAN.md`
- `STROKE_PATIENTS_QA_REPORT.md`
- `STROKE_PATIENTS_COMPLETE_SYSTEM_AUDIT.md`
- `STROKE_PATIENTS_PATIENT_IDENTITY_ARCHITECTURE_AUDIT.md`

