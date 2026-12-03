"""Migration 794: a client's GSTR-2B reconciliation is kept for each of its GST registrations (POST-B-091).

THE RULES UNDER TEST, against a database built from every migration
    * a second registration's 2B is kept beside the main one's for the same month, and replacing either leaves the other alone;
    * a file naming no GSTIN, and every row written before 794 (no registration recorded), are the main registration's, so the main
      registration's re-upload replaces what was kept before;
    * the registration is the header's GSTIN, written on every document row;
    * the migration runs twice; its rollback is refused while a month holds two registrations' reconciliations, and runs otherwise.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "794_a_gstr2b_reconciliation_is_kept_for_each_gst_registration"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT, PERIOD = "79400000-0000-0000-0000-000000000001", "79400000-1111-0000-0000-000000000001", "062026"
MAIN, KA = "27AAPFU0939F1ZV", "29AAPFU0939F1ZR"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _doc(number: str) -> dict:
    return {"section": "b2b", "document_type": "invoice", "supplier_gstin": "27AAACB1234B1ZM", "supplier_name": "S",
            "invoice_number": number, "invoice_date": "2026-06-10", "taxable_value_paise": 100000, "igst_paise": 18000,
            "invoice_value_paise": 118000, "itc_available": "Y"}


def _replace(dsn: str, numbers: list[str], gstin: str | None) -> None:
    header = {"file_return_period": PERIOD, "generated_on": "14-07-2026", "sections_seen": ["b2b"], "parsed_ok": True, "problems": []}
    if gstin is not None:
        header["gstin"] = gstin
    r = _psql(dsn, f"SELECT public.replace_gstr2b_reconciliation('{FIRM}'::uuid, '{CLIENT}'::uuid, '{PERIOD}', "
                   f"$j${json.dumps([_doc(n) for n in numbers])}$j$::jsonb, $h${json.dumps(header)}$h$::jsonb);")
    assert r.returncode == 0, r.stderr


def _kept(dsn: str) -> dict:
    """{registration: (header count, sorted document numbers)} for the month."""
    out = {}
    for gstin in (MAIN, KA):
        heads = _val(dsn, f"SELECT count(*) FROM gstr2b_reconciliations WHERE client_id = '{CLIENT}' AND return_period = '{PERIOD}' "
                          f"AND gstin = '{gstin}'")
        docs = _val(dsn, f"SELECT coalesce(string_agg(invoice_number, ',' ORDER BY invoice_number), '') FROM gstr2a_records "
                         f"WHERE client_id = '{CLIENT}' AND return_period = '{PERIOD}' AND registration_gstin = '{gstin}'")
        out[gstin] = (int(heads), docs)
    return out


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e794_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 794 did not apply, so everything below would pass vacuously"
        r = _psql(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan, gstin)
            VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited', 'AAPFU0939F', '{MAIN}');
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code) VALUES ('{FIRM}', '{CLIENT}', '{KA}', '29');""")
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_each_registration_keeps_its_own_reconciliation_for_the_month(dsn):
    _replace(dsn, ["M-1"], MAIN)
    _replace(dsn, ["K-1", "K-2"], KA)
    assert _kept(dsn) == {MAIN: (1, "M-1"), KA: (1, "K-1,K-2")}
    _replace(dsn, ["M-1", "M-2"], MAIN)
    assert _kept(dsn) == {MAIN: (1, "M-1,M-2"), KA: (1, "K-1,K-2")}, "the main registration's re-upload left the other alone"
    _replace(dsn, [], KA)
    assert _kept(dsn) == {MAIN: (1, "M-1,M-2"), KA: (1, "")}, "an empty 2B is a reconciliation too"


def test_a_file_naming_no_gstin_and_what_was_kept_before_794_are_the_main_registrations(dsn):
    r = _psql(dsn, f"""
        INSERT INTO gstr2a_records (firm_id, client_id, return_period, section, document_type, supplier_gstin, invoice_number)
        VALUES ('{FIRM}', '{CLIENT}', '{PERIOD}', 'b2b', 'invoice', '27AAACB1234B1ZM', 'OLD-1');
        INSERT INTO gstr2b_reconciliations (firm_id, client_id, return_period, gstin) VALUES ('{FIRM}', '{CLIENT}', '{PERIOD}', NULL);""")
    assert r.returncode == 0, r.stderr
    _replace(dsn, ["K-1"], KA)
    assert _val(dsn, "SELECT count(*) FROM gstr2a_records WHERE invoice_number = 'OLD-1'") == "1", "another registration's upload"
    _replace(dsn, ["M-1"], None)
    assert _val(dsn, "SELECT count(*) FROM gstr2a_records WHERE invoice_number = 'OLD-1'") == "0"
    assert _val(dsn, f"SELECT count(*) FROM gstr2b_reconciliations WHERE client_id = '{CLIENT}' AND gstin IS NULL") == "0"
    assert _kept(dsn) == {MAIN: (1, "M-1"), KA: (1, "K-1")}


def test_the_migration_runs_twice_and_its_rollback_refuses_a_month_holding_two(dsn):
    _replace(dsn, ["M-1"], MAIN)
    _replace(dsn, ["K-1"], KA)
    assert _run_file(dsn, MIGRATION).returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "more than one registration" in refused.stderr
    _replace(dsn, [], MAIN)
    assert _psql(dsn, f"DELETE FROM gstr2b_reconciliations WHERE gstin = '{KA}'; DELETE FROM gstr2a_records WHERE registration_gstin = '{KA}'").returncode == 0
    undone = _run_file(dsn, ROLLBACK)
    assert undone.returncode == 0, undone.stderr
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'gstr2a_records' "
                     "AND column_name = 'registration_gstin'") == "0"
    again = _run_file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
