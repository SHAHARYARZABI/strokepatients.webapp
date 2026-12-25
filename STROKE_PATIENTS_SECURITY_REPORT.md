# STROKE PATIENTS — SECURITY REPORT

**Date:** 2026-12-25  
**Scope:** Implemented architecture (FastAPI + Supabase Data/Auth + patient web + admin web + caregiver web/Capacitor shell)  
**Status:** Database migration is applied and verified (18/18 DB/RLS checks). FastAPI authorization, live Supabase persistence, live PostgREST RLS with real signed-in user JWTs, and caregiver disable/assignment-removal were tested against the real database (96/96 live integration checks). Not verified: Android APK, FCM delivery, production HTTPS deployment, browser visual/XSS review.

## 1. Verified Controls

| Control | Status | Evidence |
|---|---|---|
| Supabase Auth reachable and working | **VERIFIED** | Temporary user: Auth Admin create → password sign-in with publishable key → access token accepted. Temporary user then deleted. |
| JWKS JWT verification (ES256) | **VERIFIED** | `scripts/verify_supabase_auth.py`: token verified with project JWKS; `sub`, `aud=authenticated`, `iss=https://<ref>.supabase.co/auth/v1` matched. |
| Secret key stays server-side | **VERIFIED** | Secret scan over `frontend/`, `mobile/`, `backend/`, `scripts/`, `tests/` returned no match. `.env` is gitignored; `.env.example` has names only; `/api/config` returns only URL + publishable key. |
| Old global broadcast removed | **VERIFIED (code + tests)** | `ConnectionManager` now has room-scoped send only; grep of `backend/` shows no broadcast-to-all. Tests confirm unassigned caregivers receive nothing. |
| No authentication bypass on REST | **VERIFIED (tests)** | Unauthenticated admin/caregiver/state/preview routes return 401; caregiver on admin route returns 403. |
| Patient-level isolation in API/WS | **VERIFIED (tests)** | Caregiver B gets 404 for A's patient on all tested routes and receives WS error on subscribe/reply. |
| Pairing security | **VERIFIED (tests)** | Wrong/expired/reused codes rejected; patient ID alone rejected; rate limit 5/min/IP; revoked device kills session; archived patient cannot pair. |
| Role escalation blocked | **VERIFIED (tests)** | Caregiver cannot create caregivers, read audit logs, change settings. No public sign-up UI; `profiles.role` is never client-writable (no client INSERT/UPDATE grants or policies). |
| Session/account revocation | **VERIFIED (tests, memory)** | Disabled caregiver profile `is_active=false`, device tokens deactivated, tokens banned via Auth Admin in Supabase repository; WS connections closed. Revoked assignment evicts room subscription. |
| Audit logging | **VERIFIED (tests)** | Patient create, caregiver create/disable, assignment add/update/remove, pairing create, device pair/revoke, settings update write `audit_logs` rows (and admin API returns them). |
| Existing LLM safety controls preserved | **VERIFIED (code)** | Server-only API key, 6-second timeout, blocked medical terms, length limits, template fallback unchanged. |
| Secret `Authorization` handling corrected | **VERIFIED** | Secret key is sent on the `apikey` header only; publishable key only for Auth sign-in. |
| PostgreSQL connection configured securely | **VERIFIED** | Credentials stored only in local `.env` (gitignored); DB password/secret not found in code, frontend, mobile, logs or tests; direct IPv6-only host unavailable, session pooler in eu-west-2 used. |
| Migration applied and reviewed | **VERIFIED** | Dry-run (execute + rollback) then single-transaction apply on 2026-12-25; no destructive statements; pre-apply `public` had 0 tables and 0 Auth users. |
| RLS enabled on all tables + policies | **VERIFIED LIVE** | 16/16 tables have RLS enabled; 13 SELECT-only policies for `authenticated`; 0 write policies. |
| RLS behavior via PostgREST with anon key | **VERIFIED LIVE** | anon read → 401; no table grants; RPC denied. |
| RLS caregiver isolation with real JWTs | **VERIFIED LIVE** | Caregiver sees only assigned patient, own profile, assigned requests/history; cannot read other patients, audit logs, settings, server-only tables; results reflect assignment removal immediately. |
| RLS admin read scope with real JWT | **VERIFIED LIVE** | Admin JWT reads all patients, profiles, settings and audit logs; direct writes still denied (403). |
| RLS prevents client writes / RPC abuse | **VERIFIED LIVE** | INSERT/UPDATE/DELETE on patients/requests → 403 for caregiver and admin; `increment_need_usage` RPC → 401/403 for anon, caregiver and admin; default PUBLIC execute revoked in migration. |
| Live disabled-caregiver revocation | **VERIFIED LIVE** | Disabled caregiver gets 403 on API, cannot sign in (Auth ban), and existing tokens are rejected; re-enable works. |
| Live admin account | **VERIFIED LIVE** | Admin `admin@strokepatients.app` signs in through Supabase Auth; password stored only in local `.env` (24 chars, generated). |

