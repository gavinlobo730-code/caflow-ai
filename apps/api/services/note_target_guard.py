"""What a credit or debit note may be issued against (CGST Act s.34; ledger POST-A-579).

A note is issued against a LIVE document: a draft was never issued, so no receivable or payable exists to move, and a cancelled one is finished with. That is asked of all four
notes in the same words, before anything is written.

It used to ask a second thing, whether the document is billed in rupees, because a note carried no foreign amount. It does now (POST-A-585): a note is in the currency of its
document, and `services/note_money.assert_it_can_be_issued` asks that the two agree.
"""
from __future__ import annotations

from fastapi import HTTPException


def assert_a_note_can_reach(document: dict, *, is_bill: bool, cannot: str) -> None:
    """Raise a 422 in words if `document` cannot take a note. `cannot` is the verb the refusal has always used ("credit", "credit-note", "debit-note")."""
    status = document.get("status") or ""
    if status in ("draft", "cancelled"):
        raise HTTPException(status_code=422, detail=f"Cannot {cannot} a {status} {'bill' if is_bill else 'invoice'}.")
