"""The four notes, and what differs between them (POST-A-585).

A credit note on an invoice and a debit note on a bill LOWER what is owed; the other two RAISE it. Everything the note's money and its settlement need beyond that is a name:
the tables, the columns and the words. Kept in one place so a rule about notes is written once and asked four times. The statements themselves name their tables in full, one
each, so a reader of the source (and the test that reads every query for its firm) sees them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all


@dataclass(frozen=True)
class NoteKind:
    kind: str                  # its one name: the ledger entry's source (`journal_source`), the draft check's kind and the audit log's record
    note: str                  # "credit note" or "debit note"
    is_bill: bool
    lowers: bool
    number: str
    dated: str
    table: str
    document_table: str
    document_fk: str
    document_no: str
    document_dated: str
    #: What this kind moves on the document, in rupees and in its currency, and what the other kind does.
    moves_paise: str
    moves_txn: str
    other_paise: str
    other_txn: str
    #: The verb the refusal of a draft or cancelled document has always used.
    cannot: str

    @property
    def document(self) -> str:
        return "bill" if self.is_bill else "invoice"


CREDIT_NOTE = NoteKind("credit_note", "credit note", False, True, "credit_note_no", "credit_note_date", "credit_notes", "client_sales_invoices", "sales_invoice_id",
                       "invoice_no", "invoice_date", "credited_paise", "credited_txn", "debit_note_paise", "debit_note_txn", "credit")
SALES_DEBIT_NOTE = NoteKind("sales_debit_note", "debit note", False, False, "debit_note_no", "debit_note_date", "sales_debit_notes", "client_sales_invoices",
                            "sales_invoice_id", "invoice_no", "invoice_date", "debit_note_paise", "debit_note_txn", "credited_paise", "credited_txn", "debit-note")
DEBIT_NOTE = NoteKind("debit_note", "debit note", True, True, "debit_note_no", "debit_note_date", "debit_notes", "purchase_bills", "purchase_bill_id", "bill_no",
                      "bill_date", "debited_paise", "debited_txn", "credit_note_paise", "credit_note_txn", "debit-note")
PURCHASE_CREDIT_NOTE = NoteKind("purchase_credit_note", "credit note", True, False, "credit_note_no", "credit_note_date", "purchase_credit_notes", "purchase_bills",
                                "purchase_bill_id", "bill_no", "bill_date", "credit_note_paise", "credit_note_txn", "debited_paise", "debited_txn", "credit-note")

KINDS = {k.kind: k for k in (CREDIT_NOTE, SALES_DEBIT_NOTE, DEBIT_NOTE, PURCHASE_CREDIT_NOTE)}

def document_of(db: Any, kind: NoteKind, document_id: str, *, firm_id: str, client_id: str) -> Optional[dict]:
    """The invoice or bill a note names, of this client and nobody else's, or None. Everything a note's currency, its rate, the worth of its document and what is left open
    on it are worked out from; `txn_outstanding` and `outstanding_paise` are the database's own sums of the rest."""
    if kind.is_bill:
        found = (db.table("purchase_bills")
                 .select("id, bill_no, bill_date, vendor_id, status, is_opening, is_reverse_charge, total_paise, round_off_paise, net_payable_paise, paid_paise, debited_paise, "
                         "credit_note_paise, outstanding_paise, txn_currency, exchange_rate, rate_source, rate_type, rate_date, tds_exchange_rate, txn_total, txn_net_payable, "
                         "paid_txn, debited_txn, credit_note_txn, txn_outstanding")
                 .eq("id", document_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data)
    else:
        found = (db.table("client_sales_invoices")
                 .select("id, invoice_no, invoice_date, customer_id, status, is_opening, is_reverse_charge, total_paise, round_off_paise, tcs_paise, paid_paise, credited_paise, "
                         "debit_note_paise, outstanding_paise, txn_currency, exchange_rate, rate_source, rate_type, rate_date, txn_total, paid_txn, credited_txn, debit_note_txn, "
                         "txn_outstanding")
                 .eq("id", document_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data)
    return found[0] if found else None


def lines_query(db: Any, kind: NoteKind, note_id: str) -> Any:
    """A fresh query of a note's own lines, for a reader that pages. Keyed on a note the caller has read for its firm."""
    if kind is CREDIT_NOTE:
        return db.table("credit_note_lines").select("*").eq("credit_note_id", note_id)
    if kind is SALES_DEBIT_NOTE:
        return db.table("sales_debit_note_lines").select("*").eq("debit_note_id", note_id)
    if kind is DEBIT_NOTE:
        return db.table("debit_note_lines").select("*").eq("debit_note_id", note_id)
    return db.table("purchase_credit_note_lines").select("*").eq("credit_note_id", note_id)


def lines_of(db: Any, kind: NoteKind, note_id: str) -> list[dict]:
    """A note's lines in the order they were typed. They are read in `id` pages, so the order is put back here."""
    return sorted(fetch_all(lambda: lines_query(db, kind, note_id), label=f"{kind.kind}.lines"), key=lambda line: int(line.get("sort_order") or 0))


def as_issued(db: Any, kind: NoteKind, note_id: str, *, firm_id: str, client_id: str) -> dict:
    """The note's own row as its issue left it. The issue writes it inside the database, so it is read and not made up from what was sent."""
    if kind is CREDIT_NOTE:
        rows = db.table("credit_notes").select("*").eq("id", note_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data
    elif kind is SALES_DEBIT_NOTE:
        rows = db.table("sales_debit_notes").select("*").eq("id", note_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data
    elif kind is DEBIT_NOTE:
        rows = db.table("debit_notes").select("*").eq("id", note_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data
    else:
        rows = db.table("purchase_credit_notes").select("*").eq("id", note_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data
    return dict(rows[0]) if rows else {}


def issued_against(db: Any, kind: NoteKind, document_id: str, *, firm_id: str, client_id: str) -> list[dict]:
    """The notes of this kind already issued against a document: their numbers and totals."""
    if kind is CREDIT_NOTE:
        rows = fetch_all(lambda: db.table("credit_notes").select("id, credit_note_no, total_paise, txn_total, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                         .eq("sales_invoice_id", document_id).in_("status", ["issued", "applied"]), label="credit_notes.issued_against")
    elif kind is SALES_DEBIT_NOTE:
        rows = fetch_all(lambda: db.table("sales_debit_notes").select("id, debit_note_no, total_paise, txn_total, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                         .eq("sales_invoice_id", document_id).in_("status", ["issued", "applied"]), label="sales_debit_notes.issued_against")
    elif kind is DEBIT_NOTE:
        rows = fetch_all(lambda: db.table("debit_notes").select("id, debit_note_no, total_paise, txn_total, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                         .eq("purchase_bill_id", document_id).in_("status", ["issued", "applied"]), label="debit_notes.issued_against")
    else:
        rows = fetch_all(lambda: db.table("purchase_credit_notes").select("id, credit_note_no, total_paise, txn_total, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                         .eq("purchase_bill_id", document_id).in_("status", ["issued", "applied"]), label="purchase_credit_notes.issued_against")
    return [r for r in rows if not r.get("deleted_at")]


def refuse_if_an_issued_note_names_it(db: Any, document_id: str, *, is_bill: bool, firm_id: str, client_id: str) -> None:
    """A document an issued note corrects is not cancelled: the note would be left correcting nothing, its value and tax in the books and in the return. Asked of the notes
    themselves and not of the document's own figures: a note against a paid document moves neither, and is there all the same (POST-A-585)."""
    lowering, raising = (DEBIT_NOTE, PURCHASE_CREDIT_NOTE) if is_bill else (CREDIT_NOTE, SALES_DEBIT_NOTE)
    numbers = [str(row.get(kind.number) or f"a {kind.note}") for kind in (lowering, raising) for row in issued_against(db, kind, document_id, firm_id=firm_id, client_id=client_id)]
    if numbers:
        raise HTTPException(status_code=409, detail=(
            f"This {lowering.document} is corrected by {', '.join(numbers)}, which {'is' if len(numbers) == 1 else 'are'} issued, so it cannot be cancelled. "
            f"To take back what is left of it, issue a {lowering.note} for that."))


def issued_abroad(db: Any, *, firm_id: str, client_id: str) -> list[tuple[NoteKind, dict]]:
    """Every issued note in a foreign currency, with the rate of its document and how the books took it."""
    found = [
        (CREDIT_NOTE, fetch_all(lambda: db.table("credit_notes").select(
            "id, credit_note_no, credit_note_date, txn_currency, exchange_rate, rate_basis, books_rate, books_rate_source")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").neq("txn_currency", "INR"), label="credit_notes.abroad")),
        (SALES_DEBIT_NOTE, fetch_all(lambda: db.table("sales_debit_notes").select(
            "id, debit_note_no, debit_note_date, txn_currency, exchange_rate, rate_basis, books_rate, books_rate_source")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").neq("txn_currency", "INR"), label="sales_debit_notes.abroad")),
        (DEBIT_NOTE, fetch_all(lambda: db.table("debit_notes").select(
            "id, debit_note_no, debit_note_date, txn_currency, exchange_rate, rate_basis, books_rate, books_rate_source")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").neq("txn_currency", "INR"), label="debit_notes.abroad")),
        (PURCHASE_CREDIT_NOTE, fetch_all(lambda: db.table("purchase_credit_notes").select(
            "id, credit_note_no, credit_note_date, txn_currency, exchange_rate, rate_basis, books_rate, books_rate_source")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").neq("txn_currency", "INR"), label="purchase_credit_notes.abroad")),
    ]
    return [(kind, row) for kind, rows in found for row in rows]
