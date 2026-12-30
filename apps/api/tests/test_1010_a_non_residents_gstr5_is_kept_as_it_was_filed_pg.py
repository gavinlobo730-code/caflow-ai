"""Migration 1010: a non-resident taxable person's GSTR-5 as filed, in the database (POST-A-966, CGST Act section 39(5)).

THE RULES UNDER TEST
    * `record_gstr5_return` writes the return and the month's row in `public.filings` together, and the period lock then refuses a day of that month;
    * a month is recorded once, and none before one already recorded; the order is by year and then month, whatever the text of MMYYYY sorts as;
    * a month the compliance calendar closed first is filled in and not doubled, and keeps the earlier of the two days;
    * `take_back_gstr5_return` takes both off, and leaves the month closed while the client's other registration has its own return for it;
    * a number that is not one of the client's registrations, and another firm's client, are refused;
    * the table and the functions are the server's: a signed-in session reaches none;
    * the migration runs twice, and its rollback is refused while a return is on record and otherwise takes everything back, twice.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1010_a_non_residents_gstr5_is_kept_as_it_was_filed"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10100000-0000-0000-0000-000000000001", "10100000-0000-0000-0000-000000000002"
CLIENT, THEIRS = "10100000-1111-0000-0000-000000000001", "10100000-1111-0000-0000-000000000002"
PARTNER, AUTH = "10100000-2222-0000-0000-000000000001", "10100000-3333-0000-0000-000000000001"
MH, KA, NOT_THEIRS = "27AAAAA0000A1Z2", "29AAAAA0000A1ZY", "07AAPFU0939F1ZX"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin, name = _ADMIN.strip(), f"e1010_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        _val(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@m1010.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1010.in'), ('{OTHER}', 'G', 'g@m1010.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES ('{PARTNER}', '{FIRM}', '{AUTH}', 'p@m1010.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, gstin, gst_registration_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited', '{MH}', 'non_resident_taxable_person'),
                ('{THEIRS}', '{OTHER}', 'T', 'Private Limited', NULL, 'regular');
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code, registration_type, filing_frequency) VALUES
                ('{FIRM}', '{CLIENT}', '{KA}', '29', 'non_resident_taxable_person', 'monthly');""")
        yield d
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _days(period: str) -> tuple[str, str]:
    first = f"{period[2:]}-{period[:2]}-01"
    return first, f"(DATE '{first}' + INTERVAL '1 month - 1 day')::date"


def _record(dsn, period="092026", *, gstin=MH, on="2026-10-10", firm=FIRM, client=CLIENT, igst=5_000, arn="AA1"):
    first, last = _days(period)
    return _psql(dsn, f"SELECT public.record_gstr5_return('{firm}', '{client}', '{gstin}', '{period}', '{first}', {last}, '{on}', '{arn}', '{{\"b2b\": []}}', '{{\"table_5\": []}}', {igst}, 0, 700, '{PARTNER}')")


def _back(dsn, period="092026", *, gstin=MH, firm=FIRM):
    first, last = _days(period)
    return _psql(dsn, f"SELECT public.take_back_gstr5_return('{firm}', '{CLIENT}', '{gstin}', '{period}', '{first}', {last})")


def _lock(dsn, day="2026-09-15") -> str:
    return _val(dsn, f"SELECT public.period_lock_reason('{FIRM}', '{CLIENT}', '{day}')")


def _filings(dsn) -> list[str]:
    return _val(dsn, f"SELECT filing_type, period_start, period_end, filed_date, acknowledgement_number, tax_payable_paise FROM filings WHERE client_id = '{CLIENT}' AND deleted_at IS NULL ORDER BY period_start").splitlines()


def test_a_return_is_recorded_with_the_row_that_closes_its_month(dsn):
    assert _lock(dsn) == ""
    r = _record(dsn)
    assert r.returncode == 0, r.stderr
    assert _filings(dsn) == ["GSTR-5|2026-09-01|2026-09-30|2026-10-10|AA1|700"]
    assert _lock(dsn).startswith("GSTR-5 covering this date was filed on 10 Oct 2026") and _lock(dsn, "2026-10-01") == ""
    assert _val(dsn, "SELECT credit_left_igst_paise, tables->>'table_5', recorded_by FROM gstr5_returns") == f"5000|[]|{PARTNER}"


