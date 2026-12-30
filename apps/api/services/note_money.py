"""What a credit or debit note's header holds: its heads in rupees and, on a document billed in a foreign currency, the same in that currency (POST-A-585).

A note is in the currency of the document it corrects, at the rate frozen on that document (`domain/accounting/what_a_note_moves` says why). So nobody chooses a note's
currency: it is read from the invoice or bill, its lines are typed in it, and its header is worked out here for the four create doors and the four edit doors. A note
against no document is in rupees, because there is nothing for a currency or a rate to come from.

REVERSE CHARGE is the bill's too. A supplier who charged no tax is not owed any and gives none back, so a note against a reverse-charge bill is worth its taxable value to them;
the tax on it moves between the client's own credit and its own liability. The note's total used to count that tax as the supplier's.

THE RATE THE BOOKS TAKE IT AT is the one question (`rate_basis`). It may be left open on a draft and is asked for at issue, in words with the two paragraphs of the
standard; where the answer is the note's own day, the rate is the one typed, or the one recorded for that day.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from domain.accounting.what_a_note_moves import DOCUMENT_RATE, OWN_DAY_RATE
from domain.currency import RateNotFound
from domain.currency.document_currency import DocumentCurrency, document_currency_from_row, identity_currency
from domain.currency.policy import BASE_CURRENCY
from domain.day_text import day_text
from domain.gst import note_blocked_credit
from services.note_kinds import NoteKind, document_of, lines_of

#: What a note in rupees that used to be in a foreign currency goes back to.
_IN_RUPEES = {"txn_currency": "INR", "exchange_rate": "1", "txn_taxable": None, "txn_total_gst": None, "txn_total": None, "rate_basis": None, "books_rate": None,
              "books_rate_source": None}

#: Accounting Standard 11, the two paragraphs that bear on it, as notified (G.S.R. 432(E), the 2021 Rules, stored under docs/compliance/sources/accounting-standards).
PARAGRAPH_9 = ("A foreign currency transaction should be recorded, on initial recognition in the reporting currency, by applying to the foreign currency amount, the exchange "
               "rate between the reporting currency and the foreign currency at the date of the transaction.")
PARAGRAPH_14 = ("An exchange difference results when there is a change in the exchange rate between the transaction date and the date of settlement of any monetary items "
                "arising from a foreign currency transaction.")


@dataclass(frozen=True)
class Heads:
    """The sums of a note's lines, in the note's own currency."""
    taxable: int
    cgst: int
    sgst: int
    igst: int
    cess: int

    @classmethod
    def of(cls, lines: Sequence[Mapping[str, Any]]) -> Heads:
        return cls(*(sum(_int(ln.get(c)) for ln in lines) for c in ("taxable_amount_paise", "cgst_paise", "sgst_paise", "igst_paise", "cess_paise")))

    @property
    def gst(self) -> int:
        return self.cgst + self.sgst + self.igst

    def total(self, *, reverse_charge: bool) -> int:
        return self.taxable if reverse_charge else self.taxable + self.gst + self.cess


def _int(value: Any) -> int:
    return int(value or 0)


def _ccy(row: Mapping[str, Any]) -> str:
    return str(row.get("txn_currency") or BASE_CURRENCY).strip().upper()


def _said(ccy: str) -> str:
    return "rupees" if ccy == BASE_CURRENCY else ccy


def _header(kind: NoteKind, currency: DocumentCurrency, lines: Sequence[Mapping[str, Any]], *, reverse_charge: bool, had_blocked_tax: bool) -> dict:
    """The header's money. Each head is converted by itself and the total is their sum, as the invoice's is, so the entry balances with no rounding of its own."""
    heads = Heads.of(lines)
    blocked = note_blocked_credit.header_columns(lines, always=had_blocked_tax) if kind.is_bill else {}         # CGST Act s.17(5) (POST-A-459)
    rupees = heads
    if currency.is_foreign:
        rupees = Heads(*(currency.to_base(v) for v in (heads.taxable, heads.cgst, heads.sgst, heads.igst, heads.cess)))
        blocked = {column: currency.to_base(v) for column, v in blocked.items()}
    out: dict[str, Any] = {"taxable_amount_paise": rupees.taxable, "cgst_paise": rupees.cgst, "sgst_paise": rupees.sgst, "igst_paise": rupees.igst, "cess_paise": rupees.cess,
                           "total_paise": rupees.total(reverse_charge=reverse_charge), "total_gst_paise": rupees.gst, **blocked}
    if out["total_paise"] <= 0:
        raise HTTPException(status_code=422, detail=f"{kind.note.capitalize()} total must be positive.")
    if kind.is_bill:
        out["is_reverse_charge"] = reverse_charge
    if currency.is_foreign:
        out |= {"txn_currency": currency.currency, "exchange_rate": str(currency.rate), "txn_taxable": heads.taxable, "txn_total_gst": heads.gst,
                "txn_total": heads.total(reverse_charge=reverse_charge)}
    return out


def rate_on_record(db: Any, ccy: str, on: str) -> Optional[tuple[str, str]]:
    """The rate the client's books hold for the note's own day, and where it came from."""
    from services.phase2_journal_service import phase2_journal_service
    try:
        quote = phase2_journal_service.exchange_rate_service(db).get_quote(ccy, BASE_CURRENCY, date.fromisoformat(str(on)[:10]), "booking")
    except RateNotFound:
        return None
    return str(quote.rate), quote.source


def _the_books(db: Any, ccy: str, basis: Optional[str], typed: Any, on: str) -> dict:
    """The answer to how the books take a foreign note, and the rate that goes with it."""
    if basis != OWN_DAY_RATE:
        return {"rate_basis": basis, "books_rate": None, "books_rate_source": None}
    held = rate_on_record(db, ccy, on)
    if typed is not None:
        # The screen shows the rate on record in the box and sends what stands there, so a rate that was only left as it stood is still the one on record.
        as_held = held is not None and Decimal(str(held[0])) == Decimal(str(typed))
        return {"rate_basis": basis, "books_rate": str(typed), "books_rate_source": held[1] if held and as_held else "manual-override"}
    if held is None:
        raise HTTPException(status_code=422, detail=(f"No exchange rate for {ccy} is on record for {day_text(on)}. Type the rate of that day, or take the note at its "
                                                     "document's own rate."))
    return {"rate_basis": basis, "books_rate": held[0], "books_rate_source": held[1]}


def _reverse_charge(kind: NoteKind, document: Optional[Mapping[str, Any]], said: Any) -> bool:
    """Whether the supplier charged no tax: the bill's own answer where the note names one, and the note's where it names none."""
    return kind.is_bill and bool(document.get("is_reverse_charge") if document is not None else said)


def _document(db: Any, kind: NoteKind, document_id: Any, firm_id: str, client_id: str) -> tuple[Optional[dict], DocumentCurrency]:
    """The document and its frozen currency. `db` is None in mock mode, where there is nothing to read one from."""
    found = document_of(db, kind, str(document_id), firm_id=firm_id, client_id=client_id) if db is not None and document_id else None
    return found, document_currency_from_row(db, found) if found is not None else identity_currency()


def for_a_new_note(db: Any, kind: NoteKind, firm_id: str, client_id: str, data: Mapping[str, Any], lines: Sequence[Mapping[str, Any]]) -> dict:
    """The money columns of a note being created, from its computed lines."""
    document, currency = _document(db, kind, data.get(kind.document_fk), firm_id, client_id)
    out = _header(kind, currency, lines, reverse_charge=_reverse_charge(kind, document, data.get("is_reverse_charge")), had_blocked_tax=False)
    return out | (_the_books(db, currency.currency, data.get("rate_basis"), data.get("books_rate"), data[kind.dated]) if currency.is_foreign else {})


def rework(db: Any, kind: NoteKind, firm_id: str, stored: Mapping[str, Any], data: dict, lines: Optional[Sequence[Mapping[str, Any]]] = None) -> None:
    """Put into `data`, which is what an edit is about to write, the money columns it changes. `lines` are the computed lines it sent, or None.

    The document decides the currency, so moving a draft to another one, or taking it off one, is an edit of its money even with no line sent. A draft moved to a document
    in another currency needs its lines typed again: the amounts on them were in the old one."""
    basis, typed = data.pop("rate_basis", None), data.pop("books_rate", None)
    now = data[kind.document_fk] if kind.document_fk in data else stored.get(kind.document_fk)
    was, moved = _ccy(stored), str(stored.get(kind.document_fk) or "") != str(now or "")
    asked = was != BASE_CURRENCY and (basis is not None or typed is not None or kind.dated in data)
    if lines is None and not moved and not asked and "is_reverse_charge" not in data:
        return
    document, currency = _document(db, kind, now, firm_id, str(stored.get("client_id") or ""))
    reverse_charge = _reverse_charge(kind, document, data.get("is_reverse_charge", stored.get("is_reverse_charge")))
    if lines is None:
        if was != currency.currency:
            raise HTTPException(status_code=422, detail=(f"The amounts on this {kind.note} are in {_said(was)}, and it is now {_against(kind, document, currency)}. Enter its lines "
                                                         f"again in {_said(currency.currency)}. Nothing was changed."))
        if not currency.is_foreign and reverse_charge == (kind.is_bill and bool(stored.get("is_reverse_charge"))):
            data.update({"is_reverse_charge": reverse_charge} if kind.is_bill else {})
            return
        lines = lines_of(db, kind, str(stored["id"]))
    out = _header(kind, currency, lines, reverse_charge=reverse_charge, had_blocked_tax=kind.is_bill and note_blocked_credit.carries_any(stored))
    if currency.is_foreign:
        out |= _the_books_again(db, kind, currency.currency, stored, basis, typed, data.get(kind.dated))
    elif was != BASE_CURRENCY:
        out = _IN_RUPEES | out
    data.update(out)


def _against(kind: NoteKind, document: Optional[Mapping[str, Any]], currency: DocumentCurrency) -> str:
    return f"against no {kind.document}, so it is in rupees" if document is None else f"against {'a bill' if kind.is_bill else 'an invoice'} in {_said(currency.currency)}"


def _the_books_again(db: Any, kind: NoteKind, ccy: str, stored: Mapping[str, Any], basis: Optional[str], typed: Any, moved_to: Optional[str]) -> dict:
    """The answer an edit leaves: its own, or the one already on the draft. A rate typed for one day is not the rate of another, so a new date asks for it again."""
    keeps = basis or stored.get("rate_basis")
    if typed is None and moved_to is None and keeps == stored.get("rate_basis") and stored.get("books_rate") is not None:
        return {"rate_basis": keeps, "books_rate": str(stored["books_rate"]), "books_rate_source": stored.get("books_rate_source")}
    return _the_books(db, ccy, keeps, typed, str(moved_to or stored.get(kind.dated)))


def assert_it_can_be_issued(kind: NoteKind, note: Mapping[str, Any], document: Mapping[str, Any]) -> None:
    """A note is issued in the currency and at the rate of its document, and once somebody has said how the books take it."""
    ccy, mine = _ccy(document), _ccy(note)
    if ccy == BASE_CURRENCY and mine == BASE_CURRENCY:
        return
    if mine != ccy or Decimal(str(note.get("exchange_rate") or 1)) != Decimal(str(document.get("exchange_rate") or 1)):
        raise HTTPException(status_code=422, detail=(f"{kind.document.capitalize()} {document.get(kind.document_no) or ''} is billed in {_said(ccy)} and this draft {kind.note} is in "
                                                     f"{_said(mine)}. Open the draft, enter its amounts in {_said(ccy)} and save it. Nothing was issued."))
    if note.get("rate_basis") not in (DOCUMENT_RATE, OWN_DAY_RATE):
        raise HTTPException(status_code=422, detail={"code": "say_how_the_books_take_it", "message": (
            f"Say how the books take this {kind.note} in {ccy}: at the {kind.document}'s own rate, or at the rate of the note's own day with the difference an exchange gain or loss. "
            "Accounting Standard 11 leaves it open (paragraphs 9 and 14). Nothing was issued.")})
