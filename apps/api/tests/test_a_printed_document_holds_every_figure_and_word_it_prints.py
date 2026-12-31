"""A printed document shows every figure whole, and what a person typed as they typed it (POST-A-798, 799, 800).

Found on 24-12-2026 by reading the pages, not the code: a statement sent to a customer printed a balance of 1,25,375.00 with its first digit
under the column beside it; the year-end pack a CA signs named its client and the people who approved it by internal ids; a name holding "<"
stopped a document being made, the record of an outsider's acceptance among them; and an invoice could be issued with a line that says nothing.

Most of these are asked of the page as it is drawn, because each of them passed every test that read the source.
"""
from __future__ import annotations

import io
import json

import pdfplumber
import pytest
from fastapi import HTTPException
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import SimpleDocTemplate, TableStyle

from domain.sales import issue_readiness as ir
from models.invoices import InvoiceLineIn
from services import pdf_style, year_end_pdf_service
from services.bank_reconciliation_pdf_service import build_reconciliation_pdf
from services.document_acceptance_copy import audit_page
from services.invoice_pdf_service import build_sales_invoice_pdf
from services.payslip_pdf_service import build_payslip_pdf
from services.statement_pdf_service import CUSTOMER, build_statement_pdf
from tests.test_a_draft_invoice_says_what_stands_between_it_and_its_issue import CALLER, _codes, _new_invoice, _preflight, _setup, si
from tests.test_a_draft_payslip_says_so import EMPLOYEE, EMPLOYER, SLIP
from tests.test_sales_invoice_pdf_supplier import CLIENT, CUSTOMER as BUYER, _invoice

CRORE = 1_00_00_000_00


def _words(pdf: bytes) -> str:
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return "\n".join(page.extract_text() or "" for page in doc.pages)


def _statement(**kw) -> dict:
    return {"customer": {"name": "Bharat Retail", "gstin": "27AAACB1234C1ZM", "email": "ap@example.com"},
            "period": {"start_date": "2025-04-01", "end_date": "2026-03-31"}, "opening_balance_paise": 1_25_375_00,
            "transactions": [{"date": "2025-04-07", "particulars": "Sales invoice DFW/25-26/0069999 for structural steel", "reference": "DFW/25-26/006999",
                              "debit_paise": 99 * CRORE, "credit_paise": 0, "running_balance_paise": 99 * CRORE}],
            "closing_balance_paise": 99 * CRORE, "totals": {"invoiced_paise": 99 * CRORE, "received_paise": 0, "credited_paise": 0}, **kw}


# ── a figure is whole and a word stays in its column ───────────────────────────────────────────────────────────────

def _drawn(table) -> list[tuple[object, float, object]]:
    """Each cell after the table has been measured: its value, the room its column leaves it, and its style."""
    table.wrap(1000, 1000)
    return [(value, table._colWidths[c] - look.leftPadding - look.rightPadding, look)
            for values, looks in zip(table._cellvalues, table._cellStyles, strict=True) for c, (value, look) in enumerate(zip(values, looks, strict=True))]


def test_a_figure_too_wide_for_its_column_is_set_smaller_and_words_are_folded():
    table = pdf_style.Table([["Particulars that run on and on", "99,99,99,999.00 Dr", "12.00"], ["short", "(1,25,375.00)", "Net block"]],
                            colWidths=[60, 62, 60])
    table.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9)]))
    cells = _drawn(table)
    assert not isinstance(cells[0][0], str), "words are folded inside the column, never drawn across the next"
    for value, room, look in cells:
        if isinstance(value, str):
            assert stringWidth(value, look.fontname, look.fontsize) <= room, value
    assert cells[1][0] == "99,99,99,999.00 Dr" and cells[1][2].fontsize < 9
    assert cells[2][2].fontsize == 9, "a figure that fits is left as it was"
    assert cells[3][0] == "short"


