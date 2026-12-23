"""Stock moved between two GST registrations of one client is listed until its tax invoice is prepared, at a value Rule 28 gives (POST-B-221).

WHAT WAS WRONG. The screen said such a transfer is a supply that needs a tax invoice, moved the stock, and forgot it. Nothing listed the transfers
that still owed one, and nothing helped a CA to raise it or recorded how its value was reached.

WHAT IS HELD HERE. Every limb of CGST Rule 28 and what it asks for; a transfer that is a supply is kept and one that is not is not; the draft is an
ordinary draft invoice from the sending registration to the client's own other one, taxed by where the goods end; its line names an item that is
never stocked, so issuing it takes no stock a second time; a transfer answers to one invoice, and owes one again when that is deleted or cancelled.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

import routers.customers as cu
import routers.inventory as inv_router
import routers.sales_invoices as si
from domain.gst import rule_28 as r28
from services import inventory_location_service as loc_svc
from services import stock_transfer_supply_service as svc
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
from tests.test_a_document_names_the_registration_it_is_issued_under import CALLER, CLI, CLIENT_ROW, FIRM, KA, KA_ROW, MAIN

KA_SECOND = "29AAPFU0939F2ZQ"


# ── Rule 28 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("code, stated, rate", [
    ("declared", 7_00, 7_00), ("open_market", 120_00, 120_00), ("like_kind", 118_50, 118_50), ("residual", 99_00, 99_00),
    ("ninety_percent", 133_33, 120_00),      # 119.997 rounded up to a paisa, never under what the Rule gives
    ("cost_110", None, 36_67)])              # 110% of 100.00 over 3 units is 36.666...
def test_each_way_gives_its_value_a_unit(code, stated, rate):
    assert r28.rate_a_unit(code, stated_paise=stated, cost_paise=100_00, quantity=Decimal("3"), confirmed=True) == rate


def test_a_way_with_a_condition_waits_for_it_and_one_that_asks_for_a_figure_waits_for_that():
    for basis in r28.BASES:
        if basis.condition:
            with pytest.raises(ValueError, match="nobody has confirmed it"):
                r28.rate_a_unit(basis.code, stated_paise=100_00, cost_paise=100_00, quantity=Decimal(1), confirmed=False)
        if basis.asks:
            with pytest.raises(ValueError, match="Enter this amount in rupees"):
                r28.rate_a_unit(basis.code, stated_paise=None, cost_paise=100_00, quantity=Decimal(1), confirmed=True)
    with pytest.raises(ValueError, match="cost of nil"):
        r28.rate_a_unit("cost_110", stated_paise=None, cost_paise=0, quantity=Decimal(1), confirmed=True)
    with pytest.raises(ValueError, match="Choose how the value is reached"):
        r28.rate_a_unit("", stated_paise=100_00, cost_paise=100_00, quantity=Decimal(1), confirmed=True)
    assert {b.code for b in r28.BASES if not b.condition} == {"open_market"}, "the first limb alone is open without a condition"


# ── the books ────────────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [si, cu, inv_router])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr(inv_router, "_loc_db", lambda: d)
    d.seed("clients", dict(CLIENT_ROW))
    d.seed("client_gst_registrations", dict(KA_ROW))
    seed_standard_coa(d, FIRM, CLI)
    for gid, name, gstin in (("G-MH", "Bhiwandi", MAIN), ("G-MH2", "Bhiwandi Annexe", MAIN), ("G-KA", "Hosur Road", KA), ("G-NONE", "New shed", None)):
        d.seed("godowns", {"id": gid, "firm_id": FIRM, "client_id": CLI, "name": name, "gstin": gstin, "state_code": (gstin or "27")[:2],
                           "is_default": gid == "G-MH", "is_active": True})
    d.seed("service_catalogue", {"id": "SAREE", "firm_id": FIRM, "client_id": CLI, "name": "Silk saree", "kind": "good", "hsn_sac": "50072010",
                                 "gst_rate_bps": 500, "unit": "PCS", "is_active": True})
    d.seed("inventory_stock_ledger", {"firm_id": FIRM, "client_id": CLI, "service_catalogue_id": "SAREE", "movement_date": "2026-04-01",
                                      "movement_type": "purchase", "quantity_delta": "100", "value_delta_paise": 1_00_000_00, "godown_id": "G-MH", "batch_id": None})
    return d


def _move(db, to="G-KA", qty="10", on="2026-11-05"):
    return loc_svc.transfer(db, firm_id=FIRM, client_id=CLI, service_catalogue_id="SAREE", from_godown_id="G-MH", to_godown_id=to, quantity=qty,
                            movement_date=on, actor_id=CALLER["id"])


def _listed(db):
    return inv_router.transfer_supplies(CLI, CALLER)["data"]


def _prepare(supply_id, **body):
    return inv_router.prepare_transfer_invoice(supply_id, inv_router.TransferInvoiceIn(client_id=CLI, **{
        "basis": "declared", "stated_paise": 1_200_00, "confirmed": True, **body}), CALLER)["data"]


def test_a_supply_is_kept_and_a_move_that_is_none_or_cannot_be_told_is_not(db):
    out = _move(db)
    assert out["ok"] and out["invoice_note_not_kept"] is None
    _move(db, to="G-MH2")
    _move(db, to="G-NONE")
    listed = _listed(db)
    (row,) = listed["rows"]
    assert listed["owing"] == 1 and [b["code"] for b in listed["bases"]] == [b.code for b in r28.BASES]
    assert (row["item_name"], row["quantity"], row["cost_paise"], row["from_gstin"], row["to_gstin"]) == ("Silk saree", "10", 10_000_00, MAIN, KA)
    assert (row["from_godown"], row["to_godown"], row["hsn_sac"], row["gst_rate_bps"], row["invoice"]) == ("Bhiwandi", "Hosur Road", "50072010", 500, None)
    left = next(r for r in db.rows("inventory_stock_ledger") if r["movement_type"] == "transfer" and Decimal(str(r["quantity_delta"])) < 0
                and r["godown_id"] == "G-MH")
    assert db.rows("stock_transfer_supplies")[0]["movement_id"] == left["id"]


def test_stock_that_moved_is_not_undone_when_the_note_of_it_fails(db, monkeypatch):
    real = db.table
    monkeypatch.setattr(db, "table", lambda name: (_ for _ in ()).throw(RuntimeError("down")) if name == "stock_transfer_supplies" else real(name))
    out = _move(db)
    assert out["ok"] is True and "could not be kept" in out["invoice_note_not_kept"]
    assert sum(r["movement_type"] == "transfer" for r in db.rows("inventory_stock_ledger")) == 2


def test_the_draft_is_the_sending_registrations_and_taxed_by_where_the_goods_end(db):
    _move(db)
    done = _prepare(_listed(db)["rows"][0]["id"])
    (invoice,) = db.rows("client_sales_invoices")
    (line,) = db.rows("client_sales_invoice_lines")
    buyer = next(c for c in db.rows("customers") if c["id"] == invoice["customer_id"])
    assert (buyer["gstin"], buyer["state_code"], buyer["name"]) == (KA, "29", f"Acme Private Limited (registration {KA})")
    assert invoice["status"] == "draft" and invoice["registration_gstin"] is None and invoice["invoice_date"] == "2026-11-05"
    assert (invoice["taxable_amount_paise"], invoice["igst_paise"], invoice["cgst_paise"]) == (12_000_00, 600_00, 0)
    named = next(i for i in db.rows("service_catalogue") if i["id"] == line["service_catalogue_id"])
    assert (named["name"], named["kind"]) == (svc.ITEM_NAME, "service"), "a product here would leave stock twice"
    assert (line["description"], line["hsn_sac"], line["unit"], line["is_service"]) == ("Silk saree", "50072010", "PCS", False)
    assert "Rule 28(1), second proviso" in invoice["notes"] and KA in invoice["notes"] and done["value_a_unit_paise"] == 1_200_00
    assert not db.rows("journal_entries"), "a draft posts nothing"
    row = _listed(db)["rows"][0]
    assert row["invoice"] == {"id": invoice["id"], "invoice_no": invoice["invoice_no"], "status": "draft", "taxable_amount_paise": 12_000_00, "value_basis": "declared"}
    assert _listed(db)["owing"] == 0


def test_goods_coming_back_are_the_other_registrations_supply_and_the_customer_is_not_added_twice(db):
    _move(db)
    loc_svc.transfer(db, firm_id=FIRM, client_id=CLI, service_catalogue_id="SAREE", from_godown_id="G-KA", to_godown_id="G-MH", quantity="4",
                     movement_date="2026-11-20", actor_id=None)
    for row in _listed(db)["rows"]:
        _prepare(row["id"])
    _move(db, qty="1", on="2026-11-25")
    _prepare(next(r["id"] for r in _listed(db)["rows"] if r["invoice"] is None))
    back = next(i for i in db.rows("client_sales_invoices") if i["registration_gstin"] == KA)
    assert back["igst_paise"] == 240_00 and sorted(c["gstin"] for c in db.rows("customers")) == [MAIN, KA]
    assert sum(i["name"] == svc.ITEM_NAME for i in db.rows("service_catalogue")) == 1


def test_two_registrations_in_one_state_bear_central_and_state_tax(db):
    db.seed("client_gst_registrations", {**KA_ROW, "id": "REG-KA2", "gstin": KA_SECOND})
    db.seed("godowns", {"id": "G-KA2", "firm_id": FIRM, "client_id": CLI, "name": "Mysuru", "gstin": KA_SECOND, "state_code": "29", "is_active": True})
    _move(db)
    loc_svc.transfer(db, firm_id=FIRM, client_id=CLI, service_catalogue_id="SAREE", from_godown_id="G-KA", to_godown_id="G-KA2", quantity="2",
                     movement_date="2026-11-21", actor_id=None)
    _prepare(next(r["id"] for r in _listed(db)["rows"] if r["to_gstin"] == KA_SECOND))
    (invoice,) = db.rows("client_sales_invoices")
    assert (invoice["igst_paise"], invoice["cgst_paise"], invoice["sgst_paise"]) == (0, 60_00, 60_00)


def test_a_transfer_has_one_invoice_and_owes_one_again_when_it_is_gone(db):
    _move(db)
    sid = _listed(db)["rows"][0]["id"]
    _prepare(sid)
    with pytest.raises(HTTPException) as again:
        _prepare(sid)
    assert again.value.status_code == 409 and "already has an invoice" in again.value.detail
    db.rows("client_sales_invoices")[0]["status"] = "cancelled"
    assert _listed(db)["owing"] == 1
    _prepare(sid, basis="cost_110", stated_paise=None)
    assert len(db.rows("client_sales_invoices")) == 2 and _listed(db)["owing"] == 0
    assert db.rows("stock_transfer_supplies")[0]["value_basis"] == "cost_110"


def test_the_second_of_two_clicks_takes_its_own_draft_back(db, monkeypatch):
    _move(db)
    sid, real = _listed(db)["rows"][0]["id"], svc._receiving_registration

    def another_click_gets_there_first(*a, **k):
        db.rows("stock_transfer_supplies")[0].update({"sales_invoice_id": "THE-OTHER", "value_basis": "declared"})
        return real(*a, **k)
    monkeypatch.setattr(svc, "_receiving_registration", another_click_gets_there_first)
    with pytest.raises(HTTPException) as lost:
        _prepare(sid)
    assert lost.value.status_code == 409 and "just prepared" in lost.value.detail
    assert not db.rows("client_sales_invoices") and not db.rows("client_sales_invoice_lines")


def test_what_is_refused_in_words_and_leaves_nothing_behind(db):
    _move(db)
    sid = _listed(db)["rows"][0]["id"]
    for body, words in (({"confirmed": False}, "nobody has confirmed it"), ({"stated_paise": None}, "Enter this amount"),
                        ({"basis": "best"}, "Choose how the value is reached"), ({"invoice_date": "2026-11-04"}, "moved on 05 Nov 2026")):
        with pytest.raises(HTTPException) as said:
            _prepare(sid, **body)
        assert said.value.status_code == 422 and words in said.value.detail, body
    db.rows("service_catalogue")[0]["gst_rate_bps"] = None
    with pytest.raises(HTTPException) as said:
        _prepare(sid)
    assert "has no GST rate on the catalogue" in said.value.detail
    assert not db.rows("client_sales_invoices") and not db.rows("customers")
    assert _prepare(sid, gst_rate_bps=1200, invoice_date="2026-12-02") and db.rows("client_sales_invoices")[0]["invoice_date"] == "2026-12-02"
    with pytest.raises(HTTPException) as said:
        _prepare("NOT-THIS-CLIENTS")
    assert said.value.status_code == 404


def test_issuing_takes_no_stock_a_second_time(db):
    _move(db)
    _prepare(_listed(db)["rows"][0]["id"])
    invoice = db.rows("client_sales_invoices")[0]
    invoice["invoice_no"] = "ST/26-27/001"
    before = len(db.rows("inventory_stock_ledger"))
    si.issue_invoice(invoice["id"], current_user=CALLER)
    assert db.rows("client_sales_invoices")[0]["status"] == "issued" and db.rows("journal_entries")
    assert len(db.rows("inventory_stock_ledger")) == before
