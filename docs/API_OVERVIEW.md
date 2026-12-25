# API Overview

Base URL (local): `http://127.0.0.1:8000`.

Authentication:

- Admin/Caregiver: `Authorization: Bearer <supabase_access_token>`
- Patient: `X-Patient-Session: <patientToken>`
- Public: no auth

Endpoints cover health, needs, config, auth, patient pairing/session, admin, caregiver, requests, and WebSocket ticket. Full reference: `STROKE_PATIENTS_API_DOCUMENTATION.md`.
