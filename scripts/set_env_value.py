"""Safely set one key in the local .env file without printing its value.

Usage: python scripts/set_env_value.py KEY VALUE
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"

if len(sys.argv) != 3:
    print("usage: set_env_value.py KEY VALUE")
    sys.exit(2)
key, value = sys.argv[1], sys.argv[2]
if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
    print("invalid key")
    sys.exit(2)
quoted_keys = {"SUPABASE_DB_PASSWORD", "ADMIN_PASSWORD", "GEMINI_API_KEY", "FIREBASE_SERVICE_ACCOUNT_JSON"}
line_value = f"'{value}'" if key in quoted_keys else value
lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
out: list[str] = []
found = False
for line in lines:
    if line.startswith(f"{key}="):
        if not found:
            out.append(f"{key}={line_value}")
            found = True
        continue
    out.append(line)
if not found:
    out.append(f"{key}={line_value}")
ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
print(f"updated {key} in .env")
