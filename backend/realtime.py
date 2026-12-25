"""Authenticated, patient-scoped WebSocket endpoint.

Replaces the old global broadcast manager. Every event is authorized against
the caller's ticket identity (patient device or staff profile) and, for staff,
an active patient assignment. Events are persisted before fan-out.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketDisconnected, WebSocketState

from backend.domain import ask_public, build_sync_payload, serialize_request, settings_from_patient
from backend.llm_service import generate_assistive_message
from backend.schemas import PreferencesPatch
from backend.services import iso, notify_new_request, now_utc
from backend.ws_manager import Connection

ALLOWED_METHODS = {"pointer_dwell", "voice", "key_button", "blink_scan", "eye_gaze", "face_switch"}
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


class WsError(Exception):
    pass


def _state_for(state, patient_id: str) -> Dict[str, Any]:
    repo = state.repo
    patient = repo.get_patient(patient_id)
    if not patient:
        raise WsError("Patient not found")
    requests = repo.list_requests(patient_id, 50)
    ids = [r["id"] for r in requests]
    return build_sync_payload(
        state.catalog,
        patient,
        requests,
        repo.list_replies(ids),
        repo.list_asks_for_requests(ids),
        repo.get_usage(patient_id),
        repo.get_active_ask(patient_id),
        state.ws.presence(patient_id),
    )


def _serialize_one(state, patient_id: str, row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    rid = row["id"]
    return serialize_request(
        row, state.catalog, state.repo.list_replies([rid]), state.repo.list_asks_for_requests([rid])
    )


def _authorize_staff(state, conn: Connection, patient_id: str, permission: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if conn.role == "admin":
        if not state.repo.get_patient(patient_id):
            raise WsError("Patient not found")
        return None
    if conn.role == "caregiver":
        link = state.repo.get_assignment(patient_id, conn.profile_id or "")
        if not link:
            raise WsError("Not authorized for this patient")
        if permission and not link.get(permission):
            raise WsError("Not permitted for this patient")
        return link
    raise WsError("Not authorized")


def _require_patient(conn: Connection) -> str:
    if conn.role != "patient" or not conn.patient_id:
        raise WsError("Patient session required")
    return conn.patient_id


async def _handle_message(state, conn: Connection, msg: Dict[str, Any]) -> None:
    mtype = msg.get("type")
    repo = state.repo

    if mtype == "ping":
        await state.ws.send_to_conn(conn, {"type": "pong"})
        return

    if mtype == "join":
        # Role comes only from the ticket. Any role field in the message is ignored.
        if conn.role == "patient":
            await state.ws.send_to_conn(conn, _state_for(state, conn.patient_id or ""))
        else:
            await state.ws.send_to_conn(conn, {"type": "connected", "role": conn.role})
        return

    if mtype == "subscribe":
        if conn.role not in ("caregiver", "admin"):
            raise WsError("Only caregivers can subscribe to a patient")
        patient_id = str(msg.get("patientId") or "")
        _authorize_staff(state, conn, patient_id)
        state.ws.subscribe(conn, patient_id)
        await state.ws.send_to_conn(conn, _state_for(state, patient_id))
        await state.ws.broadcast_presence(patient_id)
        return

    if mtype == "unsubscribe":
        patient_id = str(msg.get("patientId") or "")
        conn.subscribed.discard(patient_id)
        return

    if mtype == "request":
        patient_id = _require_patient(conn)
        need_id = msg.get("needId")
        is_else = bool(msg.get("isSomethingElse", False))
        need = state.catalog.needs_by_id.get(need_id) if isinstance(need_id, str) else None
        if not need and not is_else:
            raise WsError("Unknown need requested.")
        level = need["level"] if need else str(msg.get("level") or "physiological")
        if level not in state.catalog.level_ids:
            level = "physiological"
        language = "ur" if msg.get("language") == "ur" else "en"
        method = str(msg.get("selectionMethod") or "pointer_dwell")
        if method not in ALLOWED_METHODS:
            method = "pointer_dwell"
        patient = repo.get_patient(patient_id)
        if not patient:
            raise WsError("Patient not found")
        llm = await generate_assistive_message(
            need=need, level=level, language=language, is_something_else=is_else
        )
        staff_online = any(c.role in ("caregiver", "admin") for c in state.ws.room(patient_id))
        stage = "delivered" if staff_online else "created"
        need_name = need["name"] if need else {"en": "Something Else", "ur": "Kuch Aur"}
        row = {
            "patient_id": patient_id,
            "need_id": need["id"] if need else None,
            "level": level,
            "need_name_en": need_name["en"],
            "need_name_ur": need_name["ur"],
            "is_something_else": is_else,
            "urgency": need["urgency"] if need else "high",
            "message_text": str(llm["message"])[:500],
            "language": language,
            "selection_method": method,
            "source": str(llm.get("source") or "template")[:40],
            "latency_ms": int(llm.get("latencyMs") or 0),
            "fallback_reason": (str(llm["fallbackReason"])[:200] if llm.get("fallbackReason") else None),
            "stage": stage,
            "created_by_device_id": conn.device_id,
        }
        request_row = repo.insert_request(row)
        repo.insert_history(
            {
                "patient_id": patient_id,
                "request_id": request_row["id"],
                "actor_type": "patient",
                "actor_id": None,
                "event_type": "request.created",
                "payload": {
                    "needId": row["need_id"],
                    "urgency": row["urgency"],
                    "stage": stage,
                    "source": row["source"],
                    "isSomethingElse": is_else,
                },
            }
        )
        if row["need_id"]:
            repo.increment_usage(patient_id, row["need_id"])
        try:
            notify_new_request(state, patient, request_row)
        except Exception as exc:  # push must never block the request
            print(f"[push] notification failed: {type(exc).__name__}")
        await state.ws.send_to_conn(conn, {"type": "request:ack", "requestId": request_row["id"], "stage": stage})
        payload = _state_for(state, patient_id)
        serialized = next((r for r in payload["requests"] if r["id"] == request_row["id"]), None) or _serialize_one(
            state, patient_id, request_row
        )
        await state.ws.send_to_patient(
            patient_id,
            {
                "type": "request:new",
                "request": serialized,
                "usageCounts": payload["usageCounts"],
                "orderedNeedIds": payload["orderedNeedIds"],
                "suggestions": payload["suggestions"],
                "historyCount": payload["historyCount"],
            },
        )
        return

    if mtype == "ask":
        if conn.role not in ("caregiver", "admin"):
            raise WsError("Caregiver access required")
        question = str(msg.get("question") or "").strip()[:220]
        if not question:
            raise WsError("Question is required")
        request_id = msg.get("requestId") if isinstance(msg.get("requestId"), str) and msg.get("requestId") else None
        patient_id = msg.get("patientId") if isinstance(msg.get("patientId"), str) else None
        request_row = None
        if request_id:
            request_row = repo.get_request(request_id)
            if not request_row:
                raise WsError("Request not found")
            if patient_id and patient_id != request_row["patient_id"]:
                raise WsError("Request not found")
            patient_id = request_row["patient_id"]
        if not patient_id:
            raise WsError("patientId is required")
        _authorize_staff(state, conn, patient_id, "can_ask")
        language = "ur" if msg.get("language") == "ur" else "en"
        ask_row = repo.insert_ask(
            {
                "request_id": request_id,
                "patient_id": patient_id,
                "asked_by": conn.profile_id,
                "question": question,
                "language": language,
            }
        )
        repo.insert_history(
            {
                "patient_id": patient_id,
                "request_id": request_id,
                "actor_type": conn.role,
                "actor_id": conn.profile_id,
                "event_type": "ask.created",
                "payload": {"askId": ask_row["id"], "question": question},
            }
        )
        await state.ws.send_to_patient(
            patient_id,
            {
                "type": "ask:new",
                "ask": ask_public(ask_row),
                "request": _serialize_one(state, patient_id, request_row),
            },
        )
        await state.ws.send_to_conn(conn, {"type": "ask:ack", "askId": ask_row["id"]})
        return

    if mtype == "answer":
        patient_id = _require_patient(conn)
        value = msg.get("value")
        if value not in ("yes", "no"):
            raise WsError("Answer must be yes or no")
        ask_id = msg.get("askId")
        if not ask_id:
            active = repo.get_active_ask(patient_id)
            ask_id = active["id"] if active else None
        if not ask_id:
            raise WsError("No active question")
        ask_row = repo.get_ask(str(ask_id))
        if not ask_row or ask_row.get("patient_id") != patient_id:
            raise WsError("Question not found")
        updated_ask = repo.answer_ask(str(ask_id), patient_id, value)
        if not updated_ask:
            raise WsError("Question already answered")
        repo.insert_history(
            {
                "patient_id": patient_id,
                "request_id": updated_ask.get("request_id"),
                "actor_type": "patient",
                "actor_id": None,
                "event_type": "ask.answered",
                "payload": {"askId": ask_id, "requestId": updated_ask.get("request_id"), "answer": value},
            }
        )
        request_row = repo.get_request(updated_ask["request_id"]) if updated_ask.get("request_id") else None
        await state.ws.send_to_conn(conn, {"type": "answer:ack", "askId": ask_id})
        await state.ws.send_to_patient(
            patient_id,
            {
                "type": "answer:new",
                "ask": ask_public(updated_ask),
                "request": _serialize_one(state, patient_id, request_row),
            },
        )
        return

    if mtype == "reply":
        if conn.role not in ("caregiver", "admin"):
            raise WsError("Caregiver access required")
        request_id = str(msg.get("requestId") or "")
        reply_text = str(msg.get("replyText") or "").strip()[:220]
        if not request_id or not reply_text:
            raise WsError("requestId and replyText are required")
        request_row = repo.get_request(request_id)
        if not request_row:
            raise WsError("Request not found")
        patient_id = request_row["patient_id"]
        _authorize_staff(state, conn, patient_id, "can_reply")
        reply = repo.insert_reply(
            {
                "request_id": request_id,
                "patient_id": patient_id,
                "caregiver_id": conn.profile_id,
                "reply_text": reply_text,
            }
        )
        stage = "closed" if msg.get("closeRequest") else "answered"
        patch: Dict[str, Any] = {"stage": stage}
        if stage == "closed":
            patch["closed_at"] = iso(now_utc())
        updated = repo.update_request(request_id, patch) or request_row
        repo.insert_history(
            {
                "patient_id": patient_id,
                "request_id": request_id,
                "actor_type": conn.role,
                "actor_id": conn.profile_id,
                "event_type": "reply.sent",
                "payload": {"replyId": reply["id"], "stage": stage},
            }
        )
        await state.ws.send_to_patient(
            patient_id,
            {
                "type": "reply:new",
                "request": _serialize_one(state, patient_id, updated),
                "replyText": reply_text,
                "timestamp": reply.get("created_at"),
            },
        )
        await state.ws.send_to_conn(conn, {"type": "reply:ack", "requestId": request_id})
        return

    if mtype == "request:close":
        if conn.role not in ("caregiver", "admin"):
            raise WsError("Caregiver access required")
        request_id = str(msg.get("requestId") or "")
        request_row = repo.get_request(request_id)
        if not request_row:
            raise WsError("Request not found")
        patient_id = request_row["patient_id"]
        _authorize_staff(state, conn, patient_id, "can_reply")
        updated = repo.update_request(request_id, {"stage": "closed", "closed_at": iso(now_utc())}) or request_row
        repo.insert_history(
            {
                "patient_id": patient_id,
                "request_id": request_id,
                "actor_type": conn.role,
                "actor_id": conn.profile_id,
                "event_type": "request.closed",
                "payload": {},
            }
        )
        payload = _state_for(state, patient_id)
        await state.ws.send_to_patient(
            patient_id,
            {
                "type": "request:update",
                "request": _serialize_one(state, patient_id, updated),
                "suggestions": payload["suggestions"],
            },
        )
        return

    if mtype == "request:feedback":
        patient_id = _require_patient(conn)
        request_id = str(msg.get("requestId") or "")
        feedback = msg.get("feedback")
        if feedback not in (None, "helpful", "needs_edit"):
            raise WsError("Invalid feedback")
        request_row = repo.get_request(request_id)
        if not request_row or request_row["patient_id"] != patient_id:
            raise WsError("Request not found")
        repo.set_feedback(request_id, patient_id, feedback)
        repo.insert_history(
            {
                "patient_id": patient_id,
                "request_id": request_id,
                "actor_type": "patient",
                "actor_id": None,
                "event_type": "request.feedback",
                "payload": {"feedback": feedback},
            }
        )
        updated = repo.get_request(request_id) or request_row
        payload = _state_for(state, patient_id)
        await state.ws.send_to_patient(
            patient_id,
            {
                "type": "request:update",
                "request": _serialize_one(state, patient_id, updated),
                "suggestions": payload["suggestions"],
            },
        )
        return

    if mtype == "settings:update":
        patient_id = _require_patient(conn)
        raw = msg.get("settings")
        if not isinstance(raw, dict):
            raise WsError("Invalid settings payload")
        filtered = {k: v for k, v in raw.items() if k in PREF_MAP}
        if not filtered:
            raise WsError("No supported settings provided")
        try:
            body = PreferencesPatch(**filtered)
        except Exception:
            raise WsError("Invalid settings value")
        data = body.model_dump(exclude_unset=True)
        patch = {PREF_MAP[k]: v for k, v in data.items() if k in PREF_MAP and v is not None}
        if not patch:
            raise WsError("No supported settings provided")
        updated = repo.update_patient(patient_id, patch)
        if not updated:
            raise WsError("Patient not found")
        settings = settings_from_patient(updated)
        await state.ws.send_to_patient(patient_id, {"type": "settings:update", "settings": settings})
        return

    if mtype == "order:reset":
        patient_id = _require_patient(conn)
        repo.reset_usage(patient_id)
        payload = _state_for(state, patient_id)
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
        return

    raise WsError("Unknown message type")


async def websocket_endpoint(ws: WebSocket) -> None:
    state = ws.app.state
    ticket_key = ws.query_params.get("ticket") or ""
    ticket = state.tickets.consume(ticket_key) if ticket_key else None
    if not ticket:
        await ws.accept()
        await ws.close(code=4401)
        return
    await ws.accept()

    role = ticket.get("role")
    conn = Connection(
        ws=ws,
        role=role,
        profile_id=ticket.get("profile_id"),
        patient_id=ticket.get("patient_id"),
        device_id=ticket.get("device_id"),
        session_id=ticket.get("session_id"),
    )
    if role == "patient":
        device = state.repo.get_device(conn.device_id or "")
        if not device or device.get("status") != "active":
            await ws.close(code=4401)
            return
    else:
        profile = state.repo.get_profile(conn.profile_id or "")
        if not profile or not profile.get("is_active"):
            await ws.close(code=4403)
            return

    state.ws.register(conn)
    try:
        if conn.role == "patient":
            await state.ws.send_to_conn(conn, _state_for(state, conn.patient_id or ""))
            await state.ws.broadcast_presence(conn.patient_id or "")
        else:
            await state.ws.send_to_conn(conn, {"type": "connected", "role": conn.role})

        while ws.client_state == WebSocketState.CONNECTED and ws.application_state == WebSocketState.CONNECTED:
            try:
                msg = await ws.receive_json()
            except (WebSocketDisconnect, WebSocketDisconnected):
                break
            except Exception:
                # Non-JSON input, or the socket was closed from another task
                # (device revoke / access removal). Never spin on a closed socket.
                if ws.client_state != WebSocketState.CONNECTED or ws.application_state != WebSocketState.CONNECTED:
                    break
                await state.ws.send_to_conn(conn, {"type": "error", "message": "Invalid message format."})
                if ws.application_state != WebSocketState.CONNECTED:
                    break
                continue
            if not isinstance(msg, dict):
                continue
            try:
                await _handle_message(state, conn, msg)
            except WsError as exc:
                await state.ws.send_to_conn(conn, {"type": "error", "message": str(exc)})
            except Exception as exc:
                print(f"[ws] handler error: {type(exc).__name__}")
                await state.ws.send_to_conn(conn, {"type": "error", "message": "Server error."})
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        state.ws.disconnect(conn)
        rooms = set()
        if conn.patient_id:
            rooms.add(conn.patient_id)
        rooms |= set(conn.subscribed)
        for pid in rooms:
            try:
                await state.ws.broadcast_presence(pid)
            except Exception:
                pass
