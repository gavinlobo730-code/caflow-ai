"""Putting what is left of a foreign-currency payment or receipt, or of a credit or debit note, against a bill or an invoice (POST-A-957 and POST-A-585,
migrations 955 and 1006).

Money paid to a supplier abroad before its bill, or received from a customer abroad before its invoice, is an advance in that currency. Once the document
is recorded it is settled from the advance: the bill at the rate it was booked at, the advance at what it was carried at, and the gap as a realised exchange
difference dated the day it is applied (`domain/currency/advance_share.py`). No tax is worked here: the advance bore it on the day it was paid, and the
bill bore it only on the rest (`services/vendor_tds.py`), whichever bill the money is put against.

A NOTE CAN BE WORTH MORE THAN ITS OWN DOCUMENT STILL OWED, because CGST Act s.34 does not ask whether the document was paid: goods sent back after the
invoice was settled leave the customer in credit. What is left is held on the note, in its currency and in rupees, and goes against another of the
party's documents here, in the same way and by the same function. A note in rupees is one amount and has no exchange difference; a payment or a
receipt in rupees is applied from its own row by the older routes.

ONE MODULE FOR ALL OF THEM, because the rule is one: `SIDES` holds what differs, which is the names of the tables and which way the difference runs. Everything
is written by `apply_foreign_advance_atomic`, together or not at all, and an application is undone only with its payment or receipt
(`services/reversal_service.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain.accounting.what_a_note_moves import left_of
from domain.currency import currency_service
from domain.currency.advance_share import shares
from domain.currency.open_in_currency import as_expected, what_is_open
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.money_text import minor_units_text
from services import period_lock_service, purchase_payment_service, receipt_service, undone_documents
from services.audit_service import log_event
from services.ledger_door import ledger_rpc
from services.period_validation_service import period_validation_service

ATTEMPTS = 3
MOVED = ("What is left of this {what}, or of one of these {documents}, changed while it was being applied. Nothing was changed. Open it again, so it shows what "
         "is there now, and apply it again.")


@dataclass(frozen=True)
class Side:
    kind: str                # 'payment', 'receipt', 'credit_note' or 'debit_note'
    what: str
    documents: str
    paid_table: str
    paid_no: str
    paid_on: str
    party: str
    allocations: str
    paid_fk: str
    document_fk: str
    document_table: str
    document_no: str
    document_on: str
    lowered: str             # the column a debit note (on a bill) or a credit note (on an invoice) has taken off it
    control: tuple[str, str]
    source_type: str

    @property
    def on_a_bill(self) -> bool:
        return self.document_table == "purchase_bills"

    @property
    def is_a_note(self) -> bool:
        return self.kind in ("credit_note", "debit_note")

    @property
    def called(self) -> str:
        """What a sentence calls what is left of it."""
        return self.what if self.is_a_note else "advance"


SIDES = {
    "payment": Side("payment", "payment", "bills", "purchase_payments", "payment_no", "payment_date", "vendor_id", "purchase_payment_allocations", "purchase_payment_id",
                    "purchase_bill_id", "purchase_bills", "bill_no", "bill_date", "debited_paise", ("%Trade Payable%", "ap"), "purchase_payment"),
    "receipt": Side("receipt", "receipt", "invoices", "receipts", "receipt_no", "receipt_date", "customer_id", "receipt_allocations", "receipt_id",
                    "sales_invoice_id", "client_sales_invoices", "invoice_no", "invoice_date", "credited_paise", ("%Trade Receivable%", "ar"), "receipt"),
    "credit_note": Side("credit_note", "credit note", "invoices", "credit_notes", "credit_note_no", "credit_note_date", "customer_id", "credit_note_allocations", "credit_note_id",
                        "sales_invoice_id", "client_sales_invoices", "invoice_no", "invoice_date", "credited_paise", ("%Trade Receivable%", "ar"), "credit_note"),
    "debit_note": Side("debit_note", "debit note", "bills", "debit_notes", "debit_note_no", "debit_note_date", "vendor_id", "debit_note_allocations", "debit_note_id",
                       "purchase_bill_id", "purchase_bills", "bill_no", "bill_date", "debited_paise", ("%Trade Payable%", "ap"), "debit_note"),
}


# ── what is there ───────────────────────────────────────────────────────────

def paid_row(db: Any, firm_id: str, side: Side, paid_id: str) -> Optional[dict]:
    if side.kind == "payment":
        found = db.table("purchase_payments").select("*").eq("id", paid_id).eq("firm_id", firm_id).limit(1).execute().data
    elif side.kind == "receipt":
        found = db.table("receipts").select("*").eq("id", paid_id).eq("firm_id", firm_id).limit(1).execute().data
    elif side.kind == "credit_note":
        found = db.table("credit_notes").select("*").eq("id", paid_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute().data
    else:
        found = db.table("debit_notes").select("*").eq("id", paid_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute().data
    return found[0] if found else None


def _allocation_rows(db: Any, side: Side, paid_id: str) -> list[dict]:
    if side.kind == "payment":
        return db.table("purchase_payment_allocations").select("*").eq("purchase_payment_id", paid_id).execute().data or []
    if side.kind == "receipt":
        return db.table("receipt_allocations").select("*").eq("receipt_id", paid_id).execute().data or []
    if side.kind == "credit_note":
        return privileged_for(db).table("credit_note_allocations").select("*").eq("credit_note_id", paid_id).execute().data or []
    return privileged_for(db).table("debit_note_allocations").select("*").eq("debit_note_id", paid_id).execute().data or []


def _left(side: Side, paid: Mapping, rows: list[dict]) -> tuple[int, int]:
    """What is left of it: (in its currency's smallest unit, in rupees). A note keeps both itself; a payment's or a receipt's rows say what has gone."""
    if side.is_a_note:
        return left_of(paid)
    carried = int(paid.get("unallocated_paise") or 0)
    if str(paid.get("txn_currency") or "INR").upper() == "INR":
        return carried, carried
    # what was paid back of it has gone from it as an application has (migration 1007)
    return (int(paid.get("txn_amount") or 0) - int(paid.get("refunded_txn") or 0) - sum(int(a.get("allocated_txn") or 0) for a in rows if not a.get("is_voided")), carried)


def _refuse_unless_something_is_left(side: Side, paid: Mapping, left: int) -> str:
    """The currency of what is left of it; a refusal in words where there is nothing here to apply."""
    ccy = str(paid.get("txn_currency") or "INR").upper()
    if side.is_a_note and paid.get("status") != "issued":
        raise HTTPException(status_code=409, detail=f"This {side.what} has not been issued, so there is nothing of it to apply. Nothing was changed.")
    if paid.get("is_reversed"):
        raise HTTPException(status_code=409, detail=f"This {side.what} has been reversed, so there is nothing of it left to apply. Nothing was changed.")
    if ccy == "INR" and not side.is_a_note:
        raise HTTPException(status_code=422, detail=f"This {side.what} is in rupees. Apply it from its own row in the list. Nothing was changed.")
    if (not side.is_a_note and paid.get("purchase_bill_id")) or left <= 0:
        raise HTTPException(status_code=422, detail=f"Nothing is left of this {side.what} to put against another of the {side.documents}. Nothing was changed.")
    return ccy


def _minor_unit(db: Any, firm_id: str, client_id: str, side: Side, ccy: str) -> int:
    if ccy == "INR":
        return 2
    if side.is_a_note:
        held = (currency_service.get_currency(db, ccy) or {}).get("minor_unit")
        return 2 if held is None else int(held)
    asks = purchase_payment_service._foreign_payment_minor_unit if side.kind == "payment" else receipt_service._foreign_receipt_minor_unit
    return asks(db, firm_id, client_id, ccy)


def _open(side: Side, document: Mapping, ccy: str) -> int:
    left = what_is_open(document, is_bill=side.on_a_bill)
    return left.paise if ccy == "INR" else left.minor


def position(db: Any, firm_id: str, side: Side, paid: Mapping) -> dict:
    """What is left of it, and the bills or invoices of the same party in the same currency it can go to."""
    left, carried = _left(side, paid, _allocation_rows(db, side, paid["id"]))
    ccy = _refuse_unless_something_is_left(side, paid, left)
    client_id = paid["client_id"]
    minor = _minor_unit(db, firm_id, client_id, side, ccy)
    if side.on_a_bill:
        rows = fetch_all(lambda: db.table("purchase_bills")
                         .select("id, bill_no, our_reference, bill_date, status, txn_currency, exchange_rate, txn_outstanding, outstanding_paise, txn_net_payable, paid_txn, debited_txn, "
                                 "credit_note_txn, net_payable_paise, paid_paise, debited_paise, credit_note_paise")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", paid["vendor_id"])
                         .is_("deleted_at", "null").not_.in_("status", ["draft", "cancelled", "paid"]), label="foreign_advance.bills")
    else:
        rows = fetch_all(lambda: db.table("client_sales_invoices")
                         .select("id, invoice_no, invoice_date, status, txn_currency, exchange_rate, txn_outstanding, outstanding_paise, txn_total, paid_txn, credited_txn, debit_note_txn, "
                                 "total_paise, paid_paise, credited_paise, debit_note_paise")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", paid["customer_id"])
                         .is_("deleted_at", "null").not_.in_("status", ["draft", "cancelled", "paid"]), label="foreign_advance.invoices")
    documents = [{"document_id": r["id"], "document_no": r.get(side.document_no) or r.get("our_reference") or "(no number)", "document_date": str(r[side.document_on])[:10],
                  "left": _open(side, r, ccy), "exchange_rate": str(r.get("exchange_rate") or 1)} for r in rows if str(r.get("txn_currency") or "INR").upper() == ccy]
    return {"kind": side.kind, "paid_no": paid.get(side.paid_no), "paid_on": str(paid[side.paid_on])[:10], "currency": ccy, "minor_unit": minor, "left": left,
            "carried_paise": carried,
            "documents": sorted((d for d in documents if d["left"] > 0), key=lambda d: (d["document_date"], str(d["document_no"])))}


# ── what applying it would do ───────────────────────────────────────────────

def _asked(side: Side, allocations: list[Mapping]) -> dict[str, int]:
    """{document: amount in the currency's minor units}, each document once."""
    out: dict[str, int] = {}
    for a in allocations:
        if int(a.get("amount") or 0) <= 0:
            raise HTTPException(status_code=422, detail=f"Each of the {side.documents} needs an amount above nil. Nothing was changed.")
        out[str(a["document_id"])] = out.get(str(a["document_id"]), 0) + int(a["amount"])
    if not out:
        raise HTTPException(status_code=422, detail=f"Say which of the {side.documents} to put it against, and how much. Nothing was changed.")
    return out


def _plan_of_documents(db: Any, firm_id: str, client_id: str, side: Side, paid: Mapping, ccy: str, minor: int, asked: dict[str, int]) -> list[tuple[dict, int, int]]:
    """[(the document, the foreign amount, the rupees it is relieved of at its own booked rate)], by the planner that settles it with a payment of its own."""
    if ccy == "INR":
        return _plan_in_rupees(db, firm_id, client_id, side, paid, asked)
    if side.on_a_bill:
        return purchase_payment_service._plan_foreign_payment(db, firm_id, client_id, paid["vendor_id"], ccy, minor, asked)[0]
    return receipt_service._plan_foreign_settlement(db, firm_id, client_id, ccy, minor, [{"sales_invoice_id": k, "allocated_paise": v} for k, v in asked.items()],
                                                    paid["customer_id"])[0]


def _plan_in_rupees(db: Any, firm_id: str, client_id: str, side: Side, paid: Mapping, asked: dict[str, int]) -> list[tuple[dict, int, int]]:
    """The same of a note in rupees: a rupee of it takes a rupee off the document. The questions are the foreign planners' own."""
    if side.on_a_bill:
        found = fetch_all_in(lambda: db.table("purchase_bills")
                             .select("id, bill_no, vendor_id, status, txn_currency, exchange_rate, net_payable_paise, paid_paise, paid_txn, debited_paise, credit_note_paise, outstanding_paise")
                             .eq("firm_id", firm_id).eq("client_id", client_id), "id", list(asked), label="foreign_advance.rupee_bills")
    else:
        found = fetch_all_in(lambda: db.table("client_sales_invoices")
                             .select("id, invoice_no, customer_id, status, txn_currency, exchange_rate, total_paise, paid_paise, paid_txn, credited_paise, debit_note_paise, outstanding_paise")
                             .eq("firm_id", firm_id).eq("client_id", client_id), "id", list(asked), label="foreign_advance.rupee_invoices")
    by_id, one = {str(d["id"]): d for d in found}, side.documents[:-1]
    plan = []
    for document_id, amount in asked.items():
        d = by_id.get(document_id)
        if d is None or str(d.get(side.party) or "") != str(paid.get(side.party) or ""):
            raise HTTPException(status_code=422, detail=f"One of these is not {'a bill of this supplier' if side.on_a_bill else 'an invoice of this customer'}. Nothing was changed.")
        number = d.get(side.document_no) or f"This {one}"
        if d.get("status") in ("draft", "cancelled") or str(d.get("txn_currency") or "INR").upper() != "INR":
            raise HTTPException(status_code=422, detail=f"{number} is {'a draft' if d.get('status') == 'draft' else 'cancelled' if d.get('status') == 'cancelled' else 'not in rupees'}, "
                                                        f"so this {side.what} cannot go against it. Nothing was changed.")
        left = what_is_open(d, is_bill=side.on_a_bill).paise
        if amount > left:
            raise HTTPException(status_code=422, detail=f"{number} has {rupee_text(max(left, 0))} left to settle, less than {rupee_text(amount)}. Nothing was changed.")
        plan.append((d, amount, amount))
    return plan


def _day(side: Side, paid: Mapping, documents: list[dict], applied_on: Optional[str]) -> str:
    day = str(applied_on or ist_today())[:10]
    if day > str(ist_today()):
        raise HTTPException(status_code=422, detail=f"{'A' if side.is_a_note else 'An'} {side.called} cannot be applied on {day_text(day)}, which has not come yet. Nothing was changed.")
    if day < str(paid[side.paid_on])[:10]:
        raise HTTPException(status_code=422, detail=(f"This {side.what} was made on {day_text(paid[side.paid_on])}, so it cannot be applied on {day_text(day)}. "
                                                     "Nothing was changed."))
    for d in documents:
        if day < str(d[side.document_on])[:10]:
            raise HTTPException(status_code=422, detail=(f"{d.get(side.document_no) or 'One of them'} is dated {day_text(d[side.document_on])}, so the {side.called} cannot be "
                                                         f"applied to it on {day_text(day)}. Nothing was changed."))
    return day


def _dated(db: Any, side: Side, ids: list[str], firm_id: str, client_id: str) -> list[dict]:
    if side.on_a_bill:
        return fetch_all_in(lambda: db.table("purchase_bills").select("id, bill_no, bill_date").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids,
                            label="foreign_advance.bill_dates")
    return fetch_all_in(lambda: db.table("client_sales_invoices").select("id, invoice_no, invoice_date").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids,
                        label="foreign_advance.invoice_dates")


def plan(db: Any, firm_id: str, side: Side, paid: Mapping, allocations: list[Mapping], applied_on: Optional[str]) -> dict:
    """What applying it would do, worked out by what applies it. Writes nothing."""
    rows = _allocation_rows(db, side, paid["id"])
    left, carried = _left(side, paid, rows)
    ccy = _refuse_unless_something_is_left(side, paid, left)
    client_id, asked = paid["client_id"], _asked(side, allocations)
    minor = _minor_unit(db, firm_id, client_id, side, ccy)
    if sum(asked.values()) > left:
        raise HTTPException(status_code=422, detail=(f"That is {minor_units_text(sum(asked.values()), minor)} {ccy} and {minor_units_text(left, minor)} {ccy} is left of this "
                                                     f"{side.what}. Nothing was changed."))
    documents = _plan_of_documents(db, firm_id, client_id, side, paid, ccy, minor, asked)
    day = _day(side, paid, _dated(db, side, list(asked), firm_id, client_id), applied_on)
    parts = shares(carried, left, [f for (_d, f, _r) in documents])
    lines = [{"document": d, "amount": f, "booked_paise": r, "advance_paise": a, "difference_paise": (r - a) if side.on_a_bill else (a - r)}
             for (d, f, r), a in zip(documents, parts, strict=True)]
    return {"currency": ccy, "minor_unit": minor, "applied_on": day, "left": left, "carried_paise": carried, "lines": lines, "applied_before": len(rows),
            "left_after": left - sum(asked.values()), "carried_after_paise": carried - sum(parts), "difference_paise": sum(ln["difference_paise"] for ln in lines)}


def said(side: Side, planned: Mapping) -> dict:
    """The plan as a screen shows it. A gain is above nil."""
    gain = int(planned["difference_paise"])
    booked = sum(ln["booked_paise"] for ln in planned["lines"])
    advance = sum(ln["advance_paise"] for ln in planned["lines"])
    if planned["currency"] == "INR":
        words = f"{rupee_text(booked)} of this {side.called} goes against the {side.documents}."
    else:
        words = (f"The {side.documents} were booked at {rupee_text(booked)} and this part of the {side.called} is carried at {rupee_text(advance)}. "
                 + (f"The {rupee_text(abs(gain))} between them is an exchange {'gain' if gain > 0 else 'loss'} on {day_text(planned['applied_on'])}." if gain
                    else "There is no exchange difference."))
    return {k: planned[k] for k in ("currency", "minor_unit", "applied_on", "left", "left_after", "carried_paise", "carried_after_paise", "difference_paise")} | {
        "why": words, "lines": [{"document_id": ln["document"]["id"], "document_no": ln["document"].get(side.document_no), "amount": ln["amount"],
                                 "booked_paise": ln["booked_paise"], "advance_paise": ln["advance_paise"], "difference_paise": ln["difference_paise"]}
                                for ln in planned["lines"]]}


# ── applying it ─────────────────────────────────────────────────────────────

def _entry(db: Any, firm_id: str, side: Side, paid: Mapping, planned: Mapping, actor_id: Optional[str]) -> tuple[Optional[dict], list[dict]]:
    """The entry that takes the exchange difference out of what the party owes or is owed: one pair of lines a document, so two that run opposite ways are both
    seen. None where no document has one."""
    from services.phase2_journal_service import phase2_journal_service as K
    differing = [ln for ln in planned["lines"] if ln["difference_paise"]]
    if not differing:
        return None, []
    client_id = paid["client_id"]
    control = K._find_account(db, firm_id, client_id, side.control[0], system_key=side.control[1])
    exchange = K._find_account(db, firm_id, client_id, "%Foreign Exchange%", system_key="fx_realized")
    lines = []
    for ln in differing:
        gain, number = int(ln["difference_paise"]), ln["document"].get(side.document_no) or "a document"
        lines += [{"account_id": control, "debit_paise": max(gain, 0), "credit_paise": max(-gain, 0), "narration": f"Exchange difference on {number}"},
                  {"account_id": exchange, "debit_paise": max(-gain, 0), "credit_paise": max(gain, 0),
                   "narration": f"Realised exchange {'gain' if gain > 0 else 'loss'} on {number}"}]
    number = paid.get(side.paid_no) or str(paid["id"])[:8]
    return {"firm_id": firm_id, "client_id": client_id, "entry_date": planned["applied_on"], "reference_no": f"{number}/FX{planned['applied_before'] + 1}",
            "narration": f"Exchange difference on the {side.called} {number} applied to {', '.join(str(ln['document'].get(side.document_no)) for ln in differing)}",
            "entry_type": "Journal", "is_posted": True, "status": "posted", "created_by": actor_id, "posted_by": actor_id,
            "source_type": side.source_type, "source_id": paid["id"]}, lines


def _payload(firm_id: str, side: Side, paid: Mapping, planned: Mapping, actor_id: Optional[str]) -> dict:
    return {"kind": side.kind, "firm_id": firm_id, "client_id": paid["client_id"], "paid_id": paid["id"], "applied_on": planned["applied_on"], "txn_currency": planned["currency"],
            "expect_left_txn": planned["left"], "expect_unallocated_paise": planned["carried_paise"], "settlement_rate": str(paid.get("books_rate") or paid.get("exchange_rate") or ""),
            "created_by": actor_id,
            "allocations": [{"document_id": ln["document"]["id"], "txn": ln["amount"], "booked_paise": ln["booked_paise"], "advance_paise": ln["advance_paise"],
                             "document_rate": str(ln["document"].get("exchange_rate") or ""), "expect_paid_paise": int(ln["document"].get("paid_paise") or 0),
                             "expect_paid_txn": int(ln["document"].get("paid_txn") or 0), "expect_lowered_paise": int(ln["document"].get(side.lowered) or 0),
                             **_expected_open(side, ln["document"], planned["currency"])}
                            for ln in planned["lines"]]}


def _expected_open(side: Side, document: Mapping, ccy: str) -> dict:
    read = as_expected(document, is_bill=side.on_a_bill)
    return read | ({"expect_open_txn": read["expect_open_paise"]} if ccy == "INR" else {})


def _moved(failed: Exception) -> bool:
    from core.exceptions import _sqlstate
    return _sqlstate(failed) == "VP001" or "changed while this was being prepared" in str(failed)


def apply(db: Any, firm_id: str, side: Side, paid_id: str, allocations: list[Mapping], applied_on: Optional[str], actor: Mapping) -> dict:
    """Apply it. Asked again from a fresh read where somebody else moved a figure between the read and the lock."""
    attempt = 0
    while True:
        attempt += 1
        paid = paid_row(db, firm_id, side, paid_id)
        if not paid:
            raise HTTPException(status_code=404, detail=f"{side.what.capitalize()} not found")
        planned = plan(db, firm_id, side, paid, allocations, applied_on)
        period_validation_service.validate_posting_date(firm_id or "", planned["applied_on"])
        if side.kind == "receipt":
            # An advance for services that was taxed when it came in is adjusted in the return of the period it is applied in (GSTR-1 Table 11B).
            receipt_service._assert_open_where_a_receipt_feeds_a_return(db, firm_id, paid["client_id"], planned["applied_on"])
        entry, lines = _entry(db, firm_id, side, paid, planned, actor.get("id"))
        try:
            out = ledger_rpc(db, "apply_foreign_advance_atomic", {"p_apply": _payload(firm_id, side, paid, planned, actor.get("id")), "p_journal_entry": entry,
                                                                  "p_journal_lines": lines}, firm_id=firm_id, client_id=paid["client_id"]).execute().data or {}
            break
        except Exception as failed:                               # noqa: BLE001 — each known refusal is said in words; anything else is raised as it is
            if _moved(failed) and attempt < ATTEMPTS:
                continue
            closed = period_lock_service.closure_sentence_in(failed)
            if closed:
                raise HTTPException(status_code=422, detail=closed) from failed
            if _moved(failed):
                raise HTTPException(status_code=409, detail=MOVED.format(what=side.what, documents=side.documents)) from failed
            raise
    shown = said(side, planned)
    log_event(firm_id, side.source_type, paid_id, "apply_advance", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              new_data={"applied_on": shown["applied_on"], "currency": shown["currency"], "lines": shown["lines"], "difference_paise": shown["difference_paise"]})
    return shown | {"journal_entry_id": out.get("journal_entry_id")}


# ── what reads it afterwards ────────────────────────────────────────────────

def undoing_the_exchange_entries(db: Any, firm_id: str, allocations: Sequence[Mapping], reversal_date: str, *, narration: str, created_by: Optional[str]) -> list[dict]:
    """The entries that undo the exchange differences of a payment or receipt being reversed: the bills it was applied to are owed again, so nothing was settled. Each is dated
    the reversal's day, or its own where that is later. Nothing is posted here: `reverse_settlement_atomic` posts them with the reversal, all or none (POST-A-971).

    One entry can be for several documents. Where some of those were taken back before (POST-A-969), their part has been undone by an entry of its own, and the whole entry
    being reversed now undoes it again: that entry is reversed with it. `allocations` is every row, the ones taken back included."""
    from services.phase2_journal_service import phase2_journal_service
    dated = {str(a["fx_entry_id"]): str(a.get("applied_on") or reversal_date)[:10] for a in allocations if a.get("fx_entry_id") and not a.get("is_voided")}
    dated |= {str(a["take_back_entry_id"]): str(a["taken_back_on"])[:10] for a in allocations if a.get("take_back_entry_id") and str(a.get("fx_entry_id")) in dated}
    out = []
    for entry_id, day in sorted(dated.items(), key=lambda kv: (kv[1], kv[0])):
        entry, lines = phase2_journal_service.mirror_of(db, firm_id, entry_id, max(str(reversal_date)[:10], day), narration=narration, created_by=created_by)
        out.append({"entry": entry, "lines": lines})
    return out


def applied_differences(db: Any, firm_id: str, client_id: str) -> dict[str, int]:
    """{receipt: the realised exchange difference of the parts of it applied to invoices later}, a gain above nil, for one client's receipts."""
    found = fetch_all(lambda: db.table("fx_adjustments").select("id, document_id, base_delta_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                      .eq("document_type", "receipt_allocation").eq("kind", "realized"), label="foreign_advance.differences")
    by_row: dict[str, int] = {}
    for r in found:                               # one taken back has a second row, the other way (POST-A-969): the two are added, and neither stands for both
        if r.get("document_id"):
            by_row[str(r["document_id"])] = by_row.get(str(r["document_id"]), 0) + int(r.get("base_delta_paise") or 0)
    out: dict[str, int] = {}
    if by_row:
        for a in fetch_all_in(lambda: privileged_for(db).table("receipt_allocations").select("id, receipt_id"), "id", sorted(by_row), label="foreign_advance.of_receipts"):
            out[str(a["receipt_id"])] = out.get(str(a["receipt_id"]), 0) + by_row[str(a["id"])]
    return out


_COUNTS_AS = {True: "debit_note", False: "credit_note"}


def _party_s_own_abroad(db: Any, firm_id: str, client_id: str, side: Side, party_id: str) -> list[dict]:
    """This party's payments, receipts or issued notes in a foreign currency, whatever their date: one of last year may be applied this month."""
    if side.kind == "payment":
        return fetch_all(lambda: db.table("purchase_payments").select("id, payment_no, txn_currency, exchange_rate, is_reversed, journal_entry_id").eq("firm_id", firm_id)
                         .eq("client_id", client_id).eq("vendor_id", party_id).neq("txn_currency", "INR"), label="foreign_advance.payments_abroad")
    if side.kind == "receipt":
        return fetch_all(lambda: db.table("receipts").select("id, receipt_no, txn_currency, exchange_rate, is_reversed, journal_entry_id").eq("firm_id", firm_id)
                         .eq("client_id", client_id).eq("customer_id", party_id).neq("txn_currency", "INR"), label="foreign_advance.receipts_abroad")
    if side.kind == "credit_note":
        return fetch_all(lambda: db.table("credit_notes").select("id, credit_note_no, txn_currency, exchange_rate").eq("firm_id", firm_id).eq("client_id", client_id)
                         .eq("customer_id", party_id).eq("status", "issued").neq("txn_currency", "INR"), label="foreign_advance.credit_notes_abroad")
    return fetch_all(lambda: db.table("debit_notes").select("id, debit_note_no, txn_currency, exchange_rate").eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("vendor_id", party_id).eq("status", "issued").neq("txn_currency", "INR"), label="foreign_advance.debit_notes_abroad")


def _applied_later(db: Any, firm_id: str, side: Side, ids: list[str]) -> list[dict]:
    if side.kind == "payment":
        return fetch_all_in(lambda: privileged_for(db).table("purchase_payment_allocations")
                            .select("id, purchase_payment_id, allocated_paise, advance_paise, applied_on, is_voided, taken_back_on, fx_entry_id, take_back_entry_id")
                            .not_.is_("applied_on", "null"), "purchase_payment_id", ids, label="foreign_advance.payment_events")
    if side.kind == "receipt":
        return fetch_all_in(lambda: privileged_for(db).table("receipt_allocations")
                            .select("id, receipt_id, allocated_paise, advance_paise, applied_on, is_voided, taken_back_on, fx_entry_id, take_back_entry_id")
                            .not_.is_("applied_on", "null"), "receipt_id", ids, label="foreign_advance.receipt_events")
    if side.kind == "credit_note":
        return fetch_all_in(lambda: privileged_for(db).table("credit_note_allocations").select("id, credit_note_id, allocated_paise, advance_paise, applied_on, taken_back_on")
                            .eq("firm_id", firm_id).not_.is_("applied_on", "null"), "credit_note_id", ids, label="foreign_advance.credit_note_events")
    return fetch_all_in(lambda: privileged_for(db).table("debit_note_allocations").select("id, debit_note_id, allocated_paise, advance_paise, applied_on, taken_back_on")
                        .eq("firm_id", firm_id).not_.is_("applied_on", "null"), "debit_note_id", ids, label="foreign_advance.debit_note_events")


def statement_events(db: Any, firm_id: str, client_id: str, side: Side, party_id: str, start: Optional[str], end: Optional[str]) -> list[dict]:
    """The exchange difference of each advance of this party applied in these days, as an event of its statement on the day it was applied, and of each application
    taken back, the other way, on the day it was. The payment's own line stands at what it was carried at, so without this the statement and the ledger would part by the
    difference. One undone since keeps its movements, and each entry behind them the other way on the day it was undone with it (POST-A-975). No `start`: every one there is."""
    own = [p for p in _party_s_own_abroad(db, firm_id, client_id, side, party_id) if str(p.get("txn_currency") or "INR").upper() != "INR"]
    undone = undone_documents.undone_on(db, firm_id, (p.get("journal_entry_id") for p in own if p.get("is_reversed")))
    by_id = {str(p["id"]): p for p in own if not p.get("is_reversed") or str(p.get("journal_entry_id")) in undone}
    if not by_id:
        return []
    events = []
    applied = _applied_later(db, firm_id, side, sorted(by_id))
    with_it = undone_documents.undone_on(db, firm_id, (a.get(k) for a in applied for k in ("fx_entry_id", "take_back_entry_id") if by_id[str(a[side.paid_fk])].get("is_reversed")))
    for a in applied:
        # What the party owes, or is owed, goes up by what the advance was carried at above what the document was booked at.
        up = int(a.get("advance_paise") or 0) - int(a.get("allocated_paise") or 0)
        p = by_id[str(a[side.paid_fk])]
        taken_back = a.get("taken_back_on")
        if not up or (a.get("is_voided") and not taken_back and not p.get("is_reversed")):
            continue
        number = p.get(side.paid_no) or ""
        for day, by, words in ((a.get("applied_on"), up, "on applying"), (taken_back, -up, "undone, on taking back"),
                               (with_it.get(str(a.get("fx_entry_id"))), -up, "undone, with"), (with_it.get(str(a.get("take_back_entry_id"))), up, "of a part taken back, undone with")):
            day = str(day or "")[:10]
            if not day or (start and end and not start <= day <= end):
                continue
            debit = (by > 0) != side.on_a_bill
            events.append({"date": day, "rank": 5, "type": "exchange_difference", "reference": number,
                           "particulars": f"Exchange difference {words} {number}".strip(), "debit_paise": abs(by) if debit else 0, "credit_paise": 0 if debit else abs(by),
                           "counts_as": _COUNTS_AS[debit], "txn_currency": str(p.get("txn_currency")).upper(), "exchange_rate": str(p.get("exchange_rate") or 1), "txn_amount": 0})
    return events
