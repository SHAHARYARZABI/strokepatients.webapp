"""Patient device API: pairing, session, scoped state and preferences."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request

from backend.auth import (
    get_patient_session,
    get_repo,
    patient_sync_payload,
)
from backend.domain import ask_public, patient_public, settings_from_patient
from backend.schemas import PairRequest, PreferencesPatch
from backend.services import iso, now_utc, pair_device

router = APIRouter(prefix="/api/patient", tags=["patient"])

PREF_MAP = {
    "language": "preferred_language",
    "selectionMethod": "selection_method",
    "faceGesture": "face_gesture",
    "faceThreshold": "face_threshold",
    "blinkLongMs": "blink_long_ms",
    "gazeDwellMs": "gaze_dwell_ms",
    "scanSpeedSec": "scan_speed_sec",
    "soundEnabled": "sound_enabled",
    "vibrationEnabled": "vibration_enabled",
    "adaptiveOrdering": "adaptive_ordering",
}


@router.post("/pair")
async def pair(request: Request, body: PairRequest) -> Dict[str, Any]:
    state = request.app.state
    client_host = request.client.host if request.client else "unknown"
    if not state.limiter.allow(f"pair:{client_host}", 5, 60):
        raise HTTPException(status_code=429, detail="Too many pairing attempts. Try again later.")
    return pair_device(request, body)


@router.post("/session/refresh")
async def refresh_session(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
    state = request.app.state
    expires = now_utc() + timedelta(days=state.settings.patient_session_days)
    state.repo.refresh_session(session["id"], iso(expires))
    return {"expiresAt": iso(expires)}


@router.get("/me")
async def me(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
    patient = request.app.state.repo.get_patient(session["patient"]["id"])
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return {
        "patient": patient_public(patient, include_settings=True),
        "settings": settings_from_patient(patient),
        "device": {"id": session["device"]["id"], "deviceLabel": session["device"].get("device_label")},
    }


@router.get("/state")
async def state(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
    patient_id = session["patient"]["id"]
    return patient_sync_payload(request, patient_id, request.app.state.ws.presence(patient_id))


@router.patch("/preferences")
async def update_preferences(
    request: Request, body: PreferencesPatch, session: Dict[str, Any] = Depends(get_patient_session)
) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    patient_id = session["patient"]["id"]
    data = body.model_dump(exclude_unset=True)
    patch = {PREF_MAP[k]: v for k, v in data.items() if k in PREF_MAP and v is not None}
    if not patch:
        raise HTTPException(status_code=422, detail="No supported preferences to update")
    patient = repo.update_patient(patient_id, patch)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    settings = settings_from_patient(patient)
    await state.ws.send_to_patient(patient_id, {"type": "settings:update", "settings": settings})
    return {"settings": settings}


@router.post("/order/reset")
async def reset_order(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
    state = request.app.state
    patient_id = session["patient"]["id"]
    state.repo.reset_usage(patient_id)
    payload = patient_sync_payload(request, patient_id, state.ws.presence(patient_id))
    await state.ws.send_to_patient(
        patient_id,
        {
            "type": "order:reset",
            "usageCounts": payload["usageCounts"],
            "orderedNeedIds": payload["orderedNeedIds"],
            "suggestions": payload["suggestions"],
            "requests": payload["requests"],
            "historyCount": payload["historyCount"],
        },
    )
    return {"ok": True, "orderedNeedIds": payload["orderedNeedIds"], "suggestions": payload["suggestions"]}


@router.get("/active-ask")
async def active_ask(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
    return {"activeAsk": ask_public(request.app.state.repo.get_active_ask(session["patient"]["id"]))}
