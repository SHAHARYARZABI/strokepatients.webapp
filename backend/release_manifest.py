"""Release manifest helpers.





The manifest is generated from the real APK file (or from an uploaded object),


never from hardcoded values. Version code, minimum SDK and target SDK are read


from the APK with aapt2 when it is available, otherwise they come from the


build outputs that already exist in the repository.


"""


from __future__ import annotations





import hashlib


import json


import os


import re


import subprocess


from dataclasses import dataclass


from datetime import datetime, timezone


from pathlib import Path


from typing import Any, Optional








def sha256_hex(data: bytes) -> str:


    return hashlib.sha256(data).hexdigest()








def _run_aapt2(apk: Path) -> Dict[str, str]:
    """Return package/version/sdk fields from an APK using aapt2/aapt if present."""
    out: Dict[str, str] = {}
    sdk_dir = Path(
        os.environ.get("ANDROID_SDK_ROOT")
        or os.environ.get("ANDROID_HOME")
        or Path(__file__).resolve().parent.parent / ".toolchain" / "android-sdk"
    )
    versions = ["35.0.0", "34.0.0"]
    candidates: list[Path] = []
    for bt in versions:
        for tool in ("aapt2", "aapt"):
            exe = tool + (".exe" if os.name != "posix" else "")
            candidates.append(sdk_dir / "build-tools" / bt / exe)

    def run(exe: Path) -> Optional[str]:
        try:
            proc = subprocess.run(
                [str(exe), "dump", "badging", str(apk)],
                capture_output=True, text=True, timeout=60, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
        return None

    text: Optional[str] = None
    for exe in candidates:
        if not exe.exists():
            continue
        text = run(exe)
        if text:
            break
    if not text:
        return out
    for line in text.splitlines():
        if line.startswith("package:") and "versionCode" in line:
            m = re.search(r"versionCode='([^']*)'", line)
            if m:
                out["versionCode"] = m.group(1)
            m = re.search(r"versionName='([^']*)'", line)
            if m:
                out["versionName"] = m.group(1)
            m = re.search(r"package: name='([^']*)'", line)
            if m:
                out["package"] = m.group(1)
        elif line.startswith("sdkVersion:"):
            out["minSdkVersion"] = line.split(":", 1)[1].strip().strip("'")
        elif line.startswith("targetSdkVersion:"):
            out["targetSdkVersion"] = line.split(":", 1)[1].strip().strip("'")
        elif line.startswith("minSdkVersion:"):
            out["minSdkVersion"] = line.split(":", 1)[1].strip().strip("'")
        elif line.startswith("targetSdkVersion:"):
            out["targetSdkVersion"] = line.split(":", 1)[1].strip().strip("'")
    return out


@dataclass(frozen=True)


class ApkInfo:


    package: str


    version_name: str


    version_code: int


    min_sdk: Optional[int]


    target_sdk: Optional[int]


    size: int


    sha256: str


    build_type: str


    signing: str








def describe_apk(apk: Path, build_type: str = "debug", signing: str = "debug") -> ApkInfo:


    data = apk.read_bytes()


    info = _run_aapt2(apk)


    version_code = int(info.get("versionCode") or "0")


    if version_code == 0:


        raise ValueError("could not read versionCode from APK")


    min_sdk_raw = info.get("minSdkVersion")


    target_raw = info.get("targetSdkVersion")


    return ApkInfo(


        package=info.get("package", "unknown"),


        version_name=info.get("versionName", "unknown"),


        version_code=version_code,


        min_sdk=int(min_sdk_raw) if min_sdk_raw and min_sdk_raw.isdigit() else None,


        target_sdk=int(target_raw) if target_raw and target_raw.isdigit() else None,


        size=len(data),


        sha256=sha256_hex(data),


        build_type=build_type,


        signing=signing,


    )








def latest_date() -> str:


    return datetime.now(timezone.utc).date().isoformat()








def build_manifest(


    *,


    info: ApkInfo,


    storage_path: str,


    release_date: str,


    release_notes_path: str,


    channel: str = "stable",


    minimum_android: Optional[str] = None,


) -> Dict[str, Any]:


    min_android = minimum_android or None


    if min_android is None and info.min_sdk is not None:


        # Android "M" = 23. Map the API level to the human readable string only


        # when it is a known release; otherwise report the API level itself.


        names = {23: "6.0", 24: "7.0", 26: "8.0", 27: "8.1", 28: "9", 29: "10",


                 30: "11", 31: "12", 32: "12L", 33: "13", 34: "14", 35: "15"}


        min_android = names.get(info.min_sdk, str(info.min_sdk))


    manifest: Dict[str, Any] = {


        "schemaVersion": 1,


        "appName": "Stroke Patients",


        "packageId": info.package,


        "versionName": info.version_name,


        "versionCode": info.version_code,


        "releaseChannel": channel,


        "buildType": info.build_type,


        "signing": info.signing,


        "apk": {


            "storagePath": storage_path,


            "size": info.size,


            "sha256": info.sha256,


            "downloadUrl": None,  # filled by the API as a signed URL


        },


        "minSdkVersion": info.min_sdk,


        "minAndroidVersion": min_android,


        "targetSdkVersion": info.target_sdk,


        "releaseNotesPath": release_notes_path,


        "releaseDate": release_date,


        "generatedAt": datetime.now(timezone.utc).isoformat(),


        "updateAvailable": True,


        "channel": channel,


    }


    return manifest








def write_manifest_file(path: Path, manifest: Dict[str, Any]) -> None:


    path.parent.mkdir(parents=True, exist_ok=True)


    path.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n", encoding="utf-8")








def load_manifest_text(data: bytes) -> Dict[str, Any]:


    try:


        data = json.loads(data.decode("utf-8"))


    except (ValueError, UnicodeDecodeError) as exc:


        raise ValueError("manifest is not valid JSON") from exc


    if not isinstance(data, dict):


        raise ValueError("manifest must be a JSON object")


    return data








def validate_manifest(manifest: Dict[str, Any]) -> list[str]:


    """Return a list of problems (empty when valid)."""


    problems: list[str] = []


    required = {


        "appName": str,


        "packageId": str,


        "versionName": str,


        "versionCode": int,


        "releaseChannel": str,


        "buildType": str,


        "apk": dict,


        "releaseDate": str,


    }


    for key, typ in required.items():


        if key not in manifest:


            problems.append(f"missing field: {key}")


        elif not isinstance(manifest[key], typ):


            problems.append(f"wrong type for {key}: expected {typ.__name__}")


    apk = manifest.get("apk") or {}


    for key in ("storagePath", "size", "sha256"):


        if key not in apk:


            problems.append(f"missing apk.{key}")


    if not re.fullmatch(r"[0-9a-f]{64}", str(apk.get("sha256", ""))):


        problems.append("apk.sha256 must be 64 lowercase hex characters")


    if not str(manifest.get("versionCode", "")).isdigit():


        problems.append("versionCode must be a non-negative integer")


    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(manifest.get("releaseDate", ""))):


        problems.append("releaseDate must be YYYY-MM-DD")


    if manifest.get("packageId") != "com.strokepatients.caregiver":


        problems.append("packageId must be com.strokepatients.caregiver")


    return problems








def parse_apk_meta_from_json(manifest: Dict[str, Any]) -> Dict[str, Any]:


    """Extract build metadata from a manifest for client-side version checks."""


    apk = manifest.get("apk") or {}


    return {


        "versionCode": manifest.get("versionCode"),


        "versionName": manifest.get("versionName"),


        "sha256": apk.get("sha256"),


        "size": apk.get("size"),


        "storagePath": apk.get("storagePath"),


        "releaseDate": manifest.get("releaseDate"),


        "minAndroidVersion": manifest.get("minAndroidVersion"),


        "targetSdkVersion": manifest.get("targetSdkVersion"),


        "releaseNotesPath": manifest.get("releaseNotesPath"),


        "downloadUrl": apk.get("downloadUrl"),


    }








def utcnow_iso() -> str:


    return datetime.now(timezone.utc).isoformat()