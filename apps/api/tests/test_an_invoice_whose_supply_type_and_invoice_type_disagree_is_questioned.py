"""An invoice whose supply type, invoice type and place of supply disagree is questioned while it can still be changed (POST-A-854).

Since 24-12-2026 the GSTR-3B row follows the GSTR-1 table, so an SEZ supply or an export left at "Taxable" is declared in the right row.
The invoice itself still saved with its boxes disagreeing and nothing said so. A warning, never a refusal.
"""
from __future__ import annotations

import itertools

import pytest

from domain.gst import supply_classification as SC
from routers import sales_invoices as si
from services.sales_invoices import invoice_scope
from services.gst_return_service import _supply_type_on_the_gstr3b
from tests import stores

CALLER = {"auth_user_id": "a1", "id": "u1", "firm_id": "f1", "role": "Partner", "permissions": None}
SUPPLY = ("taxable", "zero_rated", "nil_rated", "exempt", "non_gst")
KIND = ("Regular", "SEZ_with_payment", "SEZ_without_payment", "Deemed_export")


def _say(stype="taxable", itype="Regular", pos="27", **over):
    return SC.classification_notice(supply_type=stype, invoice_type=itype, place_of_supply=pos, **over)


@pytest.mark.parametrize("stype, itype, pos", [
    ("taxable", "Regular", "27"), ("taxable", "Regular", None), (None, None, None), ("nil_rated", "Regular", "27"), ("exempt", "Regular", "96"),
    ("zero_rated", "Regular", "96"), ("zero_rated", "SEZ_with_payment", "27"), ("zero_rated", "SEZ_without_payment", "29"),
    ("taxable", "Deemed_export", "27"),
])
def test_boxes_that_agree_say_nothing(stype, itype, pos):
    assert SC.classification_notice(supply_type=stype, invoice_type=itype, place_of_supply=pos) is None


@pytest.mark.parametrize("stype, itype, pos, says", [
    ("taxable", "SEZ_with_payment", "27", "Set the Supply Type to Zero-rated, or the Invoice Type to Regular"),
    ("taxable", "SEZ_without_payment", "27", "section 16(1)"),
    ("taxable", "Regular", "96", "correct the place of supply"),
    ("zero_rated", "Deemed_export", "27", "Set the Supply Type to Taxable"),
    ("exempt", "SEZ_with_payment", "27", "Table 8 and not in Table 6B"),
    ("nil_rated", "Deemed_export", "27", "Table 8 and not in Table 6C"),
])
def test_boxes_that_disagree_name_what_to_set(stype, itype, pos, says):
    assert says in _say(stype, itype, pos)


def test_tax_the_zero_rated_row_cannot_hold_is_named():
    for stype, itype, pos in (("taxable", "SEZ_with_payment", "27"), ("zero_rated", "Regular", "27"), ("taxable", "Regular", "96")):
        assert "inter-State (IGST Act section 7(5))" in _say(stype, itype, pos, has_central_or_state_tax=True)
    assert _say(has_central_or_state_tax=True, has_cess=True) is None, "an ordinary sale carries both"
    assert _say("taxable", "Deemed_export", "27", has_central_or_state_tax=True) is None, "a deemed export inside the State bears both"
    assert "carries a cess" in _say("taxable", "SEZ_with_payment", "27", has_cess=True)
    assert _say("zero_rated", "SEZ_with_payment", "27", has_cess=True) is None


def test_every_invoice_whose_return_row_is_not_the_supply_type_it_shows_is_questioned():
    """The link to the return itself: wherever the GSTR-3B row differs from the supply type on the invoice, the notice says so."""
    for stype, itype, pos in itertools.product(SUPPLY, KIND, ("27", "96")):
        if _supply_type_on_the_gstr3b(stype, itype, pos) != stype:
            assert _say(stype, itype, pos), (stype, itype, pos)


def test_the_saved_invoice_and_the_editor_say_the_same_sentence(monkeypatch):
    row = {"id": "INV-SEZ", "firm_id": "f1", "client_id": "c1", "invoice_date": "2026-06-10", "supply_type": "taxable",
           "invoice_type": "SEZ_with_payment", "supply_state_code": "27", "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 1800_00}
    stores.CLIENT_SALES_INVOICES.hold([row, {**row, "id": "INV-OK", "supply_type": "zero_rated"}])
    stores.CLIENT_SALES_INVOICE_LINES.hold([])
    monkeypatch.setattr(invoice_scope, "_assert_invoice_scope", lambda *a, **k: None)
    saved = si.get_invoice("INV-SEZ", current_user=CALLER)["data"]["classification_notice"]
    asked = si.classification_notice(supply_type="taxable", invoice_type="SEZ_with_payment", place_of_supply="27",
                                     has_central_or_state_tax=False, has_cess=False, ecommerce_supply=None, invoice_date=None, has_tax=False,
                                     current_user=CALLER)["data"]["notice"]
    assert saved == asked and "Zero-rated" in saved
    assert si.get_invoice("INV-OK", current_user=CALLER)["data"]["classification_notice"] is None


def test_the_question_is_a_route_of_its_own_and_not_an_invoice_id():
    paths = [r.path for r in si.router.routes if "GET" in getattr(r, "methods", ())]
    assert paths.index(next(p for p in paths if p.endswith("/classification-notice"))) < paths.index(
        next(p for p in paths if p.endswith("/{invoice_id}")))
