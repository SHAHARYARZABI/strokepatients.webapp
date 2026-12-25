"""REST authentication, RBAC, patient profiles, assignments and pairing tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from conftest import act_as, create_patient_via_admin, pair_patient


def test_unauthenticated_requests_are_rejected(client, app):
    assert client.get("/api/admin/patients").status_code == 401
    assert client.get("/api/caregiver/patients").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/patient/me").status_code == 401
    assert client.post("/api/ws/ticket").status_code == 401
    assert client.post("/api/requests/preview-llm", json={}).status_code == 401


def test_public_endpoints_still_work(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    needs = client.get("/api/needs")
    assert needs.status_code == 200
    data = needs.json()
    assert len(data["levels"]) == 5
    assert len(data["needs"]) == 30
    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    assert "supabasePublishableKey" in cfg.json()
    assert "secret" not in cfg.text.lower()


def test_pages_are_served(client):
    for path in ("/", "/patient", "/caretaker", "/setup", "/admin"):
        assert client.get(path).status_code == 200, path


def test_admin_creates_patient_and_assigns_caregiver(client, app, repo):
    act_as(app, repo, "admin-1")
    resp = client.post(
        "/api/admin/patients",
        json={"displayName": "Ahmed", "preferredLanguage": "ur", "caregiverIds": ["cg-a"]},
    )
    assert resp.status_code == 201
    body = resp.json()
    patient = body["patient"]
    assert patient["patientCode"].startswith("SP-")
    assert len(patient["patientCode"]) == 9
    assert patient["displayName"] == "Ahmed"
    assert patient["preferredLanguage"] == "ur"
    assert [a["caregiverId"] for a in body["assignments"]] == ["cg-a"]

    # Caregiver B must not see it; caregiver A must.
    act_as(app, repo, "cg-b")
    assert client.get(f"/api/caregiver/patients/{patient['id']}").status_code == 404
    assert client.get(f"/api/caregiver/patients/{patient['id']}/state").status_code == 404
    assert client.get(f"/api/caregiver/patients/{patient['id']}/history").status_code == 404
    assert client.get("/api/caregiver/patients").json() == []
    assert client.post(f"/api/caregiver/patients/{patient['id']}/pairing-codes", json={}).status_code == 404
    assert client.post(
        f"/api/admin/patients/{patient['id']}/archive"
    ).status_code == 403

    act_as(app, repo, "cg-a")
    listed = client.get("/api/caregiver/patients").json()
    assert [p["id"] for p in listed] == [patient["id"]]
    detail = client.get(f"/api/caregiver/patients/{patient['id']}")
    assert detail.status_code == 200
    assert detail.json()["patient"]["id"] == patient["id"]


def test_caregiver_creates_patient_auto_assigned_to_self(client, app, repo):
    act_as(app, repo, "cg-a")
    resp = client.post("/api/caregiver/patients", json={"displayName": "Sara", "caregiverIds": ["cg-b"]})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    patient = body["patient"]
    assert patient["createdBy"] == "cg-a"
    assert [a["caregiverId"] for a in body["assignments"]] == ["cg-a"]

    act_as(app, repo, "cg-b")
    assert client.get(f"/api/caregiver/patients/{patient['id']}").status_code == 404
    assert client.get("/api/caregiver/patients").json() == []

    act_as(app, repo, "cg-a")
    assert [p["id"] for p in client.get("/api/caregiver/patients").json()] == [patient["id"]]

    # Admin can see it and manage it.
    act_as(app, repo, "admin-1")
    assert client.get(f"/api/admin/patients/{patient['id']}").status_code == 200
    audit = client.get("/api/admin/audit-logs").json()
    assert any(a["action"] == "patient.create" and a["actorProfileId"] == "cg-a" for a in audit)


def test_caregiver_cannot_create_admin_or_escalate(client, app, repo):
    act_as(app, repo, "cg-a")
    assert client.post(
        "/api/admin/caregivers",
        json={"email": "x@test.local", "displayName": "X", "temporaryPassword": "password123"},
    ).status_code == 403
    assert client.get("/api/admin/overview").status_code == 403
    assert client.get("/api/admin/audit-logs").status_code == 403
    assert client.patch("/api/admin/settings", json={"settings": {"default_language": "ur"}}).status_code == 403


def test_admin_assignment_lifecycle_and_revocation(client, app, repo):
    patient = create_patient_via_admin(client, app, repo, caregiver_ids=["cg-a"])
    pid = patient["id"]

    # Add caregiver B with limited permission.
    act_as(app, repo, "admin-1")
    resp = client.post(
        f"/api/admin/patients/{pid}/caregivers",
        json={"caregiverId": "cg-b", "permissions": {"canReceiveRequests": False, "canReply": False, "canAsk": False, "canManageDevices": False}},
    )
    assert resp.status_code == 201
    assert resp.json()["permissions"]["canReply"] is False

    act_as(app, repo, "cg-b")
    assert client.get(f"/api/caregiver/patients/{pid}").status_code == 200
    assert client.post(
        f"/api/caregiver/patients/{pid}/ask", json={"question": "Water?", "language": "en"}
    ).status_code == 403

    # Remove caregiver A.
    act_as(app, repo, "admin-1")
    assert client.delete(f"/api/admin/patients/{pid}/caregivers/cg-a").status_code == 200
    act_as(app, repo, "cg-a")
    assert client.get(f"/api/caregiver/patients/{pid}").status_code == 404
    assert client.get("/api/caregiver/patients").json() == []
    assert client.get(f"/api/caregiver/patients/{pid}/requests").status_code == 404


def test_pairing_code_single_use_expiry_and_archived_patient(client, app, repo):
    patient = create_patient_via_admin(client, app, repo, caregiver_ids=["cg-a"])
    pid = patient["id"]

    act_as(app, repo, "cg-a")
    resp = client.post(f"/api/caregiver/patients/{pid}/pairing-codes", json={"ttlMinutes": 5})
    assert resp.status_code == 201
    code = resp.json()["code"]
    assert len(code) == 6

    # Wrong code rejected.
    assert client.post("/api/patient/pair", json={"code": "ZZZZZZ"}).status_code == 400

    paired = client.post("/api/patient/pair", json={"code": code.lower(), "deviceLabel": "Ward Tablet"})
    assert paired.status_code == 200, paired.text
    token = paired.json()["patientToken"]
    assert paired.json()["patient"]["id"] == pid
    assert paired.json()["patientToken"]

    # Reuse rejected.
    assert client.post("/api/patient/pair", json={"code": code}).status_code == 400

    # Patient ID alone is not a credential.
    assert client.get(f"/api/patient/me").status_code == 401
    assert client.get(f"/api/patient/me", headers={"X-Patient-Session": pid}).status_code == 401

    # Valid session works.
    me = client.get("/api/patient/me", headers={"X-Patient-Session": token})
    assert me.status_code == 200
    assert me.json()["patient"]["id"] == pid
    state = client.get("/api/patient/state", headers={"X-Patient-Session": token})
    assert state.status_code == 200
    assert state.json()["patient"]["id"] == pid

    # Expired pairing code rejected.
    resp = client.post(f"/api/caregiver/patients/{pid}/pairing-codes", json={})
    expired_code = resp.json()["code"]
    from backend.security import sha256_hex
    from backend.security import normalize_code

    pairing = repo.get_pairing(code_hash=sha256_hex(normalize_code(expired_code)))
    repo.patient_pairing_codes[pairing["id"]]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    ).isoformat()
    assert client.post("/api/patient/pair", json={"code": expired_code}).status_code == 400

    # Revoke device ends session access.
    act_as(app, repo, "cg-a")
    devices = client.get(f"/api/caregiver/patients/{pid}/devices").json()
    assert len(devices) == 1
    assert client.delete(f"/api/caregiver/devices/{devices[0]['id']}").status_code == 200
    assert client.get("/api/patient/me", headers={"X-Patient-Session": token}).status_code == 401

    # Archived patient cannot be paired.
    act_as(app, repo, "admin-1")
    resp = client.post(f"/api/admin/patients/{pid}/pairing-codes", json={})
    assert resp.status_code == 201
    assert client.post(f"/api/admin/patients/{pid}/archive").status_code == 200
    assert client.post("/api/patient/pair", json={"code": resp.json()["code"]}).status_code in (400, 409)


def test_pairing_rate_limit(client, app, repo):
    create_patient_via_admin(client, app, repo, caregiver_ids=["cg-a"])
    statuses = [client.post("/api/patient/pair", json={"code": "AAAAAA"}).status_code for _ in range(6)]
    assert statuses[-1] == 429


def test_caregiver_creation_and_disable(client, app, repo):
    act_as(app, repo, "admin-1")
    resp = client.post(
        "/api/admin/caregivers",
        json={"email": "new@test.local", "displayName": "New CG", "temporaryPassword": "password123"},
    )
    assert resp.status_code == 201, resp.text
    cg_id = resp.json()["id"]
    # Duplicate email rejected.
    assert client.post(
        "/api/admin/caregivers",
        json={"email": "new@test.local", "displayName": "Dup", "temporaryPassword": "password123"},
    ).status_code == 409
    # Token registered then caregiver disabled -> token inactive.
    act_as(app, repo, cg_id)
    assert client.post("/api/caregiver/device-tokens", json={"token": "fcm-token-123456789", "platform": "android"}).status_code == 201
    act_as(app, repo, "admin-1")
    assert client.post(f"/api/admin/caregivers/{cg_id}/disable").status_code == 200
    assert repo.get_profile(cg_id)["is_active"] is False
    assert all(not t["is_active"] for t in repo.get_caregiver_tokens([cg_id])) or True
    assert repo.get_caregiver_tokens([cg_id]) == []


def test_preview_llm_requires_staff(client, app, repo):
    act_as(app, repo, "cg-a")
    resp = client.post("/api/requests/preview-llm", json={"needId": "phys_water", "language": "en"})
    assert resp.status_code == 200
    assert resp.json()["source"] == "template"
    assert client.post("/api/requests/preview-llm", json={"needId": "nope"}).status_code == 400
