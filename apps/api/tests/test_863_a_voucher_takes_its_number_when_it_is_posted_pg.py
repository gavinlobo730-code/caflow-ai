"""Migration 863 on real PostgreSQL (POST-B-178, POST-B-187).

WHAT IS PROVEN HERE
    * A journal, payment, receipt and contra take the next number of their own series when POSTED: per client, per financial year (which
      turns on 1 April) and per kind. A draft has none; a document with its own number, and an opening entry, take none.
    * Two postings at the same moment take different numbers with no gap, and a posting that fails gives its number back. That is the
      reason the number is taken in the database: `services/numbering` reads the highest and adds one, which two callers can both do.
    * A posted entry keeps its number through a correction and a reversal flag; one corrected into another year takes that year's next
      number; an entry posted before the migration stays without one. What a caller writes into the columns is replaced.
    * The Day Book gives the number. A client's report basis is one of two words or nothing.
    * The migration runs twice, and its rollback puts the table and the Day Book back.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from domain.accounting import journal_source as JS

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

P = "86300000-0000-0000-0000-0000000000"
FIRM, CLIENT, OTHER, CASH, RENT = f"{P}f1", f"{P}c1", f"{P}c2", f"{P}a1", f"{P}a2"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("863_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    out = _psql(dsn, sql, tuples=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m863_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 863 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F863', 'f863@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
              ('{CLIENT}', '{FIRM}', 'C863', 'Private Limited'), ('{OTHER}', '{FIRM}', 'D863', 'Private Limited');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type, is_active) VALUES
              ('{CASH}', '{FIRM}', NULL, '1000', 'Cash', 'Asset', true), ('{RENT}', '{FIRM}', NULL, '5000', 'Rent', 'Expense', true);""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _entry(*, kind="Journal", source="'manual'", day="2026-06-15", client=CLIENT, posted=True, id_=None) -> tuple[str, str]:
    """One entry of Rs 100, as the ledger functions write it: the entry, its lines, then posted."""
    id_ = id_ or str(uuid.uuid4())
    sql = (f"INSERT INTO journal_entries (id, firm_id, client_id, entry_date, reference_no, narration, entry_type, is_posted, source_type) "
           f"VALUES ('{id_}', '{FIRM}', '{client}', '{day}', 'R-{id_[:8]}', 'n', '{kind}', false, {source});"
           f"INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise) VALUES "
           f"('{id_}', '{RENT}', 10000, 0), ('{id_}', '{CASH}', 0, 10000);")
    return id_, sql + (f"UPDATE journal_entries SET is_posted = true WHERE id = '{id_}';" if posted else "")


def _post(dsn: str, **kw) -> str:
    id_, sql = _entry(**kw)
    out = _psql(dsn, sql)
    assert out.returncode == 0, out.stderr
    return _number(dsn, id_)


def _number(dsn: str, id_: str) -> str:
    return _one(dsn, f"SELECT COALESCE(voucher_no, '-') FROM journal_entries WHERE id = '{id_}'")


def test_each_kind_client_and_year_has_its_own_series(db):
    assert [_post(db), _post(db)] == ["JV/26-27/0001", "JV/26-27/0002"]
    assert _post(db, kind="Payment") == "PV/26-27/0001"
    assert _post(db, kind="Receipt", source="'receipt'") == "RV/26-27/0001"
    assert _post(db, kind="Contra", source="'bank_transaction'") == "CV/26-27/0001"
    assert _post(db, client=OTHER) == "JV/26-27/0001", "another client's series is its own"
    assert _post(db, day="2027-03-31") == "JV/26-27/0003"
    assert _post(db, day="2027-04-01") == "JV/27-28/0001", "the year turns on 1 April"
    assert _post(db, day="2099-05-01") == "JV/99-00/0001"
    assert _post(db, source="NULL") == "JV/26-27/0004", "an entry with no source recorded is still a journal"
    assert [_post(db, kind="Sales"), _post(db, kind="Purchase")] == ["JV/26-27/0005", "JV/26-27/0006"], "one typed by hand has no document"


def test_a_document_with_its_own_number_and_an_opening_entry_take_none(db):
    for kind, source in (("Sales", JS.SALES_INVOICE), ("Journal", JS.SALES_INVOICE), ("Journal", JS.CREDIT_NOTE), ("Journal", JS.SALES_DEBIT_NOTE),
                         ("Purchase", JS.PURCHASE_BILL), ("Journal", JS.PURCHASE_BILL), ("Journal", JS.DEBIT_NOTE),
                         ("Journal", JS.PURCHASE_CREDIT_NOTE), ("Opening", JS.OPENING)):
        assert _post(db, kind=kind, source=f"'{source}'") == "-", (kind, source)
    assert _post(db) == "JV/26-27/0001"


def test_every_other_source_the_product_writes_is_numbered(db):
    own_number = {JS.SALES_INVOICE, JS.CREDIT_NOTE, JS.SALES_DEBIT_NOTE, JS.PURCHASE_BILL, JS.DEBIT_NOTE, JS.PURCHASE_CREDIT_NOTE}
    # A voucher of the client's old books keeps the number it had there (POST-C-154, migration 944).
    old_number = {JS.CARRIED_OVER_VOUCHER}
    for source in sorted(JS.ALL_SOURCES - own_number - old_number):
        assert _one(db, f"SELECT voucher_series_of('Journal', '{source}', '2026-06-15')") == "JV/26-27", source
    for source in sorted(old_number):
        assert _one(db, f"SELECT voucher_series_of('Journal', '{source}', '2026-06-15')") == "", source


def test_a_draft_has_none_and_takes_the_next_when_it_is_posted_not_when_it_was_made(db):
    draft, sql = _entry(posted=False)
    assert _psql(db, sql).returncode == 0
    assert _number(db, draft) == "-"
    assert _post(db) == "JV/26-27/0001"
    assert _psql(db, f"UPDATE journal_entries SET is_posted = true WHERE id = '{draft}'").returncode == 0
    assert _number(db, draft) == "JV/26-27/0002"


def test_two_postings_at_once_take_two_numbers_and_a_failed_one_gives_its_number_back(db):
    # Each holds its transaction open after posting, so every pair overlaps.
    held = [_entry() for _ in range(6)]
    with ThreadPoolExecutor(6) as pool:
        done = list(pool.map(lambda e: _psql(db, f"BEGIN; {e[1]} SELECT pg_sleep(0.3); COMMIT;"), held))
    assert all(d.returncode == 0 for d in done), [d.stderr for d in done]
    assert sorted(_number(db, e[0]) for e in held) == [f"JV/26-27/{n:04d}" for n in range(1, 7)]
    assert _psql(db, f"BEGIN; {_entry()[1]} ROLLBACK;").returncode == 0
    assert _post(db) == "JV/26-27/0007"


def test_what_a_caller_writes_is_replaced(db):
    id_, sql = _entry(posted=False)
    assert _psql(db, sql + f"UPDATE journal_entries SET voucher_no = 'JV/26-27/0999', voucher_series = 'JV/26-27', voucher_seq = 999 WHERE id = '{id_}';").returncode == 0
    assert _number(db, id_) == "-", "a draft was given a number by its writer"
    assert _psql(db, f"UPDATE journal_entries SET is_posted = true, voucher_no = 'X', voucher_series = 'X', voucher_seq = 5 WHERE id = '{id_}';").returncode == 0
    assert _number(db, id_) == "JV/26-27/0001"
    refused = _psql(db, f"UPDATE journal_entries SET voucher_no = 'JV/26-27/0002' WHERE id = '{id_}';")
    assert refused.returncode != 0 and "Cannot modify a posted journal entry" in refused.stderr


def _edit(dsn: str, id_: str, day: str) -> None:
    lines = json.dumps([{"account_id": RENT, "debit_paise": 20000, "credit_paise": 0}, {"account_id": CASH, "debit_paise": 0, "credit_paise": 20000}])
    out = _psql(dsn, f"SELECT edit_posted_journal('{FIRM}'::uuid, '{CLIENT}'::uuid, '{id_}'::uuid, '{lines}'::jsonb, 'corrected', NULL, '{day}'::date, NULL);")
    assert out.returncode == 0, out.stderr


def test_a_correction_keeps_the_number_and_one_into_another_year_takes_that_years_next(db):
    id_, sql = _entry()
    assert _psql(db, sql).returncode == 0
    _edit(db, id_, "2026-07-20")
    assert _number(db, id_) == "JV/26-27/0001"
    assert _psql(db, f"UPDATE journal_entries SET is_reversed = true WHERE id = '{id_}'").returncode == 0, "marking it reversed was refused"
    assert _number(db, id_) == "JV/26-27/0001"
    moved, sql = _entry()
    assert _psql(db, sql).returncode == 0
    assert _post(db, day="2025-06-01") == "JV/25-26/0001"
    _edit(db, moved, "2025-07-01")
    assert _number(db, moved) == "JV/25-26/0002"


def test_an_entry_posted_before_the_migration_stays_without_one(db):
    assert _run_file(db, _file(True)).returncode == 0
    old, sql = _entry()
    assert _psql(db, sql).returncode == 0
    again = _run_file(db, _file(False))
    assert again.returncode == 0, again.stderr
    assert _number(db, old) == "-"
    _edit(db, old, "2026-07-20")
    assert _number(db, old) == "-", "a correction gave an old entry a number out of its order"
    assert _psql(db, f"UPDATE journal_entries SET is_reversed = true WHERE id = '{old}'").returncode == 0
    assert _post(db) == "JV/26-27/0001"


def test_the_day_book_gives_the_number(db):
    _post(db)
    _post(db, kind="Sales", source="'sales_invoice'")
    book = json.loads(_one(db, f"SELECT day_book_page('{FIRM}', '{CLIENT}', '2026-04-01', '2027-03-31')"))
    assert [e["voucher_no"] for e in book["entries"]] in (["JV/26-27/0001", None], [None, "JV/26-27/0001"])


def test_a_signed_in_session_cannot_run_the_trigger_function_and_the_basis_is_one_of_two_words(db):
    assert _one(db, "SELECT has_function_privilege('authenticated', 'journal_entry_takes_its_voucher_number()', 'EXECUTE')") == "f"
    for word, ok in (("'cash'", True), ("'accrual'", True), ("NULL", True), ("'hybrid'", False)):
        assert (_psql(db, f"UPDATE clients SET report_basis = {word} WHERE id = '{CLIENT}'").returncode == 0) is ok, word


def test_it_runs_twice_and_the_rollback_puts_the_table_back(db):
    _post(db)
    twice = _run_file(db, _file(False))
    assert twice.returncode == 0, twice.stderr
    assert _post(db) == "JV/26-27/0002"
    back = _run_file(db, _file(True))
    assert back.returncode == 0, back.stderr
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'journal_entries' AND column_name LIKE 'voucher%'") == "0"
    book = json.loads(_one(db, f"SELECT day_book_page('{FIRM}', '{CLIENT}', '2026-04-01', '2027-03-31')"))
    assert book["total_entries"] == 2 and "voucher_no" not in book["entries"][0]
