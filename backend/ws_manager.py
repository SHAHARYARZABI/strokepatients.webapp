"""Patient-scoped WebSocket connection manager. No global broadcasts."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Set

from fastapi import WebSocket


@dataclass(eq=False)
class Connection:
    ws: WebSocket
    role: str  # patient | caregiver | admin
    profile_id: str | None = None
    patient_id: str | None = None
    device_id: str | None = None
    session_id: str | None = None
    subscribed: Set[str] = field(default_factory=set)


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: Set[Connection] = set()

    def register(self, conn: Connection) -> None:
        self.connections.add(conn)

    def disconnect(self, conn: Connection) -> None:
        self.connections.discard(conn)

    def room(self, patient_id: str) -> List[Connection]:
        return [
            c
            for c in self.connections
            if c.patient_id == patient_id
            or (c.role in ("caregiver", "admin") and patient_id in c.subscribed)
        ]

    def presence(self, patient_id: str) -> Dict[str, int]:
        room = self.room(patient_id)
        return {
            "patientCount": sum(1 for c in room if c.role == "patient"),
            "caretakerCount": sum(1 for c in room if c.role in ("caregiver", "admin")),
            "setupCount": 0,
        }

    async def send_to_patient(self, patient_id: str, payload: Dict[str, Any]) -> None:
        stale: List[Connection] = []
        for conn in self.room(patient_id):
            try:
                await conn.ws.send_json(payload)
            except Exception:
                stale.append(conn)
        for conn in stale:
            self.disconnect(conn)

    async def send_to_conn(self, conn: Connection, payload: Dict[str, Any]) -> None:
        try:
            await conn.ws.send_json(payload)
        except Exception:
            self.disconnect(conn)

    async def broadcast_presence(self, patient_id: str) -> None:
        await self.send_to_patient(
            patient_id,
            {"type": "presence", "presence": self.presence(patient_id)},
        )

    def subscribe(self, conn: Connection, patient_id: str) -> None:
        if conn.role in ("caregiver", "admin"):
            conn.subscribed.add(patient_id)

    def evict_from_patient(self, patient_id: str, profile_id: str | None = None) -> List[Connection]:
        """Remove caregiver/admin subscriptions for a patient (after assignment removal)."""
        evicted: List[Connection] = []
        for conn in list(self.connections):
            if conn.role not in ("caregiver", "admin"):
                continue
            if profile_id and conn.profile_id != profile_id:
                continue
            if patient_id in conn.subscribed:
                conn.subscribed.discard(patient_id)
                evicted.append(conn)
        return evicted

    def evict_profile(self, profile_id: str) -> List[Connection]:
        evicted: List[Connection] = []
        for conn in list(self.connections):
            if conn.profile_id == profile_id:
                self.disconnect(conn)
                evicted.append(conn)
        return evicted

    def evict_patient_devices(self, patient_id: str) -> List[Connection]:
        evicted = [c for c in list(self.connections) if c.patient_id == patient_id]
        for conn in evicted:
            self.disconnect(conn)
        return evicted

    def evict_device(self, device_id: str) -> List[Connection]:
        evicted = [c for c in list(self.connections) if c.device_id == device_id]
        for conn in evicted:
            self.disconnect(conn)
        return evicted
