"""GSTR-1 payload builder — assembles GSTN-compatible JSON.

CGST Act Section 37 — furnishing details of outward supplies.
GSTN API Specification v1.3 (July 2023).

Table mapping:
  4A  → B2B  (supplies to registered persons)
  4B  → B2CS (unregistered, intra-state or inter-state ≤₹2.5L)
  4C  → B2CL (unregistered, inter-state, above the limit in force on the
        invoice date — ₹1,00,000 from 01-08-2024, ₹2,50,000 before it; see
        classifier.b2cl_threshold_paise)
  9B  → CDNR (credit/debit notes to registered)
  9B  → CDNUR (credit/debit notes to unregistered)
  6A  → EXP  (exports)
  12  → HSN  (HSN/SAC summary)
  13  → DOC  (documents issued summary)

All amounts in paise internally; converted to rupees (2 decimal) for GSTN JSON.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from dataclasses import dataclass, field
from typing import Optional, Sequence

from . import document_series, ecommerce_operator, goods_or_services, gstr1_items, gstr1_operator_tables, hsn_digits, table_13_coverage as _table_13_coverage, uqc
from .classifier import B2B_SECTION_CATEGORIES, GSTInvoiceCategory


@dataclass(frozen=True)
class InvoiceLine:
    """Single line item on an invoice."""
    hsn_sac_code: str
    description: str
    quantity: float
    #: Optional deliberately. Two feeders used to substitute a unit for an
    #: unrecorded one — `gst_return_service` "OTH" and `services/gst_from_books` "NOS" —
    #: which made `uqc.GAP_UQC_NOT_RECORDED` unreachable from either and, in
    #: the second, asserted the goods were counted in NUMBERS. Table 12 still
    #: files a code (see `_hsn_summary_and_gaps`); the substitution happens
    #: where the row is built, once, beside the gap that says nobody recorded
    #: one.
    unit: Optional[str]
    rate_paise: int
    taxable_paise: int
    gst_rate: float    # e.g. 18.0
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int


@dataclass(frozen=True)
class InvoiceForGSTR1:
    """Transaction fields required to build GSTR-1 tables."""
    id: str
    transaction_type: str
    reference_no: str              # invoice number
    transaction_date: str          # YYYY-MM-DD
    party_gstin: str | None
    party_name: str
    place_of_supply: str           # 2-digit state code
    is_interstate: bool
    taxable_amount_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int
    is_reverse_charge: bool
    invoice_type: str              # Regular | SEZ_with_payment | SEZ_without_payment | Deemed_export
    supply_type: str
    gst_invoice_category: GSTInvoiceCategory
    original_invoice_ref: str | None  # for CDNR/CDNUR
    original_invoice_date: str | None
    lines: list[InvoiceLine]
    # Invoice-level round-off (nearest ₹1), integer paise. DEFAULT 0 so existing
    # callers/invoices are unchanged; included in the GSTN invoice "val" so the
    # reported invoice value reconciles to the invoice's printed total. Does not
    # affect taxable value or tax (CGST Act §15).
    round_off_paise: int = 0
    # THE SHIPPING BILL AN EXPORT IS REFUNDED AGAINST — GSTN sbnum / sbdt /
    # sbpcode in Table 6A. These were emitted as empty string literals because
    # there was nowhere to record them (migration 349 adds the columns). CGST
    # Rule 96(1) makes the shipping bill the application for refund of the IGST
    # paid on an export, matched against ICEGATE: with no number and no date
    # there is nothing to match. None means not recorded, which is reported as
    # a gap rather than filed as "".
    shipping_bill_no: str | None = None
    shipping_bill_date: str | None = None    # YYYY-MM-DD; DD-MM-YYYY at the boundary
    port_code: str | None = None
    # A note to an unregistered person only: whether the invoice it adjusts is one GSTR-1 declares invoice by invoice in Table 5 (inter-State and
    # above the limit of its own date). None where the note names no invoice, so nobody can say.
    adjusts_a_table_5_invoice: bool | None = None
    # A supply through an e-commerce operator and who pays its tax (`ecommerce_operator`), with the operator's GSTIN, or the supplier's where the
    # client is the operator. A note carries its invoice's. None is an ordinary supply, and so is one of a period whose form had no such table.
    ecommerce_supply: str | None = None
    ecommerce_gstin: str | None = None


@dataclass(frozen=True)
class CancelledDocument:
    """A document whose number was ISSUED and then cancelled (GST-18).

    Table 13 declares it: the number was consumed under CGST Rule 46(b)'s
    consecutive series and no supply was made under it, so a return that
    reports only the live documents leaves a hole in the series it declares.

    Its own type, not an `InvoiceForGSTR1` with a flag: a cancelled document
    has no taxable value, no tax and no place in any other table, and a flag
    on the invoice would invite the next reader to let one through to Table 4.
    """

    reference_no: str
    transaction_type: str   # sales_invoice | credit_note | debit_note


# GSTR-1 permits paise, so its GSTN JSON uses 2-decimal rupees. Canonical
# conversion lives in the shared GST money module (GSTR-3B uses whole rupees).
from domain.gst.money import paise_to_rupees_2dp as _paise_to_rupees


def _period_start(period: str) -> str:
    """The first day of an MMYYYY tax period, as ISO YYYY-MM-DD.

    `hsn_digits` forks on 01-04-2021 and takes an ISO date, so the period has
    to be turned into one somewhere. Here rather than there: MMYYYY is this
    module's own wire format and the domain rule should not have to know it.
    A malformed period answers with the post-2021 date — the CURRENT rule and
    the stricter of the two, which is the direction that cannot under-report.
    """
    p = (period or "").strip()
    if len(p) == 6 and p.isdigit():
        mm, yyyy = p[:2], p[2:]
        if "01" <= mm <= "12":
            return f"{yyyy}-{mm}-01"
    return hsn_digits.COMMENCEMENT


def _format_date_gstn(iso_date: str) -> str:
    """Convert YYYY-MM-DD to DD-MM-YYYY (GSTN format)."""
    parts = iso_date.split("-")
    if len(parts) != 3:
        return iso_date
    return f"{parts[2]}-{parts[1]}-{parts[0]}"


@dataclass
class GSTR1Payload:
    """Assembled GSTR-1 payload ready for GSTN upload."""
    gstin: str
    period: str          # MMYYYY
    payload: dict        # GSTN-compatible JSON
    summary: dict        # human-readable summary for CA review
    invoice_count: int
    taxable_total_paise: int
    tax_total_paise: int
    # DOCUMENTS THIS PAYLOAD DOES NOT CARRY, and why.
    #
    # A GSTR-1 that silently omits a document is worse than one that refuses to
    # build: the CA files a return short and finds out from the recipient. One
    # omission was already happening without a word —
    #
    #   * an SEZ supply or deemed export with no recipient GSTIN, which cannot
    #     go in the b2b section because ctin is what the recipient's return
    #     matches on.
    #
    # Each entry is {"kind", "reference_no", "reason"}. Empty is the normal
    # case and means the payload is complete.
    gaps: list[dict] = field(default_factory=list)


def _notes_that_name_no_invoice(notes: Sequence[InvoiceForGSTR1]) -> list[dict]:
    """The consumer notes whose sale cannot be told to be of Table 5 or of Table 7, each named."""
    gaps: list[dict] = []
    for inv in notes:
        if _cdnur_type(inv) == CDNUR_B2CL and inv.adjusts_a_table_5_invoice is None:
            gaps.append({
                "kind": "CDNUR",
                "reference_no": inv.reference_no,
                "reason": (
                    "This note to a consumer in another State names no invoice, so it cannot be told whether the sale was large enough for Table 5. "
                    "It is declared in Table 9B, as a note on a Table 5 invoice. If the invoice was within the limit, the note belongs in Table 7 "
                    "instead: link the note to its invoice and build the return again."),
            })
    return gaps


def build_gstr1(
    invoices: Sequence[InvoiceForGSTR1],
    gstin: str,
    period: str,
    aggregate_turnover_paise: Optional[int] = None,
    cancelled_documents: Optional[Sequence[CancelledDocument]] = None,
    other_documents: Optional[_table_13_coverage.OtherDocuments] = None,
) -> GSTR1Payload:
    """Build the complete GSTR-1 payload from classified invoices.

    `other_documents` is what Table 13 declares beside the invoices and notes: the challans, self-invoices and payment vouchers one of the
    form's rows names (POST-A-415). They declare no supply and reach no other table.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Args:
        invoices: All classified, posted transactions for the period.
        gstin: Taxpayer GSTIN (2-digit state + PAN + entity + Z + checksum).
        period: MMYYYY filing period string.
        aggregate_turnover_paise: the client's CGST §2(6) aggregate turnover
            for the PRECEDING financial year, which is what Notification
            78/2020-Central Tax reads on for the Table 12 HSN digit
            requirement. **None means nobody recorded it**: what
            every client owes is reported and the rest is asked as one question.
            The default used to be `0`, which is a real turnover meaning
            "below every threshold", so an unrecorded client was silently told
            HSN was optional (GST-17). Zero still means zero.

        cancelled_documents: documents whose numbers were ISSUED and then
            cancelled, for Table 13. **None means nobody looked** — the table's
            `cancel` is then 0 and the return SAYS the count was not read,
            rather than declaring that none were cancelled. An empty sequence
            means somebody looked and found none.

    Returns:
        GSTR1Payload with GSTN-compatible JSON and human-readable summary.
    """
    # A supply on which the e-commerce operator pays the tax is in Table 14 or 15 and in none of Tables 4 to 10 (POST-B-094).
    every_document = invoices
    invoices = gstr1_operator_tables.of_the_other_tables(every_document)
    # Tables 4A, 6B and 6C all live in the GSTN `b2b` section, distinguished by
    # inv_typ — see classifier.B2B_SECTION_CATEGORIES and _INV_TYP below.
    b2b_invoices = [i for i in invoices
                    if i.gst_invoice_category in B2B_SECTION_CATEGORIES]
    # Table 7 is "Net of debit notes and credit notes", so the notes 9B does not take are in it (`_build_b2cs`).
    b2cs_invoices = [i for i in invoices if i.gst_invoice_category == GSTInvoiceCategory.B2CS
                     or (i.gst_invoice_category == GSTInvoiceCategory.CDNA and _cdnur_type(i) is None)]
    b2cl_invoices = [i for i in invoices if i.gst_invoice_category == GSTInvoiceCategory.B2CL]
    cdnr_invoices = [i for i in invoices if i.gst_invoice_category == GSTInvoiceCategory.CDNR]
    cdnur_invoices = [i for i in invoices if i.gst_invoice_category == GSTInvoiceCategory.CDNA]
    nil_invoices = [i for i in invoices if i.gst_invoice_category == GSTInvoiceCategory.NIL_EXEMPT]
    exp_invoices = [i for i in invoices if i.gst_invoice_category in (
        GSTInvoiceCategory.EXP_WP, GSTInvoiceCategory.EXP_WOP
    )]

    # NO `gt` AND NO `cur_gt` (POST-A-803). The offline tool asks for the two only for FY 2017-18 (returns.ctrl.js, `isAggregate`), where they are the
    # preceding year's turnover and that of "April to June, 2017" (dashboard.html), and a file for any other year carries neither. Until 26-12-2026
    # this wrote both: 0.00 where nobody had recorded the turnover, and this month's sales under the second name.
    payload: dict = {"gstin": gstin, "fp": period}

    # An SEZ / deemed-export document with no recipient GSTIN is reported as a
    # gap below and kept OUT of the section — a group keyed on ctin "" is a
    # rejection at upload, and one bad document would take the whole return
    # with it.
    b2b = _build_b2b([i for i in b2b_invoices
                      if i.party_gstin
                      or i.gst_invoice_category is GSTInvoiceCategory.B2B])
    if b2b:
        payload["b2b"] = b2b

    b2cs = _build_b2cs(b2cs_invoices)
    if b2cs:
        payload["b2cs"] = b2cs

    b2cl = _build_b2cl(b2cl_invoices)
    if b2cl:
        payload["b2cl"] = b2cl

    nil = _build_nil(nil_invoices)
    if nil:
        payload["nil"] = {"inv": nil}

    cdnr = _build_cdnr(cdnr_invoices)
    if cdnr:
        payload["cdnr"] = cdnr

    cdnur = _build_cdnur(cdnur_invoices)
    if cdnur:
        payload["cdnur"] = cdnur

    exp = _build_exp(exp_invoices)
    if exp:
        payload["exp"] = exp

    payload.update(gstr1_operator_tables.sections(every_document, items=_build_invoice_items, by_rate=_by_rate, is_inter_state=_is_inter_state,
                                                  invoice_type=lambda i: _INV_TYP.get(i.gst_invoice_category, "R"), day=_format_date_gstn))

    # The digit requirement forked on 01-04-2021, so Table 12 needs the
    # PERIOD as well as the turnover — a belated GSTR-1 for an earlier period
    # is filed under the rule in force for that period.
    # Table 12 is checked by the portal against Tables 4 to 9 and 15, and not 14 (GSTN's GSTR-1 FAQs), so the documents of Table 15 are in it.
    in_table_15 = gstr1_operator_tables.invoices_of_table_15(every_document)
    hsn, hsn_uqc_gaps = _hsn_summary_and_gaps(
        [*invoices, *in_table_15], aggregate_turnover_paise, _period_start(period))
    if hsn:
        payload["hsn"] = _table_12_block(hsn)

    doc_issue = _build_doc_summary(every_document, cancelled_documents or (), other_documents)
    if doc_issue:
        payload["doc_issue"] = {"doc_det": doc_issue}

    # ── What is NOT in the payload, said out loud ───────────────────────────
    gaps: list[dict] = []
    # Table 12's units, gathered on the same walk that built its rows. These
    # are reported even though the row IS filed, because what is wrong with it
    # is invisible in the figure: "15" reads as a quantity whether or not it
    # added boxes to pieces.
    gaps.extend(hsn_uqc_gaps)
    # TABLE 13's CANCELLED COUNT, when nobody supplied one (GST-18). A nil that
    # means "we did not look" is not a nil that means "none were cancelled",
    # and the table declares exactly that difference: a cancelled number was
    # consumed under Rule 46(b) and no supply was made under it.
    if cancelled_documents is None and doc_issue:
        gaps.append({
            "kind": GAP_CANCELLED_NOT_READ,
            "reference_no": "",
            "reason": document_series.CANCELLED_NOT_SUPPLIED,
        })
    for inv in b2b_invoices:
        if inv.gst_invoice_category is GSTInvoiceCategory.B2B or inv.party_gstin:
            continue
        gaps.append({
            "kind": inv.gst_invoice_category.value,
            "reference_no": inv.reference_no,
            "reason": (
                "A supply to an SEZ or a deemed export is declared inside the "
                "b2b section against the RECIPIENT's GSTIN. This document has none "
                "recorded, so it cannot be declared. Record the recipient's "
                "GSTIN, or reclassify the supply."),
        })
    for inv in exp_invoices:
        if inv.gst_invoice_category is not GSTInvoiceCategory.EXP_WP:
            # Under an LUT or bond the refund is claimed by a separate
            # application under Rule 89, so a missing shipping bill does not
            # break a matching that never happens. The field is still emitted
            # when recorded; it is only the GAP that is scoped to WPAY, so the
            # warning stays worth reading.
            continue
        if inv.shipping_bill_no and inv.shipping_bill_date:
            continue
        gaps.append({
            "kind": "EXP_WP",
            "reference_no": inv.reference_no,
            "reason": (
                "This export was made on payment of IGST and no shipping bill "
                "is recorded. CGST Rule 96(1) makes the shipping bill the "
                "application for refund of that tax, granted by matching this "
                "Table 6A entry against ICEGATE — with no number and date "
                "there is nothing to match and the refund does not arrive. "
                "Record the shipping bill number, its date and the port code."),
        })
    gaps.extend(_notes_that_name_no_invoice(cdnur_invoices))
    gaps.extend(gstr1_operator_tables.gaps(every_document))

    all_sales = [i for i in every_document if i.transaction_type == "sales_invoice"]
    taxable_total = sum(i.taxable_amount_paise for i in all_sales)
    tax_total = sum(i.cgst_paise + i.sgst_paise + i.igst_paise for i in all_sales)

    summary = {
        "period": period,
        "gstin": gstin,
        "counts": {
            "b2b": sum(len(g["inv"]) for g in b2b),
            "b2cs_rate_groups": len(b2cs),
            "b2cl": sum(len(g["inv"]) for g in b2cl),
            "credit_notes_registered": len(cdnr_invoices),
            "credit_notes_unregistered": len(cdnur_invoices),
            "exports": len(exp_invoices),
            # Table 6B and 6C, counted separately from 4A even though all three
            # ride in the same `b2b` section — a CA reviewing the summary needs
            # to see that a zero-rated supply was declared as one.
            "sez": sum(1 for i in b2b_invoices if i.gst_invoice_category in (
                GSTInvoiceCategory.SEZ_WP, GSTInvoiceCategory.SEZ_WOP)),
            "deemed_exports": sum(1 for i in b2b_invoices
                                  if i.gst_invoice_category is GSTInvoiceCategory.DEEMED_EXPORT),
            # Table 8. Counted so a CA reviewing the summary can see nil/exempt
            # turnover was declared — it was absent from the payload entirely
            # before, and absent from this summary too, so nothing on screen
            # revealed that it had been dropped.
            "nil_exempt": len(nil_invoices),
            # Tables 14 and 15, by who pays the tax. The first of the three is ALSO in a table of its own above.
            "operator_collects_tcs": len(gstr1_operator_tables.of_kind(every_document, ecommerce_operator.COLLECTS_TCS)),
            "operator_pays_tax": len(gstr1_operator_tables.of_kind(every_document, ecommerce_operator.PAYS_TAX)),
            "client_is_operator": len(in_table_15),
        },
        "totals_rupees": {
            "taxable": _paise_to_rupees(taxable_total),
            "cgst": _paise_to_rupees(sum(i.cgst_paise for i in all_sales)),
            "sgst": _paise_to_rupees(sum(i.sgst_paise for i in all_sales)),
            "igst": _paise_to_rupees(sum(i.igst_paise for i in all_sales)),
        },
    }

    return GSTR1Payload(
        gstin=gstin,
        period=period,
        payload=payload,
        summary=summary,
        invoice_count=len(all_sales),
        taxable_total_paise=taxable_total,
        tax_total_paise=tax_total,
        gaps=gaps,
    )


# ── Tables 4A, 6B and 6C: the GSTN `b2b` section ─────────────────────────────

# inv_typ — which of the three tables inside `b2b` an invoice belongs to.
#
# THE FOUR CODES ARE THE ONE THING HERE THAT COULD NOT BE VERIFIED FROM INSIDE
# THIS REPOSITORY. Direct egress is refused by this environment's proxy (see
# docs/audits/2026-09-07-market-research/), so the GSTN schema could not be
# re-read; they come from the 2026-09-07 audit's evidence and match the
# published GSTR-1 JSON schema as recorded there. Held as ONE map so a
# correction is a single edit rather than a search.
#
# What was there before was certainly wrong under any reading: `inv.invoice_type
# if != "Regular" else "R"` emitted this application's OWN internal strings —
# "SEZ_with_payment", "Deemed_export" — into a field the portal parses as an
# enum. And the routing meant it never fired anyway, because SEZ and deemed
# exports were sent to Table 6A instead, which has no inv_typ and no ctin.
_INV_TYP = {
    GSTInvoiceCategory.B2B: "R",                 # regular — Table 4A
    GSTInvoiceCategory.SEZ_WP: "SEWP",           # SEZ, with payment — Table 6B
    GSTInvoiceCategory.SEZ_WOP: "SEWOP",         # SEZ, under LUT/bond — Table 6B
    GSTInvoiceCategory.DEEMED_EXPORT: "DE",      # deemed export — Table 6C
}


def _build_b2b(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Group B2B, SEZ and deemed-export invoices by receiver GSTIN.

    GSTN format: [{ctin, inv: [{inum, idt, val, pos, rchrg, inv_typ, itms}]}]
    """
    by_gstin: dict[str, list[InvoiceForGSTR1]] = {}
    for inv in invoices:
        gstin = inv.party_gstin or ""
        by_gstin.setdefault(gstin, []).append(inv)

    result = []
    for receiver_gstin, invs in by_gstin.items():
        invoice_list = []
        for inv in invs:
            invoice_list.append({
                "inum": inv.reference_no,
                "idt": _format_date_gstn(inv.transaction_date),
                "val": _paise_to_rupees(inv.taxable_amount_paise + inv.cgst_paise + inv.sgst_paise + inv.igst_paise + inv.cess_paise + inv.round_off_paise),
                "pos": inv.place_of_supply or "",
                "rchrg": "Y" if inv.is_reverse_charge else "N",
                # From the CATEGORY, which is what routed the invoice here, so
                # the section it lands in and the code it declares cannot
                # disagree. Anything not in the map is a regular supply.
                "inv_typ": _INV_TYP.get(inv.gst_invoice_category, "R"),
                "itms": _build_invoice_items(inv),
            })
        result.append({"ctin": receiver_gstin, "inv": invoice_list})
    return result


