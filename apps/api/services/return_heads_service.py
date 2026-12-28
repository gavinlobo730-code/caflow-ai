"""Which head of the income-tax return each account is, and the stock the trading account needs: the reads and the one write behind `books_profit_loss` (POST-A-343).

THE HEAD IS THE CA'S. It is kept on the account (`chart_of_accounts.itr_head`), so it is chosen once and read every year. An account of the firm's shared chart has one head
for every client that uses it, and the list says which those are before anybody changes one.

THE STOCK is the balance sheet's own at the two ends of the year. Stock brought over as an opening balance is opening stock whatever day it was entered on: a client who joined
on 1 April has nothing on the day before, and read off that day the whole of what it brought would be the year's purchases. What of it is material, what is in process and what is finished is read from the stock ledger and the
production runs, only for a client that makes goods, and only where the stock ledger agrees with the books at both ends: a split that does not add to the balance sheet is
withheld and the reason is said.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from domain.income_tax import books_schedules, itr_heads
from domain.income_tax import form_3cd_clause_40 as c40
from domain.income_tax.books_profit_loss import Stock
from domain.money_sentence import rupee_text
from domain.day_text import day_text
from services import clause_40_service, stock_position_service

_PL_LINES = set(books_schedules.PL_INCOME_LINES + books_schedules.PL_EXPENSE_LINES + books_schedules.PL_EXCEPTIONAL_LINES + books_schedules.PL_TAX_LINES)
_NOT_SAID = ("What this client's business is has not been recorded, so it is not known whether its stock is goods to sell or material to make them from. Record it on the Form 3CD "
             "screen, under clause 40.")


def accounts_of(db: Any, firm_id: str, statements: dict) -> list[dict]:
    """The year's profit and loss accounts as the statements balanced them, each with its name, its type and the head it has been given."""
    mine = [a for a in statements.get("accounts") or [] if a["schedule_line"] in _PL_LINES]
    chart = {str(r["id"]): r for r in fetch_all_in(
        lambda: (privileged_for(db).table("chart_of_accounts").select("id, client_id, account_code, account_name, account_type, system_account_key, itr_head").eq("firm_id", firm_id)),
        "id", [str(a["account_id"]) for a in mine], label="return_heads.accounts")}
    out = []
    for a in mine:
        row = chart.get(str(a["account_id"]), {})
        out.append({**a, "account_id": str(a["account_id"]), "name": row.get("account_name") or "An account no longer on the chart", "code": row.get("account_code"),
                    "account_type": row.get("account_type"), "system_account_key": row.get("system_account_key"), "itr_head": row.get("itr_head"), "shared": row.get("client_id") is None})
    return out


def stock_of(db: Any, firm_id: str, client_id: str, statements: dict, fy_start: date, fy_end: date) -> Stock:
    """The stock at the two ends of the year, split only for a client that makes goods."""
    held = [a for a in statements.get("accounts") or [] if a["schedule_line"] == "inventories"]
    entered, last = stock_position_service.ledgers_opened_in(privileged_for(db), firm_id, client_id, [str(a["account_id"]) for a in held], fy_start.isoformat(), fy_end.isoformat())
    brought = sum(entered.values())
    opening, closing = sum(int(a["opening_paise"]) for a in held) + brought, sum(int(a["balance_paise"]) for a in held)
    note = None if last is None or last <= fy_start.isoformat() else (
        f"{rupee_text(brought)} of the opening stock was entered here as an opening balance during the year, the last of it on {day_text(last)}. What was bought and sold "
        "between the first day of the year and then is in these figures only so far as an account holds it.")
    if not opening and not closing:
        return Stock()
    rows = (privileged_for(db).table("clients").select("id, clause_40_concern").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data) or []
    concern = rows[0].get("clause_40_concern") if rows else None
    if concern is None:
        return Stock(withheld=_NOT_SAID)
    if concern != c40.MANUFACTURING:
        return Stock(opening_finished=opening, closing_finished=closing, note=note)
    return _of_a_maker(db, firm_id, client_id, fy_start, fy_end, opening, closing, note)


