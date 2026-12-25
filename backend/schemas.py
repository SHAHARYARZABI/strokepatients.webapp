"""Pydantic request models (validation for all new APIs)."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

Language = Literal["en", "ur"]
SelectionMethod = Literal["pointer_dwell", "voice", "key_button", "blink_scan", "eye_gaze", "face_switch"]
FaceGesture = Literal["blink", "brow", "mouth", "smile"]


class PatientCreate(BaseModel):
    displayName: str = Field(min_length=1, max_length=100)
    preferredLanguage: Language = "en"
    selectionMethod: SelectionMethod = "pointer_dwell"
    notes: Optional[str] = Field(default=None, max_length=500)
    caregiverIds: List[str] = Field(default_factory=list)


class PatientUpdate(BaseModel):
    displayName: Optional[str] = Field(default=None, min_length=1, max_length=100)
    preferredLanguage: Optional[Language] = None
    selectionMethod: Optional[SelectionMethod] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class CaregiverCreate(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    displayName: str = Field(min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    temporaryPassword: str = Field(min_length=8, max_length=128)
    canCreatePatients: bool = True


class CaregiverUpdate(BaseModel):
    displayName: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    canCreatePatients: Optional[bool] = None


class Permissions(BaseModel):
    canReceiveRequests: bool = True
    canReply: bool = True
    canAsk: bool = True
    canManageDevices: bool = True


class AssignmentCreate(BaseModel):
    caregiverId: str
    relationshipLabel: Optional[str] = Field(default=None, max_length=60)
    permissions: Permissions = Field(default_factory=Permissions)


class AssignmentUpdate(BaseModel):
    permissions: Permissions


class PairingCodeRequest(BaseModel):
    ttlMinutes: Optional[int] = Field(default=None, ge=1, le=60)


class PairRequest(BaseModel):
    code: Optional[str] = Field(default=None, max_length=20)
    token: Optional[str] = Field(default=None, max_length=200)
    deviceLabel: Optional[str] = Field(default=None, max_length=80)


class PreferencesPatch(BaseModel):
    language: Optional[Language] = None
    selectionMethod: Optional[SelectionMethod] = None
    faceGesture: Optional[FaceGesture] = None
    faceThreshold: Optional[float] = Field(default=None, ge=0.15, le=0.95)
    blinkLongMs: Optional[int] = Field(default=None, ge=300, le=1800)
    gazeDwellMs: Optional[int] = Field(default=None, ge=700, le=3000)
    scanSpeedSec: Optional[Literal[2, 3, 4]] = None
    soundEnabled: Optional[bool] = None
    vibrationEnabled: Optional[bool] = None
    adaptiveOrdering: Optional[bool] = None


class DeviceTokenCreate(BaseModel):
    token: str = Field(min_length=8, max_length=4096)
    platform: Literal["android", "web"] = "android"


class ReplyCreate(BaseModel):
    replyText: str = Field(min_length=1, max_length=220)
    closeRequest: bool = False


class AskCreate(BaseModel):
    question: str = Field(min_length=1, max_length=220)
    language: Language = "en"
    requestId: Optional[str] = None


class SettingsUpdate(BaseModel):
    settings: Dict[str, Any]


class PreviewLlmRequest(BaseModel):
    needId: Optional[str] = "phys_water"
    language: Language = "en"
    isSomethingElse: bool = False
