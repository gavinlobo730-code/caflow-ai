"""An ageing for an earlier day is what was open at the end of that day (POST-A-983, migration 1017).

Run over a real Postgres on the bench of migration 955. Its `_owed` holds the new functions to the ledger on every day it is asked about: the control account, the opening
position, the printed statement and now the open documents less the credits against none, and the double's twin of the function document by document. The files of migrations 955,
1006, 1007, 1009 and 1016 ask it over every way a balance moves. Here is what the reports make of it.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import (
    INVOICE, INVOICE_2, _apply, _owed, _pay, _receive, live)  # noqa: F401  (live is the bench)

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

ITS_CLIENTS = {book.FIRM: [book.CLIENT]}
STEM = Path(__file__).resolve().parents[1] / "migrations" / "1017_an_ageing_stands_as_it_stood_on_the_day_asked_for"
THREE = ("documents_open_on(uuid, uuid, text, date)", "credits_open_on(uuid, uuid, text, date)", "open_on_a_day(uuid, uuid, text, date)")


def _note(live, day, table):  # noqa: F811
    """What the note comes to, with what it owes a supplier nobody has classified, which it names beside its rows."""
    said = book._json(live.dsn, f"SELECT public.schedule_iii_ageing('{book.FIRM}', '{book.CLIENT}', '{day}')::text")[table]
    return said["total_paise"] + said.get("unclassified_paise", 0)


def _ageing(live, kind, day):  # noqa: F811
    from services.customer_statement_service import customer_statement_service
    from services.vendor_statement_service import vendor_statement_service
    if kind == "payment":
        return vendor_statement_service.ap_aging(live.fresh().twin, book.FIRM, book.CLIENT, day)
    return customer_statement_service.ar_aging(live.fresh().twin, book.FIRM, book.CLIENT, day)


def _both_paid_in_full(live):  # noqa: F811
    """An advance of 10 April put against the two invoices on 2 May, so neither is open today."""
    received = _receive(live, amount=1_500_00, rate="82")["id"]
    _apply(live, "receipt", received, [(INVOICE, 1_000_00), (INVOICE_2, 500_00)], "2026-05-02")
    return received


def test_an_invoice_paid_since_is_in_the_note_and_in_the_ageing_of_the_day_it_was_open(live):  # noqa: F811
    _both_paid_in_full(live)
    assert [_note(live, day, "receivables") for day in ("2026-04-19", "2026-04-20", "2026-04-30", "2026-05-02")] == [0, 82_000_00, 82_000_00 + 41_000_00, 0]
    april, may = _ageing(live, "receipt", "2026-04-30"), _ageing(live, "receipt", "2026-05-02")
    assert (april["total_outstanding_paise"], april["total_advances_paise"], april["net_receivable_paise"]) == (1_23_000_00, 1_23_000_00, 0)
    assert {(r["invoice_no"], r["outstanding_foreign_minor"], r["days_overdue"]) for r in april["invoices"]} == {("EXP-1", 1_000_00, 10), ("EXP-2", 500_00, 5)}
    assert [(a["unapplied_paise"], a["unapplied_foreign_minor"]) for a in april["advances"]] == [(1_23_000_00, 1_500_00)]
    assert may["invoices"] == [] and may["advances"] == []


def test_the_ageing_comes_to_the_ledger_on_every_day(live):  # noqa: F811
    received = _both_paid_in_full(live)
    live.reversal.reverse_receipt(live.fresh().twin, book.FIRM, received, "2026-05-20", created_by=book.USER)
    for day in ("2026-04-10", "2026-04-20", "2026-04-30", "2026-05-02", "2026-05-19", "2026-05-20", "2026-05-31"):
        assert _ageing(live, "receipt", day)["net_receivable_paise"] == _owed(live, "receipt", day), day


def test_the_foreign_balances_of_a_period_end_are_those_open_that_day_whatever_was_paid_since(live):  # noqa: F811
    """AS 11 paragraph 11(a): a foreign-currency monetary item is reported at the closing rate at each balance sheet date. A year-end is restated months after it."""
    from services.fx_reporting_service import FXReportingService
    from services.fx_revaluation_service import FXRevaluationService
    _both_paid_in_full(live)
    twin, asked = live.fresh().twin, (book.FIRM, book.CLIENT)
    assert sorted(FXRevaluationService()._open_receivables(twin, *asked, "2026-04-30")) == [("USD", 500_00, 41_000_00), ("USD", 1_000_00, 82_000_00)]
    assert FXRevaluationService()._open_receivables(twin, *asked, "2026-05-02") == []
    assert sorted(r["foreign_outstanding_minor"] for r in FXReportingService()._open_foreign_invoices(twin, *asked, "2026-04-30")) == [500_00, 1_000_00]
    paid = _pay(live)["id"]
    _apply(live, "payment", paid, [(book.B_USD, 1_000_00)], "2026-05-02")
    twin = live.fresh().twin
    assert FXRevaluationService()._open_payables(twin, *asked, "2026-04-30") == [("USD", 1_000_00, 80_000_00)]
    assert [r["foreign_outstanding_minor"] for r in FXReportingService()._open_foreign_bills(twin, *asked, "2026-04-30")] == [1_000_00]
    assert FXRevaluationService()._open_payables(twin, *asked, "2026-05-02") == []


def test_the_two_parts_of_trade_payables_count_a_bill_cancelled_after_the_day(live):  # noqa: F811
    from services.phase2_journal_service import phase2_journal_service
    entry = book._scalar(live.dsn, "SELECT id FROM journal_entries WHERE reference_no = 'USD-1'")
    book._run(live.dsn, f"UPDATE purchase_bills SET journal_entry_id = '{entry}' WHERE id = '{book.B_USD}'")
    phase2_journal_service.reverse_entry(live.fresh().twin, book.FIRM, entry, "2026-05-09", narration="Cancelled", created_by=book.USER)
    assert book._run(live.dsn, f"UPDATE purchase_bills SET status = 'cancelled' WHERE id = '{book.B_USD}'").returncode == 0

    def said():
        days = book._json(live.dsn, f"SELECT public.trade_payables_by_supplier_class('{book.FIRM}', '{book.CLIENT}', ARRAY['2026-05-08','2026-05-09']::date[])::text")
        return [sum(days[d][k] for k in ("msme_paise", "others_paise", "unclassified_paise")) for d in ("2026-05-08", "2026-05-09")]
    assert said() == [81_000_00, 1_000_00]                                    # and one other supplier's 1,000
    assert [_note(live, d, "payables") for d in ("2026-05-08", "2026-05-09")] == [81_000_00, 1_000_00]


def test_the_functions_are_the_servers_alone_and_the_rollback_gives_todays_figures_back(live):  # noqa: F811
    for role, may in (("anon", "f"), ("authenticated", "f"), ("service_role", "t")):
        for function in THREE:
            assert book._scalar(live.dsn, f"SELECT has_function_privilege('{role}', 'public.{function}', 'EXECUTE')") == may, (role, function)
    assert book._scalar(live.dsn, "SELECT has_function_privilege('authenticated', 'public.schedule_iii_ageing(uuid, uuid, date)', 'EXECUTE')") == "t"
    _both_paid_in_full(live)
    now = _note(live, "2026-04-30", "receivables")
    assert book._file(live.dsn, Path(f"{STEM}_rollback.sql")).returncode == 0
    assert _note(live, "2026-04-30", "receivables") == 0 != now               # the negative control: what the note said before this migration
    assert book._scalar(live.dsn, "SELECT to_regproc('public.open_on_a_day') IS NULL") == "t"
    assert book._file(live.dsn, Path(f"{STEM}.sql")).returncode == 0 and _note(live, "2026-04-30", "receivables") == now
