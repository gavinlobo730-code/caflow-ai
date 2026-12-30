"""What a customer or a supplier holds in credit, the money sent back against it, and taking an application of it back (POST-A-969).

A CREDIT is money of the party's against no document: what is left of a receipt or a payment, or of a credit note or a debit note (`foreign_advance_service.SIDES`, which puts one
against another document). This module is the two things that could not be done with one: pay it back, and undo an application made to the wrong document.

A REFUND takes the credit down, moves the bank and moves the party's account, in one database transaction (`refund_party_credit_atomic`, migration 1007). A credit in a foreign
currency gives back so much of its currency; what the bank moved is in rupees and is typed, because it is the bank's figure and not a rate's; the gap from what the credit was
carried at is an exchange gain or loss of the day (AS 11 paragraph 13).

TAKING AN APPLICATION BACK gives the document its open balance again and the credit its money, and undoes the exchange difference by an entry of its own, because the entry that
recognised it may have been for several documents. A receipt or a payment in rupees is re-allocated from its own row and is not asked here.

WHICH DAY. An application is taken back on the day it was made while that year is open, so the books read as if it had not been made, and today where it is closed. A refund is
undone the same way (`bank_line_document_service.reversal_day`).
"""
from __future__ import annotations

import uuid
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_code, ist_today
from domain.accounting import journal_source as JS
from domain.accounting.payment_account import resolve_payment_account
from domain.banking.settle_abroad import rate_the_bank_gave
from domain.currency.advance_share import shares
from domain.day_text import day_text
from domain.money_sentence import amount_text, rupee_text
from domain.currency import currency_service
from services import gst_advance_service, named_row_ownership, period_lock_service
from services.audit_service import log_event
from services.bank_line_document_service import reversal_day
from services.foreign_advance_service import ATTEMPTS, SIDES, Side, _allocation_rows, _left, _moved, paid_row
from services.ledger_door import ledger_rpc
from services.numbering import is_unique_violation, next_sequence
from services.period_validation_service import period_validation_service

CUSTOMER, SUPPLIER = "customer", "supplier"
#: What each of them can hold.
KINDS = {CUSTOMER: ("receipt", "credit_note"), SUPPLIER: ("payment", "debit_note")}
UNCHANGED = "Nothing was changed."
MOVED = "Somebody else used one of these while you were deciding, so nothing was changed. Look at what is left and try again."


def _party_column(party: str) -> str:
    return "customer_id" if party == CUSTOMER else "vendor_id"


def _units(db: Any, currencies: set[str]) -> dict[str, int]:
    out = {"INR": 2}
    for code in currencies - {"INR"}:
        held = (currency_service.get_currency(db, code) or {}).get("minor_unit")
        out[code] = 2 if held is None else int(held)
    return out


def party_is_the_clients(db: Any, firm_id: str, client_id: str, party: str, party_id: str) -> None:
    """404 unless this customer, or this supplier, is one of this client's."""
    if party == CUSTOMER:
        named_row_ownership.customer_is_the_clients(db, firm_id, client_id, party_id)
    else:
        named_row_ownership.vendor_is_the_clients(db, firm_id, client_id, party_id)


# ── what they hold ──────────────────────────────────────────────────────────

def _credit_rows(db: Any, firm_id: str, client_id: str, side: Side, party_id: str) -> list[dict]:
    """The payments, receipts or issued notes of this party with something left, whatever their date."""
    if side.kind == "payment":
        return fetch_all(lambda: db.table("purchase_payments").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", party_id)
                         .gt("unallocated_paise", 0), label="party_refund.payments")
    if side.kind == "receipt":
        return fetch_all(lambda: db.table("receipts").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", party_id)
                         .gt("unallocated_paise", 0), label="party_refund.receipts")
    if side.kind == "credit_note":
        return fetch_all(lambda: db.table("credit_notes").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", party_id)
                         .eq("status", "issued").is_("deleted_at", "null").gt("left_paise", 0), label="party_refund.credit_notes")
    return fetch_all(lambda: db.table("debit_notes").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", party_id)
                     .eq("status", "issued").is_("deleted_at", "null").gt("left_paise", 0), label="party_refund.debit_notes")


