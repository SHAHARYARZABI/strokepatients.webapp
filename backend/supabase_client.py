"""Thin Supabase Data API (PostgREST) + Auth Admin client. Server-only secret key."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx


class SupabaseError(Exception):
    def __init__(self, status: int, message: str, code: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


class SupabaseClient:
    def __init__(self, url: str, secret_key: str, timeout: float = 15.0) -> None:
        self.url = url.rstrip("/")
        self._rest = f"{self.url}/rest/v1"
        self._auth = f"{self.url}/auth/v1"
        self._headers = {"apikey": secret_key, "Accept": "application/json"}
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        self._client.close()

    # -- low level ---------------------------------------------------------
    def _request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Any = None,
        headers: Optional[Dict[str, str]] = None,
        allow_404: bool = False,
    ) -> httpx.Response:
        try:
            resp = self._client.request(
                method,
                url,
                params=params,
                json=json,
                headers={**self._headers, **(headers or {})},
            )
        except httpx.HTTPError as exc:
            raise SupabaseError(0, f"network_error:{type(exc).__name__}") from exc
        if allow_404 and resp.status_code == 404:
            return resp
        if resp.status_code >= 400:
            message, code = "", ""
            try:
                payload = resp.json()
                if isinstance(payload, dict):
                    message = str(payload.get("message") or payload.get("msg") or payload.get("error_description") or "")
                    code = str(payload.get("code") or payload.get("error") or "")
            except Exception:
                pass
            raise SupabaseError(resp.status_code, message[:300] or "supabase_error", code[:60])
        return resp

    @staticmethod
    def _json(resp: httpx.Response) -> Any:
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            return None

    # -- Data API ----------------------------------------------------------
    def select(self, path: str, params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        resp = self._request("GET", f"{self._rest}/{path}", params=params)
        data = self._json(resp)
        return data if isinstance(data, list) else ([] if data is None else [data])

    def insert(
        self,
        table: str,
        rows: Any,
        *,
        on_conflict: Optional[str] = None,
        merge: bool = False,
        returning: bool = True,
    ) -> List[Dict[str, Any]]:
        headers = {"Prefer": "return=representation" if returning else "return=minimal"}
        params: Dict[str, Any] = {}
        if on_conflict:
            params["on_conflict"] = on_conflict
        if merge:
            headers["Prefer"] = f"{headers['Prefer']},resolution=merge-duplicates"
        resp = self._request("POST", f"{self._rest}/{table}", params=params or None, json=rows, headers=headers)
        data = self._json(resp)
        if data is None:
            return []
        return data if isinstance(data, list) else [data]

    def update(self, table: str, filters: Dict[str, Any], patch: Dict[str, Any]) -> List[Dict[str, Any]]:
        resp = self._request(
            "PATCH",
            f"{self._rest}/{table}",
            params=filters,
            json=patch,
            headers={"Prefer": "return=representation"},
        )
        data = self._json(resp)
        if data is None:
            return []
        return data if isinstance(data, list) else [data]

    def delete(self, table: str, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        resp = self._request(
            "DELETE",
            f"{self._rest}/{table}",
            params=filters,
            headers={"Prefer": "return=representation"},
        )
        data = self._json(resp)
        if data is None:
            return []
        return data if isinstance(data, list) else [data]

    def rpc(self, name: str, payload: Dict[str, Any]) -> Any:
        resp = self._request("POST", f"{self._rest}/rpc/{name}", json=payload)
        return self._json(resp)

    def count(self, table: str, filters: Optional[Dict[str, Any]] = None) -> int:
        headers = {"Prefer": "count=exact", "Range": "0-0"}
        resp = self._request("GET", f"{self._rest}/{table}", params={"select": "id", **(filters or {})}, headers=headers)
        content_range = resp.headers.get("content-range", "")
        try:
            return int(content_range.rsplit("/", 1)[-1])
        except ValueError:
            return 0

    # -- Auth Admin API ----------------------------------------------------
    def auth_create_user(self, email: str, password: str, display_name: str) -> Dict[str, Any]:
        resp = self._request(
            "POST",
            f"{self._auth}/admin/users",
            json={
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"display_name": display_name},
            },
        )
        data = self._json(resp)
        if not isinstance(data, dict) or not data.get("id"):
            raise SupabaseError(500, "auth_user_create_failed")
        return data

    def auth_set_banned(self, user_id: str, banned: bool) -> None:
        self._request(
            "PUT",
            f"{self._auth}/admin/users/{user_id}",
            json={"ban_duration": "876000h" if banned else "none"},
        )

    def auth_delete_user(self, user_id: str) -> None:
        self._request("DELETE", f"{self._auth}/admin/users/{user_id}", allow_404=True)

    def auth_logout(self, user_token: str, publishable_key: str) -> None:
        self._client.post(
            f"{self._auth}/logout",
            headers={"apikey": publishable_key, "Authorization": f"Bearer {user_token}"},
        )
