"""Migration 954 on a real database: what the service prepares for an advance in a foreign currency is what the function stores, and what the columns refuse (POST-B-136).

The payment is prepared by `purchase_payment_service` itself, over an in-memory copy of the same supplier and accounts, and handed to the real
`settle_payment_atomic`: the shape of the call is the product's and not this file's.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("954_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("954_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

VENDOR = {"id": book.VENDOR, "firm_id": book.FIRM, "client_id": book.CLIENT, "name": "784 Supplier", "pan": "AAACS1234K", "is_active": True,
          "tds_applicable": True, "tds_section": "195", "residential_status": "non_resident", "non_resident_payee_class": "foreign_company",
          "section_195_nature_of_income": "fees_for_technical_services"}
ACTOR = {"id": book.USER, "auth_user_id": book.AUTH, "email": "p784@test.in"}


def _prepared(monkeypatch, *, no: str = "VPMT-2627-0001", **request) -> dict:
    """The four arguments the service would send for this request, for payment number `no`."""
    from services import purchase_payment_service as service
    from tests.e2e_harness import FakeDB
    twin, sent = FakeDB(), {}
    monkeypatch.setenv("MULTI_CURRENCY_ENABLED", "true")
    twin.seed("firms", {"id": book.FIRM, "multi_currency_entitled": True})
    twin.seed("clients", {"id": book.CLIENT, "firm_id": book.FIRM, "functional_currency": "INR", "multi_currency_enabled": True})
    twin.seed("currencies", {"code": "USD", "symbol": "$", "display_name": "US Dollar", "minor_unit": 2, "is_active": True})
    twin.seed("vendors", VENDOR)
    for key, account, name in (("bank", book.BANK_ACC, "Bank Account"), ("ap", book.AP_ACC, "Trade Payables"), ("tds_payable", book.TDS_ACC, "TDS Payable")):
        twin.seed("chart_of_accounts", {"id": account, "firm_id": book.FIRM, "client_id": book.CLIENT, "account_name": name, "system_key": key, "is_active": True})

    def record(_db, _firm, _client, *, fy, prepare):
        sent.update(prepare(no))
        return {"payment_id": sent["payment"]["id"], "journal_entry_id": "je"}, sent
    monkeypatch.setattr(service, "_record_payment", record)
    monkeypatch.setattr(service, "_assert_the_clients_year_is_open", lambda *a: None)
    service.create_payment_core(book.FIRM, {"client_id": book.CLIENT, "vendor_id": book.VENDOR, "payment_date": "2026-04-05", "currency": "USD",
                                            "amount_paise": 10_000_00, "exchange_rate": "84", **request}, ACTOR, twin)
    return {"payment": sent["payment"], "entry": sent["entry"], "lines": sent["lines"], "allocs": sent["allocations"]}


def test_the_advance_its_tax_and_the_rate_of_the_tax_are_stored_whole(db, monkeypatch):  # noqa: F811
    done = book._settle(db, _prepared(monkeypatch, tds_exchange_rate="85", tds_exchange_rate_date="2026-04-04"))
    assert done.returncode == 0, done.stderr
    paid = book._payment(db, "VPMT-2627-0001")
    tax = 10_000_00 * 85 * 208 // 1000
    assert (paid["tds_paise"], paid["tds_base_txn"], paid["tds_section"], float(paid["tds_exchange_rate"]), paid["tds_exchange_rate_date"]) == (
        tax, 10_000_00, "195", 85.0, "2026-04-04")
    # The tax's rate is above the bank's, so the base is more in rupees than what was paid: held in dollars, which the older rule refused.
    assert paid["tds_base_paise"] == 8_50_000_00 > paid["amount_paise"] == 7_920_00 * 84 + tax == paid["unallocated_paise"]
    lines = book._json(db, "SELECT json_agg(json_build_object('a', l.account_id, 'dr', debit_paise, 'cr', credit_paise, 'fdr', txn_debit, 'fcr', txn_credit, "
                           f"'rate', exchange_rate) ORDER BY line_order)::text FROM journal_lines l WHERE journal_entry_id = '{paid['journal_entry_id']}'")
    assert [(l["a"], l["dr"], l["cr"], l["fdr"], l["fcr"], float(l["rate"])) for l in lines] == [
        (book.AP_ACC, paid["amount_paise"], 0, 10_000_00, 0, 84.0), (book.BANK_ACC, 0, 7_920_00 * 84, 0, 7_920_00, 84.0),
        (book.TDS_ACC, 0, tax, 0, 2_080_00, 85.0)]


def test_an_advance_at_the_payments_own_rate_is_stored_too(db, monkeypatch):  # noqa: F811
    done = book._settle(db, _prepared(monkeypatch, amount_paise=333_33, exchange_rate="83.4567"))
    assert done.returncode == 0, done.stderr
    paid = book._payment(db, "VPMT-2627-0001")
    assert paid["tds_exchange_rate"] is None and paid["tds_base_txn"] == 333_33 and paid["tds_paise"] > 0


@pytest.mark.parametrize("change, rule", [
    ({"tds_base_txn": 10_000_01}, "purchase_payments_tds_within_the_payment"),
    ({"tds_base_txn": None}, "purchase_payments_tds_within_the_payment"),
    ({"tds_exchange_rate_date": None}, "purchase_payments_tds_rate_is_dated_and_foreign"),
    ({"tds_exchange_rate": 0}, "purchase_payments_tds_rate_is_dated_and_foreign"),
])
def test_a_figure_that_cannot_be_true_is_refused_whole(db, monkeypatch, change, rule):  # noqa: F811
    call = _prepared(monkeypatch, tds_exchange_rate="85", tds_exchange_rate_date="2026-04-04")
    call["payment"].update(change)
    before = book._counts(db)
    done = book._settle(db, call)
    assert done.returncode != 0 and rule in done.stderr
    assert book._counts(db) == before


def test_a_rupee_payment_is_held_as_it_was(db):  # noqa: F811
    assert book._settle(db, book._rupee("P-1", 1000_00, [], tds=100_00, extra={"tds_base_paise": 1000_00, "tds_section": "195"})).returncode == 0
    for extra in ({"tds_base_paise": 5000_00}, {"tds_base_paise": 1000_00, "tds_base_txn": 5}):
        call = book._rupee("P-2", 1000_00, [], tds=100_00)
        call["payment"].update(extra)
        done = book._settle(db, call)
        assert "purchase_payments_tds_within_the_payment" in done.stderr


def test_a_bill_takes_no_more_of_an_advance_than_it_is_for_and_only_in_its_own_currency(db):  # noqa: F811
    def take(bill, minor):
        return book._run(db, f"UPDATE purchase_bills SET txn_taxable = 100000, tds_advance_adjusted_txn = {minor} WHERE id = '{bill}'")
    assert take(book.B_USD, 100000).returncode == 0
    for bill, minor in ((book.B_USD, 100001), (book.B_USD, 0), (book.B_INR, 10)):
        assert "purchase_bills_advance_in_its_currency_is_within_the_bill" in take(bill, minor).stderr


def test_it_runs_twice_and_its_rollback_keeps_the_tax_and_loses_the_rate(db, monkeypatch):  # noqa: F811
    assert book._settle(db, _prepared(monkeypatch, tds_exchange_rate="85", tds_exchange_rate_date="2026-04-04")).returncode == 0
    assert book._file(db, MIGRATION).returncode == 0
    back = book._file(db, ROLLBACK)
    assert back.returncode == 0, back.stderr
    paid = book._payment(db, "VPMT-2627-0001")
    assert paid["tds_paise"] > 0 and "tds_exchange_rate" not in paid and "tds_base_txn" not in paid
    again = book._file(db, MIGRATION)
    assert again.returncode != 0 and "purchase_payments_tds_within_the_payment" in again.stderr, (
        "a payment whose dollars were lost cannot pass the new rule, and the migration says so rather than storing it")
