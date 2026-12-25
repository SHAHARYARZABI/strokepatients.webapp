# STROKE PATIENTS — API DOCUMENTATION

**Base URL (local):** `http://127.0.0.1:8000`  
**Backend:** FastAPI (`backend/main.py` and `backend/routers/`)  
**Data:** Supabase PostgREST (secret key, server only) or in-memory demo repository

## 1. Authentication Types

| Caller | Header | How obtained |
|---|---|---|
| Admin / Caregiver | `Authorization: Bearer <supabase_access_token>` | Supabase Auth: `POST {SUPABASE_URL}/auth/v1/token?grant_type=password` with header `apikey: <publishable key>`, body `{email,password}`. Refresh: `grant_type=refresh_token`, body `{refresh_token}`. |
| Patient device | `X-Patient-Session: <patientToken>` | `POST /api/patient/pair` with a one-time pairing code or link token. |
| Public | none | `/api/health`, `/api/needs`, `/api/config`, `/api/patient/pair`, pages, `/static/*`. |

Errors: `{ "detail": "message" }` with `400`, `401`, `403`, `404`, `409`, `422`, `429`, `502`. Non-assigned patients return `404` for caregivers (does not reveal existence).

## 2. Public / Session

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | `{ok, providerStatus, dataBackend, pushConfigured}` |
| GET | `/api/needs` | Existing Maslow catalog (5 levels, 30 needs, 6 quick asks, EN/UR) |
| GET | `/api/config` | `{supabaseUrl, supabasePublishableKey, dataBackend, pushConfigured}` — public values only |
| GET | `/api/auth/me` | Staff only → `{id, email, displayName, role, isActive, phone, canCreatePatients, createdAt}` |
| POST | `/api/auth/logout` | Staff; clears session server-side (client must also drop tokens) |
| POST | `/api/ws/ticket` | Staff Bearer **or** `X-Patient-Session` → `{ticket, expiresIn, role}`; ticket is single-use, 60 s |
| POST | `/api/patient/pair` | Body `{code}` or `{token}`, optional `deviceLabel` → `{patientToken, expiresAt, device, patient, settings, activeAsk}`. Rate limit: 5/min/IP → `429` |
| POST | `/api/patient/session/refresh` | Patient session → `{expiresAt}` |
| GET | `/api/patient/me` | Patient session → `{patient, settings, device}` |
| GET | `/api/patient/state` | Patient session → patient-scoped sync payload (requests, activeAsk, usageCounts, orderedNeedIds, suggestions, settings, presence, providerStatus) |
| PATCH | `/api/patient/preferences` | Patient session; body any of `language, selectionMethod, faceGesture, faceThreshold, blinkLongMs, gazeDwellMs, scanSpeedSec, soundEnabled, vibrationEnabled, adaptiveOrdering` → `{settings}` |
| POST | `/api/patient/order/reset` | Patient session; clears learned ordering/feedback only (history retained) |
| GET | `/api/patient/active-ask` | Patient session → `{activeAsk}` |
| GET | `/api/state`, POST `/api/order/reset` | Legacy routes kept; now require patient session and are scoped to that patient |
| POST | `/api/requests/preview-llm` | Staff; body `{needId?, language?, isSomethingElse?}` → LLM/template message |

## 3. Admin API (`/api/admin/*`, role = admin)