def _is_inter_state(inv: InvoiceForGSTR1) -> bool:
    """Which tax heads a document's rows carry. A supply out of India, or to an SEZ developer or unit, is inter-State whatever the document's own
    flag says (IGST Act s.7(5)(a) and (b)), so an export under a bond is a nil of IGST and not a nil of CGST and SGST."""
    return (inv.is_interstate or inv.supply_type == "zero_rated" or inv.place_of_supply == "96"
            or inv.invoice_type in ("SEZ_with_payment", "SEZ_without_payment"))


def _by_rate(inv: InvoiceForGSTR1) -> dict[float, list[int]]:
    """A document's [taxable value, IGST, CGST, SGST, cess] in paise, for each GST rate on it."""
    if not inv.lines:
        # Header-level fallback when line items are not stored
        return {_infer_rate(inv): [inv.taxable_amount_paise, inv.igst_paise, inv.cgst_paise, inv.sgst_paise, inv.cess_paise]}
    by_rate: dict[float, list[int]] = {}
    for line in inv.lines:
        sums = by_rate.setdefault(line.gst_rate, [0, 0, 0, 0, 0])
        for k, paise in enumerate((line.taxable_paise, line.igst_paise, line.cgst_paise, line.sgst_paise, line.cess_paise)):
            sums[k] += paise
    return by_rate


