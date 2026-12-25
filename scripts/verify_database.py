"""Verify the applied Supabase schema: tables, FKs, indexes, triggers, functions, grants, RLS."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts._dbutil import connect  # noqa: E402

EXPECTED_TABLES = {
    "profiles", "caregivers", "patients", "patient_caregivers", "patient_pairing_codes",
    "patient_devices", "device_sessions", "patient_requests", "request_replies",
    "request_ask_events", "communication_history", "notifications", "caregiver_device_tokens",
    "patient_need_usage", "audit_logs", "app_settings",
}
POLICY_TABLES = {
    "profiles", "caregivers", "patients", "patient_caregivers", "patient_devices",
    "patient_requests", "request_replies", "request_ask_events", "communication_history",
    "notifications", "caregiver_device_tokens", "audit_logs", "app_settings",
}
SERVER_ONLY_TABLES = {"patient_pairing_codes", "device_sessions", "patient_need_usage"}
EXPECTED_POLICIES = {
    ("profiles", "profiles_select_self_or_admin"),
    ("caregivers", "caregivers_select_self_or_admin"),
    ("patients", "patients_select_admin_or_assigned"),
    ("patient_caregivers", "patient_caregivers_select_admin_or_own"),
    ("patient_devices", "patient_devices_select_admin_or_assigned"),
    ("patient_requests", "patient_requests_select_admin_or_assigned"),
    ("request_replies", "request_replies_select_admin_or_assigned"),
    ("request_ask_events", "request_ask_events_select_admin_or_assigned"),
    ("communication_history", "communication_history_select_admin_or_assigned"),
    ("notifications", "notifications_select_recipient_or_admin"),
    ("caregiver_device_tokens", "caregiver_device_tokens_select_own_or_admin"),
    ("audit_logs", "audit_logs_select_admin"),
    ("app_settings", "app_settings_select_admin"),
}
EXPECTED_TRIGGERS = {
    ("profiles", "profiles_set_updated_at"),
    ("patients", "patients_set_updated_at"),
    ("patient_requests", "patient_requests_set_updated_at"),
    ("app_settings", "app_settings_set_updated_at"),
}
EXPECTED_INDEXES = {
    "patient_caregivers_active_unique", "patient_caregivers_caregiver_active_idx",
    "patient_pairing_codes_patient_idx", "patient_devices_patient_idx", "device_sessions_device_idx",
    "patient_requests_patient_created_idx", "patient_requests_open_idx",
    "request_replies_request_idx", "request_replies_patient_idx",
    "request_ask_events_patient_idx", "request_ask_events_request_idx",
    "communication_history_patient_idx", "communication_history_request_idx",
    "notifications_recipient_idx", "notifications_patient_idx",
    "caregiver_device_tokens_profile_idx", "audit_logs_created_idx", "audit_logs_actor_idx",
}
EXPECTED_FUNCTIONS = {"set_updated_at", "increment_need_usage", "is_admin", "is_assigned_caregiver"}
EXPECTED_FK_COUNT = 27

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


with connect() as conn:
    with conn.cursor() as cur:
        # 1. Tables
        cur.execute("select tablename from pg_tables where schemaname='public' order by 1")
        tables = {r[0] for r in cur.fetchall()}
        check("tables_count", tables == EXPECTED_TABLES, f"{len(tables)}/16 present; missing={sorted(EXPECTED_TABLES - tables)}; extra={sorted(tables - EXPECTED_TABLES)}")

        # 2. RLS enabled
        cur.execute(
            "select c.relname, c.relrowsecurity from pg_class c join pg_namespace n on n.oid=c.relnamespace "
            "where n.nspname='public' and c.relkind='r'"
        )
        rls = {r[0]: r[1] for r in cur.fetchall()}
        disabled = sorted(t for t in EXPECTED_TABLES if not rls.get(t))
        check("rls_enabled_all_tables", not disabled, f"{sum(1 for t in EXPECTED_TABLES if rls.get(t))}/16 enabled" + (f"; disabled={disabled}" if disabled else ""))

        # 3. Policies
        cur.execute("select tablename, policyname, cmd, roles::text, permissive from pg_policies where schemaname='public'")
        policies = {(r[0], r[1]): r for r in cur.fetchall()}
        missing_pol = sorted(EXPECTED_POLICIES - set(policies))
        extra_pol = sorted(set(policies) - EXPECTED_POLICIES)
        bad_pol = [k for k, v in policies.items() if v[2] != "SELECT" or v[3] != "{authenticated}" or v[4] != "PERMISSIVE"]
        check("policies_installed", len(policies) == 13 and not missing_pol and not extra_pol, f"{len(policies)}/13 select policies; missing={missing_pol}; extra={extra_pol}")
        check("policies_select_only_for_authenticated", not bad_pol, f"non-SELECT or wrong role: {bad_pol}")
        cur.execute(
            "select tablename, count(*) from pg_policies where schemaname='public' and cmd in ('INSERT','UPDATE','DELETE','ALL') group by 1"
        )
        write_policies = cur.fetchall()
        check("no_client_write_policies", not write_policies, f"write policies: {write_policies}")

        # 4. Triggers
        cur.execute(
            "select c.relname, t.tgname, p.proname from pg_trigger t join pg_class c on c.oid=t.tgrelid "
            "join pg_namespace n on n.oid=c.relnamespace join pg_proc p on p.oid=t.tgfoid "
            "where n.nspname='public' and not t.tgisinternal"
        )
        triggers = cur.fetchall()
        trig_set = {(t[0], t[1]) for t in triggers}
        check("updated_at_triggers", trig_set == EXPECTED_TRIGGERS and all(t[2] == "set_updated_at" for t in triggers), f"{len(triggers)} triggers: {sorted(trig_set)}")

        # 5. Functions (security definer + search_path)
        cur.execute(
            "select p.proname, p.prosecdef, coalesce(array_to_string(p.proconfig, ';'), '') "
            "from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public'"
        )
        funcs = cur.fetchall()
        fmap = {f[0]: f for f in funcs}
        missing_fn = sorted(EXPECTED_FUNCTIONS - set(fmap))
        secdef_ok = all(fmap.get(n) and fmap[n][1] and "search_path=" in fmap[n][2] for n in ("increment_need_usage", "is_admin", "is_assigned_caregiver"))
        check("functions_installed", not missing_fn, f"functions={sorted(fmap)}; missing={missing_fn}")
        check("functions_security_definer_search_path", secdef_ok, "increment_need_usage/is_admin/is_assigned_caregiver use SECURITY DEFINER with fixed search_path")

        # 6. Foreign keys
        cur.execute(
            "select cl.relname, con.conname, pg_get_constraintdef(con.oid) "
            "from pg_constraint con join pg_class cl on cl.oid=con.conrelid join pg_namespace n on n.oid=cl.relnamespace "
            "where con.contype='f' and n.nspname='public' order by 1,2"
        )
        fks = cur.fetchall()
        fk_tables = {f[0] for f in fks}
        fk_ok = len(fks) == EXPECTED_FK_COUNT and {"profiles", "caregivers", "patients", "patient_caregivers", "patient_requests", "request_replies", "request_ask_events", "notifications", "app_settings"} <= fk_tables
        check("foreign_keys", fk_ok, f"count={len(fks)} (expected {EXPECTED_FK_COUNT})")
        for f in fks:
            print(f"    FK {f[0]}.{f[1]}: {f[2]}")

        # 7. Indexes
        cur.execute("select indexname, tablename from pg_indexes where schemaname='public'")
        indexes = {r[0]: r[1] for r in cur.fetchall()}
        missing_idx = sorted(EXPECTED_INDEXES - set(indexes))
        check("named_indexes", not missing_idx, f"{len(EXPECTED_INDEXES) - len(missing_idx)}/18 custom indexes present; total indexes={len(indexes)}; missing={missing_idx}")
        cur.execute("select count(*) from pg_index i join pg_class c on c.oid=i.indrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='public'")
        print(f"    total indexes in public: {cur.fetchone()[0]}")
        cur.execute(
            "select c.relname, c.relkind from pg_class c join pg_namespace n on n.oid=c.relnamespace "
            "where n.nspname='public' and c.relkind='S' order by 1"
        )
        seqs = [r[0] for r in cur.fetchall()]
        print(f"    sequences in public: {seqs}")

        # 8. Table grants
        cur.execute(
            "select grantee, table_name, string_agg(privilege_type, ',' order by privilege_type) "
            "from information_schema.role_table_grants where table_schema='public' and grantee in ('anon','authenticated','service_role') "
            "group by 1,2 order by 1,2"
        )
        grants = cur.fetchall()
        anon_tables = [g for g in grants if g[0] == "anon"]
        check("anon_no_table_grants", not anon_tables, f"anon grants: {anon_tables}")
        auth_grants = {g[1]: g[2] for g in grants if g[0] == "authenticated"}
        auth_bad = {t: p for t, p in auth_grants.items() if p != "SELECT"}
        auth_missing = sorted(POLICY_TABLES - set(auth_grants))
        auth_extra = sorted(set(auth_grants) - POLICY_TABLES)
        check("authenticated_select_only_13_tables", not auth_bad and not auth_missing and not auth_extra, f"authenticated tables={len(auth_grants)}; bad_privs={auth_bad}; missing={auth_missing}; extra={auth_extra}")
        svc_tables = {g[1] for g in grants if g[0] == "service_role"}
        svc_all = all(
            g[2] == "DELETE,INSERT,REFERENCES,SELECT,TRIGGER,TRUNCATE,UPDATE" for g in grants if g[0] == "service_role"
        )
        check("service_role_all_on_16_tables", svc_tables == EXPECTED_TABLES and svc_all, f"tables={len(svc_tables)} all_privs={svc_all}")

        # 9. Sequence grants
        for role in ("anon", "authenticated", "service_role"):
            row = []
            for seq in seqs:
                cur.execute("select has_sequence_privilege(%s, %s, 'USAGE'), has_sequence_privilege(%s, %s, 'UPDATE')", (role, f"public.{seq}", role, f"public.{seq}"))
                row.append((seq, cur.fetchone()))
            ok = all(not (u or up) for _, (u, up) in row) if role != "service_role" else all(u and up for _, (u, up) in row)
            check(f"sequence_grants_{role}", ok, str(row))

        # 10. Function execute privileges
        def can_exec(role: str, sig: str) -> bool:
            cur.execute("select has_function_privilege(%s, %s, 'execute')", (role, sig))
            return bool(cur.fetchone()[0])

        sigs = {
            "increment_need_usage(uuid,text)": "public.increment_need_usage(uuid,text)",
            "is_admin()": "public.is_admin()",
            "is_assigned_caregiver(uuid)": "public.is_assigned_caregiver(uuid)",
            "set_updated_at()": "public.set_updated_at()",
        }
        exec_map = {name: {role: can_exec(role, sig) for role in ("anon", "authenticated", "service_role")} for name, sig in sigs.items()}
        fn_ok = (
            not any(exec_map[n]["anon"] for n in exec_map)
            and exec_map["increment_need_usage(uuid,text)"]["authenticated"] is False
            and exec_map["increment_need_usage(uuid,text)"]["service_role"] is True
            and exec_map["is_admin()"]["authenticated"] is True
            and exec_map["is_assigned_caregiver(uuid)"]["authenticated"] is True
            and exec_map["set_updated_at()"]["authenticated"] is False
        )
        check("function_execute_privileges", fn_ok, str(exec_map))

        # 11. Seed settings
        cur.execute("select key, value from public.app_settings order by key")
        settings = dict(cur.fetchall())
        check("app_settings_seed", settings.get("default_language") == "en" and settings.get("history_retention_days") == 365, str(settings))

        # 12. Auth users (expect 0 before admin bootstrap)
        cur.execute("select count(*) from auth.users")
        users = cur.fetchone()[0]
        print(f"[INFO] auth.users count: {users}")

failed = [r for r in results if not r[1]]
print(f"\nSUMMARY: {len(results) - len(failed)}/{len(results)} checks passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
