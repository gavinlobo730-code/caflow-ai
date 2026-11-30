"""
POST-A-602 — GSTR-1 Table 12 is filed in two tabs from the May 2025 period.

WHAT WAS WRONG
    GSTN's advisory of 25-04-2025 (read on 30-11-2026 at tutorial.gst.gov.in)
    says Phase 3 of HSN reporting "is being implemented from May 2025 return
    period", that "Table 12 of GSTR-1/1A is now bifurcated into two tabs,
    namely, 'B2B Supplies' & 'B2C Supplies'", and that "in case B2B supplies
    are reported in other tables of GSTR-1, in that case B2B table of Table-12
    cannot be left empty". The product builds one HSN summary and said nothing,
    so a CA uploading it was not told the portal wants it split.

WHAT THIS PINS
    The split itself is not built, because the two tabs' names in the upload
    file are in neither the advisory nor anything reachable from here, and a
    guessed field name is a file the portal may refuse. Until it is read, the
    return says once, beside the rows it files, that the summary must be split
    on the portal. Every row is still filed, so the notice is REPORTED, not
    withheld.
"""
from __future__ import annotations

from domain.gst.gstr1_builder import (
    GAP_HSN_TABLE_12_NOT_SPLIT, REPORTED_NOT_WITHHELD, TABLE_12_SPLIT_FROM,
    GSTInvoiceCategory, InvoiceForGSTR1, InvoiceLine, build_gstr1,
    stamp_withheld, withheld_gaps,
)

CRORE = 1_00_00_000_00


def _line(hsn="847130"):
    return InvoiceLine(hsn_sac_code=hsn, description="Laptop", quantity=1.0,
                       unit="NOS", rate_paise=100_000, taxable_paise=100_000,
                       gst_rate=18.0, cgst_paise=9_000, sgst_paise=9_000,
                       igst_paise=0, cess_paise=0)


def _invoice(ref, lines, date="2025-05-10"):
    return InvoiceForGSTR1(
        id=ref, transaction_type="sales_invoice", reference_no=ref,
        transaction_date=date, party_gstin="27AAACI1195H1ZT",
        party_name="Acme", place_of_supply="27", is_interstate=False,
        taxable_amount_paise=sum(l.taxable_paise for l in lines),
        cgst_paise=sum(l.cgst_paise for l in lines),
        sgst_paise=sum(l.sgst_paise for l in lines),
        igst_paise=0, cess_paise=0, is_reverse_charge=False,
        invoice_type="Regular", supply_type="B2B",
        gst_invoice_category=GSTInvoiceCategory.B2B,
        original_invoice_ref=None, original_invoice_date=None, lines=lines)


def _build(invoices, period):
    return build_gstr1(invoices, gstin="27AAACI1195H1ZT", period=period,
                       aggregate_turnover_paise=10 * CRORE)


def _notices(out):
    return [g for g in out.gaps if g["kind"] == GAP_HSN_TABLE_12_NOT_SPLIT]


def test_the_split_starts_with_the_may_2025_period_the_advisory_names():
    assert TABLE_12_SPLIT_FROM == "2025-05-01"


def test_a_may_2025_return_says_once_that_table_12_is_two_tabs():
    out = _build([_invoice("INV/1", [_line()]),
                  _invoice("INV/2", [_line("998314")])], period="052025")
    notices = _notices(out)
    assert len(notices) == 1, "said once per return, not once per row"
    reason = notices[0]["reason"]
    assert "'B2B Supplies' and 'B2C Supplies'" in reason
    assert "25 April 2025" in reason
    assert "exports included, in B2C" in reason
    # The rows themselves are still filed, as one summary.
    assert out.payload["hsn"]["data"]


def test_the_notice_is_reported_not_withheld():
    out = _build([_invoice("INV/1", [_line()])], period="062026")
    assert GAP_HSN_TABLE_12_NOT_SPLIT in REPORTED_NOT_WITHHELD
    assert not [g for g in withheld_gaps(out.gaps)
                if g["kind"] == GAP_HSN_TABLE_12_NOT_SPLIT]
    stamped = [g for g in stamp_withheld(out.gaps)
               if g["kind"] == GAP_HSN_TABLE_12_NOT_SPLIT]
    assert stamped and stamped[0]["withheld"] is False


def test_an_april_2025_return_is_before_the_split_and_says_nothing():
    out = _build([_invoice("INV/1", [_line()], date="2025-04-10")],
                 period="042025")
    assert out.payload["hsn"]["data"]
    assert _notices(out) == []


def test_a_return_with_no_hsn_summary_has_nothing_to_split():
    out = _build([], period="062026")
    assert "hsn" not in out.payload
    assert _notices(out) == []