def _build_invoice_items(inv: InvoiceForGSTR1) -> list[dict]:
    """The `itms` array: one row per GST rate, with the heads this supply is charged under (`gstr1_items.heads`)."""
    return [
        {"num": n, "itm_det": {
            "txval": _paise_to_rupees(txval), "rt": rate,
            **gstr1_items.heads(is_interstate=_is_inter_state(inv), igst_paise=igst, cgst_paise=cgst, sgst_paise=sgst, cess_paise=cess)}}
        for n, (rate, (txval, igst, cgst, sgst, cess)) in enumerate(_by_rate(inv).items(), start=1)
    ]


def _infer_rate(inv: InvoiceForGSTR1) -> float:
    """Infer GST rate from tax amounts when no line items are stored."""
    if inv.taxable_amount_paise == 0:
        return 0.0
    total_tax = inv.cgst_paise + inv.sgst_paise + inv.igst_paise
    rate = (total_tax * 100 * 100) // inv.taxable_amount_paise  # integer paise math
    return float(rate) / 100


# ── Table 4B: B2CS ────────────────────────────────────────────────────────────

def _build_b2cs(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Build B2CS table grouped by rate, place of supply, AND supply type (INTER/INTRA).

    GSTN format: [{sply_ty, typ, rt, pos, txval, iamt, camt, samt, csamt}]
    B2CS = unregistered buyer, intra-state OR inter-state up to the limit of the invoice's date.

    NET OF NOTES (POST-A-898, 26-12-2026). The form's heading for Table 7 is "Taxable supplies (Net of debit notes and credit notes) to
    unregistered persons other than the supplies covered in Table 5", and its instruction 7 (Notification 26/2022-Central Tax) says "Values
    shall be net of credit and debit notes". A credit note takes its lines off the row of its rate and place of supply and a debit note adds
    them. A row may come out negative: "Negative value can be mentioned in this table, if required" (the form's earlier instruction 12(ii)),
    and the offline tool takes one. Until then a note 9B has no row for was left out and the CA was told to reduce the figure by hand.

    GSTN spec requires separate rows when sply_ty differs, even at identical rate+POS.
    Key includes is_interstate so INTER and INTRA are never merged.
    """
    # Key: (rate, place_of_supply, is_interstate) — all three determine a distinct GSTN row
    #
    # GROUPED BY THE RATE ON EACH LINE, not by a rate inferred from the whole
    # invoice. _infer_rate is total tax / taxable value, so an invoice carrying
    # a 5% line and an 18% line produced a single row at 11.5% — a rate that
    # does not exist in the tariff and that the portal has no bucket for. The
    # tax TOTAL was right, which is why it survived: the return balanced and the
    # rate-wise breakup was fiction.
    #
    # This is the grouping _build_invoice_items has always done for B2B; Table 7
    # is the same question asked across invoices instead of within one. The
    # header-level fallback below is that function's too, and applies for the
    # same reason: an invoice with no stored lines has one rate by definition,
    # so inferring it is a reading of the data rather than a blend of rates.
    by_key: dict[tuple, dict] = {}
    for inv in invoices:
        pos, inter = inv.place_of_supply or "", inv.is_interstate
        if inv.lines:
            contributions = [
                (ln.gst_rate, ln.taxable_paise, ln.igst_paise, ln.cgst_paise,
                 ln.sgst_paise, ln.cess_paise)
                for ln in inv.lines
            ]
        else:
            contributions = [
                (_infer_rate(inv), inv.taxable_amount_paise, inv.igst_paise,
                 inv.cgst_paise, inv.sgst_paise, inv.cess_paise)
            ]
        sign = -1 if inv.transaction_type == "credit_note" else 1
        for rate, txval, iamt, camt, samt, csamt in contributions:
            key = (rate, pos, inter)
            if key not in by_key:
                by_key[key] = {"txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
            by_key[key]["txval"] += sign * txval
            by_key[key]["iamt"] += sign * iamt
            by_key[key]["camt"] += sign * camt
            by_key[key]["samt"] += sign * samt
            by_key[key]["csamt"] += sign * csamt

    return [
        {
            # "sply_ty", not "sply_tp". Read out of the GSTN Returns Offline
            # Tool V3.2.4 (app/utility/returnStructure.js, case 'b2cs'), which
            # is the generator a taxpayer filing by hand uploads through. The
            # nil table in this same file has always used sply_ty; b2cs used a
            # spelling that appears nowhere in the schema.
            # Comes from the grouping key — no representative-invoice lookup.
            "sply_ty": "INTER" if is_interstate else "INTRA",
            "rt": rate,
            # E-commerce indicator. The tool offers exactly one value, "OE" —
            # Other Than E-COMMERCE — because supplies through an operator
            # moved to their own table (supeco, Table 14, beside this one).
            # The field was absent entirely.
            "typ": "OE",
            "pos": pos,
            "txval": _paise_to_rupees(totals["txval"]),
            **gstr1_items.heads(is_interstate=is_interstate, igst_paise=totals["iamt"], cgst_paise=totals["camt"],
                                sgst_paise=totals["samt"], cess_paise=totals["csamt"]),
        }
        for (rate, pos, is_interstate), totals in by_key.items()
    ]


# ── Table 4C: B2CL ────────────────────────────────────────────────────────────

def _build_b2cl(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Build B2CL table grouped by place of supply.

    GSTN format: [{pos, inv: [{inum, idt, val, itms}]}]
    """
    by_pos: dict[str, list[InvoiceForGSTR1]] = {}
    for inv in invoices:
        pos = inv.place_of_supply or ""
        by_pos.setdefault(pos, []).append(inv)

    return [
        {
            "pos": pos,
            "inv": [
                {
                    "inum": inv.reference_no,
                    "idt": _format_date_gstn(inv.transaction_date),
                    "val": _paise_to_rupees(inv.taxable_amount_paise + inv.igst_paise + inv.cess_paise + inv.round_off_paise),
                    "itms": _build_invoice_items(inv),
                }
                for inv in invs
            ],
        }
        for pos, invs in by_pos.items()
    ]


# ── Table 8: Nil-rated, exempted and non-GST outward supplies ────────────────

# GSTN sply_ty codes. The prefixes are genuinely confusable: INTR* is
# INTER-state, INTRA* is INTRA-state. Getting them backwards silently files
# every nil supply against the wrong half of table 8.
_NIL_SPLY_TY = {
    (True, True):   "INTRB2B",    # inter-state, registered buyer
    (True, False):  "INTRB2C",    # inter-state, unregistered
    (False, True):  "INTRAB2B",   # intra-state, registered
    (False, False): "INTRAB2C",   # intra-state, unregistered
}

# supply_type → the table 8 amount column it belongs in. CGST §23 / §11:
# nil-rated (taxable at 0%), exempted (notified exempt), and non-GST (outside
# GST altogether, e.g. petrol, alcohol) are three distinct declarations, not
# one bucket.
_NIL_AMOUNT_FIELD = {
    "nil_rated": "nil_amt",
    "exempt":    "expt_amt",
    "non_gst":   "ngsup_amt",
}


def _build_nil(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Table 8 — nil-rated, exempted and non-GST outward supplies.

    GSTN format: [{sply_ty, nil_amt, expt_amt, ngsup_amt}]

    WHY THIS EXISTS
        classify_transaction routes nil_rated / exempt / non_gst to NIL_EXEMPT
        ahead of every other check, and nothing here consumed that category —
        so every such supply was computed, categorised, and then silently
        dropped from the payload. A firm with exempt turnover filed a GSTR-1
        that simply did not mention it.

        That also blocked credit and debit notes from inheriting their
        original invoice's classification (CGST §34): inheriting a nil supply
        moved the note into a table that was not being built, turning a
        wrong-table entry into no entry at all.

    A credit note SUBTRACTS. Table 8 reports net values for the period, and a
    note against a nil supply adjusts that supply — it is not a separate one.
    """
    by_key: dict[tuple, dict] = {}
    for inv in invoices:
        field = _NIL_AMOUNT_FIELD.get(inv.supply_type)
        if field is None:
            # Only the three §23/§11 categories belong in table 8. Anything
            # else reaching here would be a classifier change, and silently
            # folding it into nil_amt would misdeclare it.
            continue
        key = (inv.is_interstate, bool(inv.party_gstin))
        if key not in by_key:
            by_key[key] = {"nil_amt": 0, "expt_amt": 0, "ngsup_amt": 0}
        sign = -1 if inv.transaction_type == "credit_note" else 1
        by_key[key][field] += sign * inv.taxable_amount_paise

    return [
        {
            "sply_ty": _NIL_SPLY_TY[key],
            "nil_amt": _paise_to_rupees(totals["nil_amt"]),
            "expt_amt": _paise_to_rupees(totals["expt_amt"]),
            "ngsup_amt": _paise_to_rupees(totals["ngsup_amt"]),
        }
        for key, totals in by_key.items()
    ]


# ── Table 9B: CDNR / CDNUR ───────────────────────────────────────────────────

#: `inv_typ` of a registered note, off the invoice type it inherits from the supply it adjusts (CGST Act s.34). A note's own category says only that it
#: is a registered note, so `_INV_TYP` cannot be asked.
_NOTE_INV_TYP = {"SEZ_with_payment": "SEWP", "SEZ_without_payment": "SEWOP", "Deemed_export": "DE"}


def _build_cdnr(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Credit/debit notes to registered buyers.

    GSTN format: [{ctin, nt: [{ntty, nt_num, nt_dt, val, pos, rchrg, inv_typ, itms}]}]

    `inv_typ` is the field an invoice carries, and the tool writes it on every registered note (returnStructure.js, case 'cdnr'): without it a
    note against a supply to an SEZ or a deemed export is not told apart from an ordinary one (POST-A-803).
    """
    by_gstin: dict[str, list] = {}
    for inv in invoices:
        gstin = inv.party_gstin or ""
        by_gstin.setdefault(gstin, []).append(inv)

    return [
        {
            "ctin": g,
            "nt": [
                {
                    "ntty": "C" if inv.transaction_type == "credit_note" else "D",
                    "nt_num": inv.reference_no,
                    "nt_dt": _format_date_gstn(inv.transaction_date),
                    "val": _paise_to_rupees(inv.taxable_amount_paise + inv.cgst_paise + inv.sgst_paise + inv.igst_paise + inv.cess_paise + inv.round_off_paise),
                    "pos": inv.place_of_supply or "",
                    "rchrg": "Y" if inv.is_reverse_charge else "N",
                    "inv_typ": _NOTE_INV_TYP.get(inv.invoice_type, "R"),
                    "itms": _build_invoice_items(inv),
                }
                for inv in invs
            ],
        }
        for g, invs in by_gstin.items()
    ]


# The only values GSTR-1 Table 9B accepts for an unregistered note's `typ`,
# read from the GSTN Returns Offline Tool V3.2.4 (returns.fct.js, the cdnur
# type list). "B2CS" is NOT among them, and this builder used to emit it for
# every intra-state note.
#
# That is not an arbitrary omission. Table 9B reports notes against invoices
# reported invoice-wise; an intra-state B2C supply, or an inter-State one within
# the limit, is never reported invoice-wise, so its credit note has nothing to
# point at and is instead absorbed into the Table 7 (B2CS) summary for the
# period (`_build_b2cs`). A note declared as "B2CS" in 9B is a value the portal
# rejects.
CDNUR_B2CL = "B2CL"
CDNUR_EXPORT_WITH_PAYMENT = "EXPWP"
CDNUR_EXPORT_WITHOUT_PAYMENT = "EXPWOP"


def _cdnur_type(inv: InvoiceForGSTR1) -> str | None:
    """Which Table 9B row this note belongs on, or None if it belongs nowhere.

    None means "not reportable in 9B": a note to an unregistered person on a supply
    Table 7 holds, which `_build_b2cs` nets there (POST-A-898). An inter-State note whose
    invoice nobody can name stays here, and the return says so.
    """
    if inv.supply_type == "zero_rated" or inv.place_of_supply == "96":
        # Export note. With payment of IGST if the note carries IGST at all —
        # a without-payment (LUT/bond) supply has none, by construction.
        return (CDNUR_EXPORT_WITH_PAYMENT if inv.igst_paise
                else CDNUR_EXPORT_WITHOUT_PAYMENT)
    if inv.is_interstate and inv.adjusts_a_table_5_invoice is not False:
        return CDNUR_B2CL
    return None


def _build_cdnur(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Credit/debit notes to unregistered buyers.

    A note against an EXPORT names no place of supply: the tool refuses one that does (returnStructure.js, case 'cdnur' of
    `validateExcelMandatoryFields`). This wrote 96 there until 26-12-2026 (POST-A-803)."""
    return [
        {
            "ntty": "C" if inv.transaction_type == "credit_note" else "D",
            "nt_num": inv.reference_no,
            "nt_dt": _format_date_gstn(inv.transaction_date),
            "typ": _cdnur_type(inv),
            "val": _paise_to_rupees(inv.taxable_amount_paise + inv.igst_paise + inv.cess_paise + inv.round_off_paise),
            **({"pos": inv.place_of_supply or ""} if _cdnur_type(inv) == CDNUR_B2CL else {}),
            "itms": _build_invoice_items(inv),
        }
        for inv in invoices
        if _cdnur_type(inv) is not None
    ]


# ── Table 6A: Exports ─────────────────────────────────────────────────────────

def _build_exp(invoices: list[InvoiceForGSTR1]) -> list[dict]:
    """Export invoices — with or without payment of IGST."""
    by_type: dict[str, list] = {}
    for inv in invoices:
        exp_type = "WPAY" if inv.gst_invoice_category == GSTInvoiceCategory.EXP_WP else "WOPAY"
        by_type.setdefault(exp_type, []).append(inv)

    return [
        {
            "exp_typ": exp_type,
            "inv": [
                {
                    "inum": inv.reference_no,
                    "idt": _format_date_gstn(inv.transaction_date),
                    "val": _paise_to_rupees(inv.taxable_amount_paise + inv.igst_paise + inv.cess_paise + inv.round_off_paise),
                    # Empty where nothing is recorded — the portal accepts an
                    # export declared before the shipping bill is available and
                    # the details are furnished later by amendment. What is NOT
                    # acceptable is doing that silently, which is why an export
                    # WITH PAYMENT and no shipping bill is reported as a gap.
                    "sbpcode": inv.port_code or "",
                    "sbnum": inv.shipping_bill_no or "",
                    "sbdt": (_format_date_gstn(inv.shipping_bill_date)
                             if inv.shipping_bill_date else ""),
                    # Flat rows: the one document section the tool writes, and reads, without `itm_det` (gstr1_items).
                    "itms": gstr1_items.as_flat_rows(_build_invoice_items(inv)),
                }
                for inv in invs
            ],
        }
        for exp_type, invs in by_type.items()
    ]


# ── Table 12: HSN Summary ─────────────────────────────────────────────────────

# HOW MANY DIGITS IS `domain/gst/hsn_digits`, AND IT IS NOT A THRESHOLD TABLE
# THAT LIVES HERE (GST-17).
#
# What used to live here returned 6 above ₹5 crore, 4 above ₹1.5 crore and 0
# below — a hybrid of two notifications: the ₹1.5 crore rung is the pre-2021
# table's and the digit counts beside it are the post-2021 table's. So a client
# with ₹1 crore of turnover was told HSN was optional, where Notification
# 78/2020-Central Tax requires four digits on every B2B supply however small
# the turnover.
#
# And nothing enforced it. Its one consumer sliced the code to
# `max(required, len(code))`, whose length is the larger of the two — a slice
# that can never shorten anything. The requirement is REPORTED now, in
# `payload_gaps`, beside Table 12's unit gaps and for the same reasons.

#: Table 13's cancelled count was not read — see `build_gstr1`.
GAP_CANCELLED_NOT_READ = "cancelled_documents_not_read"
#: A sentence about the RETURN rather than about any document — what a
#: quarterly filer's payload cannot say about itself, say. `gst_return_service`
#: used to emit these under the literal kind "REPORTED_NOT_WITHHELD", which is
#: the name of the SET below and is not IN it, so `withheld_gaps` classified
#: them as documents held out of the payload — the opposite of what the name
#: they borrowed was reaching for.
GAP_RETURN_CAVEAT = "return_caveat"

#: A line whose HSN is shorter than the notification requires, or absent.
GAP_HSN_DIGITS = "hsn_digits_below_requirement"
#: A line whose HSN is not a code at all — it carries something other than
#: digits. ITS OWN KIND, not a long `GAP_HSN_DIGITS`, because the two are
#: different facts and a screen filtering on the kind would title this one
#: "below requirement" when the code may be eight characters long and still
#: refused. `uqc` makes the same split between an unrecorded unit and a wrong
#: one, for the same reason.
GAP_HSN_NOT_A_CODE = "hsn_is_not_a_code"
#: The requirement rests on an aggregate turnover nobody has recorded.
GAP_HSN_TURNOVER_NOT_RECORDED = "hsn_aggregate_turnover_not_recorded"
#: TABLE 12'S SHAPE MOVED TWICE, AND GSTN'S OWN TOOL IS WHERE IT IS WRITTEN (POST-A-602). Read on 12-12-2026 (IST) in the
#: Returns Offline Tool V3.2.4 downloaded from the GST portal (gst_offline_tool.zip; app/utility/returnStructure.js,
#: cases 'hsn', 'hsn(b2b)', 'hsn(b2c)'; app/public/uiassets/js/returns/returns.ctrl.js `newHSNStartDateConstant =
#: "052021"`; returns1.ctrl.js `HSN_BIFURCATION_START_DATE = "052025"`):
#:   * FROM THE MAY 2021 PERIOD a row is one HSN at one RATE: it carries `rt` and no longer `val`. This build kept the
#:     older row (one per HSN, `val`, no rate) for every period, so its Table 12 had a shape the portal stopped taking;
#:   * FROM THE MAY 2025 PERIOD the rows are two lists, `hsn.hsn_b2b` and `hsn.hsn_b2c`, each numbered from 1, and a
#:     row carries `user_desc` (the description the taxpayer gives) beside `desc` ("Description as per HSN Code",
#:     which the tool fills from GSTN's HSN master). Which supplies go in which tab is GSTN's advisory of 25-04-2025,
#:     read 30-11-2026: supplies to registered recipients (Tables 4A, 4B, 6B, 6C, their amendments and notes) in B2B,
#:     the rest, exports included, in B2C; the B2B tab may not be empty where B2B supplies are reported elsewhere,
#:     which grouping by the same categories as the B2B section guarantees.
TABLE_12_RATE_WISE_FROM = "2021-05-01"
TABLE_12_SPLIT_FROM = "2025-05-01"
#: The rates the tool accepts in Table 12 (`validatePattern(iInv['Rate'], ..., /^(0|0.1|0.25|1|1.5|3|5|6|7.5|12|18|28|40)$/)`).
TABLE_12_RATES = (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40)
#: A row whose rate is not one the portal takes, or a document with no line detail whose rate cannot be stated.
GAP_HSN_RATE_NOT_ACCEPTED = "hsn_rate_not_one_the_portal_takes"
#: The two tabs' "Description as per HSN Code" is GSTN's master description, which PracticeSync does not hold.
GAP_HSN_DESC_IS_THE_LINES = "hsn_description_is_the_lines_not_gstns"
HSN_DESC_IS_THE_LINES_REASON = (
    "In Table 12's two tabs, 'Description as per HSN Code' is GSTN's own description of the code, which the portal's "
    f"tool fills from its HSN master. {PRODUCT_NAME} does not hold that master (the firm's HSN library is the firm's own), "
    "so the description recorded on the line is given there as well as in the taxpayer's description. Check it against "
    "the portal's description of each code before filing."
)

#: THE TWO KINDS OF GAP, AND WHY A READER HAS TO TELL THEM APART.
#:
#: Most gaps name a document that could NOT be filed and is held out of the
#: payload — an SEZ supply with no recipient GSTIN, an export with no shipping
#: bill. Acting on one of those changes what the return contains.
#:
#: These report something about a row that IS in the payload: Table 12's units
#: and HSN digits are filed exactly as recorded and reported beside, and Table
#: 13's cancelled count says nobody read it. Acting on one changes a figure,
#: not the population.
#:
#: Named here rather than left to each reader's own prefix test, because three
#: test modules had started keeping private copies of "which kinds are not
#: about my question" — and a list like that is wrong the first time a kind is
#: added, silently, by passing.
REPORTED_NOT_WITHHELD = frozenset({
    GAP_HSN_DIGITS,
    GAP_HSN_NOT_A_CODE,
    GAP_RETURN_CAVEAT,
    GAP_HSN_TURNOVER_NOT_RECORDED,
    GAP_CANCELLED_NOT_READ,
    GAP_HSN_RATE_NOT_ACCEPTED,
    GAP_HSN_DESC_IS_THE_LINES,
    uqc.GAP_UQC_NOT_RECORDED,
    uqc.GAP_UQC_NOT_A_CODE,
    gstr1_operator_tables.GAP_OPERATOR_TAX_NOT_HELD,
})


def withheld_gaps(gaps: Sequence[dict]) -> list[dict]:
    """The gaps naming a document held OUT of the payload.

    The complement of `REPORTED_NOT_WITHHELD`, so a kind added there leaves
    this answer correct with nothing to update.
    """
    return [g for g in gaps if g.get("kind") not in REPORTED_NOT_WITHHELD]


def stamp_withheld(gaps: Sequence[dict]) -> list[dict]:
    """Every gap, each saying which of the two kinds of gap it is.

    THE DISTINCTION HAS TO CROSS THE WIRE OR THE SCREEN CANNOT MAKE IT.
    `Gstr1Findings` heads the whole list "Not declared in this return", which
    is true of a document held out and false of every member of
    `REPORTED_NOT_WITHHELD` — whose own reasons say the opposite ("Table 12
    files the code exactly as recorded"). A CA reading the heading believed a
    line was missing from a return that carries it.

    The alternative — shipping the SET to the browser and filtering there —
    is a second copy of the vocabulary, which is the Schedule III caption
    mistake. The server answers per gap and the screen renders what it is
    told; an ABSENT key reads as withheld in the browser, which is exactly
    today's rendering, so a frontend deployed ahead of a backend is unchanged
    rather than wrong.
    """
    return [{**g, "withheld": g.get("kind") not in REPORTED_NOT_WITHHELD}
            for g in gaps]


#: Which categories count as B2B for the digit requirement. Derived from the
#: classifier's own `B2B_SECTION_CATEGORIES` rather than listed, so a category
#: added there cannot quietly become B2C here — and B2C is the side where the
#: requirement falls away, so a miss would UNDER-report.
_B2B_FOR_HSN_DIGITS = frozenset(B2B_SECTION_CATEGORIES)
#: Table 12's B2B tab (POST-A-602): every supply to a registered recipient, which is the B2B section's own categories and
#: a note to a registered person (CDNR, Table 9B). A note to an unregistered person (CDNA) and everything else is B2C.
_TABLE_12_B2B_TAB = frozenset(B2B_SECTION_CATEGORIES | {GSTInvoiceCategory.CDNR})


def _build_hsn_summary(invoices: Sequence[InvoiceForGSTR1],
                       turnover_paise: Optional[int],
                       period_start: str = "2021-04-01") -> list[dict]:
    """Aggregate line items by HSN/SAC code for Table 12.

    The rows only. `_hsn_summary_and_gaps` is the one walk; this wrapper is
    kept because three test modules call it and because a caller that wants
    only the rows should not have to unpack a tuple.
    """
    block = _table_12_block(_hsn_summary_and_gaps(invoices, turnover_paise, period_start)[0])
    return block.get("data") or (block.get("hsn_b2b", []) + block.get("hsn_b2c", []))


def _hsn_summary_and_gaps(invoices: Sequence[InvoiceForGSTR1],
                          turnover_paise: Optional[int],
                          period_start: str = "2021-04-01",
                          ) -> tuple[list[dict], list[dict]]:
    """Table 12's rows AND what is wrong with the codes and units behind them.

    ONE WALK, deliberately. The gaps must be about exactly the lines that FEED
    a row: a line with no HSN code is skipped below and is not declared here at
    all, so reporting its unit would send a CA to fix a line this table does
    not carry. A second pass over the same invoices is a second definition of
    "in scope" and the two would drift.

    The HSN DIGIT requirement is the one exception to "exactly the lines that
    feed a row", and it has to be: a line with NO code is precisely the line
    the requirement is about, and it is the one this walk skips. So it is
    checked before the skip.

    `turnover_paise` is the client's CGST §2(6) aggregate turnover for the
    PRECEDING financial year, and `None` means nobody recorded it —
    a code short at any turnover is then reported, and the rest become one
    question for the return, rather than reading an absence as zero and calling
    HSN optional.
    """

    # A ROW IS KEYED BY WHAT THE PERIOD'S TABLE 12 SEPARATES (POST-A-602): (tab, HSN, UQC, rate). Before the May 2021
    # period the rate and the tab are both None; from May 2021 the rate is part of the key; from May 2025 the tab is too
    # ("b2b" for the B2B section's own categories, "b2c" for the rest). THE UNIT IS ALWAYS PART OF IT (POST-A-728 (2)):
    # the form gives each row one UQC and does not limit an HSN to one row, and GSTN's own Returns Offline Tool treats a
    # row as a duplicate only when HSN, UQC and rate all match ("//duplicate HSN, UQC, Rate", returns1.ctrl.js, read
    # 15-12-2026; the row shape is in sources/gst-offline-utilities/gstr1-offline-tool/table-12-excerpts.txt). So 10 BOX
    # and 5 PCS under one HSN and rate are two rows, each with its own quantity. This used to add them into one row under
    # the first unit seen and tell the CA that Table 12 carries one unit per HSN, which the tool shows is untrue.
    rate_wise = period_start >= TABLE_12_RATE_WISE_FROM
    split = period_start >= TABLE_12_SPLIT_FROM
    by_hsn: dict[tuple, dict] = {}
    # Per row: every RAW unit seen, and the invoice each was seen on, so the gap walk below can tell an unrecorded unit
    # (filed as "OTH") from one that was recorded and is not a code.
    units_seen: dict[tuple, list[tuple[str, Optional[str]]]] = {}
    rate_gaps: list[dict] = []
    uqc_gaps: list[dict] = []
    # One entry per line whose HSN is shorter than the notification requires,
    # and one question for the whole return when the turnover behind that
    # requirement was never recorded: how many lines it decides, and the digits.
    digit_gaps: list[dict] = []
    lines_the_turnover_decides, digits_at_most = 0, 0
    for inv in invoices:
        # Notes NET against the summary rather than being skipped (task #166).
        #
        # Table 12 summarises the period's outward supplies HSN-wise, and every
        # other table in the return already reports net of notes — a credit note
        # reduces the supply it adjusts (CGST §34), a sales debit note increases
        # it. Excluding them here left table 12 gross while tables 4-9 were net,
        # so the two halves of one return disagreed on the same turnover. That
        # mismatch is what GSTN's own totals validation flags.
        #
        # Quantity is signed too: goods returned under a credit note reduce the
        # quantity supplied, and an unsigned qty would overstate it while the
        # value beside it netted correctly.
        sign = -1 if inv.transaction_type == "credit_note" else 1
        # The requirement is per SUPPLY, not per return: below ₹5 crore
        # Notification 78/2020 requires four digits on B2B and leaves B2C
        # optional, so it is resolved inside the loop off this invoice's own
        # category rather than once for the period.
        requirement = hsn_digits.required_digits(
            turnover_paise,
            is_b2b=inv.gst_invoice_category in _B2B_FOR_HSN_DIGITS,
            period_start=period_start,
        )
        digits_at_most = max(digits_at_most, requirement.digits_at_most)
        tab = _table_12_tab(inv, split)
        if inv.lines:
            for line in inv.lines:
                # CHECKED BEFORE THE SKIP. A line with no HSN at all is exactly
                # what the requirement is about, and it is the line the walk
                # below drops — so testing after the `continue` would report
                # every shortfall except the complete absence.
                problem = hsn_digits.problem_with(line.hsn_sac_code, requirement)
                lines_the_turnover_decides += hsn_digits.turns_on_the_turnover(line.hsn_sac_code, requirement)
                if problem is not None:
                    raw_hsn = (line.hsn_sac_code or "").strip()
                    digit_gaps.append({
                        # An ABSENT code is the notification's question and
                        # takes the digits kind; a code that is PRESENT and is
                        # not digits is the field's own rule and takes its own.
                        "kind": (GAP_HSN_NOT_A_CODE
                                 if raw_hsn and not hsn_digits.is_a_code(raw_hsn)
                                 else GAP_HSN_DIGITS),
                        "reference_no": inv.reference_no,
                        "hsn_sc": (line.hsn_sac_code or "").strip(),
                        "reason": (
                            f"{problem}. Table 12 files the code exactly as "
                            f"recorded — correct it on the invoice line or on "
                            f"the product in the catalogue."),
                    })
                # FILED EXACTLY AS RECORDED. What used to stand here sliced the
                # code to `max(required, len(code))`, which can never shorten;
                # and truncating for real would file a code the client did not
                # issue. The notification sets a FLOOR, so a longer code is
                # already compliant and there is nothing to cut.
                code = (line.hsn_sac_code or "").strip()
                if not code:
                    continue
                rate = _table_12_line_rate(line, inv.reference_no, code, rate_wise, rate_gaps)
                key = (tab, code, uqc.normalise(line.unit) or "OTH", rate)
                if key not in by_hsn:
                    by_hsn[key] = {
                        "desc": line.description[:30],
                        # THE SUBSTITUTION LIVES HERE, ONCE. Table 12's `uqc`
                        # is a string in the schema, so an unrecorded unit has
                        # to become something — and "OTH" (OTHERS) is CBIC's
                        # own code for exactly that, which is what both feeders
                        # were already filing. What moved is WHERE: doing it at
                        # the feeder destroyed the fact that nobody recorded
                        # one, so `uqc.GAP_UQC_NOT_RECORDED` could not be
                        # reached from production at all and the CA was never
                        # told. The raw unit travels on `units_seen` below, so
                        # the gap walk still sees the absence.
                        "uqc": uqc.normalise(line.unit) or "OTH",
                        "qty": 0.0,
                        "txval": 0,
                        "iamt": 0,
                        "camt": 0,
                        "samt": 0,
                        "csamt": 0,
                    }
                units_seen.setdefault(key, []).append(
                    (inv.reference_no, line.unit))
                by_hsn[key]["qty"] += sign * line.quantity
                by_hsn[key]["txval"] += sign * line.taxable_paise
                by_hsn[key]["iamt"] += sign * line.igst_paise
                by_hsn[key]["camt"] += sign * line.cgst_paise
                by_hsn[key]["samt"] += sign * line.sgst_paise
                by_hsn[key]["csamt"] += sign * line.cess_paise
        else:
            # No line items — aggregate at invoice level (no HSN breakdown
            # possible). "OTH" is not an HSN code, so the requirement is
            # reported against this invoice rather than silently satisfied by
            # the placeholder.
            problem = hsn_digits.problem_with(None, requirement)
            lines_the_turnover_decides += hsn_digits.turns_on_the_turnover(None, requirement)
            if problem is not None:
                digit_gaps.append({
                    "kind": GAP_HSN_DIGITS,
                    "reference_no": inv.reference_no,
                    "hsn_sc": "",
                    "reason": (
                        f"{problem}. This document carries no line detail, so "
                        f"Table 12 reports it under the placeholder 'OTH'."),
                })
            code = "OTH"
            rate_gaps.extend(_no_lines_rate_gap(inv.reference_no, rate_wise))
            key = (tab, code, "OTH", None)
            if key not in by_hsn:
                by_hsn[key] = {"desc": "Other", "uqc": "OTH", "qty": 0.0,
                               "txval": 0, "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
            by_hsn[key]["txval"] += sign * inv.taxable_amount_paise
            by_hsn[key]["iamt"] += sign * inv.igst_paise
            by_hsn[key]["camt"] += sign * inv.cgst_paise
            by_hsn[key]["samt"] += sign * inv.sgst_paise
            by_hsn[key]["csamt"] += sign * inv.cess_paise

    # ── WHAT THE UNITS ON THOSE LINES ARE WRONG ABOUT ──────────────────────
    #
    # REPORTED, NEVER REFUSED, and never substituted. Three reasons, and each
    # is the same reason recorded elsewhere for the same shape of decision:
    #
    #   * A product or an invoice line may carry a pre-dropdown free-text unit
    #     (the API normalisers say so), and refusing the build would make that
    #     row un-editable for any unrelated change.
    #   * GST-29's split: the client's OWN GSTIN is a hard refusal because the
    #     return is filed under it, while a COUNTERPARTY's is reported —
    #     refusing a whole build for one wrong line is how a CA learns to skip
    #     the validator. A unit is a fact on a line, not the identity the
    #     return is filed under.
    #   * The UQC carries no tax. Table 12's qty and uqc do not move a rupee of
    #     the liability, so the cost of reporting is a sentence and the cost of
    #     guessing is a return that says something untrue about what was
    #     supplied.
    for key in by_hsn:
        code = key[1]
        seen = units_seen.get(key, [])
        # An absent unit is a gap on GOODS only: CGST Rule 46(i) asks for the unit on a supply of goods and the e-invoice schema
        # makes it optional for services, so a SAC line (Chapter 99, `goods_or_services.is_service_code`) with no unit is not one.
        # Since POST-B-208 a line given no unit stores none instead of NOS, so this is the first time a service line can arrive
        # here without one. A unit that was given and is not a code is still reported whatever the line is.
        a_service = goods_or_services.is_service_code(code) is True
        for reference_no, unit in seen:
            problem = uqc.problem_with(unit)
            if problem is None or (a_service and uqc.normalise(unit) is None):
                continue
            uqc_gaps.append({
                "kind": (uqc.GAP_UQC_NOT_RECORDED if uqc.normalise(unit) is None
                         else uqc.GAP_UQC_NOT_A_CODE),
                "reference_no": reference_no,
                "hsn_sc": code,
                "reason": (
                    f"HSN {code}: {problem} Table 12 files the unit exactly as "
                    f"recorded, so correct it on the invoice line or on the "
                    f"product in the catalogue."),
            })

    rows = [_table_12_row(code, tab, rate, data, rate_wise=rate_wise, split=split)
            for (tab, code, _unit, rate), data in by_hsn.items()]
    if lines_the_turnover_decides:
        # ONE question for the return, and only where the answer would change
        # something: without that the sentence would appear for every client who
        # has not recorded a turnover, including the ones whose codes are all
        # six digits and who owe nothing.
        digit_gaps.append({
            "kind": GAP_HSN_TURNOVER_NOT_RECORDED,
            "reference_no": "",
            "hsn_sc": "",
            "reason": (
                f"{lines_the_turnover_decides} {'line has' if lines_the_turnover_decides == 1 else 'lines have'} no HSN code, or one of fewer "
                f"than {digits_at_most} digits, and whether that is enough depends on the client's turnover. {hsn_digits.TURNOVER_NOT_RECORDED}"),
        })
    return rows, uqc_gaps + rate_gaps + digit_gaps + _table_12_desc_notice(rows, split)


def _table_12_tab(inv: InvoiceForGSTR1, split: bool) -> Optional[str]:
    """The tab a document's rows go in from the May 2025 period (POST-A-602), or None before it."""
    if not split:
        return None
    return "b2b" if inv.gst_invoice_category in _TABLE_12_B2B_TAB else "b2c"


def _table_12_line_rate(line, reference_no: str, code: str, rate_wise: bool, rate_gaps: list[dict]):
    """A line's `rt` from the May 2021 period (None before), with a reported gap where the portal does not take it."""
    if not rate_wise:
        return None
    rate = _table_12_rate(line.gst_rate)
    if rate not in TABLE_12_RATES:
        rate_gaps.append({
            "kind": GAP_HSN_RATE_NOT_ACCEPTED,
            "reference_no": reference_no,
            "hsn_sc": code,
            "reason": (f"HSN {code} is supplied at {rate}% on this document, which is not a rate the portal takes in "
                       f"Table 12 ({', '.join(str(r) for r in TABLE_12_RATES)}). The row is filed as recorded; correct "
                       f"the line's GST rate if it is wrong."),
        })
    return rate


def _no_lines_rate_gap(reference_no: str, rate_wise: bool) -> list[dict]:
    """A document with no lines has no rate of its own to state, and a rate-wise row needs one: said, and the row filed
    without it rather than with a rate worked out of its totals."""
    if not rate_wise:
        return []
    return [{
        "kind": GAP_HSN_RATE_NOT_ACCEPTED,
        "reference_no": reference_no,
        "hsn_sc": "",
        "reason": ("This document carries no line detail, so Table 12 cannot state the rate its row needs from the May "
                   "2021 period. Record its lines before filing."),
    }]


def _table_12_desc_notice(rows: list[dict], split: bool) -> list[dict]:
    """Once per return with split rows: `desc` is the line's description, PracticeSync holding no GSTN HSN master."""
    if not (split and rows):
        return []
    return [{"kind": GAP_HSN_DESC_IS_THE_LINES, "reference_no": "", "hsn_sc": "", "reason": HSN_DESC_IS_THE_LINES_REASON}]


def _table_12_rate(gst_rate) -> float | int:
    """A line's GST rate as Table 12's `rt`: a number, whole where it is whole (18, not 18.0), as the tool writes it."""
    r = float(gst_rate or 0)
    return int(r) if r == int(r) else r


def _table_12_row(code: str, tab: Optional[str], rate, data: dict, *, rate_wise: bool, split: bool) -> dict:
    """One Table 12 row in the period's own shape (see TABLE_12_RATE_WISE_FROM). `num` is set by `_table_12_block`, per
    list; `_tab` is this module's and is taken off there."""
    row: dict = {"hsn_sc": code}
    if split:
        row["user_desc"] = data["desc"]
    row["desc"] = data["desc"]
    row["uqc"] = data["uqc"]
    # Two decimals: what the offline tool takes for Table 12's quantity (returnStructure.js, case 'hsn(b2b)'), where a document's line holds three.
    row["qty"] = round(data["qty"], 2)
    if rate_wise:
        if rate is not None:
            row["rt"] = rate
    else:
        # csamt was omitted here while every other table's `val` includes cess, so an HSN row's value understated a
        # cess-bearing supply (SALES-20, migration 374). `val` is the pre-May-2021 row's only.
        row["val"] = _paise_to_rupees(data["txval"] + data["iamt"] + data["camt"] + data["samt"] + data["csamt"])
    row.update({
        "txval": _paise_to_rupees(data["txval"]),
        "iamt": _paise_to_rupees(data["iamt"]),
        "camt": _paise_to_rupees(data["camt"]),
        "samt": _paise_to_rupees(data["samt"]),
        "csamt": _paise_to_rupees(data["csamt"]),
    })
    if tab is not None:
        row["_tab"] = tab
    return row


def table_12_rows(block) -> list[dict]:
    """Every row of a return's `hsn` block, whichever shape its period has: `data`, or `hsn_b2b` then `hsn_b2c`. The one
    reader for anything that sums Table 12 back up (GSTR-9's Table 17, a screen), so none of them assumes one shape."""
    block = block if isinstance(block, dict) else {}
    out: list[dict] = []
    for key in ("data", "hsn_b2b", "hsn_b2c"):
        rows = block.get(key)
        if isinstance(rows, list):
            out.extend(r for r in rows if isinstance(r, dict))
    return out


def _table_12_block(rows: list[dict]) -> dict:
    """The return's `hsn` block: `{"data": [...]}` until the May 2025 period, then `{"hsn_b2b": [...], "hsn_b2c": [...]}`
    with each list numbered from 1 and an empty list left out, as the tool writes them (`file_data.hsn.hsn_b2b`)."""
    if not any("_tab" in r for r in rows):
        return {"data": [{"num": i, **r} for i, r in enumerate(rows, start=1)]}
    block: dict = {}
    for tab in ("b2b", "b2c"):
        mine = [{k: v for k, v in r.items() if k != "_tab"} for r in rows if r.get("_tab") == tab]
        if mine:
            block[f"hsn_{tab}"] = [{"num": i, **r} for i, r in enumerate(mine, start=1)]
    return block


# ── Table 13: Documents Issued Summary ───────────────────────────────────────

# Table 13's twelve document natures, in the order GSTN fixes them. doc_num is
# this list's 1-based POSITION — `docDetails.indexOf(nature) + 1` in the
# Returns Offline Tool V3.2.4 (app/utility/returnStructure.js, case
# 'doc_issue') — not a running count of the rows being filed.
_DOC_NATURES = (
    "Invoices for outward supply",                                    # 1
    "Invoices for inward supply from unregistered person",            # 2
    "Revised Invoice",                                                # 3
    "Debit Note",                                                     # 4
    "Credit Note",                                                    # 5
    "Receipt Voucher",                                                # 6
    "Payment Voucher",                                                # 7
    "Refund Voucher",                                                 # 8
    "Delivery Challan for job work",                                  # 9
    "Delivery Challan for supply on approval",                        # 10
    "Delivery Challan in case of liquid gas",                         # 11
    "Delivery Challan in case other than by way of supply "
    "(excluding at S no. 9 to 11)",                                   # 12
)


#: Which nature each transaction type is declared under. A map rather than an
#: if/elif chain so a type added without a home here is skipped visibly rather
#: than falling into "Invoices for outward supply".
_NATURE_OF = {
    "sales_invoice": "Invoices for outward supply",
    "credit_note": "Credit Note",
    "debit_note": "Debit Note",
}


def table_13_coverage(documents: _table_13_coverage.OtherDocuments, *, several_registrations: bool = False) -> dict:
    """What Table 13 of THIS builder looked at and what it did not (POST-A-415).

    Read off `_DOC_NATURES`, `_NATURE_OF` and the coverage module's own natures,
    so a nature given a home leaves the "not looked for" list with nothing else
    to edit. See `domain/gst/table_13_coverage` for why this is its own field
    and not a gap.
    """
    return _table_13_coverage.coverage(
        _DOC_NATURES, set(_NATURE_OF.values()) | set(_table_13_coverage.NATURES), documents,
        several_registrations=several_registrations)


def _build_doc_summary(
    invoices: Sequence[InvoiceForGSTR1],
    cancelled: Sequence["CancelledDocument"] = (),
    others: Optional[_table_13_coverage.OtherDocuments] = None,
) -> list[dict]:
    """Table 13 — the SERIAL RANGES of documents issued, by nature.

    doc_num used to be enumerate(..., start=1) over the natures that had a
    non-zero count. That is a different number from the one the form asks for
    and it moves with the data: a period with only credit notes filed them as
    doc_num 1, "Invoices for outward supply". Even a full period had Credit
    Note as 2 and Debit Note as 3, where the form fixes them at 5 and 4.

    AND THE ROW ITSELF WAS THREE-QUARTERS WRONG (GST-18). It emitted
    `{"num": count, "cancel": 0, "net_issue": count}`: `num` is the ROW's
    index within the nature and not a count, `from`/`to` — the ranges this
    table exists to declare — were absent entirely, `totnum` appeared nowhere
    in the codebase, and `cancel` was a literal 0 for every client and every
    period. `domain/gst/document_series` is the rule; the ranges are contiguous
    runs inside each series head, so `totnum == to - from + 1` is an invariant
    rather than a hope.

    `cancelled` is an INPUT. A cancelled document is exactly what this table
    declares — its number was consumed under Rule 46(b) and no supply was made
    under it — and it cannot be derived from the posted-and-issued documents
    the builder is given, which is why the old code hard-coded the zero.
    """
    by_nature: dict[str, list[document_series.IssuedDocument]] = {}
    for inv in invoices:
        nature = _NATURE_OF.get(inv.transaction_type)
        if nature is None:
            continue
        by_nature.setdefault(nature, []).append(
            document_series.IssuedDocument(number=inv.reference_no))
    for c in cancelled:
        nature = _NATURE_OF.get(c.transaction_type)
        if nature is None:
            continue
        by_nature.setdefault(nature, []).append(
            document_series.IssuedDocument(number=c.reference_no, is_cancelled=True))
    for nature, docs in (others.by_nature() if others else {}).items():
        by_nature.setdefault(nature, []).extend(docs)

    result = []
    for nature, docs in by_nature.items():
        rows = document_series.ranges_for(docs)
        if not rows:
            continue
        result.append({
            "doc_num": _DOC_NATURES.index(nature) + 1,
            "doc_typ": nature,
            "docs": rows,
        })
    # Ascending by nature, the order the form lists them in.
    return sorted(result, key=lambda d: d["doc_num"])
