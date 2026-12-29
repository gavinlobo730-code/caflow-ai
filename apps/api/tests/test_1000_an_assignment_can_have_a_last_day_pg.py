"""Migration 1000: an assignment can have a last day, and from the day after it the database gives the member nothing of the client (POST-B-043).

THE RULES UNDER TEST
    * `assignment_is_live` and its Python twin give one answer for every day around today, by the INDIAN calendar;
    * a member reads a client's rows, and is told by the functions the row rules are written on that the client is theirs, up to and on the last day and
      not after it; a read-only mark on an ended assignment marks nothing;
    * the two functions that count who has a client leave an ended one out;
    * EVERY function of the database that reads the table asks the rule, so the next one that forgets it fails here (since migration 1001 they ask it through
      `who_has_a_client`, which is what its own test holds);
    * the five functions are their last definitions with that one line added, and nothing else;
    * the migration runs twice, and its rollback takes back what it added.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest

from core.migration_files import in_order, number_of
from domain.identity.assignment_term import is_live

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1000_an_assignment_can_have_a_last_day"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"
TEAMS_ROLLBACK = MIGRATIONS / "1001_a_team_has_clients_and_a_manager_gives_only_their_own_rollback.sql"
READERS = ("can_access_client", "my_assigned_client_ids", "my_read_only_client_ids", "team_performance", "team_late_filings")
ASKS = "public.assignment_is_live(a.ends_on)"

_ADMIN = os.environ.get("HARNESS_PG")
pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10000000-0000-0000-0000-000000000001", "10000000-0000-0000-0000-000000000002"
LIVE, LAST, ENDED = (f"10000000-1111-0000-0000-00000000000{n}" for n in (1, 2, 3))
MEMBER, PARTNER = "10000000-2222-0000-0000-000000000001", "10000000-2222-0000-0000-000000000002"
AUTH = {MEMBER: "10000000-3333-0000-0000-000000000001", PARTNER: "10000000-3333-0000-0000-000000000002"}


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


def test_each_function_is_its_last_definition_with_the_one_question_added():
    for name in READERS:
        was, now = _definition(name, 1000), _definition(name, 1001)
        asked = now.count(ASKS)
        assert asked == was.count("public.user_client_assignments a") >= 1, name
        without = re.sub(r"\n +AND " + re.escape(ASKS), "", now).replace(f" AND {ASKS}", "")
        assert without == was, f"{name} is not its last definition with the one line added"
        assert was in ROLLBACK.read_text(encoding="utf-8"), f"the rollback does not put {name} back as it was"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(dsn: str, user: str, sql: str) -> str:
    claims = json.dumps({"sub": AUTH[user], "role": "authenticated"})
    return _val(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


@pytest.fixture(scope="module")
def dsn(pg_template):
    admin, name = _ADMIN.strip(), f"e1000_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        today = "(now() AT TIME ZONE 'Asia/Kolkata')::date"
        _val(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH[MEMBER]}', 'e@m1000.test'), ('{AUTH[PARTNER]}', 'p@m1000.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1000.in'), ('{OTHER}', 'G', 'g@m1000.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{MEMBER}', '{FIRM}', '{AUTH[MEMBER]}', 'e@m1000.test', 'E', 'Executive', true),
                        ('{PARTNER}', '{FIRM}', '{AUTH[PARTNER]}', 'p@m1000.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) SELECT id::uuid, '{FIRM}', name, 'Private Limited'
              FROM (VALUES ('{LIVE}', 'Live'), ('{LAST}', 'Last day'), ('{ENDED}', 'Ended')) v(id, name);
            INSERT INTO user_client_assignments (firm_id, user_id, client_id, ends_on, access)
                 VALUES ('{FIRM}', '{MEMBER}', '{LIVE}', NULL, 'full'), ('{FIRM}', '{MEMBER}', '{LAST}', {today}, 'read_only'),
                        ('{FIRM}', '{MEMBER}', '{ENDED}', {today} - 1, 'read_only');
            INSERT INTO compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start, period_end, due_date, status, filed_date)
                 SELECT '{FIRM}', id, 'GST', 'GSTR3B', 'Nov 2026', '2026-11-01', '2026-11-30', '2026-12-20', 'Filed', '2026-12-24' FROM clients WHERE firm_id = '{FIRM}';""")
        yield d
    finally:
        subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'], capture_output=True, text=True)


@pg
def test_the_two_rules_give_one_answer_around_today(dsn):
    today = date.fromisoformat(_val(dsn, "SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date;"))
    for n in (None, -366, -2, -1, 0, 1, 2, 366):
        day = None if n is None else today + timedelta(days=n)
        sql = _val(dsn, f"SELECT public.assignment_is_live({'NULL' if day is None else repr(day.isoformat())}::date);")
        assert (sql == "t") is is_live(day, today), (n, sql)