def test_reportlabs_own_table_really_does_draw_over_the_next_column():
    """The premise: without the fitting, the string stays wider than its room."""
    from reportlab.platypus import Table
    plain = Table([["99,99,99,999.00 Dr"]], colWidths=[62])
    value, room, look = _drawn(plain)[0]
    assert stringWidth(value, look.fontname, look.fontsize) > room


def test_a_folded_heading_keeps_its_indent_and_its_line_breaks():
    table = pdf_style.Table([["    of which\nmade up of a great many small things"]], colWidths=[80])
    cell = _drawn(table)[0][0]
    cell = cell[0] if isinstance(cell, tuple) else cell
    assert cell.style.leftIndent > 0 and "made up of" in cell.getPlainText()


def test_a_statement_shows_a_balance_of_crores_in_the_size_the_page_uses(monkeypatch):
    from services import statement_pdf_service
    made = []

    class Kept(pdf_style.Table):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)

    monkeypatch.setattr(statement_pdf_service, "Table", Kept)
    text = _words(build_statement_pdf(_statement(), {"legal_name": "Acme"}, {}, CUSTOMER))
    assert "1,25,375.00 Dr" in text and "99,00,00,000.00 Dr" in text
    figures = [(v, look) for v, _room, look in _drawn(made[-1]) if isinstance(v, str) and v[:1].isdigit() and "," in v]
    assert len(figures) >= 4 and all(look.fontsize == 8 for _v, look in figures), "the columns are wide enough; nothing had to shrink"


def test_the_fixed_asset_note_holds_crores_in_all_seven_columns():
    figures = {k: 12 * CRORE + 34_567_00 for k in ("opening_gross_paise", "additions_paise", "deductions_paise", "closing_gross_paise",
                                                  "charge_paise", "closing_accum_paise", "closing_net_paise")}
    table = year_end_pdf_service._movement_table({"classes": [{"asset_class": "Computers and data processing units", **figures}], "totals": figures})
    cells = _drawn(table)
    for value, room, look in cells:
        if isinstance(value, str):
            assert stringWidth(value, look.fontname, look.fontsize) <= room, value
            if value[:1].isdigit():
                assert look.fontsize >= 7, "small enough to be hard to read is not a fix"
    assert not any(isinstance(v, str) and v.startswith("Computers and data proc") and len(v) == 22 for v, _r, _l in cells), "the class is not cut short"


# ── what a person typed is printed as they typed it ────────────────────────────────────────────────────────────────

TYPED = 'A <b>bold & <i> <6mm "x"'


def _acceptance() -> bytes:
    return audit_page(firm_name=TYPED, document_name=TYPED, document_sha256="ab" * 32, accepted_by=TYPED, accepted_at="2026-12-24T06:00:00+00:00",
                      ip="203.0.113.9", user_agent=TYPED, request_id="r-1")


def _pack() -> bytes:
    eng = {"client_name": TYPED, "firm_name": TYPED, "financial_year": "2025-26", "status": "in_review", "submitted_by_name": TYPED,
           "submitted_by": "3f0c2b1e-9d75-4c11-8a1e-aa2222223333", "submitted_at": "2026-05-07T20:00:00+00:00"}
    note = {"title": TYPED, "content": TYPED + "\nsecond line", "note_data": {}}
    adjustment = {"adjustment_type": "depreciation_adj", "description": TYPED, "adjustment_date": "2026-03-31", "amount_paise": 5_00, "status": "pending_review"}
    empty = {"income": {}, "expenses": {}, "assets": {}, "equity_and_liabilities": {}}
    return year_end_pdf_service.generate_complete_pack_pdf(eng, {"balance_sheet": empty, "profit_loss": empty}, [note], [adjustment])


