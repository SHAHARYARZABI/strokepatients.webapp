# Security

- Supabase Auth for admin and caregiver.
- Device session tokens for patients.
- Assignment and permission checks on caregiver routes.
- RLS on all tables.
- Rate limiting on pairing.
- Device/session revocation and eviction.
- No secrets committed; credentials in local `.env`.

Full report: `STROKE_PATIENTS_SECURITY_REPORT.md`.
