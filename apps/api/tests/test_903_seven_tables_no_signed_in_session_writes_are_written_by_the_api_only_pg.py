"""Migration 903 — seven tables no signed-in session writes are written by the API only (ledger POST-A-008).

WHAT WAS WRONG
    `auto_journal_suggestions`, `client_health_overrides`, `engagement_letters`, `entity_client_links`, `health_dimension_scores` and
    `retainer_clients` are read and written by nothing (no line of the API or of the web app names them, and each holds no row in
    production), and `user_notification_preferences` is read and written by the API's own client only. All seven were granted to the signed-in
    role with INSERT, UPDATE, DELETE and TRUNCATE, and `anon` TRUNCATE (read from production on 25-12-2026), so a hand-made request from a
    signed-in session was the grant's only possible user.

WHAT THIS HOLDS (real Postgres), for each of the seven tables
    * THE PRIVILEGES: a signed-in role effectively holds no INSERT, UPDATE, DELETE or TRUNCATE (table level, column level, or through PUBLIC),
      still SELECTs, and the service role keeps its writes.
    * AN ASSIGNED MANAGER is refused an INSERT, an UPDATE and a DELETE BY THE PRIVILEGE, and still reads the table; the statements match no row,
      so the refusal can only be the privilege. THE SERVICE ROLE runs the same three statements.
    * THE WORST CASE: a database that granted everything to PUBLIC, anon and authenticated (a write through a column grant included) and then
      applied the migration holds none of it after; a grant the owner cannot take back fails the migration in its own words.
    * IT IS IDEMPOTENT, and its own rollback gives INSERT, UPDATE and DELETE back, so the refusals stop (the negative control).
    * NOTHING IN THE API OR THE WEB APP NAMES THE SIX (no database): the premise the migration rests on is read off the source, so the day a
      writer is added for one of them this fails and says the writer must use the privileged client.

The closing check and the tests are migration 595's, copied because each migration names different tables and each must be held on its own.
Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._signed_in_writes_handed_back import hand_back_reads

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

_STEM = "903_seven_tables_no_signed_in_session_writes_are_written_by_the_api_only"
MIGRATION = MIGRATIONS / f"{_STEM}.sql"
ROLLBACK = MIGRATIONS / f"{_STEM}_rollback.sql"

TABLES = ("auto_journal_suggestions", "client_health_overrides", "engagement_letters", "entity_client_links", "health_dimension_scores",
          "retainer_clients", "user_notification_preferences")
WRITES = ("INSERT", "UPDATE", "DELETE")

FIRM = "90300000-0000-0000-0000-000000000001"
CLIENT = "90300000-0000-0000-0000-0000000000a1"
MANAGER_AUTH = "90300000-1111-0000-0000-000000000001"
MANAGER_USER = "90300000-0000-0000-0000-00000000000b"

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the closed-record-table privilege proof requires HARNESS_PG + psql",
)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"],
                          input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(role: str, sql: str, dsn: str) -> subprocess.CompletedProcess:
    if role == "authenticated":
        claims = json.dumps({"sub": MANAGER_AUTH, "role": "authenticated"})
        return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")
    return _psql(dsn, f"SET ROLE {role}; {sql}")


def _first_column(dsn: str, table: str) -> str:
    return _ok(dsn, f"SELECT attname FROM pg_attribute WHERE attrelid = 'public.{table}'::regclass AND attnum > 0 "
                    "AND NOT attisdropped ORDER BY attnum LIMIT 1;")


def _statement(dsn: str, table: str, verb: str) -> str:
    """A statement of the given verb that names the table and matches NO row, so a refusal can only be the privilege: the privilege check of a
    statement happens before it looks at a row, and a statement that matches none cannot meet a constraint, a trigger or a row policy."""
    col = _first_column(dsn, table)
    return {
        "INSERT": f"INSERT INTO public.{table} ({col}) SELECT {col} FROM public.{table} WHERE false;",
        "UPDATE": f"UPDATE public.{table} SET {col} = {col} WHERE false;",
        "DELETE": f"DELETE FROM public.{table} WHERE false;",
    }[verb]


def _effective_writes(dsn: str, table: str) -> set[str]:
    """`ROLE:VERB` for every write a signed-in role EFFECTIVELY holds on the table: at table level, at column level, or through PUBLIC
    (has_table_privilege and has_any_column_privilege see all three; role_table_grants sees only the first)."""
    rows = _ok(dsn, f"""
        SELECT r.name || ':' || v.verb
          FROM (VALUES ('authenticated'), ('anon')) AS r(name)
          CROSS JOIN (VALUES ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE')) AS v(verb)
         WHERE has_table_privilege(r.name, 'public.{table}', v.verb)
            OR (v.verb IN ('INSERT', 'UPDATE') AND has_any_column_privilege(r.name, 'public.{table}', v.verb));""")
    return set(rows.splitlines())


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m903_{uuid.uuid4().hex[:10]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{MANAGER_AUTH}', 'manager@m903.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'M903 Firm', 'm903@test.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{MANAGER_USER}', '{FIRM}', '{MANAGER_AUTH}', 'manager@m903.test', 'M', 'Manager', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client A', 'Private Limited');
            INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES ('{FIRM}', '{MANAGER_USER}', '{CLIENT}');
        """)
        assert seed.returncode == 0, seed.stderr
        # Migration 958 took the read of these away later, and what this file measures is the write.
        assert hand_back_reads(dsn, ("client_health_overrides", "health_dimension_scores", "retainer_clients")) == ["client_health_overrides", "health_dimension_scores", "retainer_clients"]
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


