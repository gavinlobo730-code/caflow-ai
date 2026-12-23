"""The CA's own words about a bank line, and whether the voucher takes them (POST-B-229, migration 875).

A statement's text is the bank's: "NEFT-N123456789-SHARMA & CO". A CA knows it was the March rent. The memo keeps that beside the bank's
text, which is never overwritten, and a tick says whether the voucher the line posts carries the memo as its narration.

The tick is read WHEN THE LINE IS POSTED. A posted entry is not rewritten (its narration is part of the edit log's subject), so a memo
changed afterwards is a note on the line, and the screen says so. Undoing the line and posting it again reads the memo as it then stands.
"""
from __future__ import annotations

from typing import Mapping, Optional

MEMO_MAX = 500


def clean(memo: Optional[str]) -> Optional[str]:
    """The memo as it is stored: trimmed, inner line breaks and runs of space folded (a narration is one line), blank as none."""
    return " ".join(str(memo or "").split()) or None


def problem(memo: Optional[str]) -> Optional[str]:
    if memo is not None and len(memo) > MEMO_MAX:
        return f"A memo is at most {MEMO_MAX} characters; this one is {len(memo)}."
    return None


def narrates(txn: Mapping) -> Optional[str]:
    """The memo where the CA ticked it for the voucher, or None."""
    return clean(txn.get("memo")) if txn.get("memo_is_narration") else None


def voucher_narration(txn: Mapping) -> str:
    """What the voucher this line posts says: the CA's memo where they chose it, the bank's own text otherwise."""
    return narrates(txn) or f"Bank: {txn.get('description', '')}".strip()
