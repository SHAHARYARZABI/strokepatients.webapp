"""FastAPI authentication and authorization dependencies."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.domain import build_sync_payload
from backend.security import sha256_hex, verify_supabase_jwt

_bearer = HTTPBearer(auto_error=False)


def get_repo(request: Request):
    return request.app.state.repo


def get_catalog(request: Request):
    return request.app.state.catalog


def get_current_profile(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Dict[str, Any]:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Not authenticated")
    settings = request.app.state.settings
    try:
        payload = verify_supabase_jwt(credentials.credentials, settings)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token subject")
    profile = request.app.state.repo.get_profile(user_id)
    if not profile or not profile.get("is_active"):
        raise HTTPException(status_code=403, detail="Account is not active")
    return profile


def require_admin(profile: Dict[str, Any] = Depends(get_current_profile)) -> Dict[str, Any]:
    if profile.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return profile


def require_caregiver(profile: Dict[str, Any] = Depends(get_current_profile)) -> Dict[str, Any]:
    if profile.get("role") != "caregiver":
        raise HTTPException(status_code=403, detail="Caregiver access required")
    return profile


def require_staff(profile: Dict[str, Any] = Depends(get_current_profile)) -> Dict[str, Any]:
    if profile.get("role") not in ("admin", "caregiver"):
        raise HTTPException(status_code=403, detail="Staff access required")
    return profile


def get_patient_session(
    request: Request,
    x_patient_session: Optional[str] = Header(default=None, alias="X-Patient-Session"),
) -> Dict[str, Any]:
    if not x_patient_session:
        raise HTTPException(status_code=401, detail="Patient session required")
    repo = request.app.state.repo
    session = repo.get_session_by_token_hash(sha256_hex(x_patient_session))
    if not session:
        raise HTTPException(status_code=401, detail="Invalid patient session")
    now = datetime.now(timezone.utc)
    try:
        expires = datetime.fromisoformat(str(session.get("expires_at")).replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid patient session")
    device = session.get("device") or {}
    patient = session.get("patient") or {}
    if session.get("revoked_at") or expires <= now:
        raise HTTPException(status_code=401, detail="Patient session expired")
    if device.get("status") != "active" or device.get("revoked_at"):
        raise HTTPException(status_code=401, detail="Patient device is not active")
    if not patient or patient.get("status") in ("suspended", "archived"):
        raise HTTPException(status_code=401, detail="Patient profile is not active")
    repo.touch_session(session["id"])
    repo.touch_device(device["id"])
    return session


def require_assignment(repo, patient_id: str, caregiver_id: str, permission: Optional[str] = None) -> Dict[str, Any]:
    """Return the active assignment or raise 404 (do not reveal patient existence)."""
    link = repo.get_assignment(patient_id, caregiver_id)
    if not link:
        raise HTTPException(status_code=404, detail="Patient not found")
    if permission and not link.get(permission):
        raise HTTPException(status_code=403, detail="Not permitted for this patient")
    return link


def require_patient_access(repo, profile: Dict[str, Any], patient_id: str, permission: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Admin can access all patients; caregivers only assigned ones."""
    role = profile.get("role")
    patient = repo.get_patient(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    if role == "admin":
        return None
    if role == "caregiver":
        return require_assignment(repo, patient_id, profile["id"], permission)
    raise HTTPException(status_code=403, detail="Not permitted")


def patient_sync_payload(request: Request, patient_id: str, presence: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    repo = request.app.state.repo
    catalog = request.app.state.catalog
    patient = repo.get_patient(patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    requests = repo.list_requests(patient_id, 50)
    ids = [r["id"] for r in requests]
    return build_sync_payload(
        catalog,
        patient,
        requests,
        repo.list_replies(ids),
        repo.list_asks_for_requests(ids),
        repo.get_usage(patient_id),
        repo.get_active_ask(patient_id),
        presence or {"patientCount": 0, "caretakerCount": 0, "setupCount": 0},
    )
