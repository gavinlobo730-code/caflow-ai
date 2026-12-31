"""The AS 18 note is of one financial year (POST-A-984).

It added up every invoice and bill the client ever had with the party and printed what is owed today beside it, under no year at all. AS 18 paragraph 23 asks for the volume of
the transactions during the existence of the relationship and for what is outstanding at the balance sheet date, and paragraph 10.1 for who was related at any time in the period.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.related_party import disclosure as rule
from services import related_party_service as service
from tests.e2e_harness import FakeDB

FIRM, CLIENT, PAN = "F", "C", "AAAPD1234A"
RS = 100


@pytest.fixture()
def books(monkeypatch):
    """A director who is both a customer and a supplier: something in each of three years, and a payment after the year ended."""
    db = FakeDB()
    monkeypatch.setattr("core.supabase_client.get_service_supabase", lambda: db)
    for module in (service, rule):
        monkeypatch.setattr(module, "ist_today", lambda: date(2026, 12, 31))
    monkeypatch.setattr(service, "ist_fy_label", lambda: "2026-27")

    def add(table, **row):
        return db.seed(table, {"firm_id": FIRM, "client_id": CLIENT, **row})
    add("clients", id=CLIENT)
    add("entities", id="E", full_name="D. Rao", pan=PAN)
    add("customers", id="CU", name="D. Rao", pan=PAN, opening_balance_paise=0)
    add("vendors", id="VE", name="D. Rao", pan=PAN, opening_balance_paise=0, residential_status="resident")
    for i, (day, rupees, paid) in enumerate((("2025-03-31", 10, 10), ("2025-04-01", 20, 0), ("2025-10-15", 30, 30), ("2026-04-01", 40, 0))):
        add("client_sales_invoices", id=f"I{i}", customer_id="CU", invoice_no=f"S{i}", invoice_date=day, total_paise=rupees * RS, paid_paise=paid * RS, status="paid" if paid else "issued")
        add("purchase_bills", id=f"B{i}", vendor_id="VE", bill_no=f"P{i}", bill_date=day, total_paise=rupees * RS, net_payable_paise=rupees * RS - 2 * RS, tds_paise=2 * RS,
            paid_paise=0, status="received")
    add("receipts", id="R0", customer_id="CU", receipt_no="R0", receipt_date="2025-03-31", amount_paise=10 * RS, unallocated_paise=0)
    add("receipts", id="R2", customer_id="CU", receipt_no="R2", receipt_date="2026-05-10", amount_paise=30 * RS, unallocated_paise=0)     # paid after the year ended
    for i, rupees in ((0, 10), (2, 30)):
        db.seed("receipt_allocations", {"receipt_id": f"R{i}", "sales_invoice_id": f"I{i}", "allocated_paise": rupees * RS})
    db.add = add
    return db


def _note(db, year=None):
    return service.as_payload(service.RelatedPartyService(db).disclosure(FIRM, CLIENT, year))


def _figures(note):
    [party] = [p for p in note["parties"] if p["standing"] == "included"]
    return tuple(party["dealings"][k] // RS for k in ("sales_paise", "purchases_paise", "receivable_paise", "payable_paise"))


def test_each_year_says_its_own_sales_and_purchases_and_what_stood_on_its_last_day(books):
    books.add("entity_roles", entity_id="E", role="Director")
    last = _note(books, "2025-26")
    # Sales 20 + 30; purchases the same, as billed and not less the tax deducted; the 30 paid in May was still owed on 31 March; three bills less 2 of tax each.
    assert (last["financial_year"], last["as_at"], _figures(last)) == ("2025-26", "2026-03-31", (50, 50, 50, 10 + 20 + 30 - 6))
    this = _note(books)
    assert (this["financial_year"], this["as_at"], _figures(this)) == ("2026-27", "2026-12-31", (40, 40, 60, 100 - 8))
    assert _figures(_note(books, "2024-25")) == (10, 10, 0, 8)


def test_only_the_days_they_were_a_related_party_count_and_two_roles_count_a_day_once(books):
    books.add("entity_roles", entity_id="E", role="Director", effective_from="2025-09-01")
    assert _figures(_note(books, "2025-26"))[:2] == (30, 30)
    books.add("entity_roles", entity_id="E", role="Shareholder", ownership_percent=40, effective_from="2025-04-01", effective_to="2025-12-31")
    parties = [p["dealings"]["sales_paise"] // RS for p in _note(books, "2025-26")["parties"]]
    assert parties == [50, 50]


def test_somebody_who_left_before_the_year_is_named_and_is_not_in_it(books):
    books.add("entity_roles", entity_id="E", role="Director", effective_to="2025-03-31")
    note = _note(books, "2025-26")
    assert note["included_count"] == 0 and note["disclosure_required"] is False
    assert any("D. Rao. Recorded as Director until 31 Mar 2025, before it began" in g for g in note["gaps"]), note["gaps"]
    assert _note(books, "2024-25")["included_count"] == 1


def test_an_advance_is_on_the_side_it_is_owed(books):
    books.add("entity_roles", entity_id="E", role="Director")
    books.add("purchase_payments", id="A1", vendor_id="VE", payment_no="V1", payment_date="2026-03-20", amount_paise=100 * RS, unallocated_paise=100 * RS)
    assert _figures(_note(books, "2025-26"))[2:] == (50 + 46, 0)               # 54 owed to them, 100 paid ahead: they owe 46


@pytest.mark.parametrize("held,wanted", [
    ((None, None), ("2025-04-01", "2026-03-31")), (("2025-06-01", None), ("2025-06-01", "2026-03-31")), ((None, "2025-06-01"), ("2025-04-01", "2025-06-01")),
    (("2026-04-01", None), None), ((None, "2025-03-31"), None), (("2026-03-31", "2027-01-01"), ("2026-03-31", "2026-03-31"))])
def test_the_days_of_a_year_a_role_was_held(held, wanted):
    got = rule.days_related(*held, date(2025, 4, 1), date(2026, 3, 31))
    assert (got and tuple(d.isoformat() for d in got)) == wanted
