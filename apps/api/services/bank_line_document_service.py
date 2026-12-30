"""A bank line passed against an invoice or a bill is recorded as the receipt or the payment it is, whether it settles one of them or several (POST-A-970).

WHAT WAS WRONG
    A line settled against SEVERAL invoices made a receipt. A line matched to ONE and passed made none: it posted an entry of its own (`BANK-<line>`), raised the
    invoice's paid figure, and kept what was over in a table no screen reads. So the same money was a receipt or was not, by how it was matched, and where it was not:
      * the customer's statement of account, which reads receipts, still asked for an invoice the ledger said was paid;
      * the Receipts list and its export did not have it, and nor did the printed receipt or, where tax is due on an advance for services, the return;
      * money over what was owed was on no ageing report and could be put against nothing from any screen.
    The supplier's side was the same.

THE RULE
    One way. The line makes the document, through `receipt_service.create_receipt_core` or `purchase_payment_service.create_payment_core`, which post its entry, and
    the line is tied to that entry. What is over the invoice or the bill is the receipt's or the payment's own advance.

A LINE MAKES ITS DOCUMENT ONCE
    The document's id is worked out from the line's (`_ids`), so the primary key refuses a second one however two requests race, and a request that died between the
    document and the line is finished by the next (`standing_document`) and not repeated. Undone and passed again, the line takes the next id. The same id is how `take_back` knows
    a document this line made, which it may undo, from one somebody recorded and tied the line to, which it may not.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.banking import parse_narration
from domain.banking.memo import narrates
from domain.day_text import day_text
from services.audit_service import log_event
from services.period_validation_service import period_validation_service
from services.timeline_service import timeline_service

#: What the ids are worked out from. Never changed: a line's documents would no longer be found.
_LINE = uuid.UUID("5d0d9b4e-7a53-4f0e-9a57-0b1f3c6a9700")
#: How many times one line may be passed and undone.
TIMES = 40

RECEIPT, PAYMENT = "receipt", "purchase_payment"
ALREADY = "This bank line has already been passed."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ids(txn_id: str) -> list[str]:
    return [str(uuid.uuid5(_LINE, f"{txn_id}/{time}")) for time in range(TIMES)]


def _money_in(txn: Mapping) -> bool:
    return int(txn.get("credit_paise") or 0) > 0


def _made(db: Any, firm_id: str, txn: Mapping) -> list[dict]:
    """The receipts, or the payments, this line has made, the reversed ones included."""
    ids = _ids(str(txn["id"]))
    if _money_in(txn):
        return (privileged_for(db).table("receipts").select("id, receipt_no, is_reversed, journal_entry_id")
                .eq("firm_id", firm_id).eq("client_id", txn["client_id"]).in_("id", ids).execute().data) or []
    return (privileged_for(db).table("purchase_payments").select("id, payment_no, is_reversed, journal_entry_id")
            .eq("firm_id", firm_id).eq("client_id", txn["client_id"]).in_("id", ids).execute().data) or []


def standing_document(db: Any, firm_id: str, txn: Mapping) -> Optional[dict]:
    """The document this line made that nobody has reversed, if there is one."""
    return next((row for row in _made(db, firm_id, txn) if not row.get("is_reversed")), None)


def _next_id(db: Any, firm_id: str, txn: Mapping) -> str:
    used = {str(row["id"]) for row in _made(db, firm_id, txn)}
    free = next((i for i in _ids(str(txn["id"])) if i not in used), None)
    if not free:
        raise HTTPException(status_code=409, detail=(
            f"This bank line has been passed and undone {TIMES} times, so it is not passed again. Record the receipt or the payment on its own screen and match the "
            "line to it. Nothing was changed."))
    return free


def number_of(document: Mapping) -> str:
    return str(document.get("receipt_no") or document.get("payment_no") or "")


def _claim(db: Any, firm_id: str, txn: Mapping) -> None:
    """The right to pass this line, taken before anything is recorded. A line already matched to its one document keeps its status, so for that one it is the document's
    own id that stops a second."""
    claimed = (privileged_for(db).table("bank_transactions").update({"match_status": "matched", "updated_at": _now()})
               .eq("id", txn["id"]).eq("firm_id", firm_id).eq("match_status", txn.get("match_status")).is_("posted_journal_id", "null").execute())
    if not claimed.data:
        raise HTTPException(status_code=409, detail=ALREADY)


def _let_go(db: Any, firm_id: str, txn: Mapping) -> None:
    """The line as it was, after a refusal: a person can correct what was wrong and pass it again."""
    privileged_for(db).table("bank_transactions").update({"match_status": txn.get("match_status"), "updated_at": _now()}) \
        .eq("id", txn["id"]).eq("firm_id", firm_id).eq("match_status", "matched").is_("posted_journal_id", "null").execute()


def _create(db: Any, firm_id: str, txn: Mapping, *, party_id: str, allocations: Sequence[Mapping], amount: int, currency: Optional[str], exchange_rate: Any,
            tds_paise: int, reference_no: Optional[str], notes: Optional[str], bank_account_id: Optional[str], actor: Mapping, row_id: str) -> dict:
    """The receipt or the payment, by the door its own screen uses."""
    # What the caller said, then what the file said, then what the bank printed: a cheque has no UTR and a UTR line has no cheque number (BANK-28). A reading of
    # the narration never displaces an answer a person or the statement gave.
    printed = parse_narration(txn.get("description"))
    data = {"client_id": txn["client_id"], "amount_paise": amount, "payment_mode": "bank", "bank_account_id": bank_account_id,
            "reference_no": reference_no or txn.get("reference_no") or printed.utr or printed.cheque_no or None,
            # The memo ticked for the voucher (POST-B-229) is the document's own note where the caller wrote none.
            "notes": notes or narrates(txn)}
    data |= {key: value for key, value in (("currency", currency), ("exchange_rate", exchange_rate)) if value}
    day = str(txn["transaction_date"])[:10]
    if _money_in(txn):
        from services import receipt_service
        return receipt_service.create_receipt_core(firm_id, {
            **data, "customer_id": party_id, "receipt_date": day, "tds_paise": tds_paise,
            "allocations": [{"sales_invoice_id": a["entity_id"], "allocated_paise": int(a["allocated_paise"])} for a in allocations]}, dict(actor), db, row_id=row_id)
    from services import purchase_payment_service
    # What the bank shows is what left the bank. An advance on which tax should have been withheld is not guessed at: the payment is recorded by hand, for its gross.
    return purchase_payment_service.create_payment_core(firm_id, {
        **data, "vendor_id": party_id, "payment_date": day,
        "allocations": [{"purchase_bill_id": a["entity_id"], "allocated_paise": int(a["allocated_paise"])} for a in allocations]}, dict(actor), db,
        row_id=row_id, withheld_there=0)


def _tie(db: Any, firm_id: str, txn: Mapping, document: Mapping, actor: Mapping) -> str:
    """The line, in the books by its document's entry."""
    entry_id = document["journal_entry_id"]
    done = (privileged_for(db).table("bank_transactions").update({
        "matched_entity_type": RECEIPT if _money_in(txn) else PAYMENT, "matched_entity_id": document["id"], "matched_by": actor.get("id"), "matched_at": _now(),
        "match_status": "posted", "posted_at": _now(), "posted_by": actor.get("id"), "posted_journal_id": entry_id,
        "category": "Customer Payment" if _money_in(txn) else "Vendor Payment", "needs_review": False, "updated_at": _now(),
    }).eq("id", txn["id"]).eq("firm_id", firm_id).is_("posted_journal_id", "null").execute())
    if not done.data:
        # Two requests that both found the document standing tie the line to the same entry: the second changed no row and has nothing to refuse.
        now = privileged_for(db).table("bank_transactions").select("id, posted_journal_id").eq("id", txn["id"]).eq("firm_id", firm_id).limit(1).execute().data or []
        if not now or str(now[0].get("posted_journal_id")) != str(entry_id):
            raise HTTPException(status_code=409, detail=ALREADY)
    return str(entry_id)


