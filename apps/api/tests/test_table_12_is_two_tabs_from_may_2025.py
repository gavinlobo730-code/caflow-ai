"""
POST-A-602 — GSTR-1 Table 12 in the shape GSTN's own Returns Offline Tool writes it, period by period.

WHAT WAS WRONG
    The build gave every period one list of rows, one row per HSN, each carrying `val` and no rate. GSTN's Returns
    Offline Tool V3.2.4 (downloaded from the GST portal on 12-12-2026; the lines that matter are committed verbatim in
    docs/compliance/sources/gst-offline-utilities/gstr1-offline-tool/table-12-excerpts.txt) shows two changes the build
    had missed: from the May 2021 period a row is one HSN at one RATE, with `rt` and no `val`; and from the May 2025
    period the rows are two lists, `hsn_b2b` and `hsn_b2c`, each numbered from 1, a row carrying `user_desc` beside
    `desc`. Until this change the return only SAID, from May 2025, that its one summary had to be split on the portal.

WHAT THIS PINS
    * before May 2021: `hsn.data`, one row per HSN, `val` and no `rt`, exactly as before;
    * May 2021 to April 2025: `hsn.data`, one row per HSN and rate, `rt` and no `val`;
    * from May 2025: `hsn.hsn_b2b` (supplies to registered recipients, notes to them included) and `hsn.hsn_b2c` (the
      rest, exports included), each numbered from 1, an empty one left out, `user_desc` and `desc` on every row, and one
      reported notice that `desc` is the line's description because PracticeSync does not hold GSTN's HSN master;
    * a rate the tool does not accept, and a document with no lines in a rate-wise period, are reported, never refused;
    * `table_12_rows` reads either shape, so GSTR-9's Table 17 sums the split rows too.
Negative control: against the previous build every period was `hsn.data` with `val`, so each test after the first fails.
"""
from __future__ import annotations

from pathlib import Path

from domain.gst.gstr1_builder import (
    GAP_HSN_DESC_IS_THE_LINES, GAP_HSN_RATE_NOT_ACCEPTED, REPORTED_NOT_WITHHELD, TABLE_12_RATE_WISE_FROM, TABLE_12_RATES,
    TABLE_12_SPLIT_FROM, GSTInvoiceCategory, InvoiceForGSTR1, InvoiceLine, build_gstr1, table_12_rows, withheld_gaps,
)

CRORE = 1_00_00_000_00
SOURCE = (Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-offline-utilities"
          / "gstr1-offline-tool" / "table-12-excerpts.txt")


def _line(hsn="847130", rate=18.0, taxable=100_000, desc="Laptop"):
    tax = taxable * int(rate * 100) // 10000
    return InvoiceLine(hsn_sac_code=hsn, description=desc, quantity=1.0, unit="NOS", rate_paise=taxable,
                       taxable_paise=taxable, gst_rate=rate, cgst_paise=tax // 2, sgst_paise=tax - tax // 2,
                       igst_paise=0, cess_paise=0)


def _invoice(ref, lines, date="2025-05-10", category=GSTInvoiceCategory.B2B, gstin="27AAACI1195H1ZT",
             transaction_type="sales_invoice"):
    return InvoiceForGSTR1(
        id=ref, transaction_type=transaction_type, reference_no=ref,
        transaction_date=date, party_gstin=gstin,
        party_name="Acme", place_of_supply="27", is_interstate=False,
        taxable_amount_paise=sum(ln.taxable_paise for ln in lines),
        cgst_paise=sum(ln.cgst_paise for ln in lines),
        sgst_paise=sum(ln.sgst_paise for ln in lines),
        igst_paise=0, cess_paise=0, is_reverse_charge=False,
        invoice_type="Regular", supply_type="B2B" if category is GSTInvoiceCategory.B2B else "B2C",
        gst_invoice_category=category,
        original_invoice_ref=None, original_invoice_date=None, lines=lines)


def _build(invoices, period):
    return build_gstr1(invoices, gstin="27AAACI1195H1ZT", period=period, aggregate_turnover_paise=10 * CRORE)


def test_the_dates_and_rates_are_the_tools_own():
    text = SOURCE.read_text(encoding="utf-8")
    assert 'newHSNStartDateConstant = "052021"' in text and 'HSN_BIFURCATION_START_DATE = "052025"' in text
    assert "/^(0|0.1|0.25|1|1.5|3|5|6|7.5|12|18|28|40)$/" in text
    assert '"hsn_b2b": []' in text and '"hsn_b2c": []' in text and '"user_desc":' in text
    assert TABLE_12_RATE_WISE_FROM == "2021-05-01" and TABLE_12_SPLIT_FROM == "2025-05-01"
    assert TABLE_12_RATES == (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40)


