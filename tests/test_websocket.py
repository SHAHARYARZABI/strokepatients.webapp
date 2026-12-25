"""WebSocket authentication, room isolation, persistence and lifecycle tests."""
from __future__ import annotations

from conftest import act_as, create_patient_via_admin, pair_patient, recv_until, ws_ticket


def _connect_patient(client, app, patient_id: str, device_id: str):
    ticket = ws_ticket(app, role="patient", patient_id=patient_id, device_id=device_id)
    return client.websocket_connect(f"/ws?ticket={ticket}")


def _connect_staff(client, app, profile_id: str, role: str = "caregiver"):
    ticket = ws_ticket(app, role=role, profile_id=profile_id)
    return client.websocket_connect(f"/ws?ticket={ticket}")


def test_ws_rejects_missing_or_invalid_ticket(client):
    closed = False
    try:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
    except Exception as exc:
        closed = getattr(exc, "code", None) == 4401 or "4401" in str(exc) or type(exc).__name__ == "WebSocketDisconnect"
    assert closed


def test_ws_request_routing_isolation_reply_and_ask(client, app, repo):
    patient = create_patient_via_admin(client, app, repo, caregiver_ids=["cg-a"])
    pid = patient["id"]
    paired = pair_patient(client, app, repo, pid)

    with _connect_staff(client, app, "cg-a") as cg_a:
        assert recv_until(cg_a, "connected")["role"] == "caregiver"
        cg_a.send_json({"type": "subscribe", "patientId": pid})
        sync = recv_until(cg_a, "sync")
        assert sync["patient"]["id"] == pid

        with _connect_patient(client, app, pid, paired["device"]["id"]) as pat:
            sync_p = recv_until(pat, "sync")
            assert sync_p["patient"]["id"] == pid
            assert sync_p["requests"] == []

            # Unassigned caregiver B must be rejected on subscribe.
            with _connect_staff(client, app, "cg-b") as cg_b:
                recv_until(cg_b, "connected")
                cg_b.send_json({"type": "subscribe", "patientId": pid})
                err = recv_until(cg_b, "error")
                assert "not authorized" in err["message"].lower()

                # Patient sends a request.
                pat.send_json(
                    {
                        "type": "request",
                        "needId": "phys_water",
                        "level": "physiological",
                        "language": "en",
                        "selectionMethod": "pointer_dwell",
                    }
                )
                ack = recv_until(pat, "request:ack")
                assert ack["requestId"]
                new_p = recv_until(pat, "request:new")
                request = new_p["request"]
                rid = request["id"]
                assert request["needId"] == "phys_water"
                assert request["message"]
                assert request["stage"] == "delivered"  # caregiver A is subscribed

                new_cg = recv_until(cg_a, "request:new")
                assert new_cg["request"]["id"] == rid

                # Persisted + history + usage.
                assert repo.get_request(rid) is not None
                assert repo.list_history(pid)
                usage = {u["need_id"]: u["usage_count"] for u in repo.get_usage(pid)}
                assert usage.get("phys_water") == 1

                # Unassigned caregiver B cannot reply to the request.
                cg_b.send_json({"type": "reply", "requestId": rid, "replyText": "Hacked"})
                err = recv_until(cg_b, "error")
                assert "not authorized" in err["message"].lower()
                assert repo.request_replies == {}

                # Assigned caregiver A replies; patient receives it.
                cg_a.send_json({"type": "reply", "requestId": rid, "replyText": "Bringing water now"})
                reply_cg = recv_until(cg_a, "reply:new")
                assert reply_cg["replyText"] == "Bringing water now"
                assert reply_cg["request"]["stage"] == "answered"
                reply_p = recv_until(pat, "reply:new")
                assert reply_p["replyText"] == "Bringing water now"
                stored = repo.get_request(rid)
                assert stored["stage"] == "answered"
                assert len(repo.list_replies([rid])) == 1

                # Caregiver asks a yes/no question; patient answers.
                cg_a.send_json({"type": "ask", "patientId": pid, "requestId": rid, "question": "Do you want water?", "language": "en"})
                ask_p = recv_until(pat, "ask:new")
                ask_id = ask_p["ask"]["askId"]
                assert ask_p["ask"]["question"] == "Do you want water?"
                recv_until(cg_a, "ask:new")

                pat.send_json({"type": "answer", "askId": ask_id, "value": "yes"})
                ans_p = recv_until(pat, "answer:new")
                assert ans_p["ask"]["answer"] == "yes"
                ans_cg = recv_until(cg_a, "answer:new")
                assert ans_cg["ask"]["answer"] == "yes"
                assert repo.get_ask(ask_id)["answer"] == "yes"

                # Patient updates language preference.
                pat.send_json({"type": "settings:update", "settings": {"language": "ur"}})
                upd_p = recv_until(pat, "settings:update")
                assert upd_p["settings"]["language"] == "ur"
                recv_until(cg_a, "settings:update")
                assert repo.get_patient(pid)["preferred_language"] == "ur"

                # Patient feedback is stored.
                pat.send_json({"type": "request:feedback", "requestId": rid, "feedback": "helpful"})
                fb = recv_until(pat, "request:update")
                assert fb["request"]["feedback"] == "helpful"

                # Caregiver closes the request.
                cg_a.send_json({"type": "request:close", "requestId": rid})
                closed = recv_until(pat, "request:update")
                assert closed["request"]["stage"] == "closed"
                recv_until(cg_a, "request:update")

    # Assignment removed -> previously issued staff ticket cannot subscribe anymore.
    act_as(app, repo, "admin-1")
    assert client.delete(f"/api/admin/patients/{pid}/caregivers/cg-a").status_code == 200
    with _connect_staff(client, app, "cg-a") as cg_a2:
        recv_until(cg_a2, "connected")
        cg_a2.send_json({"type": "subscribe", "patientId": pid})
        err = recv_until(cg_a2, "error")
        assert "not authorized" in err["message"].lower()


