# STROKE PATIENTS — DATABASE SCHEMA

**Migration file:** `supabase/migrations/20261225000001_initial_schema.sql`  
**Target:** Supabase PostgreSQL 17 project `kccnapwekzrmuqldsbjs`  
**Applied status:** **APPLIED — 2026-12-25** with `python scripts/apply_migration.py --apply` (one transaction through the shared session pooler `aws-1-eu-west-2.pooler.supabase.com:5432`). Verified with `python scripts/verify_database.py`: **18/18 checks passed**. Live object counts: 16 tables, 16 with RLS enabled, 13 policies, 27 foreign keys, 41 indexes (18 custom), 4 triggers, 5 functions in `public` (4 application + Supabase `rls_auto_enable`), 2 identity sequences, 2 seeded settings.

## 1. Apply / Re-verify

This project is already migrated. Commands used:

1. Review state: `python scripts/db_review.py` (read-only).
2. Dry run (execute + rollback): `python scripts/apply_migration.py --dry-run`.
3. Apply (single transaction, refuses unexpected tables): `python scripts/apply_migration.py --apply`.
4. Verify objects, grants and RLS: `python scripts/verify_database.py`.
5. Bootstrap admin (once): `python scripts/create_admin.py`.

Direct PostgreSQL credentials live only in local `.env` (`SUPABASE_DB_HOST`, `SUPABASE_DB_PORT`, `SUPABASE_DB_USER`, `SUPABASE_DB_NAME`, `SUPABASE_DB_PASSWORD`). The direct host `db.<ref>.supabase.co` is IPv6-only and did not resolve on this machine; the session pooler in eu-west-2 was used. The backend runtime does not use these database credentials; it uses PostgREST/Auth with the server-only secret key.

For a fresh environment, the same migration file can be run in Supabase Dashboard → SQL Editor or through `apply_migration.py`. It is safe to re-run: tables use `if not exists`, policies/triggers are dropped-if-exists then recreated, functions use `create or replace`, and settings use `on conflict do nothing`.

### Changes made after review, before applying

- Revoked default `PUBLIC` execute on `increment_need_usage`, `is_admin`, `is_assigned_caregiver` and `set_updated_at`; granted execute only to `authenticated` (RLS helpers) and `service_role` (usage RPC). This closes direct RPC abuse through PostgREST.
- Added `SELECT` grant on `app_settings` to `authenticated` so the admin-only RLS policy works as documented; writes remain impossible.
- Added alias `pnu` in `increment_need_usage` for its `ON CONFLICT DO UPDATE` expression.
- Pre-apply state had 0 tables in `public` and 0 Auth users, so no existing application data was affected by `REVOKE` statements.

## 2. Tables (16)

