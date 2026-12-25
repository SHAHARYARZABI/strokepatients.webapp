"""Caregiver API. Every patient route requires an active assignment."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.auth import (
    patient_sync_payload,
    require_assignment,
    require_caregiver,
)
from backend.domain import (
    assignment_public,
    ask_public,
    history_public,
    notification_public,
    patient_public,
    serialize_request,
    settings_from_patient,
)
from backend.schemas import (
    AskCreate,
    DeviceTokenCreate,
    PairingCodeRequest,
    PatientCreate,
    PatientUpdate,
    ReplyCreate,
)
from backend.services import (
    PROFILE_FIELD_MAP,
    close_connections,
    create_patient_for_actor,
    device_public,
    generate_pairing,
    iso,
    now_utc,
    request_list_payload,
)

router = APIRouter(prefix="/api/caregiver", tags=["caregiver"])


def _patient_summary(repo, row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        **patient_public(row),
        "permissions": assignment_public(row.get("assignment") or {})["permissions"],
        "assignment": assignment_public(row.get("assignment") or {}),
    }


@router.get("/patients")
async def list_patients(request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    return [_patient_summary(repo, row) for row in repo.list_patients_for_caregiver(profile["id"])]


@router.post("/patients", status_code=201)
async def create_patient(
    request: Request, body: PatientCreate, profile: Dict[str, Any] = Depends(require_caregiver)
) -> Dict[str, Any]:
    # A caregiver-created patient is always auto-assigned to the creator only.
    payload = body.model_copy(update={"caregiverIds": []})
    return create_patient_for_actor(request, profile, payload)


@router.get("/patients/{patient_id}")
async def get_patient(patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    link = require_assignment(repo, patient_id, profile["id"])
    patient = repo.get_patient(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return {
        "patient": patient_public(patient, include_settings=True),
        "permissions": assignment_public(link)["permissions"],
        "devices": [device_public(d) for d in repo.list_devices(patient_id)],
        "requests": request_list_payload(repo, state.catalog, patient_id, 10),
    }


@router.patch("/patients/{patient_id}")
async def update_patient(
    patient_id: str, request: Request, body: PatientUpdate, profile: Dict[str, Any] = Depends(require_caregiver)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    require_assignment(repo, patient_id, profile["id"])
    data = body.model_dump(exclude_unset=True)
    patch = {PROFILE_FIELD_MAP[k]: v for k, v in data.items() if k in PROFILE_FIELD_MAP}
    if not patch:
        raise HTTPException(status_code=422, detail="No supported fields to update")
    updated = repo.update_patient(patient_id, patch)
    repo.write_audit(profile["id"], profile["role"], "patient.update", "patient", patient_id, {"fields": sorted(patch)})
    return patient_public(updated, include_settings=True)


@router.get("/patients/{patient_id}/state")
async def patient_state(patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> Dict[str, Any]:
    state = request.app.state
    require_assignment(state.repo, patient_id, profile["id"])
    return patient_sync_payload(request, patient_id, state.ws.presence(patient_id))


@router.get("/patients/{patient_id}/requests")
async def patient_requests(
    patient_id: str, request: Request, limit: int = Query(default=50, ge=1, le=200),
    profile: Dict[str, Any] = Depends(require_caregiver),
) -> List[Dict[str, Any]]:
    state = request.app.state
    require_assignment(state.repo, patient_id, profile["id"])
    return request_list_payload(state.repo, state.catalog, patient_id, limit)


@router.get("/patients/{patient_id}/history")
async def patient_history(
    patient_id: str, request: Request, limit: int = Query(default=100, ge=1, le=500),
    profile: Dict[str, Any] = Depends(require_caregiver),
) -> List[Dict[str, Any]]:
    state = request.app.state
    require_assignment(state.repo, patient_id, profile["id"])
    return [history_public(h) for h in state.repo.list_history(patient_id, limit)]


@router.post("/patients/{patient_id}/requests/{request_id}/replies", status_code=201)
async def reply_to_request(
    patient_id: str, request_id: str, request: Request, body: ReplyCreate,
    profile: Dict[str, Any] = Depends(require_caregiver),
) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    require_assignment(repo, patient_id, profile["id"], "can_reply")
    req = repo.get_request(request_id)
    if not req or req.get("patient_id") != patient_id:
        raise HTTPException(status_code=404, detail="Request not found")
    text = body.replyText.strip()
    if not text:
        raise HTTPException(status_code=422, detail="replyText is required")
    reply = repo.insert_reply(
        {"request_id": request_id, "patient_id": patient_id, "caregiver_id": profile["id"], "reply_text": text[:220]}
    )
    stage = "closed" if body.closeRequest else "answered"
    patch: Dict[str, Any] = {"stage": stage}
    if stage == "closed":
        patch["closed_at"] = iso(now_utc())
    updated = repo.update_request(request_id, patch) or req
    repo.insert_history(
        {
            "patient_id": patient_id,
            "request_id": request_id,
            "actor_type": "caregiver",
            "actor_id": profile["id"],
            "event_type": "reply.sent",
            "payload": {"replyId": reply["id"], "stage": stage},
        }
    )
    rows = repo.list_requests(patient_id, 200)
    ids = [r["id"] for r in rows]
    replies = repo.list_replies(ids)
    asks = repo.list_asks_for_requests(ids)
    serialized = serialize_request(updated, state.catalog, replies, asks)
    await state.ws.send_to_patient(
        patient_id,
        {"type": "reply:new", "request": serialized, "replyText": text, "timestamp": reply.get("created_at")},
    )
    return {"reply": {"id": reply["id"], "replyText": text, "createdAt": reply.get("created_at")}, "request": serialized}


@router.post("/patients/{patient_id}/ask", status_code=201)
async def ask_patient(
    patient_id: str, request: Request, body: AskCreate, profile: Dict[str, Any] = Depends(require_caregiver)
) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    require_assignment(repo, patient_id, profile["id"], "can_ask")
    req = None
    if body.requestId:
        req = repo.get_request(body.requestId)
        if not req or req.get("patient_id") != patient_id:
            raise HTTPException(status_code=404, detail="Request not found")
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="question is required")
    ask_row = repo.insert_ask(
        {
            "request_id": body.requestId,
            "patient_id": patient_id,
            "asked_by": profile["id"],
            "question": question[:220],
            "language": body.language,
        }
    )
    repo.insert_history(
        {
            "patient_id": patient_id,
            "request_id": body.requestId,
            "actor_type": "caregiver",
            "actor_id": profile["id"],
            "event_type": "ask.created",
            "payload": {"askId": ask_row["id"]},
        }
    )
    serialized = None
    if req:
        rows = repo.list_requests(patient_id, 200)
        ids = [r["id"] for r in rows]
        serialized = serialize_request(
            req, state.catalog, repo.list_replies(ids), repo.list_asks_for_requests(ids)
        )
    await state.ws.send_to_patient(patient_id, {"type": "ask:new", "ask": ask_public(ask_row), "request": serialized})
    return {"ask": ask_public(ask_row), "request": serialized}


@router.post("/patients/{patient_id}/pairing-codes", status_code=201)
async def create_pairing_code(
    patient_id: str, request: Request, body: PairingCodeRequest, profile: Dict[str, Any] = Depends(require_caregiver)
) -> Dict[str, Any]:
    state = request.app.state
    require_assignment(state.repo, patient_id, profile["id"], "can_manage_devices")
    return generate_pairing(request, patient_id, profile["id"], body.ttlMinutes)


@router.get("/patients/{patient_id}/devices")
async def list_devices(patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> List[Dict[str, Any]]:
    state = request.app.state
    require_assignment(state.repo, patient_id, profile["id"])
    return [device_public(d) for d in state.repo.list_devices(patient_id)]


@router.delete("/devices/{device_id}")
async def revoke_device(device_id: str, request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    device = repo.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    require_assignment(repo, device["patient_id"], profile["id"], "can_manage_devices")
    repo.revoke_device(device_id)
    repo.write_audit(
        profile["id"], profile["role"], "device.revoke", "patient_device", device_id,
        {"patientId": device["patient_id"]},
    )
    await close_connections(state.ws.evict_device(device_id))
    return {"ok": True}


@router.post("/device-tokens", status_code=201)
async def register_device_token(
    request: Request, body: DeviceTokenCreate, profile: Dict[str, Any] = Depends(require_caregiver)
) -> Dict[str, Any]:
    token = request.app.state.repo.upsert_device_token(profile["id"], body.token.strip(), body.platform)
    return {"ok": True, "tokenId": token["id"]}


@router.delete("/device-tokens/{token_id}")
async def remove_device_token(token_id: str, request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> Dict[str, Any]:
    request.app.state.repo.deactivate_device_token(profile["id"], token_id=token_id)
    return {"ok": True}


@router.get("/notifications")
async def my_notifications(
    request: Request, limit: int = Query(default=50, ge=1, le=200),
    profile: Dict[str, Any] = Depends(require_caregiver),
) -> List[Dict[str, Any]]:
    return [notification_public(n) for n in request.app.state.repo.list_notifications(profile["id"], limit)]


@router.get("/patients/{patient_id}/settings")
async def patient_settings(patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_caregiver)) -> Dict[str, Any]:
    repo = request.app.state.repo
    require_assignment(repo, patient_id, profile["id"])
    patient = repo.get_patient(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return settings_from_patient(patient)
