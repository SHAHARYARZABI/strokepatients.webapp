"""Firebase Cloud Messaging (HTTP v1) sender.

Push is disabled until a Firebase service account is configured through
FIREBASE_SERVICE_ACCOUNT_JSON (path to the service account JSON file).
No Firebase credentials are committed to the repository.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import jwt

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TOKEN_URL = "https://oauth2.googleapis.com/token"


class PushService:
    def __init__(self) -> None:
        self._account: Optional[Dict[str, Any]] = None
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0.0
        raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        if raw:
            try:
                path = Path(raw)
                text = path.read_text(encoding="utf-8") if path.exists() else raw
                data = json.loads(text)
                if data.get("project_id") and data.get("private_key") and data.get("client_email"):
                    self._account = data
            except Exception:
                self._account = None

    @property
    def configured(self) -> bool:
        return self._account is not None

    def _oauth_token(self) -> Optional[str]:
        if not self._account:
            return None
        now = time.time()
        if self._access_token and self._token_expiry - 60 > now:
            return self._access_token
        assertion = jwt.encode(
            {
                "iss": self._account["client_email"],
                "scope": FCM_SCOPE,
                "aud": TOKEN_URL,
                "iat": int(now),
                "exp": int(now) + 3600,
            },
            self._account["private_key"],
            algorithm="RS256",
        )
        try:
            with httpx.Client(timeout=10) as client:
                resp = client.post(
                    TOKEN_URL,
                    data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
                )
            resp.raise_for_status()
            data = resp.json()
            self._access_token = data["access_token"]
            self._token_expiry = now + int(data.get("expires_in", 3600))
            return self._access_token
        except Exception:
            return None

    def send_to_token(
        self,
        token: str,
        title: str,
        body: str,
        data: Dict[str, Any],
        *,
        urgent: bool = False,
    ) -> Dict[str, Any]:
        """Returns {ok, messageId?, error?, invalidToken?}. Never raises."""
        access = self._oauth_token()
        if not access or not self._account:
            return {"ok": False, "error": "push_not_configured", "invalidToken": False}
        message = {
            "token": token,
            "notification": {"title": title, "body": body},
            "data": {str(k): str(v) for k, v in data.items()},
            "android": {
                "priority": "high" if urgent else "normal",
                "notification": {"channel_id": "urgent_requests" if urgent else "general_requests"},
            },
        }
        url = f"https://fcm.googleapis.com/v1/projects/{self._account['project_id']}/messages:send"
        try:
            with httpx.Client(timeout=10) as client:
                resp = client.post(url, headers={"Authorization": f"Bearer {access}"}, json={"message": message})
            if resp.status_code == 200:
                return {"ok": True, "messageId": resp.json().get("name"), "invalidToken": False}
            error = resp.text[:200]
            invalid = resp.status_code == 404 or "UNREGISTERED" in error or "NOT_FOUND" in error
            return {"ok": False, "error": error, "invalidToken": invalid}
        except Exception as exc:
            return {"ok": False, "error": type(exc).__name__, "invalidToken": False}

    def send_to_tokens(
        self,
        tokens: List[Dict[str, Any]],
        title: str,
        body: str,
        data: Dict[str, Any],
        *,
        urgent: bool = False,
    ) -> Optional[List[Dict[str, Any]]]:
        """tokens: rows with id, fcm_token, profile_id. Returns None when not configured."""
        if not self.configured:
            return None
        results = []
        for row in tokens:
            result = self.send_to_token(row["fcm_token"], title, body, data, urgent=urgent)
            results.append({**result, "tokenRow": row})
        return results