# ── no database: the file names the seven tables ──────────────────────────────────────────────────────────────────
def test_the_migration_names_the_seven_tables_and_the_rollback_gives_back_what_production_held():
    sql = MIGRATION.read_text(encoding="utf-8")
    named = re.search(r"ARRAY\[([^\]]+)\] LOOP", sql)
    assert named and tuple(re.findall(r"'([a-z_0-9]+)'", named.group(1))) == TABLES, "the migration does not name exactly the seven tables"
    for table in TABLES:
        assert f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.{table} FROM PUBLIC, authenticated, anon;" in sql, table
    back = ROLLBACK.read_text(encoding="utf-8")
    assert "GRANT INSERT, UPDATE, DELETE ON public.%I TO authenticated" in back
    assert tuple(re.findall(r"'([a-z_0-9]+)'", re.search(r"ARRAY\[([^\]]+)\] LOOP", back).group(1))) == TABLES
    assert "TRUNCATE" not in back.split("DO $$")[1], "TRUNCATE is a platform default PostgREST does not expose and is not given back"


def test_the_comparison_with_productions_grants_reads_the_seven_as_in_flight():
    """Until production's snapshot is refreshed past this migration, production grants a signed-in member a write the migrations no longer
    do. `tests/test_the_grants_match_production_pg.py` excuses a table a later migration revokes on, and finds it by reading the statement:
    a REVOKE assembled by format() in a loop (migration 595's shape) names no table it can read, which is why these are written out."""
    from tests.test_the_grants_match_production_pg import in_flight
    assert set(TABLES) <= in_flight(902), sorted(set(TABLES) - in_flight(902))


UNUSED = ("auto_journal_suggestions", "client_health_overrides", "engagement_letters", "entity_client_links", "health_dimension_scores",
          "retainer_clients")


def test_nothing_in_the_api_or_the_web_app_reads_or_writes_the_six_and_the_seventh_is_the_servers():
    """The premise, read off the source: no `.table("<name>")` or `.from("<name>")` names one of the six on a caller's own client (a download of
    everything the firm holds, and the search for a person in it, name two of them and start at the server's), and every use of
    `user_notification_preferences` starts at the service client."""
    api_files = [p for d in ("routers", "services", "domain", "core", "middleware", "jobs", "repositories", "models")
                 if (API_ROOT / d).is_dir() for p in (API_ROOT / d).rglob("*.py")] + [API_ROOT / "main.py"]
    web = API_ROOT.parent / "web"
    web_files = [p for d in ("app", "components", "lib") if (web / d).is_dir() for p in (web / d).rglob("*.ts*")]
    assert len(api_files) > 400 and len(web_files) > 500, (len(api_files), len(web_files))
    used = []
    for path in api_files + web_files:
        text = path.read_text(encoding="utf-8")
        for name in UNUSED:
            if re.search(rf"""(?<!privileged_for\(db\))(?:\.table|\.from_?)\(\s*["']{name}["']""", text):
                used.append(f"{path.name}: {name}")
    assert used == [], f"a table this migration closed as unused is used: {used}; its writer must be the privileged client"
    mail = (API_ROOT / "services" / "practice_mail_service.py").read_text(encoding="utf-8")
    assert "_db = db_provider.service_db" in mail
    uses = re.findall(r"""(\S+)\.table\("user_notification_preferences"\)""", mail)
    assert uses and all(u.endswith("_db()") for u in uses), uses
    others = [p.name for p in api_files if p.name != "practice_mail_service.py"
              and re.search(r"""\.table\(\s*["']user_notification_preferences["']""", p.read_text(encoding="utf-8"))]
    assert others == [], f"user_notification_preferences is used outside the mail service: {others}"


