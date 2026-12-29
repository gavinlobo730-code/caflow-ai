"""Goods lost give back the credit taken on those goods, bill by bill and head by head (POST-B-223, CGST Act s.17(5)(h)).

WHAT WAS WRONG
    The credit was worked at the rate the item is sold at today and split between central and State tax unless somebody said otherwise. Goods bought at 28% before 22-09-2025 and sold at
    18% now gave back too little, and goods bought from another State were declared under the wrong heads.

WHAT IS PROVEN HERE
    * the units on hand are followed through purchases, sales, returns and cancellations to the bill each came on;
    * the oldest are proposed, a person may say otherwise, and what cannot be is refused in words;
    * the entry, the return's register and the record of the bills agree, on both doors;
    * goods that came on no bill are worked at the rate as before, and said to be; blocked tax was never credit; an import's tax is read from its Bill of Entry.
"""
from __future__ import annotations

from decimal import Decimal as D

import pytest
from fastapi import HTTPException

import routers.inventory as route
import services.itc_register_service as reg
from domain import inventory_service as inv
from domain.inventory import write_off_credit as woc
from models.inventory import StockAdjustmentIn, UnitsOnBill, WriteOffCreditIn
from services import write_off_credit_service as svc
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT, ITEM = "FIRM-A", "CLI", "item-1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@x.test"}


# ── whose units are they ─────────────────────────────────────────────────────

def _m(n, qty, kind="purchase", bill=None):
    return {"id": f"m{n}", "quantity_delta": qty, "movement_type": kind, "of_bill": bill}


@pytest.mark.parametrize("rows,left", [
    ([_m(1, 10, bill="A"), _m(2, 5, bill="B"), _m(3, -12, "sale")], [("B", D(3))]),
    ([_m(1, 10, bill="A"), _m(2, 5, bill="B"), _m(3, -5, "purchase_reversal", "B")], [("A", D(10))]),
    ([_m(1, 10, bill="A"), _m(2, 5, bill="B"), _m(3, -2, "purchase_return", "B"), _m(4, -1, "sale")], [("A", D(9)), ("B", D(3))]),
    ([_m(1, 4, "opening"), _m(2, 5, bill="B")], [(None, D(4)), ("B", D(5))]),
    ([_m(1, 4, bill="A"), _m(2, 5, bill="B"), _m(3, -6, "sale"), _m(4, 3, "sale_return")], [("A", D(1)), ("B", D(2)), ("B", D(3))]),
    ([_m(1, -3, "sale"), _m(2, 5, bill="B")], [("B", D(2))]),
])
def test_the_units_on_hand_are_followed_to_their_bills(rows, left):
    assert woc.units_by_bill(rows) == left


def test_a_write_off_that_named_its_bill_took_that_bills_units():
    rows = [_m(1, 10, bill="A"), _m(2, 5, bill="B"), _m(3, -4, "adjustment")]
    assert woc.units_by_bill(rows, named={"m3": {"B": D(4)}}) == [("A", D(10)), ("B", D(1))]


BILL = woc.ItemOnBill("A", "A-1", "2026-04-01", D(3), {"igst_paise": 1000, "cess_paise": 10}, D(1))


@pytest.mark.parametrize("named,said", [({"Z": D(1)}, "did not bring this item"), ({"A": D(0)}, "say how many"), ({"A": D(3)}, "and 1 are already written off. 3 cannot"), ({"A": D(2)}, "more than the 1.5 units")])
def test_what_cannot_be_is_refused_in_words(named, said):
    assert said in woc.problem_with(named, {"A": BILL}, D("1.5"))


