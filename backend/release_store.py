"""Release metadata stored in Supabase Storage.

Layout:
    stable/v1.0/app-debug.apk   signed/unsigned APK for a fixed version
    stable/latest.json          manifest for the stable channel
    beta/latest.json            manifest for the beta channel
    release-notes/v1.0.md       human readable notes

Only the service role (server side) writes objects. Download uses a short-lived
signed URL, so the bucket stays private and patient data is never stored there.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

BUCKET = os.getenv("RELEASE_BUCKET", "stroke-patients-releases")
APK_MIME = "application/vnd.android.package-archive"
MANIFEST_MIME = "application/json"
NOTES_MIME = "text/markdown"
SIGNED_URL_TTL_SEC = int(os.getenv("RELEASE_SIGNED_URL_TTL_SEC", "300"))

# Keep these explicit so the manifest never claims a version the APK does not have.
CHANNELS = ("stable", "beta")


class ReleaseError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class StoredObject:
    key: str
    size: int
    sha256: str


class ReleaseStore:
    def __init__(self, base_url: str, secret_key: str, timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {"apikey": secret_key, "Authorization": f"Bearer {secret_key}"}
        self._client = httpx.Client(timeout=timeout)

    def close(self) -> None:
        self._client.close()

    # -- low level ----------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: Optional[Dict[str, str]] = None,
        allow_404: bool = False,
    ) -> httpx.Response:
        try:
            resp = self._client.request(
                method,
                f"{self.base_url}/storage/v1{path}",
                content=body,
                headers={**self._headers, **(headers or {})},
            )
        except httpx.HTTPError as exc:
            raise ReleaseError(0, f"network_error:{type(exc).__name__}") from exc
        assert resp is not None, "httpx returned no response"
        # Supabase answers a missing object with 404 on DELETE/PUT and with
        # 400 (code NoSuchKey) on GET/HEAD, depending on the method and build.
        # Both are "not found" and are expected on the existence probe.
        if resp.status_code == 404 and (allow_404 or method.upper() in ("DELETE", "PUT")):
            return resp
        if resp.status_code == 400 and "nosuchkey" in (resp.text or "").lower() and allow_404:
            return resp
        # Supabase returns 400 (code NoSuchKey) when deleting an absent object.
        if resp.status_code == 400 and method.upper() == "DELETE" and allow_404:
            return resp
        if resp.status_code >= 400:
            message = resp.text[:300] or "storage_error"
            raise ReleaseError(resp.status_code, message)
        return resp

    @staticmethod
    def _json(resp: httpx.Response) -> Any:
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            return None

    def list_buckets(self) -> list[str]:
        resp = self._request("GET", "/bucket")
        data = self._json(resp) or []
        return [b.get("id") for b in data if isinstance(b, dict) and b.get("id")]

    def bucket_exists(self, bucket: str = BUCKET) -> bool:
        return bucket in self.list_buckets()

    def create_bucket(self, bucket: str = BUCKET, public: bool = False) -> None:
        """Create the bucket. Refuses if it already exists (never recreates)."""
        if bucket in self.list_buckets():
            raise ReleaseError(409, f"bucket '{bucket}' already exists")
        resp = self._request(
            "POST",
            "/bucket",
            body=json.dumps({"name": bucket, "public": public}).encode(),
            headers={"Content-Type": "application/json"},
        )
        if resp.status_code not in (200, 201):
            raise ReleaseError(resp.status_code, "bucket_create_failed")

    # -- objects ------------------------------------------------------------
    def object_exists(self, key: str, bucket: str = BUCKET) -> bool:
        try:
            resp = self._request(
                "HEAD",
                f"/object/{bucket}/{key.lstrip('/')}",
                allow_404=True,
            )
        except ReleaseError as exc:
            # Some Storage deployments answer HEAD with 400/501 when the object
            # is missing. Treat those as "not found" so uploads are not blocked.
            if exc.status in (400, 404, 501):
                return False
            raise
        return resp.status_code == 200

    def upload(
        self,
        key: str,
        data: bytes,
        *,
        bucket: str = BUCKET,
        cache_control: str = "no-cache, max-age=0",
        upsert: bool = False,
        content_type: str = APK_MIME,
    ) -> StoredObject:
        headers = {
            "Content-Type": content_type,
            # Supabase expects a real boolean, not the string "true".
            "x-upsert": "true" if upsert else "false",
            "Cache-Control": cache_control,
        }
        resp = self._request(
            "POST",
            f"/object/{bucket}/{key.lstrip('/')}",
            body=data,
            headers=headers,
        )
        if resp.status_code == 409:
            raise ReleaseError(409, f"object '{key}' already exists")
        payload = self._json(resp) or {}
        return StoredObject(
            key=key,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )

    def download(self, key: str, bucket: str = BUCKET) -> bytes:
        resp = self._request(
            "GET",
            f"/object/{bucket}/{key.lstrip('/')}",
            allow_404=True,
        )
        if resp is None:
            raise ReleaseError(502, "empty response")
        if resp.status_code == 404:
            raise ReleaseError(404, "object not found")
        # Supabase returns 400 (code NoSuchKey) for a missing object in some
        # versions, so map that to 404 here as well.
        if resp.status_code == 400 and "nosuchkey" in (resp.text or "").lower():
            raise ReleaseError(404, "object not found")
        if resp.status_code >= 400:
            raise ReleaseError(resp.status_code, resp.text[:300] or "storage_error")
        return resp.content

    def object_info(self, key: str, bucket: str = BUCKET) -> Dict[str, Any]:
        resp = self._request("HEAD", f"/object/{bucket}/{key.lstrip('/')}", allow_404=True)
        if resp.status_code != 200:
            raise ReleaseError(404, "object not found")
        data = self._json(resp) or {}
        return {
            "size": int(resp.headers.get("content-length", data.get("size") or 0)),
            "sha256": data.get("sha256") or data.get("metadata", {}).get("sha256") or "",
            "updated": data.get("updated_at") or data.get("lastModified") or "",
        }

    def signed_url(self, key: str, expires_in: int = SIGNED_URL_TTL_SEC, bucket: str = BUCKET) -> str:
        resp = self._request(
            "POST",
            f"/object/{bucket}/{key.lstrip('/')}/sign",
            body=json.dumps({"expiresIn": max(60, int(expires_in))}).encode(),
            headers={"Content-Type": "application/json"},
        )
        data = self._json(resp) or {}
        if isinstance(data, dict):
            path = data.get("signedURL") or data.get("signedUrl") or ""
        else:
            path = ""
        if not path:
            # Some builds return {"URL": ...} or a bare string.
            if isinstance(data, str):
                path = data
            elif isinstance(data, dict):
                path = str(data.get("URL") or data.get("url") or "")
        if not path:
            raise ReleaseError(502, "sign_failed: " + json.dumps(data)[:200])
        if path.startswith("http"):
            return path
        if path.startswith("/"):
            return self.base_url + path
        return f"{self.base_url}/storage/v1{path}" 

    def delete_object(self, key: str, bucket: str = BUCKET) -> bool:
        """Remove a release object. Returns False when it did not exist.

        Only used by the explicit delete flow. A missing object is not an error:
        deleting twice should stay safe.
        """
        resp = self._request(
            "DELETE",
            f"/object/{bucket}/{key.lstrip('/')}",
            allow_404=True,
        )
        # Supabase returns 404 for a missing object. Some deployments return
        # 200 with an empty body, and a few return 400 when the key is absent.
        if resp.status_code in (404, 400):
            return False
        if resp.status_code >= 400:
            raise ReleaseError(resp.status_code, "delete_failed")
        return True


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_temp(data: bytes, suffix: str = ".apk") -> Path:
    path = Path(tempfile_gettempdir()) / f"stroke-release-{uuid.uuid4().hex[:8]}{suffix}"
    path.write_bytes(data)
    return path


def tempfile_gettempdir() -> str:
    import tempfile

    return tempfile.gettempdir()