def record_as_its_document(db: Any, firm_id: str, txn: Mapping, *, party_id: str, allocations: Sequence[Mapping], amount: int, bank_account_id: Optional[str], actor: Mapping,
           currency: Optional[str] = None, exchange_rate: Any = None, tds_paise: int = 0, reference_no: Optional[str] = None, notes: Optional[str] = None) -> dict:
    """Record this line as the receipt or the payment of these allocations, and tie the line to it. The document, as its own screen returns it.

    `amount` is in the documents' currency, and `bank_account_id` is the bank the line came out of (ACC-03: None is passed as unknown, and the resolver falls back
    and says so)."""
    _claim(db, firm_id, txn)
    document = standing_document(db, firm_id, txn)          # recorded by a request that died before it tied the line
    if document is None:
        try:
            document = _create(db, firm_id, txn, party_id=party_id, allocations=allocations, amount=amount, currency=currency, exchange_rate=exchange_rate,
                               tds_paise=tds_paise, reference_no=reference_no, notes=notes, bank_account_id=bank_account_id, actor=actor,
                               row_id=_next_id(db, firm_id, txn))
        except Exception as failed:
            if standing_document(db, firm_id, txn):
                raise HTTPException(status_code=409, detail=ALREADY) from failed      # another request recorded it while this one was asking
            _let_go(db, firm_id, txn)
            raise
    entry_id = _tie(db, firm_id, txn, document, actor)
    number = number_of(document)
    log_event(firm_id, "bank_transaction", str(txn["id"]), "status_change", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              new_data={"posted_journal_id": entry_id, "category": "Customer Payment" if _money_in(txn) else "Vendor Payment",
                        ("receipt_no" if _money_in(txn) else "payment_no"): number},
              metadata={"source": "bank_post", "stage": "posted"})
    try:
        timeline_service.log(txn["client_id"], "accounting", "Bank Transaction Matched", _matched_words(len(allocations), _money_in(txn), number), "success",
                             firm_id=firm_id, entity_type="bank_transaction", entity_id=txn["id"], actor_id=actor.get("auth_user_id"))
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="bank_line_document.timeline", firm_id=firm_id, txn_id=txn["id"])
    return document


