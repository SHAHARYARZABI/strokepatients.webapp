"""Pytest fixtures: isolated app with in-memory repository and template LLM."""
from __future__ import annotations

import os

os.environ["LLM_PROVIDER"] = "template"
os.environ["DATA_BACKEND"] = "memory"

import pytest
from fastapi.testclient import TestClient

from backend.auth import get_current_profile
from backend.main import create_app
from backend.memory_repo import MemoryRepository


@pytest.fixture
def repo() -> MemoryRepository:
    r = MemoryRepository()
    r.add_profile("admin-1", "admin@test.local", "Admin One", "admin")
    r.add_caregiver("cg-a", "a@test.local", "Caregiver A")
    r.add_caregiver("cg-b", "b@test.local", "Caregiver B")
    return r


@pytest.fixture
def app(repo):
    application = create_app(repo=repo)
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(app):
    return TestClient(app)


def act_as(app, repo, profile_id: str) -> None:
    """Override bearer-token auth for a test profile."""
    app.dependency_overrides[get_current_profile] = lambda: repo.get_profile(profile_id)


def ws_ticket(app, **data) -> str:
    return app.state.tickets.issue(data, 60)


def recv_until(ws, wanted: str, limit: int = 12) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if isinstance(msg, dict) and msg.get("type") == wanted:
            return msg
    raise AssertionError(f"Did not receive WebSocket message type {wanted!r}")


def create_patient_via_admin(client, app, repo, *, name="Patient One", caregiver_ids=None) -> dict:
    act_as(app, repo, "admin-1")
    resp = client.post(
        "/api/admin/patients",
        json={"displayName": name, "preferredLanguage": "en", "caregiverIds": caregiver_ids or []},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["patient"]


def pair_patient(client, app, repo, patient_id: str) -> dict:
    act_as(app, repo, "admin-1")
    resp = client.post(f"/api/admin/patients/{patient_id}/pairing-codes", json={})
    assert resp.status_code == 201, resp.text
    code = resp.json()["code"]
    resp = client.post("/api/patient/pair", json={"code": code, "deviceLabel": "Test Tablet"})
    assert resp.status_code == 200, resp.text
    return resp.json()
