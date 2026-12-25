# Architecture

This document summarizes the Stroke Patients architecture. For the full technical plan, see `STROKE_PATIENTS_FINAL_ARCHITECTURE_PLAN.md`.

## High-Level Components

- FastAPI backend (REST + WebSocket)
- Patient web app, caregiver web app, admin dashboard
- Patient and caregiver Android apps (Capacitor)
- Supabase (Auth, PostgreSQL, Storage)

## Diagrams

See the Mermaid diagrams in the root `README.md`:

- Complete system architecture
- Patient request workflow
- Patient identity and pairing
- Authentication and authorization
- Android application architecture
- Request lifecycle

## Key References

- `STROKE_PATIENTS_FINAL_ARCHITECTURE_PLAN.md`
- `STROKE_PATIENTS_COMPLETE_SYSTEM_AUDIT.md`
- `STROKE_PATIENTS_PATIENT_IDENTITY_ARCHITECTURE_AUDIT.md`
