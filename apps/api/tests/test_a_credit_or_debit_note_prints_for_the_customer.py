"""A credit note and a debit note print as the paper the customer is given (POST-A-922).

WHAT WAS MISSING
    CGST s.34(1) and (3) have the supplier ISSUE a note to the recipient, and Rule 53(1A) lists what it holds. The product numbered, posted and returned both notes, and
    nothing printed either: the CA had to type the paper somewhere else.

WHAT THIS HOLDS
    Every particular of Rule 53(1A) is on the page or named as not recorded; a note that moves no tax cites no provision about tax; a draft is refused in words; the invoice
    and the customer are read under the note's own client; and the practice appears nowhere on it.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.gst import supply_document as sd
from routers import credit_notes as cn, sales_debit_notes as dn
from services import note_pdf_service as notes
from tests.e2e_harness import FakeDB
from tests.test_sales_invoice_pdf_supplier import _pdf_text

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT = "F-1", "C-1"
USER = {"firm_id": FIRM, "id": "u1", "auth_user_id": "u1", "role": "Partner", "email": "ca@example.test"}


def _flat(body: bytes) -> str:
    return re.sub(r"\s+", " ", _pdf_text(body))


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    d.seed("firms", {"id": FIRM, "name": "Sharma & Associates"})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "legal_name": "Sunrise Traders LLP", "client_name": "Sunrise", "gstin": "27CCCCC7777C1Z1", "address_line1": "Plot 14, MIDC",
                       "city": "Pune", "state": "Maharashtra", "pincode": "411019", "state_code": "27", "gst_registration_type": "regular"})
    d.seed("customers", {"id": "REG", "firm_id": FIRM, "client_id": CLIENT, "name": "Bluewave Industries", "gstin": "27BBBBB8888B1Z3", "address": "Andheri East", "state_code": "27"})
    d.seed("customers", {"id": "CASH", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Rao", "gstin": None, "address": "12 Lake Road", "state_code": "29"})
    d.seed("client_sales_invoices", {"id": "I-1", "firm_id": FIRM, "client_id": CLIENT, "invoice_no": "INV/25-26/7", "invoice_date": "2025-06-10", "supply_state_code": "27"})
    d.seed("client_sales_invoices", {"id": "I-9", "firm_id": FIRM, "client_id": "OTHER", "invoice_no": "NOT-OURS", "invoice_date": "2025-06-10", "supply_state_code": "27"})
    monkeypatch.setattr("services.note_pdf_service.get_supabase", lambda: d)
    return d


def _note(db, table, lines, key, number, day, **over):
    row = {"id": "N-1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "REG", "sales_invoice_id": "I-1", number: "CN/25-26/3", day: "2025-07-02", "reason": "price_correction",
           "taxable_amount_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 900_00, "igst_paise": 0, "cess_paise": 0, "total_paise": 11_800_00, "status": "issued",
           "deleted_at": None, "registration_gstin": None, **over}
    db.seed(table, row)
    db.seed(lines, {"id": "L-1", key: "N-1", "description": "Steel fasteners", "hsn_sac": "7318", "quantity": "25.000", "unit": "NOS", "rate_paise": 400_00, "gst_rate_bps": 1800,
                    "taxable_amount_paise": row["taxable_amount_paise"], "cgst_paise": row["cgst_paise"], "sgst_paise": row["sgst_paise"], "igst_paise": 0, "sort_order": 0})


def _credit(db, **over):
    _note(db, "credit_notes", "credit_note_lines", "credit_note_id", "credit_note_no", "credit_note_date", **over)
    return notes.get_note_pdf("credit", "N-1", FIRM)


def _debit(db, **over):
    _note(db, "sales_debit_notes", "sales_debit_note_lines", "debit_note_id", "debit_note_no", "debit_note_date", **over)
    return notes.get_note_pdf("debit", "N-1", FIRM)


def test_the_list_is_the_rules_own():
    rules = re.sub(r"\s+", " ", (SOURCES / "gst-notifications" / "cgst-rules-consolidated-to-2022-12-26-part-1.txt").read_text(encoding="utf-8"))
    i = rules.index("(1A) A credit or debit note referred to in section 34 shall contain the following particulars")
    said = rules[i:i + 1700]
    for words in ("(b) nature of the document;", "(d) date of issue of the document;", "along with the name of State and its code", "(g) serial number(s)and date(s) of the corresponding tax "
                  "invoice(s) or, as the case may be, bill(s) of supply;", "(h) value of taxable supply of goods or services, rate of tax and the amount of the tax credited or",
                  "signature or digital signature of the supplier"):
        assert words in said


def test_a_credit_note_holds_every_particular_and_never_names_the_practice(db):
    body, name = _credit(db)
    text = _flat(body)
    for words in ("CREDIT NOTE", "Section 34(1)", "Rule 53(1A)", "Sunrise Traders LLP", "27CCCCC7777C1Z1", "Plot 14, MIDC", "Credit Note No: CN/25-26/3", "Credit Note Date: 02 Jul 2025",
                  "Bluewave Industries", "27BBBBB8888B1Z3", "Against Invoice: INV/25-26/7, dated 10 Jun 2025", "Reason: price correction", "10,000.00", "18%", "900.00", "11,800.00",
                  "Authorised Signatory"):
        assert words in text, words
    assert "TAX INVOICE" not in text and "Sharma" not in text and "Not recorded" not in text and "reverse charge" not in text and "Bill To" not in text
    assert name == "credit-note-CN-25-26-3.pdf"


def test_a_debit_note_says_what_it_is(db):
    text = _flat(_debit(db)[0])
    assert "DEBIT NOTE" in text and "Section 34(3)" in text and "Debit Note No: CN/25-26/3" in text and "CREDIT NOTE" not in text


def test_an_unregistered_customers_state_and_its_code_are_on_it(db):
    text = _flat(_credit(db, customer_id="CASH")[0])
    assert "Asha Rao" in text and "State: 29 — Karnataka" in text and "Not recorded" not in text


def test_what_is_not_held_is_named(db):
    text = _flat(_credit(db, sales_invoice_id=None)[0])
    assert "Serial number and date of the invoice this note corrects" in text and "Against Invoice" not in text


def test_another_clients_invoice_is_never_named_on_it(db):
    text = _flat(_credit(db, sales_invoice_id="I-9")[0])
    assert "NOT-OURS" not in text and "Serial number and date of the invoice this note corrects" in text


def test_a_note_that_moves_no_tax_cites_no_section_about_tax(db):
    text = _flat(_credit(db, cgst_paise=0, sgst_paise=0, total_paise=10_000_00)[0])
    assert "CREDIT NOTE" in text and "Section 34" not in text and "Taxable Value" not in text


def test_a_draft_is_refused_in_words_and_a_missing_note_is_not_found(db):
    with pytest.raises(HTTPException) as refused:
        _credit(db, status="draft")
    assert (refused.value.status_code, refused.value.detail) == (422, notes.STILL_A_DRAFT)
    with pytest.raises(HTTPException) as gone:
        notes.get_note_pdf("debit", "N-404", FIRM)
    assert (gone.value.status_code, gone.value.detail) == (404, "Debit note not found")
    with pytest.raises(HTTPException):
        notes.get_note_pdf("credit", "N-1", "ANOTHER-FIRM")


def test_the_routes_ask_whose_note_it_is_first(monkeypatch):
    asked = []
    for module, route, scope in ((cn, "download_credit_note_pdf", "_assert_cn_scope"), (dn, "download_sales_debit_note_pdf", "_assert_sdn_scope")):
        monkeypatch.setattr(module, "_USE_MOCK", False)
        monkeypatch.setattr(module, scope, lambda user, note, _s=scope: asked.append((_s, note)))
        monkeypatch.setattr(module.note_pdf_service, "note_pdf_response", lambda kind, note, firm: asked.append((kind, note, firm)))
        getattr(module, route)("N-1", current_user=USER)
    assert asked == [("_assert_cn_scope", "N-1"), ("credit", "N-1", FIRM), ("_assert_sdn_scope", "N-1"), ("debit", "N-1", FIRM)]


def test_a_notes_page_asks_the_invoices_rule_of_nothing():
    said = sd.note_document("credit", {"cgst_paise": 1}, supplier={}, buyer={}, against=None)
    assert all("Rule 46" not in words for words in said.not_held) and len(said.not_held) == 5 and said.issued_under == ""