def test_a_share_is_the_bills_own_credit_and_the_rest_is_at_a_rate():
    out = woc.worked({"A": D(1)}, {"A": BILL}, quantity=D(2), value_paise=1001, rate_bps=1800, is_interstate=False)
    assert out.portions[0][2] == {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 333, "cess_paise": 3}
    assert out.rate_heads == {"cgst_paise": 45, "sgst_paise": 45, "igst_paise": 0, "cess_paise": 0} and out.total_paise == 426
    assert "bill A-1 (1 units)" in woc.said(out, is_interstate=False)[0] and "APPROXIMATED at the item's own rate of 18%" in woc.said(out, is_interstate=False)[1]


# ── the two doors ────────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [route])
    monkeypatch.setattr(route, "_USE_MOCK", False)
    monkeypatch.setattr(svc, "privileged_for", lambda x: x)
    monkeypatch.setattr(route, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(route.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(route.period_lock_service, "assert_open", lambda *a, **k: None)
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM})
    seed_standard_coa(d, FIRM, CLIENT)
    d.seed("chart_of_accounts", {"id": "acc-woff", "firm_id": FIRM, "client_id": CLIENT, "account_code": "5900", "account_name": "Stock Write-off Expense", "account_type": "Expense",
                                 "is_active": True})
    d.seed("chart_of_accounts", {"id": "acc-inv", "firm_id": FIRM, "client_id": CLIENT, "account_code": "1400", "account_name": "Inventory", "account_type": "Asset",
                                 "system_account_key": "inventory", "is_active": True})
    d.seed("service_catalogue", {"id": ITEM, "firm_id": FIRM, "client_id": CLIENT, "kind": "good", "name": "Widget", "gst_rate_bps": 1800, "stock_version": 0})
    return d


