"""Issuing a credit or a debit note: against the invoice or the bill it names, with its entry, in one step (POST-A-585).

WHAT EACH OF THE FOUR ISSUE ROUTES USED TO DO FOR ITSELF, in some sixty lines each: read the document, refuse what cannot take a note, move its credited or debited amount,
keep the row that says so, post the entry, put it all back if that failed, and mark the note issued. Four statements, and the last could fail with the first three done: the
note was then a draft whose invoice had already moved, and issuing it again counted the same money twice. What to move is worked out here, and all of it is written by one
database function (`issue_note_atomic`, migration 1006): the document moves, the entry is posted and the note is marked issued, or none of it happens.

A NOTE THAT LOWERS IS HELD TO WHAT THE DOCUMENT IS WORTH, NOT TO WHAT IT STILL OWES. CGST Act s.34(1) lets a credit note take back value or tax that was charged, and
does not ask whether it was paid. So the ceiling is what was charged, less the notes already issued against it; what is still owed only decides how much of the note is taken off
the document, and the rest stays on the note as the party's credit (`services/foreign_advance_service` puts it against another document). Until this change goods returned
after an invoice had been paid could not be given a credit note at all.

THE FUNCTION IS TOLD WHAT EACH FIGURE WAS WORKED OUT FROM (`expect`), and refuses under its lock if any has moved: it is then worked out again from what is there. It counts
the notes already on the document under that lock too, so two issued at one moment cannot together take back more than was charged.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

from fastapi import HTTPException

from core.exceptions import unexpected_failure
from domain.accounting import opening_documents as _opening
from domain.accounting.journal_figures import NoteNoLongerADraft, NoteWasOvertaken
from domain.accounting.what_a_note_moves import Moves, is_foreign, of_a_note, total_minor
from domain.currency import currency_service
from domain.money_sentence import rupee_text
from domain.money_text import minor_units_text
from services import note_kinds
from services.note_kinds import NoteKind
from services.note_money import assert_it_can_be_issued
from services.note_target_guard import assert_a_note_can_reach

ATTEMPTS = 6


def _int(value: Any) -> int:
    return int(value or 0)


@dataclass
class Settled:
    """What the issue did to the document."""
    kind: NoteKind
    moves: Moves
    document: Optional[dict]
    #: What the note's own row keeps from here on.
    columns: dict


def worth_and_taken_back(db: Any, kind: NoteKind, document: Mapping[str, Any], *, firm_id: str, client_id: str) -> tuple[int, int]:
    """What a document charged and what notes already issued have taken back of it, in its own currency: before its round-off, with what notes have added. Income tax
    collected from the buyer is left out: it is no part of the price (`domain/tcs`), so there is nothing of it for a note to give back. `issue_note_atomic` counts the same."""
    if is_foreign(document):
        worth, total = _int(document.get("txn_total")) + _int(document.get(kind.other_txn)), "txn_total"
    else:
        worth, total = _int(document.get("total_paise")) - _int(document.get("round_off_paise")) - _int(document.get("tcs_paise")) + _int(document.get(kind.other_paise)), "total_paise"
    return worth, sum(_int(n.get(total)) for n in note_kinds.issued_against(db, kind, str(document["id"]), firm_id=firm_id, client_id=client_id))


def _assert_it_is_worth_that_much(db: Any, kind: NoteKind, note: Mapping[str, Any], document: Mapping[str, Any], minor_unit: int, *, firm_id: str, client_id: str) -> None:
    """A note takes back no more than was charged: the document's value before its round-off, and what notes have added, less the notes that already took some back."""
    foreign, total = is_foreign(note), total_minor(note)
    worth, before = worth_and_taken_back(db, kind, document, firm_id=firm_id, client_id=client_id)
    if total <= worth - before:
        return
    ccy = str(document.get("txn_currency") or "INR").upper()

    def said(amount: int) -> str:
        return f"{minor_units_text(max(amount, 0), minor_unit)} {ccy}" if foreign else rupee_text(max(amount, 0))
    already = f", less {said(before)} of {kind.note}s already issued against it," if before else ""
    raise HTTPException(status_code=422, detail=(
        f"This {kind.note} is for {said(total)}, and {kind.document} {document.get(kind.document_no) or ''} charged {said(worth)}{already} so it exceeds what is left to take back "
        f"({said(worth - before)}). A {kind.note} corrects a supply and cannot take back more than was charged for it (CGST Act s.34). Nothing was issued."))


def _unread(kind: NoteKind) -> HTTPException:
    return HTTPException(status_code=422, detail=f"Linked {kind.document} is not part of this client's books.")


def _minor_unit(db: Any, document: Mapping[str, Any]) -> int:
    ccy = str(document.get("txn_currency") or "INR").upper()
    held = None if ccy == "INR" else (currency_service.get_currency(db, ccy) or {}).get("minor_unit")
    return 2 if held is None else int(held)


