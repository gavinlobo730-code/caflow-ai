"""Freight, packing and insurance on a sales invoice (POST-B-199), and the documents kept with one (POST-B-202). Migration 876.

CGST Act s.2(30) (the illustration: goods packed and transported with insurance are one composite supply, the goods its principal supply), s.8(a) (it is
treated as a supply of the principal supply) and s.15(2)(c) (incidental expenses are in the value of supply). So a charge is taxed as the line it goes
with, in the tax, the ledger and the return, and it is never a quantity of anything.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.credit_notes as cn
import routers.sales_debit_notes as sdn
import routers.sales_invoices as si
import services.gst_return_service as grs
from domain.gst import other_charges as oc
from models.invoices import SalesInvoiceIn, SalesInvoiceUpdateIn, SalesNoteLineIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT = "FIRM-A", "CLI"
CALLER = {"firm_id": FIRM, "id": "u-1", "auth_user_id": "auth-1", "email": "ca@f.test", "role": "Partner"}
GOODS = {"description": "Steel rods", "hsn_sac": "7214", "quantity": 10, "unit": "KGS", "rate_paise": 100_00, "gst_rate_percent": 18, "service_catalogue_id": "ROD"}
BOOKS = {"description": "Printed books", "hsn_sac": "4901", "quantity": 2, "unit": "NOS", "rate_paise": 50_00, "gst_rate_percent": 0, "service_catalogue_id": "BOOK"}


def _charge(goods=GOODS, amount=200_00, **more):
    return {"description": "Freight", "hsn_sac": goods["hsn_sac"], "quantity": 1, "rate_paise": amount,
            "gst_rate_percent": goods["gst_rate_percent"], "charge_kind": "freight", **more}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [si, grs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr(si, "_USE_MOCK", False)
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": "27AAAAA0000A1Z2", "state_code": "27"})
    d.seed("customers", {"id": "CUST", "firm_id": FIRM, "client_id": CLIENT, "name": "Beta Ltd", "gstin": "27BBBBB1111B1ZN", "state_code": "27",
                         "is_active": True})
    seed_standard_coa(d, FIRM, CLIENT)
    for item, name, ledger in (("ROD", "Steel rods", None), ("BOOK", "Printed books", None)):
        d.seed("service_catalogue", {"id": item, "firm_id": FIRM, "client_id": CLIENT, "name": name, "kind": "service", "is_active": True,
                                     "income_account_id": ledger})
    return d


def _invoice(lines, **more):
    return SalesInvoiceIn(client_id=CLIENT, customer_id="CUST", invoice_no="INV-1", invoice_date="2025-06-10", supply_state_code="27", lines=lines, **more)


def _stored(d):
    return list(d.rows("client_sales_invoice_lines"))


def test_a_charge_is_taxed_at_the_rate_of_the_line_it_goes_with_and_is_in_the_value(db):
    made = si.create_invoice(_invoice([GOODS, _charge()]), CALLER)["data"]
    assert made["taxable_amount_paise"] == 1_000_00 + 200_00
    assert made["cgst_paise"] == made["sgst_paise"] == (1_200_00 * 9) // 100
    goods, freight = _stored(db)
    assert (freight["charge_kind"], freight["service_catalogue_id"], freight["is_service"]) == ("freight", None, goods["is_service"])
    assert goods["charge_kind"] is None


@pytest.mark.parametrize("lines, words", [
    ([BOOKS, _charge()], "none has its HSN or SAC code, GST rate and cess rate"),
    ([{**GOODS, "cess_rate_bps": 1200}, _charge()], "none has its HSN or SAC code, GST rate and cess rate"),
    ([_charge()], "none has its HSN"),
    ([GOODS, _charge(quantity=2)], "not a quantity"),
    ([GOODS, _charge(service_catalogue_id="ROD")], "not a quantity"),
    ([GOODS, _charge(cess_specific_paise_per_unit=100)], "charged by quantity"),
])
def test_a_charge_with_nothing_to_go_with_or_that_counts_something_is_refused_on_create_and_on_edit(lines, words):
    for build in (lambda: _invoice(lines), lambda: SalesInvoiceUpdateIn(lines=lines)):
        with pytest.raises(ValidationError) as e:
            build()
        assert words in str(e.value)


def test_an_ordinary_line_still_needs_a_product_and_a_charge_kind_is_one_of_four():
    with pytest.raises(ValidationError):
        _invoice([{**GOODS, "service_catalogue_id": None}])
    with pytest.raises(ValidationError):
        _invoice([GOODS, _charge(charge_kind="demurrage")])
    assert set(oc.LABELS) == set(oc.KINDS)


def test_the_hsn_summary_counts_the_goods_and_adds_the_charge_to_their_value(db):
    """GSTR-1 Table 12: 10 KGS of rods worth 1,200, and no row of one freight."""
    made = si.create_invoice(_invoice([GOODS, _charge(), BOOKS]), CALLER)["data"]
    summary = grs._document_lines(db, "client_sales_invoice_lines", "sales_invoice_id", [made["id"]])[made["id"]]
    rods = [ln for ln in summary if ln.hsn_sac_code == "7214"]
    assert sum(ln.quantity for ln in rods) == 10 and {ln.unit for ln in rods} == {"KGS"}
    assert sum(ln.taxable_paise for ln in rods) == 1_200_00
    assert [ln.quantity for ln in summary if ln.hsn_sac_code == "4901"] == [2]


def test_a_charge_goes_to_the_sales_ledger_of_its_line_unless_it_names_one(db):
    export = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_type": "Revenue", "name": "Rod sales", "is_active": True})
    db.table("service_catalogue").update({"income_account_id": export["id"]}).eq("id", "ROD").execute()
    si.create_invoice(_invoice([GOODS, _charge()]), CALLER)
    assert [ln["income_account_id"] for ln in _stored(db)] == [export["id"]] * 2


def test_an_edit_carries_the_charge_and_an_issued_invoices_documents_are_frozen(db):
    made = si.create_invoice(_invoice([GOODS, _charge()], attachments=[{"name": "PO 44", "url": "https://files.example/po44.pdf"}]), CALLER)["data"]
    stored = db.rows("client_sales_invoices")[0]
    assert stored["attachments"] == [{"name": "PO 44", "url": "https://files.example/po44.pdf"}]
    si.update_invoice(made["id"], SalesInvoiceUpdateIn(lines=[GOODS, _charge(amount=300_00)], attachments=[]), CALLER)
    assert [ln["charge_kind"] for ln in _stored(db)] == [None, "freight"]
    assert db.rows("client_sales_invoices")[0]["attachments"] == [] and db.rows("client_sales_invoices")[0]["taxable_amount_paise"] == 1_300_00
    db.table("client_sales_invoices").update({"status": "issued"}).eq("id", made["id"]).execute()
    with pytest.raises(HTTPException) as e:
        si.update_invoice(made["id"], SalesInvoiceUpdateIn(attachments=[{"name": "Late", "url": "https://files.example/l.pdf"}]), CALLER)
    assert e.value.status_code == 422 and "attachments" in e.value.detail


def test_a_document_kept_with_an_invoice_is_a_safe_link_or_one_of_the_clients_own_files(db):
    with pytest.raises(ValidationError) as e:
        _invoice([GOODS], attachments=[{"name": "PO", "url": "javascript:alert(1)"}])
    assert "http or https" in str(e.value)
    theirs = db.seed("client_documents", {"id": "7f3a1c1e-0000-4000-8000-000000000001", "firm_id": FIRM, "client_id": "OTHER", "deleted_at": None})
    with pytest.raises(HTTPException) as gone:
        si.create_invoice(_invoice([GOODS], attachments=[{"name": "PO", "document_id": theirs["id"]}]), CALLER)
    assert gone.value.status_code == 404 and db.rows("client_sales_invoices") == []
    # The client's own file is taken: the editor uploads to the store this looks in, and to no other.
    ours = db.seed("client_documents", {"id": "7f3a1c1e-0000-4000-8000-000000000002", "firm_id": FIRM, "client_id": CLIENT, "deleted_at": None})
    si.create_invoice(_invoice([GOODS], attachments=[{"name": "PO", "document_id": ours["id"]}]), CALLER)
    assert db.rows("client_sales_invoices")[0]["attachments"] == [{"name": "PO", "document_id": ours["id"]}]


@pytest.mark.parametrize("kind", ["credit", "debit"])
def test_a_note_corrects_a_charge_with_or_without_the_goods_and_takes_the_invoices_ledger(db, monkeypatch, kind):
    """A credit note for freight alone names no product: it is an amount on the invoice's own ledger, and Table 12 counts no quantity for it."""
    mod = cn if kind == "credit" else sdn
    wire_e2e(monkeypatch, db, [mod])
    monkeypatch.setattr(mod, "_USE_MOCK", False)
    rods = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_type": "Revenue", "name": "Rod sales", "is_active": True})
    db.table("service_catalogue").update({"income_account_id": rods["id"]}).eq("id", "ROD").execute()
    made = si.create_invoice(_invoice([GOODS, BOOKS, _charge()]), CALLER)["data"]
    db.table("client_sales_invoices").update({"status": "issued"}).eq("id", made["id"]).execute()
    line = SalesNoteLineIn(**_charge(amount=50_00))
    if kind == "credit":
        note = cn.create_credit_note(cn.CreditNoteIn(client_id=CLIENT, customer_id="CUST", credit_note_date="2025-06-20", sales_invoice_id=made["id"],
                                                     reason="Freight overcharged", lines=[line]), CALLER)["data"]
    else:
        note = sdn.create_sales_debit_note(sdn.SalesDebitNoteIn(client_id=CLIENT, customer_id="CUST", debit_note_date="2025-06-20", sales_invoice_id=made["id"],
                                                                reason="Freight undercharged", lines=[line]), CALLER)["data"]
    stored, = db.rows(f"{'credit' if kind == 'credit' else 'sales_debit'}_note_lines")
    assert (stored["charge_kind"], stored["income_account_id"], stored["taxable_amount_paise"]) == ("freight", rods["id"], 50_00)
    counted, = grs._document_lines(db, f"{'credit' if kind == 'credit' else 'sales_debit'}_note_lines", f"{kind}_note_id", [note["id"]])[note["id"]]
    assert (counted.quantity, counted.unit, counted.taxable_paise) == (0, "OTH", 50_00)
    with pytest.raises(ValidationError):
        SalesNoteLineIn(**_charge(quantity=3))
