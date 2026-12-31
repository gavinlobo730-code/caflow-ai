"""Prepares the journal of an input-tax-credit reversal, posts it when the CA says so, and registers it (POST-B-101).

ONE STEP FOR THE CA, THREE THAT ALREADY EXISTED. The figure is the working's own (`itc_reversal_service`, `rule_37a_service`, Rule 42's
and Rule 43's), the posting is the manual journal's door (`manual_journal_service.create`, so the one kernel, the year closures and the
filed-return lock are asked as for any manual entry, and a firm that has every manual journal approved is refused in its own words), and
the classification is `itc_register_service.record_reversal`. Nothing here is a second way to do any of them.

EVERY REFUSAL COMES BEFORE THE POSTING, because a posted entry with no register row is a movement the return does not declare. If the
register write itself fails after the entry is on the books, the answer says exactly that and how to finish.

A figure is checked against what the rule reaches: a Rule 37 reversal gives back no more than the bill's own credit less what is already
given back on it, and a Rule 37A one no more than the months recorded as not filed carry. Where something is already registered for the
same bill, supplier or return, the CA has to say the new one is in addition to it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. It posts to the books on the CA's click; it files nothing.
"""
from __future__ import annotations

from datetime import date
from typing import NoReturn, Optional

from fastapi import HTTPException

from core.ist_clock import ist_today
from core.observability import capture_posting_failure
from domain.gst import itc_reversal_entry as rule
from domain.gst import tax_control_accounts
from domain.money_sentence import rupee_text
from services import itc_register_service as register

_CREDITABLE = ("igst", "cgst", "sgst", "cess")


def _refuse(message: str, status: int = 422) -> NoReturn:
    raise HTTPException(status_code=status, detail=message)


