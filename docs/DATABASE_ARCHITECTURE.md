# Database Architecture

Supabase PostgreSQL 17 with 16 tables, all with RLS enabled.

- Tables: profiles, caregivers, patients, patient_caregivers, patient_pairing_codes, patient_devices, device_sessions, patient_requests, request_replies, request_ask_events, communication_history, notifications, caregiver_device_tokens, patient_need_usage, audit_logs, app_settings.
- 13 RLS policies, 27 foreign keys, 41 indexes, 4 triggers, 5 functions.

Full schema: `STROKE_PATIENTS_DATABASE_SCHEMA.md`.
Migration: `supabase/migrations/20261225000001_initial_schema.sql`.
