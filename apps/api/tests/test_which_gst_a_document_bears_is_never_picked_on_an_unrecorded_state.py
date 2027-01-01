"""IGST, or CGST with SGST, is not picked on a State nobody recorded (POST-A-998, 1-1-2027).

The owner's rule is "never assume anything". Every one of these documents had a box, "Inter-State", that started unticked, and an unticked box was saved as CGST and SGST
whatever the two States were; a sales credit note against no invoice took CGST and SGST always; and where a State was missing the engine itself answered "intra-State".
A document in the wrong heads is a wrong line in the return, and the buyer's credit is in the wrong head too.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.gst import inter_state
from services import tax_heads_service as heads
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "F1", "CL-1"
TAXED = [{"description": "Steel", "quantity": 1, "rate_paise": 100_00, "gst_rate_percent": 18}]
UNTAXED = [{"description": "Steel", "quantity": 1, "rate_paise": 100_00, "gst_rate_percent": 0}]


def _books(client_state="27", party_state="29", **party) -> FakeDB:
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "state_code": client_state, "gstin": None})
    db.seed("customers", {"id": "C", "firm_id": FIRM, "client_id": CLIENT, "state_code": party_state, "gstin": None, "address": "12 Market Road", **party})
    db.seed("vendors", {"id": "V", "firm_id": FIRM, "client_id": CLIENT, "state_code": party_state, "gstin": None, "residential_status": None, **party})
    db.seed("client_sales_invoices", {"id": "INV", "firm_id": FIRM, "client_id": CLIENT, "is_interstate": True})
    db.seed("purchase_bills", {"id": "BILL", "firm_id": FIRM, "client_id": CLIENT, "is_interstate": False})
    return db


SIDES = [("sale", "C", "INV"), ("purchase", "V", "BILL")]


@pytest.mark.parametrize("side,party,_document", SIDES)
def test_the_two_states_answer_where_nobody_says(side, party, _document):
    assert heads.settle(_books("27", "29"), FIRM, CLIENT, side=side, party_id=party, lines=TAXED) is True
    assert heads.settle(_books("27", "27"), FIRM, CLIENT, side=side, party_id=party, lines=TAXED) is False


@pytest.mark.parametrize("side,party,_document", SIDES)
@pytest.mark.parametrize("client_state,party_state,whose", [(None, "27", "this client"), ("27", None, None), (None, None, None)])
def test_a_missing_state_refuses_a_document_with_tax_and_says_whose_to_record(side, party, _document, client_state, party_state, whose):
    db = _books(client_state, party_state)
    with pytest.raises(HTTPException) as e:
        heads.settle(db, FIRM, CLIENT, side=side, party_id=party, lines=TAXED)
    assert e.value.status_code == 422
    other = "the customer" if side == "sale" else "this supplier"
    assert (whose or other) in e.value.detail and "is not known" in e.value.detail and "Record the State or the GSTIN" in e.value.detail
    # No tax, no heads to choose: it is saved.
    assert heads.settle(db, FIRM, CLIENT, side=side, party_id=party, lines=UNTAXED) is False


@pytest.mark.parametrize("side,party,document", SIDES)
def test_a_note_is_in_the_heads_of_the_document_it_corrects_whatever_is_said(side, party, document):
    """CGST Act section 34 corrects the tax THAT document charged, and the document answers even where no State is recorded."""
    db = _books(None, None)
    of_the_document = side == "sale"
    for said in (None, True, False):
        found = heads.heads_of(db, FIRM, CLIENT, side=side, party_id=party, document_id=document, said=said)
        assert (found.inter_state, found.by) == (of_the_document, "document"), said
    assert "section 34" in found.said


def test_a_customer_with_no_address_at_all_is_supplied_where_the_client_is_by_the_acts_own_rule():
    """IGST Act sections 10(1)(ca) and 12(2)(b): the sale across the counter. An address with no State is an address, and the rule does not reach it."""
    db = _books("27", None, address=None)
    found = heads.heads_of(db, FIRM, CLIENT, side="sale", party_id="C")
    assert (found.inter_state, found.by) == (False, "states") and "10(1)(ca)" in found.said and "Record the customer's State if it is another" in found.said
    for part in ({"city": "Pune"}, {"pincode": "411001"}, {"state": "Karnataka"}):
        assert heads.heads_of(_books("27", None, **{"address": None, **part}), FIRM, CLIENT, side="sale", party_id="C").inter_state is None, part


def test_what_a_person_said_stands_over_the_two_states():
    """A hotel or a building is somewhere other than the customer, and no record shows it."""
    db = _books("27", "29")
    assert heads.settle(db, FIRM, CLIENT, side="sale", party_id="C", lines=TAXED, said=False) is False
    assert heads.settle(_books(None, None), FIRM, CLIENT, side="sale", party_id="C", lines=TAXED, said=True) is True


def test_another_firms_party_answers_nothing():
    db = _books("27", "29")
    found = heads.heads_of(db, "F2", CLIENT, side="sale", party_id="C", document_id="INV")
    assert (found.inter_state, found.by) == (None, "nobody")


def test_what_is_bought_from_outside_india_is_inter_state_before_any_state_is_read():
    """IGST Act section 7(2) and (4). One that is registered here supplies from its State, and the two States answer."""
    abroad = _books("27", None, residential_status="non_resident")
    found = heads.heads_of(abroad, FIRM, CLIENT, side="purchase", party_id="V")
    assert (found.inter_state, found.said) == (True, inter_state.IMPORTED)
    here = _books("27", None, residential_status="non_resident", gstin="27AAPFU0939F1ZV")
    assert heads.heads_of(here, FIRM, CLIENT, side="purchase", party_id="V").inter_state is False


def test_the_registration_a_note_is_issued_under_is_the_state_it_leaves_from():
    db = _books("27", "29")
    assert heads.settle(db, FIRM, CLIENT, side="sale", party_id="C", lines=TAXED, registration_state="29") is False


# ── a draft being edited ─────────────────────────────────────────

def _note(**kw) -> dict:
    return {"client_id": CLIENT, "status": "draft", "customer_id": "C", "sales_invoice_id": None, "is_interstate": True, "total_gst_paise": 18_00, **kw}


def _edited(db, note, data, lines=None, cleared=False) -> dict:
    heads.of_an_edited_note(db, FIRM, side="sale", note=note, data=data, lines=lines, cleared=cleared)
    return data


def test_an_edit_that_would_change_the_heads_is_refused_without_its_lines():
    db = _books("27", "27")
    with pytest.raises(HTTPException) as e:
        _edited(db, _note(sales_invoice_id="INV"), {"sales_invoice_id": None}, cleared=True)
    assert "Send the lines with it" in e.value.detail
    assert _edited(db, _note(sales_invoice_id="INV"), {"sales_invoice_id": None}, lines=TAXED, cleared=True)["is_interstate"] is False


def test_an_edit_of_the_lines_alone_keeps_what_the_note_was():
    db = _books("27", "27")
    assert _edited(db, _note(), {}, lines=TAXED) == {"is_interstate": True}


def test_an_edit_of_neither_asks_nothing():
    assert _edited(_books(None, None), _note(), {"reason": "x"}) == {"reason": "x"}


@pytest.mark.parametrize("status", ["posted", "issued", "sent"])
def test_an_issued_note_is_asked_nothing(status):
    assert _edited(_books(None, None), _note(status=status), {"sales_invoice_id": None}, cleared=True) == {"sales_invoice_id": None}


# ── a challan and an order ───────────────────────────────────────

def _goes(db, **challan):
    return heads.movement(db, FIRM, CLIENT, challan).inter_state


def test_where_the_goods_of_a_challan_go_is_read_off_whoever_they_go_to():
    """The e-way bill of goods sent for job work turns on it whatever they are worth (CGST Rule 138(1), third proviso)."""
    assert _goes(_books("27", "29"), customer_id="C") is True
    assert _goes(_books("27", "27"), customer_id="C") is False
    assert _goes(_books("27", "29"), vendor_id="V") is True
    assert _goes(_books("27", None), consignee_gstin="29AABCU9603R1ZJ") is True
    assert _goes(_books("27", "27"), customer_id="C", place_of_supply="29") is True, "the place the challan states is the place"


def test_a_challan_that_names_only_its_order_goes_to_whoever_ordered():
    db = _books("27", "29")
    db.seed("sales_orders", {"id": "SO", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "C"})
    assert heads.movement(db, FIRM, CLIENT, {"order_id": "SO"}).inter_state is True
    assert heads.movement(db, FIRM, "another", {"order_id": "SO"}).inter_state is None, "another client's order was read"


@pytest.mark.parametrize("client_state,party_state,challan,words", [
    (None, "27", {"customer_id": "C"}, "No State is recorded for this client"),
    ("27", None, {"customer_id": "C"}, "No State is recorded for the person the goods go to"),
    ("27", None, {}, "No State is recorded for the person the goods go to"),
    ("27", "27", {"customer_id": "C", "consignee_gstin": "29AABCU9603R1ZJ"}, "are in different States"),
])
def test_a_challan_whose_states_do_not_answer_is_asked_even_where_it_carries_no_tax(client_state, party_state, challan, words):
    db = _books(client_state, party_state, address=None)
    with pytest.raises(HTTPException) as e:
        heads.of_a_movement(db, FIRM, CLIENT, challan)
    assert words in e.value.detail and "Yes, to another State" in e.value.detail
    assert heads.of_a_movement(db, FIRM, CLIENT, {**challan, "is_inter_state": False}) is False
    assert heads.of_a_movement(db, FIRM, CLIENT, {**challan, "is_inter_state": True}) is True


def test_an_order_edited_keeps_its_heads_unless_the_party_moves():
    db = _books("27", "27")
    row = {"client_id": CLIENT, "customer_id": "OLD", "is_inter_state": True}
    assert heads.of_an_edited_order(db, FIRM, side="sale", row={**row, "customer_id": "C"}, fields={}, lines=TAXED) is True
    assert heads.of_an_edited_order(db, FIRM, side="sale", row=row, fields={"customer_id": "C"}, lines=TAXED) is False
