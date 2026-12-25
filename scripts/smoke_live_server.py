"""Smoke test a running uvicorn server backed by real Supabase (no secrets printed)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import httpx  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8012"
URL = os.environ["SUPABASE_URL"].rstrip("/")
PUB = os.environ["SUPABASE_PUBLISHABLE_KEY"]
EMAIL = os.environ["ADMIN_EMAIL"]
PASSWORD = os.environ["ADMIN_PASSWORD"]

results = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    with httpx.Client(timeout=20) as c:
        h = c.get(f"{BASE}/api/health")
        hj = h.json() if h.status_code == 200 else {}
        check("server_health", h.status_code == 200 and hj.get("ok") is True and hj.get("dataBackend") == "supabase", f"status={h.status_code} dataBackend={hj.get('dataBackend')}")
        cfg = c.get(f"{BASE}/api/config").json()
        check("server_config_public_only", os.environ["SUPABASE_SECRET_KEY"] not in str(cfg) and cfg.get("supabasePublishableKey") == PUB, "no secret in /api/config")
        for path in ("/", "/patient", "/caretaker", "/setup", "/admin", "/static/admin.js"):
            r = c.get(f"{BASE}{path}")
            check(f"page_{path}", r.status_code == 200, f"status={r.status_code}")
        tok = c.post(
            f"{URL}/auth/v1/token", params={"grant_type": "password"},
            headers={"apikey": PUB, "Content-Type": "application/json"},
            json={"email": EMAIL, "password": PASSWORD},
        )
        check("auth_sign_in", tok.status_code == 200, f"status={tok.status_code}")
        access = tok.json().get("access_token", "") if tok.status_code == 200 else ""
        hdr = {"Authorization": f"Bearer {access}"}
        me = c.get(f"{BASE}/api/auth/me", headers=hdr)
        check("server_admin_me", me.status_code == 200 and me.json().get("role") == "admin", f"status={me.status_code} role={me.json().get('role') if me.status_code == 200 else 'n/a'}")
        ov = c.get(f"{BASE}/api/admin/overview", headers=hdr)
        check("server_admin_overview", ov.status_code == 200 and "counts" in ov.json(), f"status={ov.status_code} counts={ov.json().get('counts') if ov.status_code == 200 else 'n/a'}")
        pts = c.get(f"{BASE}/api/admin/patients", headers=hdr)
        check("server_admin_patients", pts.status_code == 200 and isinstance(pts.json(), list), f"status={pts.status_code} count={len(pts.json()) if pts.status_code == 200 else 'n/a'}")
        cgs = c.get(f"{BASE}/api/admin/caregivers", headers=hdr)
        check("server_admin_caregivers", cgs.status_code == 200 and isinstance(cgs.json(), list), f"status={cgs.status_code} count={len(cgs.json()) if cgs.status_code == 200 else 'n/a'}")
        unauth = c.get(f"{BASE}/api/admin/patients")
        check("server_unauth_401", unauth.status_code == 401, f"status={unauth.status_code}")
        t = c.post(f"{BASE}/api/ws/ticket", headers=hdr)
        check("server_ws_ticket", t.status_code == 200 and t.json().get("role") == "admin", f"status={t.status_code}")
        if t.status_code == 200:
            try:
                from websockets.sync.client import connect as ws_connect

                ws_url = BASE.replace("http://", "ws://").replace("https://", "wss://") + f"/ws?ticket={t.json()['ticket']}"
                with ws_connect(ws_url, open_timeout=10) as ws:
                    hello = ws.recv(timeout=10)
                    ws.send('{"type":"ping"}')
                    pong = ws.recv(timeout=10)
                import json

                check("server_ws_ping_pong", json.loads(hello).get("type") == "connected" and json.loads(pong).get("type") == "pong", "real WebSocket handshake + ping/pong")
            except Exception as exc:
                check("server_ws_ping_pong", False, f"{type(exc).__name__}: {str(exc)[:120]}")
    failed = [r for r in results if not r[1]]
    print(f"\nSMOKE SUMMARY: {len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