def test_the_tables_are_on_the_closed_list_the_writer_rule_holds_every_writer_to():
    listed = {ln.strip() for ln in (API_ROOT / "tests" / "fixtures" / "tables_the_signed_in_role_cannot_write.txt")
              .read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}
    assert set(TABLES) <= listed, f"not on the closed list: {sorted(set(TABLES) - listed)}"


# ── the privileges ────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("table", TABLES)
def test_a_signed_in_role_holds_no_write_on_the_table_and_still_reads_it(db, table):
    assert _effective_writes(db, table) == set()
    assert _ok(db, f"SELECT has_table_privilege('authenticated', 'public.{table}', 'SELECT');") == "t"


@pytest.mark.parametrize("table", TABLES)
def test_the_service_role_keeps_its_writes(db, table):
    for verb in WRITES:
        assert _ok(db, f"SELECT has_table_privilege('service_role', 'public.{table}', '{verb}');") == "t", (table, verb)


@pytest.mark.parametrize("verb", WRITES)
@pytest.mark.parametrize("table", TABLES)
def test_an_assigned_manager_is_refused_by_the_privilege(db, table, verb):
    r = _as("authenticated", _statement(db, table, verb), db)
    assert r.returncode != 0 and f"permission denied for table {table}" in r.stderr, (
        f"{table} {verb}: a signed-in Manager was not refused by the privilege: {r.stderr or 'it succeeded'}")


@pytest.mark.parametrize("table", TABLES)
def test_an_assigned_manager_still_reads_the_table(db, table):
    r = _as("authenticated", f"SELECT count(*) FROM public.{table};", db)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("verb", WRITES)
@pytest.mark.parametrize("table", TABLES)
def test_the_service_role_runs_the_same_statement(db, table, verb):
    r = _as("service_role", _statement(db, table, verb), db)
    assert r.returncode == 0, f"{table} {verb}: the API's privileged client was refused: {r.stderr}"


# ── the worst case, the closing check, idempotence, the rollback ──────────────────────────────────────────────────
def test_what_the_platform_grants_and_what_reaches_a_role_another_way_is_removed(db):
    """The throwaway database holds none of the platform's default privileges, so the TRUNCATE half, the `anon` half, a write through PUBLIC and
    one through a column grant are each given first, then the migration is applied."""
    for table in TABLES:
        _ok(db, f"""
            GRANT INSERT, UPDATE, DELETE, TRUNCATE ON public.{table} TO authenticated, anon;
            GRANT INSERT ON public.{table} TO PUBLIC;
            GRANT UPDATE ({_first_column(db, table)}) ON public.{table} TO authenticated;
        """)
        assert _effective_writes(db, table) >= {"authenticated:INSERT", "authenticated:UPDATE", "authenticated:DELETE",
                                                "authenticated:TRUNCATE", "anon:INSERT", "anon:TRUNCATE"}, table
    r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
    assert r.returncode == 0, r.stderr
    for table in TABLES:
        assert _effective_writes(db, table) == set(), table


@pytest.mark.parametrize("table", TABLES)
def test_the_closing_check_fails_the_migration_when_a_write_cannot_be_revoked(db, table):
    """A privilege the migration's own REVOKE cannot remove must fail the migration and not let it finish green with the table still writable.
    The REVOKE removes what the OWNER granted; a grant made by a role holding GRANT OPTION is not the owner's."""
    grantor = f"m903_g_{uuid.uuid4().hex[:8]}"
    _ok(db, f"""
        CREATE ROLE {grantor} NOLOGIN;
        GRANT INSERT ON public.{table} TO {grantor} WITH GRANT OPTION;
        SET ROLE {grantor};
        GRANT INSERT ON public.{table} TO authenticated;
        RESET ROLE;
    """)
    try:
        r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert r.returncode != 0 and f"migration 903: authenticated still holds INSERT on {table}" in r.stderr, (r.stdout, r.stderr)
    finally:
        _psql(db, f"DROP OWNED BY {grantor}; DROP ROLE IF EXISTS {grantor};")


def test_903_is_idempotent(db):
    for _ in range(2):
        r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert r.returncode == 0, r.stderr
    for table in TABLES:
        assert _effective_writes(db, table) == set(), table


def test_its_own_rollback_gives_the_verbs_back_and_the_refusals_stop(db):
    """The negative control: without the revoke the very statements refused above go through."""
    r = _psql(db, ROLLBACK.read_text(encoding="utf-8"))
    assert r.returncode == 0, r.stderr
    for table in TABLES:
        assert _effective_writes(db, table) == {"authenticated:INSERT", "authenticated:UPDATE", "authenticated:DELETE"}, table
        for verb in WRITES:
            again = _as("authenticated", _statement(db, table, verb), db)
            assert again.returncode == 0, (table, verb, again.stderr)
