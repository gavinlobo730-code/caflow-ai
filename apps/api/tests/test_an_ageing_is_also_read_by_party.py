"""The receivables and payables ageing are also read one line per customer or supplier (POST-A-707, "Shape this report").

A party's line adds up that party's open documents in the same buckets the report uses, so the lines always add up to the
report's own bucket totals; the order is one order; a document with no party is a line of its own, never dropped.
"""
from __future__ import annotations

import pytest

from domain.reporting.party_ageing import by_party
from domain.reporting.party_advances import BUCKET_KEYS
from services.vendor_statement_service import vendor_statement_service
from tests.test_an_advance_is_on_the_ageing_report import FIRM, _received_bill, _setup


def _row(pid, name, bucket, amount):
    return {"customer_id": pid, "customer_name": name, "aging_bucket": bucket, "outstanding_paise": amount}


def test_each_partys_documents_are_one_line_in_the_same_buckets():
    rows = [_row("C1", "Acme", "0-30", 100), _row("C2", "Beta", "90+", 500), _row("C1", "Acme", "90+", 50),
            _row(None, None, "not_due", 7)]
    lines = by_party(rows, id_key="customer_id", name_key="customer_name")
    assert [(l["party_id"], l["total_paise"], l["documents"]) for l in lines] == [("C2", 500, 1), ("C1", 150, 2), (None, 7, 1)]
    acme = lines[1]
    assert acme["buckets"] == {"not_due": 0, "0-30": 100, "31-60": 0, "61-90": 0, "90+": 50}


def test_the_lines_add_up_to_the_reports_own_buckets():
    rows = [_row(f"C{i % 4}", f"N{i % 4}", BUCKET_KEYS[i % 5], 10 * i + 1) for i in range(40)]
    lines = by_party(rows, id_key="customer_id", name_key="customer_name")
    for k in BUCKET_KEYS:
        assert sum(l["buckets"][k] for l in lines) == sum(r["outstanding_paise"] for r in rows if r["aging_bucket"] == k)


def test_equal_totals_are_ordered_by_name_then_id():
    rows = [_row("C9", "beta", "0-30", 5), _row("C1", "Alpha", "0-30", 5), _row("C0", "alpha", "0-30", 5)]
    assert [l["party_id"] for l in by_party(rows, id_key="customer_id", name_key="customer_name")] == ["C0", "C1", "C9"]


def test_a_bucket_the_report_does_not_have_is_refused():
    with pytest.raises(ValueError):
        by_party([_row("C1", "A", "120+", 1)], id_key="customer_id", name_key="customer_name")


def test_the_payables_ageing_carries_its_suppliers_lines(monkeypatch):
    db = _setup(monkeypatch)
    _, net = _received_bill(db, "B1")
    _, net2 = _received_bill(db, "B2", rate=50_000)
    ag = vendor_statement_service.ap_aging(db, FIRM, "CLI", as_of="2025-06-15")
    (line,) = ag["by_vendor"]
    assert line["party_id"] == "VEND1" and line["party_name"] == "Supplier"
    assert line["documents"] == 2 and line["total_paise"] == net + net2 == ag["total_outstanding_paise"]
    assert line["buckets"] == ag["buckets"]


def test_a_document_with_no_due_date_is_counted_from_its_own_date_and_the_report_says_so(monkeypatch):
    """"Up to 30 days late" was said of a bill nobody had agreed a due date for. The notes to Schedule III count it from the date of the transaction, and the
    reader is told that is what the days are (POST-A-998)."""
    from domain.practice import month_summary
    from domain.reporting.party_ageing import counted_from_its_own_date
    db = _setup(monkeypatch)
    _received_bill(db, "B1")
    for bill in db.rows("purchase_bills"):
        bill["due_date"] = None
    ag = vendor_statement_service.ap_aging(db, FIRM, "CLI", as_of="2025-06-15")
    assert [b["no_due_date"] for b in ag["bills"]] == [True]
    assert ag["no_due_date_note"] == "1 bill here has no due date. Its days are counted from the date of the bill, so they say how old it is and not how late."
    assert counted_from_its_own_date([{"no_due_date": False}], payable=False) is None
    said = counted_from_its_own_date([{"no_due_date": True}] * 2, payable=False)
    assert said.startswith("2 invoices here have no due date.")
    from datetime import date
    assert month_summary.receivables({"buckets": {}, "total_outstanding_paise": 5, "no_due_date_note": said}, date(2026, 12, 31))["note"] == said