| # | Table | Purpose | PK | Foreign keys | Key columns / constraints |
|---|---|---|---|---|---|
| 1 | `profiles` | Admin/caregiver account mirror of `auth.users` | `id uuid` | `id → auth.users(id) on delete cascade` | email unique, display_name, role `admin|caregiver`, is_active, timestamps |
| 2 | `caregivers` | Caregiver flags/phone (1:1 with profile) | `id uuid` | `id → profiles(id)` | phone, can_create_patients, is_active, created_at |
| 3 | `patients` | Patient profile and communication preferences | `id uuid` | `created_by → profiles(id)` | `patient_code` unique `^SP-[A-Z0-9]{6}$`, display_name, language, selection method, face/scan/dwell/sound/vibration/adaptive prefs, notes ≤500, status `pending_assignment|active|suspended|archived`, timestamps |
| 4 | `patient_caregivers` | Patient–caregiver assignment with permissions | `id uuid` | patient_id, caregiver_id → caregivers(id), assigned_by → profiles(id) | permission flags (receive/reply/ask/manage_devices), is_active, assigned_at, removed_at; unique active pair |
| 5 | `patient_pairing_codes` | One-time pairing codes and tokens | `id uuid` | patient_id, created_by | code_hash unique, token_hash unique, expires_at, used_at, created_at (server only) |
| 6 | `patient_devices` | Registered patient devices | `id uuid` | patient_id | device_label, device_token_hash, status `active|revoked`, last_seen_at, revoked_at |
| 7 | `device_sessions` | Patient device sessions | `id uuid` | patient_device_id | session_token_hash unique, expires_at, last_seen_at, revoked_at, user_agent |
| 8 | `patient_requests` | Each need request / "Something Else" | `id uuid` | patient_id, created_by_device_id | need_id, level, need_name_en/ur, is_something_else, urgency, message_text ≤500, language, selection_method, source, latency_ms, fallback_reason, feedback, stage `created|delivered|answered|closed|cancelled`, timestamps |
| 9 | `request_replies` | Caregiver replies | `id uuid` | request_id, patient_id, caregiver_id | reply_text ≤220, created_at |
| 10 | `request_ask_events` | Yes/No questions and answers | `id uuid` | request_id (nullable), patient_id, asked_by → profiles | question ≤220, language, answer `yes|no|null`, created_at, answered_at |
| 11 | `communication_history` | Append-only event ledger | `id bigint identity` | patient_id, request_id (nullable), actor_id | actor_type `patient|caregiver|admin|system`, event_type, payload jsonb, created_at |
| 12 | `notifications` | Notification history/queue per recipient | `id uuid` | recipient_profile_id, patient_id, request_id | title, body, data jsonb, status `pending|sent|delivered|failed|skipped|opened`, dedupe_key unique, fcm_message_id, sent_at, opened_at |
| 13 | `caregiver_device_tokens` | FCM tokens | `id uuid` | profile_id | platform `android|web`, fcm_token unique, is_active, last_seen_at |
| 14 | `patient_need_usage` | Per-patient adaptive ordering + feedback bonus | `(patient_id, need_id)` | patient_id | usage_count ≥0, feedback_bonus numeric(5,2), updated_at |
| 15 | `audit_logs` | Immutable admin/system audit trail | `id bigint identity` | actor_profile_id (nullable) | actor_role, action, entity_type, entity_id, metadata jsonb, created_at |
| 16 | `app_settings` | Non-secret system settings | `key text` | updated_by | value jsonb, updated_at; seeded: default_language `"en"`, history_retention_days `365` |

Timestamps use `timestamptz` (UTC). `updated_at` triggers exist on `profiles`, `patients`, `patient_requests`, `app_settings`.

## 3. ER Diagram (implemented schema)

```mermaid
erDiagram
    PROFILES ||--o| CAREGIVERS : "is a"
    PROFILES ||--o{ PATIENTS : "creates"
    PROFILES ||--o{ PATIENT_CAREGIVERS : "assigned by"
    CAREGIVERS ||--o{ PATIENT_CAREGIVERS : "has"
    PATIENTS ||--o{ PATIENT_CAREGIVERS : "has"
    PATIENTS ||--o{ PATIENT_PAIRING_CODES : "issued"
    PATIENTS ||--o{ PATIENT_DEVICES : "paired"
    PATIENT_DEVICES ||--o{ DEVICE_SESSIONS : "sessions"
    PATIENTS ||--o{ PATIENT_REQUESTS : "creates"
    PATIENT_DEVICES ||--o{ PATIENT_REQUESTS : "created by"
    PATIENT_REQUESTS ||--o{ REQUEST_REPLIES : "receives"
    PATIENTS ||--o{ REQUEST_REPLIES : "context"
    CAREGIVERS ||--o{ REQUEST_REPLIES : "authors"
    PATIENT_REQUESTS ||--o{ REQUEST_ASK_EVENTS : "may have"
    PATIENTS ||--o{ REQUEST_ASK_EVENTS : "subject"
    PROFILES ||--o{ REQUEST_ASK_EVENTS : "asks"
    PATIENTS ||--o{ COMMUNICATION_HISTORY : "has"
    PATIENT_REQUESTS ||--o{ COMMUNICATION_HISTORY : "events"
    PATIENTS ||--o{ NOTIFICATIONS : "generates"
    PATIENT_REQUESTS ||--o{ NOTIFICATIONS : "triggers"
    PROFILES ||--o{ NOTIFICATIONS : "receives"
    PROFILES ||--o{ CAREGIVER_DEVICE_TOKENS : "owns"
    PATIENTS ||--o{ PATIENT_NEED_USAGE : "learns"
    PROFILES ||--o{ AUDIT_LOGS : "performs"
    PROFILES ||--o{ APP_SETTINGS : "updates"
```

