"""A DEFERRED CUSTOMS DUTY PAID, AND A REFUND OF DUTY CLAIMED AND RECEIVED (POST-B-198).

The rules are `domain/gst/customs_deferral.py` and `domain/gst/customs_refund.py`; this file fetches, posts and stores.

THE PAYMENT OF A DEFERRED DUTY, in one entry on the day it is paid:

    Dr <the account the duty was owed in>        the whole assessment
    Dr <the interest account>                    what Customs charged for paying late, if anything
    Dr the input ledgers of the tax              it becomes credit now (CGST Act s.16(2)(c))
        Cr <the bank>                            the assessment and the interest
        Cr <the account the tax waited in>       the same tax

THE REFUND, on the day the money is received:

    Dr <the bank>                                the refund and the interest on it
        Cr <the account the duty was posted to>  the refund
        Cr <the income account>                  the interest under s.27A

Neither is transmitted anywhere. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.ist_clock import ist_today
from domain.accounting import journal_source
from domain.day_text import day_text
from domain.gst import bill_of_entry as boe
from domain.gst import customs_deferral, customs_refund
from services import bill_of_entry_service, period_lock_service
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service as pjs


def _leg(account_id, narration: str, *, debit: int = 0, credit: int = 0) -> dict:
    return {"account_id": account_id, "debit_paise": debit, "credit_paise": credit, "narration": narration}


def _refuse(problems: list[str]) -> None:
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))


def _port(row: dict) -> str:
    return f"-{row['port_code']}" if row.get("port_code") else ""


def pay(db, firm_id: str, be_id: str, *, client_id: str, paid_on: date, paid_from_account_id: Optional[str], interest_paise: int = 0,
        interest_account_id: Optional[str] = None, reference: Optional[str] = None, actor_id: Optional[str] = None) -> dict:
    """Record the day a deferred duty was paid. The tax on the document becomes credit in the books and in the return of that day."""
    row = bill_of_entry_service.get(db, firm_id, be_id, client_id=client_id)
    _refuse(customs_deferral.pay_problems(row, paid_on=paid_on, interest_paise=interest_paise, paid_from_account_id=paid_from_account_id, interest_account_id=interest_account_id))
    day = paid_on.isoformat()
    period_validation_service.validate_posting_date(firm_id, day)
    # The credit joins the GSTR-3B of this day, so a return already filed for it closes the door as it does for any document that feeds one.
    period_lock_service.assert_open(db, firm_id, client_id, day, only_in_gstr3b=True)

    a, number = boe.assessment_of(row), row.get("be_number")
    waiting = a.creditable_igst_paise + a.creditable_cess_paise
    lines = [_leg(row.get("payment_account_id"), f"Customs duty owed on Bill of Entry {number}", debit=a.total_paise)]
    if interest_paise:
        lines.append(_leg(interest_account_id, f"Interest on late customs duty, Bill of Entry {number}", debit=interest_paise))
    lines += bill_of_entry_service.credit_legs(pjs, db, firm_id, client_id, row, a)
    lines.append(_leg(paid_from_account_id, f"Paid to customs on Bill of Entry {number}", credit=a.total_paise + interest_paise))
    if waiting:
        lines.append(_leg(row.get("tax_waiting_account_id"), f"Tax on Bill of Entry {number} is credit now", credit=waiting))
    journal_id = pjs._create_journal(
        db, firm_id, client_id, day, reference_no=f"BOE-{number}{_port(row)}-DUTY", narration=f"Deferred duty on Bill of Entry {number} paid on {day_text(paid_on)}",
        entry_type="Payment", lines=lines, source_type=journal_source.BILL_OF_ENTRY, source_id=be_id, created_by=actor_id,
        must_match=f"the duty on Bill of Entry {number}")
    updated = db.table("bills_of_entry").update({
        "duty_paid_on": day, "duty_paid_from_account_id": paid_from_account_id, "duty_interest_paise": interest_paise,
        "duty_interest_account_id": interest_account_id if interest_paise else None, "duty_payment_reference": reference, "duty_payment_journal_id": journal_id,
    }).eq("id", be_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []
    return updated[0] if updated else {**row, "duty_paid_on": day, "duty_payment_journal_id": journal_id}


def refunds_of(db, firm_id: str, client_id: str, be_ids: list[str]) -> dict[str, list[dict]]:
    """Every claim on these documents, oldest first, each with what the CA should know about it."""
    out: dict[str, list[dict]] = {}
    if not be_ids:
        return out
    for r in fetch_all(
            lambda: db.table("customs_duty_refunds").select(
                "id, bill_of_entry_id, applied_on, application_reference, amount_paise, basis, basis_date, reason, passed_on, decided_on, received_on, "
                "received_paise, to_the_fund_paise, interest_paise, received_in_account_id, credit_account_id, interest_account_id, journal_entry_id, created_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("bill_of_entry_id", be_ids),
            key="id", label="customs_duty_refunds"):
        out.setdefault(str(r["bill_of_entry_id"]), []).append(r)
    for claims in out.values():
        claims.sort(key=lambda r: (str(r.get("applied_on")), str(r["id"])))
    return out


def paid_day(row: dict) -> Optional[date]:
    """The day the duty was paid: before clearance on an ordinary document, so its own date; the recorded day on a deferred one; None on a draft."""
    if row.get("status") != "posted":
        return None
    return customs_deferral.credit_day(row)


def refund_position(row: dict, claims: list[dict], *, today: Optional[date] = None) -> dict:
    """What is left to claim on this document, by when, and how each claim stands."""
    a, paid = boe.assessment_of(row), paid_day(row)
    left = customs_refund.refundable_paise(
        duty_paise=a.non_creditable_duty_paise, interest_paid_paise=int(row.get("duty_interest_paise") or 0),
        already_claimed_paise=sum(int(c["received_paise"]) + int(c["to_the_fund_paise"]) if c.get("decided_on") else int(c["amount_paise"]) for c in claims))
    before = customs_refund.apply_before("payment", paid_on=paid, stated=None)
    shown = []
    for c in claims:
        applied = date.fromisoformat(str(c["applied_on"])[:10])
        stated = date.fromisoformat(str(c["basis_date"])[:10]) if c.get("basis_date") else None
        interest_from = customs_refund.interest_from(applied)
        said = [] if c.get("decided_on") else customs_refund.notes(basis=c["basis"], applied_on=applied, paid_on=paid, stated=stated, passed_on=c.get("passed_on"))
        if not c.get("decided_on") and (today or ist_today()) >= interest_from:
            said.append(f"No refund is recorded three months after the claim. {customs_refund.INTEREST_AFTER}")
        if c.get("received_paise"):
            said.append(customs_refund.STOCK_NOTE)
        shown.append({**c, "basis_label": customs_refund.BASES[c["basis"]].label, "interest_from": interest_from.isoformat(), "notes": said, "outcome": _outcome(c)})
    return {"left_to_claim_paise": left if paid else 0, "apply_before": before.isoformat() if before else None, "claims": shown}


def _outcome(c: dict) -> str:
    if not c.get("decided_on"):
        return "Waiting for Customs"
    if c.get("received_paise"):
        return "Received"
    return "Credited to the Fund" if c.get("to_the_fund_paise") else "Refused"


def claim_refund(db, firm_id: str, be_id: str, *, client_id: str, applied_on: date, amount_paise: int, basis: str, basis_date: Optional[date], reason: str,
          passed_on: Optional[bool], reference: Optional[str], actor_id: Optional[str] = None) -> dict:
    """Record a claim made to Customs under s.27. Nothing is posted: money that may be refunded is not income until it comes."""
    row = bill_of_entry_service.get(db, firm_id, be_id, client_id=client_id)
    position = refund_position(row, refunds_of(db, firm_id, client_id, [be_id]).get(be_id, []))
    _refuse(customs_refund.claim_problems(amount_paise=amount_paise, applied_on=applied_on, basis=basis, stated=basis_date, paid_on=paid_day(row),
                                          refundable=position["left_to_claim_paise"]))
    kept = db.table("customs_duty_refunds").insert({
        "firm_id": firm_id, "client_id": client_id, "bill_of_entry_id": be_id, "applied_on": applied_on.isoformat(), "application_reference": reference,
        "amount_paise": amount_paise, "basis": basis, "basis_date": basis_date.isoformat() if basis_date and customs_refund.BASES[basis].day_label else None,
        "reason": reason, "passed_on": passed_on, "created_by": actor_id,
    }).execute().data or []
    return kept[0] if kept else {}


def _claim_of(db, firm_id: str, client_id: str, be_id: str, refund_id: str) -> dict:
    """The claim, or the 404 unless it is on THIS client's document."""
    found = next((c for c in refunds_of(db, firm_id, client_id, [be_id]).get(be_id, []) if str(c["id"]) == refund_id), None)
    if found is None:
        raise HTTPException(status_code=404, detail="Refund claim not found.")
    return found


