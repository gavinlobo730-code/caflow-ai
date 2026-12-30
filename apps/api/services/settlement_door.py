"""Undoing a receipt or a payment, and moving a rupee one: the call, its second try, and its refusals in words (POST-A-971).

Migration 1009's two functions ask again, under their locks, what the service asked from a read. Where somebody else moved a figure between the two, the function answers VP001 and
changes nothing, and what is to be asked is planned again from a fresh read: the person is then told what is wrong now, or it goes through.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.exceptions import _sqlstate
from services import period_lock_service
from services.ledger_door import ledger_rpc

RECEIPT, PAYMENT = "receipt", "payment"
UNCHANGED = "Nothing was changed."
#: How often a call is planned again where another request moved a figure between the read and the lock.
ATTEMPTS = 4


def _in_words(failed: Exception, what: str) -> Optional[HTTPException]:
    """A refusal of the database's, as a person is told it. None: it is something else, raised as it is."""
    closed = period_lock_service.closure_sentence_in(failed)
    if closed:
        return HTTPException(status_code=422, detail=closed)
    if _sqlstate(failed) == "55000":
        return HTTPException(status_code=422, detail=f"This {what} has already been reversed")
    if _sqlstate(failed) == "VP001":
        return HTTPException(status_code=409, detail=(
            f"This {what}, or a document it settles, was changed by somebody else just now. Open it again and try once more. {UNCHANGED}"))
    return None


def through_the_door(db: Any, fn: str, build: Callable[[], tuple[str, dict]], *, firm_id: str, what: str) -> dict:
    """Call one of the two. `build` reads and asks afresh, and gives the client the row it read belongs to with what the function is told."""
    attempt = 0
    while True:
        attempt += 1
        client_id, params = build()
        try:
            return ledger_rpc(db, fn, params, firm_id=firm_id, client_id=client_id).execute().data or {}
        except Exception as failed:                                   # noqa: BLE001 - each known refusal is said in words; anything else is raised as it is
            if _sqlstate(failed) == "VP001" and attempt < ATTEMPTS:
                continue
            words = _in_words(failed, what)
            if words:
                raise words from failed
            raise
