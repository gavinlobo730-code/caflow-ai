"""Migration 803: the central list of due-date extensions and the one function that moves the obligations it covers (POST-B-324).

THE RULES UNDER TEST, against a database built from every migration
    * a live extension moves every obligation of its type whose period start it covers, in every firm, keeping the rule's date;
      a filed one too; another type, a period outside and a deleted obligation are not moved;
    * an extension limited to states moves only clients in them;
    * the latest live extension wins, and an extension earlier than the rule's date moves nothing;
    * a withdrawal puts the rule's date back, or the next live extension's; a second run changes nothing;
    * the arguments narrow it to a firm and a client;
    * an extension says what it covers, its notification and what was read, in the table's shapes, and a withdrawal says why;
    * nobody but the service role reads, writes or runs any of it; the rollback is refused while an extension is recorded.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "803_a_due_date_extended_by_notification_moves_every_obligation_it_covers"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "83000000-0000-0000-0000-000000000001", "83000000-0000-0000-0000-000000000002"
MH, KA, THEIRS = ("83000000-1111-0000-0000-000000000001", "83000000-1111-0000-0000-000000000002",
                  "83000000-1111-0000-0000-000000000003")


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _ob(firm, client, kind, start, due, status="Not Started", deleted=False) -> str:
    return (f"INSERT INTO compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start, "
            f"period_end, due_date, status, deleted_at) VALUES ('{firm}', '{client}', 'GST', '{kind}', '{start}', '{start}', "
            f"'{start}', '{due}', '{status}', {'now()' if deleted else 'NULL'});")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e803_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 803 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m803.in'), ('{OTHER_FIRM}', 'G', 'g@m803.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, state_code) VALUES
                ('{MH}', '{FIRM}', 'Mumbai Co', 'Private Limited', '27'), ('{KA}', '{FIRM}', 'Bengaluru Co', 'Private Limited', '29'),
                ('{THEIRS}', '{OTHER_FIRM}', 'Pune Co', 'Private Limited', '27');
        """ + "".join([
            _ob(FIRM, MH, "GSTR3B", "2026-10-01", "2026-11-20"),
            _ob(FIRM, MH, "GSTR3B", "2026-09-01", "2026-10-20", status="Filed"),
            _ob(FIRM, MH, "GSTR3B", "2026-11-01", "2026-12-20"),
            _ob(FIRM, MH, "GSTR1", "2026-10-01", "2026-11-11"),
            _ob(FIRM, KA, "GSTR3B", "2026-10-01", "2026-11-20"),
            _ob(OTHER_FIRM, THEIRS, "GSTR3B", "2026-10-01", "2026-11-20"),
            _ob(FIRM, MH, "GSTR3B", "2026-08-01", "2026-09-20", deleted=True),  # inside the first test's cover
        ]))
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _extend(dsn, *, kind="GSTR3B", frm="2026-09-01", to="2026-10-01", states="NULL", until="2026-11-30",
            note="Notification No. 99/2026-Central Tax") -> str:
    return _val(dsn, f"INSERT INTO due_date_extensions (obligation_type, covers_from, covers_to, state_codes, extended_due_date, "
                     f"notification, notification_date, read_from) VALUES ('{kind}', '{frm}', '{to}', {states}, '{until}', "
                     f"'{note}', '2026-11-18', 'the notification as published, read on 18-11-2026') RETURNING id")


def _apply(dsn, args="") -> int:
    return int(_val(dsn, f"SELECT public.apply_due_date_extensions({args})"))


def _dates(dsn) -> dict:
    rows = _val(dsn, "SELECT c.client_name || '|' || r.obligation_type || '|' || r.period_start || '|' || r.due_date || '|' || "
                     "coalesce(r.statutory_due_date::text, '-') || '|' || (r.due_date_extension_id IS NOT NULL) "
                     "FROM compliance_records r JOIN clients c ON c.id = r.client_id ORDER BY 1")
    out = {}
    for line in rows.splitlines():
        name, kind, start, due, rule, linked = line.split("|")
        out[(name, kind, start)] = (due, rule, linked == "true")
    return out


def test_a_live_extension_moves_every_obligation_it_covers_in_every_firm_keeping_the_rules_date(dsn):
    _extend(dsn, frm="2026-08-01")
    assert _apply(dsn, "'GSTR3B'") == 4
    d = _dates(dsn)
    assert d[("Mumbai Co", "GSTR3B", "2026-10-01")] == ("2026-11-30", "2026-11-20", True)
    assert d[("Mumbai Co", "GSTR3B", "2026-09-01")] == ("2026-11-30", "2026-10-20", True), "a filed obligation is moved too"
    assert d[("Bengaluru Co", "GSTR3B", "2026-10-01")][0] == "2026-11-30"
    assert d[("Pune Co", "GSTR3B", "2026-10-01")][0] == "2026-11-30", "every firm"
    assert d[("Mumbai Co", "GSTR3B", "2026-11-01")] == ("2026-12-20", "-", False), "a period outside is not moved"
    assert d[("Mumbai Co", "GSTR1", "2026-10-01")] == ("2026-11-11", "-", False), "another type is not moved"
    assert d[("Mumbai Co", "GSTR3B", "2026-08-01")] == ("2026-09-20", "-", False), "a deleted obligation is not moved"
    assert _apply(dsn, "'GSTR3B'") == 0, "a second run changes nothing"


