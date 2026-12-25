"""In-memory repository for tests and local demo mode (DATA_BACKEND=memory).

It mirrors SupabaseRepository. Data is NOT persistent and must never be used
for production. Used by automated tests and for UI demos when the Supabase
schema has not been applied yet.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.security import new_patient_code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id() -> str:
    return str(uuid.uuid4())


class MemoryRepository:
    def __init__(self) -> None:
        self.profiles: Dict[str, Dict[str, Any]] = {}
        self.caregivers: Dict[str, Dict[str, Any]] = {}
        self.patients: Dict[str, Dict[str, Any]] = {}
        self.patient_caregivers: Dict[str, Dict[str, Any]] = {}
        self.patient_pairing_codes: Dict[str, Dict[str, Any]] = {}
        self.patient_devices: Dict[str, Dict[str, Any]] = {}
        self.device_sessions: Dict[str, Dict[str, Any]] = {}
        self.patient_requests: Dict[str, Dict[str, Any]] = {}
        self.request_replies: Dict[str, Dict[str, Any]] = {}
        self.request_ask_events: Dict[str, Dict[str, Any]] = {}
        self.communication_history: List[Dict[str, Any]] = []
        self.notifications: Dict[str, Dict[str, Any]] = {}
        self.caregiver_device_tokens: Dict[str, Dict[str, Any]] = {}
        self.patient_need_usage: Dict[tuple, Dict[str, Any]] = {}
        self.audit_logs: List[Dict[str, Any]] = []
        self.app_settings: Dict[str, Any] = {"default_language": "en", "history_retention_days": 365}
        self._history_seq = 0
        self._audit_seq = 0

    # -- profiles / caregivers --------------------------------------------
    def add_profile(self, profile_id: str, email: str, display_name: str, role: str, is_active: bool = True) -> Dict[str, Any]:
        row = {
            "id": profile_id,
            "email": email,
            "display_name": display_name,
            "role": role,
            "is_active": is_active,
            "created_at": _now(),
            "updated_at": _now(),
        }
        self.profiles[profile_id] = row
        return row

    def add_caregiver(self, profile_id: str, email: str, display_name: str, can_create_patients: bool = True) -> Dict[str, Any]:
        self.add_profile(profile_id, email, display_name, "caregiver")
        self.caregivers[profile_id] = {
            "id": profile_id,
            "phone": None,
            "can_create_patients": can_create_patients,
            "is_active": True,
            "created_at": _now(),
        }
        return self.get_profile(profile_id)

    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        p = self.profiles.get(profile_id)
        if not p:
            return None
        out = dict(p)
        cg = self.caregivers.get(profile_id)
        if cg:
            out.update(
                {
                    "phone": cg.get("phone"),
                    "can_create_patients": cg.get("can_create_patients", True),
                    "caregiver_active": cg.get("is_active", True),
                }
            )
        return out

    def get_profile_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        for p in self.profiles.values():
            if p["email"].lower() == email.lower():
                return self.get_profile(p["id"])
        return None

    def create_caregiver_account(
        self, email: str, display_name: str, phone: Optional[str], password: str, can_create_patients: bool
    ) -> Dict[str, Any]:
        pid = _id()
        self.add_profile(pid, email, display_name, "caregiver")
        self.caregivers[pid] = {
            "id": pid,
            "phone": phone,
            "can_create_patients": can_create_patients,
            "is_active": True,
            "created_at": _now(),
        }
        return self.get_profile(pid)

    def list_caregivers(self) -> List[Dict[str, Any]]:
        counts: Dict[str, int] = {}
        for link in self.patient_caregivers.values():
            if link["is_active"]:
                counts[link["caregiver_id"]] = counts.get(link["caregiver_id"], 0) + 1
        out = []
        for pid, cg in self.caregivers.items():
            p = self.get_profile(pid)
            if p:
                out.append({**p, "patient_count": counts.get(pid, 0)})
        out.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        return out

    def update_caregiver(self, profile_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        p = self.profiles.get(profile_id)
        if not p:
            return None
        if "display_name" in patch:
            p["display_name"] = patch["display_name"]
        p["updated_at"] = _now()
        cg = self.caregivers.get(profile_id)
        if cg:
            if "phone" in patch:
                cg["phone"] = patch["phone"]
            if "can_create_patients" in patch:
                cg["can_create_patients"] = bool(patch["can_create_patients"])
        return self.get_profile(profile_id)

    def set_caregiver_active(self, profile_id: str, active: bool) -> Optional[Dict[str, Any]]:
        p = self.profiles.get(profile_id)
        if not p:
            return None
        p["is_active"] = active
        if profile_id in self.caregivers:
            self.caregivers[profile_id]["is_active"] = active
        if not active:
            for tok in self.caregiver_device_tokens.values():
                if tok["profile_id"] == profile_id:
                    tok["is_active"] = False
        return self.get_profile(profile_id)

    def get_profiles_by_ids(self, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        return {i: self.profiles[i] for i in ids if i in self.profiles}

    # -- patients ----------------------------------------------------------
    def create_patient(self, fields: Dict[str, Any], actor_id: str, auto_assign: bool) -> Dict[str, Any]:
        pid = _id()
        codes = {p["patient_code"] for p in self.patients.values()}
        code = new_patient_code()
        while code in codes:
            code = new_patient_code()
        row = {
            "id": pid,
            "patient_code": code,
            "display_name": fields["display_name"],
            "preferred_language": fields.get("preferred_language", "en"),
            "selection_method": fields.get("selection_method", "pointer_dwell"),
            "face_gesture": "smile",
            "face_threshold": 0.45,
            "blink_long_ms": 750,
            "gaze_dwell_ms": 1400,
            "scan_speed_sec": 3,
            "sound_enabled": True,
            "vibration_enabled": True,
            "adaptive_ordering": True,
            "notes": fields.get("notes"),
            "status": "pending_assignment",
            "created_by": actor_id,
            "created_at": _now(),
            "updated_at": _now(),
        }
        self.patients[pid] = row
        if auto_assign:
            self.assign_caregiver(pid, actor_id, {}, actor_id)
        return dict(row)

    def get_patient(self, patient_id: str) -> Optional[Dict[str, Any]]:
        p = self.patients.get(patient_id)
        return dict(p) if p else None

    def list_patients_admin(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = [dict(p) for p in self.patients.values() if not status or p["status"] == status]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return rows

    def list_patients_for_caregiver(self, caregiver_id: str) -> List[Dict[str, Any]]:
        out = []
        for link in self.patient_caregivers.values():
            if link["caregiver_id"] == caregiver_id and link["is_active"]:
                patient = self.patients.get(link["patient_id"])
                if patient:
                    out.append({**patient, "assignment": dict(link)})
        out.sort(key=lambda r: r.get("assigned_at") or r["created_at"], reverse=True)
        return out

    def update_patient(self, patient_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        p = self.patients.get(patient_id)
        if not p:
            return None
        p.update(patch)
        p["updated_at"] = _now()
        return dict(p)

    def get_assignment(self, patient_id: str, caregiver_id: str) -> Optional[Dict[str, Any]]:
        for link in self.patient_caregivers.values():
            if link["patient_id"] == patient_id and link["caregiver_id"] == caregiver_id and link["is_active"]:
                return dict(link)
        return None

    def _assignment_enriched(self, link: Dict[str, Any]) -> Dict[str, Any]:
        profile = self.profiles.get(link["caregiver_id"], {})
        return {
            **link,
            "caregivers": {
                "id": link["caregiver_id"],
                "profiles": dict(profile),
            },
        }

    def list_assignments(self, patient_id: str) -> List[Dict[str, Any]]:
        rows = [self._assignment_enriched(l) for l in self.patient_caregivers.values() if l["patient_id"] == patient_id and l["is_active"]]
        rows.sort(key=lambda r: r.get("assigned_at") or "")
        return rows

    def list_all_assignments(self) -> List[Dict[str, Any]]:
        return [self._assignment_enriched(l) for l in self.patient_caregivers.values() if l["is_active"]]

    def assign_caregiver(self, patient_id: str, caregiver_id: str, permissions: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
        perms = {
            "can_receive_requests": bool(permissions.get("can_receive_requests", True)),
            "can_reply": bool(permissions.get("can_reply", True)),
            "can_ask": bool(permissions.get("can_ask", True)),
            "can_manage_devices": bool(permissions.get("can_manage_devices", True)),
        }
        existing = None
        for link in self.patient_caregivers.values():
            if link["patient_id"] == patient_id and link["caregiver_id"] == caregiver_id:
                existing = link
                break
        if existing:
            existing.update(perms)
            existing.update({"is_active": True, "removed_at": None, "assigned_by": actor_id, "assigned_at": _now()})
            return dict(existing)
        row = {
            "id": _id(),
            "patient_id": patient_id,
            "caregiver_id": caregiver_id,
            "relationship_label": None,
            "is_active": True,
            "assigned_by": actor_id,
            "assigned_at": _now(),
            "removed_at": None,
            **perms,
        }
        self.patient_caregivers[row["id"]] = row
        return dict(row)

    def update_assignment(self, patient_id: str, caregiver_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        link = self.get_assignment(patient_id, caregiver_id)
        if not link:
            return None
        stored = self.patient_caregivers[link["id"]]
        stored.update(patch)
        return dict(stored)

    def remove_assignment(self, patient_id: str, caregiver_id: str) -> bool:
        link = self.get_assignment(patient_id, caregiver_id)
        if not link:
            return False
        stored = self.patient_caregivers[link["id"]]
        stored["is_active"] = False
        stored["removed_at"] = _now()
        return True

    # -- pairing / devices / sessions --------------------------------------
    def create_pairing(self, patient_id: str, created_by: str, code_hash: str, token_hash: str, expires_at: str) -> Dict[str, Any]:
        row = {
            "id": _id(),
            "patient_id": patient_id,
            "created_by": created_by,
            "code_hash": code_hash,
            "token_hash": token_hash,
            "expires_at": expires_at,
            "used_at": None,
            "created_at": _now(),
        }
        self.patient_pairing_codes[row["id"]] = row
        return dict(row)

    def get_pairing(self, *, code_hash: Optional[str] = None, token_hash: Optional[str] = None) -> Optional[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        for row in self.patient_pairing_codes.values():
            if row["used_at"]:
                continue
            try:
                exp = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if exp <= now:
                continue
            if code_hash and row["code_hash"] == code_hash:
                return dict(row)
            if token_hash and row["token_hash"] == token_hash:
                return dict(row)
        return None

    def mark_pairing_used(self, pairing_id: str) -> bool:
        row = self.patient_pairing_codes.get(pairing_id)
        if not row or row["used_at"]:
            return False
        row["used_at"] = _now()
        return True

    def create_device_with_session(
        self, patient_id: str, device_label: str, device_token_hash: Optional[str], session_token_hash: str, expires_at: str
    ) -> Dict[str, Any]:
        device = {
            "id": _id(),
            "patient_id": patient_id,
            "device_label": device_label,
            "device_token_hash": device_token_hash,
            "status": "active",
            "last_seen_at": None,
            "revoked_at": None,
            "created_at": _now(),
        }
        self.patient_devices[device["id"]] = device
        session = {
            "id": _id(),
            "patient_device_id": device["id"],
            "session_token_hash": session_token_hash,
            "created_at": _now(),
            "expires_at": expires_at,
            "last_seen_at": None,
            "revoked_at": None,
        }
        self.device_sessions[session["id"]] = session
        return {"device": dict(device), "session": dict(session)}

    def get_session_by_token_hash(self, token_hash: str) -> Optional[Dict[str, Any]]:
        for session in self.device_sessions.values():
            if session["session_token_hash"] != token_hash:
                continue
            device = self.patient_devices.get(session["patient_device_id"])
            patient = self.patients.get(device["patient_id"]) if device else None
            if not device or not patient:
                return None
            return {**session, "device": dict(device), "patient": dict(patient)}
        return None

    def refresh_session(self, session_id: str, expires_at: str) -> None:
        if session_id in self.device_sessions:
            self.device_sessions[session_id]["expires_at"] = expires_at

    def touch_session(self, session_id: str) -> None:
        if session_id in self.device_sessions:
            self.device_sessions[session_id]["last_seen_at"] = _now()

    def touch_device(self, device_id: str) -> None:
        if device_id in self.patient_devices:
            self.patient_devices[device_id]["last_seen_at"] = _now()

    def list_devices(self, patient_id: str) -> List[Dict[str, Any]]:
        keys = ("id", "patient_id", "device_label", "status", "last_seen_at", "revoked_at", "created_at")
        rows = [{k: d.get(k) for k in keys} for d in self.patient_devices.values() if d["patient_id"] == patient_id]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return rows

    def get_device(self, device_id: str) -> Optional[Dict[str, Any]]:
        d = self.patient_devices.get(device_id)
        return dict(d) if d else None

    def revoke_device(self, device_id: str) -> bool:
        device = self.patient_devices.get(device_id)
        if not device or device["status"] != "active":
            return False
        device["status"] = "revoked"
        device["revoked_at"] = _now()
        for session in self.device_sessions.values():
            if session["patient_device_id"] == device_id and not session["revoked_at"]:
                session["revoked_at"] = _now()
        return True

    def revoke_patient_devices(self, patient_id: str) -> None:
        for device in list(self.patient_devices.values()):
            if device["patient_id"] == patient_id:
                self.revoke_device(device["id"])

    # -- requests ----------------------------------------------------------
    def insert_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        record = {
            "id": _id(),
            "feedback": None,
            "stage": "created",
            "created_at": _now(),
            "updated_at": _now(),
            **row,
        }
        record.setdefault("created_at", _now())
        self.patient_requests[record["id"]] = record
        return dict(record)

    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        r = self.patient_requests.get(request_id)
        return dict(r) if r else None

    def update_request(self, request_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        r = self.patient_requests.get(request_id)
        if not r:
            return None
        r.update(patch)
        r["updated_at"] = _now()
        return dict(r)

    def list_requests(self, patient_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = [dict(r) for r in self.patient_requests.values() if r["patient_id"] == patient_id]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return rows[:limit]

    def list_replies(self, request_ids: List[str]) -> List[Dict[str, Any]]:
        ids = set(request_ids)
        rows = [dict(r) for r in self.request_replies.values() if r["request_id"] in ids]
        rows.sort(key=lambda r: r["created_at"])
        return rows

    def list_asks_for_requests(self, request_ids: List[str]) -> List[Dict[str, Any]]:
        ids = set(request_ids)
        rows = [dict(a) for a in self.request_ask_events.values() if a.get("request_id") in ids]
        rows.sort(key=lambda a: a["created_at"])
        return rows

    def insert_reply(self, row: Dict[str, Any]) -> Dict[str, Any]:
        record = {"id": _id(), "created_at": _now(), **row}
        self.request_replies[record["id"]] = record
        return dict(record)

    def insert_ask(self, row: Dict[str, Any]) -> Dict[str, Any]:
        record = {"id": _id(), "answer": None, "answered_at": None, "created_at": _now(), **row}
        self.request_ask_events[record["id"]] = record
        return dict(record)

    def get_ask(self, ask_id: str) -> Optional[Dict[str, Any]]:
        a = self.request_ask_events.get(ask_id)
        return dict(a) if a else None

    def get_active_ask(self, patient_id: str) -> Optional[Dict[str, Any]]:
        rows = [dict(a) for a in self.request_ask_events.values() if a["patient_id"] == patient_id and a.get("answer") is None]
        rows.sort(key=lambda a: a["created_at"], reverse=True)
        return rows[0] if rows else None

    def answer_ask(self, ask_id: str, patient_id: str, value: str) -> Optional[Dict[str, Any]]:
        ask = self.request_ask_events.get(ask_id)
        if not ask or ask["patient_id"] != patient_id or ask.get("answer") is not None:
            return None
        ask["answer"] = value
        ask["answered_at"] = _now()
        if ask.get("request_id") and ask["request_id"] in self.patient_requests:
            req = self.patient_requests[ask["request_id"]]
            if req["patient_id"] == patient_id:
                req["stage"] = "answered"
                req["updated_at"] = _now()
        return dict(ask)

    def list_history(self, patient_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        rows = [dict(h) for h in self.communication_history if h["patient_id"] == patient_id]
        rows.sort(key=lambda h: h["id"], reverse=True)
        return rows[:limit]

    def insert_history(self, row: Dict[str, Any]) -> None:
        self._history_seq += 1
        record = {
            "id": self._history_seq,
            "patient_id": row["patient_id"],
            "request_id": row.get("request_id"),
            "actor_type": row.get("actor_type", "system"),
            "actor_id": row.get("actor_id"),
            "event_type": row["event_type"],
            "payload": row.get("payload") or {},
            "created_at": _now(),
        }
        self.communication_history.append(record)

    def increment_usage(self, patient_id: str, need_id: str) -> None:
        key = (patient_id, need_id)
        entry = self.patient_need_usage.setdefault(
            key, {"patient_id": patient_id, "need_id": need_id, "usage_count": 0, "feedback_bonus": 0.0, "updated_at": _now()}
        )
        entry["usage_count"] += 1
        entry["updated_at"] = _now()

    def get_usage(self, patient_id: str) -> List[Dict[str, Any]]:
        return [dict(v) for v in self.patient_need_usage.values() if v["patient_id"] == patient_id]

    def set_feedback(self, request_id: str, patient_id: str, feedback: Optional[str]) -> None:
        req = self.patient_requests.get(request_id)
        if not req or req["patient_id"] != patient_id:
            return
        req["feedback"] = feedback
        need_id = req.get("need_id")
        if not need_id or feedback not in ("helpful", "needs_edit"):
            return
        key = (patient_id, need_id)
        entry = self.patient_need_usage.setdefault(
            key, {"patient_id": patient_id, "need_id": need_id, "usage_count": 0, "feedback_bonus": 0.0, "updated_at": _now()}
        )
        delta = 1.0 if feedback == "helpful" else -0.5
        entry["feedback_bonus"] = max(-2.0, min(5.0, float(entry["feedback_bonus"]) + delta))
        entry["updated_at"] = _now()

    def reset_usage(self, patient_id: str) -> None:
        for key in [k for k in self.patient_need_usage if k[0] == patient_id]:
            self.patient_need_usage.pop(key, None)

    # -- notifications -----------------------------------------------------
    def insert_notifications(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for row in rows:
            existing = next((n for n in self.notifications.values() if n.get("dedupe_key") == row.get("dedupe_key")), None)
            if existing:
                existing.update(row)
                out.append(dict(existing))
                continue
            record = {"id": _id(), "status": "pending", "created_at": _now(), "sent_at": None, "opened_at": None, **row}
            self.notifications[record["id"]] = record
            out.append(dict(record))
        return out

    def get_caregiver_tokens(self, profile_ids: List[str]) -> List[Dict[str, Any]]:
        ids = set(profile_ids)
        return [dict(t) for t in self.caregiver_device_tokens.values() if t["profile_id"] in ids and t["is_active"]]

    def upsert_device_token(self, profile_id: str, token: str, platform: str) -> Dict[str, Any]:
        existing = next((t for t in self.caregiver_device_tokens.values() if t["fcm_token"] == token), None)
        if existing:
            existing.update({"profile_id": profile_id, "platform": platform, "is_active": True, "last_seen_at": _now()})
            return dict(existing)
        row = {
            "id": _id(),
            "profile_id": profile_id,
            "platform": platform,
            "fcm_token": token,
            "is_active": True,
            "last_seen_at": _now(),
            "created_at": _now(),
        }
        self.caregiver_device_tokens[row["id"]] = row
        return dict(row)

    def deactivate_device_token(self, profile_id: str, token_id: Optional[str] = None, token: Optional[str] = None) -> None:
        for t in self.caregiver_device_tokens.values():
            if t["profile_id"] != profile_id:
                continue
            if token_id and t["id"] != token_id:
                continue
            if token and t["fcm_token"] != token:
                continue
            t["is_active"] = False

    def deactivate_token_by_value(self, token: str) -> None:
        for t in self.caregiver_device_tokens.values():
            if t["fcm_token"] == token:
                t["is_active"] = False

    def list_notifications(self, recipient_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = [dict(n) for n in self.notifications.values() if n["recipient_profile_id"] == recipient_id]
        rows.sort(key=lambda n: n["created_at"], reverse=True)
        return rows[:limit]

    def list_all_notifications(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = []
        for n in self.notifications.values():
            p = self.profiles.get(n["recipient_profile_id"], {})
            rows.append({**dict(n), "profiles": {"display_name": p.get("display_name"), "email": p.get("email")}})
        rows.sort(key=lambda n: n["created_at"], reverse=True)
        return rows[:limit]

    def update_notification(self, notification_id: str, patch: Dict[str, Any]) -> None:
        if notification_id in self.notifications:
            self.notifications[notification_id].update(patch)

    # -- audit / settings / counts ----------------------------------------
    def write_audit(
        self,
        actor_id: Optional[str],
        actor_role: str,
        action: str,
        entity_type: str,
        entity_id: Optional[str],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._audit_seq += 1
        self.audit_logs.append(
            {
                "id": self._audit_seq,
                "actor_profile_id": actor_id,
                "actor_role": actor_role,
                "action": action,
                "entity_type": entity_type,
                "entity_id": str(entity_id) if entity_id else None,
                "metadata": metadata or {},
                "created_at": _now(),
            }
        )

    def list_audit(self, limit: int = 100, action: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = []
        for a in reversed(self.audit_logs):
            if action and a["action"] != action:
                continue
            p = self.profiles.get(a.get("actor_profile_id") or "", {})
            rows.append({**dict(a), "profiles": {"display_name": p.get("display_name"), "email": p.get("email")}})
            if len(rows) >= limit:
                break
        return rows

    def get_app_settings(self) -> Dict[str, Any]:
        return dict(self.app_settings)

    def update_app_settings(self, patch: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
        self.app_settings.update(patch)
        return dict(self.app_settings)

    def counts(self) -> Dict[str, int]:
        return {
            "patients": len(self.patients),
            "caregivers": sum(1 for p in self.profiles.values() if p["role"] == "caregiver"),
            "activeDevices": sum(1 for d in self.patient_devices.values() if d["status"] == "active"),
            "openRequests": sum(1 for r in self.patient_requests.values() if r.get("stage") in ("created", "delivered")),
            "activeAssignments": sum(1 for l in self.patient_caregivers.values() if l["is_active"]),
        }

    # -- auth --------------------------------------------------------------
    def logout_access_token(self, token: str) -> None:
        return None

    def cleanup(self) -> None:
        return None
