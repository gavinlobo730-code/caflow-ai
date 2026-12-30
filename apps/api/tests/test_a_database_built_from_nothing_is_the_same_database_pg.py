"""A database built from the migrations alone is production's database, part by part (POST-B-307).

WHAT THIS HOLDS
    Production was made by hand before there was a runner, so until 29-12-2026 a database built from the files was a different one: six tables and 42 columns
    short, and with an audit trigger production did not have. Every test that asks such a database a question was asking the wrong one, and a copy to rehearse
    a restore on could not be made.

    `tests/fixtures/production_shape.json` is production's answer to one read-only query (`scripts/db/shape_snapshot.py`): for each table its columns,
    constraints, indexes, triggers, row rules and rights, for each function its body, how it runs and who may run it, what a new object starts with, and the
    rules on stored files. The database the migrations build gives the same answer to the same query. A difference is allowed only

      * on a table or function a LATER migration names (`applied_through` in the fixture says how far production had got);
      * where migration 999 itself gives production something (`shape.GIVEN_BY_999`), until the fixture is taken again after it has run there;
      * for what Supabase makes for itself (`shape.SUPABASES_OWN`).

WHAT IT CANNOT SEE
    A change made to production by hand after the fixture was taken: `tests/fixtures/README.md` says when to take it again, and that is when it is seen. And on
    a table a later migration names, any difference at all, until then.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API / "scripts" / "db"))
import apply_migrations as am  # noqa: E402
import shape_snapshot as shape  # noqa: E402

PRODUCTION = json.loads(shape.FIXTURE.read_text(encoding="utf-8"))
_ADMIN = os.environ.get("HARNESS_PG")
pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql")


# ── the comparison itself, with no database ─────────────────────────────────────────────────────────────────────────────

def test_the_fixture_is_a_whole_answer():
    assert len(PRODUCTION["tables"]) > 380 and len(PRODUCTION["functions"]) > 200 and PRODUCTION["applied_through"] >= 973
    assert all(len(line.split("|")) == len(shape.TABLE_PARTS) for line in PRODUCTION["tables"].values())
    assert all(len(line.split("|")) == len(shape.FUNCTION_PARTS) for line in PRODUCTION["functions"].values())


def test_the_list_of_what_999_gives_is_emptied_once_the_fixture_is_taken_after_it():
    assert PRODUCTION["applied_through"] < 999 or not shape.GIVEN_BY_999, "production has run 999: empty GIVEN_BY_999 and take without_truncate out"


def test_the_query_only_reads():
    words = set(re.findall(r"[A-Za-z_]+", re.sub(r"'[^']*'", "", shape.SHAPE_SQL).upper()))
    assert not words & {"INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP", "GRANT", "REVOKE", "TRUNCATE", "CALL", "DO", "COPY", "LOCK"}


def test_every_part_of_a_line_is_compared_and_named():
    one = {"tables": {"a": "1|1|1|1|1|1|1|on", "b": "1|1|1|1|1|1|1|on"}, "functions": {"f()": "1|1|1|u"}, **{kind: {} for kind in shape.WHOLE},
           "buckets": {"logos": "public"}}
    for i, part in enumerate(shape.TABLE_PARTS):
        other = copy.deepcopy(one)
        other["tables"]["a"] = "|".join("2" if j == i else p for j, p in enumerate(one["tables"]["a"].split("|")))
        assert shape.differences(one, other) == [("tables", "a", part)]
    other = copy.deepcopy(one)
    del other["tables"]["b"], other["functions"]["f()"]
    other["buckets"]["logos"], other["types"] = "private", {"mood": "ok"}
    assert shape.differences(one, other) == [("tables", "b", "only in one of them"), ("functions", "f()", "only in one of them"), ("types", "mood", "all of it"),
                                             ("buckets", "logos", "all of it")]


def test_a_later_migration_explains_the_table_it_names_and_no_other(tmp_path):
    (tmp_path / "1200_a.sql").write_text("-- vendors is only mentioned here\nALTER TABLE public.receipts ADD COLUMN x int;\n")
    (tmp_path / "1199_b.sql").write_text("ALTER TABLE public.clients ADD COLUMN y int;\n")
    later = shape.named_later(1199, tmp_path)
    assert "receipts" in later and not later & {"vendors", "clients"}


# ── the two databases ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def built(pg_template) -> dict:
    return shape.shape_of(f"{_ADMIN.strip()} dbname={pg_template.name}")


@pg
def test_a_database_built_from_nothing_is_productions(built):
    left = shape.unexplained(PRODUCTION, built, shape.named_later(PRODUCTION["applied_through"]))
    assert not left, ("a database built from the migrations is not production's, and no later migration explains it. Either production was changed by hand "
                      "(write the migration that makes it so everywhere) or a migration did not do there what its file says:\n  "
                      + "\n  ".join(" · ".join(d) for d in left))


@pg
def test_what_999_gives_is_really_missing_from_production(built):
    differ = set(shape.differences(shape.without_truncate(PRODUCTION), built))
    assert not shape.GIVEN_BY_999 - differ, f"on the list and no different: take it off {sorted(shape.GIVEN_BY_999 - differ)}"


def _database(name: str, *, template: str | None = None) -> str:
    admin = _ADMIN.strip()
    like = f' TEMPLATE "{template}"' if template else ""
    r = subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", f'CREATE DATABASE "{name}"{like};'], capture_output=True, text=True)
    if r.returncode:
        pytest.skip(f"could not make a database: {r.stderr.strip()[:200]}")
    return f"{admin} dbname={name}"


def _drop(name: str) -> None:
    subprocess.run(["psql", f"{_ADMIN.strip()} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'], capture_output=True, text=True)


def _do(dsn: str, sql: str) -> None:
    r = subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", "-"], input=sql, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


#: A change by hand of each kind, and what the comparison calls it.
BY_HAND = {
    "ALTER TABLE receipts ADD COLUMN by_hand int;": ("tables", "receipts", "columns"),
    "ALTER TABLE leads ADD CONSTRAINT by_hand CHECK (true);": ("tables", "leads", "constraints"),
    "DROP INDEX idx_tasks_firm_created;": ("tables", "tasks", "indexes"),
    "ALTER TABLE filings DISABLE TRIGGER trg_audit_capture;": ("tables", "filings", "triggers"),
    "CREATE POLICY by_hand ON renewals FOR SELECT USING (true);": ("tables", "renewals", "row rules"),
    "GRANT SELECT (email) ON users TO anon;": ("tables", "users", "column rights"),
    "GRANT TRUNCATE ON clients TO authenticated;": ("tables", "clients", "rights"),
    "ALTER TABLE vendors DISABLE ROW LEVEL SECURITY;": ("tables", "vendors", "row security"),
    "CREATE OR REPLACE FUNCTION role_rank(role_name text) RETURNS integer LANGUAGE sql IMMUTABLE SET search_path = public, pg_catalog AS $$ SELECT 1 $$;":
        ("functions", "role_rank(text)", "body"),
    "ALTER FUNCTION is_fy_locked(uuid, date) SECURITY INVOKER;": ("functions", "is_fy_locked(uuid,date)", "how it runs"),
    "GRANT EXECUTE ON FUNCTION get_my_firm_id() TO PUBLIC;": ("functions", "get_my_firm_id()", "who may run it"),
    "CREATE TYPE mood AS ENUM ('ok');": ("types", "mood", "all of it"),
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO anon;": ("a new object starts with", "tables", "all of it"),
    "UPDATE storage.buckets SET public = true WHERE id = 'data-exports';": ("buckets", "data-exports", "all of it"),
    "CREATE POLICY by_hand ON storage.objects FOR SELECT USING (true);": ("rules on stored files", "objects by_hand", "all of it"),
    "CREATE PUBLICATION by_hand FOR TABLE public.leads;": ("tables broadcast as they change", "public.leads", "all of it"),
}


@pg
def test_a_change_made_by_hand_is_seen_whatever_it_is(pg_template, built, capsys):
    """The negative control: sixteen changes nobody wrote a migration for, each found and named, and the command a person runs says so and fails."""
    name = f"byhand_{uuid.uuid4().hex[:12]}"
    dsn = _database(name, template=pg_template.name)
    try:
        _do(dsn, "\n".join(BY_HAND))
        assert set(shape.differences(built, shape.shape_of(dsn))) == set(BY_HAND.values())
        assert shape.main(["--dsn", dsn, "--against-production"]) == 1 and "types · mood · all of it" in capsys.readouterr().out
    finally:
        _drop(name)


@pg
def test_a_project_that_gives_the_api_roles_everything_ends_with_the_same_database(built):
    """An older Supabase project starts so: every new table and function is granted to the three API roles. The same files give the same database there."""
    name = f"oldproject_{uuid.uuid4().hex[:12]}"
    dsn = _database(name)
    try:
        _do(dsn, (am.COMPAT_BOOTSTRAP.read_text(encoding="utf-8") + """
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon, authenticated, service_role;"""))
        run = subprocess.run([sys.executable, str(Path(am.__file__)), "--dsn", dsn, "--only-schema", "--json"], capture_output=True, text=True, cwd=str(API))
        assert run.returncode == 0, run.stdout[-1500:] + run.stderr[-1500:]
        assert shape.differences(built, shape.shape_of(dsn)) == []
        assert shape.main(["--dsn", dsn, "--against-production"]) == 0
    finally:
        _drop(name)
