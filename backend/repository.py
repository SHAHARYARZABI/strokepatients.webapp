"""Supabase PostgREST repository (server-side, secret key only).

All authorization is enforced by FastAPI before these methods are called.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.supabase_client import SupabaseClient, SupabaseError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _eq(value: Any) -> str:
    return f"eq.{value}"


class SupabaseRepository:
    def __init__(self, client: SupabaseClient, publishable_key: str = "") -> None:
        self.db = client
        self.publishable_key = publishable_key

    # -- profiles / caregivers --------------------------------------------
    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select("profiles", {"id": _eq(profile_id), "limit": "1"})
        if not rows:
            return None
        profile = rows[0]
        if profile.get("role") == "caregiver":
            cg = self.db.select("caregivers", {"id": _eq(profile_id), "limit": "1"})
            if cg:
                profile = {
                    **profile,
                    "phone": cg[0].get("phone"),
                    "can_create_patients": cg[0].get("can_create_patients", True),
                    "caregiver_active": cg[0].get("is_active", True),
                }
        return profile

    def get_profile_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select("profiles", {"email": _eq(email), "limit": "1"})
        return rows[0] if rows else None

    def create_caregiver_account(
        self,
        email: str,
        display_name: str,
        phone: Optional[str],
        password: str,
        can_create_patients: bool,
    ) -> Dict[str, Any]:
        user = self.db.auth_create_user(email, password, display_name)
        user_id = user["id"]
        try:
            self.db.insert("profiles", {"id": user_id, "email": email, "display_name": display_name, "role": "caregiver"})
            self.db.insert("caregivers", {"id": user_id, "phone": phone, "can_create_patients": can_create_patients})
        except Exception:
            try:
                self.db.auth_delete_user(user_id)
            except Exception:
                pass
            raise
        return self.get_profile(user_id) or {"id": user_id, "email": email, "display_name": display_name, "role": "caregiver", "is_active": True}

    def list_caregivers(self) -> List[Dict[str, Any]]:
        profiles = self.db.select(
            "profiles",
            {"role": _eq("caregiver"), "order": "created_at.desc", "select": "*,caregivers(phone,can_create_patients,is_active)"},
        )
        links = self.db.select(
            "patient_caregivers",
            {"is_active": _eq("true"), "select": "caregiver_id,patient_id"},
        )
        counts: Dict[str, int] = {}
        for link in links:
            counts[link["caregiver_id"]] = counts.get(link["caregiver_id"], 0) + 1
        out: List[Dict[str, Any]] = []
        for p in profiles:
            cg = p.get("caregivers") or {}
            out.append(
                {
                    **p,
                    "phone": cg.get("phone"),
                    "can_create_patients": cg.get("can_create_patients", True),
                    "patient_count": counts.get(p["id"], 0),
                }
            )
        return out

    def update_caregiver(self, profile_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        profile_patch: Dict[str, Any] = {}
        cg_patch: Dict[str, Any] = {}
        if "display_name" in patch:
            profile_patch["display_name"] = patch["display_name"]
        if "phone" in patch:
            cg_patch["phone"] = patch["phone"]
        if "can_create_patients" in patch:
            cg_patch["can_create_patients"] = bool(patch["can_create_patients"])
        if profile_patch:
            self.db.update("profiles", {"id": _eq(profile_id)}, profile_patch)
        if cg_patch:
            self.db.update("caregivers", {"id": _eq(profile_id)}, cg_patch)
        return self.get_profile(profile_id)

    def set_caregiver_active(self, profile_id: str, active: bool) -> Optional[Dict[str, Any]]:
        self.db.auth_set_banned(profile_id, not active)
        self.db.update("profiles", {"id": _eq(profile_id)}, {"is_active": active})
        self.db.update("caregivers", {"id": _eq(profile_id)}, {"is_active": active})
        if not active:
            self._deactivate_all_tokens(profile_id)
        return self.get_profile(profile_id)

    def _deactivate_all_tokens(self, profile_id: str) -> None:
        self.db.update(
            "caregiver_device_tokens",
            {"profile_id": _eq(profile_id), "is_active": _eq("true")},
            {"is_active": False},
        )

    def get_profiles_by_ids(self, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not ids:
            return {}
        rows = self.db.select("profiles", {"id": f"in.({','.join(ids)})"})
        return {r["id"]: r for r in rows}

    # -- patients ----------------------------------------------------------
    def create_patient(self, fields: Dict[str, Any], actor_id: str, auto_assign: bool) -> Dict[str, Any]:
        from backend.security import new_patient_code

        last_error: Optional[Exception] = None
        for _ in range(5):
            row = {
                "patient_code": new_patient_code(),
                "display_name": fields["display_name"],
                "preferred_language": fields.get("preferred_language", "en"),
                "selection_method": fields.get("selection_method", "pointer_dwell"),
                "notes": fields.get("notes"),
                "created_by": actor_id,
                "status": "pending_assignment",
            }
            try:
                created = self.db.insert("patients", row)
                break
            except SupabaseError as exc:
                if exc.code == "23505":
                    last_error = exc
                    continue
                raise
        else:
            raise last_error or SupabaseError(500, "patient_code_generation_failed")
        patient = created[0] if isinstance(created, list) else created
        if auto_assign:
            try:
                self.db.insert(
                    "patient_caregivers",
                    {
                        "patient_id": patient["id"],
                        "caregiver_id": actor_id,
                        "assigned_by": actor_id,
                    },
                )
            except Exception:
                try:
                    self.db.delete("patients", {"id": _eq(patient["id"])})
                except Exception:
                    pass
                raise
        return patient

    def get_patient(self, patient_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select("patients", {"id": _eq(patient_id), "limit": "1"})
        return rows[0] if rows else None

    def list_patients_admin(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"order": "created_at.desc"}
        if status:
            params["status"] = _eq(status)
        return self.db.select("patients", params)

    def list_patients_for_caregiver(self, caregiver_id: str) -> List[Dict[str, Any]]:
        rows = self.db.select(
            "patient_caregivers",
            {
                "caregiver_id": _eq(caregiver_id),
                "is_active": _eq("true"),
                "select": "*,patients(*)",
                "order": "assigned_at.desc",
            },
        )
        out: List[Dict[str, Any]] = []
        for link in rows:
            patient = link.get("patients")
            if patient:
                out.append({**patient, "assignment": link})
        return out

    def update_patient(self, patient_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rows = self.db.update("patients", {"id": _eq(patient_id)}, patch)
        return rows[0] if rows else self.get_patient(patient_id)

    def get_assignment(self, patient_id: str, caregiver_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select(
            "patient_caregivers",
            {
                "patient_id": _eq(patient_id),
                "caregiver_id": _eq(caregiver_id),
                "is_active": _eq("true"),
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def list_assignments(self, patient_id: str) -> List[Dict[str, Any]]:
        rows = self.db.select(
            "patient_caregivers",
            {
                "patient_id": _eq(patient_id),
                "is_active": _eq("true"),
                "order": "assigned_at.asc",
                "select": "*,caregivers(id,phone,is_active,profiles(id,email,display_name,role,is_active))",
            },
        )
        return rows

    def list_all_assignments(self) -> List[Dict[str, Any]]:
        return self.db.select(
            "patient_caregivers",
            {
                "is_active": _eq("true"),
                "select": "*,caregivers(id,profiles(id,email,display_name,role,is_active))",
            },
        )

    def assign_caregiver(
        self, patient_id: str, caregiver_id: str, permissions: Dict[str, Any], actor_id: str
    ) -> Dict[str, Any]:
        perms = {
            "can_receive_requests": bool(permissions.get("can_receive_requests", True)),
            "can_reply": bool(permissions.get("can_reply", True)),
            "can_ask": bool(permissions.get("can_ask", True)),
            "can_manage_devices": bool(permissions.get("can_manage_devices", True)),
        }
        existing = self.db.select(
            "patient_caregivers",
            {"patient_id": _eq(patient_id), "caregiver_id": _eq(caregiver_id), "limit": "1"},
        )
        if existing:
            row = self.db.update(
                "patient_caregivers",
                {"id": _eq(existing[0]["id"])},
                {**perms, "is_active": True, "removed_at": None, "assigned_by": actor_id, "assigned_at": _now()},
            )
            return row[0]
        rows = self.db.insert(
            "patient_caregivers",
            {"patient_id": patient_id, "caregiver_id": caregiver_id, "assigned_by": actor_id, **perms},
        )
        return rows[0]

    def update_assignment(self, patient_id: str, caregiver_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rows = self.db.update(
            "patient_caregivers",
            {"patient_id": _eq(patient_id), "caregiver_id": _eq(caregiver_id), "is_active": _eq("true")},
            patch,
        )
        return rows[0] if rows else None

    def remove_assignment(self, patient_id: str, caregiver_id: str) -> bool:
        rows = self.db.update(
            "patient_caregivers",
            {"patient_id": _eq(patient_id), "caregiver_id": _eq(caregiver_id), "is_active": _eq("true")},
            {"is_active": False, "removed_at": _now()},
        )
        return bool(rows)

    # -- pairing / devices / sessions --------------------------------------
    def create_pairing(
        self, patient_id: str, created_by: str, code_hash: str, token_hash: str, expires_at: str
    ) -> Dict[str, Any]:
        rows = self.db.insert(
            "patient_pairing_codes",
            {
                "patient_id": patient_id,
                "created_by": created_by,
                "code_hash": code_hash,
                "token_hash": token_hash,
                "expires_at": expires_at,
            },
        )
        return rows[0]

    def get_pairing(self, *, code_hash: Optional[str] = None, token_hash: Optional[str] = None) -> Optional[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "used_at": "is.null",
            "expires_at": f"gt.{_now()}",
            "limit": "1",
        }
        if code_hash:
            params["code_hash"] = _eq(code_hash)
        elif token_hash:
            params["token_hash"] = _eq(token_hash)
        else:
            return None
        rows = self.db.select("patient_pairing_codes", params)
        return rows[0] if rows else None

    def mark_pairing_used(self, pairing_id: str) -> bool:
        rows = self.db.update(
            "patient_pairing_codes",
            {"id": _eq(pairing_id), "used_at": "is.null"},
            {"used_at": _now()},
        )
        return bool(rows)

    def create_device_with_session(
        self,
        patient_id: str,
        device_label: str,
        device_token_hash: Optional[str],
        session_token_hash: str,
        expires_at: str,
    ) -> Dict[str, Any]:
        devices = self.db.insert(
            "patient_devices",
            {"patient_id": patient_id, "device_label": device_label, "device_token_hash": device_token_hash},
        )
        device = devices[0]
        sessions = self.db.insert(
            "device_sessions",
            {
                "patient_device_id": device["id"],
                "session_token_hash": session_token_hash,
                "expires_at": expires_at,
            },
        )
        return {"device": device, "session": sessions[0]}

    def get_session_by_token_hash(self, token_hash: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select(
            "device_sessions",
            {
                "session_token_hash": _eq(token_hash),
                "limit": "1",
                "select": "*,patient_devices(id,patient_id,device_label,status,revoked_at,last_seen_at,patients(*))",
            },
        )
        if not rows:
            return None
        row = rows[0]
        device = row.get("patient_devices") or {}
        patient = device.get("patients")
        return {**row, "device": device, "patient": patient}

    def refresh_session(self, session_id: str, expires_at: str) -> None:
        self.db.update("device_sessions", {"id": _eq(session_id)}, {"expires_at": expires_at})

    def touch_session(self, session_id: str) -> None:
        self.db.update("device_sessions", {"id": _eq(session_id)}, {"last_seen_at": _now()})

    def touch_device(self, device_id: str) -> None:
        self.db.update("patient_devices", {"id": _eq(device_id)}, {"last_seen_at": _now()})

    def list_devices(self, patient_id: str) -> List[Dict[str, Any]]:
        return self.db.select(
            "patient_devices",
            {
                "patient_id": _eq(patient_id),
                "order": "created_at.desc",
                "select": "id,patient_id,device_label,status,last_seen_at,revoked_at,created_at",
            },
        )

    def get_device(self, device_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select("patient_devices", {"id": _eq(device_id), "limit": "1"})
        return rows[0] if rows else None

    def revoke_device(self, device_id: str) -> bool:
        rows = self.db.update(
            "patient_devices",
            {"id": _eq(device_id), "status": _eq("active")},
            {"status": "revoked", "revoked_at": _now()},
        )
        if not rows:
            return False
        self.db.update(
            "device_sessions",
            {"patient_device_id": _eq(device_id), "revoked_at": "is.null"},
            {"revoked_at": _now()},
        )
        return True

    def revoke_patient_devices(self, patient_id: str) -> None:
        devices = self.db.select("patient_devices", {"patient_id": _eq(patient_id), "status": _eq("active"), "select": "id"})
        for device in devices:
            self.revoke_device(device["id"])

    # -- requests ----------------------------------------------------------
    def insert_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rows = self.db.insert("patient_requests", row)
        return rows[0]

    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select("patient_requests", {"id": _eq(request_id), "limit": "1"})
        return rows[0] if rows else None

    def update_request(self, request_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rows = self.db.update("patient_requests", {"id": _eq(request_id)}, patch)
        return rows[0] if rows else None

    def list_requests(self, patient_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        return self.db.select(
            "patient_requests",
            {"patient_id": _eq(patient_id), "order": "created_at.desc", "limit": str(limit)},
        )

    def list_replies(self, request_ids: List[str]) -> List[Dict[str, Any]]:
        if not request_ids:
            return []
        return self.db.select(
            "request_replies",
            {"request_id": f"in.({','.join(request_ids)})", "order": "created_at.asc"},
        )

    def list_asks_for_requests(self, request_ids: List[str]) -> List[Dict[str, Any]]:
        if not request_ids:
            return []
        return self.db.select(
            "request_ask_events",
            {"request_id": f"in.({','.join(request_ids)})", "order": "created_at.asc"},
        )

    def insert_reply(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rows = self.db.insert("request_replies", row)
        return rows[0]

    def insert_ask(self, row: Dict[str, Any]) -> Dict[str, Any]:
        rows = self.db.insert("request_ask_events", row)
        return rows[0]

    def get_ask(self, ask_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select("request_ask_events", {"id": _eq(ask_id), "limit": "1"})
        return rows[0] if rows else None

    def get_active_ask(self, patient_id: str) -> Optional[Dict[str, Any]]:
        rows = self.db.select(
            "request_ask_events",
            {"patient_id": _eq(patient_id), "answer": "is.null", "order": "created_at.desc", "limit": "1"},
        )
        return rows[0] if rows else None

    def answer_ask(self, ask_id: str, patient_id: str, value: str) -> Optional[Dict[str, Any]]:
        rows = self.db.update(
            "request_ask_events",
            {"id": _eq(ask_id), "patient_id": _eq(patient_id), "answer": "is.null"},
            {"answer": value, "answered_at": _now()},
        )
        if not rows:
            return None
        ask = rows[0]
        if ask.get("request_id"):
            self.db.update(
                "patient_requests",
                {"id": _eq(ask["request_id"]), "patient_id": _eq(patient_id)},
                {"stage": "answered"},
            )
        return ask

    def list_history(self, patient_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        return self.db.select(
            "communication_history",
            {"patient_id": _eq(patient_id), "order": "created_at.desc", "limit": str(limit)},
        )

    def insert_history(self, row: Dict[str, Any]) -> None:
        self.db.insert("communication_history", row, returning=False)

    def increment_usage(self, patient_id: str, need_id: str) -> None:
        self.db.rpc("increment_need_usage", {"p_patient": patient_id, "p_need": need_id})

    def get_usage(self, patient_id: str) -> List[Dict[str, Any]]:
        return self.db.select("patient_need_usage", {"patient_id": _eq(patient_id)})

    def set_feedback(self, request_id: str, patient_id: str, feedback: Optional[str]) -> None:
        request = self.update_request(request_id, {"feedback": feedback})
        need_id = request.get("need_id") if request else None
        if not need_id or feedback not in ("helpful", "needs_edit"):
            return
        rows = self.db.select(
            "patient_need_usage",
            {"patient_id": _eq(patient_id), "need_id": _eq(need_id), "limit": "1"},
        )
        delta = 1.0 if feedback == "helpful" else -0.5
        current = float(rows[0].get("feedback_bonus") or 0) if rows else 0.0
        bonus = max(-2.0, min(5.0, current + delta))
        if rows:
            self.db.update(
                "patient_need_usage",
                {"patient_id": _eq(patient_id), "need_id": _eq(need_id)},
                {"feedback_bonus": bonus},
            )
        else:
            self.db.insert(
                "patient_need_usage",
                {"patient_id": patient_id, "need_id": need_id, "usage_count": 0, "feedback_bonus": bonus},
            )

    def reset_usage(self, patient_id: str) -> None:
        self.db.delete("patient_need_usage", {"patient_id": _eq(patient_id)})

    # -- notifications -----------------------------------------------------
    def insert_notifications(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not rows:
            return []
        return self.db.insert("notifications", rows, on_conflict="dedupe_key", merge=True)

    def get_caregiver_tokens(self, profile_ids: List[str]) -> List[Dict[str, Any]]:
        if not profile_ids:
            return []
        return self.db.select(
            "caregiver_device_tokens",
            {"profile_id": f"in.({','.join(profile_ids)})", "is_active": _eq("true")},
        )

    def upsert_device_token(self, profile_id: str, token: str, platform: str) -> Dict[str, Any]:
        rows = self.db.insert(
            "caregiver_device_tokens",
            {"profile_id": profile_id, "fcm_token": token, "platform": platform, "is_active": True, "last_seen_at": _now()},
            on_conflict="fcm_token",
            merge=True,
        )
        return rows[0]

    def deactivate_device_token(self, profile_id: str, token_id: Optional[str] = None, token: Optional[str] = None) -> None:
        filters: Dict[str, Any] = {"profile_id": _eq(profile_id)}
        if token_id:
            filters["id"] = _eq(token_id)
        elif token:
            filters["fcm_token"] = _eq(token)
        else:
            return
        self.db.update("caregiver_device_tokens", filters, {"is_active": False})

    def deactivate_token_by_value(self, token: str) -> None:
        self.db.update("caregiver_device_tokens", {"fcm_token": _eq(token)}, {"is_active": False})

    def list_notifications(self, recipient_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        return self.db.select(
            "notifications",
            {"recipient_profile_id": _eq(recipient_id), "order": "created_at.desc", "limit": str(limit)},
        )

    def list_all_notifications(self, limit: int = 100) -> List[Dict[str, Any]]:
        return self.db.select(
            "notifications",
            {"order": "created_at.desc", "limit": str(limit), "select": "*,profiles(display_name,email)"},
        )

    def update_notification(self, notification_id: str, patch: Dict[str, Any]) -> None:
        self.db.update("notifications", {"id": _eq(notification_id)}, patch)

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
        self.db.insert(
            "audit_logs",
            {
                "actor_profile_id": actor_id,
                "actor_role": actor_role,
                "action": action,
                "entity_type": entity_type,
                "entity_id": str(entity_id) if entity_id else None,
                "metadata": metadata or {},
            },
            returning=False,
        )

    def list_audit(self, limit: int = 100, action: Optional[str] = None) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "order": "created_at.desc",
            "limit": str(limit),
            "select": "*,profiles(display_name,email)",
        }
        if action:
            params["action"] = _eq(action)
        return self.db.select("audit_logs", params)

    def get_app_settings(self) -> Dict[str, Any]:
        rows = self.db.select("app_settings", {"order": "key.asc"})
        return {r["key"]: r.get("value") for r in rows}

    def update_app_settings(self, patch: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
        rows = [{"key": k, "value": v, "updated_by": actor_id} for k, v in patch.items()]
        if rows:
            self.db.insert("app_settings", rows, on_conflict="key", merge=True)
        return self.get_app_settings()

    def counts(self) -> Dict[str, int]:
        return {
            "patients": self.db.count("patients"),
            "caregivers": self.db.count("profiles", {"role": _eq("caregiver")}),
            "activeDevices": self.db.count("patient_devices", {"status": _eq("active")}),
            "openRequests": self.db.count("patient_requests", {"stage": "in.(created,delivered)"}),
            "activeAssignments": self.db.count("patient_caregivers", {"is_active": _eq("true")}),
        }

    # -- auth --------------------------------------------------------------
    def logout_access_token(self, token: str) -> None:
        """Revoke the Supabase Auth session (refresh token) for this access token."""
        if not token or not self.publishable_key:
            return
        try:
            self.db.auth_logout(token, self.publishable_key)
        except Exception:
            pass

    def cleanup(self) -> None:
        self.db.close()