def _credit(db: Any, side: Side, row: Mapping) -> dict:
    left, carried = _left(side, row, [] if side.is_a_note else _allocation_rows(db, side, row["id"]))
    return {"kind": side.kind, "id": row["id"], "number": row.get(side.paid_no) or "(no number)", "date": str(row[side.paid_on])[:10],
            "currency": str(row.get("txn_currency") or "INR").upper(), "left": left, "carried_paise": carried}


def credits_held(db: Any, firm_id: str, client_id: str, party: str, party_id: str) -> list[dict]:
    """Each credit of this party with something left, the oldest first."""
    found = [_credit(db, SIDES[kind], row) for kind in KINDS[party] for row in _credit_rows(db, firm_id, client_id, SIDES[kind], party_id)
             if not row.get("is_reversed") and not (kind == "payment" and row.get("purchase_bill_id"))]          # a payment that names its bill gave it all of itself
    found = [c for c in found if c["left"] > 0]
    units = _units(db, {c["currency"] for c in found})
    return sorted(({**c, "minor_unit": units[c["currency"]]} for c in found), key=lambda c: (c["date"], str(c["number"])))


def _applied_rows(db: Any, firm_id: str, side: Side, ids: list[str]) -> list[dict]:
    """The applications of these credits made later and still standing."""
    if side.kind == "payment":
        rows = fetch_all_in(lambda: db.table("purchase_payment_allocations").select("id, purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, taken_back_on, is_voided"),
                            "purchase_payment_id", ids, label="party_refund.payment_applications")
    elif side.kind == "receipt":
        rows = fetch_all_in(lambda: db.table("receipt_allocations").select("id, receipt_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, taken_back_on, is_voided"),
                            "receipt_id", ids, label="party_refund.receipt_applications")
    elif side.kind == "credit_note":
        rows = fetch_all_in(lambda: privileged_for(db).table("credit_note_allocations").select("id, credit_note_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, taken_back_on")
                            .eq("firm_id", firm_id), "credit_note_id", ids, label="party_refund.credit_note_applications")
    else:
        rows = fetch_all_in(lambda: privileged_for(db).table("debit_note_allocations").select("id, debit_note_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, taken_back_on")
                            .eq("firm_id", firm_id), "debit_note_id", ids, label="party_refund.debit_note_applications")
    return [r for r in rows if r.get("applied_on") and not r.get("taken_back_on") and not r.get("is_voided")]


def _all_of_theirs(db: Any, firm_id: str, client_id: str, side: Side, party_id: str) -> list[dict]:
    """Every credit of this party that was ever given, used up or not: an application of one that is used up can still be taken back."""
    if side.kind == "payment":
        return fetch_all(lambda: db.table("purchase_payments").select("id, payment_no, payment_date, txn_currency, is_reversed").eq("firm_id", firm_id)
                         .eq("client_id", client_id).eq("vendor_id", party_id).neq("txn_currency", "INR"), label="party_refund.payments_abroad")
    if side.kind == "receipt":
        return fetch_all(lambda: db.table("receipts").select("id, receipt_no, receipt_date, txn_currency, is_reversed").eq("firm_id", firm_id)
                         .eq("client_id", client_id).eq("customer_id", party_id).neq("txn_currency", "INR"), label="party_refund.receipts_abroad")
    if side.kind == "credit_note":
        return fetch_all(lambda: db.table("credit_notes").select("id, credit_note_no, credit_note_date, txn_currency, deleted_at").eq("firm_id", firm_id)
                         .eq("client_id", client_id).eq("customer_id", party_id).eq("status", "issued"), label="party_refund.all_credit_notes")
    return fetch_all(lambda: db.table("debit_notes").select("id, debit_note_no, debit_note_date, txn_currency, deleted_at").eq("firm_id", firm_id)
                     .eq("client_id", client_id).eq("vendor_id", party_id).eq("status", "issued"), label="party_refund.all_debit_notes")


