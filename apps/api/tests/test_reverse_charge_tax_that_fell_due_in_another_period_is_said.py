"""POST-A-887: a reverse-charge bill whose tax fell due before the month it is dated in is named on the GSTR-3B, with the day and the reason.

CGST Act s.12(3) puts the tax on goods on the earliest of their receipt, the payment and the day after thirty days from the supplier's invoice; s.13(3)
the tax on services on the earlier of the payment and the day after sixty days, or the client's own invoice where it issues one. The return declares the
bill in the month it is dated in, so a bill paid for in an earlier month was declared late and nothing said so.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.gst import rcm_time_of_supply as rule

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT, GSTIN = "FIRM-T", "CLI", "27AAAAA0000A1Z2"

JUN, JUL = date(2026, 6, 25), date(2026, 7, 5)


def _p(**over) -> rule.Purchase:
    return rule.Purchase(**{"bill_id": "B", "bill_no": "B-1", "supplier": "Acme", "bill_date": JUL, "kind": None, "total_paise": 100, **over})


# ── the rule, against the texts ──────────────────────────────────────────────

def test_the_limbs_are_the_acts():
    act = " ".join((SOURCES / "gst-acts" / "cgst-act-2017-consolidated-to-2022-09-28.txt").read_text().split())
    assert "(a) the date of the receipt of goods; or (b) the date of payment as entered in the books of account of the recipient" in act
    assert "(b) the date immediately following sixty days from the date of issue of invoice" in act
    amended = " ".join((SOURCES / "income-tax" / "finance-no-2-act-2024.txt").read_text().split())
    assert "“(c) the date of issue of invoice by the recipient, in cases where invoice is to be issued by the recipient:”" in amended
    in_force = " ".join((SOURCES / "gst-notifications" / "17-2024-central-tax.txt").read_text().split())
    assert "1st day of November, 2024, as the date on which the provisions of sections 114 to 117" in in_force
    assert rule.OWN_INVOICE_COUNTS_FROM == date(2024, 11, 1)


@pytest.mark.parametrize("kind", [rule.GOODS, rule.SERVICES, None])
def test_a_payment_before_the_bill_brings_the_tax_forward_whatever_was_bought(kind):
    due = rule.fell_due(_p(kind=kind, payments=((JUL, 40), (JUN, 60))))
    assert (due.on, due.because, due.paid_paise) == (JUN, rule.PAID, 60)


def test_goods_that_came_in_first_count_for_goods_alone():
    assert rule.fell_due(_p(kind=rule.GOODS, received_on=JUN)).because == rule.RECEIVED
    assert rule.fell_due(_p(kind=rule.SERVICES, received_on=JUN)) is None
    assert rule.fell_due(_p(kind=None, received_on=JUN)) is None


def test_the_clients_own_invoice_counts_for_services_and_from_november_2024():
    assert rule.fell_due(_p(kind=rule.SERVICES, own_invoice_on=JUN)).because == rule.OWN_INVOICE
    assert rule.fell_due(_p(kind=rule.GOODS, own_invoice_on=JUN)) is None
    before = _p(kind=rule.SERVICES, bill_date=date(2024, 11, 5), own_invoice_on=date(2024, 10, 31))
    assert rule.fell_due(before) is None


def test_a_bill_paid_on_or_after_its_own_date_says_nothing():
    assert rule.fell_due(_p(payments=((JUL, 100),))) is None
    assert rule.fell_due(_p(payments=((date(2026, 9, 30), 100),), kind=rule.GOODS, received_on=JUL)) is None
    assert rule.fell_due(_p()) is None


# ── the return, from the books ───────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    import services.gst_return_service as grs
    from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
    d = FakeDB()
    wire_e2e(monkeypatch, d, [grs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "financial_year_start": "2026-04-01", "state_code": "27"})
    d.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": CLIENT, "name": "Ravi Transport", "vendor_name": "Ravi Transport", "state_code": "27"})
    seed_standard_coa(d, FIRM, CLIENT)
    return d


def _bill(db, no, on, *, rcm=True, hsn=("996511",), order=None, status="received", opening=False):
    db.seed("purchase_bills", {
        "id": no, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VEND", "bill_no": no, "bill_date": on, "status": status,
        "taxable_amount_paise": 1_00_000, "cgst_paise": 2_500, "sgst_paise": 2_500, "igst_paise": 0, "cess_paise": 0, "total_paise": 1_00_000,
        "net_payable_paise": 1_00_000, "is_reverse_charge": rcm, "is_opening": opening, "purchase_order_id": order, "deleted_at": None})
    for i, code in enumerate(hsn):
        db.seed("purchase_bill_lines", {"id": f"{no}-{i}", "bill_id": no, "hsn_sac": code, "cess_paise": 0})


def _paid(db, no, bill, on, paise, *, reversed_=False, by_allocation=False):
    db.seed("purchase_payments", {
        "id": no, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VEND", "purchase_bill_id": None if by_allocation else bill,
        "payment_date": on, "amount_paise": paise, "is_reversed": reversed_})
    if by_allocation:
        db.seed("purchase_payment_allocations", {"id": f"{no}-a", "purchase_payment_id": no, "purchase_bill_id": bill, "allocated_paise": paise,
                                                 "is_voided": reversed_})


def _timing(db, period):
    from services.gst_return_service import gstr3b_from_books
    return gstr3b_from_books(db, FIRM, CLIENT, period, GSTIN)["reverse_charge_timing"]


@pytest.mark.parametrize("by_allocation", [False, True])
def test_a_bill_paid_for_in_june_and_dated_in_july_is_named_on_both_returns(db, by_allocation):
    _bill(db, "B1", "2026-07-05")
    _paid(db, "P1", "B1", "2026-06-25", 1_00_000, by_allocation=by_allocation)
    july, june = _timing(db, "072026"), _timing(db, "062026")
    (row,) = july["due_earlier"]
    assert (row["bill_no"], row["fell_due_on"], row["section"], row["tax_paise"]) == ("B1", "2026-06-25", "s.13(3)", 5_000)
    assert row["why"] == "it was paid for that day" and july["due_here"] == [] and "receipt note" in july["not_seen"]
    assert [r["bill_no"] for r in june["due_here"]] == ["B1"] and june["due_earlier"] == []


def test_a_part_payment_is_called_one_and_no_share_of_the_tax_is_claimed(db):
    _bill(db, "B1", "2026-07-05")
    _paid(db, "P1", "B1", "2026-06-25", 40_000)
    (row,) = _timing(db, "072026")["due_earlier"]
    assert row["why"].startswith("₹400.00 of it was paid that day, a part of the bill") and "does not say how much" in row["why"]


def test_what_is_not_reverse_charge_not_live_reversed_or_carried_over_is_left_out(db):
    _bill(db, "ORDINARY", "2026-07-05", rcm=False)
    _bill(db, "UNDONE", "2026-07-05")
    _bill(db, "OPENING", "2026-07-05", opening=True)
    _bill(db, "ONTIME", "2026-07-05")
    for i, bill in enumerate(("ORDINARY", "UNDONE", "OPENING")):
        _paid(db, f"P{i}", bill, "2026-06-25", 1_00_000, reversed_=bill == "UNDONE")
    _paid(db, "P9", "ONTIME", "2026-07-02", 1_00_000)
    july, june = _timing(db, "072026"), _timing(db, "062026")
    assert july["due_earlier"] == july["due_here"] == [] == june["due_here"] == june["due_earlier"], (july, june)


def test_goods_received_in_june_against_the_order_the_bill_is_the_only_one_of(db):
    db.seed("goods_receipt_notes", {"id": "G1", "firm_id": FIRM, "client_id": CLIENT, "order_id": "PO1", "received_on": "2026-06-20", "status": "recorded"})
    db.seed("goods_receipt_notes", {"id": "G0", "firm_id": FIRM, "client_id": CLIENT, "order_id": "PO1", "received_on": "2026-06-01", "status": "cancelled"})
    _bill(db, "B1", "2026-07-05", hsn=("0801",), order="PO1")
    (row,) = _timing(db, "072026")["due_earlier"]
    assert (row["fell_due_on"], row["because"], row["section"]) == ("2026-06-20", rule.RECEIVED, "s.12(3)")
    _bill(db, "B2", "2026-07-09", hsn=("0801",), order="PO1")
    assert _timing(db, "072026")["due_earlier"] == [], "with two bills on the order, a receipt note does not say whose goods it brought"


def test_a_client_with_no_reverse_charge_bill_is_told_nothing(db):
    _bill(db, "B1", "2026-07-05", rcm=False)
    assert _timing(db, "072026") == {"due_earlier": [], "due_here": [], "not_seen": None}
