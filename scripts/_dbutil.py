"""Shared direct PostgreSQL connection helper for migration/verification scripts.

Credentials come from .env (SUPABASE_DB_PASSWORD, SUPABASE_DB_HOST, ...).
Never prints secrets.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def db_params() -> dict:
    endpoint_file = ROOT / ".db_endpoint.json"
    saved = {}
    if endpoint_file.exists():
        try:
            saved = json.loads(endpoint_file.read_text(encoding="utf-8"))
        except Exception:
            saved = {}
    host = os.getenv("SUPABASE_DB_HOST", "").strip() or saved.get("host", "")
    port = int(os.getenv("SUPABASE_DB_PORT", "").strip() or saved.get("port", 5432))
    user = os.getenv("SUPABASE_DB_USER", "").strip() or saved.get("user", "")
    dbname = os.getenv("SUPABASE_DB_NAME", "").strip() or saved.get("dbname", "postgres")
    password = os.getenv("SUPABASE_DB_PASSWORD", "")
    if not (host and user and password):
        raise RuntimeError("Database connection is not configured (SUPABASE_DB_HOST/USER/PASSWORD).")
    return {"host": host, "port": port, "user": user, "password": password, "dbname": dbname}


def connect():
    import psycopg

    return psycopg.connect(**db_params(), sslmode="require", connect_timeout=12)