def applications(db: Any, firm_id: str, client_id: str, party: str, party_id: str) -> list[dict]:
    """Each credit of this party put against a document after it was given, with what can be taken back, the newest first."""
    out: list[dict] = []
    for kind in KINDS[party]:
        side = SIDES[kind]
        given = {str(r["id"]): r for r in _all_of_theirs(db, firm_id, client_id, side, party_id) if not r.get("is_reversed") and not r.get("deleted_at")}
        rows = _applied_rows(db, firm_id, side, sorted(given)) if given else []
        for r in rows:
            credit = given[str(r[side.paid_fk])]
            currency = str(credit.get("txn_currency") or "INR").upper()
            out.append({"kind": kind, "allocation_id": r["id"], "number": credit.get(side.paid_no), "document_id": r[side.document_fk], "applied_on": str(r["applied_on"])[:10],
                        "currency": currency, "amount": int(r["allocated_paise"] if currency == "INR" else r.get("allocated_txn") or 0)})
    names = _document_numbers(db, firm_id, client_id, party, sorted({str(o["document_id"]) for o in out}))
    units = _units(db, {o["currency"] for o in out})
    return sorted(({**o, "document_no": names.get(str(o["document_id"]), "(no number)"), "minor_unit": units[o["currency"]]} for o in out), key=lambda o: o["applied_on"], reverse=True)


