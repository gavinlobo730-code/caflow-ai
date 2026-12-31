"""Freight is shared by what each item weighs or takes up, and never by a guess (POST-B-224, the owner's decision of 30-11-2026).

WHAT IS PROVEN HERE
    * the split follows weight times quantity, or volume times quantity, and still adds up to the charge exactly;
    * one goods line with no figure stops the split and is named, and the receipt waits for it, because a posted receipt cannot take the charge later;
    * an item stocked in kilograms or litres needs no figure typed, and one that is typed wins;
    * a figure is kept on the item from the bill whose goods it is on, a blank takes it away, and what is not a measure is refused in words.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from services import inventory_service
from domain.inventory import landed_cost as lc
from routers import purchase_bills as route
from models import purchase_bill_requests
from services.purchase_bills import bill_creation, bill_receipt
from tests import seams
from services import landed_cost_service as svc
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT, BILL = "f2240000-0000-0000-0000-000000000001", "c2240000-0000-0000-0000-000000000001", "b2240000-0000-0000-0000-000000000001"
STEEL, FOAM, OIL = ("a2240000-0000-0000-0000-00000000000" + n for n in "123")
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@x.test"}


def _line(n, qty, cost, **measure):
    return lc.Line(f"l{n}", f"i{n}", cost, Decimal(qty), item=f"Item {n}", **{k: Decimal(v) for k, v in measure.items()})


def test_the_split_follows_the_weight_or_the_room_and_adds_up():
    steel, foam = _line(1, "10", 1_00_000, weight_kg="50", volume_cbm="0.01"), _line(2, "100", 1_00_000, weight_kg="0.5", volume_cbm="0.05")
    assert lc.apportion([steel, foam], 11_000, basis=lc.BY_WEIGHT).by_line == {"l1": 10_000, "l2": 1_000}
    assert lc.apportion([steel, foam], 5_100, basis=lc.BY_VOLUME).by_line == {"l1": 100, "l2": 5_000}
    odd = lc.apportion([steel, foam, _line(3, "7", 1, weight_kg="0.333333", volume_cbm="1")], 10_001, basis=lc.BY_WEIGHT)
    assert sum(odd.by_line.values()) == 10_001 == odd.total_paise


def test_one_item_with_no_figure_stops_the_split_and_is_named():
    out = lc.apportion([_line(1, "10", 1, weight_kg="50"), _line(2, "3", 1)], 9_999, basis=lc.BY_WEIGHT)
    assert out.by_line == {} and out.unapportioned_paise == 9_999 and "No weight is recorded for Item 2" in out.gaps[0]
    assert lc.apportion([_line(1, "10", 1), _line(2, "3", 1)], 9_999, basis=lc.BY_QUANTITY).unapportioned_paise == 0


@pytest.mark.parametrize("name,typed,unit,is_", [("weight_kg", None, "KGS", "1"), ("weight_kg", None, "qtl", "100"), ("weight_kg", "1.2", "KGS", "1.2"), ("weight_kg", None, "NOS", None),
                                                 ("volume_cbm", None, "LTR", "0.001"), ("volume_cbm", None, "KGS", None), ("weight_kg", "0", "NOS", None)])
def test_a_unit_of_weight_or_volume_is_its_own_figure_unless_one_is_typed(name, typed, unit, is_):
    assert lc.measure_in_force(name, typed, unit) == (None if is_ is None else Decimal(is_))


def test_every_unit_taken_as_a_measure_is_one_the_law_lists():
    from domain.gst import uqc
    assert {u for held in lc._UNIT_IS_THE_MEASURE.values() for u in held} <= uqc.VALID_UQC_CODES


@pytest.mark.parametrize("value,said", [("heavy", "is a number"), ("-1", "more than nothing"), ("0", "more than nothing"), ("1.1234567", "6 decimals"), ("100000000", "below"), ("NaN", "more than nothing")])
def test_what_is_not_a_measure_is_refused_in_words(value, said):
    assert said in lc.measure_problem(value, "Weight of one unit, in kilograms")
    assert lc.measure_problem("", "x") is None and lc.measure_problem("12.5", "x") is None


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "landed_cost_basis": "weight"})
    db.seed("purchase_bills", {"id": BILL, "firm_id": FIRM, "client_id": CLIENT, "bill_no": "B-1", "status": "draft", "landed_cost_basis": None, "txn_currency": "INR",
                               "bill_date": "2026-06-01", "taxable_amount_paise": 3_00_000})
    for n, (item, name, unit) in enumerate(((STEEL, "Steel rod", "NOS"), (FOAM, "Foam cushion", "NOS"), (OIL, "Oil", "KGS"))):
        db.seed("service_catalogue", {"id": item, "firm_id": FIRM, "client_id": CLIENT, "kind": "good", "name": name, "unit": unit})
        db.seed("purchase_bill_lines", {"id": f"L{n}-{name}", "bill_id": BILL, "description": name, "quantity": 10, "taxable_amount_paise": 1_00_000, "service_catalogue_id": item,
                                        "itc_eligible": True, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0})
    db.seed("purchase_bill_landed_costs", {"id": "F1", "firm_id": FIRM, "client_id": CLIENT, "bill_id": BILL, "description": "Freight", "amount_paise": 6_100, "source": "manual",
                                           "applied_at": None, "bill_of_entry_id": None, "bill_of_entry_line_id": None, "expense_account_id": None})
    wire_e2e(monkeypatch, db, [route])
    for module in (svc, inventory_service):
        monkeypatch.setattr(module, "privileged_for", lambda d: d)
    seams.put(monkeypatch, "purchase_bills", "log_event", lambda *a, **k: None)
    return db


def _keep(world, **figures):
    return route.put_item_measures(BILL, purchase_bill_requests.ItemMeasuresIn(client_id=CLIENT, name="weight_kg", figures=figures), current_user=USER)


def test_the_figure_is_typed_once_on_the_bill_and_the_preview_follows_it(world):
    before = svc.read_for_bill(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL)
    assert before["measure"]["label"] == "Weight of one unit, in kilograms" and before["unapportioned_paise"] == 6_100
    assert [(l["item_name"], l["measure"]) for l in before["lines"]] == [("Steel rod", None), ("Foam cushion", None), ("Oil", "1")]
    assert "Foam cushion, Steel rod" in before["gaps"][0]
    _keep(world, **{STEEL: "50", FOAM: "10.000"})
    after = svc.read_for_bill(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL)
    assert [(l["measure"], l["landed_cost_paise"]) for l in after["lines"]] == [("50", 5_000), ("10", 1_000), ("1", 100)] and after["gaps"] == []
    _keep(world, **{FOAM: None})
    assert [l["measure"] for l in svc.read_for_bill(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL)["lines"]] == ["50", None, "1"]


def test_the_receipt_carries_the_same_split(world):
    _keep(world, **{STEEL: "50", FOAM: "10"})
    items = {i["id"]: i for i in world.rows("service_catalogue")}
    charges, plan = inventory_service._landed_costs_for(world, bill=world.rows("purchase_bills")[0], lines=world.rows("purchase_bill_lines"), goods_by_id=items, firm_id=FIRM, client_id=CLIENT)
    assert [c["id"] for c in charges] == ["F1"] and {k: v[0][1] for k, v in plan.items()} == {"L0-Steel rod": 5_000, "L1-Foam cushion": 1_000, "L2-Oil": 100}


def test_the_receipt_waits_for_a_missing_figure_and_for_nothing_else(world):
    assert "No weight is recorded for Foam cushion, Steel rod" in svc.why_the_receipt_waits(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL)
    _keep(world, **{STEEL: "50", FOAM: "10"})
    assert svc.why_the_receipt_waits(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL) is None
    _keep(world, **{STEEL: None})
    world.rows("purchase_bill_landed_costs")[0]["applied_at"] = "2026-06-02T00:00:00+00:00"
    assert svc.why_the_receipt_waits(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL) is None, "no charge is waiting"
    world.rows("purchase_bill_landed_costs")[0]["applied_at"] = None
    world.rows("clients")[0]["landed_cost_basis"] = "value"
    assert svc.why_the_receipt_waits(world, firm_id=FIRM, client_id=CLIENT, bill_id=BILL) is None


def test_the_receive_door_asks_before_anything_is_written(world, monkeypatch):
    monkeypatch.setattr(bill_receipt.draft_integrity_service, "assert_draft_adds_up", lambda *a, **k: None)
    monkeypatch.setattr(bill_creation.period_lock_service, "assert_open", lambda *a, **k: None)
    with pytest.raises(HTTPException) as e:
        route.receive_purchase_bill(BILL, current_user=USER)
    assert e.value.status_code == 422 and "No weight is recorded" in e.value.detail and world.rows("purchase_bills")[0]["status"] == "draft"


@pytest.mark.parametrize("figures,said", [({"a2240000-0000-0000-0000-0000000000ff": "1"}, "not among the goods"), ({STEEL: "-4"}, "Steel rod: Weight of one unit")])
def test_a_figure_for_another_items_or_out_of_range_is_refused(world, figures, said):
    with pytest.raises(HTTPException) as e:
        _keep(world, **figures)
    assert e.value.status_code == 422 and said in e.value.detail and not world.rows("item_freight_measures")