def _matched_words(count: int, money_in: bool, number: str) -> str:
    """`Matched to 2 bills by payment VPMT-2526-0206`: the line on the client's timeline."""
    what, by = ("invoice", "receipt") if money_in else ("bill", "payment")
    if not count:
        return f"Recorded as {by} {number}, all of it an advance".replace("  ", " ")
    return f"Matched to {count} {what}{'' if count == 1 else 's'} by {by} {number}".strip()


# ── undoing it ──────────────────────────────────────────────────────────────

def reversal_day(firm_id: str, original_day: str) -> str:
    """The original day while its year is open, so the books read as if the mistake never happened; today where it is locked, because a reversal never reopens a
    locked year. Today has to be postable too, or there is nowhere to put it, and that is said."""
    try:
        period_validation_service.validate_posting_date(firm_id or "", original_day)
        return original_day
    except HTTPException:
        today = ist_today().isoformat()            # the Indian day: a UTC date is yesterday before 05:30 IST
        period_validation_service.validate_posting_date(firm_id or "", today)
        return today


def _its_one_document(db: Any, txn: Mapping, document_id: str) -> Optional[dict]:
    """What the line goes back to being matched with: the one invoice or bill it settled. None where it settled several, or none."""
    if _money_in(txn):
        rows = privileged_for(db).table("receipt_allocations").select("id, sales_invoice_id").eq("receipt_id", document_id).execute().data or []
        named, kind = {str(r["sales_invoice_id"]) for r in rows if r.get("sales_invoice_id")}, "sales_invoice"
    else:
        rows = privileged_for(db).table("purchase_payment_allocations").select("id, purchase_bill_id").eq("purchase_payment_id", document_id).execute().data or []
        named, kind = {str(r["purchase_bill_id"]) for r in rows if r.get("purchase_bill_id")}, "purchase_bill"
    return {"matched_entity_type": kind, "matched_entity_id": named.pop()} if len(named) == 1 else None


def take_back(db: Any, firm_id: str, txn: Mapping, entry: Mapping, actor: Mapping) -> Optional[dict]:
    """Undo a line that made its own receipt or payment: the document is reversed as its own screen reverses it, which gives each invoice or bill back what it was
    paid, and the line goes back to the queue, still matched to its one document. None where the line did not make the document its entry belongs to."""
    document = standing_document(db, firm_id, txn)
    if document is None or str(document.get("journal_entry_id")) != str(txn.get("posted_journal_id")):
        return None
    from services import reversal_service
    day = reversal_day(firm_id, str(entry.get("entry_date") or txn["transaction_date"])[:10])
    undo = reversal_service.reverse_receipt if _money_in(txn) else reversal_service.reverse_payment
    undone = undo(db, firm_id, document["id"], day, created_by=actor.get("id"), actor=dict(actor))
    back = _its_one_document(db, txn, str(document["id"]))
    status = "matched" if back else "unmatched"
    privileged_for(db).table("bank_transactions").update({
        "match_status": status, "posted_at": None, "posted_by": None, "posted_journal_id": None, "updated_at": _now(),
        "matched_entity_type": (back or {}).get("matched_entity_type"), "matched_entity_id": (back or {}).get("matched_entity_id"),
    }).eq("id", txn["id"]).eq("firm_id", firm_id).eq("match_status", "posted").execute()
    log_event(firm_id, "bank_transaction", str(txn["id"]), "status_change", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              old_data={"match_status": "posted", "posted_journal_id": txn.get("posted_journal_id")},
              new_data={"match_status": status, "reversal_journal_id": undone.get("reversal_journal_id")},
              metadata={"source": "bank_undo", "reversal_date": day, "reversed": number_of(document)})
    try:
        timeline_service.log(txn["client_id"], "accounting", "Bank Transaction Undone",
                             f"{'Receipt' if _money_in(txn) else 'Payment'} {number_of(document)} reversed ({day_text(day)}); back in the queue", "warning",
                             firm_id=firm_id, entity_type="bank_transaction", entity_id=txn["id"], actor_id=actor.get("auth_user_id"))
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="bank_line_document.undo_timeline", firm_id=firm_id, txn_id=txn["id"])
    return {"id": txn["id"], "match_status": status, "reversal_journal_id": undone.get("reversal_journal_id"), "reversal_date": day, "reversed": number_of(document)}