def _document_numbers(db: Any, firm_id: str, client_id: str, party: str, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    if party == CUSTOMER:
        rows = fetch_all_in(lambda: db.table("client_sales_invoices").select("id, invoice_no").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids, label="party_refund.invoice_nos")
        return {str(r["id"]): r.get("invoice_no") or "(no number)" for r in rows}
    rows = fetch_all_in(lambda: db.table("purchase_bills").select("id, bill_no, our_reference").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids, label="party_refund.bill_nos")
    return {str(r["id"]): r.get("bill_no") or r.get("our_reference") or "(no number)" for r in rows}


def refunds(db: Any, firm_id: str, client_id: str, party: str, party_id: str) -> list[dict]:
    """The refunds of this party that stand, the newest first."""
    rows = fetch_all(lambda: privileged_for(db).table("party_refunds").select("id, refund_no, refund_date, txn_currency, txn_amount, amount_paise, reference_no, journal_entry_id, is_reversed")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq(_party_column(party), party_id).eq("is_reversed", False), label="party_refund.refunds")
    units = _units(db, {str(r["txn_currency"]).upper() for r in rows})
    return sorted(({"id": r["id"], "number": r["refund_no"], "date": str(r["refund_date"])[:10], "currency": str(r["txn_currency"]).upper(), "minor_unit": units[str(r["txn_currency"]).upper()],
                    "amount": int(r["txn_amount"]), "rupees_paise": int(r["amount_paise"]), "reference_no": r.get("reference_no"), "journal_entry_id": r.get("journal_entry_id")}
                   for r in rows), key=lambda r: (r["date"], r["number"]), reverse=True)


def held(db: Any, firm_id: str, client_id: str, party: str, party_id: str) -> dict:
    """The whole answer for a screen: what is left, what was put where, and what was paid back."""
    left = credits_held(db, firm_id, client_id, party, party_id)
    return {"credits": left, "left_paise": sum(c["carried_paise"] for c in left), "applications": applications(db, firm_id, client_id, party, party_id),
            "refunds": refunds(db, firm_id, client_id, party, party_id)}


# ── paying it back ──────────────────────────────────────────────────────────

def _asked(party: str, credits: Sequence[Mapping]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    for c in credits:
        if c["kind"] not in KINDS[party] or int(c.get("amount") or 0) <= 0:
            raise HTTPException(status_code=422, detail=f"Say how much of each credit is paid back, above nil. {UNCHANGED}")
        key = (str(c["kind"]), str(c["credit_id"]))
        out[key] = out.get(key, 0) + int(c["amount"])
    if not out:
        raise HTTPException(status_code=422, detail=f"Say which credit is paid back, and how much of it. {UNCHANGED}")
    return out


def _refuse_an_advance_that_bore_gst(db: Any, firm_id: str, row: Mapping, number: str) -> None:
    """Tax on an advance for services is due when the money comes in (CGST Act s.13(2)). Giving the money back is a refund voucher (s.31(3)(e)), which the product issues when the receipt
    is reversed; how a part of one paid back is shown in the return is in no text read here, so it is refused and not guessed."""
    if row.get("gst_rate_bps") is not None and gst_advance_service.advance_tax_applicable(db, firm_id, row["client_id"]):
        raise HTTPException(status_code=422, detail=(
            f"GST was due on {number} when it came in, as an advance for services (CGST Act section 13(2)), so paying it back needs a refund voucher (section 31(3)(e)). Reverse the receipt "
            f"under Receipts, which prepares one. {UNCHANGED}"))


def _day(day: Optional[str], rows: Sequence[tuple[Side, Mapping]]) -> str:
    on = str(day or ist_today())[:10]
    if on > str(ist_today()):
        raise HTTPException(status_code=422, detail=f"Money cannot have been paid back on {day_text(on)}, which has not come yet. {UNCHANGED}")
    for side, row in rows:
        if on < str(row[side.paid_on])[:10]:
            raise HTTPException(status_code=422, detail=f"{row.get(side.paid_no) or 'One of these'} is dated {day_text(row[side.paid_on])}, so it cannot be paid back on {day_text(on)}. {UNCHANGED}")
    return on


def plan(db: Any, firm_id: str, client_id: str, party: str, party_id: str, credits: Sequence[Mapping], *, refund_date: Optional[str], rupees_paise: Optional[int]) -> dict:
    """What paying these back would do, worked out by what does it. Writes nothing. `rupees_paise` is what the bank moved, asked for a credit in a foreign currency."""
    rows, lines = [], []
    for (kind, credit_id), amount in _asked(party, credits).items():
        side = SIDES[kind]
        row = paid_row(db, firm_id, side, credit_id)
        if not row or str(row.get("client_id")) != str(client_id) or str(row.get(_party_column(party))) != str(party_id):
            raise HTTPException(status_code=404, detail=f"{side.what.capitalize()} not found")
        credit = _credit(db, side, row)
        if row.get("is_reversed") or credit["left"] <= 0:
            raise HTTPException(status_code=422, detail=f"Nothing is left of {credit['number']} to pay back. {UNCHANGED}")
        if kind == "receipt":
            _refuse_an_advance_that_bore_gst(db, firm_id, row, str(credit["number"]))
        rows.append((side, row))
        lines.append({**credit, "amount": amount})
    currencies = {ln["currency"] for ln in lines}
    if len(currencies) > 1:
        raise HTTPException(status_code=422, detail=f"These are in different currencies ({', '.join(sorted(currencies))}). Pay them back one currency at a time. {UNCHANGED}")
    currency = currencies.pop()
    minor = _units(db, {currency})[currency]
    for ln in lines:
        if ln["amount"] > ln["left"]:
            raise HTTPException(status_code=422, detail=(f"{amount_text(ln['left'], currency, minor)} is left of {ln['number']}, less than {amount_text(ln['amount'], currency, minor)}. {UNCHANGED}"))
        ln["gives_paise"] = shares(ln["carried_paise"], ln["left"], [ln["amount"]])[0]
    total, carried = sum(ln["amount"] for ln in lines), sum(ln["gives_paise"] for ln in lines)
    if currency == "INR":
        if rupees_paise is not None and int(rupees_paise) != total:
            raise HTTPException(status_code=422, detail=f"These add up to {rupee_text(total)} and the bank moved {rupee_text(int(rupees_paise))}. {UNCHANGED}")
        money, rate = total, "1"
    else:
        if not rupees_paise or int(rupees_paise) <= 0:
            raise HTTPException(status_code=422, detail=f"Say how many rupees the bank moved for {amount_text(total, currency, minor)}. {UNCHANGED}")
        money, rate = int(rupees_paise), str(rate_the_bank_gave(int(rupees_paise), total, minor))
    gain = carried - money if party == CUSTOMER else money - carried
    return {"party": party, "refund_date": _day(refund_date, rows), "currency": currency, "minor_unit": minor, "amount": total, "carried_paise": carried, "rupees_paise": money,
            "exchange_rate": rate, "difference_paise": gain, "credits": lines}


def said(planned: Mapping) -> dict:
    """The plan as a screen shows it. A gain is above nil."""
    gain, currency = int(planned["difference_paise"]), planned["currency"]
    way = "goes back to the customer" if planned["party"] == CUSTOMER else "comes back from the supplier"
    if currency == "INR":
        words = f"{rupee_text(planned['rupees_paise'])} {way}."
    else:
        words = (f"{amount_text(planned['amount'], currency, planned['minor_unit'])} {way}, for {rupee_text(planned['rupees_paise'])}, at {planned['exchange_rate']}. It is carried at "
                 f"{rupee_text(planned['carried_paise'])}. " + (f"The {rupee_text(abs(gain))} between them is an exchange {'gain' if gain > 0 else 'loss'} on {day_text(planned['refund_date'])}."
                                                                if gain else "There is no exchange difference."))
    return {k: planned[k] for k in ("refund_date", "currency", "minor_unit", "amount", "carried_paise", "rupees_paise", "exchange_rate", "difference_paise")} | {"why": words}


def _entry(db: Any, firm_id: str, client_id: str, party_id: str, planned: Mapping, refund: Mapping, actor_id: Optional[str]) -> tuple[dict, list[dict]]:
    """Dr what the customer is owed / Cr the bank, or Dr the bank / Cr what the supplier owes, each credit on a line of its own that names the party, and the exchange difference."""
    from services.phase2_journal_service import phase2_journal_service as K
    to_a_customer, currency = planned["party"] == CUSTOMER, planned["currency"]
    control, key = ("%Trade Receivable%", "ar") if to_a_customer else ("%Trade Payable%", "ap")
    account = K._find_account(db, firm_id, client_id, control, system_key=key)
    bank = resolve_payment_account(db, firm_id=firm_id, client_id=client_id, bank_account_id=refund.get("bank_account_id"), payment_mode=refund.get("payment_mode"),
                                   find_account=K._find_account).account_id
    abroad = {} if currency == "INR" else {"txn_currency": currency, "base_currency": "INR", "exchange_rate": planned["exchange_rate"], "rate_source": "bank", "rate_type": "booking",
                                           "rate_date": planned["refund_date"]}

    def line(account_id: str, debit: bool, paise: int, minor: int, narration: str, **names: Any) -> dict:
        return {"account_id": account_id, "debit_paise": paise if debit else 0, "credit_paise": 0 if debit else paise, "narration": narration, **names, **abroad,
                **({"txn_debit": minor if debit else 0, "txn_credit": 0 if debit else minor} if abroad else {})}
    lines = [line(account, to_a_customer, ln["gives_paise"], ln["amount"], f"Refund of {SIDES[ln['kind']].what} {ln['number']}", **{_party_column(planned["party"]): party_id})
             for ln in planned["credits"]]
    lines.append(line(bank, not to_a_customer, planned["rupees_paise"], planned["amount"], "Money sent back" if to_a_customer else "Money received back"))
    gain = int(planned["difference_paise"])
    if gain:
        exchange = K._find_account(db, firm_id, client_id, "%Foreign Exchange%", system_key="fx_realized")
        lines.append(line(exchange, gain < 0, abs(gain), 0, f"Realised exchange {'gain' if gain > 0 else 'loss'}"))
    return {"firm_id": firm_id, "client_id": client_id, "entry_date": planned["refund_date"], "reference_no": refund["refund_no"],
            "narration": f"Refund {refund['refund_no']} of {', '.join(str(ln['number']) for ln in planned['credits'])}", "entry_type": "Payment" if to_a_customer else "Receipt",
            "is_posted": True, "status": "posted", "created_by": actor_id, "posted_by": actor_id, "source_type": JS.PARTY_REFUND, "source_id": refund["id"]}, lines


def _in_words(failed: Exception) -> Optional[HTTPException]:
    """A refusal of the database's, as a person is told it. None: it is something else, raised as it is."""
    from core.exceptions import _sqlstate
    closed = period_lock_service.closure_sentence_in(failed)
    if closed:
        return HTTPException(status_code=422, detail=closed)
    if _moved(failed):
        return HTTPException(status_code=409, detail=MOVED)
    if _sqlstate(failed) == "55000":
        return HTTPException(status_code=409, detail=f"This has been undone already, or what it settled has changed since, so there is nothing to undo here. {UNCHANGED}")
    return None


def refund(db: Any, firm_id: str, client_id: str, party: str, party_id: str, credits: Sequence[Mapping], *, refund_date: Optional[str], rupees_paise: Optional[int],
           payment_mode: str, bank_account_id: Optional[str], reference_no: Optional[str], notes: Optional[str], actor: Mapping, row_id: Optional[str] = None) -> dict:
    """Pay these back. Asked again from a fresh read where somebody else moved a figure, or took the number, between the read and the lock."""
    attempt = 0
    while True:
        attempt += 1
        planned = plan(db, firm_id, client_id, party, party_id, credits, refund_date=refund_date, rupees_paise=rupees_paise)
        period_validation_service.validate_posting_date(firm_id or "", planned["refund_date"])
        prefix = f"RFND-{fy_code(planned['refund_date'])}-"
        row = {"id": row_id or str(uuid.uuid4()), "refund_no": f"{prefix}{next_sequence(privileged_for(db), 'party_refunds', prefix, firm_id=firm_id, client_id=client_id):04d}",
               "firm_id": firm_id, "client_id": client_id, _party_column(party): party_id, "refund_date": planned["refund_date"], "txn_currency": planned["currency"],
               "exchange_rate": planned["exchange_rate"], "txn_amount": planned["amount"], "amount_paise": planned["rupees_paise"], "payment_mode": payment_mode,
               "bank_account_id": bank_account_id, "reference_no": reference_no, "notes": notes, "created_by": actor.get("id"),
               "credits": [{"kind": ln["kind"], "id": ln["id"], "txn": ln["amount"], "carried_paise": ln["gives_paise"], "expect_left_txn": ln["left"],
                            "expect_carried_paise": ln["carried_paise"]} for ln in planned["credits"]]}
        entry, lines = _entry(db, firm_id, client_id, party_id, planned, row, actor.get("id"))
        try:
            done = ledger_rpc(db, "refund_party_credit_atomic", {"p_refund": row, "p_journal_entry": entry, "p_journal_lines": lines}, firm_id=firm_id, client_id=client_id).execute().data or {}
            break
        except Exception as failed:                               # noqa: BLE001 — each known refusal is said in words; anything else is raised as it is
            if (_moved(failed) or is_unique_violation(failed)) and attempt < ATTEMPTS:
                continue
            words = _in_words(failed)
            if words:
                raise words from failed
            raise
    answer = said(planned) | {"id": row["id"], "refund_no": row["refund_no"], "journal_entry_id": done.get("journal_entry_id")}
    log_event(firm_id, "party_refund", row["id"], "create", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              new_data={"refund_no": row["refund_no"], "refund_date": row["refund_date"], "currency": row["txn_currency"], "amount": row["txn_amount"], "amount_paise": row["amount_paise"],
                        "credits": [{"kind": ln["kind"], "number": ln["number"], "amount": ln["amount"]} for ln in planned["credits"]]})
    return answer


# ── undoing ─────────────────────────────────────────────────────────────────

def refund_row(db: Any, firm_id: str, refund_id: str) -> Optional[dict]:
    rows = privileged_for(db).table("party_refunds").select("*").eq("id", refund_id).eq("firm_id", firm_id).limit(1).execute().data or []
    return rows[0] if rows else None


def _mirror(db: Any, firm_id: str, entry_id: str, day: str, narration: str, actor_id: Optional[str]) -> tuple[dict, list[dict]]:
    """The entry that undoes this one, as `phase2_journal_service.reverse_entry` builds one, for a function that posts it with everything else."""
    from services.phase2_journal_service import phase2_journal_service
    return phase2_journal_service.mirror_of(db, firm_id, entry_id, day, narration=narration, created_by=actor_id)


def undo_refund(db: Any, firm_id: str, refund_id: str, actor: Mapping, *, on: Optional[str] = None) -> dict:
    """Undo a refund: the credit has its money again, and the entry is reversed."""
    row = refund_row(db, firm_id, refund_id)
    if not row:
        raise HTTPException(status_code=404, detail="Refund not found")
    if row.get("is_reversed"):
        raise HTTPException(status_code=409, detail=f"Refund {row['refund_no']} has been undone already. {UNCHANGED}")
    day = on or reversal_day(firm_id, str(row["refund_date"])[:10])
    entry, lines = _mirror(db, firm_id, row["journal_entry_id"], day, f"Refund {row['refund_no']} undone", actor.get("id"))
    try:
        done = ledger_rpc(db, "reverse_party_refund_atomic", {
            "p_undo": {"id": refund_id, "firm_id": firm_id, "client_id": row["client_id"], "reversed_on": day, "created_by": actor.get("id")},
            "p_journal_entry": entry, "p_journal_lines": lines}, firm_id=firm_id, client_id=row["client_id"]).execute().data or {}
    except Exception as failed:                                   # noqa: BLE001
        words = _in_words(failed)
        if words:
            raise words from failed
        raise
    log_event(firm_id, "party_refund", refund_id, "reverse", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              old_data={"refund_no": row["refund_no"], "is_reversed": False}, new_data={"is_reversed": True, "reversed_on": day, "reversal_entry_id": done.get("journal_entry_id")})
    return {"id": refund_id, "refund_no": row["refund_no"], "reversed_on": day, "reversal_journal_id": done.get("journal_entry_id")}


def application(db: Any, firm_id: str, kind: str, allocation_id: str) -> Optional[tuple[dict, dict]]:
    """(the application, the credit it is of), of this firm."""
    if kind == "payment":
        found = db.table("purchase_payment_allocations").select("*").eq("id", allocation_id).limit(1).execute().data
    elif kind == "receipt":
        found = db.table("receipt_allocations").select("*").eq("id", allocation_id).limit(1).execute().data
    elif kind == "credit_note":
        found = privileged_for(db).table("credit_note_allocations").select("*").eq("id", allocation_id).eq("firm_id", firm_id).limit(1).execute().data
    else:
        found = privileged_for(db).table("debit_note_allocations").select("*").eq("id", allocation_id).eq("firm_id", firm_id).limit(1).execute().data
    if not found:
        return None
    credit = paid_row(db, firm_id, SIDES[kind], str(found[0][SIDES[kind].paid_fk]))
    return (found[0], credit) if credit else None


def _undoing_the_difference(db: Any, firm_id: str, side: Side, credit: Mapping, applied: Mapping, day: str, number: str, actor_id: Optional[str]) -> tuple[Optional[dict], list[dict]]:
    from services.phase2_journal_service import phase2_journal_service as K
    booked, carried = int(applied["allocated_paise"]), int(applied["advance_paise"])
    gain = (booked - carried) if side.on_a_bill else (carried - booked)
    if not gain:
        return None, []
    client_id = credit["client_id"]
    control = K._find_account(db, firm_id, client_id, side.control[0], system_key=side.control[1])
    exchange = K._find_account(db, firm_id, client_id, "%Foreign Exchange%", system_key="fx_realized")
    words, paid_no = f"{number} no longer settled by {side.called} {credit.get(side.paid_no) or ''}".strip(), credit.get(side.paid_no) or str(credit["id"])[:8]
    lines = [{"account_id": exchange, "debit_paise": max(gain, 0), "credit_paise": max(-gain, 0), "narration": f"Exchange difference undone: {words}"},
             {"account_id": control, "debit_paise": max(-gain, 0), "credit_paise": max(gain, 0), "narration": f"Exchange difference undone: {words}"}]
    return {"firm_id": firm_id, "client_id": client_id, "entry_date": day, "reference_no": f"{paid_no}/FXU-{str(applied['id'])[:8]}", "narration": f"Exchange difference undone: {words}",
            "entry_type": "Journal", "is_posted": True, "status": "posted", "created_by": actor_id, "posted_by": actor_id, "source_type": side.source_type, "source_id": credit["id"]}, lines


def take_back(db: Any, firm_id: str, kind: str, allocation_id: str, actor: Mapping) -> dict:
    """Take a credit off the document it was put against: the document is open by that much again, and the credit has it to give."""
    side, found = SIDES[kind], application(db, firm_id, kind, allocation_id)
    if not found:
        raise HTTPException(status_code=404, detail="That application was not found")
    applied, credit = found
    number = credit.get(side.paid_no) or f"This {side.what}"
    if not applied.get("applied_on"):
        raise HTTPException(status_code=422, detail=(
            f"{number} was recorded against that document from the start, so it is not taken back here: "
            + ("the note itself says what it corrects. " if side.is_a_note else "allocate it again from its own row in the list. ") + UNCHANGED))
    if applied.get("taken_back_on") or applied.get("is_voided") or credit.get("is_reversed"):
        raise HTTPException(status_code=409, detail=f"This has been undone already. {UNCHANGED}")
    client_id, on = credit["client_id"], str(applied["applied_on"])[:10]
    day = reversal_day(firm_id, on)
    if kind == "receipt":
        # An advance for services that bore tax was adjusted in the return of the period it was applied in (GSTR-1 Table 11B).
        from services import receipt_service
        receipt_service._assert_open_where_a_receipt_feeds_a_return(db, firm_id, client_id, on)
    document_no = _document_numbers(db, firm_id, client_id, SUPPLIER if side.on_a_bill else CUSTOMER, [str(applied[side.document_fk])]).get(str(applied[side.document_fk]), "the document")
    entry, lines = _undoing_the_difference(db, firm_id, side, credit, applied, day, document_no, actor.get("id"))
    try:
        done = ledger_rpc(db, "take_back_application_atomic", {
            "p_undo": {"kind": kind, "allocation_id": allocation_id, "firm_id": firm_id, "client_id": client_id, "taken_back_on": day, "created_by": actor.get("id")},
            "p_journal_entry": entry, "p_journal_lines": lines}, firm_id=firm_id, client_id=client_id).execute().data or {}
    except Exception as failed:                                   # noqa: BLE001
        words = _in_words(failed)
        if words:
            raise words from failed
        raise
    log_event(firm_id, side.source_type, str(credit["id"]), "take_back_application", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              old_data={"applied_on": on, "document_no": document_no, "allocated_paise": applied["allocated_paise"]},
              new_data={"taken_back_on": day, "journal_entry_id": done.get("journal_entry_id")})
    return {"allocation_id": allocation_id, "number": number, "document_no": document_no, "taken_back_on": day, "journal_entry_id": done.get("journal_entry_id")}
