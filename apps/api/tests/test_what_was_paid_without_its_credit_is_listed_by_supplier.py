"""Suppliers paid in a year whose GST has not come back as credit (POST-B-231).

WHAT IS PROVEN HERE
    * a bill the section 16(2)(aa) pass withholds, and that was paid in the year, is under its supplier with the credit missing and what was paid; one that is matched is not;
    * a payment counts in either of the two shapes it settles a bill, in the year the money left, and a reversed one counts for nothing;
    * a bill of March paid in April is in the year it was paid; an unpaid one is counted and not listed; a month nobody compared is named and its bills are not judged;
    * what the pass says decides, for the excess only where the supplier reported less, and a blocked bill is listed in the portal's words.
The rig, its bills and its GSTR-2B files are the section 16(4) list's own, written by the real reconciliation.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.gst_workspace as gw
from tests import seams
from domain.gst import paid_without_credit as rule
from services import paid_without_credit_service as svc
from tests import test_the_16_4_radar_dates_the_credit_that_is_not_yet_claimed as rig

AS_OF = date(2026, 10, 1)


def _pay(store, bill_id, day, paise, *, bridge=False, reversed_=False):
    held = store.setdefault("purchase_payments", [])
    pid = f"p{len(held)}"
    held.append({"id": pid, "firm_id": rig.FIRM, "purchase_bill_id": None if bridge else bill_id, "payment_date": day, "amount_paise": paise,
                                                      "is_reversed": reversed_ and not bridge})
    if bridge:
        store.setdefault("purchase_payment_allocations", []).append({"id": f"a-{pid}", "purchase_payment_id": pid, "purchase_bill_id": bill_id, "allocated_paise": paise, "is_voided": reversed_})


def _report(store, year="2026-27", as_of=AS_OF):
    return svc.for_year(rig._DB(store), rig.FIRM, rig.CLIENT, year, as_of=as_of)


@pytest.fixture
def world():
    store = rig._world([rig._bill("b1", "NOT-FILED", "2026-05-05"), rig._bill("b2", "FILED", "2026-05-06"), rig._bill("b3", "BLOCKED", "2026-05-07"),
                        rig._bill("b4", "UNPAID", "2026-05-08"), rig._bill("b5", "MARCH", "2026-03-20"), rig._bill("b6", "JUNE", "2026-06-02")])
    rig._reconcile(store, "052026", [("FILED", "06-05-2026", "Y"), ("BLOCKED", "07-05-2026", "N")])
    rig._reconcile(store, "032026", [])
    return store


def test_only_a_paid_bill_without_its_credit_is_listed_under_its_supplier(world):
    _pay(world, "b1", "2026-06-15", 60_000)
    _pay(world, "b1", "2026-08-02", 58_000, bridge=True)
    _pay(world, "b2", "2026-06-15", 1_18_000)
    _pay(world, "b3", "2026-07-01", 1_18_000)
    out = _report(world)
    (s,) = out["suppliers"]
    assert (s["supplier"], s["gstin"], s["paid_paise"], s["credit_missing_paise"], s["last_paid_on"]) == ("Acme Supplies", rig.SUPPLIER, 2_36_000, 36_000, "2026-08-02")
    assert [(b["bill_no"], b["paid_paise"], b["credit_missing_paise"], b["why"]) for b in s["bills"]] == [
        ("NOT-FILED", 1_18_000, 18_000, rule.WHY["not_in_2b"]), ("BLOCKED", 1_18_000, 18_000, rule.WHY["blocked_by_2b"])]
    assert out["totals"] == {"suppliers": 1, "bills": 2, "credit_missing_paise": 36_000, "paid_paise": 2_36_000, "unpaid_credit_paise": 36_000}
    assert out["notes"][0].startswith("2 more bills have no credit yet"), "the unpaid May bill and the unpaid March one"


def test_a_payment_counts_in_the_year_the_money_left(world):
    _pay(world, "b5", "2026-04-04", 1_18_000)
    assert [b["bill_no"] for b in _report(world)["suppliers"][0]["bills"]] == ["MARCH"]
    assert _report(world, "2025-26")["suppliers"] == []
    world["purchase_payments"][0]["payment_date"] = "2026-03-31"
    assert _report(world)["suppliers"] == [] and [b["bill_no"] for b in _report(world, "2025-26")["suppliers"][0]["bills"]] == ["MARCH"]


@pytest.mark.parametrize("bridge", [True, False])
def test_a_reversed_payment_never_left(world, bridge):
    _pay(world, "b1", "2026-06-15", 1_18_000, bridge=bridge, reversed_=True)
    assert _report(world)["suppliers"] == []


def test_a_month_nobody_compared_is_named_and_its_bills_are_not_judged(world):
    _pay(world, "b6", "2026-07-15", 1_18_000)
    out = _report(world)
    assert out["suppliers"] == [] and "June 2026" in out["not_compared"] and "May 2026" not in out["not_compared"]
    assert "September 2026" not in out["not_compared"], "its GSTR-2B does not exist on 1 October"


def test_where_the_supplier_reported_less_only_the_excess_is_missing(world):
    world["purchase_bills"].append(rig._bill("b7", "LESS", "2026-07-10", cgst=12_000, sgst=12_000))
    rig._reconcile(world, "072026", [("LESS", "10-07-2026", "Y")])
    _pay(world, "b7", "2026-08-15", 1_24_000)
    (bill,) = _report(world)["suppliers"][0]["bills"]
    assert bill["credit_missing_paise"] == 6_000 and bill["why"] == rule.WHY["more_than_2b"]


def test_a_bill_entered_after_the_comparison_is_said_and_not_accused(world):
    world["purchase_bills"].append(rig._bill("b8", "LATE", "2026-05-20", created="2099-01-01T00:00:00+00:00"))
    _pay(world, "b8", "2026-06-15", 1_18_000)
    out = _report(world)
    assert out["suppliers"] == [] and any("recorded after the month was compared" in n for n in out["notes"])


def test_a_year_with_no_2b_yet_has_nothing_to_compare(world):
    out = _report(world, "2030-31")
    assert out["suppliers"] == [] and out["not_compared"] == []


def test_the_supplier_with_most_missing_is_first():
    def bill(n, who, missing):
        return rule.PaidBill(str(n), f"B{n}", "2026-05-01", who, who, "", "not_in_2b", "", missing, 100, "2026-06-01")
    assert [s["supplier"] for s in rule.by_supplier([bill(1, "Small", 10), bill(2, "Large", 50), bill(3, "Small", 20)])] == ["Large", "Small"]


def test_the_books_own_permission_is_asked_beside_gst(monkeypatch):
    seams.put(monkeypatch, "gst_workspace", "assert_client_access", lambda *_a: None)
    seams.put(monkeypatch, "gst_workspace", "can_user", lambda user, resource, action: resource != "accounting")
    with pytest.raises(HTTPException) as e:
        gw.itc_paid_without_credit(client_id="c", financial_year="2026-27", current_user={"firm_id": "f", "role": "Partner"})
    assert e.value.status_code == 403 and "what suppliers were paid" in e.value.detail and "books" in e.value.detail
