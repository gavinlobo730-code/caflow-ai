"""What a printed sales document is called, and the words the law puts on it (POST-A-919).

WHAT WAS WRONG
    Every sale printed as "TAX INVOICE ... read with Rule 46": an exempt sale, a composition dealer's sale, and a sale by a client with no GST registration at all. CGST
    s.31(3)(c) wants a bill of supply INSTEAD of a tax invoice for the first two, and s.31(1) and (2) give a tax invoice to a registered person only. An export and a
    supply to a Special Economic Zone printed without the endorsement Rule 46 puts on them.

WHAT THIS HOLDS
    The texts are read from the stored Act and Rules, so the quoted words are theirs. Nothing here refuses: a document that charges tax is never called a bill of supply,
    and what contradicts what is said to the CA.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.gst import ecommerce_operator as eco, supply_document as sd
from domain.gst.registrations import COMPOSITION, REGULAR
from services import supply_document_service
from services.invoice_pdf_service import build_sales_invoice_pdf, get_sales_invoice_pdf
from tests.test_sales_invoice_pdf_supplier import CLIENT, CUSTOMER, _db_with, _invoice, _pdf_text
from tests.e2e_harness import FakeDB

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
CASH = {**CUSTOMER, "gstin": None}
NO_TAX = {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "total_paise": 100_000_00}


def _of(invoice, **over):
    given = {"registration_type": REGULAR, "supplier_registered": True, "buyer_registered": True, **over}
    return sd.document_for(invoice, invoice.get("lines") or [], **given)


def _line(rate, tax=0):
    return {"description": "x", "hsn_sac": "1006", "gst_rate_bps": rate, "taxable_amount_paise": 50_000_00, "cgst_paise": tax // 2, "sgst_paise": tax // 2, "igst_paise": 0}


def _source(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_words_are_the_texts_own():
    act = _source("gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt")
    rules = _source("gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt")
    assert ("a registered person supplying exempted goods or services or both or paying tax under the provisions of section 10 shall issue, instead of a tax invoice, a bill "
            "of supply") in act
    assert f'he shall mention the words "{sd.COMPOSITION_WORDS}" at the top of the bill of supply' in rules
    assert f'"{sd.ON_PAYMENT}" or "{sd.UNDER_BOND}"' in rules
    assert "supplying taxable as well as exempted goods or services or both to an unregistered person, a single \"invoice-cum-bill of supply\" may be issued" in rules


def test_an_ordinary_taxed_sale_is_still_a_tax_invoice():
    assert _of(_invoice()) is sd.TAX_INVOICE
    text = _pdf_text(build_sales_invoice_pdf(_invoice(), CLIENT, CUSTOMER))
    assert "TAX INVOICE" in text and "read with Rule 46," in text and "BILL OF SUPPLY" not in text and "Invoice No:" in text


@pytest.mark.parametrize("kind", ["exempt", "nil_rated", "non_gst"])
def test_an_exempt_sale_is_a_bill_of_supply(kind):
    text = _pdf_text(build_sales_invoice_pdf(_invoice(supply_type=kind, **NO_TAX), CLIENT, CUSTOMER))
    assert "BILL OF SUPPLY" in text and "TAX INVOICE" not in text
    assert "Section 31(3)(c)" in text and "Rule 49" in text and "Bill of Supply No:" in text and sd.COMPOSITION_WORDS not in text
    assert "Taxable Value" not in text and "Value (Rs.)" in text


def test_a_composition_persons_sale_is_a_bill_of_supply_with_its_words_at_the_top():
    text = _pdf_text(build_sales_invoice_pdf(_invoice(**NO_TAX), {**CLIENT, "gst_registration_type": COMPOSITION}, CUSTOMER))
    assert "BILL OF SUPPLY" in text and "TAX INVOICE" not in text and sd.COMPOSITION_WORDS in re.sub(r"\s+", " ", text)


def test_a_document_that_charges_tax_is_never_called_a_bill_of_supply():
    assert _of(_invoice(), registration_type=COMPOSITION).title == "TAX INVOICE"
    assert _of(_invoice(supply_type="exempt")).title == "TAX INVOICE"
    said = sd.question(_invoice(), [], registration_type=COMPOSITION, buyer_registered=True)
    assert "section 10(4)" in said and "18,000" in said


def test_a_client_with_no_gstin_issues_no_tax_invoice():
    alone = {k: v for k, v in CLIENT.items() if k != "gstin"}
    text = _pdf_text(build_sales_invoice_pdf(_invoice(**NO_TAX), alone, CUSTOMER))
    assert "TAX INVOICE" not in text and "Issued under" not in text and "INVOICE" in text and "Supplier GSTIN" in text


@pytest.mark.parametrize("over, words, names_the_country", [
    ({"supply_type": "zero_rated", "supply_state_code": "96", **NO_TAX}, sd.UNDER_BOND, True),
    ({"supply_type": "zero_rated", "supply_state_code": "96", **NO_TAX, "igst_paise": 18_000_00}, sd.ON_PAYMENT, True),
    ({"supply_type": "taxable", "supply_state_code": "96", **NO_TAX}, sd.UNDER_BOND, True),            # both returns call it an export
    ({"supply_type": "zero_rated", "invoice_type": "SEZ_without_payment", **NO_TAX}, sd.UNDER_BOND, False),
    ({"supply_type": "zero_rated", "invoice_type": "SEZ_with_payment", **NO_TAX, "igst_paise": 18_000_00}, sd.ON_PAYMENT, False),
])
def test_an_export_and_a_supply_to_an_sez_carry_the_endorsement(over, words, names_the_country):
    text = re.sub(r"\s+", " ", _pdf_text(build_sales_invoice_pdf(_invoice(**over), CLIENT, CUSTOMER)))
    assert "TAX INVOICE" in text and words in text
    assert ("Country of destination" in text) is names_the_country


def test_a_deemed_export_and_a_reverse_charge_sale_carry_none():
    assert _of(_invoice(invoice_type="Deemed_export")) is sd.TAX_INVOICE
    assert _of(_invoice(is_reverse_charge=True, lines=[_line(0)], **NO_TAX)) is sd.TAX_INVOICE


def test_taxable_and_exempt_together_is_one_paper_only_for_an_unregistered_buyer():
    mixed = _invoice(lines=[_line(1800, 9_000_00), _line(0)], cgst_paise=4_500_00, sgst_paise=4_500_00)
    assert _of(mixed, buyer_registered=False) is sd.INVOICE_CUM_BILL
    assert "INVOICE-CUM-BILL OF SUPPLY" in _pdf_text(build_sales_invoice_pdf(mixed, CLIENT, CASH))
    assert _of(mixed) is sd.TAX_INVOICE
    said = sd.question(mixed, mixed["lines"], registration_type=REGULAR, buyer_registered=True)
    assert said.startswith("Line 2 bears no tax") and "Rule 46A" in said
    assert sd.question(mixed, mixed["lines"], registration_type=REGULAR, buyer_registered=False) is None


def test_a_rate_nobody_recorded_is_not_read_as_nil():
    unknown = _invoice(lines=[_line(1800, 9_000_00), _line(None)])
    assert _of(unknown, buyer_registered=False) is sd.TAX_INVOICE
    assert sd.question(unknown, unknown["lines"], registration_type=REGULAR, buyer_registered=True) is None


def test_a_taxable_sale_with_no_tax_on_any_line_is_asked_about():
    bare = _invoice(lines=[_line(0)], **NO_TAX)
    assert "set the Supply Type to that" in sd.question(bare, bare["lines"], registration_type=REGULAR, buyer_registered=True)
    for why in ({"is_reverse_charge": True}, {"supply_type": "exempt"}, {"supply_type": "zero_rated"}, {"ecommerce_supply": eco.PAYS_TAX}):
        assert sd.question({**bare, **why}, bare["lines"], registration_type=REGULAR, buyer_registered=True) is None
    assert sd.question(bare, bare["lines"], registration_type=COMPOSITION, buyer_registered=True) is None


# ── Rule 46(s): the declaration on an invoice that needs no IRN (POST-A-921) ──────────────────────

CRORE = 1_00_00_000_00


def test_the_declaration_is_the_rules_own_sentence():
    text = _source("gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt").replace(" ,", ",")
    assert f'"{sd.NO_IRN_DECLARATION}"' in text
    given = _source("gst-notifications/14-2022-central-tax.txt")
    assert "in rule 46, after clause (r), the following clause shall be inserted" in given and "they shall come into force on the date of their publication" in given


@pytest.mark.parametrize("turnover, over, buyer, printed", [
    (6 * CRORE, {}, CASH, True),                                     # to a consumer: Rule 48(4) does not reach it
    (None, {}, CASH, False),                                         # nobody recorded a turnover
    (4 * CRORE, {}, CASH, False),                                    # under the limit
    (6 * CRORE, {}, CUSTOMER, False),                                # needs an IRN and has none: the sentence would be untrue
    (6 * CRORE, {"irn": "a" * 64}, CASH, False),
    (6 * CRORE, {"invoice_date": "2022-07-04"}, CASH, False),        # the day before the clause
    (6 * CRORE, {"supply_type": "exempt", **NO_TAX}, CASH, False),   # a bill of supply is not an invoice
])
def test_the_declaration_is_printed_only_where_it_is_true(turnover, over, buyer, printed):
    given = _invoice(**{"invoice_date": "2026-06-01", "highest_turnover_paise": turnover, **over})
    text = re.sub(r"\s+", " ", _pdf_text(build_sales_invoice_pdf(given, CLIENT, buyer)))
    assert ("we are not required to prepare an invoice" in text) is printed


def test_the_turnover_is_read_from_the_clients_record(monkeypatch):
    db = _db_with(monkeypatch, invoice_overrides={"customers": dict(CASH)})
    db.store["client_gst_turnover"] = [{"id": "T", "firm_id": "firm-1", "client_id": "cli-1", "financial_year": "2024-25", "aggregate_turnover_paise": 6 * CRORE}]
    pdf, _name = get_sales_invoice_pdf("inv-1", "firm-1")
    assert "I/We hereby declare" in _pdf_text(pdf)


def test_the_registration_the_invoice_was_issued_under_decides(monkeypatch):
    """Read end to end: the client's own row for its main registration, the registration's row for another."""
    from tests import test_sales_invoice_pdf_supplier as base
    monkeypatch.setitem(base.CLIENT, "gst_registration_type", COMPOSITION)
    _db_with(monkeypatch, invoice_overrides=dict(NO_TAX))
    pdf, _name = get_sales_invoice_pdf("inv-1", "firm-1")
    assert "BILL OF SUPPLY" in _pdf_text(pdf)


def test_the_invoice_screen_is_told_what_to_look_at():
    db = FakeDB()
    db.seed("clients", {"id": "C", "firm_id": "F", "gstin": "27AAAAA0000A1Z2", "state_code": "27", "gst_registration_type": COMPOSITION})
    db.seed("client_gst_registrations", {"id": "R", "firm_id": "F", "client_id": "C", "gstin": "29AAAAA0000A1ZY", "state_code": "29", "registration_type": REGULAR, "deleted_at": None})
    row = {**_invoice(), "client_id": "C", "customers": {"gstin": None}}
    assert "section 10(4)" in supply_document_service.question_for(db, "F", row)
    assert supply_document_service.question_for(db, "F", {**row, "registration_gstin": "29AAAAA0000A1ZY"}) is None
    assert supply_document_service.question_for(db, "F", {**row, "is_opening": True}) is None
