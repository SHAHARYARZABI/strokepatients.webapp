"""Application configuration loaded from environment / .env (server only)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    frontend_dir: Path
    data_file: Path
    supabase_url: str
    supabase_publishable_key: str
    supabase_secret_key: str
    supabase_jwks_url: str
    jwt_aud: str
    jwt_issuer: str
    data_backend: str
    cors_origins: tuple[str, ...]
    ws_ticket_ttl_sec: int = 60
    pairing_ttl_min: int = 15
    patient_session_days: int = 30
    release_bucket: str = "stroke-patients-releases"
    release_apk_path: Path = BASE_DIR / "mobile" / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_secret_key and self.supabase_jwks_url)


def _origins() -> tuple[str, ...]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return ("*",) if os.getenv("APP_ENV", "dev") != "production" else ()
    return tuple(o.strip() for o in raw.split(",") if o.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    backend = os.getenv("DATA_BACKEND", "").strip().lower()
    if backend not in ("supabase", "memory"):
        backend = "supabase" if (url and os.getenv("SUPABASE_SECRET_KEY", "").strip()) else "memory"
    return Settings(
        base_dir=BASE_DIR,
        frontend_dir=BASE_DIR / "frontend",
        data_file=BASE_DIR / "data" / "needs.json",
        supabase_url=url,
        supabase_publishable_key=os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip(),
        supabase_secret_key=os.getenv("SUPABASE_SECRET_KEY", "").strip(),
        supabase_jwks_url=os.getenv("SUPABASE_JWKS_URL", "").strip()
        or (f"{url}/auth/v1/.well-known/jwks.json" if url else ""),
        jwt_aud=os.getenv("SUPABASE_JWT_AUD", "authenticated").strip(),
        jwt_issuer=(f"{url}/auth/v1" if url else ""),
        data_backend=backend,
        cors_origins=_origins(),
        ws_ticket_ttl_sec=int(os.getenv("WS_TICKET_TTL_SEC", "60")),
        pairing_ttl_min=int(os.getenv("PAIRING_TTL_MIN", "15")),
        patient_session_days=int(os.getenv("PATIENT_SESSION_DAYS", "30")),
        release_bucket=os.getenv("RELEASE_BUCKET", "stroke-patients-releases").strip(),
        release_apk_path=Path(os.getenv("RELEASE_APK_PATH", "").strip() or (BASE_DIR / "mobile" / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk")),
    )