## 2. Threat Review

| Area | Threat | Control implemented | Test / status |
|---|---|---|---|
| Authentication | Stolen staff password | Supabase Auth password policy; Admin can disable; ban via Auth Admin; session refresh | Auth flow **VERIFIED**; disable logic tested in memory; live ban **NOT TESTED** (no schema/admin) |
| Authorization | Caregiver guesses patient UUID | Active-assignment check in every caregiver route and WS subscribe/action; 404 on failure | **PASS (live)** |
| Patient isolation | WS event leaks across patients | Room keyed by patient; only the patient's device and authorized subscribed staff receive events | **PASS (live)** |
| Admin scope | Caregiver calls admin API | `require_admin` role dependency from verified JWT + active profile | **PASS (tests)** |
| WebSocket auth | Token/ticket replay or forgery | Single-use 60-second ticket, bound to role/profile or patient/device; client `role` ignored; device status re-checked on connect | **PASS (code + tests for invalid/missing ticket)** |
| Device pairing | Brute-force 6-char code | 33^6 (~1.29B) space, 15-min default expiry, single use, 5 attempts/min/IP, hashes only stored | **PASS (tests for expiry/reuse/rate limit)** |
| Device theft | Access from stolen tablet | Revocable device, revocable sessions, 30-day opaque token, admin/caregiver revocation | **PASS (tests, memory)** |
| Input validation | Malformed/oversized payloads | Pydantic schemas for REST; WS field validation and length caps; DB CHECK constraints (when applied) | **PASS (API); WS validation code reviewed** |
| Prompt/LLM safety | Unsafe or medical output | Existing blocked-term filter, length 6–220, 6 s timeout, template fallback; no diagnosis claims | **Preserved (code)** |
| Push security | PHI on lock screen | Minimal title/body ("New request from <name>"), IDs in data payload; full message fetched over authenticated API | **Implemented; untested (no Firebase creds)** |
| Secrets | Service key leakage | Server-only env; `.env` ignored; secret scan PASS; Vercel/mobile never receive it | **PASS (scan)** |
| RLS | Direct PostgREST access with publishable/anon key | No anon grants; authenticated SELECT-only policies; no client write grants; service_role bypasses RLS by design | **PASS (live PostgREST with real JWTs)** |
| Rate limiting | LLM/API abuse | Pairing route rate-limited; login limits depend on Supabase Auth; WS/other REST limits not implemented | **PARTIAL** |
| Session revocation | Disabled caregiver stays connected | WS eviction + profile check; 1-hour Supabase JWT TTL with refresh; revoked access checked on each WS action | **PASS (live API disable + sign-in block) / WS eviction PASS (local tests)** |
| Audit logs | Untraceable admin actions | Append-only audit table; server-only inserts; admin read-only | **PASS (live)** |
| Transport | Eavesdropping | Production requires HTTPS/WSS + CORS allowlist; no production deployment done | **NOT TESTED** |
| Backup/recovery | Data loss | Supabase backups (plan dependent); restore procedure documented | **NOT TESTED** |
| XSS | Token theft from localStorage | No inline user HTML in new pages (all dynamic values escaped); tokens in localStorage remain an XSS risk | **Code reviewed; no browser XSS scan** |

## 3. RLS Design Summary

- RLS enabled on all 16 tables.
- `authenticated` receives SELECT only on tables with policies (profiles, caregivers, patients, assignments, devices, requests, replies, asks, history, notifications, tokens, audit, settings depending on role/assignment).
- `anon` receives no table grants.
- No INSERT/UPDATE/DELETE policies or grants for browser roles — all writes go through FastAPI (`service_role` secret key) after checks.
- Helper functions `is_admin()` and `is_assigned_caregiver(uuid)` are `security definer` with `set search_path = ''`.
- `patient_pairing_codes`, `device_sessions`, `patient_need_usage` have no browser access at all.
- **Caveat:** the backend uses the secret key, which bypasses RLS. Therefore FastAPI checks are the primary control today; RLS protects against accidental future direct client access.

## 4. Known Gaps / Recommended Hardening

1. Add rate limiting for WS messages, login proxy, and general REST (pairing is limited today).
2. Complete Android APK, FCM, HTTPS deployment and browser/device review; those parts are not verified yet.
3. Add security headers (CSP, HSTS, X-Content-Type-Options) at the hosting/proxy layer.
4. Add MFA for admin accounts and a password reset flow through Supabase Auth.
5. Move staff/patient tokens out of localStorage where possible (Capacitor secure storage plugin) — web currently relies on XSS-safe rendering.
6. Implement multi-instance shared pub/sub before running more than one backend worker; WS tickets and rooms are process-local.
7. Configure Firebase and test push payload handling on a physical device; redact patient names if policy requires.
8. Add retention/purge job for archived records per owner policy.
9. Run dependency and container scanning in CI.
10. No clinical certification, medical validation, hospital approval or regulatory compliance is claimed.
