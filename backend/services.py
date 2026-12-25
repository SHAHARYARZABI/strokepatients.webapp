"""Domain services shared by REST routers and the WebSocket endpoint."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from backend.domain import assignment_public, patient_public, serialize_request, settings_from_patient
from backend.security import normalize_code, random_code, random_token, sha256_hex

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PROFILE_FIELD_MAP = {
    "displayName": "display_name",
    "preferredLanguage": "preferred_language",
    "selectionMethod": "selection_method",
    "notes": "notes",
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def device_public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row.get("id"),
        "patientId": row.get("patient_id"),
        "deviceLabel": row.get("device_label"),
        "status": row.get("status"),
        "lastSeenAt": row.get("last_seen_at"),
        "revokedAt": row.get("revoked_at"),
        "createdAt": row.get("created_at"),
    }


def audit_public(row: Dict[str, Any]) -> Dict[str, Any]:
    actor = row.get("profiles") or {}
    return {
        "id": row.get("id"),
        "actorProfileId": row.get("actor_profile_id"),
        "actorName": actor.get("display_name"),
        "actorEmail": actor.get("email"),
        "actorRole": row.get("actor_role"),
        "action": row.get("action"),
        "entityType": row.get("entity_type"),
        "entityId": row.get("entity_id"),
        "metadata": row.get("metadata") or {},
        "createdAt": row.get("created_at"),
    }


def request_list_payload(repo, catalog, patient_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    rows = repo.list_requests(patient_id, limit)
    ids = [r["id"] for r in rows]
    replies = repo.list_replies(ids)
    asks = repo.list_asks_for_requests(ids)
    return [serialize_request(r, catalog, replies, asks) for r in rows]


def create_patient_for_actor(request, profile: Dict[str, Any], payload) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    is_admin = profile.get("role") == "admin"
    fields = {
        "display_name": payload.displayName.strip(),
        "preferred_language": payload.preferredLanguage,
        "selection_method": payload.selectionMethod,
        "notes": payload.notes,
    }
    if not fields["display_name"]:
        raise HTTPException(status_code=422, detail="displayName is required")
    if not is_admin:
        if not profile.get("can_create_patients", True):
            raise HTTPException(status_code=403, detail="Caregiver is not allowed to create patients")
    else:
        for cid in payload.caregiverIds:
            cg = repo.get_profile(cid)
            if not cg or cg.get("role") != "caregiver" or not cg.get("is_active"):
                raise HTTPException(status_code=422, detail="Invalid caregiverId in caregiverIds")
    patient = repo.create_patient(fields, profile["id"], auto_assign=not is_admin)
    assignments: List[Dict[str, Any]] = []
    if is_admin:
        for cid in payload.caregiverIds:
            repo.assign_caregiver(patient["id"], cid, {}, profile["id"])
            repo.write_audit(
                profile["id"], profile["role"], "assignment.create", "patient_caregiver", patient["id"],
                {"patientId": patient["id"], "caregiverId": cid},
            )
    repo.write_audit(
        profile["id"], profile["role"], "patient.create", "patient", patient["id"],
        {"patientCode": patient["patient_code"], "source": profile["role"]},
    )
    assignments = [assignment_public(a) for a in repo.list_assignments(patient["id"])]
    return {"patient": patient_public(patient, include_settings=True), "assignments": assignments}


def generate_pairing(request, patient_id: str, actor_id: str, ttl_minutes: Optional[int]) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    patient = repo.get_patient(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    if patient.get("status") in ("suspended", "archived"):
        raise HTTPException(status_code=409, detail="Patient profile is not active")
    ttl = ttl_minutes or state.settings.pairing_ttl_min
    ttl = max(1, min(60, int(ttl)))
    code = random_code(6)
    token = random_token(24)
    expires = now_utc() + timedelta(minutes=ttl)
    repo.create_pairing(patient_id, actor_id, sha256_hex(code), sha256_hex(token), iso(expires))
    repo.write_audit(actor_id, "system", "pairing.create", "patient", patient_id, {"expiresAt": iso(expires)})
    return {
        "code": code,
        "pairToken": token,
        "pairPath": f"/patient?pair={token}",
        "expiresAt": iso(expires),
        "expiresInMinutes": ttl,
        "patientId": patient_id,
        "patientCode": patient.get("patient_code"),
    }


def pair_device(request, payload) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    settings = state.settings
    pairing = None
    if payload.token:
        pairing = repo.get_pairing(token_hash=sha256_hex(payload.token.strip()))
    elif payload.code:
        code = normalize_code(payload.code)
        if len(code) == 6:
            pairing = repo.get_pairing(code_hash=sha256_hex(code))
    if not pairing:
        raise HTTPException(status_code=400, detail="Invalid or expired pairing code")
    patient = repo.get_patient(pairing["patient_id"])
    if not patient or patient.get("status") in ("suspended", "archived"):
        raise HTTPException(status_code=400, detail="Patient profile is not active")
    if not repo.mark_pairing_used(pairing["id"]):
        raise HTTPException(status_code=400, detail="Pairing code already used")
    session_token = random_token(32)
    expires = now_utc() + timedelta(days=settings.patient_session_days)
    device_label = (payload.deviceLabel or "Patient device").strip()[:80] or "Patient device"
    created = repo.create_device_with_session(
        patient["id"], device_label, None, sha256_hex(session_token), iso(expires)
    )
    if patient.get("status") == "pending_assignment":
        patient = repo.update_patient(patient["id"], {"status": "active"}) or patient
    repo.write_audit(
        None, "patient", "device.pair", "patient_device", created["device"]["id"],
        {"patientId": patient["id"], "deviceLabel": device_label},
    )
    from backend.domain import ask_public

    return {
        "patientToken": session_token,
        "expiresAt": iso(expires),
        "device": {"id": created["device"]["id"], "deviceLabel": device_label},
        "patient": patient_public(patient),
        "settings": settings_from_patient(patient),
        "activeAsk": ask_public(repo.get_active_ask(patient["id"])),
    }


def notify_new_request(state, patient: Dict[str, Any], request_row: Dict[str, Any]) -> int:
    """Create notification rows for assigned caregivers and send minimal FCM push."""
    repo = state.repo
    links = [l for l in repo.list_assignments(patient["id"]) if l.get("can_receive_requests")]
    if not links:
        return 0
    urgent = request_row.get("urgency") == "urgent"
    title = "Urgent patient request" if urgent else "New patient request"
    body = f"New request from {patient.get('display_name') or 'a patient'}"
    rows = [
        {
            "recipient_profile_id": link["caregiver_id"],
            "patient_id": patient["id"],
            "request_id": request_row["id"],
            "title": title,
            "body": body,
            "data": {
                "requestId": request_row["id"],
                "patientId": patient["id"],
                "patientCode": patient.get("patient_code"),
                "urgency": request_row.get("urgency"),
            },
            "dedupe_key": f"request:{request_row['id']}:caregiver:{link['caregiver_id']}",
            "status": "pending",
        }
        for link in links
    ]
    inserted = repo.insert_notifications(rows)
    tokens = repo.get_caregiver_tokens([l["caregiver_id"] for l in links])
    push = state.push
    if not push.configured or not tokens:
        for n in inserted:
            repo.update_notification(n["id"], {"status": "skipped"})
        return len(inserted)
    results = push.send_to_tokens(
        tokens,
        title,
        body,
        {
            "requestId": request_row["id"],
            "patientId": patient["id"],
            "patientCode": patient.get("patient_code"),
            "urgency": request_row.get("urgency"),
        },
        urgent=urgent,
    ) or []
    by_profile: Dict[str, List[Dict[str, Any]]] = {}
    for res in results:
        row = res["tokenRow"]
        by_profile.setdefault(row["profile_id"], []).append(res)
        if res.get("invalidToken"):
            repo.deactivate_token_by_value(row["fcm_token"])
    for n in inserted:
        res_list = by_profile.get(n["recipient_profile_id"]) or []
        ok = next((r for r in res_list if r.get("ok")), None)
        if ok:
            repo.update_notification(
                n["id"], {"status": "sent", "sent_at": iso(now_utc()), "fcm_message_id": ok.get("messageId")}
            )
        elif res_list:
            repo.update_notification(n["id"], {"status": "failed"})
        else:
            repo.update_notification(n["id"], {"status": "skipped"})
    return len(inserted)


async def revoke_websocket_access(state, patient_id: str, caregiver_id: Optional[str] = None) -> None:
    if caregiver_id:
        for conn in state.ws.evict_from_patient(patient_id, caregiver_id):
            try:
                await conn.ws.send_json({"type": "access:revoked", "message": "Your access to this patient changed."})
            except Exception:
                pass
    else:
        for conn in state.ws.evict_profile(caregiver_id or ""):
            try:
                await conn.ws.close(code=4403)
            except Exception:
                pass


async def close_connections(connections) -> None:
    for conn in connections:
        try:
            await conn.ws.send_json({"type": "access:revoked", "message": "Session or access was revoked."})
        except Exception:
            pass
        try:
            await conn.ws.close(code=4403)
        except Exception:
            pass
