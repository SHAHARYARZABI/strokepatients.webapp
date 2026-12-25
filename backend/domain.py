"""Shared domain helpers: response shaping, per-patient state and scoring."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.llm_service import get_provider_status
from backend.state_store import DEFAULT_SETTINGS, StateStore

SETTING_FIELDS = (
    "language",
    "selectionMethod",
    "faceGesture",
    "faceThreshold",
    "blinkLongMs",
    "gazeDwellMs",
    "scanSpeedSec",
    "soundEnabled",
    "vibrationEnabled",
    "adaptiveOrdering",
)


def _parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def settings_from_patient(row: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    merged.update(
        {
            "language": row.get("preferred_language") or merged["language"],
            "selectionMethod": row.get("selection_method") or merged["selectionMethod"],
            "faceGesture": row.get("face_gesture") or merged["faceGesture"],
            "faceThreshold": float(row.get("face_threshold") or merged["faceThreshold"]),
            "blinkLongMs": int(row.get("blink_long_ms") or merged["blinkLongMs"]),
            "gazeDwellMs": int(row.get("gaze_dwell_ms") or merged["gazeDwellMs"]),
            "scanSpeedSec": int(row.get("scan_speed_sec") or merged["scanSpeedSec"]),
            "soundEnabled": bool(row.get("sound_enabled", True)),
            "vibrationEnabled": bool(row.get("vibration_enabled", True)),
            "adaptiveOrdering": bool(row.get("adaptive_ordering", True)),
        }
    )
    return merged


def patient_public(row: Dict[str, Any], *, include_settings: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": row["id"],
        "patientCode": row.get("patient_code"),
        "displayName": row.get("display_name"),
        "preferredLanguage": row.get("preferred_language"),
        "selectionMethod": row.get("selection_method"),
        "notes": row.get("notes"),
        "status": row.get("status"),
        "createdBy": row.get("created_by"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }
    if include_settings:
        out["settings"] = settings_from_patient(row)
    return out


def profile_public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "email": row.get("email"),
        "displayName": row.get("display_name"),
        "role": row.get("role"),
        "isActive": bool(row.get("is_active", True)),
        "phone": row.get("phone"),
        "canCreatePatients": bool(row.get("can_create_patients", True)),
        "createdAt": row.get("created_at"),
    }


def assignment_public(row: Dict[str, Any]) -> Dict[str, Any]:
    caregiver = row.get("caregiver") or row.get("caregivers") or {}
    profile = caregiver.get("profiles") or caregiver.get("profile") or {}
    return {
        "id": row.get("id"),
        "patientId": row.get("patient_id"),
        "caregiverId": row.get("caregiver_id"),
        "displayName": profile.get("display_name") or row.get("display_name"),
        "email": profile.get("email") or row.get("email"),
        "relationshipLabel": row.get("relationship_label"),
        "permissions": {
            "canReceiveRequests": bool(row.get("can_receive_requests", True)),
            "canReply": bool(row.get("can_reply", True)),
            "canAsk": bool(row.get("can_ask", True)),
            "canManageDevices": bool(row.get("can_manage_devices", True)),
        },
        "isActive": bool(row.get("is_active", True)),
        "assignedAt": row.get("assigned_at"),
        "removedAt": row.get("removed_at"),
    }


def ask_public(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    return {
        "askId": row["id"],
        "requestId": row.get("request_id"),
        "patientId": row.get("patient_id"),
        "question": row.get("question"),
        "language": row.get("language"),
        "timestamp": row.get("created_at"),
        "answer": row.get("answer"),
    }


def serialize_request(
    row: Dict[str, Any],
    catalog: StateStore,
    replies: Optional[List[Dict[str, Any]]] = None,
    asks: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    replies = replies or []
    asks = asks or []
    need_id = row.get("need_id")
    need = catalog.needs_by_id.get(need_id) if need_id else None
    lang = row.get("language") or "en"

    my_asks = sorted(
        (a for a in asks if a.get("request_id") == row["id"]),
        key=lambda a: a.get("created_at") or "",
    )
    latest_ask = my_asks[-1] if my_asks else None
    my_replies = sorted(
        (r for r in replies if r.get("request_id") == row["id"]),
        key=lambda r: r.get("created_at") or "",
    )
    latest_reply = my_replies[-1] if my_replies else None
    created = _parse_ts(row.get("created_at"))
    quick = need.get("replies", {}).get(lang) if need else None

    return {
        "id": row["id"],
        "patientId": row.get("patient_id"),
        "type": "ask" if row.get("is_something_else") else "request",
        "needId": need_id,
        "level": row.get("level"),
        "needName": {
            "en": row.get("need_name_en") or (need["name"]["en"] if need else "Something Else"),
            "ur": row.get("need_name_ur") or (need["name"]["ur"] if need else "Kuch Aur"),
        },
        "urgency": row.get("urgency") or "normal",
        "isSomethingElse": bool(row.get("is_something_else")),
        "language": lang,
        "selectionMethod": row.get("selection_method"),
        "message": row.get("message_text"),
        "source": row.get("source"),
        "latencyMs": row.get("latency_ms"),
        "fallbackReason": row.get("fallback_reason"),
        "stage": row.get("stage"),
        "timestamp": row.get("created_at"),
        "hourOfDay": created.hour if created else 0,
        "replies": quick,
        "replySent": (
            {
                "text": latest_reply.get("reply_text"),
                "timestamp": latest_reply.get("created_at"),
                "caretakerLabel": "Caregiver",
            }
            if latest_reply
            else None
        ),
        "askPrompt": (
            {
                "askId": latest_ask["id"],
                "question": latest_ask.get("question"),
                "answer": latest_ask.get("answer"),
                "answeredAt": latest_ask.get("answered_at"),
            }
            if latest_ask
            else None
        ),
        "feedback": row.get("feedback"),
    }


def compute_ordered_need_ids(
    catalog: StateStore,
    usage_counts: Dict[str, int],
    adaptive: bool = True,
) -> Dict[str, List[str]]:
    result: Dict[str, List[str]] = {}
    for level_id in catalog.level_ids:
        items = sorted(
            (n for n in catalog.dataset["needs"] if n["level"] == level_id),
            key=lambda x: x["defaultOrder"],
        )
        total_uses = sum(usage_counts.get(n["id"], 0) for n in items)
        if not adaptive or total_uses < 2:
            result[level_id] = [n["id"] for n in items]
        else:
            result[level_id] = [
                n["id"]
                for n in sorted(
                    items,
                    key=lambda x: (-usage_counts.get(x["id"], 0), x["defaultOrder"]),
                )
            ]
    return result


def compute_suggestions(
    catalog: StateStore,
    request_dicts: List[Dict[str, Any]],
    usage_counts: Dict[str, int],
    feedback_bonus: Dict[str, float],
    current_hour: Optional[int] = None,
) -> List[Dict[str, Any]]:
    if not request_dicts:
        return []
    now = datetime.now(timezone.utc)
    hour = current_hour if current_hour is not None else now.hour
    scores: Dict[str, Dict[str, Any]] = {}
    for req in request_dicts:
        need_id = req.get("needId")
        if not need_id or need_id not in catalog.needs_by_id:
            continue
        ts = _parse_ts(req.get("timestamp"))
        age_min = max(0.0, (now - ts).total_seconds() / 60.0) if ts else 60.0
        recency = math.exp(-age_min / 180.0)
        req_hour = int(req.get("hourOfDay", hour))
        diff = min(abs(req_hour - hour), 24 - abs(req_hour - hour))
        hourly_affinity = 1.5 if diff <= 1 else (0.6 if diff <= 2 else 0.0)
        entry = scores.setdefault(need_id, {"score": 0.0, "same_hour": 0, "recent": 0})
        entry["score"] += recency * 1.2 + hourly_affinity
        if diff <= 1:
            entry["same_hour"] += 1
        if age_min <= 60:
            entry["recent"] += 1
    ranked: List[Dict[str, Any]] = []
    for need_id, data in scores.items():
        need = catalog.needs_by_id[need_id]
        total = round(
            data["score"] + usage_counts.get(need_id, 0) * 0.5 + feedback_bonus.get(need_id, 0.0) * 0.4,
            2,
        )
        reason = "Used frequently this session"
        if data["same_hour"] >= 2:
            reason = "Common around this hour"
        elif data["recent"] >= 1:
            reason = "Requested recently"
        ranked.append({"needId": need_id, "level": need["level"], "score": total, "reason": reason})
    ranked.sort(key=lambda x: -x["score"])
    return ranked[:4]


def build_sync_payload(
    catalog: StateStore,
    patient: Dict[str, Any],
    request_rows: List[Dict[str, Any]],
    reply_rows: List[Dict[str, Any]],
    ask_rows: List[Dict[str, Any]],
    usage_rows: List[Dict[str, Any]],
    active_ask_row: Optional[Dict[str, Any]],
    presence: Dict[str, int],
) -> Dict[str, Any]:
    settings = settings_from_patient(patient)
    request_dicts = [serialize_request(r, catalog, reply_rows, ask_rows) for r in request_rows[:50]]
    usage_counts = {u["need_id"]: int(u.get("usage_count") or 0) for u in usage_rows}
    feedback_bonus = {u["need_id"]: float(u.get("feedback_bonus") or 0) for u in usage_rows}
    return {
        "type": "sync",
        "patient": patient_public(patient),
        "requests": request_dicts,
        "activeAsk": ask_public(active_ask_row),
        "usageCounts": usage_counts,
        "orderedNeedIds": compute_ordered_need_ids(
            catalog, usage_counts, settings.get("adaptiveOrdering", True)
        ),
        "suggestions": compute_suggestions(catalog, request_dicts, usage_counts, feedback_bonus),
        "presence": presence,
        "providerStatus": get_provider_status(),
        "settings": settings,
        "historyCount": len(request_rows),
        "totalHistoryLimit": 50,
    }


def history_public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row.get("id"),
        "patientId": row.get("patient_id"),
        "requestId": row.get("request_id"),
        "actorType": row.get("actor_type"),
        "actorId": row.get("actor_id"),
        "eventType": row.get("event_type"),
        "payload": row.get("payload") or {},
        "createdAt": row.get("created_at"),
    }


def notification_public(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row.get("id"),
        "recipientProfileId": row.get("recipient_profile_id"),
        "patientId": row.get("patient_id"),
        "requestId": row.get("request_id"),
        "title": row.get("title"),
        "body": row.get("body"),
        "status": row.get("status"),
        "createdAt": row.get("created_at"),
        "sentAt": row.get("sent_at"),
        "openedAt": row.get("opened_at"),
    }
