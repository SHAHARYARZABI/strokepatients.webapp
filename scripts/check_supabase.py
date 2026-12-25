"""Read-only Supabase connectivity check. Never prints secret values."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

URL = os.environ["SUPABASE_URL"].rstrip("/")
PUB = os.environ["SUPABASE_PUBLISHABLE_KEY"]
SEC = os.environ["SUPABASE_SECRET_KEY"]
JWKS = os.environ["SUPABASE_JWKS_URL"]


def show(label: str, resp: httpx.Response) -> None:
    body = resp.text[:300].replace("\n", " ")
    print(f"[{label}] status={resp.status_code} body={body}")


def main() -> int:
    with httpx.Client(timeout=20) as c:
        r = c.get(f"{URL}/rest/v1/", headers={"apikey": PUB})
        show("openapi_publishable", r)
        paths = []
        if r.status_code == 200:
            try:
                paths = list(r.json().get("paths", {}).keys())
                print("tables/views visible to publishable key:", paths)
            except Exception:
                pass

        r = c.get(f"{URL}/rest/v1/", headers={"apikey": SEC, "Authorization": f"Bearer {SEC}"})
        show("openapi_secret", r)
        if r.status_code == 200:
            try:
                print("tables/views visible to secret key:", list(r.json().get("paths", {}).keys()))
            except Exception:
                pass

        r = c.get(f"{URL}/auth/v1/settings", headers={"apikey": PUB})
        show("auth_settings", r)

        r = c.get(f"{URL}/auth/v1/admin/users?per_page=5", headers={"apikey": SEC, "Authorization": f"Bearer {SEC}"})
        show("auth_admin_list_users", r)

        r = c.get(JWKS)
        show("jwks", r)
        if r.status_code == 200:
            try:
                print("jwks key count:", len(r.json().get("keys", [])))
            except Exception:
                pass

        # Probe whether a table exists already; 404/42P01 means connected but missing.
        r = c.get(f"{URL}/rest/v1/profiles?select=id&limit=1", headers={"apikey": SEC, "Authorization": f"Bearer {SEC}"})
        show("probe_profiles", r)

        # Probe support for direct SQL endpoints (will normally fail without PAT/DB password).
        for label, url, headers in (
            ("mgmt_api_projects", f"https://api.supabase.com/v1/projects/{URL.rsplit('.', 2)[0].split('//')[1]}", {"Authorization": f"Bearer {SEC}"}),
            ("pg_meta", f"{URL}/pg/query", {"apikey": SEC, "Authorization": f"Bearer {SEC}"}),
        ):
            try:
                r = c.get(url, headers=headers)
                show(label, r)
            except Exception as exc:
                print(f"[{label}] error={type(exc).__name__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
