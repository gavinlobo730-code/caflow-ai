"""Migration 975 on real PostgreSQL: the day on the supplier's invoice, on a bill that came late (POST-A-964).

WHAT IS PROVEN HERE: the second date is stored only where it is earlier than the day in the books, and never on a bill brought from the old books; a signed-in session writes it no more than
the bill's other particulars; and the file runs twice, rolls back and runs again. The two functions it restates are held to their Python twins by
`test_the_16_4_radar_candidates_parity_pg.py` and `test_schedule_iii_ageing_parity_pg.py`, each of which has late bills in it.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "975_a_bill_that_comes_late_keeps_its_suppliers_date.sql"
FIRM, CLIENT, VENDOR = (f"97500000-0000-0000-0000-0000000000{n}" for n in ("f1", "c1", "d1"))


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", *args], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m975_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("975_")], "migration 975 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, "-c", f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F975', 'f975@t.in');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2025-04-01');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _bill(dsn, supplier, *, books="2025-07-25", opening="false", role="service_role") -> subprocess.CompletedProcess:
    said = f"'{supplier}'" if supplier else "NULL"
    return _psql(dsn, "-c", f"SET ROLE {role}; INSERT INTO purchase_bills (firm_id, client_id, vendor_id, bill_no, bill_date, supplier_invoice_date, status, is_opening) VALUES "
                            f"('{FIRM}', '{CLIENT}', '{VENDOR}', 'B-{uuid.uuid4().hex[:6]}', '{books}', {said}, 'draft', {opening});")


def test_the_second_date_is_an_earlier_one_or_none(db):
    assert _bill(db, "2025-06-28").returncode == 0 and _bill(db, None).returncode == 0
    for day in ("2025-07-25", "2025-07-26"):
        assert "purchase_bills_a_late_bill_is_dated_before_its_booking" in _bill(db, day).stderr
    # A bill carried over from the old books is dated by its invoice: there is no later day for it.
    assert "purchase_bills_a_late_bill_is_dated_before_its_booking" in _bill(db, "2025-06-28", opening="true").stderr


def test_a_signed_in_session_does_not_write_it(db):
    assert "permission denied" in _bill(db, "2025-06-28", role="authenticated").stderr


def test_it_runs_twice_rolls_back_and_runs_again(db):
    back = MIGRATION.with_name(MIGRATION.stem + "_rollback.sql")
    for file in (MIGRATION, back, back, MIGRATION):
        r = _psql(db, "-f", str(file))
        assert r.returncode == 0, (file.name, r.stderr)
    assert _psql(db, "-c", "SELECT count(*) FROM pg_proc WHERE proname IN ('itc_time_bar_candidates', 'schedule_iii_ageing');").stdout.strip() == "2"
    assert _bill(db, "2025-06-28").returncode == 0
