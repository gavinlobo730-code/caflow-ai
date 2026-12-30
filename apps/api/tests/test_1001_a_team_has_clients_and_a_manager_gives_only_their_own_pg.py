"""Migration 1001: `public.who_has_a_client` is the one answer to who has which client today, by an assignment or through a team (POST-B-043).

THE RULES UNDER TEST
    * one row for each member and client. A member's own live assignment decides over their teams'; between teams the wider access stands, for as long as the
      team that gives it has the client; what has ended, the firm's own practice and a row of another firm are not in it;
    * the five functions the row rules and the team figures are written on ask the view and not a table, each being its last definition (1000) with the table
      replaced and nothing else; no other function, and no row rule, reads the tables;
    * a member of a team reads the team's client as they read their own: the rows, and a client their team may only look at is read-only for them;
    * the three tables are the server's: a signed-in session reads and writes none, and the database refuses a team, a member or a client of another firm;
    * the migration runs twice, and its rollback takes back what it added and leaves what each person was given themselves.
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

from core.migration_files import in_order, number_of

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1001_a_team_has_clients_and_a_manager_gives_only_their_own"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"
READERS = ("can_access_client", "my_assigned_client_ids", "my_read_only_client_ids", "team_performance", "team_late_filings")
TABLES = ("staff_teams", "staff_team_members", "staff_team_clients")
VIEW = "public.who_has_a_client"

_ADMIN = os.environ.get("HARNESS_PG")
pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10010000-0000-0000-0000-000000000001", "10010000-0000-0000-0000-000000000002"
A, B, C, PRACTICE, THEIRS = (f"10010000-1111-0000-0000-00000000000{n}" for n in range(1, 6))
JUNIOR, LEAD, PARTNER, STRANGER = (f"10010000-2222-0000-0000-00000000000{n}" for n in range(1, 5))
AUTH = {u: u.replace("-2222-", "-3333-") for u in (JUNIOR, LEAD, PARTNER, STRANGER)}
AUDIT, TAX = "10010000-4444-0000-0000-000000000001", "10010000-4444-0000-0000-000000000002"
TODAY = "(now() AT TIME ZONE 'Asia/Kolkata')::date"


def _definition(name: str, before: int) -> str:
    """The last definition of a function in the migrations numbered below `before`, as `CREATE OR REPLACE ... $tag$;`."""
    found = ""
    for path in in_order(MIGRATIONS):
        text = path.read_text(encoding="utf-8")
        start = text.find(f"CREATE OR REPLACE FUNCTION public.{name}(")
        if number_of(path) < before and start >= 0:
            tag = re.search(r"AS (\$\w*\$)", text[start:]).group(1)
            opens = text.index(tag, start) + len(tag)
            found = text[start:text.index(tag + ";", opens) + len(tag) + 1]
    assert found, name
    return found


def _as_asked_of_the_view(body: str) -> str:
    """1000's definition with the table replaced by the view, which has asked the client's firm, the practice and the last day already."""
    body = re.sub(r"public\.user_client_assignments a\n +JOIN public\.clients c ON c\.id = a\.client_id AND c\.firm_id = a\.firm_id(?: AND NOT c\.is_internal)?\n", f"{VIEW} a\n", body)
    body = body.replace("public.user_client_assignments a", f"{VIEW} a")
    return re.sub(r"\n +AND public\.assignment_is_live\(a\.ends_on\)", "", body).replace(" AND public.assignment_is_live(a.ends_on)", "")


def test_each_function_is_its_last_definition_asked_of_the_view():
    down = ROLLBACK.read_text(encoding="utf-8")
    for name in READERS:
        was, now = _definition(name, 1001), _definition(name, 1002)
        assert now == _as_asked_of_the_view(was) and now != was and "user_client_assignments" not in now, name
        assert was in down, f"the rollback does not put {name} back as it was"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _claims(user: str) -> str:
    return f"SET request.jwt.claims = '{json.dumps({'sub': AUTH[user], 'role': 'authenticated'})}'; SET ROLE authenticated; "


def _as(dsn: str, user: str, sql: str) -> str:
    return _val(dsn, _claims(user) + sql)


@pytest.fixture(scope="module")
def made(pg_template):
    admin, name = _ADMIN.strip(), f"e1001_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        _val(d, f"""
            INSERT INTO auth.users (id, email) SELECT id::uuid, mail FROM (VALUES ('{AUTH[JUNIOR]}', 'j@m1001.test'), ('{AUTH[LEAD]}', 'l@m1001.test'),
                   ('{AUTH[PARTNER]}', 'p@m1001.test'), ('{AUTH[STRANGER]}', 's@m1001.test')) v(id, mail);
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1001.in'), ('{OTHER}', 'G', 'g@m1001.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{JUNIOR}', '{FIRM}', '{AUTH[JUNIOR]}', 'j@m1001.test', 'Junior', 'Executive', true), ('{LEAD}', '{FIRM}', '{AUTH[LEAD]}', 'l@m1001.test', 'Lead', 'Manager', true),
                        ('{PARTNER}', '{FIRM}', '{AUTH[PARTNER]}', 'p@m1001.test', 'P', 'Partner', true), ('{STRANGER}', '{OTHER}', '{AUTH[STRANGER]}', 's@m1001.test', 'S', 'Manager', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, is_internal) VALUES ('{A}', '{FIRM}', 'A', 'Private Limited', false), ('{B}', '{FIRM}', 'B', 'Private Limited', false),
                   ('{C}', '{FIRM}', 'C', 'Private Limited', false), ('{PRACTICE}', '{FIRM}', 'Practice', 'Partnership', true), ('{THEIRS}', '{OTHER}', 'Theirs', 'Private Limited', false);
            INSERT INTO staff_teams (id, firm_id, name, led_by) VALUES ('{AUDIT}', '{FIRM}', 'Audit', '{LEAD}'), ('{TAX}', '{FIRM}', 'Tax', NULL);
            INSERT INTO staff_team_members (firm_id, team_id, user_id) VALUES ('{FIRM}', '{AUDIT}', '{JUNIOR}'), ('{FIRM}', '{AUDIT}', '{LEAD}'), ('{FIRM}', '{TAX}', '{JUNIOR}');
            INSERT INTO compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start, period_end, due_date, status, filed_date)
                 SELECT firm_id, id, 'GST', 'GSTR3B', 'Nov 2026', '2026-11-01', '2026-11-30', '2026-12-20', 'Filed', '2026-12-24' FROM clients;""")
        yield d
    finally:
        subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'], capture_output=True, text=True)


@pytest.fixture()
def dsn(made):
    _val(made, "DELETE FROM staff_team_clients; DELETE FROM user_client_assignments;")
    return made


def _own(dsn, user, client, access="full", days=None, firm=FIRM):
    _val(dsn, f"INSERT INTO user_client_assignments (firm_id, user_id, client_id, access, ends_on) VALUES ('{firm}', '{user}', '{client}', '{access}', "
              f"{'NULL' if days is None else f'{TODAY} + ({days})'});")


def _team(dsn, team, client, access="full", days=None):
    _val(dsn, f"INSERT INTO staff_team_clients (firm_id, team_id, client_id, access, ends_on) VALUES ('{FIRM}', '{team}', '{client}', '{access}', "
              f"{'NULL' if days is None else f'{TODAY} + ({days})'});")


def _has(dsn, user):
    """{client letter: (access, days left or None, through a team)} for a member, from the view."""
    names = {A: "A", B: "B", C: "C", PRACTICE: "practice", THEIRS: "theirs"}
    rows = _val(dsn, f"SELECT client_id || '|' || access || '|' || coalesce((ends_on - {TODAY})::text, '') || '|' || by_team FROM who_has_a_client WHERE user_id = '{user}' ORDER BY 1;")
    out = {}
    for line in filter(None, rows.splitlines()):
        client, access, days, by_team = line.split("|")
        assert names[client] not in out, "a member has a client once"
        out[names[client]] = (access, int(days) if days else None, by_team == "true")
    return out


@pg
def test_a_client_comes_by_an_assignment_or_through_a_team_and_the_persons_own_decides(dsn):
    _own(dsn, JUNIOR, A, "read_only", 5)
    _team(dsn, AUDIT, A)
    _team(dsn, AUDIT, B, "read_only", 0)
    assert _has(dsn, JUNIOR) == {"A": ("read_only", 5, False), "B": ("read_only", 0, True)}, "a Partner made one person view-only, whatever the team has"
    assert _has(dsn, LEAD) == {"A": ("full", None, True), "B": ("read_only", 0, True)} and _has(dsn, PARTNER) == _has(dsn, STRANGER) == {}
    # The day after their own ends, the team's stands.
    _val(dsn, f"UPDATE user_client_assignments SET ends_on = {TODAY} - 1;")
    assert _has(dsn, JUNIOR)["A"] == ("full", None, True)


@pg
@pytest.mark.parametrize("audit, tax, answer", [
    (("read_only", None), ("full", 3), ("full", 3)), (("full", 9), ("full", 3), ("full", 9)), (("full", 9), ("full", None), ("full", None)),
    (("read_only", 2), ("read_only", 7), ("read_only", 7)), (("full", -1), ("read_only", 4), ("read_only", 4)), (("full", -1), ("full", -3), None)])
def test_between_two_teams_the_wider_access_stands_for_as_long_as_it_lasts(dsn, audit, tax, answer):
    _team(dsn, AUDIT, A, *audit)
    _team(dsn, TAX, A, *tax)
    assert _has(dsn, JUNIOR).get("A") == (None if answer is None else (*answer, True))


@pg
def test_what_has_ended_the_practice_and_another_firms_row_are_not_in_it(dsn):
    _own(dsn, JUNIOR, A, days=-1)
    _own(dsn, JUNIOR, PRACTICE)
    _team(dsn, AUDIT, PRACTICE)
    _team(dsn, AUDIT, B, days=-1)
    # A row another firm wrote, which the triggers refuse and an old one might be: the view asks the client's own firm.
    _val(dsn, f"SET session_replication_role = replica; INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES ('{OTHER}', '{JUNIOR}', '{C}');")
    assert _has(dsn, JUNIOR) == {}


@pg
def test_a_member_of_a_team_reads_its_client_as_their_own(dsn):
    _team(dsn, AUDIT, A)
    _team(dsn, AUDIT, B, "read_only", 0)
    _team(dsn, AUDIT, C, days=-1)
    assert {c: _as(dsn, JUNIOR, f"SELECT public.can_access_client('{c}');") for c in (A, B, C, PRACTICE)} == {A: "t", B: "t", C: "f", PRACTICE: "f"}
    assert _as(dsn, JUNIOR, "SELECT string_agg(client_name, ',' ORDER BY client_name) FROM clients;") == "A,B"
    assert _as(dsn, JUNIOR, "SELECT count(*) FROM compliance_records;") == "2"
    assert _as(dsn, JUNIOR, "SELECT string_agg(x, ',') FROM public.my_read_only_client_ids() x;") == B


@pg
def test_the_teams_figures_count_a_client_that_comes_through_a_team(dsn):
    _own(dsn, JUNIOR, A)
    _team(dsn, AUDIT, B)
    _team(dsn, TAX, B)
    rows = {r["user_id"]: r for r in json.loads(_val(dsn, f"SELECT public.team_performance('{FIRM}', '2026-12-01', '2026-12-31', '2026-12-31', NULL);"))}
    assert (rows[JUNIOR]["clients_carried"], rows[JUNIOR]["client_filings_late"], rows[LEAD]["clients_carried"]) == (2, 2, 1)
    late = json.loads(_val(dsn, f"SELECT public.team_late_filings('{FIRM}', '2026-12-01', '2026-12-31', NULL);"))
    assert {r["client_name"]: set(r["members"]) for r in late} == {"A": {JUNIOR}, "B": {JUNIOR, LEAD}}


@pg
def test_nothing_else_in_the_database_answers_who_has_a_client(dsn):
    reads = _val(dsn, "SELECT string_agg(proname, ',' ORDER BY proname) FROM pg_proc WHERE pronamespace = 'public'::regnamespace "
                      "AND (prosrc LIKE '%user_client_assignments%' OR prosrc LIKE '%staff_team_clients%');")
    assert reads == "", f"a function that asks a table and not the view would miss a team, or an end: {reads}"
    rules = _val(dsn, "SELECT string_agg(tablename || '.' || policyname, ',') FROM pg_policies WHERE tablename NOT IN ('user_client_assignments', 'staff_team_clients') "
                      "AND coalesce(qual, '') || coalesce(with_check, '') ~ 'user_client_assignments|staff_team_clients|who_has_a_client';")
    assert rules == ""


@pg
def test_the_tables_and_the_view_are_the_servers(dsn):
    for name in (*TABLES, "who_has_a_client"):
        for role in ("authenticated", "anon"):
            held = _val(dsn, f"SELECT string_agg(p, ',') FROM unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p WHERE has_table_privilege('{role}', 'public.{name}', p);")
            assert held == "", (name, role, held)
        assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.{name}', 'SELECT');") == "t"
    refused = _psql(dsn, _claims(LEAD) + "SELECT * FROM who_has_a_client;")
    assert refused.returncode != 0 and "permission denied" in refused.stderr


@pg
@pytest.mark.parametrize("sql", [
    f"INSERT INTO staff_teams (firm_id, name, led_by) VALUES ('{FIRM}', 'X', '{STRANGER}')",
    f"INSERT INTO staff_team_members (firm_id, team_id, user_id) VALUES ('{FIRM}', '{AUDIT}', '{STRANGER}')",
    f"INSERT INTO staff_team_members (firm_id, team_id, user_id) VALUES ('{OTHER}', '{AUDIT}', '{STRANGER}')",
    f"INSERT INTO staff_team_clients (firm_id, team_id, client_id) VALUES ('{FIRM}', '{AUDIT}', '{THEIRS}')",
    f"INSERT INTO staff_team_clients (firm_id, team_id, client_id) VALUES ('{OTHER}', '{AUDIT}', '{THEIRS}')",
    f"UPDATE staff_team_members SET user_id = '{STRANGER}' WHERE user_id = '{LEAD}'",
    f"UPDATE staff_teams SET led_by = '{STRANGER}' WHERE id = '{AUDIT}'",
    f"INSERT INTO user_client_assignments (firm_id, user_id, client_id, given_by) VALUES ('{FIRM}', '{JUNIOR}', '{A}', '{STRANGER}')",
    f"INSERT INTO staff_teams (firm_id, name) VALUES ('{FIRM}', ' audit ')", f"INSERT INTO staff_teams (firm_id, name) VALUES ('{FIRM}', 'X')",
    f"INSERT INTO staff_team_clients (firm_id, team_id, client_id, access) VALUES ('{FIRM}', '{AUDIT}', '{A}', 'some')"])
def test_a_team_a_member_and_a_client_of_another_firm_are_refused(dsn, sql):
    assert _psql(dsn, sql + ";").returncode != 0, sql


@pg
def test_it_runs_twice_and_its_rollback_leaves_what_each_person_was_given_themselves(dsn):
    def run(path):
        r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    _own(dsn, JUNIOR, A)
    _team(dsn, AUDIT, B)
    run(MIGRATION)
    assert set(_has(dsn, JUNIOR)) == {"A", "B"}
    run(ROLLBACK)
    run(ROLLBACK)
    left = _val(dsn, "SELECT (SELECT count(*) FROM information_schema.columns WHERE table_name = 'user_client_assignments' AND column_name = 'given_by') || '/' || "
                     "(SELECT count(*) FROM pg_class WHERE relname IN ('staff_teams', 'staff_team_members', 'staff_team_clients', 'who_has_a_client')) || '/' || "
                     "(SELECT count(*) FROM pg_trigger WHERE tgrelid = 'user_client_assignments'::regclass AND tgname LIKE 'row_member_in_firm%');")
    assert left == "0/0/2", "the check that an assignment names a member of its own firm stays"
    assert _as(dsn, JUNIOR, f"SELECT public.can_access_client('{A}')::text || public.can_access_client('{B}')::text;") == "truefalse"
    run(MIGRATION)
