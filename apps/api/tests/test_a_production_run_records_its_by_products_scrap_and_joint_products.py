"""A production run records its by-products, scrap and joint products (POST-B-217, migration 814).

AS 2 paragraph 10 (the Companies (Accounting Standards) Rules 2021): joint products' conversion costs are allocated "on a rational
and consistent basis", and an immaterial by-product, scrap or waste is often measured at net realisable value, "deducted from the
cost of the main product". The product computes neither value: the CA states it and its basis.

WHAT IS HELD (no database; the real-Postgres half is in `test_814_..._pg.py`)
    * the rule, in words, naming the line: a known kind, the client's goods, never the finished item or a component, once each, a
      positive quantity, a value in whole paise and not below nil, a basis;
    * posting: each other output comes in at its stated value and the finished item takes what is left of the components and the
      conversion, so the run's cost is divided and nothing is lost or made (finished item + other outputs = components + conversion);
    * outputs valued above the run's whole cost are refused before anything moves, said in rupees with the parts of the cost;
    * reversing takes the other outputs back out at exactly their values, and is refused while one of them is no longer held.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

import services.inventory_service as inv
from domain.inventory import production as D
from services import production_service as svc
from tests.test_a_production_run_makes_goods_from_their_components import (
    ACTOR, CLIENT, DAY, FIRM, _good, _held, _payload, _ready, _rows)


def _with_outputs(**kw):
    db, ids = _ready()
    ids["Offcuts"] = _good(db, "Offcuts")
    ids["Sawdust"] = _good(db, "Sawdust")
    outputs = kw.pop("outputs", None) or [
        {"output_item_id": ids["Offcuts"], "kind": "scrap", "quantity": "3", "value_paise": 6_000,
         "basis": "Net realisable value: sold to the kiln at ₹20 a piece"},
        {"output_item_id": ids["Sawdust"], "kind": "by_product", "quantity": "5", "value_paise": 4_000,
         "basis": "Net realisable value at ₹8 a kg"}]
    run = svc.save_draft(db, FIRM, CLIENT, _payload(ids, outputs=outputs, **kw), ACTOR)
    return db, ids, run


def _problems(outputs, components=({"component_item_id": "TOP", "quantity": "1"},)):
    return D.problems(production_date=DAY, finished_item_id="TABLE", quantity_produced="1", notes=None,
                      components=list(components), costs=[], outputs=outputs)


@pytest.mark.parametrize("output,words", [
    ({"output_item_id": "TABLE", "kind": "scrap", "quantity": "1", "value_paise": 1, "basis": "x"}, "is the item the run makes"),
    ({"output_item_id": "TOP", "kind": "scrap", "quantity": "1", "value_paise": 1, "basis": "x"}, "is also a component"),
    ({"output_item_id": "OFF", "kind": "waste", "quantity": "1", "value_paise": 1, "basis": "x"}, "a by-product, scrap or a joint"),
    ({"output_item_id": "OFF", "kind": "scrap", "quantity": "0", "value_paise": 1, "basis": "x"}, "must be more than zero"),
    ({"output_item_id": "OFF", "kind": "scrap", "quantity": "1", "value_paise": -1, "basis": "x"}, "cannot be below nil"),
    ({"output_item_id": "OFF", "kind": "scrap", "quantity": "1", "value_paise": 1.5, "basis": "x"}, "whole number of paise"),
    ({"output_item_id": "OFF", "kind": "scrap", "quantity": "1", "value_paise": 1, "basis": " "}, "needs the basis of its value"),
])
def test_an_other_output_that_cannot_be_kept_says_why(output, words):
    assert any(words in p for p in _problems([output])), _problems([output])


def test_the_same_output_twice_is_refused_and_a_nil_value_is_allowed():
    o = {"output_item_id": "OFF", "kind": "scrap", "quantity": "1", "value_paise": 0, "basis": "No market for it"}
    assert _problems([o]) == []
    assert any("Other outputs 1 and 2 name the same item" in p for p in _problems([o, dict(o)]))


def test_posting_divides_the_runs_cost_between_the_finished_item_and_the_other_outputs():
    db, ids, run = _with_outputs()
    posted = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    # Components ₹360 + conversion ₹500 = ₹860; offcuts ₹60 and sawdust ₹40 at their stated values; the tables take ₹760.
    assert (posted["components_value_paise"], posted["conversion_paise"], posted["other_outputs_value_paise"],
            posted["output_value_paise"]) == (36_000, 50_000, 10_000, 76_000)
    assert posted["unit_cost_paise"] == 38_000
    assert [(o["output_item_name"], o["kind"], o["quantity"], o["value_paise"]) for o in posted["outputs"]] == [
        ("Offcuts", "scrap", "3", 6_000), ("Sawdust", "by_product", "5", 4_000)]
    assert _held(db, ids["Offcuts"]) == (Decimal("3"), 6_000) and _held(db, ids["Sawdust"]) == (Decimal("5"), 4_000)
    assert _held(db, ids["Table"]) == (Decimal("2"), 76_000)
    assert sum(r["value_delta_paise"] for r in _rows(db, run["id"])) == 50_000, "the stock ledger still moves by the conversion"


def test_outputs_valued_above_the_runs_cost_are_refused_before_anything_moves():
    db2, ids2 = _ready()
    ids2["Offcuts"] = _good(db2, "Offcuts")
    big = [{"output_item_id": ids2["Offcuts"], "kind": "joint_product", "quantity": "1", "value_paise": 90_000,
            "basis": "Half the run's cost on relative sales value"}]
    run2 = svc.save_draft(db2, FIRM, CLIENT, _payload(ids2, outputs=big), ACTOR)
    with pytest.raises(HTTPException) as e:
        svc.post_run(db2, FIRM, CLIENT, run2["id"], ACTOR)
    assert e.value.status_code == 422
    assert e.value.detail == ("The other outputs are valued at ₹900.00, more than the run's whole cost of ₹860.00 (components "
                              "₹360.00 at their cost now, conversion ₹500.00). The finished item takes what is left, so lower "
                              "their values.")
    assert _rows(db2, run2["id"]) == [] and svc.get_run(db2, FIRM, CLIENT, run2["id"])["status"] == "draft"


def test_an_output_that_is_a_service_or_another_clients_is_refused():
    db, ids = _ready()
    out = [{"output_item_id": ids["Polishing"], "kind": "by_product", "quantity": "1", "value_paise": 1, "basis": "x"},
           {"output_item_id": ids["their leg"], "kind": "scrap", "quantity": "1", "value_paise": 1, "basis": "x"}]
    with pytest.raises(HTTPException) as e:
        svc.save_draft(db, FIRM, CLIENT, _payload(ids, outputs=out), ACTOR)
    assert "Other output 1 names Polishing, which is a service." in e.value.detail
    assert "Other output 2 names an item that is not in this client's catalogue." in e.value.detail


def test_reversing_takes_the_other_outputs_back_out_at_their_values():
    db, ids, run = _with_outputs()
    before = {k: _held(db, ids[k]) for k in ("Top", "Leg")}
    svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    done = svc.reverse_run(db, FIRM, CLIENT, run["id"], "Wrong quantities", ACTOR)
    assert done["status"] == "reversed"
    for k in ("Offcuts", "Sawdust", "Table"):
        assert _held(db, ids[k]) == (Decimal("0"), 0), k
    assert {k: _held(db, ids[k]) for k in ("Top", "Leg")} == before
    assert sum(r["value_delta_paise"] for r in _rows(db, run["id"])) == 0


def test_a_run_whose_by_product_was_sold_is_not_reversed():
    db, ids, run = _with_outputs()
    svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    inv.record_stock_out(db, firm_id=FIRM, client_id=CLIENT, service_catalogue_id=ids["Sawdust"], movement_date=DAY, quantity="5",
                         movement_type="sale", source_type="sales_invoice", source_id="inv-9", reference_no="INV-9")
    with pytest.raises(HTTPException) as e:
        svc.reverse_run(db, FIRM, CLIENT, run["id"], "Wrong", ACTOR)
    assert "Sawdust: reversing takes back the 5 the run made, and 0" in e.value.detail
