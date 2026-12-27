"""What a cancelled IRN means for its document: the number is spent, and a second IRN for it is refused by the portal (POST-A-932).

THE TEXT is GSTN's e-invoice FAQ, version 1.3 (docs/compliance/sources/e-invoice/). Question 80: "Once an IRN is cancelled, the concerned invoice number
cannot be used again to generate another e-invoice/IRN (even within the permitted cancellation window). If it is used again, then the same will be
rejected when it is uploaded on IRP", because the IRN is made of the supplier's GSTIN, the document number, the type of document and the financial year.
Question 79: the portal takes a cancellation within 24 hours of the document being reported, and not while its e-way bill is active or was verified in
transit.

ONLY A RECORD THAT CARRIED AN IRN COUNTS. A draft cancelled here before anything was obtained from the portal spent no number, so its document is prepared
again as before.

It decides nothing about the books. The CA cancels the document here and raises a new one, and this says so.
"""
from __future__ import annotations

from typing import Iterable, Optional

#: Said where a cancellation is recorded, before the CA types the reason.
BEFORE_YOU_CANCEL = (
    "Cancel the IRN on the e-invoice portal first, then record it here. The portal takes a cancellation only within 24 hours of the document being "
    "reported to it, and not while its e-way bill is active. The number cannot be used for another IRN afterwards, so the supply will need a new "
    "document with a new number (GSTN's e-invoice FAQ, questions 79 and 80).")


def cancelled_irn(records: Iterable[dict]) -> Optional[dict]:
    """The record of ONE document's IRN that was obtained and then cancelled, or None."""
    for r in records:
        if str(r.get("status") or "").lower() == "cancelled" and str(r.get("irn") or "").strip():
            return r
    return None


def number_is_spent(word: str) -> str:
    """Why no second IRN is prepared for this document, and what to do. `word` is what a sentence calls it: invoice, credit note, self-invoice."""
    return (f"This {word}'s IRN was cancelled, and the e-invoice portal never takes the same number for another one (GSTN's e-invoice FAQ, question 80). "
            f"Cancel this {word} in the books and raise a new one with a new number.")
