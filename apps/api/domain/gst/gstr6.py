"""FORM GSTR-6 laid out from a distributor's month (POST-B-102): Rule 65, and CGST Act section 39(4) (the thirteenth of the next month).

THE FORM is read from the CGST Rules, Part B (India Code's copy as on 9 October 2019, the extract stored under docs/compliance/sources/gst-notifications), with what Notification
05/2026-Central Tax changed on 26 October 2026: Table 7 (mismatches) and Table 11 (refund from the cash ledger) are gone, and Table 8 answers Table 6 alone.

    3    the invoices the credit came on, rate by rate
    4    the total, eligible and ineligible
    5    what each recipient got: 5A eligible, 5B ineligible
    6    corrections: 6A an earlier month's Table 3 was wrong, 6B debit and credit notes received, 6C notes amended
    8    how the credit of Table 6 was given or taken back, 8A and 8B
    9    credit that went to a wrong recipient, taken back and given to the right one, 9A and 9B
    10   late fee, which the portal works out

A BILL CANCELLED HERE AFTER ITS CREDIT WENT OUT is Table 6A: it was in an earlier month's Table 3 and should not have been. Table 6C is empty: a supplier's note is not amended in these
books, it is cancelled and entered again.

NO FILE IS WRITTEN. GSTN has an offline tool for this return (GSTR-6 FAQ 7), and its layout has not been read, so the figures are keyed on the portal from these tables.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from domain.gst import isd

NO_FILE = "Key these into the GSTR-6 on the GST portal. No upload file is made here, because the layout of the portal's own offline tool has not been read."
LATE_FEE = "The portal works out the late fee, if any, when the return is filed. It is not held here."
#: GSTN's GSTR-6 FAQ 18, quoted where a month gives back more central and State tax than it brings in.
NEGATIVE_HEAD = ("More central and State tax goes back this month than comes in. GSTN's GSTR-6 FAQ 18 says such a head \"will become negative\", that the excess \"is added to the liability\", "
                 "and that the total credit available must equal the total distributed: distribute the total the portal shows.")

_NOTE_WORDS = {isd.PRICE_INCREASE: "Debit note", isd.PURCHASE_RETURN: "Credit note", isd.TRANSFER_BACK: "Credit note"}


def _received(line: isd.MonthLine) -> dict:
    whole = line.brought.eligible.plus(line.brought.ineligible)
    return {"supplier_gstin": line.supplier_gstin, "supplier": line.supplier, "number": line.number, "dated": line.dated, "value_paise": line.taxable_paise + whole.total,
            "taxable_paise": line.taxable_paise, "rates": line.rates, **whole.columns()}


def _signed(line: isd.MonthLine) -> tuple[isd.Credit, isd.Credit]:
    e, i = line.brought.eligible, line.brought.ineligible
    return (isd.NIL.less(e), isd.NIL.less(i)) if line.key[0] in isd.TAKES_AWAY else (e, i)


def _given(paper: Mapping, side: str, numbers: Mapping[str, Mapping], names: Mapping[str, str]) -> dict:
    credit = isd.Credit.of(paper, f"{side}_")
    back = paper["kind"] == isd.CREDIT_NOTE
    against = numbers.get(str(paper.get("against_id") or "")) or {}
    return {"recipient": paper["recipient"], "name": names.get(paper["recipient"], paper["recipient"]),
            "credit_note_no": paper["document_no"] if back else None, "credit_note_date": str(paper["document_date"])[:10] if back else None,
            "invoice_no": against.get("document_no") if back else paper["document_no"], "invoice_date": str((against if back else paper).get("document_date") or "")[:10] or None,
            **(isd.NIL.less(credit) if back else credit).columns()}


def _part(papers: Sequence[Mapping], table: str, side: str, numbers: Mapping[str, Mapping], names: Mapping[str, str]) -> list[dict]:
    return [_given(p, side, numbers, names) for p in papers if p["form_table"] == table and not isd.Credit.of(p, f"{side}_").nil]


def _summed(rows: Sequence[Mapping]) -> dict[str, int]:
    return isd.credit_total(isd.Credit.of(r) for r in rows).columns()


def gstr6_tables(gstin: str, legal_name: str, lines: Sequence[isd.MonthLine], papers: Sequence[Mapping], numbers: Mapping[str, Mapping], names: Mapping[str, str]) -> dict:
    """The month's FORM GSTR-6 as it stands: what has been distributed in it, and nothing that waits. Credit is available for distribution once the distributor finds it eligible, and goes
    in that month's return (CBIC Circular 260/06/2026-GST, Sr. 3), so a bill nobody has answered for belongs to a later one."""
    mine = sorted((ln for ln in lines if ln.state == isd.DISTRIBUTED), key=lambda ln: (ln.dated, ln.number, ln.key[1]))
    received = [ln for ln in mine if isd.table_of(ln.key[0]) == "5"]
    corrected = [ln for ln in mine if ln.key[0] == isd.CANCELLED_BILL]
    notes = [ln for ln in mine if ln.key[0] in _NOTE_WORDS]
    signed = [_signed(ln) for ln in mine]
    eligible, ineligible = isd.credit_total(e for e, _ in signed), isd.credit_total(i for _, i in signed)
    parts = {f"{table}{letter}": _part(papers, table, side, numbers, names) for table in ("5", "8", "9") for letter, side in (("A", "eligible"), ("B", "ineligible"))}
    given = isd.credit_total(isd.Credit.of(r) for rows in parts.values() for r in rows)
    whole = eligible.plus(ineligible)
    return {
        "gstin": gstin, "legal_name": legal_name,
        "table_3": [_received(ln) for ln in received],
        "table_4": {"total": whole.columns(), "eligible": eligible.columns(), "ineligible": ineligible.columns()},
        "table_5a": parts["5A"], "table_5b": parts["5B"],
        "table_6a": [{**_received(ln), "why": "The bill was cancelled after its credit was distributed."} for ln in corrected],
        "table_6b": [{**_received(ln), "note": _NOTE_WORDS[ln.key[0]]} for ln in notes],
        "table_8a": parts["8A"], "table_8b": parts["8B"], "table_9a": parts["9A"], "table_9b": parts["9B"],
        "distributed": given.columns(), "totals": {k: _summed(v) for k, v in parts.items()},
        #: "Total credit available (IGST+CGST+SGST) for distribution must be equal to total credit distributed": GSTN's GSTR-6 manual, Table 4. Heads may differ, the total may not.
        "agrees": whole.total == given.total, "difference_paise": whole.total - given.total,
        "notes": [NO_FILE, LATE_FEE, *([NEGATIVE_HEAD] if whole.cgst < 0 or whole.sgst < 0 else [])],
    }