| Method | Path | Body / notes |
|---|---|---|
| GET | `/api/admin/overview` | `{counts, recentAudit, recentNotifications}` |
| GET | `/api/admin/caregivers` | list with `patientCount` |
| POST | `/api/admin/caregivers` | `{email, displayName, phone?, temporaryPassword (≥8), canCreatePatients}` → creates Supabase Auth user + profile + caregiver row; `409` duplicate email |
| PATCH | `/api/admin/caregivers/{id}` | `{displayName?, phone?, canCreatePatients?}` |
| POST | `/api/admin/caregivers/{id}/disable` | bans Auth user, deactivates profile/tokens, closes WS connections |
| POST | `/api/admin/caregivers/{id}/enable` | re-enables account |
| GET | `/api/admin/patients?status=` | list with caregiver assignments |
| POST | `/api/admin/patients` | `{displayName, preferredLanguage, selectionMethod?, notes?, caregiverIds?}` → `201 {patient, assignments}`; code `SP-XXXXXX` |
| GET | `/api/admin/patients/{id}` | `{patient, assignments, devices, requests(10)}` |
| PATCH | `/api/admin/patients/{id}` | `{displayName?, preferredLanguage?, selectionMethod?, notes?}` |
| POST | `/api/admin/patients/{id}/archive` | status `archived`, revokes devices/sessions, evicts WS |
| GET | `/api/admin/patients/{id}/caregivers` | active assignments with permissions |
| POST | `/api/admin/patients/{id}/caregivers` | `{caregiverId, relationshipLabel?, permissions?}` (permissions default all true) |
| PATCH | `/api/admin/patients/{id}/caregivers/{caregiverId}` | `{permissions}` where permissions = `{canReceiveRequests, canReply, canAsk, canManageDevices}` |
| DELETE | `/api/admin/patients/{id}/caregivers/{caregiverId}` | soft remove; evicts WS subscriptions |
| POST | `/api/admin/patients/{id}/pairing-codes` | `{ttlMinutes? 1..60}` → `{code, pairToken, pairPath, expiresAt, expiresInMinutes, patientId, patientCode}` |
| GET | `/api/admin/patients/{id}/devices` | device metadata (no hashes) |
| DELETE | `/api/admin/devices/{deviceId}` | revoke device + sessions + WS |
| GET | `/api/admin/patients/{id}/requests?limit=` | serialized requests |
| GET | `/api/admin/patients/{id}/history?limit=` | communication history events |
| GET | `/api/admin/audit-logs?limit=&action=` | audit trail with actor profile |
| GET | `/api/admin/notifications?limit=` | all notifications with recipient |
| GET | `/api/admin/settings` | `app_settings` map |
| PATCH | `/api/admin/settings` | `{settings: {default_language?: "en"|"ur", history_retention_days?: 1..3650}}` |

## 4. Caregiver API (`/api/caregiver/*`, role = caregiver)

Every `{patientId}` route first checks an active assignment; unassigned → `404`; missing permission → `403`.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/caregiver/patients` | assigned only, with permissions |
| POST | `/api/caregiver/patients` | `{displayName, preferredLanguage, selectionMethod?, notes?}`; auto-assigned to creator; requires `canCreatePatients` |
| GET | `/api/caregiver/patients/{pid}` | `{patient, permissions, devices, requests(10)}` |
| PATCH | `/api/caregiver/patients/{pid}` | profile fields only |
| GET | `/api/caregiver/patients/{pid}/state` | sync payload |
| GET | `/api/caregiver/patients/{pid}/requests?limit=` | requests |
| GET | `/api/caregiver/patients/{pid}/settings` | patient settings |
| GET | `/api/caregiver/patients/{pid}/history?limit=` | history |
| POST | `/api/caregiver/patients/{pid}/requests/{rid}/replies` | `{replyText, closeRequest?}`; requires `canReply` |
| POST | `/api/caregiver/patients/{pid}/ask` | `{question, language, requestId?}`; requires `canAsk` |
| POST | `/api/caregiver/patients/{pid}/pairing-codes` | requires `canManageDevices` |
| GET | `/api/caregiver/patients/{pid}/devices` | device metadata |
| DELETE | `/api/caregiver/devices/{deviceId}` | requires `canManageDevices` on that patient |
| POST | `/api/caregiver/device-tokens` | `{token, platform}` (FCM token registration/refresh) |
| DELETE | `/api/caregiver/device-tokens/{tokenId}` | deactivate own token |
| GET | `/api/caregiver/notifications?limit=` | own notification history |

## 5. WebSocket Protocol (`/ws`)

**Connect:** `ws(s)://<host>/ws?ticket=<ticket>` — ticket from `POST /api/ws/ticket`. Invalid/missing ticket → close code `4401`. Staff tickets carry `role` + `profile_id`; patient tickets carry `patient_id`, `device_id`, `session_id`. Client-sent `role` is ignored.

