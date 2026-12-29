"""What a CA may decide about a difference between the books and GSTR-2B, and whether a decision still speaks to the row in front of them (POST-B-096).

CGST Act section 16(2)(aa) turns a month's credit on what the supplier has furnished, so each difference is somebody's to settle: the supplier's, the client's
books', or the CA's to accept. This module names the answers and reads them back. **It is evidence only**: nothing that works out a credit, a withholding under
rule 36(4) or a return asks it, so accepting a difference changes no figure.

A decision is made on figures. Where the row reads differently today (the supplier amended, the bill was corrected, another file was uploaded), the earlier decision is
still shown and is no longer the row's answer: `speaks_to` is False, and the row is open again.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

from domain.gst.itc_matching import Match


@dataclass(frozen=True)
class Decision:
    key: str
    label: str
    #: Whether it closes the row. Only a sign-off does, and it asks for permission to approve GST returns.
    signs_off: bool
    #: Whether a reason has to be written. A bare "accepted" tells a later reader nothing.
    needs_note: bool


ACCEPTED = Decision("accepted", "Accepted as it stands", True, True)
WITH_SUPPLIER = Decision("with_supplier", "With the supplier, to file or amend", False, False)
CORRECT_THE_BOOKS = Decision("correct_the_books", "Books to be corrected", False, False)
NOTE = Decision("note", "Note only", False, True)
DECISIONS = (ACCEPTED, WITH_SUPPLIER, CORRECT_THE_BOOKS, NOTE)
BY_KEY = {d.key: d for d in DECISIONS}

EVIDENCE_ONLY = ("A decision is a record of what was looked at, by whom and why. It does not change the credit held back or claimed, the bills or any return.")
NEEDS_A_REASON = "Write the reason. A later reader has only this note to go by."
MAX_NOTE = 1000

#: The kinds of row that are a difference. A matched row is not one, even where GSTR-2B marks its credit unavailable: the two sides agree.
DIFFERENCES = ("amount_mismatch", "missing_in_2b", "missing_in_books")


def key_of(m: Match) -> str:
    """The row's address. A document by its own particulars (an upload replaces the stored rows and their ids), else the bill."""
    if m.document is not None:
        d = m.document
        return "|".join(("document", d.section, d.document_type, d.supplier_gstin, d.document_number))
    return f"bill|{m.bill_id}"


def key_of_review(r: Mapping) -> str:
    if r.get("document_number") is not None:
        return "|".join(("document", str(r.get("section") or ""), str(r.get("document_type") or ""), str(r.get("supplier_gstin") or ""), str(r["document_number"])))
    return f"bill|{r.get('purchase_bill_id')}"


def figures_of(m: Match) -> dict[str, Optional[int]]:
    """The four figures a decision is made on. None is a side that does not exist."""
    b, d = m.bill, m.document
    return {
        "book_taxable_paise": b.taxable_paise if b else None, "book_tax_paise": b.tax_paise if b else None,
        "portal_taxable_paise": d.taxable_paise if d else None, "portal_tax_paise": d.tax_paise if d else None,
    }


def about(m: Match, reviews: Iterable[Mapping]) -> list[Mapping]:
    """The decisions about this row, latest first: those on its own address, and those made on the same bill before the supplier's document arrived."""
    key, bill = key_of(m), str(m.bill_id) if m.bill_id else None
    mine = [r for r in reviews if key_of_review(r) == key or (bill is not None and str(r.get("purchase_bill_id")) == bill)]
    return sorted(mine, key=lambda r: str(r.get("decided_at") or ""), reverse=True)


def speaks_to(review: Mapping, m: Match) -> bool:
    """Whether the row is still the one the decision was made on: the same kind of difference, in the same figures."""
    return review.get("match_status") == m.status and all(review.get(k) == v for k, v in figures_of(m).items())


def standing(m: Match, reviews: Iterable[Mapping]) -> Optional[Mapping]:
    """The decision that is the row's answer today: the latest one that is not a bare note and still speaks to it. A note adds to a decision and does not undo one."""
    for r in about(m, reviews):
        if r.get("decision") != NOTE.key:
            return r if speaks_to(r, m) else None
    return None


def signed_off(m: Match, reviews: Iterable[Mapping]) -> bool:
    found = standing(m, reviews)
    return found is not None and BY_KEY[str(found["decision"])].signs_off


def no_longer_a_difference(matches: Iterable[Match], reviews: Iterable[Mapping]) -> list[Mapping]:
    """The decisions about rows that are not on the list any more: the two sides agree now, or the bill or the document has gone."""
    reviews = list(reviews)
    shown = {id(r) for m in matches if m.status in DIFFERENCES for r in about(m, reviews)}
    return sorted((r for r in reviews if id(r) not in shown), key=lambda r: str(r.get("decided_at") or ""), reverse=True)
