"""Migration 804: the retired filing calendar is carried onto the one deadline list and dropped (POST-B-326).

THE RULES UNDER TEST, against a database built from every migration (where 804 found the calendar empty and dropped it), with the old
table rebuilt in a throwaway copy and the migration run again over seeded rows
    * a row whose obligation is on the list leaves that obligation as it is, and is not added twice;
    * a row the calendar records as filed carries the filing onto an obligation still open (date and ARN), a GSTR-1 or GSTR-3B only where
      the filing row the period lock reads exists, and a GSTR-9 as it stands;
    * a row with no obligation on its key, live or deleted, becomes one, Not Started, on the generator's key, with a label in the
      generator's shape; a note and a task link are carried;
    * a row whose obligation a person DELETED is not carried and the deletion stands (production on 5-12-2026: a client moved to
      quarterly filing kept sixteen monthly rows here, and one filed GSTR-1's obligation was deleted while its filing row holds it);
      such a row holding a note, a task link, or a filing the filing record does not hold stops the migration, because leaving the
      deletion in place would lose it;
    * a GST return filed with no filing row, a filing with no obligation, a not-applicable decision the list does not hold, and a return
      type the list does not generate each stop the migration in words, with nothing carried and the table still there;
    * once the table is gone a second run does nothing.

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
_STEM = "804_the_retired_filing_calendar_is_carried_onto_the_one_deadline_list_and_dropped"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "80400000-0000-0000-0000-000000000001"
C1, C2 = "80400000-1111-0000-0000-000000000001", "80400000-1111-0000-0000-000000000002"

#: The old table as migration 006 made it, enough of it for the migration to read: the columns, the type and state checks and the key.
_CALENDAR = """
CREATE TABLE public.compliance_calendar (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         uuid NOT NULL REFERENCES public.firms(id),
    client_id       uuid NOT NULL REFERENCES public.clients(id),
    compliance_type text NOT NULL CHECK (compliance_type IN ('GSTR1','GSTR3B','GSTR9','ITR','TDS24Q','TDS26Q','ADVANCE_TAX',
                                                             'TCS_RETURN','MCA_AOC4','MCA_MGT7')),
    period_start    date NOT NULL,
    period_end      date NOT NULL,
    due_date        date NOT NULL,
    filing_status   text NOT NULL DEFAULT 'pending' CHECK (filing_status IN ('pending','in_progress','filed','overdue','na')),
    filed_date      date,
    arn_number      text,
    task_id         uuid REFERENCES public.tasks(id),
    notes           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (client_id, compliance_type, period_start)
);
"""


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run_migration(dsn: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-1", "-f", str(MIGRATION)],
                          capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _cal(kind, start, end, due, status="pending", *, client=C1, filed=None, arn=None, notes=None, task=None) -> str:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    return (f"INSERT INTO public.compliance_calendar (firm_id, client_id, compliance_type, period_start, period_end, due_date, "
            f"filing_status, filed_date, arn_number, notes, task_id) VALUES ('{FIRM}', '{client}', '{kind}', '{start}', '{end}', "
            f"'{due}', '{status}', {q(filed)}, {q(arn)}, {q(notes)}, {q(task)});")


def _ob(kind, start, end, due, status="Not Started", *, client=C1, deleted=False) -> str:
    return (f"INSERT INTO public.compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start, "
            f"period_end, due_date, status, deleted_at) VALUES ('{FIRM}', '{client}', 'GST', '{kind}', '{kind} {start}', '{start}', "
            f"'{end}', '{due}', '{status}', {'now()' if deleted else 'NULL'});")


@pytest.fixture()
def fresh(pg_template):
    """A throwaway database built from every migration, with a firm, two clients and the old calendar table rebuilt and empty."""
    admin = _ADMIN.strip()
    admin_dsn = f"{admin} dbname=postgres"
    made = []

    def make() -> str:
        name = f"e804_{uuid.uuid4().hex[:12]}"
        if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
            pytest.skip("could not create throwaway db")
        made.append(name)
        d = f"{admin} dbname={name}"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m804.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{C1}', '{FIRM}', 'One', 'Private Limited'),
                                                                               ('{C2}', '{FIRM}', 'Two', 'Private Limited');
        """ + _CALENDAR)
        return d
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 804 did not apply, so everything below would pass vacuously"
        yield make
    finally:
        for name in made:
            _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_database_built_from_the_migrations_has_no_calendar(fresh):
    d = fresh()
    _ok(d, "DROP TABLE public.compliance_calendar;")
    assert _val(d, "SELECT to_regclass('public.compliance_calendar') IS NULL") == "t"
    r = _run_migration(d)
    assert r.returncode == 0, r.stderr                                  # a second run over a retired table does nothing


