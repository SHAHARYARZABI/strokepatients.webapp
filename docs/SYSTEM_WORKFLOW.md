# System Workflow

End-to-end flow:

1. Admin or caregiver creates a patient profile.
2. A pairing code is generated.
3. Patient enters the code and receives a device session token.
4. Patient selects a need (or "Something Else").
5. Request is sent over WebSocket and persisted in Supabase.
6. Assigned caregivers are notified in real time.
7. Caregiver replies; reply is persisted and pushed to patient.
8. Request moves through stages: created -> delivered -> answered -> closed.

See `README.md` section 16 and `STROKE_PATIENTS_IMPLEMENTATION_PROGRESS.md`.
