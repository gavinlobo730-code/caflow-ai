"""The IMS worksheet: for each supplier document in a reconciled GSTR-2B, what the CA might do with it in the Invoice Management
System on the GST portal, and why (POST-B-092).

WHAT THE OWNER DECIDED (1-12-2026)
    A prepare-only worksheet per client: a suggestion of accept, reject or keep pending for each document, taken from the 2B
    reconciliation; the CA does the acting on the portal. No start date of IMS, no deadline and no rule about what an action does
    is stated here until it has been read from its primary text. One has been (24-12-2026, POST-A-732): GSTN's advisory of
    23 September 2025 lets a credit note be kept pending for one tax period only (a month, or a quarter for a quarterly
    filer), from the October 2025 tax period, so the reason for a supplier's credit note says so. The advisory names no such
    limit for a debit note.

WHAT IT SUGGESTS, AND WHAT IT NEVER DOES
    The suggestion is read off the reconciliation's own answer for the document (`domain/gst/itc_matching` and the stored
    `gstr2a_records.match_status`), and nothing else:

    * matched, with credit available in 2B       -> accept: the books hold this bill for the same tax;
    * matched, 2B shows the credit not available -> pending: 2B's own reason is quoted and the decision is the CA's;
    * amount differs                             -> pending: the difference is named, to be settled before acting;
    * not in the books                           -> pending: find and record the bill, or reject it if the client did not
                                                    receive the supply;
    * a supplier's credit or debit note          -> pending: record it against the bill it changes, then decide.

    It NEVER suggests reject by itself: the books can say a bill is missing, and only the client can say the supply never
    happened. A rejection is the CA's call, which is why the not-in-the-books reason says when to make it. It writes nothing, sends
    nothing to the portal and changes no credit claimed.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from typing import Iterable, Literal

from domain.money_sentence import rupee_text
from domain.money_text import rupees_paise

Suggestion = Literal["accept", "pending"]

ACCEPT: Suggestion = "accept"
PENDING: Suggestion = "pending"

#: What the worksheet says about itself, once, wherever it is shown or downloaded.
WHAT_THIS_IS = (f"A worksheet for acting in the Invoice Management System on the GST portal. {PRODUCT_NAME} does not act on IMS: "
                "each line is a suggestion read from this month's GSTR-2B reconciliation, and the CA decides and acts on the portal.")

_NOTE_TYPES = {"credit_note", "debit_note", "credit note", "debit note", "c", "d", "cdnr", "cdnra"}


#: A note the file itself calls a debit note; anything else among the notes is, or may be, a credit note.
_DEBIT_NOTE_TYPES = {"debit_note", "debit note", "d"}

#: GSTN's advisory of 23 September 2025, "New Changes in Invoice Management System (IMS)": "Taxpayers can keep specified records
#: pending for a limited time period. For monthly taxpayers, this period is one tax period (months), for quarterly taxpayers
#: also it is one tax period (quarter) only", the specified records beginning "Credit notes, or upward amendment of Credit
#: note"; "effective on the portal from October tax period".
CREDIT_NOTE_PENDING_LIMIT = ("A credit note can be kept pending there for one tax period only, a month or the quarter of a "
                             "quarterly filer (GSTN's advisory of 23 September 2025).")


def _is_note(record: dict) -> bool:
    return (str(record.get("document_type") or "").strip().lower() in _NOTE_TYPES
            or str(record.get("section") or "").strip().lower() in ("cdnr", "cdnra"))


def suggest(record: dict) -> tuple[Suggestion, str]:
    """(suggestion, the reason in words) for one stored 2B document."""
    status = str(record.get("match_status") or "unmatched")
    if _is_note(record):
        reason = "The supplier's credit or debit note: record it against the bill it changes, then decide on the portal."
        if str(record.get("document_type") or "").strip().lower() not in _DEBIT_NOTE_TYPES:
            reason += f" {CREDIT_NOTE_PENDING_LIMIT}"
        return PENDING, reason
    if status == "matched":
        if str(record.get("itc_available") or "").strip().upper() == "N":
            why = str(record.get("itc_unavailable_reason") or "").strip()
            return PENDING, ("GSTR-2B shows this credit as not available" + (f" ({why})" if why else "")
                             + ". The bill is in the books; decide on the portal.")
        return ACCEPT, "The books hold this bill for the same tax."
    if status == "amount_mismatch":
        diff = int(record.get("match_difference_paise") or 0)
        if diff > 0:
            gap = f"The books carry {rupee_text(diff)} more tax than the supplier uploaded"
        elif diff < 0:
            gap = f"The supplier uploaded {rupee_text(-diff)} more tax than the books carry"
        else:
            gap = "The books and the supplier's document differ"
        return PENDING, f"{gap}: settle it with the supplier or correct the bill before acting."
    return PENDING, ("No bill in the books carries this number from this supplier: find and record it, or reject it on the "
                     "portal if the client did not receive this supply.")


def _tax(record: dict) -> int:
    return sum(int(record.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise"))


def worksheet(records: Iterable[dict]) -> dict:
    """Every supplier document of a stored reconciliation with its suggestion, by supplier and then number, and the counts."""
    rows = []
    for r in records:
        action, reason = suggest(r)
        rows.append({
            "record_id": r.get("id"),
            "supplier_gstin": r.get("supplier_gstin") or "",
            "supplier_name": r.get("supplier_trade_name") or r.get("supplier_name") or "",
            "document_number": r.get("invoice_number") or "",
            "document_date": r.get("invoice_date"),
            "document_type": r.get("document_type") or "invoice",
            "section": r.get("section") or "",
            "taxable_paise": int(r.get("taxable_value_paise") or 0),
            "tax_paise": _tax(r),
            "match_status": r.get("match_status") or "unmatched",
            "purchase_bill_id": r.get("purchase_bill_id"),
            "suggestion": action,
            "reason": reason,
        })
    rows.sort(key=lambda x: (str(x["supplier_name"]).lower(), str(x["supplier_gstin"]), str(x["document_number"]), str(x["record_id"])))
    counts = {ACCEPT: sum(1 for x in rows if x["suggestion"] == ACCEPT),
              PENDING: sum(1 for x in rows if x["suggestion"] == PENDING)}
    return {"what_this_is": WHAT_THIS_IS, "rows": rows, "counts": counts, "document_count": len(rows)}


CSV_COLUMNS = ("supplier_name", "supplier_gstin", "document_number", "document_date", "document_type", "taxable_rupees",
               "tax_rupees", "suggestion", "reason")


def csv_rows(sheet: dict) -> list[list[str]]:
    """The worksheet as CSV rows (a header first), rupees written for a person, the suggestion as IMS names it."""
    out = [list(CSV_COLUMNS)]
    for x in sheet["rows"]:
        out.append([x["supplier_name"], x["supplier_gstin"], x["document_number"], str(x["document_date"] or ""),
                    x["document_type"], rupees_paise(x["taxable_paise"]), rupees_paise(x["tax_paise"]),
                    "Accept" if x["suggestion"] == ACCEPT else "Pending", x["reason"]])
    return out
