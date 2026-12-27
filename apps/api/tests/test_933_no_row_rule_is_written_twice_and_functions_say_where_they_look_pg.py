"""Migration 933 and the three rules it leaves behind (POST-A-912, POST-A-941).

    * no table has two permissive policies that say the same thing: Postgres works out both for every query, and a person who tightens one and not the
      other has tightened nothing;
    * every function in `public` says which schema it looks in;
    * a trigger function is not callable by anybody signed in or by the public key.
And that the migration drops a second copy only where the one that stays really says the same, runs twice, and is undone by its rollback. Runs only when
HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "933_second_copies_of_a_row_rule_are_dropped_and_a_retired_xbrl_table_goes"
MIGRATION, ROLLBACK = API_ROOT / "migrations" / f"{_STEM}.sql", API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

#: A permissive policy that says nothing another on the same table does not already say, to at least the same people for at least the same commands.
TWICE = """
WITH p AS (
    SELECT c.relname AS t, k.polname AS n, k.polcmd AS cmd, k.polroles AS roles, COALESCE(pg_get_expr(k.polqual, k.polrelid), '') AS q,
           COALESCE(pg_get_expr(COALESCE(k.polwithcheck, k.polqual), k.polrelid), '') AS w
      FROM pg_policy k JOIN pg_class c ON c.oid = k.polrelid WHERE c.relnamespace = 'public'::regnamespace AND k.polpermissive)
SELECT DISTINCT b.t || '.' || b.n FROM p a JOIN p b ON a.t = b.t AND a.n <> b.n
 WHERE (a.cmd = '*' OR a.cmd = b.cmd) AND (0 = ANY (a.roles) OR a.roles @> b.roles)
   AND (b.cmd = 'a' OR a.q = b.q) AND (b.cmd IN ('r', 'd') OR a.w = b.w) ORDER BY 1"""

#: Written twice only on a database built from the migrations: production, read on 27-12-2026, holds one of each. It may only shrink.
ONLY_IN_A_BUILD = {"client_timeline_events.firm_client_isolation", "client_timeline_events.firm_isolation", "fixed_assets.firm_staff_manage_assets",
                   "form_26as_uploads.firm_isolation_26as_uploads", "team_members.firm_isolation", "workflows.firm_isolation"}

_OURS = "p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')"


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


def _lines(dsn: str, sql: str) -> list[str]:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if line]


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e933_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 933 did not apply, so everything below would pass vacuously"
        yield f"{admin} dbname={name}"
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_no_table_says_the_same_permissive_rule_twice(dsn):
    found = set(_lines(dsn, TWICE))
    assert not found - ONLY_IN_A_BUILD, f"a second policy that says what another already says: drop one of them {sorted(found - ONLY_IN_A_BUILD)}"
    assert not ONLY_IN_A_BUILD - found, f"no longer written twice, take off the list: {sorted(ONLY_IN_A_BUILD - found)}"


def test_the_finder_sees_a_copy_and_not_a_narrower_or_a_wider_rule(dsn):
    before = set(_lines(dsn, TWICE))
    rule = "(firm_id = (SELECT public.get_my_firm_id()))"
    assert _psql(dsn, "-c", f"CREATE POLICY planted_copy ON public.vendors FOR SELECT TO authenticated USING {rule}; "
                            f"CREATE POLICY planted_narrower ON public.vendors FOR SELECT TO authenticated USING ({rule} AND is_active)").returncode == 0
    assert set(_lines(dsn, TWICE)) - before == {"vendors.planted_copy"}


def test_every_function_says_which_schema_it_looks_in(dsn):
    assert int(_lines(dsn, f"SELECT count(*) FROM pg_proc p WHERE {_OURS}")[0]) > 150
    loose = _lines(dsn, f"SELECT p.oid::regprocedure FROM pg_proc p WHERE {_OURS} "
                        "AND NOT EXISTS (SELECT 1 FROM unnest(COALESCE(p.proconfig, '{}')) c WHERE c LIKE 'search_path=%')")
    assert not loose, f"add `SET search_path = public, pg_temp` to: {loose}"


def test_no_trigger_function_is_callable_by_a_signed_in_session(dsn):
    held = _lines(dsn, f"SELECT p.oid::regprocedure FROM pg_proc p WHERE {_OURS} AND p.prorettype = 'trigger'::regtype "
                       "AND (has_function_privilege('anon', p.oid, 'EXECUTE') OR has_function_privilege('authenticated', p.oid, 'EXECUTE'))")
    assert not held, f"a trigger needs no EXECUTE to fire: REVOKE EXECUTE ON FUNCTION … FROM PUBLIC, anon, authenticated for {held}"


def test_a_trigger_still_fires_for_a_role_that_may_not_execute_its_function(dsn):
    """The premise of the revoke, on Postgres itself: EXECUTE is asked when the trigger is made and not when it fires."""
    made = _psql(dsn, "-c", "CREATE TABLE public.t933 (id int, seen text); GRANT INSERT ON public.t933 TO authenticated; "
                            "CREATE FUNCTION public.f933() RETURNS trigger LANGUAGE plpgsql SET search_path = public AS "
                            "$$ BEGIN NEW.seen := 'yes'; RETURN NEW; END $$; REVOKE EXECUTE ON FUNCTION public.f933() FROM PUBLIC, authenticated; "
                            "CREATE TRIGGER t BEFORE INSERT ON public.t933 FOR EACH ROW EXECUTE FUNCTION public.f933(); "
                            "SET ROLE authenticated; INSERT INTO public.t933 (id) VALUES (1)")
    assert made.returncode == 0, made.stderr
    assert _lines(dsn, "SELECT seen FROM public.t933") == ["yes"]


def test_a_copy_that_does_not_say_the_same_stops_the_migration_and_nothing_is_dropped(dsn):
    assert _psql(dsn, "-f", str(ROLLBACK)).returncode == 0
    assert _psql(dsn, "-c", "ALTER POLICY firm_isolation_einvoice ON public.einvoice_records USING (true)").returncode == 0
    stopped = _psql(dsn, "-f", str(MIGRATION))
    assert stopped.returncode != 0 and "does not say what firm_isolation_einvoice says" in stopped.stderr
    assert "account_group_mappings.agm_firm" in _lines(dsn, TWICE), "the drop before it was rolled back with it"


def test_it_runs_twice_and_its_rollback_puts_the_copies_back(dsn):
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0
    assert _psql(dsn, "-f", str(ROLLBACK)).returncode == 0
    back = set(_lines(dsn, TWICE)) - ONLY_IN_A_BUILD
    assert {"einvoice_records.firm_isolation_einvoice", "client_documents.firm_staff_insert_documents", "year_end_exports.yex_firm"} <= back
    assert _lines(dsn, "SELECT count(*) FROM public.xbrl_tag_mappings") == ["0"]
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0
    assert _lines(dsn, "SELECT to_regclass('public.xbrl_tag_mappings') IS NULL") == ["t"]
    assert set(_lines(dsn, TWICE)) == ONLY_IN_A_BUILD