**Server on connect:** patient receives a scoped `sync` payload; staff receives `{"type":"connected","role":"caregiver|admin"}`.

**Client → server**

| Type | Caller | Payload | Notes |
|---|---|---|---|
| `join` | any | `{}` | Patient gets fresh `sync`; staff gets `connected` |
| `subscribe` | caregiver/admin | `{patientId}` | Authorization checked; replies with patient-scoped `sync`; presence broadcast |
| `unsubscribe` | staff | `{patientId}` | leaves room |
| `request` | patient | `{needId?, level, isSomethingElse?, language, selectionMethod?}` | Persists request + history + usage, sends push/notification rows, replies with `request:ack`, broadcasts `request:new` to that patient's room only |
| `answer` | patient | `{askId?, requestId?, value: "yes"|"no"}` | Only own unanswered ask; broadcasts `answer:new` |
| `request:feedback` | patient | `{requestId, feedback: "helpful"|"needs_edit"|null}` | Own request only |
| `settings:update` | patient | `{settings: {...}}` | Validated; broadcasts `settings:update` to room |
| `order:reset` | patient | `{}` | Clears learned usage; broadcasts `order:reset` |
| `ask` | caregiver/admin | `{patientId, question, language, requestId?}` | Requires `canAsk`; persists; broadcasts `ask:new` |
| `reply` | caregiver/admin | `{requestId, replyText, closeRequest?}` | Requires `canReply` on the request's patient; persists; broadcasts `reply:new` |
| `request:close` | caregiver/admin | `{requestId}` | Requires `canReply`; broadcasts `request:update` |
| `ping` | any | `{}` | → `pong` |

**Server → client**

| Type | Payload |
|---|---|
| `sync` | `{type, patient, requests, activeAsk, usageCounts, orderedNeedIds, suggestions, presence, providerStatus, settings, historyCount, totalHistoryLimit}` (patients/staff after subscribe) |
| `request:new` | `{type, request, usageCounts, orderedNeedIds, suggestions, historyCount}` |
| `request:ack` | `{type, requestId, stage}` |
| `reply:new` | `{type, request, replyText, timestamp}` |
| `reply:ack` | `{type, requestId}` |
| `ask:new` | `{type, ask, request}` |
| `ask:ack` | `{type, askId}` |
| `answer:new` | `{type, ask, request}` |
| `answer:ack` | `{type, askId}` |
| `request:update` | `{type, request, suggestions}` |
| `settings:update` | `{type, settings}` |
| `order:reset` | `{type, usageCounts, orderedNeedIds, suggestions, requests, historyCount}` |
| `presence` | `{type, presence: {patientCount, caretakerCount, setupCount}}` (room only) |
| `access:revoked` | `{type, message}` then the connection is closed for revoked access |
| `error` | `{type, message}` |

**Request object (serialized):** `{id, patientId, type, needId, level, needName:{en,ur}, urgency, isSomethingElse, language, selectionMethod, message, source, latencyMs, fallbackReason, stage, timestamp, hourOfDay, replies, replySent, askPrompt, feedback}` — compatible with the existing caretaker/patient rendering code.

## 6. Security Notes

- Authorization is always derived from the verified token/session, never from body/query IDs alone.
- Patient room key is `patient:{patientId}` internally; no broadcast to all connections exists.
- Secrets never appear in API responses. `/api/config` returns only the Supabase URL and publishable key.
- The secret key is used only server-side for PostgREST/Auth Admin calls.