def test_the_rows_are_carried_and_the_table_is_dropped(fresh):
    d = fresh()
    task = str(uuid.uuid4())
    _ok(d, f"INSERT INTO tasks (id, firm_id, client_id, title, status) VALUES ('{task}', '{FIRM}', '{C1}', 'GSTR-1 June', 'todo');")
    _ok(d, "".join([
        # on the list already, pending: left as it is
        _ob("GSTR3B", "2026-04-01", "2026-04-30", "2026-05-20", "In Progress"),
        _cal("GSTR3B", "2026-04-01", "2026-04-30", "2026-05-20", "overdue"),
        # filed on the calendar, open on the list, the filing row exists: carried
        _ob("GSTR1", "2026-06-01", "2026-06-30", "2026-07-11"),
        _cal("GSTR1", "2026-06-01", "2026-06-30", "2026-07-11", "filed", filed="2026-07-10", arn="AA270626000001",
             notes="filed by Asha", task=task),
        f"INSERT INTO filings (firm_id, client_id, filing_type, period_start, period_end, filed_date, status) VALUES "
        f"('{FIRM}', '{C1}', 'GSTR-1', '2026-06-01', '2026-06-30', '2026-07-10', 'filed');",
        # a GSTR-9 filed: it locks no period, so no filing row is asked for
        _ob("GSTR9", "2025-04-01", "2026-03-31", "2026-12-31"),
        _cal("GSTR9", "2025-04-01", "2026-03-31", "2026-12-31", "filed", filed="2026-11-30"),
        # no obligation on the key: added, with its note
        _cal("GSTR1", "2026-05-01", "2026-05-31", "2026-06-11", client=C2),
        _cal("GSTR9", "2026-04-01", "2027-03-31", "2027-12-31", client=C2),
        _cal("GSTR3B", "2026-06-01", "2026-06-30", "2026-07-20", "in_progress", client=C2, notes="awaiting bank statement"),
        _cal("GSTR1", "2026-04-01", "2026-06-30", "2026-07-13", client=C2),
        # its obligation deleted by a person (a client moved to quarterly filing): not carried, the deletion stands
        _ob("GSTR3B", "2026-05-01", "2026-05-31", "2026-06-20", client=C2, deleted=True),
        _cal("GSTR3B", "2026-05-01", "2026-05-31", "2026-06-20", "overdue", client=C2),
        # filed, its obligation deleted, the filing row holding the same filing: not carried, the filing record untouched
        _ob("GSTR1", "2026-08-01", "2026-08-31", "2026-09-11", client=C2, deleted=True),
        _cal("GSTR1", "2026-08-01", "2026-08-31", "2026-09-11", "filed", client=C2, filed="2026-09-10", arn="AA270926000002"),
        f"INSERT INTO filings (firm_id, client_id, filing_type, period_start, period_end, filed_date, status, acknowledgement_number) "
        f"VALUES ('{FIRM}', '{C2}', 'GSTR-1', '2026-08-01', '2026-08-31', '2026-09-10', 'filed', 'AA270926000002');",
    ]))
    before = int(_val(d, "SELECT count(*) FROM compliance_records WHERE deleted_at IS NULL"))

    r = _run_migration(d)

    assert r.returncode == 0, r.stderr
    assert _val(d, "SELECT to_regclass('public.compliance_calendar') IS NULL") == "t"
    assert int(_val(d, "SELECT count(*) FROM compliance_records WHERE deleted_at IS NULL")) == before + 4
    row = lambda c, k, s: _val(d, f"SELECT concat_ws('|', status, filed_date, acknowledgement_no, period_label, compliance_type, notes) "  # noqa: E731
                                  f"FROM compliance_records WHERE client_id = '{c}' AND obligation_type = '{k}' AND period_start = '{s}' "
                                  f"AND deleted_at IS NULL")
    assert row(C1, "GSTR3B", "2026-04-01") == "In Progress|GSTR3B 2026-04-01|GST", "the list's own state wins over the calendar's"
    assert row(C1, "GSTR1", "2026-06-01") == "Filed|2026-07-10|AA270626000001|GSTR1 2026-06-01|GST|filed by Asha"
    assert row(C1, "GSTR9", "2025-04-01").startswith("Filed|2026-11-30|")
    assert row(C2, "GSTR1", "2026-05-01") == "Not Started|GSTR-1 May 2026|GST"
    assert row(C2, "GSTR9", "2026-04-01") == "Not Started|GSTR-9 FY 2026-27|GST"
    assert row(C2, "GSTR3B", "2026-06-01") == "Not Started|GSTR-3B June 2026|GST|awaiting bank statement"
    assert row(C2, "GSTR1", "2026-04-01") == "Not Started|GSTR-1 2026-04-01 to 2026-06-30|GST"
    assert row(C2, "GSTR3B", "2026-05-01") == "", "an obligation a person deleted is not put back"
    assert row(C2, "GSTR1", "2026-08-01") == "", "nor is a filed one, whose filing the filing record holds"
    assert _val(d, f"SELECT concat_ws('|', filed_date, acknowledgement_number) FROM filings WHERE client_id = '{C2}' "
                   f"AND period_start = '2026-08-01'") == "2026-09-10|AA270926000002"
    assert _val(d, f"SELECT r.obligation_type FROM tasks t JOIN compliance_records r ON r.id = t.compliance_record_id "
                   f"WHERE t.id = '{task}'") == "GSTR1", "the task the calendar linked names its obligation"
    assert _run_migration(d).returncode == 0                            # and once it is gone, a second run does nothing