def _of_a_maker(db: Any, firm_id: str, client_id: str, fy_start: date, fy_end: date, opening: int, closing: int, note: Optional[str]) -> Stock:
    made = clause_40_service.production_totals(db, firm_id, client_id, fy_start.isoformat(), fy_end.isoformat())
    at_start = clause_40_service.stock_at_the_opening(db, firm_id, client_id, fy_start.isoformat(), fy_end.isoformat())
    at_end = clause_40_service.stock_on(db, firm_id, client_id, fy_end.isoformat())
    if made is None or at_start is None or at_end is None:
        return Stock(withheld="The stock ledger or the production runs could not be read just now, so the stock is not split into material, work in progress and finished goods.")
    used, produced = {str(i) for i in made.get("used_items") or []}, {str(i) for i in made.get("made_items") or []}
    if not used:
        return Stock(withheld="No production run is posted for this client, so the stock ledger does not show which items are material and which are finished goods.")
    if int(made.get("runs_in_flight") or 0):
        return Stock(withheld="A production run is part-way through posting or reversal. Finish it, and the stock can be split.")

    def split(position: dict) -> tuple[int, int, int]:
        value = {str(r["service_catalogue_id"]): int(r.get("value_paise") or 0) for r in position.get("items") or []}
        material = sum(v for i, v in value.items() if i in used - produced)
        between = sum(v for i, v in value.items() if i in used & produced)
        return material, between, sum(value.values()) - material - between
    (m0, w0, f0), (m1, w1, f1) = split(at_start), split(at_end)
    for when, books_say, items_say in (("beginning", opening, m0 + w0 + f0), ("end", closing, m1 + w1 + f1)):
        if books_say != items_say:
            return Stock(withheld=(f"The balance sheet holds stock of {rupee_text(books_say)} at the {when} of the year and the items in the stock ledger come to {rupee_text(items_say)}, "
                                   "so the stock is not split into material, work in progress and finished goods."))
    return Stock(opening_finished=f0, closing_finished=f1, opening_material=m0, closing_material=m1, opening_in_process=w0, closing_in_process=w1,
                 material_used=sum(int(m["value_paise"]) for m in made.get("materials") or [] if str(m["item_id"]) not in produced),
                 taken_in={str(r["account_id"]): int(r["paise"]) for r in made.get("absorbed") or []}, makes_goods=True, note=note)


def listed(accounts: list[dict], form: str) -> dict:
    """What the screen offers: every income and expense account with a figure this year, the head it has, and one its own name suggests."""
    rows = []
    for a in accounts:
        if a["schedule_line"] in books_schedules.PL_TAX_LINES or not int(a.get("balance_paise") or 0):
            continue
        rows.append({"account_id": a["account_id"], "code": a.get("code"), "name": a["name"], "account_type": a.get("account_type"), "amount_paise": int(a["balance_paise"]),
                     "line": a["schedule_line"], "line_label": books_schedules.LINE_LABELS[a["schedule_line"]], "head": a.get("itr_head"), "shared": a["shared"],
                     "suggested": None if a.get("itr_head") else itr_heads.suggested(a.get("account_type"), a["name"], a.get("system_account_key"), a["schedule_line"])})
    rows.sort(key=lambda r: (r["head"] is not None, str(r["code"] or ""), str(r["name"])))
    return {"accounts": rows, "choices": [c for c in itr_heads.choices() if form in c["forms"]]}


def save(db: Any, firm_id: str, client_id: str, chosen: dict[str, Optional[str]]) -> int:
    """Record the head of each account named, or take it away with None. All are asked before any is written, so a refusal leaves nothing half done."""
    rows = {str(r["id"]): r for r in fetch_all_in(
        lambda: privileged_for(db).table("chart_of_accounts").select("id, client_id, account_name, account_type, itr_head").eq("firm_id", firm_id), "id", list(chosen),
        label="return_heads.save")}
    for account_id, key in chosen.items():
        row = rows.get(account_id)
        # An account of another client of the firm answers as one that is not there: this list is one client's.
        if row is None or row.get("client_id") not in (None, client_id):
            raise HTTPException(status_code=404, detail="Account not found.")
        why = itr_heads.problem(key, row.get("account_type")) if key else None
        if why:
            raise HTTPException(status_code=422, detail=f"{row.get('account_name')}: {why}")
    changed = 0
    for account_id, key in chosen.items():
        if (rows[account_id].get("itr_head") or None) != (key or None):
            privileged_for(db).table("chart_of_accounts").update({"itr_head": key or None}).eq("firm_id", firm_id).eq("id", account_id).execute()
            changed += 1
    return changed