def test_an_extension_limited_to_states_moves_only_clients_in_them(dsn):
    _extend(dsn, frm="2026-10-01", states="ARRAY['29']")
    _apply(dsn)
    d = _dates(dsn)
    assert d[("Bengaluru Co", "GSTR3B", "2026-10-01")][0] == "2026-11-30"
    assert d[("Mumbai Co", "GSTR3B", "2026-10-01")][0] == "2026-11-20"
    assert d[("Pune Co", "GSTR3B", "2026-10-01")][0] == "2026-11-20"


def test_the_latest_live_extension_wins_and_an_earlier_one_moves_nothing(dsn):
    _extend(dsn, frm="2026-10-01", until="2026-11-25")
    _extend(dsn, frm="2026-10-01", until="2026-12-05")
    _extend(dsn, kind="GSTR1", frm="2026-10-01", until="2026-11-05")
    _apply(dsn)
    d = _dates(dsn)
    assert d[("Mumbai Co", "GSTR3B", "2026-10-01")] == ("2026-12-05", "2026-11-20", True)
    assert d[("Mumbai Co", "GSTR1", "2026-10-01")] == ("2026-11-11", "-", False), "never earlier than the rule's date"


def test_a_withdrawal_puts_back_the_rules_date_or_the_next_live_extensions(dsn):
    first = _extend(dsn, frm="2026-10-01", until="2026-11-25")
    later = _extend(dsn, frm="2026-10-01", until="2026-12-05")
    _apply(dsn)
    _ok(dsn, f"UPDATE due_date_extensions SET withdrawn_at = now(), withdrawn_reason = 'recorded twice' WHERE id = '{later}'")
    _apply(dsn)
    assert _dates(dsn)[("Mumbai Co", "GSTR3B", "2026-10-01")] == ("2026-11-25", "2026-11-20", True)
    _ok(dsn, f"UPDATE due_date_extensions SET withdrawn_at = now(), withdrawn_reason = 'rescinded' WHERE id = '{first}'")
    _apply(dsn)
    assert _dates(dsn)[("Mumbai Co", "GSTR3B", "2026-10-01")] == ("2026-11-20", "-", False)


def test_the_arguments_narrow_it_to_a_firm_and_a_client(dsn):
    _extend(dsn, frm="2026-10-01")
    assert _apply(dsn, f"NULL, '{FIRM}', '{KA}'") == 1
    d = _dates(dsn)
    assert d[("Bengaluru Co", "GSTR3B", "2026-10-01")][0] == "2026-11-30" and d[("Mumbai Co", "GSTR3B", "2026-10-01")][0] == "2026-11-20"
    assert _apply(dsn, f"NULL, '{OTHER_FIRM}'") == 1 and _dates(dsn)[("Mumbai Co", "GSTR3B", "2026-10-01")][0] == "2026-11-20"


@pytest.mark.parametrize("sql, constraint", [
    ("('gstr3b', '2026-10-01', '2026-10-01', NULL, '2026-11-30', 'Notification', '2026-11-18', 'read it')", "type_shape"),
    ("('GSTR3B', '2026-10-01', '2026-09-01', NULL, '2026-11-30', 'Notification', '2026-11-18', 'read it')", "covers_in_order"),
    ("('GSTR3B', '2026-10-01', '2026-10-01', ARRAY['MH'], '2026-11-30', 'Notification', '2026-11-18', 'read it')", "states_shape"),
    ("('GSTR3B', '2026-10-01', '2026-10-01', NULL, '2026-11-30', ' ', '2026-11-18', 'read it')", "notification_said"),
    ("('GSTR3B', '2026-10-01', '2026-10-01', NULL, '2026-11-30', 'Notification', '2026-11-18', '')", "read_from_said"),
])
def test_an_extension_is_in_the_tables_shapes(dsn, sql, constraint):
    r = _psql(dsn, "INSERT INTO due_date_extensions (obligation_type, covers_from, covers_to, state_codes, extended_due_date, "
                   f"notification, notification_date, read_from) VALUES {sql}")
    assert r.returncode != 0 and f"due_date_extensions_{constraint}" in r.stderr


def test_a_withdrawal_says_why_and_an_obligation_keeps_the_rules_date_with_its_extension(dsn):
    eid = _extend(dsn, frm="2026-10-01")
    r = _psql(dsn, f"UPDATE due_date_extensions SET withdrawn_at = now() WHERE id = '{eid}'")
    assert r.returncode != 0 and "due_date_extensions_withdrawal_whole" in r.stderr
    r = _psql(dsn, f"UPDATE compliance_records SET due_date_extension_id = '{eid}' WHERE client_id = '{MH}'")
    assert r.returncode != 0 and "compliance_records_extension_keeps_the_rules_date" in r.stderr


def test_only_the_service_role_reaches_any_of_it(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.due_date_extensions', "
                         "'SELECT, INSERT, UPDATE, DELETE')") == "f", role
        assert _val(dsn, f"SELECT has_function_privilege('{role}', 'public.apply_due_date_extensions(text, uuid, uuid)', "
                         "'EXECUTE')") == "f", role
    assert _val(dsn, "SELECT has_function_privilege('service_role', 'public.apply_due_date_extensions(text, uuid, uuid)', "
                     "'EXECUTE')") == "t"


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_an_extension_is_recorded(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    _extend(dsn)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "holds extensions" in refused.stderr
    _ok(dsn, "DELETE FROM due_date_extensions")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.due_date_extensions') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0
