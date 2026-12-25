"""Read-only review of the current Supabase PostgreSQL state before migration."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts._dbutil import connect  # noqa: E402

OUR_TABLES = {
    "profiles", "caregivers", "patients", "patient_caregivers", "patient_pairing_codes",
    "patient_devices", "device_sessions", "patient_requests", "request_replies",
    "request_ask_events", "communication_history", "notifications", "caregiver_device_tokens",
    "patient_need_usage", "audit_logs", "app_settings",
}
OUR_FUNCS = {"set_updated_at", "increment_need_usage", "is_admin", "is_assigned_caregiver"}

with connect() as conn:
    with conn.cursor() as cur:
        cur.execute("select current_user, current_database(), version(), inet_server_addr()::text")
        print("connection:", cur.fetchone()[0], "|", cur.fetchone.__self__.rowcount if False else "", end="")
        row = cur.fetchone() if False else None
        cur.execute("select current_user, current_database(), version(), inet_server_addr()::text")
        u, d, v, addr = cur.fetchone()
        print(f"user={u} db={d} addr={addr or 'pooler'} version={v.split(',')[0]}")

        cur.execute("select datname from pg_database where not datistemplate order by 1")
        print("databases:", [r[0] for r in cur.fetchall()])

        cur.execute("select nspname from pg_namespace where nspname not like 'pg_%' and nspname <> 'information_schema' order by 1")
        print("schemas:", [r[0] for r in cur.fetchall()])

        cur.execute("select extname, extnamespace::regnamespace::text from pg_extension order by 1")
        print("extensions:", cur.fetchall())

        cur.execute(
            "select tablename from pg_tables where schemaname='public' order by 1"
        )
        tables = [r[0] for r in cur.fetchall()]
        print("public tables:", len(tables), tables)
        for t in tables:
            cur.execute(f'select count(*) from public."{t}"')
            print(f"  rows {t}: {cur.fetchone()[0]}")
            if t not in OUR_TABLES:
                print(f"  WARNING unexpected existing table: {t}")

        cur.execute(
            "select proname, pg_get_function_identity_arguments(p.oid), prosecdef "
            "from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public' order by 1"
        )
        funcs = cur.fetchall()
        print("public functions:", funcs)
        for f in funcs:
            if f[0] in OUR_FUNCS and f[0] not in ("set_updated_at",):
                print("  NOTE existing function name overlaps migration:", f)

        cur.execute(
            "select c.relname, c.relrowsecurity, c.relforcerowsecurity from pg_class c "
            "join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' order by 1"
        )
        print("rls state:", cur.fetchall())

        cur.execute(
            "select table_name, grantee, string_agg(privilege_type, ',' order by privilege_type) "
            "from information_schema.role_table_grants where table_schema='public' and grantee in ('anon','authenticated','service_role') "
            "group by 1,2 order by 1,2"
        )
        print("existing grants (anon/authenticated/service_role):", cur.fetchall())

        cur.execute(
            "select policyname, tablename, cmd, roles from pg_policies where schemaname='public' order by 1"
        )
        policies = cur.fetchall()
        print("existing policies:", len(policies), policies[:5])

        cur.execute("select count(*) from auth.users")
        print("auth.users count:", cur.fetchone()[0])

        cur.execute(
            "select rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole from pg_roles "
            "where rolname in ('postgres','anon','authenticated','service_role','supabase_admin','authenticator') order by 1"
        )
        print("roles:", cur.fetchall())

        cur.execute("select has_function_privilege('anon','gen_random_uuid()','execute'), current_setting('server_version_num')")
        print("gen_random_uuid anon-exec / server_version_num:", cur.fetchall() if False else cur.fetchone())

        cur.execute("select pg_get_userbyid(datdba), datname from pg_database where datname=current_database()")
        print("db owner:", cur.fetchall())

        cur.execute(
            "select n.nspname, count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace "
            "where n.nspname not in ('pg_catalog','information_schema','pg_toast') and c.relkind='r' group by 1 order by 1"
        )
        print("tables by schema:", cur.fetchall())