_line = _invoice()["lines"][0]
DOCUMENTS = {
    "statement of account": lambda: build_statement_pdf(
        _statement(customer={"name": TYPED, "gstin": None, "email": None},
                   transactions=[{"date": "2025-04-07", "particulars": TYPED, "reference": TYPED, "debit_paise": 1, "credit_paise": 0, "running_balance_paise": 1}]),
        {"legal_name": TYPED}, {}, CUSTOMER),
    "sales invoice": lambda: build_sales_invoice_pdf(_invoice(lines=[{**_line, "description": TYPED}]), {**CLIENT, "legal_name": TYPED}, {**BUYER, "name": TYPED}),
    "payslip": lambda: build_payslip_pdf(SLIP, {**EMPLOYEE, "name": TYPED, "designation": TYPED, "department": TYPED},
                                         {"status": "finalized", "month": 9, "year": 2026}, {**EMPLOYER, "legal_name": TYPED}, ytd=None),
    "bank reconciliation": lambda: build_reconciliation_pdf(
        {"summary": {**dict.fromkeys(("opening_balance_paise", "deposits_paise", "withdrawals_paise", "reconciled_book_balance_paise",
                                      "statement_closing_balance_paise", "difference_paise"), 0), "adjustments_paise": 5, "reconciles": True},
         "reconciliation": {"adjustments_reason": TYPED, "account_no": TYPED, "status": "completed", "statement_start_date": "2026-04-01", "statement_end_date": "2026-04-30",
                     "reopen_count": 1, "reopened_at": "2026-05-07T20:00:00+00:00", "reopen_reason": TYPED},
         "reconciled": [{"transaction_date": "2026-04-02", "description": TYPED, "reference_no": TYPED, "debit_paise": 1}], "unreconciled": []},
        {"name": TYPED}),
    "record of acceptance": _acceptance,
    "year-end pack": _pack,
}


@pytest.mark.parametrize("name", DOCUMENTS)
def test_a_name_or_a_description_with_marks_in_it_is_printed_as_typed(name):
    text = _words(DOCUMENTS[name]()).replace("\n", " ")
    assert "<b>bold" in text and "<6mm" in text, f"the {name} dropped part of what was typed"


def test_the_marks_really_are_read_as_markup_where_nothing_escapes_them():
    """The premise of the test above: unescaped, the same words stop the document being made."""
    with pytest.raises(Exception, match="(?i)para|parse|tag|bold"):
        SimpleDocTemplate(io.BytesIO()).build([pdf_style.Paragraph(TYPED, pdf_style.paragraph_styles()["body"])])


# ── the pack names its client and its people ───────────────────────────────────────────────────────────────────────

def test_the_pack_prints_names_and_words_and_never_an_id_or_a_code():
    text = _words(_pack())
    assert "3f0c2b1e" not in text
    assert "IN REVIEW" in text and "PENDING" in text and "Depreciation" in text and "_" not in text
    assert "08 May 2026" in text, "the Indian day of a moment stored in UTC"


def test_a_name_that_could_not_be_read_is_said_and_the_id_is_not_put_in_its_place():
    empty = {"income": {}, "expenses": {}, "assets": {}, "equity_and_liabilities": {}}
    text = _words(year_end_pdf_service.generate_complete_pack_pdf(
        {"client_id": "908d681c-0000", "financial_year": "2025-26", "status": "locked", "final_approved_by": "777-aaa", "final_approved_at": "2026-05-07T04:00:00+00:00"},
        {"balance_sheet": empty, "profit_loss": empty}, [], []))
    assert text.count("Name not available") == 2 and "908d681c" not in text and "777-aaa" not in text