def _columns(note: Mapping[str, Any], moves: Moves) -> dict:
    out = {"applied_paise": moves.applied_paise}
    return out | ({"applied_txn": moves.applied_minor, "party_paise": moves.party_paise} if is_foreign(note) else {})


def work_out(db: Any, kind: NoteKind, note: Mapping[str, Any], *, firm_id: str, client_id: str) -> Settled:
    """What issuing the note would move, from what is on record now. Nothing is written: `issue` hands it to the database, which asks whether it still holds."""
    document_id = note.get(kind.document_fk)
    if not document_id or _int(note.get("total_paise")) <= 0:
        moves = of_a_note(note, None, lowers=kind.lowers, is_bill=kind.is_bill)
        return Settled(kind, moves, None, _columns(note, moves))
    document = note_kinds.document_of(db, kind, str(document_id), firm_id=firm_id, client_id=client_id)
    if document is None:
        raise _unread(kind)
    assert_a_note_can_reach(document, is_bill=kind.is_bill, cannot=kind.cannot)
    if _opening.carried_over(document):
        raise HTTPException(status_code=422, detail=_opening.note_refusal(_opening.PAYABLE if kind.is_bill else _opening.RECEIVABLE))
    assert_it_can_be_issued(kind, note, document)
    unit = _minor_unit(db, document)
    if kind.lowers:
        _assert_it_is_worth_that_much(db, kind, note, document, unit, firm_id=firm_id, client_id=client_id)
    moves = of_a_note(note, document, lowers=kind.lowers, is_bill=kind.is_bill, minor_unit=unit)
    return Settled(kind, moves, document, _columns(note, moves))


def _payload(kind: NoteKind, note: Mapping[str, Any], settled: Settled) -> dict:
    """What `issue_note_atomic` is told: the four amounts, and every figure they were worked out from."""
    foreign, document, moves = is_foreign(note), settled.document or {}, settled.moves
    less, more = (kind.moves_paise, kind.moves_txn), (kind.other_paise, kind.other_txn)
    if not kind.lowers:
        less, more = more, less
    return {"kind": kind.kind, "note_id": note["id"], "document_id": note.get(kind.document_fk) or None, "total": total_minor(note), "total_paise": _int(note.get("total_paise")),
            "applied_paise": moves.applied_paise, "applied_txn": moves.applied_minor if foreign else 0, "party_paise": moves.party_paise if foreign else None,
            "exchange_paise": moves.exchange_paise,
            "expect": {"paid_paise": _int(document.get("paid_paise")), "paid_txn": _int(document.get("paid_txn")), "less_paise": _int(document.get(less[0])),
                       "less_txn": _int(document.get(less[1])), "more_paise": _int(document.get(more[0])), "more_txn": _int(document.get(more[1])), "status": document.get("status")}}


def issue(db: Any, kind: NoteKind, note: Mapping[str, Any], post: Callable[[Moves, dict], Optional[str]], *, firm_id: str, client_id: str,
          logger: logging.Logger) -> tuple[str, Settled]:
    """Issue it, and hand back its entry and what it moved. `post(moves, issues)` posts the entry through the kernel, which hands `issues` to the database with it. Worked
    out again where somebody else moved a figure in between; where the entry is refused nothing has moved, and the note is a draft that can be tried again."""
    for _attempt in range(ATTEMPTS):
        settled = work_out(db, kind, note, firm_id=firm_id, client_id=client_id)
        try:
            entry_id = post(settled.moves, _payload(kind, note, settled))
            if not entry_id:
                raise RuntimeError(f"{_said(kind)} journal posting returned no id")
            return entry_id, settled
        except NoteWasOvertaken:
            continue
        except NoteNoLongerADraft as gone:
            raise HTTPException(status_code=409, detail=f"This {kind.note} is not a draft any more: it was issued or removed a moment ago. Open it again. Nothing was issued twice.") from gone
        except HTTPException as refused:
            # A refusal of the journal's own (a locked year, say) names what to do about it and is passed on as it is: trying the same note again will not help. Only what
            # nobody foresaw is said in general words.
            logger.error("issue_%s: journal posting refused (HTTP %s), nothing moved: %s", kind.kind, refused.status_code, refused.detail)
            raise
        except Exception as cause:                                  # noqa: BLE001 — said in general words, with the cause in the log
            raise unexpected_failure(f"Unable to issue {kind.note}. Please try again.", cause, logger=logger,
                                     where=f"issue_{kind.kind}: journal posting failed, nothing moved") from cause
    raise HTTPException(status_code=409, detail=f"The {kind.document} this {kind.note} corrects, or the note itself, is being changed by somebody else. Open it again and issue it.")


def _said(kind: NoteKind) -> str:
    return "sales debit note" if kind is note_kinds.SALES_DEBIT_NOTE else "purchase credit note" if kind is note_kinds.PURCHASE_CREDIT_NOTE else kind.note
