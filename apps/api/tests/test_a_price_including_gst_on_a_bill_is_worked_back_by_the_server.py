"""A price including GST, typed on a purchase bill line, is worked back into the rate before GST by the server (POST-A-587).

The sales invoice has had this since POST-A-490. A CA keying a supplier's bill most often has only the printed total, tax in,
so the bill editor now offers the same helper, answered by `POST /api/purchase-bills/inclusive-rate`.

THE RULES UNDER TEST
    * the answer is the bill's own arithmetic: a bill created at the answered rate stores the line the answer showed, within
      the State (CGST and SGST) and across States (IGST);
    * the route answers the shared rule (`domain/sales/inclusive_price`), writes nothing, and refuses in the rule's own
      sentence what cannot be worked back;
    * it asks whose client it is before it answers, and it asks the permission that creating a bill asks.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.purchase_bills as pb
from models import purchase_bill_requests
from services.purchase_bills import bill_creation
from tests import seams
import routers.vendors as ve
from domain.sales import inclusive_price as ip
from models.invoices import PurchaseBillIn, PurchaseBillLineIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM = "FIRM-A"
CALLER = {"firm_id": FIRM, "id": "u", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}
VENDOR_GSTIN = {"27": "27CCCCC2222C1Z5", "29": "29CCCCC2222C1Z4"}


def _setup(monkeypatch, vendor_state: str = "27") -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [pb, ve])
    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "gstin": "27AAAAA0000A1Z2", "financial_year_start": "2026-04-01"})
    db.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": "CLI", "name": "Supplier", "state_code": vendor_state,
                        "gstin": VENDOR_GSTIN[vendor_state], "tds_applicable": False, "opening_balance_paise": 0})
    seed_standard_coa(db, FIRM, "CLI")
    db.seed("service_catalogue", {"id": "SVC", "firm_id": FIRM, "client_id": "CLI", "name": "Stationery", "kind": "good"})
    return db


def _stored_line_for(monkeypatch, *, vendor_state, rate_paise, quantity, gst_percent):
    db = _setup(monkeypatch, vendor_state)
    res = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id="VEND", bill_date="2026-06-01", bill_no="BILL-1",
        lines=[PurchaseBillLineIn(description="stationery", quantity=quantity, rate_paise=rate_paise,
                                  gst_rate_percent=gst_percent, service_catalogue_id="SVC")]), CALLER)
    assert res["success"] is True, res
    rows = db.rows("purchase_bill_lines")
    assert len(rows) == 1
    return rows[0]


GRID = [
    # (typed inclusive paise, basis, quantity, GST percent)
    (1_180_000, "line", 1, 18.0),
    (99_900, "line", 1, 18.0),
    (11_800, "unit", 3, 18.0),
    (49_999, "line", 7, 5.0),
    (250_000, "line", 2.5, 12.0),
    (1_234_567, "line", 12, 28.0),
    (10_000, "line", 1000, 18.0),
    (50_000, "line", 4, 0.0),
]


@pytest.mark.parametrize("vendor_state", ["27", "29"], ids=["intra-State", "inter-State"])
@pytest.mark.parametrize("typed,basis,quantity,gst_percent", GRID)
def test_the_line_the_bill_stores_at_the_answered_rate_is_the_line_the_answer_showed(
        monkeypatch, vendor_state, typed, basis, quantity, gst_percent):
    """"As the bill will compute it", held against the route that computes it: the full tax is taken first and only then
    halved, so the total tax is the same whether the supplier is in the State or not."""
    answer = ip.rate_for_inclusive(inclusive_paise=typed, basis=basis, quantity=quantity,
                                   gst_rate_bps=int(round(gst_percent * 100)))
    stored = _stored_line_for(monkeypatch, vendor_state=vendor_state, rate_paise=answer.rate_paise,
                              quantity=quantity, gst_percent=gst_percent)
    tax = int(stored["cgst_paise"]) + int(stored["sgst_paise"]) + int(stored["igst_paise"])
    assert int(stored["rate_paise"]) == answer.rate_paise
    assert int(stored["taxable_amount_paise"]) == answer.taxable_paise
    assert tax == answer.tax_paise
    assert int(stored["line_total_paise"]) == answer.total_paise
    if vendor_state == "29":
        assert int(stored["igst_paise"]) == tax and int(stored["cgst_paise"]) == 0


def test_a_rate_one_paisa_off_the_answer_does_not_give_the_line_it_showed(monkeypatch):
    """The negative control for the grid: the comparison above is not one that any rate would pass."""
    answer = ip.rate_for_inclusive(inclusive_paise=1_180_000, basis="line", quantity=1, gst_rate_bps=1800)
    stored = _stored_line_for(monkeypatch, vendor_state="27", rate_paise=answer.rate_paise + 1, quantity=1, gst_percent=18.0)
    assert int(stored["line_total_paise"]) != answer.total_paise


# ── the route ────────────────────────────────────────────────────────────────

def _route(monkeypatch, **kw):
    db = _setup(monkeypatch)
    before = {name: len(db.rows(name)) for name in ("purchase_bills", "purchase_bill_lines", "journal_entries")}
    body = purchase_bill_requests.BillInclusiveRateIn(**{**dict(client_id="CLI", inclusive_paise=1_180_000, basis="line", quantity=1,
                                            gst_rate_bps=1800), **kw})
    try:
        return pb.bill_inclusive_rate(body, CALLER)
    finally:
        assert {name: len(db.rows(name)) for name in before} == before, "the route that only computes wrote a row"


def test_the_route_answers_the_shared_rule_and_writes_nothing(monkeypatch):
    res = _route(monkeypatch)
    assert res["success"] is True and res["error"] is None
    assert res["data"] == ip.rate_for_inclusive(inclusive_paise=1_180_000, basis="line", quantity=1, gst_rate_bps=1800).as_dict()


def test_the_route_refuses_in_the_rules_own_sentence(monkeypatch):
    with pytest.raises(HTTPException) as refused:
        _route(monkeypatch, has_cess=True)
    assert refused.value.status_code == 422 and "compensation cess" in refused.value.detail


def test_a_bill_line_has_no_discount_to_send():
    assert not {"discount_percent_bps", "discount_paise"} & set(purchase_bill_requests.BillInclusiveRateIn.model_fields)


def test_the_route_asks_whose_client_it_is_before_it_answers(monkeypatch):
    seen = []

    def refuse(user, client_id):
        seen.append(client_id)
        raise HTTPException(status_code=404, detail="Client not found")

    seams.put(monkeypatch, "purchase_bills", "assert_client_access", refuse)
    body = purchase_bill_requests.BillInclusiveRateIn(client_id="SOMEBODY-ELSES", inclusive_paise=1_180_000, basis="line", gst_rate_bps=1800)
    with pytest.raises(HTTPException) as refused:
        pb.bill_inclusive_rate(body, CALLER)
    assert refused.value.status_code == 404 and seen == ["SOMEBODY-ELSES"]


def test_the_route_is_a_tool_of_whoever_may_create_a_bill():
    import main
    route = next(r for r in main.app.routes if getattr(r, "path", "") == "/api/purchase-bills/inclusive-rate")
    assert route.methods == {"POST"}
    create = next(r for r in main.app.routes if getattr(r, "path", "") == "/api/purchase-bills/" and "POST" in r.methods)

    def pairs(r):
        return sorted(str(getattr(d.call, "__closure__", None) and [c.cell_contents for c in d.call.__closure__])
                      for d in r.dependant.dependencies)

    assert pairs(route) == pairs(create), "the price tool asks a different permission from the bill it is a tool of"
