"""A purchase bill, a debit note to a supplier and a credit note from one name the client's GST registration they are received under
(POST-B-091: `routers/purchase_bills.py`, `routers/debit_notes.py`, `routers/purchase_credit_notes.py`; the rule is
`domain/gst/registrations.for_document`, held by `test_a_document_names_the_registration_it_is_issued_under.py`).

THE RULES UNDER TEST
    * None chosen is the main registration: nothing is stored and the client's own state decides the tax, as before.
    * An additional registration is stored and its STATE is the recipient's: a Karnataka registration buying from a Maharashtra
      supplier is charged IGST, where the Maharashtra main registration is charged CGST and SGST.
    * A GSTIN the client does not hold is refused in words and nothing is written.
    * A draft bill may change its registration with its lines (inter-State is worked out again from the supplier's state and the new
      one); without them it is refused. A received bill's registration is locked like the rest of its particulars.
    * A note against a bill takes the bill's registration and refuses another; one against none takes its own.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.debit_notes as dn
import routers.purchase_bills as pb
from services.purchase_bills import bill_creation
import routers.purchase_credit_notes as pcn
from models.invoices import PurchaseBillIn, PurchaseBillLineIn, PurchaseBillUpdateIn, PurchaseNoteLineIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLI = "FIRM-P", "CLI-P"
CALLER = {"firm_id": FIRM, "id": "u-p-1", "auth_user_id": "auth-p-1", "email": "ca@p.test", "role": "Partner"}
MAIN, KA, NOBODYS = "27AAPFU0939F1ZV", "29AAPFU0939F1ZR", "24AAPFU0939F1ZX"


def _book(monkeypatch) -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [pb, dn, pcn])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    db.seed("clients", {"id": CLI, "firm_id": FIRM, "client_name": "Acme", "gstin": MAIN, "state_code": "27"})
    db.seed("client_gst_registrations", {"id": "REG-KA", "firm_id": FIRM, "client_id": CLI, "gstin": KA, "state_code": "29",
                                         "registration_type": "regular", "filing_frequency": "monthly", "deleted_at": None})
    db.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": CLI, "name": "Pune Traders", "state_code": "27",
                        "gstin": "27AAACB1234B1ZM", "tds_applicable": False})
    seed_standard_coa(db, FIRM, CLI)
    db.seed("service_catalogue", {"id": "SVC", "firm_id": FIRM, "client_id": CLI, "name": "Materials", "kind": "good"})
    return db


def _line(rate=100_000):
    return PurchaseBillLineIn(service_catalogue_id="SVC", description="mat", rate_paise=rate, quantity=1, gst_rate_percent=18.0)


def _bill(n=1, **kw):
    return bill_creation.create_purchase_bill(PurchaseBillIn(client_id=CLI, vendor_id="VEND", bill_date="2026-11-10", bill_no=f"B-{n}",
                                                  lines=[_line()], **kw), CALLER)["data"]


def test_a_bill_under_the_main_registration_stores_none_and_is_charged_cgst_and_sgst(monkeypatch):
    _book(monkeypatch)
    bill = _bill()
    assert bill["registration_gstin"] is None and bill["is_interstate"] is False and bill["igst_paise"] == 0
    assert _bill(2, registration_gstin=MAIN)["registration_gstin"] is None


def test_a_bill_received_in_a_second_state_is_charged_igst(monkeypatch):
    db = _book(monkeypatch)
    bill = _bill(registration_gstin=KA)
    assert bill["registration_gstin"] == KA and bill["is_interstate"] is True and bill["igst_paise"] == 18_000
    assert db.rows("purchase_bills")[0]["registration_gstin"] == KA


def test_a_registration_the_client_does_not_hold_is_refused_and_nothing_is_written(monkeypatch):
    db = _book(monkeypatch)
    with pytest.raises(HTTPException) as e:
        _bill(registration_gstin=NOBODYS)
    assert e.value.status_code == 422 and "is not a GST registration of this client" in e.value.detail
    assert db.rows("purchase_bills") == []


def test_a_draft_bill_moves_to_another_registration_with_its_lines_and_a_received_one_does_not(monkeypatch):
    db = _book(monkeypatch)
    bill = _bill()
    with pytest.raises(HTTPException) as e:
        pb.update_purchase_bill(bill["id"], PurchaseBillUpdateIn(registration_gstin=KA), CALLER)
    assert e.value.status_code == 422 and "send the lines" in e.value.detail
    pb.update_purchase_bill(bill["id"], PurchaseBillUpdateIn(registration_gstin=KA, lines=[_line()]), CALLER)
    row = db.rows("purchase_bills")[0]
    assert row["registration_gstin"] == KA and row["is_interstate"] is True and row["igst_paise"] == 18_000
    assert pb.receive_purchase_bill(bill["id"], CALLER)["success"] is True
    with pytest.raises(HTTPException) as e:
        pb.update_purchase_bill(bill["id"], PurchaseBillUpdateIn(registration_gstin=MAIN), CALLER)
    assert e.value.status_code == 422 and "registration_gstin" in e.value.detail


def _note_line():
    return PurchaseNoteLineIn(service_catalogue_id="SVC", description="mat", rate_paise=10_000, quantity=1, gst_rate_percent=18.0)


def _debit(**kw):
    return dn.create_debit_note(dn.DebitNoteIn(client_id=CLI, vendor_id="VEND", debit_note_date="2026-11-20",
                                               lines=[_note_line()], **kw), CALLER)["data"]


def _credit(**kw):
    return pcn.create_purchase_credit_note(pcn.PurchaseCreditNoteIn(client_id=CLI, vendor_id="VEND", credit_note_date="2026-11-20",
                                                                    lines=[_note_line()], **kw), CALLER)["data"]


@pytest.mark.parametrize("make", [_debit, _credit], ids=["debit-note", "credit-note"])
def test_a_note_against_a_bill_takes_its_registration_and_refuses_another(monkeypatch, make):
    _book(monkeypatch)
    ka_bill = _bill(registration_gstin=KA)
    assert make(purchase_bill_id=ka_bill["id"])["registration_gstin"] == KA
    with pytest.raises(HTTPException) as e:
        make(purchase_bill_id=ka_bill["id"], registration_gstin=MAIN)
    assert e.value.status_code == 422 and f"the bill recorded under {KA}" in e.value.detail
    assert make(registration_gstin=KA)["registration_gstin"] == KA
    assert make()["registration_gstin"] is None
