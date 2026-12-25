"""FastAPI application for Stroke Patients.

Preserves the existing patient pages, needs catalog and LLM service while adding:
authentication, RBAC, patient profiles, assignments, pairing, persistence,
patient-scoped WebSockets, notifications and audit logging.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.auth import get_patient_session, patient_sync_payload, require_staff
from backend.config import Settings, get_settings
from backend.llm_service import generate_assistive_message, get_provider_status
from backend.memory_repo import MemoryRepository
from backend.push import PushService
from backend.realtime import websocket_endpoint
from backend.routers import admin as admin_routes
from backend.routers import auth as auth_routes
from backend.routers import caregiver as caregiver_routes
from backend.routers import patient as patient_routes
from backend.routers import releases as release_routes
from backend.schemas import PreviewLlmRequest
from backend.security import RateLimiter, TicketStore
from backend.state_store import StateStore
from backend.ws_manager import ConnectionManager


def create_app(repo: Optional[Any] = None, settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    catalog = StateStore(settings.data_file)

    if repo is None:
        if settings.data_backend == "supabase" and settings.supabase_configured:
            from backend.repository import SupabaseRepository
            from backend.supabase_client import SupabaseClient

            repo = SupabaseRepository(
                SupabaseClient(settings.supabase_url, settings.supabase_secret_key),
                settings.supabase_publishable_key,
            )
        else:
            repo = MemoryRepository()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        print("\n" + "=" * 58)
        print("  Stroke Patients running")
        print(f"  Data backend : {settings.data_backend}")
        print("  Patient      : http://localhost:8000/patient")
        print("  Caregiver    : http://localhost:8000/caretaker")
        print("  Admin        : http://localhost:8000/admin")
        print("  Setup        : http://localhost:8000/setup")
        print("=" * 58 + "\n")
        yield
        try:
            repo.cleanup()
        except Exception:
            pass
        try:
            app.state.release_store.close()
        except Exception:
            pass

    app = FastAPI(
        title="Stroke Patients — Assistive Communication API",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.repo = repo
    app.state.catalog = catalog
    app.state.tickets = TicketStore()
    app.state.limiter = RateLimiter()
    app.state.ws = ConnectionManager()
    app.state.push = PushService()
    from backend.release_store import ReleaseStore

    app.state.release_store = ReleaseStore(settings.supabase_url, settings.supabase_secret_key)

    origins = list(settings.cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["http://localhost:8000"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(caregiver_routes.router)
    app.include_router(patient_routes.router)
    app.include_router(release_routes.router)

    frontend = settings.frontend_dir

    @app.get("/", include_in_schema=False)
    async def index_page() -> FileResponse:
        return FileResponse(frontend / "index.html")

    @app.get("/patient", include_in_schema=False)
    async def patient_page() -> FileResponse:
        return FileResponse(frontend / "patient.html")

    @app.get("/caretaker", include_in_schema=False)
    async def caretaker_page() -> FileResponse:
        return FileResponse(frontend / "caretaker.html")

    @app.get("/setup", include_in_schema=False)
    async def setup_page() -> FileResponse:
        return FileResponse(frontend / "setup.html")

    @app.get("/admin", include_in_schema=False)
    @app.get("/admin/", include_in_schema=False)
    async def admin_page() -> FileResponse:
        return FileResponse(frontend / "admin.html")

    @app.get("/api/health")
    async def health() -> Dict[str, Any]:
        return {
            "ok": True,
            "providerStatus": get_provider_status(),
            "dataBackend": settings.data_backend,
            "pushConfigured": app.state.push.configured,
        }

    @app.get("/api/needs")
    async def get_needs() -> Dict[str, Any]:
        return catalog.dataset

    @app.get("/api/state")
    async def legacy_state(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
        patient_id = session["patient"]["id"]
        return patient_sync_payload(request, patient_id, request.app.state.ws.presence(patient_id))

    @app.post("/api/order/reset")
    async def legacy_reset(request: Request, session: Dict[str, Any] = Depends(get_patient_session)) -> Dict[str, Any]:
        state = request.app.state
        patient_id = session["patient"]["id"]
        state.repo.reset_usage(patient_id)
        return {"ok": True}

    @app.post("/api/requests/preview-llm")
    async def preview_llm(
        body: PreviewLlmRequest, profile: Dict[str, Any] = Depends(require_staff)
    ) -> Dict[str, Any]:
        need = catalog.needs_by_id.get(body.needId or "")
        if not need and not body.isSomethingElse:
            raise HTTPException(status_code=400, detail="Unknown needId")
        return await generate_assistive_message(
            need=need,
            level=(need["level"] if need else "physiological"),
            language=body.language,
            is_something_else=body.isSomethingElse,
        )

    app.mount("/static", StaticFiles(directory=str(frontend)), name="static")
    app.add_api_websocket_route("/ws", websocket_endpoint)
    return app


app = create_app()
