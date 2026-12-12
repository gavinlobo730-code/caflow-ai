"""Migration 795: the receipt function stores the GST registration a receipt was received under (POST-B-091).

THE RULES UNDER TEST, against a database built from every migration
    * the body is migration 785's with exactly one column added to the receipt's INSERT; it runs twice; its rollback restores 785's;
    * a receipt naming one of the client's registrations stores it, one naming none stores none (the main registration), and one naming
      a GSTIN the client does not hold is refused whole (migration 793's trigger): no journal, no receipt;
    * the wrapper still guards it and a signed-in session still cannot run the body.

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
MIGRATIONS = API_ROOT / "migrations"
_S795 = "795_a_receipt_records_the_gst_registration_it_was_received_under"
F795, R795 = MIGRATIONS / f"{_S795}.sql", MIGRATIONS / f"{_S795}_rollback.sql"
F785 = MIGRATIONS / "785_a_receipt_does_not_settle_an_invoice_issued_to_another_customer.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT, PAYER = (str(uuid.uuid4()) for _ in range(3))
BANK_ACC, AR_ACC = str(uuid.uuid4()), str(uuid.uuid4())
MAIN, KA, NOBODYS = "27AAPFU0939F1ZV", "29AAPFU0939F1ZR", "24AAPFU0939F1ZX"
FUNCTION = "public.settle_receipt_atomic__unguarded(jsonb, jsonb, jsonb, jsonb)"


def _run(dsn: str, sql: str, *, scalar: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if scalar else []) + ["-c", sql]
    return subprocess.run(args, capture_output=True, text=True)


def _scalar(dsn: str, sql: str) -> str:
    r = _run(dsn, sql, scalar=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True,
                          env={**os.environ, "PGOPTIONS": "-c client_min_messages=warning"})


def _body(dsn: str) -> str:
    return _scalar(dsn, f"SELECT prosrc FROM pg_proc WHERE oid = '{FUNCTION}'::regprocedure;")


def _receipt(number: str, registration: str | None) -> str:
    receipt = {"id": str(uuid.uuid4()), "firm_id": FIRM, "client_id": CLIENT, "customer_id": PAYER, "receipt_no": number,
               "receipt_date": "2026-04-05", "amount_paise": 50000, "tds_paise": 0, "unallocated_paise": 50000, "payment_mode": "bank"}
    if registration is not None:
        receipt["registration_gstin"] = registration
    entry = {"firm_id": FIRM, "client_id": CLIENT, "entry_date": "2026-04-05", "reference_no": number, "narration": "Receipt",
             "entry_type": "Receipt", "is_posted": True, "status": "posted", "source_type": "receipt", "source_id": receipt["id"]}
    lines = [{"account_id": BANK_ACC, "debit_paise": 50000, "credit_paise": 0, "narration": "bank"},
             {"account_id": AR_ACC, "debit_paise": 0, "credit_paise": 50000, "narration": "ar"}]
    j = lambda x: json.dumps(x).replace("'", "''")          # noqa: E731
    return f"SELECT public.settle_receipt_atomic('{j(receipt)}'::jsonb,'{j(entry)}'::jsonb,'{j(lines)}'::jsonb,'[]'::jsonb)::text;"


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"t795_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _run(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert f"{_S795}.sql" not in pg_template.failed, "migration 795 did not apply, so everything below would pass vacuously"
        r = _run(dsn, f"""
        INSERT INTO firms (id, name, email) VALUES ('{FIRM}','795 Firm','f795@test.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type, pan, gstin) VALUES ('{CLIENT}','{FIRM}','795 Client','Private Limited','AAPFU0939F','{MAIN}');
        INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code) VALUES ('{FIRM}','{CLIENT}','{KA}','29');
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{PAYER}','{FIRM}','{CLIENT}','Payer');
        INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
          ('{BANK_ACC}','{FIRM}','{CLIENT}','BANK-1','Bank Account','Asset'), ('{AR_ACC}','{FIRM}','{CLIENT}','AR-1','Trade Receivables','Asset');""")
        assert r.returncode == 0, r.stderr
        yield dsn
    finally:
        _run(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_receipt_stores_the_registration_it_names_and_none_is_the_main_one(db):
    assert _run(db, _receipt("R-KA", KA)).returncode == 0
    assert _run(db, _receipt("R-MAIN", None)).returncode == 0
    got = _scalar(db, "SELECT string_agg(receipt_no || '=' || COALESCE(registration_gstin, '-'), ',' ORDER BY receipt_no) FROM receipts")
    assert got == f"R-KA={KA},R-MAIN=-"


def test_a_registration_the_client_does_not_hold_refuses_the_whole_receipt(db):
    before = _scalar(db, "SELECT (SELECT count(*) FROM journal_entries) || '/' || (SELECT count(*) FROM receipts)")
    refused = _run(db, _receipt("R-X", NOBODYS))
    assert refused.returncode != 0 and "is not a registration of this client" in refused.stderr
    assert _scalar(db, "SELECT (SELECT count(*) FROM journal_entries) || '/' || (SELECT count(*) FROM receipts)") == before


def test_the_body_is_migration_785s_with_the_one_column_added(db):
    # Migration 826 (POST-B-172) replaced the body again, so 795's own file is run first to compare the two bodies it is about.
    assert _file(db, F795).returncode == 0
    with_795 = _body(db)
    assert _file(db, R795).returncode == 0
    rolled_back = _body(db)
    assert _file(db, F785).returncode == 0 and _body(db) == rolled_back, "the rollback does not hold the body migration 785 defines"
    stripped = with_795.replace("rate_selected_by, rate_overridden,\n    registration_gstin   -- migration 795 (POST-B-091)\n  )",
                                "rate_selected_by, rate_overridden\n  )", 1)
    stripped = stripped.replace("COALESCE((p_receipt->>'rate_overridden')::boolean, false),\n    NULLIF(btrim(p_receipt->>'registration_gstin'), '')\n  )",
                                "COALESCE((p_receipt->>'rate_overridden')::boolean, false)\n  )", 1)
    assert stripped == rolled_back, "795 changed something other than the one column"
    assert _file(db, F795).returncode == 0 and _body(db) == with_795
    assert _file(db, F795).returncode == 0 and _body(db) == with_795, "running 795 twice changed the function"


def test_the_function_keeps_who_may_run_it(db):
    assert _scalar(db, f"SELECT has_function_privilege('authenticated', '{FUNCTION}', 'EXECUTE')") == "f"
    assert _scalar(db, f"SELECT prosecdef FROM pg_proc WHERE oid = '{FUNCTION}'::regprocedure") == "t"
