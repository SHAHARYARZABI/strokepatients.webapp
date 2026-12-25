"""Apply the initial schema migration inside a single transaction.

Usage:
    python scripts/apply_migration.py --dry-run   # execute + rollback (syntax/object check)
    python scripts/apply_migration.py --apply     # execute + commit

Safety:
  * Refuses to run if public already contains tables other than the 16 expected ones.
  * Everything runs in one transaction; a failure rolls back completely.
  * Never prints credentials.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts._dbutil import connect  # noqa: E402

MIGRATION = ROOT / "supabase" / "migrations" / "20261225000001_initial_schema.sql"
EXPECTED_TABLES = {
    "profiles", "caregivers", "patients", "patient_caregivers", "patient_pairing_codes",
    "patient_devices", "device_sessions", "patient_requests", "request_replies",
    "request_ask_events", "communication_history", "notifications", "caregiver_device_tokens",
    "patient_need_usage", "audit_logs", "app_settings",
}


def snapshot(cur) -> dict:
    cur.execute("select tablename from pg_tables where schemaname='public' order by 1")
    tables = [r[0] for r in cur.fetchall()]
    cur.execute(
        "select count(*) from pg_policies where schemaname='public'"
    )
    policies = cur.fetchone()[0]
    cur.execute(
        "select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public'"
    )
    funcs = cur.fetchone()[0]
    cur.execute(
        "select count(*) from pg_trigger t join pg_class c on c.oid=t.tgrelid "
        "join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and not t.tgisinternal"
    )
    triggers = cur.fetchone()[0]
    return {"tables": tables, "policies": policies, "functions": funcs, "triggers": triggers}


def main() -> int:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    sql = MIGRATION.read_text(encoding="utf-8")
    if not sql.strip():
        print("Migration file is empty.")
        return 1

    with connect() as conn:
        with conn.cursor() as cur:
            # Must be a top-level transaction we control explicitly.
            cur.execute("begin")
            before = snapshot(cur)
            existing = set(before["tables"])
            unexpected = sorted(existing - EXPECTED_TABLES)
            if unexpected:
                print("REFUSING: unexpected existing tables in public:", unexpected)
                conn.rollback()
                return 2
            print("before:", before)

            cur.execute(sql)

            after = snapshot(cur)
            print("after (inside transaction):", after)

            missing = sorted(EXPECTED_TABLES - set(after["tables"]))
            if missing:
                print("FAILED: missing tables:", missing)
                conn.rollback()
                return 1

            if args.dry_run:
                conn.rollback()
                print("DRY_RUN_OK: migration executed cleanly and was rolled back. No changes were kept.")
                return 0

            conn.commit()
            print("APPLIED_AND_COMMITTED: migration applied in one transaction.")
            return 0


if __name__ == "__main__":
    sys.exit(main())