def _bill(db, bill_id, units, day, *, eligible=True, **tax):
    db.seed("purchase_bills", {"id": bill_id, "firm_id": FIRM, "client_id": CLIENT, "bill_no": f"No-{bill_id}", "bill_date": day, "status": "received", "txn_currency": "INR"})
    db.seed("purchase_bill_lines", {"id": f"L{bill_id}", "bill_id": bill_id, "service_catalogue_id": ITEM, "quantity": units, "taxable_amount_paise": units * 10_000, "itc_eligible": eligible,
                                    "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0, **tax})
    inv.record_stock_in(db, firm_id=FIRM, client_id=CLIENT, service_catalogue_id=ITEM, movement_date=day, quantity=units, total_cost_paise=units * 10_000, movement_type="purchase",
                        source_type="purchase_bill", source_id=bill_id)


def _two_bills(db):
    _bill(db, "A", 10, "2025-08-01", igst_paise=28_000)                          # 28%, from another State
    _bill(db, "B", 10, "2026-05-01", cgst_paise=9_000, sgst_paise=9_000)          # 18%, from this State


def _adjust(quantity, bills=None, **over):
    return route.adjust_stock(ITEM, StockAdjustmentIn(client_id=CLIENT, adjustment_date="2026-06-15", quantity=quantity, direction="decrease", reason="damage", reverse_itc=True,
                                                      bills=bills, **over), current_user=USER)


def _declared(db):
    row = reg.for_period(db, FIRM, CLIENT, "062026")["permanent_reversals"][0]
    return {h: row[h] for h in woc.HEADS}, row


def test_the_oldest_units_give_back_what_their_own_bill_carried(db):
    _two_bills(db)
    assert _adjust(12)["success"]
    heads, row = _declared(db)
    assert heads == {"igst_paise": 28_000, "cgst_paise": 1_800, "sgst_paise": 1_800, "cess_paise": 0}
    assert "bill No-A (10 units), bill No-B (2 units)" in row["notes"] and "APPROXIMATED" not in row["notes"] and row.get("purchase_bill_id") is None
    lines = [ln for ln in db.rows("journal_lines")]
    assert sum(ln["debit_paise"] for ln in lines) == sum(ln["credit_paise"] for ln in lines) == 12 * 10_000 + 31_600
    assert [(r["purchase_bill_id"], D(r["quantity"])) for r in db.rows("stock_write_off_credits")] == [("A", D(10)), ("B", D(2))]


def test_a_person_may_say_which_bill_and_the_next_write_off_knows(db):
    _two_bills(db)
    _adjust(4, bills=[UnitsOnBill(bill_id="B", quantity=4)])
    heads, row = _declared(db)
    assert heads["cgst_paise"] == heads["sgst_paise"] == 3_600 and heads["igst_paise"] == 0 and row["purchase_bill_id"] == "B"
    seen = route.write_off_credit(ITEM, WriteOffCreditIn(client_id=CLIENT, quantity=12), current_user=USER)["data"]
    assert [(b["bill_id"], b["on_hand"], b["quantity"]) for b in seen["bills"]] == [("A", "10", "10"), ("B", "6", "2")]
    with pytest.raises(HTTPException) as e:
        _adjust(7, bills=[UnitsOnBill(bill_id="B", quantity=7)])
    assert e.value.status_code == 422 and "4 are already written off" in e.value.detail and len(db.rows("stock_write_off_credits")) == 1


def test_goods_on_no_bill_are_worked_at_the_rate_and_said_to_be(db):
    inv.record_stock_in(db, firm_id=FIRM, client_id=CLIENT, service_catalogue_id=ITEM, movement_date="2026-04-01", quantity=5, total_cost_paise=50_000, movement_type="opening")
    _adjust(5, itc_reversal_is_interstate=True)
    heads, row = _declared(db)
    assert heads["igst_paise"] == 9_000 and "5 units came on no bill recorded here" in row["notes"] and "IGST" in row["notes"]
    assert not db.rows("stock_write_off_credits")


def test_blocked_tax_was_never_credit_so_nothing_goes_back_and_the_lock_is_not_asked(db, monkeypatch):
    _bill(db, "A", 10, "2026-05-01", eligible=False, cgst_paise=9_000, sgst_paise=9_000)
    monkeypatch.setattr(route.period_lock_service, "assert_open", lambda *a, **k: pytest.fail("nothing reaches a return"))
    assert _adjust(3)["success"]
    assert reg.for_period(db, FIRM, CLIENT, "062026")["permanent_reversals"] == []


@pytest.mark.parametrize("entry,own_line,credit,said", [({}, True, 2_000, None), ({}, False, 0, "does not say how much integrated tax"), ({"is_deferred": True}, True, 0, "deferred and not paid"),
                                                        ({"is_deferred": True, "duty_paid_on": "2026-05-20"}, True, 2_000, None)])
def test_an_imports_tax_is_read_from_its_bill_of_entry(db, entry, own_line, credit, said):
    _bill(db, "A", 10, "2026-05-01")
    db.seed("bills_of_entry", {"id": "E", "firm_id": FIRM, "client_id": CLIENT, "purchase_bill_id": "A", "status": "posted", "is_deferred": False, "duty_paid_on": None, "igst_paise": 21_000,
                               "deleted_at": None, **entry})
    if own_line:
        db.seed("bill_of_entry_lines", {"id": "EL", "firm_id": FIRM, "client_id": CLIENT, "bill_of_entry_id": "E", "purchase_bill_line_id": "LA", "igst_paise": 21_000, "ineligible_igst_paise": 1_000,
                                        "cess_paise": 0, "ineligible_cess_paise": 0})
    seen = route.write_off_credit(ITEM, WriteOffCreditIn(client_id=CLIENT, quantity=1), current_user=USER)["data"]
    assert seen["igst_paise"] == credit == seen["total_paise"] and (said is None or said in seen["said"][-1])


def test_a_bill_of_another_client_is_refused(db):
    _two_bills(db)
    db.rows("purchase_bills")[0]["client_id"] = "SOMEBODY-ELSE"
    with pytest.raises(HTTPException) as e:
        _adjust(1, bills=[UnitsOnBill(bill_id="A", quantity=1)])
    assert e.value.status_code == 422 and "is not a received bill of this client" in e.value.detail
