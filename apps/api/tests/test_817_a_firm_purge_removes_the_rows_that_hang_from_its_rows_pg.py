"""A firm's permanent delete removes the rows that hang from its rows, and names its stored files (migration 817, POST-A-694).

WHAT WAS WRONG
    `platform_purge_firm` (migration 141) deleted the rows tagged with the firm or its clients and nothing that hangs from them
    without a tag of its own, so a purged firm's journal lines, document lines, allocations and payslips stayed in the database
    pointing at nothing, and no stored file of the firm was named for removal.

WHAT IS HELD (a real database)
    * the purge leaves no journal line of the firm's entries and no payslip of its runs, and counts them;
    * every row of another firm is exactly as it was, and a row that was already broken before the purge is left alone;
    * the files it names are the firm's own (its folder, its logo folder, its clients' shared reports) and no other firm's;
    * migration 141's function, restored by the rollback, leaves the lines and the payslip behind: the negative control.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None,
    reason="the purge proof requires HARNESS_PG + psql",
)

ROLLBACK = Path(__file__).resolve().parents[1] / "migrations" / (
    "817_a_firm_purge_removes_the_rows_that_hang_from_its_rows_and_names_its_stored_files_rollback.sql")

FIRM, OTHER = "81700000-0000-0000-0000-00000000000a", "81700000-0000-0000-0000-00000000000b"
CLIENT, OTHER_CLIENT = "81700000-0000-0000-0000-0000000000ca", "81700000-0000-0000-0000-0000000000cb"
ACCOUNT, OTHER_ACCOUNT = "81700000-0000-0000-0000-0000000000aa", "81700000-0000-0000-0000-0000000000ab"
ENTRY, OTHER_ENTRY = "81700000-0000-0000-0000-0000000000ea", "81700000-0000-0000-0000-0000000000eb"
EMPLOYEE, OTHER_EMPLOYEE = "81700000-0000-0000-0000-0000000000fa", "81700000-0000-0000-0000-0000000000fb"
RUN, OTHER_RUN = "81700000-0000-0000-0000-0000000000da", "81700000-0000-0000-0000-0000000000db"
NO_SUCH_ENTRY = "81700000-0000-0000-0000-0000000000ee"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _count(dsn: str, sql: str) -> int:
    return int(_one(dsn, sql))


SEED = f"""
SET session_replication_role = replica;   -- the rows only, without the posting rules' triggers
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Purged', 'p@t.in'), ('{OTHER}', 'Kept', 'k@t.in');
INSERT INTO clients (id, firm_id, client_name, entity_type)
     VALUES ('{CLIENT}', '{FIRM}', 'A', 'Proprietorship'), ('{OTHER_CLIENT}', '{OTHER}', 'B', 'Proprietorship');
INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type)
     VALUES ('{ACCOUNT}', '{FIRM}', '{CLIENT}', '1000', 'Bank', 'Asset'), ('{OTHER_ACCOUNT}', '{OTHER}', '{OTHER_CLIENT}', '1000', 'Bank', 'Asset');
INSERT INTO journal_entries (id, firm_id, client_id, entry_date, narration, entry_type)
     VALUES ('{ENTRY}', '{FIRM}', '{CLIENT}', '2026-10-01', 'a', 'Journal'), ('{OTHER_ENTRY}', '{OTHER}', '{OTHER_CLIENT}', '2026-10-01', 'b', 'Journal');
INSERT INTO journal_lines (journal_entry_id, account_id)
     VALUES ('{ENTRY}', '{ACCOUNT}'), ('{ENTRY}', '{ACCOUNT}'), ('{OTHER_ENTRY}', '{OTHER_ACCOUNT}'), ('{OTHER_ENTRY}', '{OTHER_ACCOUNT}'),
            ('{NO_SUCH_ENTRY}', '{OTHER_ACCOUNT}');      -- broken before the purge, and not the purged firm's to remove
INSERT INTO payroll_employees (id, firm_id, client_id, name)
     VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'E'), ('{OTHER_EMPLOYEE}', '{OTHER}', '{OTHER_CLIENT}', 'F');
