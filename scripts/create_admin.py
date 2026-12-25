"""Create the first Admin account in Supabase (trusted one-time bootstrap).

Usage:
    set ADMIN_EMAIL and ADMIN_PASSWORD (and optional ADMIN_NAME) in .env
    python scripts/create_admin.py

Requires the database migration to be applied first. Never prints secrets.
"""
from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

import os  # noqa: E402

from backend.config import get_settings  # noqa: E402
from backend.supabase_client import SupabaseClient, SupabaseError  # noqa: E402


def main() -> int:
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    name = os.getenv("ADMIN_NAME", "Administrator").strip() or "Administrator"
    if not email or "@" not in email:
        print("Set ADMIN_EMAIL in .env to a valid email address.")
        return 1
    if len(password) < 10:
        print("Set ADMIN_PASSWORD in .env to at least 10 characters.")
        return 1
    settings = get_settings()
    if not settings.supabase_configured:
        print("Supabase environment variables are not configured.")
        return 1

    db = SupabaseClient(settings.supabase_url, settings.supabase_secret_key)
    try:
        existing_profile = db.select("profiles", {"email": f"eq.{email}", "limit": "1"})
        if existing_profile:
            print("A profile already exists for this email. Use another email or manage it in the admin dashboard.")
            return 1
        try:
            user = db.auth_create_user(email, password, name)
        except SupabaseError as exc:
            print(f"Supabase Auth refused to create the user (status={exc.status}, code={exc.code or 'n/a'}).")
            print("If this email already exists in Auth, remove it in the Supabase dashboard or use another email.")
            return 1
        user_id = user["id"]
        try:
            db.insert(
                "profiles",
                {"id": user_id, "email": email, "display_name": name, "role": "admin", "is_active": True},
            )
        except SupabaseError as exc:
            try:
                db.auth_delete_user(user_id)
            except Exception:
                pass
            print(f"Auth user was created but the profile insert failed (status={exc.status}, code={exc.code or 'n/a'}).")
            print("Check that the migration has been applied, then try again.")
            if exc.code == "42P01" or "Could not find the table" in exc.message:
                print("The database schema is missing. Apply supabase/migrations/20261225000001_initial_schema.sql first.")
            return 1
        db.insert(
            "audit_logs",
            {
                "actor_profile_id": user_id,
                "actor_role": "admin",
                "action": "admin.bootstrap",
                "entity_type": "profile",
                "entity_id": user_id,
                "metadata": {"email": email},
            },
            returning=False,
        )
        print(f"Admin account created for {email} (profile {user_id}).")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
