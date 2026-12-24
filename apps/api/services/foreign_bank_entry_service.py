"""Record one transaction on a foreign-currency bank account, at the day's rate (POST-A-617). The rule is `domain/banking/foreign_entry.py`.

WHY ONE AT A TIME. A statement of a foreign account cannot be uploaded: its lines hold an amount in dollars and no rate, and the posting of a
statement line writes rupees. Until lines carry a currency and a rate, a CA records what moved here, with the rate, and the account's ledger,
its foreign balance and the period-end revaluation are right.

A CUSTOMER'S RECEIPT AND A SUPPLIER'S PAYMENT ARE NOT RECORDED HERE. Each settles documents at their own booked rates and books the realised
difference (`receipt_service.create_foreign_receipt`, `purchase_payment_service`), and this would leave the document owed. So the control
accounts are refused, and the refusal says where to go.

GST is not separated here, and the screen says so: the return reads the GST of a bank charge off a statement line, and there is none.
"""
from __future__ import annotations

import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Mapping

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain.accounting import journal_source
from domain.banking import foreign_entry as rule
from domain.banking.account_category import category_for_account
from domain.day_text import day_text
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service
from services.receipt_service import _foreign_receipt_minor_unit, _foreign_receipt_rate

NO_GST_NOTE = "No GST is separated on an entry recorded here, so no credit for it reaches GSTR-3B."


