"""Sync the caregiver web UI into mobile/www for the Capacitor Android project.

Usage:
    python scripts/sync_mobile_web.py --api-base https://your-backend.example.com

For local Android emulator development against a local backend use:
    python scripts/sync_mobile_web.py --api-base http://10.0.2.2:8000

The API base URL is public configuration, never a secret. Tokens stay in the
WebView localStorage and are sent only to the configured backend.
"""
from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
MOBILE = ROOT / "mobile"
WWW = MOBILE / "www"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-base", default="http://10.0.2.2:8000", help="Public backend base URL")
    args = parser.parse_args()
    api_base = args.api_base.rstrip("/")
    WWW.mkdir(parents=True, exist_ok=True)

    html = (FRONTEND / "caretaker.html").read_text(encoding="utf-8")
    html = html.replace('href="/static/styles.css"', 'href="./styles.css"')
    # The inline SP_API_BASE script below replaces the web split-hosting config.
    html = html.replace('<script src="/static/config.js"></script>', '')
    html = html.replace(
        '<script src="/static/caretaker.js"></script>',
        f'<script>window.SP_API_BASE = {api_base!r};</script>\n'
        '  <script src="./native-push.js"></script>\n'
        '  <script src="./caretaker.js"></script>',
    )
    html = html.replace('href="/patient"', 'href="#"').replace('href="/setup"', 'href="#"')
    html = html.replace('href="/admin"', 'href="#"')
    (WWW / "index.html").write_text(html, encoding="utf-8")
    (WWW / "styles.css").write_text((FRONTEND / "styles.css").read_text(encoding="utf-8"), encoding="utf-8")
    js = (FRONTEND / "caretaker.js").read_text(encoding="utf-8")
    js = js.replace('href="/patient"', 'href="#"')
    (WWW / "caretaker.js").write_text(js, encoding="utf-8")
    native = MOBILE / "native-push.js"
    if native.exists():
        (WWW / "native-push.js").write_text(native.read_text(encoding="utf-8"), encoding="utf-8")
    else:
        (WWW / "native-push.js").write_text("// native push helper missing\n", encoding="utf-8")
    print(f"Synced mobile/www (API base: {api_base})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
