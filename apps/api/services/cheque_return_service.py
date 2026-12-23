"""Record that the bank returned a cheque unpaid (POST-B-234). The rule is `domain/banking/cheque_return.py`.

TWO DOORS, ONE ACT. From a receipt or a supplier payment, the CA gives the day and, if they like, the reason and the bank's charge. From the
bank line the statement shows for the return, the CA picks which cheque it was, and the day is the line's. Both end in the ordinary
reversal (`reversal_service`), which gives the invoices or bills back what they were paid, takes the tax credit back and posts the opposite
entry on that day; nothing here posts a settlement of its own. The bank-line door then ties the line to that entry, so it is in the books
without a second one.

A CHEQUE WITH NO DOCUMENT. A statement line matched to one invoice and passed settles it from the line itself, with no receipt behind it.
Its return reverses the line's own entry on the day of the return and gives the invoice back what it was paid; the line STAYS in the books,
because the bank did show the money, and `cheque_returned_on` on it says why its entry is reversed.

THE BANK'S CHARGE is offered on the receipt's door for a client whose statement is not uploaded: the whole amount to Bank Charges, with no GST
credit, since a credit on it is claimed on the statement's own line, which the return reads. The bank-line door does not offer it: the
statement that shows the return shows the charge too.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.accounting.payment_account import resolve_payment_account
from domain.banking import cheque_return as rule
from domain.banking import tie as tie_rule
from domain.payroll import remittance_match

_logger = logging.getLogger("caflow.cheque_return")

RECEIPT, PAYMENT, LINE = "receipt", "payment", "bank_line"
NOUN = {RECEIPT: "receipt", PAYMENT: "payment", LINE: "bank line"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _day(value) -> date:
    return date.fromisoformat(str(value)[:10])


def _document(db, firm_id: str, kind: str, document_id: str) -> dict:
    if kind == RECEIPT:
        rows = (db.table("receipts").select("id, client_id, receipt_no, receipt_date, amount_paise, payment_mode, is_reversed, "
                                            "cheque_returned_on, journal_entry_id, bank_account_id, customer_id, reference_no")
                .eq("id", document_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        if rows:
            r = rows[0]
            return {**r, "no": r.get("receipt_no"), "day": r["receipt_date"], "party_id": r.get("customer_id")}
    else:
        rows = (db.table("purchase_payments").select("id, client_id, payment_no, payment_date, amount_paise, payment_mode, is_reversed, "
                                                     "cheque_returned_on, journal_entry_id, bank_account_id, vendor_id, reference_no")
                .eq("id", document_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        if rows:
            r = rows[0]
            return {**r, "no": r.get("payment_no"), "day": r["payment_date"], "party_id": r.get("vendor_id")}
    raise HTTPException(status_code=404, detail=f"That {NOUN[kind]} is not in this firm's books.")


def _refuse(kind: str, doc: Mapping, returned_on: date, reason: Optional[str]) -> None:
    why = rule.refusal(what=NOUN[kind], payment_mode=doc.get("payment_mode"), is_reversed=bool(doc.get("is_reversed")),
                       returned_already=doc.get("cheque_returned_on"), recorded_on=_day(doc["day"]), returned_on=returned_on,
                       today=ist_today(), reason=reason)
    if why:
        raise HTTPException(status_code=422, detail=why)


def return_document(db, firm_id: str, kind: str, document_id: str, *, returned_on: str, reason: Optional[str], charge_paise: int = 0,
                    actor: Mapping[str, Any]) -> dict:
    """The receipt's (or the payment's) own door."""
    from services import reversal_service
    doc, day, why = _document(db, firm_id, kind, document_id), _day(returned_on), rule.clean_reason(reason)
    _refuse(kind, doc, day, why)
    # Everything the charge needs is found before anything is undone: a chart with no Bank Charges ledger is a sentence, not half an act.
    charge = _charge_accounts(db, firm_id, doc) if charge_paise else None
    undo = reversal_service.reverse_receipt if kind == RECEIPT else reversal_service.reverse_payment
    out = undo(db, firm_id, document_id, day.isoformat(), created_by=actor.get("id"), actor=dict(actor),
               cheque_returned={"narration": rule.narration(NOUN[kind], doc.get("no"), why), "reason": why})
    out["cheque_returned_on"], out["cheque_return_reason"] = day.isoformat(), why
    out["charge_journal_id"], out["charge_note"] = None, None
    if charge:
        out.update(_post_charge(db, firm_id, kind, doc, day, charge_paise, charge, actor))
    return out


def _charge_accounts(db, firm_id: str, doc: Mapping) -> tuple[str, str]:
    from services.phase2_journal_service import phase2_journal_service as kernel
    try:
        expense = kernel._find_account(db, firm_id, doc["client_id"], "%Bank Charge%")
    except Exception as exc:                                                             # noqa: BLE001 - the kernel's own "no such ledger"
        raise HTTPException(status_code=422, detail=(
            "This client's chart has no Bank Charges ledger, so the bank's charge cannot be booked here. Add the ledger, or leave the "
            "charge empty and record the return alone.")) from exc
    bank = resolve_payment_account(db, firm_id=firm_id, client_id=doc["client_id"], bank_account_id=doc.get("bank_account_id"),
                                   payment_mode="bank", find_account=kernel._find_account).account_id
    return expense, bank


def _post_charge(db, firm_id: str, kind: str, doc: Mapping, day: date, charge_paise: int, accounts: tuple[str, str],
                 actor: Mapping[str, Any]) -> dict:
    """The bank's charge, after the cheque is undone. The return stands if this fails, and the answer says the charge was not booked: the
    charge is a second movement of money, and losing it must not put the cheque back."""
    from services.phase2_journal_service import phase2_journal_service as kernel
    expense, bank = accounts
    words = f"Bank's charge for the returned cheque of {NOUN[kind]} {doc.get('no') or ''}".strip()
    try:
        entry = kernel._create_journal(
            db, firm_id=firm_id, client_id=doc["client_id"], entry_date=day.isoformat(), reference_no=f"CHQRTN-{str(doc['id'])[:8].upper()}",
            narration=words, entry_type="Payment", is_posted=True, created_by=actor.get("id"),
            source_type="receipt" if kind == RECEIPT else "purchase_payment", source_id=doc["id"],
            lines=[{"account_id": expense, "debit_paise": int(charge_paise), "credit_paise": 0, "narration": words},
                   {"account_id": bank, "debit_paise": 0, "credit_paise": int(charge_paise), "narration": words}])
    except Exception as exc:                                                             # noqa: BLE001 - said in the answer, and reported
        capture_soft_failure(exc, operation="cheque_return.charge", firm_id=firm_id, document_id=str(doc["id"]))
        return {"charge_note": "The cheque is recorded as returned, but the bank's charge could not be booked just now. Record it as a "
                               "payment to Bank Charges."}
    return {"charge_journal_id": entry}


# ── From the bank line ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _line(db, firm_id: str, txn_id: str) -> dict:
    from services.bank_posting_service import bank_posting_service
    txn = bank_posting_service._get_txn(db, firm_id, txn_id)
    if txn.get("match_status") == "posted" or txn.get("posted_journal_id"):
        raise HTTPException(status_code=409, detail="This bank line is already in the books. Undo it first if it was posted to the wrong place.")
    if txn.get("match_status") == "ignored":
        raise HTTPException(status_code=409, detail="This bank line is set aside. Bring it back first.")
    return txn


def candidates(db, firm_id: str, txn_id: str) -> dict:
    """The cheques this line could be the return of: the same amount, the other direction, on or before the line's day and within
    `rule.WINDOW_DAYS`, nearest first. A receipt or payment, and a statement line that settled something with no document behind it."""
    txn = _line(db, firm_id, txn_id)
    client_id, day = txn["client_id"], _day(txn["transaction_date"])
    out_of_bank = int(txn.get("credit_paise") or 0) == 0
    amount = abs(tie_rule.line_movement_paise(txn))
    since = (day - timedelta(days=rule.WINDOW_DAYS)).isoformat()
    found: list[dict] = []
    if out_of_bank:
        docs = fetch_all(lambda: db.table("receipts")
                         .select("id, receipt_no, receipt_date, payment_mode, is_reversed, reference_no, customer_id")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("amount_paise", amount)
                         .gte("receipt_date", since).lte("receipt_date", day.isoformat()))
        names = _names(db, firm_id, client_id, "customers", [r.get("customer_id") for r in docs])
        found += [{"kind": RECEIPT, "id": r["id"], "no": r.get("receipt_no"), "date": str(r["receipt_date"])[:10],
                   "party": names.get(str(r.get("customer_id"))), "reference_no": r.get("reference_no")}
                  for r in docs if not r.get("is_reversed") and r.get("payment_mode") in rule.RETURNABLE_MODES]
    else:
        docs = fetch_all(lambda: db.table("purchase_payments")
                         .select("id, payment_no, payment_date, payment_mode, is_reversed, reference_no, vendor_id")
                         .eq("firm_id", firm_id).eq("client_id", client_id).eq("amount_paise", amount)
                         .gte("payment_date", since).lte("payment_date", day.isoformat()))
        names = _names(db, firm_id, client_id, "vendors", [r.get("vendor_id") for r in docs])
        found += [{"kind": PAYMENT, "id": r["id"], "no": r.get("payment_no"), "date": str(r["payment_date"])[:10],
                   "party": names.get(str(r.get("vendor_id"))), "reference_no": r.get("reference_no")}
                  for r in docs if not r.get("is_reversed") and r.get("payment_mode") in rule.RETURNABLE_MODES]
    found += _posted_lines(db, firm_id, client_id, txn, amount, since, day, out_of_bank)
    found.sort(key=lambda c: (c["date"], str(c["no"] or "")), reverse=True)
    return {"transaction_id": txn_id, "amount_paise": amount, "returned_on": day.isoformat(), "window_days": rule.WINDOW_DAYS,
            "direction": "received" if out_of_bank else "issued", "cheques": found}


def _names(db, firm_id: str, client_id: str, table: str, ids: list) -> dict[str, str]:
    wanted = sorted({str(i) for i in ids if i})
    if not wanted:
        return {}
    if table == "customers":
        rows = (db.table("customers").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("id", wanted).execute().data) or []
        return {str(r["id"]): r.get("name") for r in rows}
    rows = (db.table("vendors").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("id", wanted).execute().data) or []
    return {str(r["id"]): r.get("name") for r in rows}


def _posted_lines(db, firm_id: str, client_id: str, txn: Mapping, amount: int, since: str, day: date, out_of_bank: bool) -> list[dict]:
    """Statement lines of the other direction posted by the bank itself, whose entry still stands."""
    side = "credit_paise" if out_of_bank else "debit_paise"
    rows = fetch_all(lambda: privileged_for(db).table("bank_transactions")
                     .select("id, transaction_date, description, reference_no, payee_name, posted_journal_id, matched_entity_type, "
                             "cheque_returned_on, debit_paise, credit_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("match_status", "posted")
                     .gte("transaction_date", since).lte("transaction_date", day.isoformat()))
    rows = [r for r in rows if int(r.get(side) or 0) == amount and str(r["id"]) != str(txn["id"])
            and not r.get("cheque_returned_on") and r.get("matched_entity_type") not in ("receipt", "purchase_payment", "journal_entry")]
    ids = [str(r["posted_journal_id"]) for r in rows if r.get("posted_journal_id")]
    if not ids:
        return []
    standing = {str(e["id"]) for e in (db.table("journal_entries")
                .select("id, source_type, deleted_at, is_posted, is_reversed, reversal_of")
                .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", ids).execute().data) or []
                if e.get("source_type") == "bank_transaction" and remittance_match.entry_state(e) == tie_rule.ENTRY_LIVE}
    return [{"kind": LINE, "id": r["id"], "no": None, "date": str(r["transaction_date"])[:10],
             "party": r.get("payee_name") or r.get("description"), "reference_no": r.get("reference_no")}
            for r in rows if str(r.get("posted_journal_id")) in standing]


def return_from_line(db, firm_id: str, txn_id: str, *, kind: str, document_id: str, reason: Optional[str],
                     actor: Mapping[str, Any]) -> dict:
    """The statement line's door: undo the cheque on the line's day and tie the line to the entry that undid it.

    The checks the tie makes are made FIRST, on the entry about to be undone: the reversal is its mirror, so an entry that moved this bank by
    exactly the line's amount the other way is one whose reversal the line can be tied to. Refusing after the reversal would leave a cheque
    undone and its line still open."""
    from services import bank_tie_service
    txn = _line(db, firm_id, txn_id)
    client_id, day, why = txn["client_id"], _day(txn["transaction_date"]), rule.clean_reason(reason)
    if kind == LINE:
        doc = _posted_line(db, firm_id, client_id, document_id)
    else:
        doc = _document(db, firm_id, kind, document_id)
        if str(doc["client_id"]) != str(client_id):
            raise HTTPException(status_code=404, detail=f"That {NOUN[kind]} is not one of this client's.")
    _refuse(kind, doc, day, why)
    ledger = bank_tie_service._bank_ledger(db, firm_id, txn)
    moved = bank_tie_service._movement(db, str(doc.get("journal_entry_id")), ledger) if doc.get("journal_entry_id") else 0
    if moved != -tie_rule.line_movement_paise(txn):
        raise HTTPException(status_code=422, detail=(
            f"That {NOUN[kind]} did not move this bank account by the amount of this line, so this line is not its return. Check the bank "
            f"account and the amount recorded on the {NOUN[kind]}."))
    if kind == LINE:
        out = _return_posted_line(db, firm_id, doc, day, why, actor)
    else:
        out = return_document(db, firm_id, kind, document_id, returned_on=day.isoformat(), reason=why, actor=actor)
    tied = bank_tie_service.tie(db, firm_id, txn_id, out["reversal_journal_id"], actor)
    return {**out, "kind": kind, "tied": tied, "transaction_id": txn_id}


def _posted_line(db, firm_id: str, client_id: str, line_id: str) -> dict:
    from services.bank_posting_service import bank_posting_service
    row = bank_posting_service._get_txn(db, firm_id, line_id)
    if str(row.get("client_id")) != str(client_id):
        raise HTTPException(status_code=404, detail="That bank line is not one of this client's.")
    if row.get("match_status") != "posted" or not row.get("posted_journal_id"):
        raise HTTPException(status_code=422, detail="That bank line is not in the books, so there is no cheque on it to return.")
    if row.get("matched_entity_type") in ("receipt", "purchase_payment", "journal_entry"):
        raise HTTPException(status_code=422, detail="That line belongs to a receipt, a payment or another entry. Choose that instead of the line.")
    if int(row.get("gst_rate_bps") or 0) > 0 or row.get("gst_by_leg"):
        # The line is the document its GST is declared from (BANK-24). A cheque that comes back undoes the money and not the supply, so undoing the
        # line's entry would take the tax out of the ledger while the return still declares it.
        raise HTTPException(status_code=422, detail=(
            "That line was passed with GST in it. A cheque that comes back does not undo the supply or its tax, so nothing is reversed: pass this "
            "line to the ledger of the person who now owes the money, or is owed it."))
    return {**row, "no": row.get("reference_no"), "day": row["transaction_date"], "journal_entry_id": row["posted_journal_id"],
            "payment_mode": None, "is_reversed": False}


def _return_posted_line(db, firm_id: str, line: dict, day: date, reason: Optional[str], actor: Mapping[str, Any]) -> dict:
    """The line's own entry reversed on the day of the return, its invoice or bill owed again, and the line left in the books."""
    from services.bank_posting_service import bank_posting_service
    from services.period_validation_service import period_validation_service
    from services.phase2_journal_service import phase2_journal_service as kernel
    period_validation_service.validate_posting_date(firm_id or "", day.isoformat())
    reversal_id = kernel.reverse_entry(db, firm_id, line["posted_journal_id"], day.isoformat(),
                                       narration=rule.narration("bank line", line.get("reference_no"), reason), created_by=actor.get("id"))
    revoked = bank_posting_service._revoke_overpayment_credit(db, firm_id, line["client_id"], line["id"], actor.get("id"))
    unsettled = bank_posting_service._unsettle(db, firm_id, line, actor.get("auth_user_id"))
    (privileged_for(db).table("bank_transactions").update({"cheque_returned_on": day.isoformat(), "updated_at": _now()})
     .eq("id", line["id"]).eq("firm_id", firm_id).eq("match_status", "posted").execute())
    try:
        from services.audit_service import log_event
        log_event(firm_id, "bank_transaction", line["id"], "status_change", actor_id=actor.get("auth_user_id"),
                  new_data={"cheque_returned_on": day.isoformat(), "reversal_journal_id": reversal_id, "reason": reason},
                  metadata={"source": "cheque_return", "client_id": line["client_id"]})
    except Exception as swallowed:                                                       # noqa: BLE001
        capture_soft_failure(swallowed, operation="cheque_return.audit_log", firm_id=firm_id, txn_id=str(line["id"]))
    return {"id": line["id"], "reversed": True, "reversal_journal_id": reversal_id, "journal_reversed": line["posted_journal_id"],
            "invoices_adjusted": 1 if unsettled else 0, "unsettled": unsettled, "credit_revoked": revoked,
            "cheque_returned_on": day.isoformat(), "cheque_return_reason": reason}