def _account(db, firm_id: str, bank_account_id: str) -> dict:
    rows = (privileged_for(db).table("bank_accounts").select("id, client_id, currency, coa_account_id, bank_name, is_active")
            .eq("id", bank_account_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    row = rows[0]
    if (row.get("currency") or "INR").upper() == "INR":
        raise HTTPException(status_code=422, detail="This account is in rupees. Upload its statement, or pass its lines under Entries.")
    if not row.get("coa_account_id"):
        raise HTTPException(status_code=422, detail="This account is not linked to a ledger, so nothing can be posted to it. Link one first.")
    return row


def _is_a_gst_ledger(ledger: Mapping) -> bool:
    if ledger.get("account_type") not in ("Asset", "Liability"):
        return False
    return str(ledger.get("system_account_key") or "").startswith("gst") or bool(
        re.search(r"\b(GST|CGST|SGST|IGST|UTGST)\b", str(ledger.get("account_name") or ""), re.IGNORECASE))


def _counter(db, firm_id: str, client_id: str, account_id: str, account: Mapping, *, is_credit: bool) -> tuple[bool, bool]:
    """(the other side is a rupee bank or cash account, the other side is a bank account in the same currency), refusing what cannot be it."""
    rows = (db.table("chart_of_accounts").select("id, client_id, is_active, account_name, account_type, account_subtype, system_account_key")
            .eq("id", account_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    ledger = rows[0] if rows else None
    if not ledger or ledger.get("client_id") not in (None, client_id):
        raise HTTPException(status_code=422, detail="The other side is not a ledger of this client.")
    if ledger.get("is_active") is False:
        raise HTTPException(status_code=422, detail="The other side is an archived ledger and cannot be posted to.")
    if _is_a_gst_ledger(ledger):
        raise HTTPException(status_code=422, detail=(
            f"{ledger.get('account_name')} is a GST ledger. An entry here carries no GST and reaches no return, so record it as a journal, which "
            "asks whether the return for that month is filed."))
    if str(account_id) == str(account["coa_account_id"]):
        raise HTTPException(status_code=422, detail="The other side is this same account. Choose what the money was for, or where it went.")
    banks = (privileged_for(db).table("bank_accounts").select("id, currency").eq("firm_id", firm_id).eq("client_id", client_id)
             .eq("coa_account_id", account_id).limit(1).execute().data) or []
    if banks:
        other = (banks[0].get("currency") or "INR").upper()
        if other == "INR":
            return True, False
        if other == str(account["currency"]).upper():
            return False, True
        raise HTTPException(status_code=422, detail=(
            f"The other side is held in {other}. Moving money between two foreign currencies is recorded in two steps, through a rupee "
            "account or a clearing ledger, because each side has its own rate."))
    derived = category_for_account(ledger, is_credit=is_credit)
    if derived.category == "Transfer":
        return True, False
    if derived.category in ("Customer Payment", "Vendor Payment"):
        screen = "Sales, Receipts" if derived.category == "Customer Payment" else "Purchases, Payments"
        raise HTTPException(status_code=422, detail=(
            f"{ledger.get('account_name')} is settled against documents. Record this on {screen}, which takes the currency and the rate, "
            "clears the invoices or bills and books the exchange difference."))
    return False, False


def _prepare(db, firm_id: str, bank_account_id: str, data: Mapping[str, Any]) -> dict:
    account = _account(db, firm_id, bank_account_id)
    client_id, currency = account["client_id"], str(account["currency"]).upper()
    day = date.fromisoformat(str(data["entry_date"])[:10])
    if day > ist_today():
        raise HTTPException(status_code=422, detail=f"{day_text(day)} has not come yet.")
    into = data["direction"] == rule.IN
    minor = _foreign_receipt_minor_unit(db, firm_id, client_id, currency)
    rupee_side, same_currency = _counter(db, firm_id, client_id, data["counter_account_id"], account, is_credit=into)
    rupees = data.get("rupees_paise")
    if rupee_side and not rupees:
        raise HTTPException(status_code=422, detail=(
            f"Give the rupees that {'left' if into else 'reached'} the other account. The bank converted at its own rate, and the difference "
            "from the day's rate is booked as an exchange gain or loss."))
    if rupees and not rupee_side:
        raise HTTPException(status_code=422, detail="Rupees are given only where the other side is a rupee bank or cash account.")
    rate, source, typed = _foreign_receipt_rate(phase2_journal_service, db, {"exchange_rate": data.get("exchange_rate"),
                                                                            "receipt_date": day.isoformat()}, currency)
    try:
        entry = rule.work_out(direction=data["direction"], amount_minor=int(data["amount_minor"]), minor_unit=minor, rate=Decimal(rate),
                              rupees_paise=int(rupees) if rupee_side else None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fx_id = None
    if entry.difference_paise:
        fx_id = phase2_journal_service._find_account(db, firm_id, client_id, "%Foreign Exchange%", system_key="fx_realized")
    built = rule.lines(entry, currency=currency, bank_id=account["coa_account_id"], counter_id=data["counter_account_id"], fx_id=fx_id,
                       same_currency=same_currency)
    return {"account": account, "client_id": client_id, "currency": currency, "minor_unit": minor, "day": day, "entry": entry,
            "lines": built, "rate_source": source, "rate_typed": typed, "contra": rupee_side or same_currency, "into": into}


def _shown(db, firm_id: str, prepared: Mapping) -> dict:
    from services.bank_posting_service import bank_posting_service
    e = prepared["entry"]
    return {"currency": prepared["currency"], "minor_unit": prepared["minor_unit"], "amount_minor": e.amount_minor, "rate": str(e.rate),
            "rate_source": prepared["rate_source"], "base_paise": e.base_paise, "rupees_paise": e.rupees_paise,
            "difference_paise": e.difference_paise, "entry_date": prepared["day"].isoformat(),
            "lines": [{"account_id": l["account_id"], "account_name": bank_posting_service._account_name(db, firm_id, l["account_id"]),
                       "debit_paise": l["debit_paise"], "credit_paise": l["credit_paise"]} for l in prepared["lines"]],
            "notes": [rule.BALANCE_NOTE, NO_GST_NOTE]}


def preview(db, firm_id: str, bank_account_id: str, data: Mapping[str, Any]) -> dict:
    """What recording it would post, writing nothing."""
    return _shown(db, firm_id, _prepare(db, firm_id, bank_account_id, data))


def record(db, firm_id: str, bank_account_id: str, data: Mapping[str, Any], *, actor: Mapping[str, Any]) -> dict:
    from domain.currency.policy import resolve_currency_policy
    day = date.fromisoformat(str(data["entry_date"])[:10])
    period_validation_service.validate_posting_date(firm_id or "", day.isoformat())
    p = _prepare(db, firm_id, bank_account_id, data)
    firm = (db.table("firms").select("multi_currency_entitled").eq("id", firm_id).limit(1).execute().data or [None])[0]
    client = (db.table("clients").select("functional_currency, multi_currency_enabled").eq("id", p["client_id"]).eq("firm_id", firm_id)
              .limit(1).execute().data or [None])[0]
    words = " ".join(str(data.get("narration") or "").split())
    entry_id = phase2_journal_service._create_journal(
        db, firm_id=firm_id, client_id=p["client_id"], entry_date=day.isoformat(), reference_no=f"FXBANK-{uuid.uuid4().hex[:12].upper()}",
        narration=words or f"{p['currency']} account: {'received' if p['into'] else 'paid'}",
        entry_type="Contra" if p["contra"] else ("Receipt" if p["into"] else "Payment"), lines=p["lines"], is_posted=True,
        source_type=journal_source.FOREIGN_BANK_ENTRY, created_by=actor.get("id"),
        txn_currency=p["currency"], exchange_rate=p["entry"].rate, rate_source=p["rate_source"], rate_type="booking", rate_date=day.isoformat(),
        rate_selected_by=actor.get("id"), rate_overridden=bool(p["rate_typed"]), currency_policy=resolve_currency_policy(firm, client))
    return {**_shown(db, firm_id, p), "journal_entry_id": entry_id, "client_id": p["client_id"]}
