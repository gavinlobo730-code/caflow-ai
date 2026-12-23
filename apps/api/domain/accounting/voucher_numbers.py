"""How an entry is cited: by the running number it took when it was posted, with the document's own number beside it (POST-B-178).

The number itself is given in the database (migration 863), which is the only place two postings at one moment can be told apart. What is
here is how it is written: a journal, payment, receipt or contra is "JV/26-27/0047"; one that came from a document with a number a person
knows (a receipt, a supplier payment, a reference somebody typed) says that number after it; and a reference the product made up only so
that a posting is never repeated is left out, because nobody can look it up. An entry with no voucher number (a sale, a purchase, an
opening entry, one posted before the numbers began) is cited by its reference, as it always was.

`apps/web/lib/accounting/entryNumber.ts` says the same on a screen, and `tests/test_an_entry_is_cited_by_its_voucher_number.py` holds the two
to one pattern.
"""
from __future__ import annotations

import re
from typing import Optional

#: A manual journal's and a bank line's own references, which are keys and not numbers.
MADE_UP_REFERENCE = re.compile(r"^(?:MJ-[0-9A-F]{8}|BANK-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$")


def cited_as(voucher_no: Optional[str], reference_no: Optional[str]) -> str:
    """The one line an entry is cited by, or "" for one with neither number."""
    reference = reference_no or ""
    if not reference.strip():
        reference = ""
    if not voucher_no:
        return reference
    if not reference or MADE_UP_REFERENCE.match(reference):
        return voucher_no
    return f"{voucher_no} · {reference}"