def test_ws_patient_cannot_send_staff_events_or_other_patient_actions(client, app, repo):
    p1 = create_patient_via_admin(client, app, repo, name="P1", caregiver_ids=["cg-a"])
    p2 = create_patient_via_admin(client, app, repo, name="P2", caregiver_ids=["cg-a"])
    paired1 = pair_patient(client, app, repo, p1["id"])
    paired2 = pair_patient(client, app, repo, p2["id"])

    with _connect_staff(client, app, "cg-a") as cg_a:
        recv_until(cg_a, "connected")
        with _connect_patient(client, app, p1["id"], paired1["device"]["id"]) as pat1:
            recv_until(pat1, "sync")
            # Patient cannot act as staff.
            pat1.send_json({"type": "ask", "patientId": p1["id"], "question": "Hi?"})
            assert "caregiver access required" in recv_until(pat1, "error")["message"].lower()
            pat1.send_json({"type": "reply", "requestId": "x", "replyText": "Hi"})
            assert "caregiver access required" in recv_until(pat1, "error")["message"].lower()

            # Patient 1 cannot subscribe to patient 2.
            pat1.send_json({"type": "subscribe", "patientId": p2["id"]})
            assert "only caregivers" in recv_until(pat1, "error")["message"].lower()

            # Patient 1 creates ask? No. Caregiver asks patient 2; patient 1 cannot answer it.
            with _connect_patient(client, app, p2["id"], paired2["device"]["id"]) as pat2:
                recv_until(pat2, "sync")
                cg_a.send_json({"type": "subscribe", "patientId": p2["id"]})
                recv_until(cg_a, "sync")
                cg_a.send_json({"type": "ask", "patientId": p2["id"], "question": "Comfortable?"})
                ask2 = recv_until(pat2, "ask:new")
                ask_id = ask2["ask"]["askId"]
                pat1.send_json({"type": "answer", "askId": ask_id, "value": "no"})
                err = recv_until(pat1, "error")
                assert "question not found" in err["message"].lower()
                assert repo.get_ask(ask_id)["answer"] is None
                pat2.send_json({"type": "answer", "askId": ask_id, "value": "yes"})
                assert recv_until(pat2, "answer:new")["ask"]["answer"] == "yes"


def test_ws_data_persists_across_app_restart(client, app, repo):
    from fastapi.testclient import TestClient

    from backend.main import create_app

    patient = create_patient_via_admin(client, app, repo, caregiver_ids=["cg-a"])
    paired = pair_patient(client, app, repo, patient["id"])
    with _connect_patient(client, app, patient["id"], paired["device"]["id"]) as pat:
        recv_until(pat, "sync")
        pat.send_json({"type": "request", "needId": "safe_discomfort", "level": "safety", "language": "en", "selectionMethod": "pointer_dwell"})
        recv_until(pat, "request:new")

    # New app instance over the same repository (simulates process restart with DB).
    app2 = create_app(repo=repo)
    client2 = TestClient(app2)
    act_as(app2, repo, "admin-1")
    resp = client2.get(f"/api/admin/patients/{patient['id']}/requests")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 1
    assert rows[0]["needId"] == "safe_discomfort"
    assert rows[0]["urgency"] == "urgent"
