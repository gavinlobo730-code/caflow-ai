"""A sales invoice, a credit note and a debit note to a customer name the client's GST registration they are issued under (POST-B-091:
`domain/gst/registrations.for_document`, `services/document_registration.py`, the three sales routers, the invoice PDF and the
registration's withdrawal).

THE RULES UNDER TEST (the owner's decision of 29 November 2026: each document names its registration, defaulting to the main one)
    * None chosen is the main registration: nothing is stored, nothing is read, the client's own state decides the tax as before.
    * An additional registration is stored and its STATE is the supplier's: a Karnataka registration selling to a Maharashtra customer
      charges IGST, where the Maharashtra main registration charges CGST and SGST.
    * A GSTIN the client does not hold is refused in words and nothing is written; naming the main GSTIN is choosing the main
      registration (stored as none). An additional registration recorded as starting after, or ending before, the document's date
      is refused; the main one is not asked about dates.
    * A draft may change its registration with its lines (the tax is worked out again from the new state); without them it is refused.
      An issued invoice's registration is Rule 46 content and is refused like the rest.
    * A credit or debit note against an invoice takes the invoice's registration and refuses another; one against none takes its own.
    * The tax invoice prints the GSTIN it was issued under, with that registration's own address, or reports the address as missing.
    * A registration a document names is not withdrawn.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.gst import registrations as reg
from models.invoices import InvoiceLineIn, SalesInvoiceIn, SalesInvoiceUpdateIn
from services import document_registration
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLI = "FIRM-R", "CLI-R"
CALLER = {"firm_id": FIRM, "id": "u-r-1", "auth_user_id": "auth-r-1", "email": "ca@r.test", "role": "Partner"}
MAIN = "27AAPFU0939F1ZV"        # Maharashtra
KA = "29AAPFU0939F1ZR"          # Karnataka, an additional registration
TN = "33AAPFU0939F1ZS"          # Tamil Nadu, recorded from 1 January 2027
NOBODYS = "24AAPFU0939F1ZX"
DISTRIBUTOR = "27AAPFU0939F2ZU"  # an Input Service Distributor in Maharashtra

CLIENT_ROW = {"id": CLI, "firm_id": FIRM, "client_name": "Acme", "legal_name": "Acme Private Limited", "gstin": MAIN,
              "state_code": "27"}
KA_ROW = {"id": "REG-KA", "firm_id": FIRM, "client_id": CLI, "gstin": KA, "state_code": "29", "registration_type": "regular",
          "filing_frequency": "monthly", "address_line1": "12 MG Road", "city": "Bengaluru", "pincode": "560001",
          "deleted_at": None}
TN_ROW = {"id": "REG-TN", "firm_id": FIRM, "client_id": CLI, "gstin": TN, "state_code": "33", "registration_type": "regular",
          "filing_frequency": "monthly", "effective_from": "2027-01-01", "deleted_at": None}
ISD_ROW = {"id": "REG-ISD", "firm_id": FIRM, "client_id": CLI, "gstin": DISTRIBUTOR, "state_code": "27", "registration_type": "input_service_distributor",
           "filing_frequency": "monthly", "deleted_at": None}


# ═══ The rule ═════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_none_chosen_is_the_main_registration_and_an_unregistered_client_has_none():
    assert reg.for_document(CLIENT_ROW, [KA_ROW], None).is_primary
    assert reg.for_document({**CLIENT_ROW, "gstin": None}, [], None) is None
    with pytest.raises(ValueError, match="no GST registration recorded"):
        reg.for_document({**CLIENT_ROW, "gstin": None}, [], KA)


def test_a_gstin_the_client_does_not_hold_is_refused_and_the_registrations_are_named():
    with pytest.raises(ValueError) as e:
        reg.for_document(CLIENT_ROW, [KA_ROW], NOBODYS)
    assert NOBODYS in str(e.value) and KA in str(e.value) and MAIN in str(e.value)


def test_an_additional_registration_not_in_force_on_the_day_is_refused_and_the_main_one_is_not_asked():
    with pytest.raises(ValueError, match="from 01 Jan 2027"):
        reg.for_document(CLIENT_ROW, [TN_ROW], TN, on="2026-12-15")
    assert reg.for_document(CLIENT_ROW, [TN_ROW], TN, on="2027-01-01").gstin == TN
    ended = {**KA_ROW, "effective_to": "2026-10-31"}
    with pytest.raises(ValueError, match="ended on 31 Oct 2026"):
        reg.for_document(CLIENT_ROW, [ended], KA, on="2026-11-01")
    dated = {**CLIENT_ROW, "gst_registration_date": "2027-06-01"}
    assert reg.for_document(dated, [], MAIN, on="2020-01-01").is_primary


def test_a_document_with_none_stored_belongs_to_the_main_registration():
    main, ka = reg.all_registrations(CLIENT_ROW, [KA_ROW])
    assert reg.belongs_to(None, main) and not reg.belongs_to(None, ka)
    assert reg.belongs_to(KA, ka) and not reg.belongs_to(KA, main)


# ═══ A sales invoice ══════════════════════════════════════════════════════════════════════════════════════════════════

import routers.credit_notes as cn            # noqa: E402
import routers.sales_debit_notes as sdn      # noqa: E402
import routers.sales_invoices as si          # noqa: E402
from routers.credit_notes import CreditNoteIn                    # noqa: E402
from routers.sales_debit_notes import SalesDebitNoteIn           # noqa: E402


def _book(monkeypatch) -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [si, cn, sdn])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    db.seed("clients", dict(CLIENT_ROW))
    db.seed("client_gst_registrations", dict(KA_ROW))
    db.seed("client_gst_registrations", dict(TN_ROW))
    db.seed("client_gst_registrations", dict(ISD_ROW))
    db.seed("customers", {"id": "CUST", "firm_id": FIRM, "client_id": CLI, "name": "Buyer", "state_code": "27",
                          "gstin": "27AAACB1234B1ZM", "is_active": True})
    seed_standard_coa(db, FIRM, CLI)
    db.seed("service_catalogue", {"id": "ITEM", "firm_id": FIRM, "client_id": CLI, "name": "Consulting", "kind": "service",
                                  "hsn_sac": "998311", "default_rate_paise": 100_000, "unit": "NOS", "is_active": True})
    return db


def _line(rate=100_000):
    return InvoiceLineIn(service_catalogue_id="ITEM", description="Consulting", hsn_sac="998311", quantity=1, rate_paise=rate,
                         gst_rate_percent=18.0)


def _invoice(n=1, **kw):
    return si.create_invoice(SalesInvoiceIn(client_id=CLI, customer_id="CUST", invoice_date="2026-11-10", due_date="2026-12-10",
                                            invoice_no=f"R-{n:03d}", lines=[_line()], **kw), CALLER)["data"]


def test_an_invoice_under_the_main_registration_stores_none_and_charges_cgst_and_sgst(monkeypatch):
    db = _book(monkeypatch)
    inv = _invoice()
    assert inv["registration_gstin"] is None and inv["igst_paise"] == 0 and inv["cgst_paise"] == inv["sgst_paise"] == 9_000
    named_main = _invoice(2, registration_gstin=f" {MAIN.lower()} ")
    assert named_main["registration_gstin"] is None, "naming the main GSTIN is choosing the main registration"
    assert [r["registration_gstin"] for r in db.rows("client_sales_invoices")] == [None, None]


def test_an_invoice_under_a_second_state_is_supplied_from_it_and_charges_igst(monkeypatch):
    db = _book(monkeypatch)
    inv = _invoice(registration_gstin=KA)
    assert inv["registration_gstin"] == KA and inv["is_interstate"] is True
    assert inv["igst_paise"] == 18_000 and inv["cgst_paise"] == inv["sgst_paise"] == 0
    assert db.rows("client_sales_invoices")[0]["registration_gstin"] == KA


@pytest.mark.parametrize("gstin, words", [(NOBODYS, "is not a GST registration of this client"), (TN, "from 01 Jan 2027"), (DISTRIBUTOR, "It does not sell")],
                         ids=["not-held", "not-yet-in-force", "a-distributor-does-not-sell"])
def test_a_registration_the_invoice_cannot_be_issued_under_is_refused_and_nothing_is_written(monkeypatch, gstin, words):
    db = _book(monkeypatch)
    with pytest.raises(HTTPException) as e:
        _invoice(registration_gstin=gstin)
    assert e.value.status_code == 422 and words in e.value.detail
    assert db.rows("client_sales_invoices") == []


def test_a_suppliers_bill_may_name_a_distributor_and_a_sale_or_its_note_may_not(monkeypatch):
    """CGST Act section 2(61): a distributor is an office that receives invoices for input services. It sells nothing (POST-B-102)."""
    db = _book(monkeypatch)
    assert document_registration.choose(db, FIRM, CLI, DISTRIBUTOR, on="2026-11-10", receiving=True).stored == DISTRIBUTOR
    for original, taken in ((document_registration.PURCHASE_BILL, True), (document_registration.SALES_INVOICE, False)):
        ask = dict(original_table=original, original_id=None, chosen=DISTRIBUTOR, on="2026-11-10", note="note")
        if taken:
            assert document_registration.for_note(db, FIRM, CLI, **ask).stored == DISTRIBUTOR
        else:
            with pytest.raises(HTTPException) as e:
                document_registration.for_note(db, FIRM, CLI, **ask)
            assert e.value.status_code == 422 and "section 2(61)" in e.value.detail
    # A supplier's note against a bill the distributor received follows it, and naming the distributor again is the same choice.
    db.seed("purchase_bills", {"id": "PB-ISD", "firm_id": FIRM, "client_id": CLI, "registration_gstin": DISTRIBUTOR})
    for chosen in (None, DISTRIBUTOR):
        assert document_registration.for_note(db, FIRM, CLI, original_table=document_registration.PURCHASE_BILL, original_id="PB-ISD", chosen=chosen, on="2026-11-10",
                                              note="note").stored == DISTRIBUTOR
    distributor = next(r for r in reg.all_registrations(CLIENT_ROW, [ISD_ROW]) if r.gstin == DISTRIBUTOR)
    assert distributor.label == f"{DISTRIBUTOR} · Input Service Distributor", "a person choosing it is told what it is"


def _edit(invoice_id, **kw):
    return si.update_invoice(invoice_id, SalesInvoiceUpdateIn(**kw), CALLER)["data"]


def test_a_draft_moves_to_another_registration_with_its_lines_and_the_tax_is_worked_out_again(monkeypatch):
    db = _book(monkeypatch)
    inv = _invoice()
    with pytest.raises(HTTPException) as e:
        _edit(inv["id"], registration_gstin=KA)
    assert e.value.status_code == 422 and "send the lines" in e.value.detail
    _edit(inv["id"], registration_gstin=KA, lines=[_line()])
    row = db.rows("client_sales_invoices")[0]
    assert row["registration_gstin"] == KA and row["is_interstate"] is True and row["igst_paise"] == 18_000
    _edit(inv["id"], registration_gstin=MAIN, lines=[_line()])
    row = db.rows("client_sales_invoices")[0]
    assert row["registration_gstin"] is None and row["is_interstate"] is False and row["cgst_paise"] == 9_000


def test_an_issued_invoices_registration_is_rule_46_content_and_is_refused(monkeypatch):
    _book(monkeypatch)
    inv = _invoice()
    assert si.issue_invoice(inv["id"], CALLER)["success"]
    with pytest.raises(HTTPException) as e:
        _edit(inv["id"], registration_gstin=KA)
    assert e.value.status_code == 422 and "registration_gstin" in e.value.detail


# ═══ The notes ════════════════════════════════════════════════════════════════════════════════════════════════════════

def _credit(**kw):
    return cn.create_credit_note(CreditNoteIn(client_id=CLI, customer_id="CUST", credit_note_date="2026-11-20",
                                              lines=[_line(10_000)], **kw), CALLER)["data"]


def _debit(**kw):
    return sdn.create_sales_debit_note(SalesDebitNoteIn(client_id=CLI, customer_id="CUST", debit_note_date="2026-11-20",
                                                        lines=[_line(10_000)], **kw), CALLER)["data"]


@pytest.mark.parametrize("make", [_credit, _debit], ids=["credit-note", "debit-note"])
def test_a_note_against_an_invoice_takes_its_registration_and_refuses_another(monkeypatch, make):
    db = _book(monkeypatch)
    ka_invoice = _invoice(registration_gstin=KA)
    note = make(sales_invoice_id=ka_invoice["id"])
    assert note["registration_gstin"] == KA
    assert make(sales_invoice_id=ka_invoice["id"], registration_gstin=KA)["registration_gstin"] == KA
    before = len(db.rows("credit_notes")) + len(db.rows("sales_debit_notes"))
    with pytest.raises(HTTPException) as e:
        make(sales_invoice_id=ka_invoice["id"], registration_gstin=MAIN)
    assert e.value.status_code == 422 and f"recorded under {KA}" in e.value.detail
    assert len(db.rows("credit_notes")) + len(db.rows("sales_debit_notes")) == before
    main_invoice = _invoice(2)
    with pytest.raises(HTTPException) as e:
        make(sales_invoice_id=main_invoice["id"], registration_gstin=KA)
    assert "the client's main registration" in e.value.detail
    assert make(sales_invoice_id=main_invoice["id"], registration_gstin=MAIN)["registration_gstin"] is None


@pytest.mark.parametrize("make", [_credit, _debit], ids=["credit-note", "debit-note"])
def test_a_note_against_no_invoice_takes_the_registration_chosen(monkeypatch, make):
    _book(monkeypatch)
    assert make(registration_gstin=KA)["registration_gstin"] == KA
    assert make()["registration_gstin"] is None
    with pytest.raises(HTTPException):
        make(registration_gstin=NOBODYS)


def test_a_draft_credit_note_follows_the_invoice_it_is_moved_to(monkeypatch):
    db = _book(monkeypatch)
    from routers.credit_notes import CreditNoteUpdateIn
    note = _credit(sales_invoice_id=_invoice()["id"])
    ka_invoice = _invoice(2, registration_gstin=KA)
    cn.update_credit_note(note["id"], CreditNoteUpdateIn(sales_invoice_id=ka_invoice["id"], lines=[_line(10_000)]), CALLER)
    assert db.rows("credit_notes")[0]["registration_gstin"] == KA
    with pytest.raises(HTTPException):
        cn.update_credit_note(note["id"], CreditNoteUpdateIn(registration_gstin=MAIN), CALLER)


# ═══ The tax invoice, and the registration's withdrawal ═══════════════════════════════════════════════════════════════

def test_the_tax_invoice_prints_the_registration_it_was_issued_under_with_its_own_address(monkeypatch):
    from services.invoice_pdf_service import _address_lines, _supplier_under_registration
    db = _book(monkeypatch)
    assert _supplier_under_registration(db, FIRM, dict(CLIENT_ROW), None) == CLIENT_ROW
    ka = _supplier_under_registration(db, FIRM, dict(CLIENT_ROW), KA)
    assert ka["gstin"] == KA and ka["legal_name"] == "Acme Private Limited"
    assert _address_lines(ka) == ["12 MG Road", "Bengaluru, Karnataka - 560001"]
    db.seed("client_gst_registrations", {**TN_ROW, "id": "REG-TN2", "gstin": "33AAPFU0939F2ZR", "effective_from": None})
    bare = _supplier_under_registration(db, FIRM, {**CLIENT_ROW, "address_line1": "Head office, Mumbai"}, "33AAPFU0939F2ZR")
    assert _address_lines(bare) == ["Tamil Nadu"], "no Mumbai address beside a Tamil Nadu GSTIN"


def test_a_registration_a_document_names_is_not_withdrawn(monkeypatch):
    from services import client_gst_registration_service as svc
    db = _book(monkeypatch)
    _invoice(registration_gstin=KA)
    with pytest.raises(HTTPException) as e:
        svc.withdraw(db, FIRM, "REG-KA", client_id=CLI)
    assert e.value.status_code == 409 and "sales invoices" in e.value.detail
    assert db.rows("client_gst_registrations")[0].get("deleted_at") is None
    svc.withdraw(db, FIRM, "REG-TN", client_id=CLI)                  # nothing names it


def test_the_tax_invoice_pdf_asks_the_registration_before_it_renders():
    """The renderer is handed the supplier the INVOICE's registration gives, not the client row as read: the call sits between the
    supplier read and the render, in the one function that builds a client's own tax invoice."""
    import ast
    import inspect
    from services import invoice_pdf_service as pdf
    tree = ast.parse(inspect.getsource(pdf.get_sales_invoice_pdf))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_supplier_under_registration"]
    assert len(calls) == 1 and ast.unparse(calls[0].args[-1]) == "data.get('registration_gstin')"

