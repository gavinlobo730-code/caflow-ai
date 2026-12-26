"""A credit or debit note to a consumer is netted in GSTR-1 Table 7, unless its invoice is one Table 5 lists (POST-A-898, 26-12-2026).

THE RULE, from two stored texts. The form (`FORM-GSTR-1-cbic-forms-page-copy.txt`) heads Table 7 "Taxable supplies (Net of debit notes and
credit notes) to unregistered persons other than the supplies covered in Table 5", and its instruction 12(ii) says "Negative value can be
mentioned in this table, if required". Notification 26/2022-Central Tax's instructions say of Table 7 "Values shall be net of credit and debit
notes". Table 9B takes a consumer's note only of the type "B2CL" (GSTN's offline tool), a note on a Table 5 invoice.

WHAT WAS WRONG. An intra-State note was left out and the CA was told to reduce the figure by hand, so the file overstated Table 7 and
disagreed with the same month's GSTR-3B, which nets every note. An inter-State note on an invoice small enough for Table 7 was declared in 9B as
a note on a large one.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import services.gst_return_service as grs
from domain.gst import gstr1_3b_tie_out as tie
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT, PERIOD, GSTIN = "FIRM-7", "CLI-7", "062025", "27AAAAA0000A1Z2"
_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"


def _money(taxable, inter):
    tax = taxable * 18 // 100
    heads = {"igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0} if inter else {"igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2}
    return {"taxable_amount_paise": taxable, **heads, "total_paise": taxable + tax, "is_interstate": inter, "supply_state_code": "29" if inter else "27"}


def _invoice(no, taxable, *, inter=False, day="2025-06-10"):
    return {"id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "WALKIN", "invoice_no": no, "invoice_date": day, "status": "issued",
            "supply_type": "taxable", "invoice_type": "Regular", "is_reverse_charge": False, "deleted_at": None, **_money(taxable, inter)}


def _note(no, taxable, against, *, inter=False):
    return {"id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "WALKIN", "credit_note_no": no, "credit_note_date": "2025-06-20",
            "status": "issued", "sales_invoice_id": against, **_money(taxable, inter)}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [grs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "state_code": "27", "financial_year_start": "2025-04-01"})
    d.seed("customers", {"id": "WALKIN", "firm_id": FIRM, "client_id": CLIENT, "name": "Walk-in", "gstin": None, "state_code": "27", "is_active": True})
    seed_standard_coa(d, FIRM, CLIENT)
    return d


def _build(db):
    return grs.gstr1_from_books(db, FIRM, CLIENT, PERIOD, GSTIN)


def _table_7(out):
    return {(r["sply_ty"], r["pos"], r["rt"]): r["txval"] for r in out["payload"].get("b2cs", [])}


def _own_gaps(out):
    return [g for g in out["payload_gaps"] if g["kind"] == "CDNUR"]


def test_an_intra_state_note_comes_off_its_own_row(db):
    db.seed("client_sales_invoices", _invoice("S-1", 5_000_00))
    db.seed("credit_notes", _note("CN-1", 1_000_00, "S-1"))
    out = _build(db)
    assert _table_7(out) == {("INTRA", "27", 18.0): 4000.0}
    assert "cdnur" not in out["payload"] and _own_gaps(out) == []


def test_a_note_larger_than_the_months_sales_leaves_a_negative_row(db):
    db.seed("client_sales_invoices", _invoice("S-0", 5_000_00, day="2025-05-10"))
    db.seed("credit_notes", _note("CN-1", 1_000_00, "S-0"))
    assert _table_7(_build(db)) == {("INTRA", "27", 18.0): -1000.0}


def test_an_inter_state_note_follows_the_size_of_its_own_invoice(db):
    """Rs 1,00,000 is the limit from 1 August 2024. Its VALUE is measured, tax included, on the invoice and not on the note."""
    db.seed("client_sales_invoices", _invoice("LARGE", 90_000_00, inter=True))          # 1,06,200 with tax: Table 5
    db.seed("client_sales_invoices", _invoice("SMALL", 50_000_00, inter=True))          # Table 7
    db.seed("credit_notes", _note("CN-L", 10_000_00, "LARGE", inter=True))
    db.seed("credit_notes", _note("CN-S", 10_000_00, "SMALL", inter=True))
    out = _build(db)
    assert [(n["nt_num"], n["typ"]) for n in out["payload"]["cdnur"]] == [("CN-L", "B2CL")]
    assert _table_7(out) == {("INTER", "29", 18.0): 40000.0}
    assert _own_gaps(out) == []


def test_the_limit_is_the_one_of_the_invoices_day(db):
    """Rs 2,50,000 before 1 August 2024: an invoice of Rs 1,18,000 of that July was in Table 7, so its note is too."""
    db.seed("client_sales_invoices", _invoice("OLD", 1_00_000_00, inter=True, day="2024-07-31"))
    db.seed("credit_notes", _note("CN-O", 10_000_00, "OLD", inter=True))
    out = _build(db)
    assert "cdnur" not in out["payload"] and _table_7(out) == {("INTER", "29", 18.0): -10000.0}


def test_an_inter_state_note_that_names_no_invoice_stays_in_9b_and_is_said(db):
    db.seed("credit_notes", _note("CN-U", 10_000_00, None, inter=True))
    out = _build(db)
    assert [n["nt_num"] for n in out["payload"]["cdnur"]] == ["CN-U"] and "b2cs" not in out["payload"]
    assert [g["reference_no"] for g in _own_gaps(out)] == ["CN-U"] and "link the note" in _own_gaps(out)[0]["reason"]


def test_the_gstr1_and_the_gstr3b_of_the_month_agree(db):
    """The same documents, so the same net: the file overstated Table 7 by every consumer's credit note."""
    db.seed("client_sales_invoices", _invoice("S-1", 5_000_00))
    db.seed("client_sales_invoices", _invoice("SMALL", 50_000_00, inter=True))
    db.seed("credit_notes", _note("CN-1", 1_000_00, "S-1"))
    db.seed("credit_notes", _note("CN-S", 10_000_00, "SMALL", inter=True))
    one = tie.read_gstr1_outward(_build(db)["payload"]).taxable_and_zero_rated
    three = grs.gstr3b_from_books(db, FIRM, CLIENT, PERIOD, GSTIN)["payload"]["sup_details"]["osup_det"]
    assert one["taxable_value_paise"] == 44_000_00 == three["txval"] * 100
    assert (one["igst_paise"], one["cgst_paise"]) == (three["iamt"] * 100, three["camt"] * 100) == (7_200_00, 360_00)


def test_the_words_are_the_forms():
    form = " ".join((_SOURCES / "FORM-GSTR-1-cbic-forms-page-copy.txt").read_text(encoding="utf-8").split())
    assert "7. Taxable supplies (Net of debit notes and credit notes) to unregistered persons other than the supplies covered in Table 5" in form
    assert "Negative value can be mentioned in this table, if required" in form
    later = " ".join((_SOURCES / "26-2022-central-tax.txt").read_text(encoding="utf-8").split())
    assert "Values shall be net of credit and debit notes" in later
