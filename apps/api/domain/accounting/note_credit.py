"""What is left of the issued credit notes and debit notes no document has taken: a party's credit (POST-A-585).

A credit note is issued for what came back or was charged too much, whether or not the invoice was paid (CGST Act s.34), so it can be worth more than its invoice
still owes. What is left stands in the party's account at the rupees the note was carried at, until it is put against another document
(`services/foreign_advance_service.py`).

WHO READS THIS: the ageing reports, which count it with the advances because it is money of the party's against no document; the exchange reports and the year-end
revaluation, which count the notes in a foreign currency. AS 11 paragraph 7.11 calls a sum to be paid in a determinable amount of money a monetary item, and what is owed to a
customer for goods they sent back is one, so it is taken at the closing rate and taken OFF the receivables, which is the account it stands in.

`left_paise` is a generated column (migration 1006), so the query asks for the notes that have some left and reads no other.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Optional

from core.db_paging import fetch_all, fetch_all_in
from domain.accounting.what_a_note_moves import left_of


def _notes(held: Optional[Mapping[str, tuple[int, int]]], read: Callable[[], Any], *, label: str) -> list[dict]:
    if held is None:
        return fetch_all(lambda: read().gt("left_paise", 0), label=label)
    return fetch_all_in(read, "id", list(held), label=label)


def _then(held: Mapping[str, tuple[int, int]], note_id: Any, currency: str) -> tuple[int, int]:
    paise, minor = held[str(note_id)]
    return (paise if currency == "INR" else minor), paise


def credit_left_on_notes(db: Any, firm_id: str, client_id: str, *, is_bill: bool, as_of: Optional[str] = None, abroad_only: bool = False,
                         held: Optional[Mapping[str, tuple[int, int]]] = None) -> list[dict]:
    """One row for each issued note with something left: a customer's credit notes, or with `is_bill` the debit notes on suppliers. `left_minor` is in the note's own
    currency, `left_paise` what it is carried at. `as_of` leaves out the notes dated after it. `held` is what each note
    had left on an earlier day (`services/open_on_a_day`), id -> (paise, own currency): the notes read are then those, and what they hold now is not asked."""
    if is_bill:
        rows = _notes(held, lambda: db.table("debit_notes")
                         .select("id, debit_note_no, debit_note_date, vendor_id, status, deleted_at, total_paise, applied_paise, party_paise, left_paise, txn_currency, "
                                 "exchange_rate, rate_basis, books_rate, txn_total, applied_txn")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").is_("deleted_at", "null"), label="note_credit.debit_notes")
    else:
        rows = _notes(held, lambda: db.table("credit_notes")
                         .select("id, credit_note_no, credit_note_date, customer_id, status, deleted_at, total_paise, applied_paise, party_paise, left_paise, txn_currency, "
                                 "exchange_rate, rate_basis, books_rate, txn_total, applied_txn")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").is_("deleted_at", "null"), label="note_credit.credit_notes")
    number, dated, party = ("debit_note_no", "debit_note_date", "vendor_id") if is_bill else ("credit_note_no", "credit_note_date", "customer_id")
    out = []
    for r in rows:
        currency = str(r.get("txn_currency") or "INR").upper()
        day = str(r.get(dated) or "")[:10]
        left_minor, left_paise = left_of(r) if held is None else _then(held, r["id"], currency)
        if left_paise <= 0 or (abroad_only and currency == "INR") or (as_of and day > str(as_of)[:10]):
            continue
        out.append({"id": r["id"], "kind": "debit_note" if is_bill else "credit_note", "number": r.get(number), "date": day, "party_id": r.get(party), "currency": currency,
                    "exchange_rate": str(r.get("books_rate") or r.get("exchange_rate") or 1), "left_minor": left_minor, "left_paise": left_paise})
    return sorted(out, key=lambda n: (n["date"], str(n["number"] or "")))
