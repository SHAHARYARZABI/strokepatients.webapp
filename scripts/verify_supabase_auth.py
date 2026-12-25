"""Safe verification of Supabase Auth + JWKS verification.

Creates a temporary Auth user, signs in with the publishable key, verifies the
access token against the project's JWKS, then deletes the temporary user.
No secret values or tokens are printed.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from backend.config import get_settings  # noqa: E402
from backend.security import verify_supabase_jwt  # noqa: E402
from backend.supabase_client import SupabaseClient  # noqa: E402


def main() -> int:
    s = get_settings()
    if not s.supabase_configured:
        print("Supabase is not configured.")
        return 1
    email = f"verify-{uuid.uuid4().hex[:10]}@example.invalid"
    password = "Verify-" + uuid.uuid4().hex
    db = SupabaseClient(s.supabase_url, s.supabase_secret_key)
    user_id = None
    try:
        user = db.auth_create_user(email, password, "Verification Temp User")
        user_id = user["id"]
        print("auth_admin_create_user: OK")
        r = httpx.post(
            f"{s.supabase_url}/auth/v1/token",
            params={"grant_type": "password"},
            headers={"apikey": s.supabase_publishable_key, "Content-Type": "application/json"},
            json={"email": email, "password": password},
            timeout=15,
        )
        if r.status_code != 200:
            print(f"password_sign_in: FAILED (status {r.status_code})")
            return 1
        token = r.json().get("access_token")
        print("password_sign_in: OK")
        claims = verify_supabase_jwt(token, s)
        ok = claims.get("sub") == user_id and claims.get("aud") == s.jwt_aud and claims.get("iss") == s.jwt_issuer
        print(f"jwks_jwt_verify: {'OK' if ok else 'FAILED'} (sub match={claims.get('sub') == user_id}, aud={claims.get('aud')}, iss match={claims.get('iss') == s.jwt_issuer})")
        try:
            db.select("profiles", {"id": f"eq.{user_id}", "limit": "1"})
            print("profiles_table: EXISTS")
        except Exception as exc:
            status = getattr(exc, "status", None)
            code = getattr(exc, "code", "")
            message = getattr(exc, "message", "")
            missing = status == 404 or code == "PGRST205" or "Could not find the table" in message
            print(f"profiles_table: {'MISSING (migration not applied yet)' if missing else 'ERROR status=' + str(status)}")
        return 0 if ok else 1
    finally:
        if user_id:
            try:
                db.auth_delete_user(user_id)
                print("cleanup_temp_user: OK")
            except Exception as exc:
                print(f"cleanup_temp_user: FAILED {type(exc).__name__}")
        db.close()


if __name__ == "__main__":
    sys.exit(main())
