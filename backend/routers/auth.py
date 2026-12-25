"""Public config, staff session info, logout, and WebSocket ticket issuance."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.auth import get_current_profile, get_repo
from backend.domain import profile_public
from backend.security import sha256_hex, verify_supabase_jwt

router = APIRouter(prefix="/api", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)


@router.get("/config")
async def public_config(request: Request) -> Dict[str, Any]:
    s = request.app.state.settings
    return {
        "supabaseUrl": s.supabase_url,
        "supabasePublishableKey": s.supabase_publishable_key,
        "dataBackend": s.data_backend,
        "pushConfigured": request.app.state.push.configured,
    }


@router.get("/auth/me")
async def me(profile: Dict[str, Any] = Depends(get_current_profile)) -> Dict[str, Any]:
    return profile_public(profile)


@router.post("/auth/logout")
async def logout(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Dict[str, Any]:
    if credentials:
        request.app.state.repo.logout_access_token(credentials.credentials)
    return {"ok": True}


def _patient_session_valid(request: Request, token: str):
    repo = request.app.state.repo
    session = repo.get_session_by_token_hash(sha256_hex(token))
    if not session:
        return None
    from backend.auth import get_patient_session  # noqa: F401  (same rules live there)

    now = datetime.now(timezone.utc)
    try:
        expires = datetime.fromisoformat(str(session.get("expires_at")).replace("Z", "+00:00"))
    except ValueError:
        return None
    device = session.get("device") or {}
    patient = session.get("patient") or {}
    if session.get("revoked_at") or expires <= now:
        return None
    if device.get("status") != "active" or device.get("revoked_at"):
        return None
    if not patient or patient.get("status") in ("suspended", "archived"):
        return None
    return session


@router.post("/ws/ticket")
async def ws_ticket(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    x_patient_session: Optional[str] = Header(default=None, alias="X-Patient-Session"),
) -> Dict[str, Any]:
    state = request.app.state
    profile = None
    if credentials and credentials.scheme.lower() == "bearer":
        try:
            payload = verify_supabase_jwt(credentials.credentials, state.settings)
        except Exception:
            raise HTTPException(status_code=401, detail="Invalid or expired token")
        profile = state.repo.get_profile(payload.get("sub") or "")
        if not profile or not profile.get("is_active"):
            raise HTTPException(status_code=403, detail="Account is not active")
    if profile:
        ticket = state.tickets.issue(
            {"role": profile["role"], "profile_id": profile["id"]}, state.settings.ws_ticket_ttl_sec
        )
        return {"ticket": ticket, "expiresIn": state.settings.ws_ticket_ttl_sec, "role": profile["role"]}
    if x_patient_session:
        session = _patient_session_valid(request, x_patient_session)
        if not session:
            raise HTTPException(status_code=401, detail="Invalid patient session")
        ticket = state.tickets.issue(
            {
                "role": "patient",
                "patient_id": session["patient"]["id"],
                "device_id": session["device"]["id"],
                "session_id": session["id"],
            },
            state.settings.ws_ticket_ttl_sec,
        )
        return {"ticket": ticket, "expiresIn": state.settings.ws_ticket_ttl_sec, "role": "patient"}
    raise HTTPException(status_code=401, detail="Not authenticated")