@pg
def test_the_day_is_the_indian_one(dsn):
    """19:00 in London on the 28th is the 29th in India: the function reads the clock in one zone whatever the session's own is."""
    body = _val(dsn, "SELECT prosrc FROM pg_proc WHERE proname = 'assignment_is_live';")
    assert "now() AT TIME ZONE 'Asia/Kolkata'" in body and "CURRENT_DATE" not in body.upper()


@pg
def test_a_member_has_the_client_up_to_and_on_the_last_day_and_not_after(dsn):
    can = {c: _as(dsn, MEMBER, f"SELECT public.can_access_client('{c}');") for c in (LIVE, LAST, ENDED)}
    assert can == {LIVE: "t", LAST: "t", ENDED: "f"}
    assert _as(dsn, MEMBER, "SELECT string_agg(x, ',' ORDER BY x) FROM public.my_assigned_client_ids() x;") == f"{LIVE},{LAST}"
    assert _as(dsn, MEMBER, "SELECT string_agg(client_name, ',' ORDER BY client_name) FROM clients;") == "Last day,Live"
    assert _as(dsn, MEMBER, "SELECT count(*) FROM compliance_records;") == "2" and _as(dsn, PARTNER, "SELECT count(*) FROM compliance_records;") == "3"


@pg
def test_a_read_only_mark_ends_with_the_assignment(dsn):
    assert _as(dsn, MEMBER, "SELECT string_agg(x, ',') FROM public.my_read_only_client_ids() x;") == LAST


@pg
def test_the_teams_figures_do_not_count_a_client_that_went_back(dsn):
    rows = json.loads(_val(dsn, f"SELECT public.team_performance('{FIRM}', '2026-12-01', '2026-12-31', '2026-12-31', NULL);"))
    mine = next(r for r in rows if r["user_id"] == MEMBER)
    assert (mine["clients_carried"], mine["client_filings_late"]) == (2, 2)
    late = json.loads(_val(dsn, f"SELECT public.team_late_filings('{FIRM}', '2026-12-01', '2026-12-31', NULL);"))
    assert {r["client_name"] for r in late} == {"Live", "Last day"}


@pg
def test_every_function_that_reads_who_has_a_client_asks_the_rule(dsn):
    found = _val(dsn, "SELECT string_agg(proname, ',' ORDER BY proname) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND prosrc ~ 'user_client_assignments|who_has_a_client';")
    assert set(found.split(",")) >= set(READERS)
    forgets = _val(dsn, "SELECT string_agg(proname, ',') FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND prosrc LIKE '%user_client_assignments%' "
                        "AND prosrc NOT LIKE '%assignment_is_live%';")
    assert forgets == "", f"an ended assignment still counts in {forgets}"
    rules = _val(dsn, "SELECT string_agg(tablename || '.' || policyname, ',') FROM pg_policies WHERE tablename <> 'user_client_assignments' "
                      "AND coalesce(qual, '') || coalesce(with_check, '') LIKE '%user_client_assignments%';")
    assert rules == "", f"a row rule reads the table itself and not one of the functions: {rules}"


@pg
def test_the_kind_of_notice_is_stored_and_the_function_is_the_servers(dsn):
    _val(dsn, f"INSERT INTO notifications (firm_id, user_id, type, title, body) VALUES ('{FIRM}', '{MEMBER}', 'assignment_ending', 't', 'b');")
    assert _val(dsn, "SELECT has_function_privilege('authenticated', 'public.assignment_is_live(date)', 'EXECUTE')::text || has_function_privilege('anon', "
                     "'public.assignment_is_live(date)', 'EXECUTE')::text || has_function_privilege('service_role', 'public.assignment_is_live(date)', 'EXECUTE')::text;") == "falsefalsetrue"


@pg
def test_it_runs_twice_and_its_rollback_takes_back_what_it_added(dsn):
    def run(path):
        r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    run(MIGRATION)
    assert _as(dsn, MEMBER, f"SELECT public.can_access_client('{ENDED}');") == "f"
    run(TEAMS_ROLLBACK)                                                                     # 1001's view stands on this rule, so it comes off first
    run(ROLLBACK)
    run(ROLLBACK)
    left = _val(dsn, "SELECT (SELECT count(*) FROM information_schema.columns WHERE table_name = 'user_client_assignments' AND column_name = 'ends_on') || '/' || "
                     "(SELECT count(*) FROM pg_proc WHERE proname = 'assignment_is_live') || '/' || (SELECT count(*) FROM notifications WHERE type = 'assignment_ending');")
    assert left == "0/0/0" and _as(dsn, MEMBER, f"SELECT public.can_access_client('{ENDED}');") == "t"
    run(MIGRATION)