def test_a_month_is_recorded_once_and_in_its_order(dsn):
    """022027 is after 122026, though its text sorts before."""
    assert _record(dsn, "122026", on="2027-01-10").returncode == 0
    assert "already recorded as filed" in _record(dsn, "122026", on="2027-01-10").stderr
    assert _record(dsn, "022027", on="2027-03-10").returncode == 0
    for refused in (_record(dsn, "012027", on="2027-02-10"), _back(dsn, "122026")):
        assert "A later month of this registration is recorded" in refused.stderr
    assert _record(dsn, "012027", gstin=KA, on="2027-02-10").returncode == 0      # another registration has an order of its own
    assert len(_filings(dsn)) == 3


def test_a_month_the_calendar_closed_first_is_filled_in_and_not_doubled(dsn):
    _val(dsn, f"INSERT INTO filings (firm_id, client_id, filing_type, period_start, period_end, filed_date, status) VALUES ('{FIRM}', '{CLIENT}', 'GSTR-5', '2026-09-01', '2026-09-30', '2026-10-09', 'filed')")
    assert _record(dsn).returncode == 0
    assert _filings(dsn) == ["GSTR-5|2026-09-01|2026-09-30|2026-10-09|AA1|700"]


def test_taking_a_return_back_opens_the_month_when_no_other_registration_filed_it(dsn):
    assert _record(dsn).returncode == 0 and _record(dsn, gstin=KA, on="2026-10-12", arn="AA2").returncode == 0
    assert len(_filings(dsn)) == 1
    assert _back(dsn).returncode == 0 and _lock(dsn) != ""
    assert _back(dsn, gstin=KA).returncode == 0 and _lock(dsn) == "" and _val(dsn, "SELECT count(*) FROM gstr5_returns") == "0"
    assert "not recorded as filed" in _back(dsn).stderr
    assert _record(dsn).returncode == 0 and _lock(dsn) != ""


def test_a_number_that_is_not_the_clients_and_another_firms_client_are_refused(dsn):
    assert _record(dsn, gstin=NOT_THEIRS).returncode != 0
    assert "Client not found" in _record(dsn, client=THEIRS).stderr
    assert _record(dsn).returncode == 0
    assert "not recorded as filed" in _back(dsn, firm=OTHER).stderr
    assert _val(dsn, "SELECT count(*) FROM gstr5_returns") == "1" and len(_filings(dsn)) == 1


def test_a_signed_in_session_reaches_none_of_it(dsn):
    assert _record(dsn).returncode == 0
    first, last = _days("102026")
    claims = json.dumps({"sub": AUTH, "role": "authenticated"})
    for sql in ("SELECT count(*) FROM public.gstr5_returns", "DELETE FROM public.gstr5_returns",
                f"SELECT public.take_back_gstr5_return('{FIRM}', '{CLIENT}', '{MH}', '092026', '2026-09-01', '2026-09-30')",
                f"SELECT public.record_gstr5_return('{FIRM}', '{CLIENT}', '{MH}', '102026', '{first}', {last}, '2026-11-10', 'A', '{{}}', '{{}}', 0, 0, 0, NULL)"):
        r = _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")
        assert r.returncode != 0 and "permission denied" in r.stderr, sql


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_return_is_on_record(dsn):
    assert _file(dsn, MIGRATION).returncode == 0 and _record(dsn).returncode == 0
    refused = _file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "Take each one back" in refused.stderr
    assert _back(dsn).returncode == 0
    for _ in range(2):
        r = _file(dsn, ROLLBACK)
        assert r.returncode == 0, r.stderr
    assert _val(dsn, "SELECT to_regclass('public.gstr5_returns') IS NULL AND to_regproc('public.record_gstr5_return') IS NULL") == "t"
    assert _file(dsn, MIGRATION).returncode == 0