def test_the_export_reads_the_names_naming_the_firm(monkeypatch):
    from routers import year_end_exports as exports
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("firms", {"id": "F1", "name": "Lobo & Co"})
    db.seed("clients", {"id": "C1", "firm_id": "F1", "legal_name": "Acme Private Limited", "client_name": "Acme"})
    db.seed("clients", {"id": "C2", "firm_id": "F1", "legal_name": None, "client_name": "Beta"})
    db.seed("users", {"id": "U1", "firm_id": "F1", "full_name": "Asha Kumar"})
    db.seed("users", {"id": "U9", "firm_id": "F2", "full_name": "A Stranger"})
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    got = exports._with_firm_name({"firm_id": "F1", "client_id": "C1", "submitted_by": "U1", "approved_by": "U9"})
    assert (got["firm_name"], got["client_name"], got["submitted_by_name"]) == ("Lobo & Co", "Acme Private Limited", "Asha Kumar")
    assert got["approved_by_name"] is None and got["final_approved_by_name"] is None, "another firm's person is not named here"
    assert exports._with_firm_name({"firm_id": "F1", "client_id": "C2"})["client_name"] == "Beta"
    assert exports._with_firm_name({"firm_id": "F2", "client_id": "C1"})["client_name"] is None


# ── a line that says nothing (CGST Rule 46(h)) ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("descriptions,begins", [(["Rods", "Bars"], None), ([], None), (["", "Bars"], "Line 1 has"), (["Rods", None], "Line 2 has"),
                                                 (["  ", "", "x", None], "Lines 1, 2 and 4 have")])
def test_the_lines_that_say_nothing_are_named(descriptions, begins):
    problem = ir.undescribed_lines_problem([{"description": d} for d in descriptions])
    assert (problem or "").startswith(begins or "") and (problem is None) == (begins is None)
    if problem:
        assert "Rule 46(h)" in problem


def test_an_invoice_with_a_line_that_says_nothing_is_saved_as_a_draft_and_not_issued(monkeypatch):
    db = _setup(monkeypatch)
    lines = [InvoiceLineIn(description=d, quantity=1, rate_paise=100_000, gst_rate_percent=18.0, service_catalogue_id="SVC-CLI") for d in ("Rods", "")]
    invoice = _new_invoice(lines=lines)
    assert _codes(_preflight(invoice)) == [ir.LINE_NOT_DESCRIBED]
    with pytest.raises(HTTPException) as refused:
        si.issue_invoice(invoice, CALLER)
    assert refused.value.status_code == 422 and "Line 2 has no description" in json.dumps(refused.value.detail)
    assert not db.rows("journal_entries"), "nothing was posted"
    next(r for r in db.rows("client_sales_invoice_lines") if not r["description"])["description"] = "Bars"
    assert si.issue_invoice(invoice, CALLER)["success"] is True


def test_the_printed_invoice_names_a_line_it_cannot_describe():
    text = _words(build_sales_invoice_pdf(_invoice(lines=[_line, {**_line, "description": " "}]), CLIENT, BUYER))
    assert "Description of what is supplied on line(s) 2" in text and "Rule 46(h)" in text
    assert "Rule 46(h)" not in _words(build_sales_invoice_pdf(_invoice(), CLIENT, BUYER))


# ── a purchase bill's entry names a section only where tax was withheld ────────────────────────────────────────────

@pytest.mark.parametrize("tds,section,ends", [(0, None, "from Steel Co"), (0, "194C", "from Steel Co"), (1_000_00, "194J", "IT Act §194J")])
def test_a_bill_with_no_tax_withheld_names_no_section(monkeypatch, tds, section, ends):
    from services.phase2_journal_service import phase2_journal_service as journals
    from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [])
    seed_standard_coa(db, "F1", "C1")
    db.seed("vendors", {"id": "V1", "firm_id": "F1", "client_id": "C1", "name": "Steel Co"})
    journals.journal_for_purchase_bill(
        {"id": "B1", "bill_no": "SC/1", "bill_date": "2025-06-10", "vendor_id": "V1", "taxable_amount_paise": 1_00_000_00, "total_paise": 1_00_000_00,
         "tds_paise": tds, "tds_section": section, "net_payable_paise": 1_00_000_00 - tds}, "F1", "C1")
    narration = db.rows("journal_entries")[0]["narration"]
    assert narration.endswith(ends) and "§NA" not in narration
