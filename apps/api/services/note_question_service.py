"""What a note's editor asks before it is typed: the currency of the document it corrects, and how the books take it (POST-A-585).

A note is in its document's currency at that document's rate, so an editor has to be told both before a line is typed; a document in rupees has nothing to ask.

THE BOOKS' RATE IS NOT CHOSEN FOR ANYBODY. Accounting Standard 11 does not say whether a return is a transaction of its own or the undoing of the first, so the person is
shown the two paragraphs in the standard's own words, what each answer does, and what this client answered last time, which is what the screen starts from. A client that has
never answered is shown neither picked.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from domain.accounting.what_a_note_moves import DOCUMENT_RATE, OWN_DAY_RATE, left_of
from domain.currency.document_currency import document_currency_from_row
from domain.currency.lines_in_rupees import is_foreign
from domain.currency.open_in_currency import open_minor
from domain.day_text import day_text
from services.note_kinds import NoteKind, document_of, issued_abroad
from services.note_money import PARAGRAPH_9, PARAGRAPH_14, rate_on_record
from services.note_settlement_service import worth_and_taken_back
from services.statement_currency import with_its_own_decimals


def _last_answer(db: Any, firm_id: str, client_id: str) -> Optional[dict]:
    """What this client last chose, on whichever kind of note: one practice for the books, not one for each screen."""
    answered = [(str(row.get(kind.dated) or ""), kind, row) for kind, row in issued_abroad(db, firm_id=firm_id, client_id=client_id) if row.get("rate_basis")]
    if not answered:
        return None
    day, kind, row = max(answered, key=lambda a: (a[0], str(a[2].get(a[1].number) or "")))
    return {"rate_basis": row["rate_basis"], "note_no": str(row.get(kind.number) or ""), "note_date": day[:10]}


def _choices(kind: NoteKind, document_no: str, rate: str, currency: str) -> list[dict]:
    what, done = "purchase" if kind.is_bill else "sale", "taken back" if kind.lowers else "added"
    return [
        {"rate_basis": DOCUMENT_RATE, "label": f"At the {kind.document}'s own rate, Rs {rate} to 1 {currency}",
         "effect": f"The {what} {done} is at the rate {document_no} was booked at, so there is no exchange gain or loss."},
        {"rate_basis": OWN_DAY_RATE, "label": "At the rate of the note's own day",
         "effect": f"The {what} {done} is at that day's rate, and its difference from {document_no}'s rate is an exchange gain or loss."},
    ]


def how_the_books_take_a_note(db: Any, kind: NoteKind, document: Mapping[str, Any], *, firm_id: str, client_id: str, on: str) -> Optional[dict]:
    """The question for a note of this kind against `document`, dated `on`; None where the document is in rupees."""
    if not is_foreign(document):
        return None
    currency = document_currency_from_row(db, dict(document))
    number, rate = str(document.get(kind.document_no) or f"the {kind.document}"), f"{currency.rate.normalize():f}"
    held = rate_on_record(db, currency.currency, on)
    worth, taken_back = worth_and_taken_back(db, kind, document, firm_id=firm_id, client_id=client_id) if kind.lowers else (0, 0)
    return {
        "currency": currency.currency, "minor_unit": currency.minor_unit, "exchange_rate": rate, "document_no": number,
        "document_open_minor": max(0, open_minor(document, is_bill=kind.is_bill)),
        # A note that lowers is held to what was charged and not yet taken back (CGST Act s.34(1)); one that raises has no such ceiling.
        "document_left_to_take_back_minor": max(0, worth - taken_back) if kind.lowers else None,
        "note_date": on, "rate_of_the_day": {"rate": held[0], "source": held[1]} if held else None,
        "question": (f"{number} is billed in {currency.currency}, so this {kind.note} is too. Its value for GST is at the {kind.document}'s own rate either way. How the books take it "
                     f"is left open by Accounting Standard 11, so say which."),
        "choices": _choices(kind, number, rate, currency.currency),
        "standard": [{"paragraph": "9", "words": PARAGRAPH_9}, {"paragraph": "14", "words": PARAGRAPH_14}],
        "last_answer": _last_answer(db, firm_id, client_id),
        "no_rate_on_record": None if held else f"No rate for {currency.currency} is on record for {day_text(on)}, so type that day's rate if you choose it.",
    }


def note_question(db: Any, kind: NoteKind, firm_id: str, client_id: str, document_id: str, on: str) -> tuple[bool, Optional[dict]]:
    """(whether the document is this client's, the question)."""
    document = document_of(db, kind, document_id, firm_id=firm_id, client_id=client_id)
    return (False, None) if document is None else (True, how_the_books_take_a_note(db, kind, document, firm_id=firm_id, client_id=client_id, on=on))


def as_its_own_page_shows_it(db: Any, kind: NoteKind, note: dict) -> dict:
    """A note's row with what its page says beside it: the number of the document it corrects, how many decimals its currency has, and what is left of it for the party's
    credit (`left_minor` in its currency; nil unless it is issued and lowers what is owed)."""
    against = note.get(kind.document_fk)
    document = document_of(db, kind, against, firm_id=note["firm_id"], client_id=note["client_id"]) if against else None
    left_minor, left_paise = left_of(note) if kind.lowers else (0, 0)
    return {**with_its_own_decimals(db, note), "document_no": (document or {}).get(kind.document_no), "left_minor": left_minor, "left_paise": left_paise}