def _bill(db, firm_id: str, client_id: str, bill_id: Optional[str]) -> dict:
    if not bill_id:
        _refuse("Name the purchase bill the reversal is for.")
    rows = (db.table("purchase_bills").select(
        "id, bill_no, bill_date, igst_paise, cgst_paise, sgst_paise, cess_paise, ineligible_itc_igst_paise, ineligible_itc_cgst_paise, "
        "ineligible_itc_sgst_paise, ineligible_itc_cess_paise, deleted_at")
        .eq("id", bill_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not rows or rows[0].get("deleted_at"):
        _refuse("Purchase bill not found.", 404)
    return rows[0]


def _less(limit: dict, done: dict) -> dict:
    return {h: max(0, limit[h] - max(0, done.get(h, 0))) for h in rule.HEADS}


def _rule_37(db, firm_id: str, client_id: str, period: str, bill_id: Optional[str]) -> dict:
    """The bill's reversal as the report works it out at the period's end, less what is already given back on it."""
    from services.itc_reversal_service import rule37_report
    bill = _bill(db, firm_id, client_id, bill_id)
    done = register.reversed_by_bill(db, firm_id, [str(bill["id"])]).get(str(bill["id"])) or dict.fromkeys(rule.HEADS, 0)
    report = rule37_report(db, firm_id, client_id, as_of=rule.month_of(period)[1].isoformat())
    row = next((b for b in report["bills"] if str(b["bill_id"]) == str(bill["id"])), None)
    worked = _less({h: int((row or {}).get("reversal", {}).get(h) or 0) for h in rule.HEADS}, done)
    credit = {f"{h}_paise": int(bill.get(f"{h}_paise") or 0) - int(bill.get(f"ineligible_itc_{h}_paise") or 0) for h in _CREDITABLE}
    return {"label": f"bill {bill.get('bill_no') or '(no number)'}", "worked": worked, "done": done, "limit": _less(credit, done),
            "what": "the credit left on this bill",
            "notes": [] if row else ["The 180-day check finds nothing to give back on this bill at the end of the month chosen."]}


def _rule_37a(db, firm_id: str, client_id: str, supplier_gstin: Optional[str], financial_year: Optional[str]) -> dict:
    """The credit of the months the CA recorded as not filed, less what is already given back for this supplier and year."""
    from services.rule_37a_service import build
    gstin = str(supplier_gstin or "").strip().upper()
    if not gstin or not financial_year:
        _refuse("Name the supplier's GSTIN and the financial year the credit was taken in.")
    supplier = next((s for s in build(db, firm_id, client_id, financial_year=financial_year)["suppliers"]
                     if s["vendor_gstin"] == gstin), None)
    if supplier is None:
        _refuse("This client's GSTR-2B has no matched document from that supplier for the year.", 404)
    left = {h: int(supplier["to_reverse"][h]) for h in rule.HEADS}
    done = register.rule_37a_reversed_by_supplier(db, firm_id, client_id, financial_year).get(gstin) or dict.fromkeys(rule.HEADS, 0)
    return {"label": f"{supplier['vendor_name']} ({gstin}), credit taken in {financial_year}", "worked": left, "done": done, "limit": left,
            "what": "the months recorded as not filed carry",
            "notes": [] if any(m["gstr3b_filed"] is False for m in supplier["months"]) else
            ["No month of this supplier's GSTR-3B is recorded as not filed, so the rule reaches nothing yet."]}


def _common_credit(db, firm_id: str, client_id: str, ground: str, period: str, amounts: dict) -> dict:
    """Rules 42 and 43: the working's own figure as the screen sent it. There is no ceiling here to hold it against."""
    return {"label": "", "worked": amounts, "done": register.reversed_in_a_period(db, firm_id, client_id, period, ground),
            "limit": None, "what": "", "notes": []}


def _about(db, firm_id: str, client_id: str, *, ground: str, period: str, amounts: dict, purchase_bill_id: Optional[str],
           supplier_gstin: Optional[str], financial_year: Optional[str]) -> dict:
    if ground == rule.RULE_37:
        return _rule_37(db, firm_id, client_id, period, purchase_bill_id)
    if ground == rule.RULE_37A:
        return _rule_37a(db, firm_id, client_id, supplier_gstin, financial_year)
    return _common_credit(db, firm_id, client_id, ground, period, amounts)


def _credit_lines(db, firm_id: str, client_id: str, amounts: dict, text: str) -> list[dict]:
    """The input ledgers the credit leaves, one leg for each, the way a bill's credit entered them."""
    from services.phase2_journal_service import phase2_journal_service as kernel
    try:
        lines = kernel.input_tax_lines(db, firm_id, client_id, {h.removesuffix("_paise").upper(): amounts[h] for h in rule.HEADS[:3]},
                                       side="credit_paise", narration=text)
        if amounts["cess_paise"] > 0:
            cess = kernel._find_account(db, firm_id, client_id, "%Compensation Cess Input%", system_key=tax_control_accounts.CESS_INPUT_KEY)
            lines.append({"account_id": cess, "debit_paise": 0, "credit_paise": amounts["cess_paise"], "narration": f"{text} (cess)"})
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return lines


def _last_debit(db, firm_id: str, client_id: str, ground: str) -> Optional[str]:
    """The ledger this client's last reversal under the same ground was put to, offered and never assumed."""
    rows = (db.table("itc_reversal_register").select("journal_entry_id, created_at").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("kind", "reversal").eq("reason_code", ground).order("created_at", desc=True).limit(1).execute().data) or []
    if not rows:
        return None
    lines = (db.table("journal_lines").select("account_id, debit_paise").eq("journal_entry_id", rows[0]["journal_entry_id"])
             .execute().data) or []
    debits = {str(l["account_id"]) for l in lines if int(l.get("debit_paise") or 0) > 0}
    return debits.pop() if len(debits) == 1 else None


def prepare_reversal(db, firm_id: str, client_id: str, *, ground: str, period: str, amounts: dict, purchase_bill_id: Optional[str] = None,
                     supplier_gstin: Optional[str] = None, financial_year: Optional[str] = None) -> dict:
    """The entry as it would be posted, for the CA to check. Writes nothing."""
    about = _about(db, firm_id, client_id, ground=ground, period=period, amounts=rule.amounts_of(amounts),
                   purchase_bill_id=purchase_bill_id, supplier_gstin=supplier_gstin, financial_year=financial_year)
    chart = {str(a["id"]): a for a in register.ledgers_open_to_the_client(db, firm_id, client_id)}
    worked, text = about["worked"], rule.narration(ground, period, about["label"])
    lines = _credit_lines(db, firm_id, client_id, worked, text) if sum(worked.values()) > 0 else []
    suggested = _last_debit(db, firm_id, client_id, ground)
    done = sum(max(0, v) for v in about["done"].values())
    return {
        "ground": ground, "ground_text": rule.GROUNDS[ground], "table": rule.table_of(ground), "period": period,
        "entry_date": rule.default_date(period, ist_today()).isoformat(), "narration": text, "about": about["label"],
        **worked, "total_paise": sum(worked.values()),
        "credit_lines": [{"account_id": l["account_id"], "account_name": (chart.get(str(l["account_id"])) or {}).get("account_name") or "",
                          "credit_paise": l["credit_paise"]} for l in lines],
        "debit_accounts": [{"id": str(a["id"]), "account_code": a.get("account_code"), "account_name": a.get("account_name"),
                            "account_type": a.get("account_type")}
                           for a in sorted(chart.values(), key=lambda a: str(a.get("account_code") or ""))
                           if _debit_problem(list(chart.values()), str(a["id"])) is None],
        "suggested_debit_account_id": suggested if suggested in chart else None,
        "already_reversed_paise": done, "debit_hint": rule.debit_hint(ground),
        "notes": [*about["notes"], rule.INTEREST_IS_SEPARATE], "ca_review_required": True,
    }


def _debit_problem(chart: list[dict], debit_account_id: str) -> Optional[str]:
    account = next((a for a in chart if str(a["id"]) == str(debit_account_id)), None)
    if account is None or account.get("is_active") is False:
        return "Choose a ledger of this client's chart to put the reversed credit to."
    inputs = tax_control_accounts.output_and_input_ids(chart)[1]
    if account["id"] in inputs or account.get("system_account_key") == tax_control_accounts.CESS_INPUT_KEY:
        return "The credit cannot be put back to an input tax ledger: the entry would move nothing. Choose another ledger."
    return None


def post_reversal(db, ledger_db, user: dict, *, client_id: str, ground: str, period: str, entry_date: date, debit_account_id: str,
                  amounts: dict, narration: Optional[str] = None, purchase_bill_id: Optional[str] = None,
                  supplier_gstin: Optional[str] = None, financial_year: Optional[str] = None, in_addition: bool = False) -> dict:
    """Post the entry the CA checked, and register it. `ledger_db` is the client the ledger is written through."""
    from services.manual_journal_service import manual_journal_service
    firm_id, asked = user["firm_id"], rule.amounts_of(amounts)
    total = sum(asked.values())
    if total <= 0:
        _refuse("There is no credit to give back.")
    if (problem := rule.date_problem(entry_date, period)):
        _refuse(problem)
    about = _about(db, firm_id, client_id, ground=ground, period=period, amounts=asked, purchase_bill_id=purchase_bill_id,
                   supplier_gstin=supplier_gstin, financial_year=financial_year)
    if about["limit"] is not None and (problem := rule.over_the_limit(asked, about["limit"], what=about["what"])):
        _refuse(problem)
    done = sum(max(0, v) for v in about["done"].values())
    if done > 0 and not in_addition:
        _refuse(f"{rupee_text(done)} is already registered for this under the same rule. Say that this entry is in addition to it, or leave it.")
    if (problem := _debit_problem(register.ledgers_open_to_the_client(db, firm_id, client_id), debit_account_id)):
        _refuse(problem)
    text = (narration or "").strip() or rule.narration(ground, period, about["label"])
    entry = manual_journal_service.create(ledger_db, firm_id, {
        "client_id": client_id, "entry_date": entry_date.isoformat(), "entry_type": "Journal", "status": "posted", "narration": text,
        "lines": [{"account_id": debit_account_id, "debit_paise": total, "credit_paise": 0, "narration": text},
                  *_credit_lines(ledger_db, firm_id, client_id, asked, text)],
    }, actor_id=user.get("id"))
    try:
        row = register.record_reversal(
            db, firm_id, client_id, journal_entry_id=entry["id"], period=period, reason_code=ground, amounts=asked,
            purchase_bill_id=purchase_bill_id if ground == rule.RULE_37 else None,
            supplier_gstin=str(supplier_gstin or "").strip().upper() if ground == rule.RULE_37A else None,
            availed_in_fy=financial_year if ground == rule.RULE_37A else None, notes=about["label"] or None, actor_id=user.get("id"))
    except Exception as exc:  # noqa: BLE001 - the entry is on the books, so the person is told what is left to do
        capture_posting_failure(exc, operation="itc_reversal_entry.register", firm_id=firm_id, client_id=client_id,
                                journal_entry_id=entry["id"])
        raise HTTPException(status_code=500, detail=(
            f"The journal is posted ({entry['reference_no']}), but it could not be put in the reversal register, so the return does not declare "
            "it yet. Record it under ITC register, Record a reversal. Do not post it again.")) from exc
    return {"journal": entry, "register": row, "table": rule.table_of(ground)}