def test_before_may_2021_a_row_is_one_hsn_with_its_value_and_no_rate():
    out = _build([_invoice("INV/1", [_line(rate=18.0), _line(rate=12.0)], date="2021-04-10")], period="042021")
    rows = out.payload["hsn"]["data"]
    assert len(rows) == 1 and rows[0]["num"] == 1
    assert "val" in rows[0] and "rt" not in rows[0]


def test_from_may_2021_a_row_is_one_hsn_at_one_rate_with_rt_and_no_val():
    out = _build([_invoice("INV/1", [_line(rate=18.0), _line(rate=12.0), _line(rate=18.0)], date="2024-06-10")],
                 period="062024")
    rows = out.payload["hsn"]["data"]
    assert sorted(r["rt"] for r in rows) == [12, 18], "one row per rate, and a whole rate is written whole"
    assert all("val" not in r for r in rows)
    eighteen = next(r for r in rows if r["rt"] == 18)
    assert eighteen["txval"] == 2_000.00 and [r["num"] for r in rows] == [1, 2]
    assert "hsn_b2b" not in out.payload["hsn"] and not [g for g in out.gaps if g["kind"] == GAP_HSN_DESC_IS_THE_LINES]


def test_from_may_2025_the_rows_are_two_tabs_by_recipient_each_numbered_from_one():
    out = _build([
        _invoice("INV/1", [_line()]),
        _invoice("CN/1", [_line(taxable=10_000)], transaction_type="credit_note", category=GSTInvoiceCategory.CDNR),
        _invoice("INV/2", [_line("998314", desc="Consulting")], category=GSTInvoiceCategory.B2CS, gstin=""),
        _invoice("EXP/1", [_line("847130", rate=0.0)], category=GSTInvoiceCategory.EXP_WOP, gstin=""),
    ], period="052025")
    hsn = out.payload["hsn"]
    assert set(hsn) == {"hsn_b2b", "hsn_b2c"}, "no data list once the period is split"
    b2b, b2c = hsn["hsn_b2b"], hsn["hsn_b2c"]
    assert [r["num"] for r in b2b] == [1] and [r["num"] for r in b2c] == [1, 2]
    # the registered invoice less the note to the same registered recipient, in B2B
    assert b2b[0]["hsn_sc"] == "847130" and b2b[0]["txval"] == 900.00 and b2b[0]["rt"] == 18
    assert {(r["hsn_sc"], r["rt"]) for r in b2c} == {("998314", 18), ("847130", 0)}, "exports are B2C"
    for r in b2b + b2c:
        assert r["user_desc"] and r["desc"] and "val" not in r and "_tab" not in r
    assert table_12_rows(hsn) == b2b + b2c


def test_a_period_with_only_registered_recipients_has_no_b2c_list():
    out = _build([_invoice("INV/1", [_line()])], period="062026")
    assert set(out.payload["hsn"]) == {"hsn_b2b"}


def test_the_description_notice_is_said_once_and_reported_not_withheld():
    out = _build([_invoice("INV/1", [_line()]), _invoice("INV/2", [_line("998314")])], period="062026")
    notes = [g for g in out.gaps if g["kind"] == GAP_HSN_DESC_IS_THE_LINES]
    assert len(notes) == 1 and "PracticeSync does not hold that master" in notes[0]["reason"]
    assert GAP_HSN_DESC_IS_THE_LINES in REPORTED_NOT_WITHHELD
    assert not [g for g in withheld_gaps(out.gaps) if g["kind"] == GAP_HSN_DESC_IS_THE_LINES]


def test_a_rate_the_portal_does_not_take_is_reported_and_the_row_still_filed():
    out = _build([_invoice("INV/1", [_line(rate=9.0)], date="2024-06-10")], period="062024")
    gaps = [g for g in out.gaps if g["kind"] == GAP_HSN_RATE_NOT_ACCEPTED]
    assert gaps and "9" in gaps[0]["reason"] and gaps[0]["reference_no"] == "INV/1"
    assert out.payload["hsn"]["data"][0]["rt"] == 9
    assert GAP_HSN_RATE_NOT_ACCEPTED in REPORTED_NOT_WITHHELD


def test_a_document_with_no_lines_in_a_rate_wise_period_says_its_rate_cannot_be_stated():
    inv = _invoice("INV/1", [], date="2024-06-10")
    out = _build([inv], period="062024")
    row = out.payload["hsn"]["data"][0]
    assert row["hsn_sc"] == "OTH" and "rt" not in row
    assert any(g["kind"] == GAP_HSN_RATE_NOT_ACCEPTED and "no line detail" in g["reason"] for g in out.gaps)


def test_the_shared_reader_reads_either_shape():
    assert table_12_rows({"data": [{"hsn_sc": "1"}]}) == [{"hsn_sc": "1"}]
    assert table_12_rows({"hsn_b2b": [{"hsn_sc": "1"}], "hsn_b2c": [{"hsn_sc": "2"}]}) == [{"hsn_sc": "1"}, {"hsn_sc": "2"}]
    assert table_12_rows(None) == [] and table_12_rows({"data": "junk"}) == []
