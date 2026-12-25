"""Admin API: caregiver accounts, patients, assignments, devices, history, audit, settings."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.auth import require_admin
from backend.domain import (
    assignment_public,
    history_public,
    notification_public,
    patient_public,
    profile_public,
)
from backend.schemas import (
    AssignmentCreate,
    AssignmentUpdate,
    CaregiverCreate,
    CaregiverUpdate,
    PairingCodeRequest,
    PatientCreate,
    PatientUpdate,
    SettingsUpdate,
)
from backend.services import (
    EMAIL_RE,
    PROFILE_FIELD_MAP,
    audit_public,
    close_connections,
    create_patient_for_actor,
    device_public,
    generate_pairing,
    request_list_payload,
    revoke_websocket_access,
)
from backend.supabase_client import SupabaseError

router = APIRouter(prefix="/api/admin", tags=["admin"])

PERMISSION_MAP = {
    "canReceiveRequests": "can_receive_requests",
    "canReply": "can_reply",
    "canAsk": "can_ask",
    "canManageDevices": "can_manage_devices",
}


def _perms_to_db(perms: Dict[str, Any]) -> Dict[str, bool]:
    return {db: bool(perms.get(api_key, True)) for api_key, db in PERMISSION_MAP.items()}


def _patient_detail(repo, catalog, patient_id: str) -> Dict[str, Any]:
    patient = repo.get_patient(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return {
        "patient": patient_public(patient, include_settings=True),
        "assignments": [assignment_public(a) for a in repo.list_assignments(patient_id)],
        "devices": [device_public(d) for d in repo.list_devices(patient_id)],
        "requests": request_list_payload(repo, catalog, patient_id, 10),
    }


@router.get("/overview")
async def overview(request: Request, profile: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    repo = request.app.state.repo
    return {
        "counts": repo.counts(),
        "recentAudit": [audit_public(a) for a in repo.list_audit(8)],
        "recentNotifications": [
            notification_public(n) for n in repo.list_all_notifications(8)
        ],
    }


# -- caregivers ------------------------------------------------------------
@router.get("/caregivers")
async def list_caregivers(request: Request, profile: Dict[str, Any] = Depends(require_admin)) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    return [
        {**profile_public(row), "patientCount": int(row.get("patient_count", 0))}
        for row in repo.list_caregivers()
    ]


@router.post("/caregivers", status_code=201)
async def create_caregiver(
    request: Request, body: CaregiverCreate, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Valid email is required")
    if repo.get_profile_by_email(email):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    try:
        created = repo.create_caregiver_account(
            email, body.displayName.strip(), body.phone, body.temporaryPassword, body.canCreatePatients
        )
    except SupabaseError as exc:
        raise HTTPException(status_code=502, detail=f"Could not create caregiver account ({exc.code or exc.status})")
    repo.write_audit(
        profile["id"], profile["role"], "caregiver.create", "profile", created["id"],
        {"email": email, "displayName": body.displayName.strip()},
    )
    return profile_public(created)


@router.patch("/caregivers/{caregiver_id}")
async def update_caregiver(
    caregiver_id: str, request: Request, body: CaregiverUpdate, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    target = repo.get_profile(caregiver_id)
    if not target or target.get("role") != "caregiver":
        raise HTTPException(status_code=404, detail="Caregiver not found")
    patch: Dict[str, Any] = {}
    data = body.model_dump(exclude_unset=True)
    if "displayName" in data and data["displayName"] is not None:
        patch["display_name"] = data["displayName"].strip()
    if "phone" in data:
        patch["phone"] = data["phone"]
    if "canCreatePatients" in data and data["canCreatePatients"] is not None:
        patch["can_create_patients"] = data["canCreatePatients"]
    updated = repo.update_caregiver(caregiver_id, patch)
    repo.write_audit(profile["id"], profile["role"], "caregiver.update", "profile", caregiver_id, {"fields": sorted(patch)})
    return profile_public(updated or target)


@router.post("/caregivers/{caregiver_id}/disable")
async def disable_caregiver(
    caregiver_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    target = repo.get_profile(caregiver_id)
    if not target or target.get("role") != "caregiver":
        raise HTTPException(status_code=404, detail="Caregiver not found")
    repo.set_caregiver_active(caregiver_id, False)
    repo.write_audit(profile["id"], profile["role"], "caregiver.disable", "profile", caregiver_id, {})
    await close_connections(state.ws.evict_profile(caregiver_id))
    return {"ok": True}


@router.post("/caregivers/{caregiver_id}/enable")
async def enable_caregiver(
    caregiver_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    target = repo.get_profile(caregiver_id)
    if not target or target.get("role") != "caregiver":
        raise HTTPException(status_code=404, detail="Caregiver not found")
    repo.set_caregiver_active(caregiver_id, True)
    repo.write_audit(profile["id"], profile["role"], "caregiver.enable", "profile", caregiver_id, {})
    return {"ok": True}


# -- patients --------------------------------------------------------------
@router.get("/patients")
async def list_patients(
    request: Request,
    status: Optional[str] = Query(default=None),
    profile: Dict[str, Any] = Depends(require_admin),
) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    patients = repo.list_patients_admin(status)
    by_patient: Dict[str, List[Dict[str, Any]]] = {}
    for link in repo.list_all_assignments():
        by_patient.setdefault(link["patient_id"], []).append(assignment_public(link))
    return [
        {**patient_public(p), "caregivers": by_patient.get(p["id"], [])}
        for p in patients
    ]


@router.post("/patients", status_code=201)
async def create_patient(
    request: Request, body: PatientCreate, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    return create_patient_for_actor(request, profile, body)


@router.get("/patients/{patient_id}")
async def get_patient(patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    return _patient_detail(request.app.state.repo, request.app.state.catalog, patient_id)


@router.patch("/patients/{patient_id}")
async def update_patient(
    patient_id: str, request: Request, body: PatientUpdate, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    data = body.model_dump(exclude_unset=True)
    patch = {PROFILE_FIELD_MAP[k]: v for k, v in data.items() if k in PROFILE_FIELD_MAP}
    if not patch:
        raise HTTPException(status_code=422, detail="No supported fields to update")
    updated = repo.update_patient(patient_id, patch)
    repo.write_audit(profile["id"], profile["role"], "patient.update", "patient", patient_id, {"fields": sorted(patch)})
    return patient_public(updated, include_settings=True)


@router.post("/patients/{patient_id}/archive")
async def archive_patient(
    patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    repo.update_patient(patient_id, {"status": "archived"})
    repo.revoke_patient_devices(patient_id)
    repo.write_audit(profile["id"], profile["role"], "patient.archive", "patient", patient_id, {})
    await close_connections(state.ws.evict_patient_devices(patient_id))
    for conn in state.ws.evict_from_patient(patient_id):
        try:
            await conn.ws.send_json({"type": "access:revoked", "message": "Patient profile archived."})
        except Exception:
            pass
    return {"ok": True}


# -- assignments -----------------------------------------------------------
@router.get("/patients/{patient_id}/caregivers")
async def list_patient_caregivers(
    patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)
) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    return [assignment_public(a) for a in repo.list_assignments(patient_id)]


@router.post("/patients/{patient_id}/caregivers", status_code=201)
async def assign_caregiver(
    patient_id: str, request: Request, body: AssignmentCreate, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    caregiver = repo.get_profile(body.caregiverId)
    if not caregiver or caregiver.get("role") != "caregiver" or not caregiver.get("is_active"):
        raise HTTPException(status_code=404, detail="Caregiver not found")
    perms = _perms_to_db(body.permissions.model_dump())
    repo.assign_caregiver(patient_id, body.caregiverId, perms, profile["id"])
    repo.write_audit(
        profile["id"], profile["role"], "assignment.create", "patient_caregiver", patient_id,
        {"caregiverId": body.caregiverId, **perms},
    )
    links = [a for a in repo.list_assignments(patient_id) if a["caregiver_id"] == body.caregiverId]
    return assignment_public(links[0]) if links else {"patientId": patient_id, "caregiverId": body.caregiverId}


@router.patch("/patients/{patient_id}/caregivers/{caregiver_id}")
async def update_assignment(
    patient_id: str, caregiver_id: str, request: Request, body: AssignmentUpdate,
    profile: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    perms = _perms_to_db(body.permissions.model_dump())
    updated = repo.update_assignment(patient_id, caregiver_id, perms)
    if not updated:
        raise HTTPException(status_code=404, detail="Assignment not found")
    repo.write_audit(
        profile["id"], profile["role"], "assignment.update", "patient_caregiver", patient_id,
        {"caregiverId": caregiver_id, **perms},
    )
    links = [a for a in repo.list_assignments(patient_id) if a["caregiver_id"] == caregiver_id]
    return assignment_public(links[0]) if links else {"patientId": patient_id, "caregiverId": caregiver_id, **perms}


@router.delete("/patients/{patient_id}/caregivers/{caregiver_id}")
async def remove_assignment(
    patient_id: str, caregiver_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    if not repo.remove_assignment(patient_id, caregiver_id):
        raise HTTPException(status_code=404, detail="Assignment not found")
    repo.write_audit(
        profile["id"], profile["role"], "assignment.remove", "patient_caregiver", patient_id,
        {"caregiverId": caregiver_id},
    )
    await revoke_websocket_access(request.app.state, patient_id, caregiver_id)
    return {"ok": True}


# -- pairing & devices -----------------------------------------------------
@router.post("/patients/{patient_id}/pairing-codes", status_code=201)
async def create_pairing_code(
    patient_id: str, request: Request, body: PairingCodeRequest, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    return generate_pairing(request, patient_id, profile["id"], body.ttlMinutes)


@router.get("/patients/{patient_id}/devices")
async def list_devices(patient_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    return [device_public(d) for d in repo.list_devices(patient_id)]


@router.delete("/devices/{device_id}")
async def revoke_device(device_id: str, request: Request, profile: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    state = request.app.state
    repo = state.repo
    device = repo.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    repo.revoke_device(device_id)
    repo.write_audit(
        profile["id"], profile["role"], "device.revoke", "patient_device", device_id,
        {"patientId": device.get("patient_id")},
    )
    await close_connections(state.ws.evict_device(device_id))
    return {"ok": True}


# -- requests / history ----------------------------------------------------
@router.get("/patients/{patient_id}/requests")
async def patient_requests(
    patient_id: str, request: Request, limit: int = Query(default=50, ge=1, le=200),
    profile: Dict[str, Any] = Depends(require_admin),
) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    return request_list_payload(repo, request.app.state.catalog, patient_id, limit)


@router.get("/patients/{patient_id}/history")
async def patient_history(
    patient_id: str, request: Request, limit: int = Query(default=100, ge=1, le=500),
    profile: Dict[str, Any] = Depends(require_admin),
) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    if not repo.get_patient(patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    return [history_public(h) for h in repo.list_history(patient_id, limit)]
 

# -- audit / notifications / settings -------------------------------------
@router.get("/audit-logs")
async def audit_logs(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    action: Optional[str] = Query(default=None),
    profile: Dict[str, Any] = Depends(require_admin),
) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    return [audit_public(a) for a in repo.list_audit(limit, action)]


@router.get("/notifications")
async def notifications(
    request: Request, limit: int = Query(default=100, ge=1, le=200),
    profile: Dict[str, Any] = Depends(require_admin),
) -> List[Dict[str, Any]]:
    repo = request.app.state.repo
    out = []
    for n in repo.list_all_notifications(limit):
        p = n.get("profiles") or {}
        out.append({**notification_public(n), "recipientName": p.get("display_name"), "recipientEmail": p.get("email")})
    return out


@router.get("/settings")
async def get_settings(request: Request, profile: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    return request.app.state.repo.get_app_settings()


@router.patch("/settings")
async def update_settings(
    request: Request, body: SettingsUpdate, profile: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    repo = request.app.state.repo
    clean: Dict[str, Any] = {}
    for key, value in body.settings.items():
        if key == "default_language" and value in ("en", "ur"):
            clean[key] = value
        elif key == "history_retention_days" and isinstance(value, int) and 1 <= value <= 3650:
            clean[key] = value
        else:
            raise HTTPException(status_code=422, detail=f"Unsupported setting or value: {key}")
    if not clean:
        raise HTTPException(status_code=422, detail="No settings to update")
    updated = repo.update_app_settings(clean, profile["id"])
    repo.write_audit(profile["id"], profile["role"], "settings.update", "app_settings", None, {"keys": sorted(clean)})
    return updated
