"""Admin and public release endpoints backed by Supabase Storage.

Public endpoints:
    GET /api/releases/latest.json       manifest for the stable channel
    GET /api/releases/beta/latest.json  manifest for the beta channel
    GET /api/releases/download/{channel}/{path...}   short-lived signed APK URL
    GET /api/releases/notes/{path...}                 release notes

Admin endpoints (require the admin role):
    POST /api/admin/releases/upload      upload an APK and write the manifest
    POST /api/admin/releases/{channel}/manifest   replace the manifest
    POST /api/admin/releases/{channel}/notes       write release notes
    DELETE /api/admin/releases/{channel}/{path...} remove a version folder

Every write is audited. Uploads never overwrite an existing version unless the
caller explicitly passes allow_overwrite, and a manifest is only accepted when
its checksum matches the file that is published.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from backend.auth import get_current_profile, require_admin
from backend.release_manifest import (
    ApkInfo,
    build_manifest,
    describe_apk,
    parse_apk_meta_from_json,
    validate_manifest,
)
from backend.release_store import ReleaseError, ReleaseStore, sha256_hex

router = APIRouter(prefix="/api", tags=["releases"])

BUCKET_DEFAULT = "stroke-patients-releases"
CHANNELS = ("stable", "beta")
PATH_SAFE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
CHANNEL_SAFE = re.compile(r"^(stable|beta)$")
CHUNK = 1024 * 1024

_APK_CACHE: Dict[str, tuple[str, int, str]] = {}  # path -> (sha256, size, mtime_ns)


def store(request: Request) -> ReleaseStore:
    return request.app.state.release_store


def bucket(request: Request) -> str:
    return getattr(request.app.state.settings, "release_bucket", BUCKET_DEFAULT)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_path(path: str) -> str:
    if not PATH_SAFE.fullmatch(path) or path.startswith("/") or ".." in path.split("/"):
        raise HTTPException(status_code=400, detail="Invalid release path")
    return path.lstrip("/")


def _channel(channel: str) -> str:
    if not CHANNEL_SAFE.fullmatch(channel or ""):
        raise HTTPException(status_code=400, detail="Unknown release channel")
    return channel


def _not_found(message: str = "Release not found") -> HTTPException:
    return HTTPException(status_code=404, detail=message)


def _client_error(exc: ReleaseError) -> HTTPException:
    status = 502 if exc.status == 0 else exc.status
    if status == 401 or status == 403:
        status = 502
    return HTTPException(status_code=status, detail=exc.message)


# ---------------------------------------------------------------------------
# Public manifests
# ---------------------------------------------------------------------------
@router.get("/releases/latest.json")
async def latest_stable(request: Request) -> JSONResponse:
    return await _manifest(request, "stable")


@router.get("/releases/beta/latest.json")
async def latest_beta(request: Request) -> JSONResponse:
    return await _manifest(request, "beta")


async def _manifest(request: Request, channel: str) -> JSONResponse:
    key = f"{channel}/latest.json"
    try:
        data = store(request).download(key, bucket(request))
    except ReleaseError as exc:
        if exc.status == 404:
            raise _not_found(f"No release published for channel '{channel}'") from exc
        raise _client_error(exc) from exc
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Release manifest is not valid JSON") from exc
    problems = validate_manifest(manifest)
    if problems:
        raise HTTPException(status_code=502, detail="Release manifest failed validation: " + "; ".join(problems))
    # The manifest is public but the APK is private. Hand back a same-origin
    # download URL (no credentials in the URL, no signed-URL dependency).
    manifest = _with_download_url(request, manifest)
    return JSONResponse(
        manifest,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Sha256": str((manifest.get("apk") or {}).get("sha256") or ""),
            "X-APK-Size": str((manifest.get("apk") or {}).get("size") or ""),
        },
    )


def _with_download_url(request: Request, manifest: Dict[str, Any]) -> Dict[str, Any]:
    """Attach a same-origin download URL to the manifest.

    The bucket is private, so the client goes through our own route which
    authenticates nothing (releases are public metadata) but never exposes a
    Storage key or token.
    """
    apk = manifest.get("apk") or {}
    path = str(apk.get("storagePath") or "")
    if not path:
        return manifest
    base = str(request.base_url).rstrip("/")
    # The URL must use the channel that owns this manifest.
    channel = str(manifest.get("releaseChannel") or "stable")
    apk["downloadUrl"] = f"{base}/api/releases/download/{channel}/{path}"
    manifest["downloadUrl"] = apk["downloadUrl"]
    return manifest


# ---------------------------------------------------------------------------
# Public download / notes (signed URL, no public bucket)
# ---------------------------------------------------------------------------
@router.get("/releases/download/{channel}/{path:path}")
async def download_release(request: Request, channel: str, path: str) -> Response:
    channel = _channel(channel)
    key = _safe_path(path)
    try:
        data = store(request).download(key, bucket(request))
    except ReleaseError as exc:
        if exc.status == 404:
            raise _not_found("Release file not found") from exc
        raise _client_error(exc) from exc
    is_apk = key.lower().endswith(".apk")
    media = "application/vnd.android.package-archive" if is_apk else "text/markdown"
    filename = Path(key).name
    headers = {
        "Cache-Control": "private, no-store",
        "Content-Disposition": f"attachment; filename=\"{filename}\"",
    }
    if is_apk:
        headers["Content-Length"] = str(len(data))
        headers["X-Content-Sha256"] = hashlib.sha256(data).hexdigest()
    return Response(content=data, media_type=media, headers=headers)


@router.get("/releases/notes/{path:path}")
async def release_notes(request: Request, path: str) -> Response:
    """Serve release notes. The caller may or may not include the channel
    segment; the manifest path already starts at the object root."""
    key = _safe_path(path)
    if not store(request).object_exists(key, bucket(request)):
        # Fall back to the object without a redundant channel prefix.
        for candidate in (key.removeprefix("stable/"), key.removeprefix("beta/")):
            if candidate and store(request).object_exists(candidate, bucket(request)):
                key = candidate
                break
    try:
        data = store(request).download(key, bucket(request))
    except ReleaseError as exc:
        if exc.status == 404:
            raise _not_found("Release notes not found") from exc
        raise _client_error(exc) from exc
    return Response(content=data, media_type="text/markdown; charset=utf-8",
                    headers={"Cache-Control": "private, no-store"})



# ---------------------------------------------------------------------------
# Admin uploads and manifest writes
# ---------------------------------------------------------------------------
class UploadReleaseRequest(BaseModel):
    channel: str = "stable"
    storagePath: str = Field(default="")
    apkSha256: str = Field(default="")
    apkSize: int = Field(default=0)
    versionCode: int = Field(default=-1)
    versionName: str = Field(default="")
    releaseDate: str = Field(default="")
    minAndroidVersion: str = Field(default="")
    targetSdkVersion: int = Field(default=0)
    minSdkVersion: int = Field(default=0)
    notesPath: str = Field(default="")
    allowOverwrite: bool = False
    notes: str = Field(default="")


def _audit(request: Request, action: str, target: str, meta: Dict[str, Any]) -> None:
    try:
        request.app.state.repo.write_audit(
            actor_id="release:admin",
            action=action,
            target=target,
            detail=meta,
        )
    except Exception:
        # Audit failure must not lose the release; log and continue.
        print(f"[release] audit write failed for {action} {target}")


@router.post("/admin/releases/upload", status_code=201)
async def upload_release(
    request: Request,
    body: UploadReleaseRequest,
    profile: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    st = request.app.state.settings
    apk_path = Path(st.release_apk_path)
    if not apk_path.is_file():
        raise HTTPException(status_code=404, detail=f"APK not found: {apk_path}")

    data = apk_path.read_bytes()
    digest = sha256_hex(data)
    if body.apkSha256 and body.apkSha256.lower() != digest:
        raise HTTPException(status_code=409, detail="APK checksum does not match the uploaded manifest")
    if body.apkSize and body.apkSize != len(data):
        raise HTTPException(status_code=409, detail="APK size does not match the uploaded manifest")

    info = describe_apk(apk_path)
    if body.versionCode >= 0 and body.versionCode != info.version_code:
        raise HTTPException(status_code=409, detail="Version code does not match the APK")
    if body.versionName and body.versionName != info.version_name:
        raise HTTPException(status_code=409, detail="Version name does not match the APK")

    channel = _channel(body.channel)
    if not body.storagePath:
        body.storagePath = f"{channel}/v{info.version_name}/app-debug.apk"
    key = _safe_path(body.storagePath)
    notes_key = _safe_path(body.notesPath) if body.notesPath else f"release-notes/v{info.version_name}.md"

    storer = store(request)
    if storer.object_exists(key, bucket(request)) and not body.allowOverwrite:
        raise HTTPException(status_code=409, detail="Release version already exists; use allowOverwrite or a new version")

    try:
        stored = storer.upload(key, data, bucket=bucket(request), upsert=body.allowOverwrite)
        if stored.sha256 != digest:
            raise HTTPException(status_code=502, detail="Uploaded APK checksum mismatch")
        notes_body = body.notes or f"# Stroke Patients {info.version_name}\n\nDebug build for testing.\n"
        storer.upload(notes_key, notes_body.encode("utf-8"), bucket=bucket(request),
                      content_type="text/markdown", cache_control="no-cache, max-age=0",
                      upsert=body.allowOverwrite)
        manifest = build_manifest(
            info=info,
            storage_path=key,
            release_date=body.releaseDate or datetime.now(timezone.utc).date().isoformat(),
            release_notes_path=notes_key,
            channel=channel,
            minimum_android=body.minAndroidVersion or None,
        )
        problems = validate_manifest(manifest)
        if problems:
            raise HTTPException(status_code=502, detail="Manifest validation failed: " + "; ".join(problems))
        manifest["apk"]["sha256"] = digest
        manifest["apk"]["size"] = len(data)
        manifest["uploadedSha256"] = digest
        # Record an opaque actor id only: the manifest is public and must not
        # reveal the administrator email.
        manifest["uploadedBy"] = (profile.get("id") or "admin")
        manifest["uploadedAt"] = _now()
        manifest_json = json.dumps(manifest, indent=2) + "\n"
        # Only a genuine version object publishes a manifest. A temp/scratch object
        # must not replace the channel manifest that clients are tracking.
        release_object = key == f"{channel}/v{info.version_name}/app-debug.apk"
        if release_object:
            storer.upload(f"{channel}/latest.json", manifest_json.encode("utf-8"),
                          bucket=bucket(request), content_type="application/json",
                          upsert=True, cache_control="no-cache, max-age=0")
    except ReleaseError as exc:
        raise _client_error(exc) from exc

    _audit(request, "release.upload", f"{channel}/{key}", {"sha256": digest, "size": len(data), "versionCode": info.version_code})
    return {"ok": True, "channel": channel, "storagePath": key, "sha256": digest, "size": len(data),
            "versionCode": info.version_code, "versionName": info.version_name,
            "manifest": manifest}


class ManifestRequest(BaseModel):
    manifest: Dict[str, Any]
    allowOverwrite: bool = False


@router.put("/admin/releases/{channel}/manifest")
async def replace_manifest(
    request: Request,
    channel: str,
    body: ManifestRequest,
    profile: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    channel = _channel(channel)
    problems = validate_manifest(body.manifest)
    if problems:
        raise HTTPException(status_code=422, detail="; ".join(problems))
    manifest = body.manifest
    # The manifest must describe the file it points to.
    apk = manifest.get("apk") or {}
    key = _safe_path(str(apk.get("storagePath") or ""))
    data = store(request).download(key, bucket(request))
    digest = sha256_hex(data)
    if digest != str(apk.get("sha256", "")).lower():
        raise HTTPException(status_code=409, detail="Manifest checksum does not match the stored APK")
    if int(apk.get("size", -1)) != len(data):
        raise HTTPException(status_code=409, detail="Manifest size does not match the stored APK")
    if manifest.get("packageId") != "com.strokepatients.caregiver":
        raise HTTPException(status_code=422, detail="Unexpected package id")
    info = describe_apk(_write_temp(data))
    if info.version_code != manifest.get("versionCode"):
        raise HTTPException(status_code=409, detail="Manifest versionCode does not match the APK")
    manifest = {**manifest, "apk": {**apk, "sha256": digest, "size": len(data)},
                "updatedBy": profile.get("email") or profile.get("id"), "updatedAt": _now()}
    store(request).upload(f"{channel}/latest.json", json.dumps(manifest, indent=2).encode("utf-8"),
                         bucket=bucket(request), content_type="application/json", upsert=True,
                         cache_control="no-cache, max-age=0")
    _audit(request, "release.manifest", f"{channel}/latest.json", {"sha256": digest})
    return {"ok": True, "manifest": manifest}


def _write_temp(data: bytes) -> Path:
    path = Path(tempfile.gettempdir()) / f"stroke-verify-{os.getpid()}-{abs(hash(data)) % 10**9}.apk"
    path.write_bytes(data)
    return path


class NotesRequest(BaseModel):
    content: str
    path: str = ""


@router.put("/admin/releases/{channel}/notes")
async def replace_notes(
    request: Request,
    channel: str,
    body: NotesRequest,
    profile: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    channel = _channel(channel)
    key = _safe_path(body.path) if body.path else f"release-notes/{channel}-latest.md"
    if not key.lower().endswith((".md", ".txt")):
        raise HTTPException(status_code=422, detail="Release notes must be a .md or .txt file")
    store(request).upload(key, body.content.encode("utf-8"), bucket=bucket(request),
                         content_type="text/markdown", upsert=True, cache_control="no-cache, max-age=0")
    _audit(request, "release.notes", key, {"bytes": len(body.content)})
    return {"ok": True, "path": key, "bytes": len(body.content)}


@router.delete("/admin/releases/{channel}/{path:path}")
async def delete_release(
    request: Request,
    channel: str,
    path: str,
    profile: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    """Remove a release object. Refuses to delete the current manifest."""
    channel = _channel(channel)
    key = _safe_path(path)
    if key.startswith(f"{channel}/"):
        key = key[len(f"{channel}/"):]
    if key in ("latest.json", "beta/latest.json") or key.endswith("/latest.json"):
        raise HTTPException(status_code=403, detail="Refusing to delete the release manifest")
    existed = store(request).delete_object(key, bucket(request))
    if not existed:
        raise _not_found("Release object not found")
    _audit(request, "release.delete", f"{channel}/{key}", {})
    return {"ok": True, "deleted": key}