def decide(db, firm_id: str, be_id: str, refund_id: str, *, client_id: str, decided_on: date, received_on: Optional[date], received_paise: int, to_the_fund_paise: int,
           interest_paise: int, received_in_account_id: Optional[str], credit_account_id: Optional[str], interest_account_id: Optional[str], actor_id: Optional[str] = None) -> dict:
    """Record how a claim ended. Money received is posted on the day it came; a claim refused, or paid into the Fund, posts nothing."""
    row = bill_of_entry_service.get(db, firm_id, be_id, client_id=client_id)
    c = _claim_of(db, firm_id, client_id, be_id, refund_id)
    credit_account_id = credit_account_id or row.get("duty_expense_account_id")
    _refuse(customs_refund.outcome_problems(
        c, decided_on=decided_on, received_on=received_on, received_paise=received_paise, to_the_fund_paise=to_the_fund_paise, interest_paise=interest_paise,
        received_in_account_id=received_in_account_id, credit_account_id=credit_account_id, interest_account_id=interest_account_id))
    journal_id, money = None, received_paise + interest_paise
    if money and received_on:
        day, number = received_on.isoformat(), row.get("be_number")
        period_validation_service.validate_posting_date(firm_id, day)
        lines = [_leg(received_in_account_id, f"Refund of customs duty, Bill of Entry {number}", debit=money),
                 _leg(credit_account_id, f"Customs duty refunded on Bill of Entry {number}", credit=received_paise)]
        if interest_paise:
            lines.append(_leg(interest_account_id, "Interest on a delayed refund of customs duty", credit=interest_paise))
        journal_id = pjs._create_journal(
            db, firm_id, client_id, day, reference_no=f"BOE-{number}{_port(row)}-REFUND-{refund_id[:8]}",
            narration=f"Customs duty refunded on Bill of Entry {number}", entry_type="Receipt", lines=lines,
            source_type=journal_source.BILL_OF_ENTRY, source_id=be_id, created_by=actor_id, must_match=f"the refund on Bill of Entry {number}")
    updated = db.table("customs_duty_refunds").update({
        "decided_on": decided_on.isoformat(), "received_on": received_on.isoformat() if money and received_on else None, "received_paise": received_paise,
        "to_the_fund_paise": to_the_fund_paise, "interest_paise": interest_paise, "received_in_account_id": received_in_account_id if money else None,
        "credit_account_id": credit_account_id if received_paise else None, "interest_account_id": interest_account_id if interest_paise else None,
        "journal_entry_id": journal_id, "decided_by": actor_id,
    }).eq("id", refund_id).eq("firm_id", firm_id).eq("client_id", client_id).is_("decided_on", "null").execute().data or []
    return updated[0] if updated else {**c, "journal_entry_id": journal_id}


def withdraw_claim(db, firm_id: str, be_id: str, refund_id: str, *, client_id: str) -> dict:
    """Take off a claim typed in error. One whose outcome is recorded stays."""
    c = _claim_of(db, firm_id, client_id, be_id, refund_id)
    if c.get("decided_on"):
        raise HTTPException(status_code=409, detail="The outcome of this claim is recorded, so it stays on the record.")
    db.table("customs_duty_refunds").delete().eq("id", refund_id).eq("firm_id", firm_id).eq("client_id", client_id).is_("decided_on", "null").execute()
    return c