## 4. Indexes and Uniqueness

- Unique active assignment: `patient_caregivers (patient_id, caregiver_id) WHERE is_active`.
- Assignment lookup: `patient_caregivers (caregiver_id) WHERE is_active`.
- Requests: `(patient_id, created_at DESC)`; open requests partial index `(patient_id, stage) WHERE stage IN ('created','delivered')`.
- Replies: `(request_id, created_at DESC)`, `(patient_id, created_at DESC)`.
- Ask events: `(patient_id, created_at DESC)`, `(request_id, created_at DESC)`.
- History: `(patient_id, created_at DESC)`, `(request_id)`.
- Notifications: `(recipient_profile_id, created_at DESC)`, `(patient_id, created_at DESC)`, unique `dedupe_key`.
- Device tokens: `(profile_id) WHERE is_active`, unique `fcm_token`.
- Devices: `(patient_id, status)`.
- Pairing: `(patient_id, expires_at DESC)`, unique `code_hash`, unique `token_hash`.
- Audit: `(created_at DESC)`, `(actor_profile_id, created_at DESC)`.

## 5. Row Level Security

RLS is enabled on all 16 tables. FastAPI uses the secret key (`service_role`, bypasses RLS) and performs authorization itself. Browser/mobile clients hold only the publishable key and use it only for Supabase Auth sign-in; no table grants are given to `anon`.

| Table | `authenticated` SELECT policy | Client write grants |
|---|---|---|
| `profiles` | own id OR `is_admin()` | none |
| `caregivers` | own id OR `is_admin()` | none |
| `patients` | `is_admin()` OR `is_assigned_caregiver(id)` | none |
| `patient_caregivers` | `is_admin()` OR own `caregiver_id` | none |
| `patient_devices` | `is_admin()` OR assigned caregiver | none |
| `patient_requests`, `request_replies`, `request_ask_events`, `communication_history` | `is_admin()` OR assigned caregiver | none |
| `notifications` | own `recipient_profile_id` OR `is_admin()` | none |
| `caregiver_device_tokens` | own `profile_id` OR `is_admin()` | none |
| `audit_logs`, `app_settings` | `is_admin()` | none |
| `patient_pairing_codes`, `device_sessions`, `patient_need_usage` | no authenticated policy | none |

Helper functions: `public.is_admin()`, `public.is_assigned_caregiver(uuid)` (security definer, fixed search path). `authenticated` has SELECT only on the 13 allowed tables (including `app_settings`); `anon` has no table/sequence privileges and no function execute; `service_role` has full table/sequence privileges and execute on `increment_need_usage`.

**Live RLS verification (2026-12-25, PostgREST with real Supabase user JWTs):** anon read of `patients` → 401; caregiver A saw only the assigned patient, not an unassigned patient; caregiver B saw neither patient (including after an assignment was removed); admin saw all patients, settings, audit logs and profiles; a caregiver read only their own profile; server-only tables (`patient_pairing_codes`, `device_sessions`, `patient_need_usage`) → 403; direct INSERT/UPDATE/DELETE on patients/requests → 403; `increment_need_usage` RPC → 401/403 for anon, authenticated caregiver and authenticated admin. Full results are in `STROKE_PATIENTS_TEST_REPORT.md`.

## 6. RPC and Data Integrity

- `public.increment_need_usage(p_patient uuid, p_need text)` — atomic usage upsert; execute granted to `service_role` only.
- CHECK constraints validate enums, lengths, language codes, selection methods, scan speeds and thresholds.
- No clinical/medical fields exist. `notes` is a short non-medical communication note.
- No hard deletes are used for patients/assignments; archive and soft-remove retain history.

## 7. Test Data

No seed or demo data is inserted by the migration. Only `app_settings` defaults are seeded. Test users created by tests live in the in-memory repository and never touch Supabase.
