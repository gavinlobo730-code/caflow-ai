"""Migration 1018 on a real database: the tax a client collects from its buyer, kept on the invoice (POST-A-590).

What the database itself refuses, the ledger it gives a firm that already had a chart, what a credit note may take back of an invoice that carries the tax, and that the migration can
be undone until an invoice carries it. The notes run through the product's own service on the bench of migration 1006's test.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

import pytest

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import CUSTOMER, INVOICE, Refused, live  # noqa: F401  (live is the bench)
from tests.test_1006_a_note_is_in_the_currency_of_the_document_it_corrects_pg import _draft, _issue, _row, _sql, notes  # noqa: F401  (notes is the bench)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("1018_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("1018_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

ITS_CLIENTS = {book.FIRM: [book.CLIENT]}
#: ₹1,18,000 of scrap with its GST, 2% of it collected.
SCRAP = {"tcs_kind": "scrap", "tcs_base_paise": 1_18_000_00, "tcs_rate_bps": 200, "tcs_paise": 2_360_00}


def _invoice(live, number="SC-1", **over):  # noqa: F811
    row = {"id": str(uuid.uuid4()), "firm_id": book.FIRM, "client_id": book.CLIENT, "customer_id": CUSTOMER, "invoice_no": number, "invoice_date": "2026-05-01", "status": "issued",
           "total_paise": 1_20_360_00, **SCRAP, **over}
    done = book._run(live.dsn, f"INSERT INTO client_sales_invoices ({', '.join(row)}) VALUES ({', '.join(_sql(v) for v in row.values())})")
    return row["id"], done


@pytest.mark.parametrize("kept", [
    {}, {"tcs_kind": None, "tcs_base_paise": 0, "tcs_rate_bps": 0, "tcs_paise": 0}, {"tcs_part_paise": 1_18_000_00}, {"tcs_reason": "B", "tcs_rate_bps": 0, "tcs_paise": 0},
    {"tcs_reason": "A", "tcs_rate_bps": 50, "tcs_paise": 590_00, "tcs_certificate_no": "AB12CD34EF"}, {"tcs_reason": "C", "tcs_rate_bps": 500, "tcs_paise": 5_900_00}])
def test_the_tax_is_kept_whole_or_not_at_all(live, kept):  # noqa: F811
    _id, done = _invoice(live, **kept)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("broken, constraint", [
    ({"tcs_kind": None}, "tcs_is_whole_or_absent"), ({"tcs_base_paise": 0}, "tcs_is_whole_or_absent"), ({"tcs_rate_bps": 2001}, "tcs_is_whole_or_absent"),
    ({"tcs_paise": -1}, "tcs_is_whole_or_absent"), ({"tcs_paise": 1_18_000_01}, "tcs_is_whole_or_absent"), ({"tcs_part_paise": 1_000_00}, "tcs_is_whole_or_absent"),
    ({"txn_currency": "USD", "exchange_rate": 80}, "tcs_is_whole_or_absent"), ({"tcs_reason": "B"}, "tcs_reason_check"), ({"tcs_reason": "Y"}, "tcs_reason_check"),
    ({"tcs_reason": "A"}, "tcs_certificate_check"), ({"tcs_certificate_no": "AB12CD34EF"}, "tcs_certificate_check"),
    ({"tcs_reason": "A", "tcs_certificate_no": "AB12"}, "tcs_certificate_check")])
def test_the_database_refuses_a_tax_that_does_not_hold_together(live, broken, constraint):  # noqa: F811
    _id, done = _invoice(live, **broken)
    assert done.returncode != 0 and constraint in done.stderr, done.stderr


def test_what_the_statement_asks_of_a_buyer_and_the_new_certificate_are_taken(live):  # noqa: F811
    assert book._run(live.dsn, f"UPDATE customers SET tcs_statement_status = 10, tcs_opts_out_of_new_regime = false WHERE id = '{CUSTOMER}'").returncode == 0
    assert "customers_tcs_statement_status_check" in book._run(live.dsn, f"UPDATE customers SET tcs_statement_status = 11 WHERE id = '{CUSTOMER}'").stderr
    for kind, taken in (("27D", True), ("16A", True), ("133", False)):
        done = book._run(live.dsn, "INSERT INTO tds_certificates (firm_id, client_id, certificate_type, financial_year, deductee_name, deductee_pan) "
                                   f"VALUES ('{book.FIRM}', '{book.CLIENT}', '{kind}', '2026-27', 'Kaveri Foundry', 'AAPFU0939F')")
        assert (done.returncode == 0) is taken, (kind, done.stderr)


# ── what a credit note may take back ──────────────────────────────────────────

def test_a_credit_note_takes_back_the_supply_and_not_the_tax_collected_on_it(notes):  # noqa: F811
    """The whole supply may be credited, and the buyer then still owes the income tax; a rupee more is refused by the service and by the function."""
    from fastapi import HTTPException

    from services import note_kinds, note_settlement_service
    sold, done = _invoice(notes)
    assert done.returncode == 0, done.stderr
    with pytest.raises(HTTPException) as refused:
        _issue(notes, "credit_note", 1_18_001_00, "2026-05-10", against=sold)
    assert "₹1,18,000.00" in refused.value.detail

    kind, over = _draft(notes, "credit_note", 1_18_001_00, "2026-05-10", against=sold)
    twin = notes.fresh().twin
    note, document = next(r for r in twin.rows("credit_notes") if r["id"] == over), next(r for r in twin.rows("client_sales_invoices") if r["id"] == sold)
    settled = note_settlement_service.Settled(note_kinds.CREDIT_NOTE, note_settlement_service.of_a_note(note, document, lowers=True, is_bill=False), document, {})
    entry = {"firm_id": book.FIRM, "client_id": book.CLIENT, "entry_date": "2026-05-10", "reference_no": note["credit_note_no"], "is_posted": True, "source_type": "credit_note",
             "source_id": over, "entry_type": "Journal"}
    with pytest.raises(Refused) as by_the_database:
        notes.call("issue_note_atomic", {"p_note": note_settlement_service._payload(kind, note, settled), "p_entry": entry, "p_lines": []})
    assert "come to more than it charged" in str(by_the_database.value)

    _issue(notes, "credit_note", 1_18_000_00, "2026-05-11", against=sold)
    assert _row(notes, "client_sales_invoices", sold)["outstanding_paise"] == 2_360_00


# ── the ledger, and the way back ──────────────────────────────────────────────

@pytest.mark.parametrize("taken, code", [(False, "2017"), (True, "2017-TCS")])
def test_a_firm_that_already_had_a_chart_is_given_the_ledger_once(live, taken, code):  # noqa: F811
    firm = str(uuid.uuid4())
    assert book._run(live.dsn, f"INSERT INTO firms (id, name, email) VALUES ('{firm}', 'An older firm', 'older@test.in')").returncode == 0
    rows = [("1001", "Cash", "Asset")] + ([("2017", "Something else", "Liability")] if taken else [])
    done = book._run(live.dsn, f"DELETE FROM chart_of_accounts WHERE firm_id = '{firm}'; INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type) VALUES "
                     + ", ".join(f"('{firm}', '{c}', '{n}', '{t}')" for c, n, t in rows))
    assert done.returncode == 0, done.stderr
    for _ in range(2):
        again = book._run(live.dsn, MIGRATION.read_text(encoding="utf-8"))
        assert again.returncode == 0, again.stderr
    given = book._json(live.dsn, "SELECT json_agg(json_build_array(account_code, account_name, account_type))::text FROM chart_of_accounts "
                                 f"WHERE firm_id = '{firm}' AND system_account_key = 'tcs_payable'")
    assert given == [[code, "TCS Payable", "Liability"]]


def test_it_can_be_undone_until_an_invoice_carries_the_tax(live):  # noqa: F811
    sold, done = _invoice(live)
    assert done.returncode == 0, done.stderr
    refused = book._run(live.dsn, ROLLBACK.read_text(encoding="utf-8"))
    assert refused.returncode != 0 and "an invoice carries tax collected at source" in refused.stderr
    book._run(live.dsn, f"SET session_replication_role = replica; DELETE FROM client_sales_invoices WHERE id = '{sold}'")
    undone = book._run(live.dsn, ROLLBACK.read_text(encoding="utf-8"))
    assert undone.returncode == 0, undone.stderr
    left = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name LIKE 'tcs\\_%' AND table_name IN ('client_sales_invoices', 'customers')"
    assert book._scalar(live.dsn, left) == "0" and "tcs_paise" not in book._scalar(live.dsn, "SELECT prosrc FROM pg_proc WHERE proname = 'issue_note_atomic'")
    again = book._run(live.dsn, MIGRATION.read_text(encoding="utf-8"))
    assert again.returncode == 0, again.stderr
    assert book._scalar(live.dsn, left) == "9" and INVOICE
