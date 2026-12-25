"""Prepare a portable, project-local Android build toolchain (no admin rights needed).

Downloads Temurin JDK 21 and Android command-line tools into .toolchain/, then uses
sdkmanager to install platform-tools, platforms;android-35 and build-tools;35.0.0.
Already-downloaded archives and installed SDK parts are reused.

Usage (Windows):
    python scripts/setup_android_toolchain.py

Then build (PowerShell):
    $env:JAVA_HOME = "$PWD\\.toolchain\\jdk"
    $env:ANDROID_HOME = "$PWD\\.toolchain\\android-sdk"
    $env:GRADLE_USER_HOME = "$PWD\\.toolchain\\gradle-home"
    cd mobile\\android; .\\gradlew.bat assembleDebug
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TC = ROOT / ".toolchain"
JDK_DIR = TC / "jdk"
SDK_DIR = TC / "android-sdk"
JDK_URL = "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jdk/hotspot/normal/eclipse"
CMDLINE_URL = "https://dl.google.com/android/repository/commandlinetools-win-13114758_latest.zip"
SDK_PACKAGES = ["platform-tools", "platforms;android-35", "build-tools;35.0.0"]


def download(url: str, dest: Path, min_bytes: int = 100_000_000) -> None:
    if dest.exists() and dest.stat().st_size >= min_bytes:
        print(f"[reuse] {dest.name} ({dest.stat().st_size} bytes)", flush=True)
        return
    print(f"[download] {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "stroke-patients-toolchain/1.0"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
        total = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            fh.write(chunk)
            total += len(chunk)
            if total % (20 * 1024 * 1024) < 1024 * 1024:
                print(f"  ... {total // (1024 * 1024)} MB", flush=True)
    tmp.replace(dest)
    print(f"[ok] {dest.name} ({dest.stat().st_size} bytes)", flush=True)


def extract_strip(zip_path: Path, dest: Path) -> None:
    if dest.exists() and any(dest.iterdir()):
        print(f"[reuse] {dest}", flush=True)
        return
    dest.mkdir(parents=True, exist_ok=True)
    print(f"[extract] {zip_path.name} -> {dest}", flush=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            parts = Path(info.filename).parts
            if len(parts) <= 1:
                continue
            target = dest.joinpath(*parts[1:])
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
    print(f"[ok] extracted {dest}", flush=True)


def run_sdkmanager(sdkmanager: Path, args: list[str], env: dict, timeout: int) -> None:
    if os.name == "nt":
        # Run from the bin folder with a plain .bat name so spaces in the project path are safe.
        cmdline = "sdkmanager.bat " + " ".join(f'"{a}"' for a in args)
        subprocess.run(cmdline, cwd=str(sdkmanager.parent), shell=True, input="y\n" * 40, text=True, env=env, timeout=timeout)
    else:
        subprocess.run([str(sdkmanager)] + args, input="y\n" * 40, text=True, env=env, timeout=timeout)


def main() -> int:
    TC.mkdir(parents=True, exist_ok=True)
    jdk_zip = TC / "jdk21.zip"
    cmdline_zip = TC / "cmdline-tools.zip"
    download(JDK_URL, jdk_zip)
    download(CMDLINE_URL, cmdline_zip, min_bytes=50_000_000)
    extract_strip(jdk_zip, JDK_DIR)
    latest = SDK_DIR / "cmdline-tools" / "latest"
    extract_strip(cmdline_zip, latest)
    if os.name != "nt":
        for p in (latest / "bin").iterdir():
            p.chmod(p.stat().st_mode | stat.S_IEXEC)

    java_exe = JDK_DIR / "bin" / ("java.exe" if os.name == "nt" else "java")
    sdkmanager = latest / "bin" / ("sdkmanager.bat" if os.name == "nt" else "sdkmanager")
    if not java_exe.exists() or not sdkmanager.exists():
        print(f"[error] missing java ({java_exe.exists()}) or sdkmanager ({sdkmanager.exists()})", flush=True)
        return 1

    env = dict(os.environ)
    env["JAVA_HOME"] = str(JDK_DIR)
    env["ANDROID_HOME"] = str(SDK_DIR)
    env["ANDROID_SDK_ROOT"] = str(SDK_DIR)
    env["PATH"] = str(JDK_DIR / "bin") + os.pathsep + str(latest / "bin") + os.pathsep + env.get("PATH", "")
    base = [f"--sdk_root={SDK_DIR}"]
    print("[sdkmanager] accepting licenses", flush=True)
    run_sdkmanager(sdkmanager, base + ["--licenses"], env, 300)
    print("[sdkmanager] installing: " + ", ".join(SDK_PACKAGES), flush=True)
    run_sdkmanager(sdkmanager, base + SDK_PACKAGES, env, 1800)
    ok = all(
        any(SDK_DIR.glob(p))
        for p in ("platform-tools/adb.exe" if os.name == "nt" else "platform-tools/adb",
                  "platforms/android-35/android.jar", "build-tools/35.0.0")
    )
    print(f"[done] JDK: {JDK_DIR}", flush=True)
    print(f"[done] Android SDK: {SDK_DIR}", flush=True)
    print(f"[done] SDK parts present: {ok}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