@pytest.mark.parametrize("rows, words", [
    ([_ob("GSTR3B", "2026-06-01", "2026-06-30", "2026-07-20"),
      _cal("GSTR3B", "2026-06-01", "2026-06-30", "2026-07-20", "filed", filed="2026-07-19")], "no filing row behind them"),
    ([_cal("ITR", "2025-04-01", "2026-03-31", "2026-07-31", "filed", filed="2026-07-30")], "record a filing with no obligation"),
    ([_cal("GSTR1", "2026-06-01", "2026-06-30", "2026-07-11", "na")], "not-applicable decision the list does not hold"),
    ([_ob("GSTR1", "2026-06-01", "2026-06-30", "2026-07-11"),
      _cal("GSTR1", "2026-06-01", "2026-06-30", "2026-07-11", "na")], "not-applicable decision the list does not hold"),
    ([_cal("TCS_RETURN", "2026-04-01", "2026-06-30", "2026-07-15")], "does not generate"),
    ([_ob("GSTR3B", "2026-05-01", "2026-05-31", "2026-06-20", deleted=True),
      _cal("GSTR3B", "2026-05-01", "2026-05-31", "2026-06-20", notes="awaiting bank statement")], "an obligation a person deleted"),
    ([_ob("GSTR1", "2026-08-01", "2026-08-31", "2026-09-11", deleted=True),
      _cal("GSTR1", "2026-08-01", "2026-08-31", "2026-09-11", "filed", filed="2026-09-10", arn="AA270926000002")],
     "an obligation a person deleted"),
    ([_ob("GSTR1", "2026-08-01", "2026-08-31", "2026-09-11", deleted=True),
      _cal("GSTR1", "2026-08-01", "2026-08-31", "2026-09-11", "filed", filed="2026-09-10", arn="AA270926000002"),
      f"INSERT INTO filings (firm_id, client_id, filing_type, period_start, period_end, filed_date, status, acknowledgement_number) "
      f"VALUES ('{FIRM}', '{C1}', 'GSTR-1', '2026-08-01', '2026-08-31', '2026-09-10', 'filed', 'AA270926009999');"],
     "an obligation a person deleted"),
], ids=["gst-filed-without-a-filing-row", "filed-with-no-obligation", "not-applicable-with-no-obligation",
        "not-applicable-on-an-open-obligation", "tcs-return", "deleted-obligation-with-a-note",
        "deleted-obligation-filed-with-no-filing-row", "deleted-obligation-filed-under-another-acknowledgement"])
def test_what_would_be_lost_or_invented_stops_the_migration_with_nothing_changed(fresh, rows, words):
    d = fresh()
    _ok(d, "".join(rows))
    before = _val(d, "SELECT count(*) || '|' || count(*) FILTER (WHERE status = 'Filed') FROM compliance_records")

    r = _run_migration(d)

    assert r.returncode != 0 and words in r.stderr, r.stderr
    assert _val(d, "SELECT to_regclass('public.compliance_calendar') IS NOT NULL") == "t", "the table was dropped"
    assert _val(d, "SELECT count(*) || '|' || count(*) FILTER (WHERE status = 'Filed') FROM compliance_records") == before