INSERT INTO payroll_runs (id, firm_id, client_id, month)
     VALUES ('{RUN}', '{FIRM}', '{CLIENT}', '2026-10'), ('{OTHER_RUN}', '{OTHER}', '{OTHER_CLIENT}', '2026-10');
INSERT INTO payroll_slips (run_id, employee_id, gross_paise, net_paise)
     VALUES ('{RUN}', '{EMPLOYEE}', 5000000, 4500000), ('{OTHER_RUN}', '{OTHER_EMPLOYEE}', 6000000, 5400000);
INSERT INTO storage.buckets (id, name) VALUES ('Documents', 'Documents'), ('firm-assets', 'firm-assets'), ('shared-reports', 'shared-reports')
     ON CONFLICT (id) DO NOTHING;
INSERT INTO storage.objects (bucket_id, name) VALUES
     ('Documents', '{FIRM}/{CLIENT}/bill.pdf'), ('Documents', '{OTHER}/{OTHER_CLIENT}/bill.pdf'),
     ('firm-assets', 'logos/{FIRM}/logo.png'), ('firm-assets', 'logos/{OTHER}/logo.png'),
     ('shared-reports', 'shared_reports/{CLIENT}/r.pdf'), ('shared-reports', 'shared_reports/{OTHER_CLIENT}/r.pdf');
SET session_replication_role = DEFAULT;
"""


@pytest.fixture()
def world(pg_template):
    admin = _ADMIN.strip()
    name = f"e817_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        seed = _psql(dsn, SEED)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _purge(dsn: str) -> dict:
    # as the backend calls it: the service role, with the role claim the function's own authorization reads
    out = _one(dsn, "SET request.jwt.claims = '{\"role\": \"service_role\"}'; SET ROLE service_role; "
                    f"SELECT public.platform_purge_firm('{FIRM}')::text;")
    return json.loads(out.splitlines()[-1])


def _lines(dsn: str, entry: str) -> int:
    return _count(dsn, f"SELECT count(*) FROM journal_lines WHERE journal_entry_id = '{entry}'")


def _slips(dsn: str, run: str) -> int:
    return _count(dsn, f"SELECT count(*) FROM payroll_slips WHERE run_id = '{run}'")


def test_the_purge_removes_the_firms_lines_and_payslips_and_names_its_files_only(world):
    assert (_lines(world, ENTRY), _slips(world, RUN), _lines(world, OTHER_ENTRY), _slips(world, OTHER_RUN)) == (2, 1, 2, 1)

    answer = _purge(world)

    assert _count(world, f"SELECT count(*) FROM firms WHERE id = '{FIRM}'") == 0
    assert (_lines(world, ENTRY), _slips(world, RUN)) == (0, 0), "a line or a payslip of the purged firm survived it"
    assert answer["dependent_rows_deleted"] == 3
    assert (_lines(world, OTHER_ENTRY), _slips(world, OTHER_RUN)) == (2, 1), "the purge reached another firm"
    assert _lines(world, NO_SUCH_ENTRY) == 1, "a row broken before the purge is not the purge's to remove"
    assert sorted((f["bucket"], f["name"]) for f in answer["files"]) == [
        ("Documents", f"{FIRM}/{CLIENT}/bill.pdf"),
        ("firm-assets", f"logos/{FIRM}/logo.png"),
        ("shared-reports", f"shared_reports/{CLIENT}/r.pdf"),
    ]
    # the stored objects are the API's to remove through its storage door: SQL leaves them for it
    assert _count(world, "SELECT count(*) FROM storage.objects") == 6


def test_migration_141s_purge_left_the_lines_and_the_payslip_behind(world):
    """The negative control: the rollback restores 141's function, and the same purge leaves the firm's lines and payslip."""
    restored = subprocess.run(["psql", world, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(ROLLBACK)], capture_output=True, text=True)
    assert restored.returncode == 0, restored.stderr
    answer = _purge(world)
    assert "files" not in answer and "dependent_rows_deleted" not in answer
    assert (_lines(world, ENTRY), _slips(world, RUN)) == (2, 1)
