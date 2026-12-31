"""A group's statements for a year, worked out from the books and what is recorded about its members (POST-B-191).

Nothing is stored. The parent's figures and those of a member whose books are kept here come from the reporting engine, under the caller's own reach: a
member the caller may not read is named as a thing that is missing, and no figure of it is shown. What is missing is listed in words, and while anything
is, there is no statement: a group with one company left out by accident is not the group.

The year before is worked the same way for the second column (AS 21, paragraph 30: not on the first occasion), and it gives what this year is measured
from: the profits already taken for a company abroad, the losses the majority took for the outside owners, the opening of the translation reserve.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

from fastapi import HTTPException

from core.authz import can_access_client
from core.ist_clock import fy_bounds, ist_fy_label
from domain.consolidation import group as g
from domain.consolidation.figures import SHARE_CAPITAL, Figures, net_assets
from domain.consolidation.statement import statement
from domain.consolidation.translation import InOwnCurrency, InRupees, in_rupees
from domain.currency.conversion import to_base_minor
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.reporting import ReportingService
from domain.reporting.schedule_iii import bucket_amounts
from services.consolidation import records
from services.reporting_engine import scoped_reporting_service

INR = "INR"
#: What the statements do not have in them, said beside them every time.
NOT_IN_IT = (
    "Associates and joint ventures are not added here (AS 23 and AS 27). A company that has one needs them for its consolidated statements to be complete.",
    "The consolidated cash flow statement is not prepared here.",
    "What buying or selling a company did to the year's figures (AS 21, paragraph 29 (b)(ii)) is not worked out, and is for the notes.",
    "One day of control and one holding are kept for each company. Where more shares were bought or some were sold and control went on, the difference that makes is an "
    "adjustment to state.",
)


@dataclass(frozen=True)
class _Book:
    """What everything is read from, once a request."""
    db: Any
    svc: ReportingService
    firm_id: str
    client_id: str
    caller: dict
    members: tuple[dict, ...]
    years: dict
    minor_units: dict


@dataclass(frozen=True)
class _Year:
    """One year of the group, worked: `result` is None while anything is missing."""
    financial_year: str
    problems: tuple[dict, ...]
    members: tuple[g.Member, ...]
    rows: tuple[dict, ...]
    adjustments: tuple[dict, ...]
    result: Optional[g.Consolidated]
    notes: tuple[str, ...]


def _year_before(financial_year: str) -> str:
    return ist_fy_label(date(int(financial_year[:4]) - 1, 4, 1))


def _in_the_group(member: dict, start: str, end: str) -> bool:
    """Whether control was held on any day of the year."""
    return str(member["control_from"])[:10] <= end and (not member.get("control_to") or str(member["control_to"])[:10] >= start)


def _books_of(book: _Book, client_id: str, start: str, end: str) -> tuple[Figures, dict]:
    sheet = book.svc.balance_sheet(book.firm_id, client_id, end, basis="accrual")
    earned = book.svc.profit_loss(book.firm_id, client_id, start, end, basis="accrual")
    return Figures(*bucket_amounts(earned, sheet)), sheet


def _own_statement(book: _Book, member: dict, stated: dict, start: str, end: str) -> tuple[Optional[Figures], Optional[str]]:
    """(its own figures for the part of the year control was held, why there are none)."""
    first, last = max(start, str(member["control_from"])[:10]), min(end, str(member["control_to"])[:10] if member.get("control_to") else end)
    own = member.get("member_client_id")
    if own:
        if not can_access_client(book.caller, str(own)):
            return None, "Its books are kept here and are not among your clients, so they are not read. Somebody who may assign clients can give you this one."
        return _books_of(book, str(own), first, last)[0], None
    given = stated.get("statement") or {}
    if not given.get("balance_sheet"):
        return None, f"State its balance sheet as on {day_text(last)} and its income and expenses from {day_text(first)}."
    return Figures(given.get("balance_sheet") or {}, given.get("profit_and_loss") or {}), None


def _investment(member: dict, parent_sheet: dict) -> tuple[int, str]:
    """(what the investment stands at in the parent's books, the line it is on)."""
    lines = [line for section in parent_sheet.get("assets", []) for line in section.get("lines", [])]
    held = next((x for x in lines if str(x["account_id"]) == str(member.get("investment_account_id"))), None)
    caption = (held or {}).get("schedule_iii_caption") or ("Non-current investments" if member["kind"] == g.SUBSIDIARY else "Other current assets")
    amount = member["investment_paise"] if member.get("investment_paise") is not None else (held or {}).get("balance_paise", 0)
    return int(amount), str(caption)


def _decimal(value: Any) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def _translated(book: _Book, member: dict, financial_year: str, parent_sheet: Optional[dict]) -> InRupees:
    """The member's statements in rupees for one year. The years before are asked only where this one needs what they came to."""
    start, end = fy_bounds(financial_year)
    stated = book.years.get((str(member["id"]), financial_year), {})
    figures, missing = _own_statement(book, member, stated, start, end)
    if figures is None:
        return InRupees(Figures(), problems=(missing or "",))
    branch, foreign = member["kind"] == g.BRANCH, member["currency"] != INR
    before = stated.get("brought_forward_paise")
    if foreign and before is None and str(member["control_from"])[:10] < start:
        earlier = _translated(book, member, _year_before(financial_year), None)
        if not earlier.problems:
            before = earlier.earned_since_control_paise
    head_office = None
    if branch:
        if foreign:
            head_office = _investment(member, parent_sheet if parent_sheet is not None else
                                      book.svc.balance_sheet(book.firm_id, book.client_id, end, basis="accrual"))[0]
        capital, reserves = int(figures.balance_sheet.get(SHARE_CAPITAL, 0)), 0
    else:
        capital, reserves = int(member["capital_at_control"]), int(member["reserves_at_control"])
    return in_rupees(InOwnCurrency(
        figures, currency=str(member["currency"]), minor_unit=book.minor_units.get(str(member["currency"]), 2), operation=member.get("operation"),
        capital_at_control=capital, reserves_at_control=reserves, rate_at_control=_decimal(member.get("rate_at_control")), head_office_paise=head_office,
        closing_rate=_decimal(stated.get("closing_rate")), average_rate=_decimal(stated.get("average_rate")),
        brought_forward_paise=before, other_movement_paise=stated.get("other_movement_paise"), stated_paise=stated.get("stated_figures") or {}))


def _in_inr(member: dict, minor_units: dict, amount: int, rate: Optional[Decimal]) -> int:
    if member["currency"] == INR or not amount:
        return amount
    return to_base_minor(amount, rate, minor_units.get(str(member["currency"]), 2)) if rate else 0


def _absorbed(member: dict, rupees: InRupees, preference: int) -> int:
    """The part of the outside owners' losses the majority had taken by the end of a year (AS 21, paragraph 26)."""
    theirs = preference + g.part(net_assets(rupees.figures.balance_sheet) - preference, g.WHOLE - int(member["holding_bps"]))
    return max(-theirs, 0)


def _member(book: _Book, row: dict, financial_year: str, parent_sheet: dict) -> tuple[Optional[g.Member], tuple[str, ...]]:
    """(the member ready to be added, what is missing)."""
    start, end = fy_bounds(financial_year)
    stated = book.years.get((str(row["id"]), financial_year), {})
    rupees = _translated(book, row, financial_year, parent_sheet)
    if rupees.problems:
        return None, rupees.problems
    closing_rate, average_rate, at_control = _decimal(stated.get("closing_rate")), _decimal(stated.get("average_rate")), _decimal(row.get("rate_at_control"))
    amount, caption = _investment(row, parent_sheet)
    before = stated.get("absorbed_before_paise")
    if before is None and int(row["holding_bps"]) < g.WHOLE and str(row["control_from"])[:10] < start and not row["minority_bears_losses"]:
        earlier_year = _year_before(financial_year)
        earlier = _translated(book, row, earlier_year, None)
        was = book.years.get((str(row["id"]), earlier_year), {})
        if not earlier.problems:
            before = _absorbed(row, earlier, _in_inr(row, book.minor_units, int(was.get("preference_amount") or 0), _decimal(was.get("closing_rate"))))
    ended = bool(row.get("control_to")) and str(row["control_to"])[:10] < end
    member = g.Member(
        key=str(row["id"]), name=str(row["name"]), kind=str(row["kind"]), holding_bps=int(row["holding_bps"]), rupees=rupees, investment_paise=amount,
        investment_caption=caption, operation=row.get("operation"), rate_at_control=at_control, closing_rate=closing_rate,
        minority_bears_losses=bool(row["minority_bears_losses"]), absorbed_before_paise=int(before or 0), ended=ended,
        preference_paise=_in_inr(row, book.minor_units, int(stated.get("preference_amount") or 0), closing_rate),
        preference_at_control_paise=_in_inr(row, book.minor_units, int(row.get("preference_at_control") or 0), at_control),
        preference_dividend_paise=_in_inr(row, book.minor_units, int(stated.get("preference_dividend") or 0), average_rate))
    return member, ()


def _sayings(row: dict, member: g.Member, stated: dict, parent_sheet: dict, end: str) -> list[str]:
    """What a reader of the statements should know about one member."""
    out = []
    ledger = _investment({**row, "investment_paise": None}, parent_sheet)[0] if row.get("investment_account_id") else None
    if ledger is not None and row.get("investment_paise") is not None and ledger != member.investment_paise:
        out.append(f"{member.name}: the account its investment is on stands at {rupee_text(ledger)} and {rupee_text(member.investment_paise)} is taken out for it.")
    if member.kind == g.BRANCH and row["currency"] == INR and member.rupees.equity_at_control_paise != member.investment_paise:
        out.append(f"{member.name}: the client's books show {rupee_text(member.investment_paise)} due from it and its own books show "
                   f"{rupee_text(member.rupees.equity_at_control_paise)} as the head office's. What is on its way between them is an adjustment to state.")
    if member.kind == g.SUBSIDIARY and row["currency"] == INR and not member.ended:
        capital = member.rupees.figures.balance_sheet.get(SHARE_CAPITAL, 0)
        if capital != int(row["capital_at_control"]):
            out.append(f"{member.name}: its share capital was {rupee_text(int(row['capital_at_control']))} when control began and is {rupee_text(capital)} now. "
                       "If it issued shares for money, state what the investment stands at with them.")
    drawn_to = str(stated.get("statement_to") or "")[:10]
    if drawn_to and drawn_to != end:
        out.append(f"{member.name}: its statements are drawn up to {day_text(drawn_to)}, not {day_text(end)} (AS 21, paragraphs 18 and 29).")
    if stated.get("policy_note"):
        out.append(f"{member.name}: not on the group's own accounting policies. {str(stated['policy_note']).strip()}")
    return out


def _worked(book: _Book, financial_year: str) -> _Year:
    start, end = fy_bounds(financial_year)
    rows = tuple(m for m in book.members if _in_the_group(m, start, end))
    added = [m for m in rows if not m.get("left_out")]
    parent, sheet = _books_of(book, book.client_id, start, end)
    problems, ready, notes = [], [], []
    for row in added:
        stated = book.years.get((str(row["id"]), financial_year), {})
        drawn_to = str(stated.get("statement_to") or "")[:10]
        if drawn_to and abs((date.fromisoformat(end) - date.fromisoformat(drawn_to)).days) > 184:
            problems.append({"member_id": str(row["id"]), "name": row["name"], "words": f"Its statements are drawn up to {day_text(drawn_to)}, more than six months from the year end. "
                             "AS 21, paragraph 18 does not allow that."})
            continue
        member, missing = _member(book, row, financial_year, sheet)
        problems += [{"member_id": str(row["id"]), "name": row["name"], "words": words} for words in missing]
        if member:
            ready.append(member)
            notes += _sayings(row, member, stated, sheet, end)
    sides = records.adjustments(book.db, book.firm_id, book.client_id, financial_year)
    keys = {m.key for m in ready}
    result = None
    if not problems and added:
        result = g.consolidate(parent, ready, [g.Adjustment(str(a["debit"]), str(a["credit"]), int(a["amount_paise"]), str(a["words"]),
                                                            str(a["shared_by"]) if a.get("shared_by") and str(a["shared_by"]) in keys else None) for a in sides])
    return _Year(financial_year, tuple(problems), tuple(ready), rows, tuple(sides), result, tuple(notes))


def for_the_year(db: Any, *, client_id: str, financial_year: str, current_user: dict) -> dict:
    """The group's statements for a year with the year before beside them, or what is missing."""
    firm_id = current_user["firm_id"]
    found = (db.table("clients").select("id, client_name, legal_name").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not found:
        raise HTTPException(status_code=404, detail="Client not found")
    book = _Book(db, scoped_reporting_service(current_user), firm_id, client_id, current_user, tuple(records.members(db, firm_id, client_id)),
                 records.years(db, firm_id, client_id), {r["code"]: r["minor_unit"] for r in records.currencies(db)})
    now = _worked(book, financial_year)
    start, end = fy_bounds(financial_year)
    name = found[0].get("legal_name") or found[0].get("client_name") or "The parent"
    before, why_none = None, None
    if now.result:
        earlier = _year_before(financial_year)
        if not any(_in_the_group(m, *fy_bounds(earlier)) and not m.get("left_out") for m in book.members):
            why_none = "The group began this year, so there is no year before to show (AS 21, paragraph 30)."
        else:
            was = _worked(book, earlier)
            before = was.result
            if not before:
                missing = "; ".join(f"{p['name']}: {p['words']}" for p in was.problems)
                why_none = f"The year before is not shown, because it cannot be worked out yet. {missing}"
    return {
        "financial_year": financial_year, "from": start, "to": end, "parent": {"client_id": client_id, "name": name},
        "ready": now.result is not None, "problems": list(now.problems), "no_members": not any(not m.get("left_out") for m in now.rows),
        "statements": statement(now.result, parent_name=name, members=list(now.members), prior=before, fy_start=start, fy_end=end) if now.result else None,
        "no_year_before": why_none, "notes": list(now.notes) + _of_the_result(now), "members": _listed(now), "left_out": _left_out(now),
        "adjustments": [dict(a) for a in now.adjustments], "not_in_it": list(NOT_IN_IT),
    }


def _of_the_result(year: _Year) -> list[str]:
    if not year.result:
        return []
    by_key = {m.key: m for m in year.members}
    out = []
    for r in year.result.members:
        if r.absorbed_paise:
            out.append(f"{r.name}: the outside owners' share of its losses is more than their interest by {rupee_text(r.absorbed_paise)}, which the owners of the "
                       "parent bear (AS 21, paragraph 26).")
        difference = by_key[r.key].rupees.exchange_difference_paise
        if difference:
            out.append(f"{r.name}: an exchange {'gain' if difference > 0 else 'loss'} of {rupee_text(abs(difference))} on bringing its statements into rupees is in the "
                       "profit (AS 11, paragraph 40 (a)).")
        if r.ended:
            out.append(f"{r.name}: control ended in the year, so its results are in to that day and its assets and debts are not here (AS 21, paragraph 22).")
    return out


def _listed(year: _Year) -> list[dict]:
    """AS 21, paragraph 29 (a): every subsidiary, with where it is and how much of it is held; and what each came to."""
    results = {r.key: r for r in year.result.members} if year.result else {}
    out = []
    for row in year.rows:
        r = results.get(str(row["id"]))
        out.append({
            "id": str(row["id"]), "name": row["name"], "kind": row["kind"], "country": row["country"], "currency": row["currency"], "operation": row.get("operation"),
            "holding_bps": row["holding_bps"], "voting_bps": row.get("voting_bps"), "control_nature": row.get("control_nature"),
            "control_from": row["control_from"], "control_to": row.get("control_to"), "left_out": bool(row.get("left_out")),
            "goodwill_paise": r.goodwill_paise if r else None, "capital_reserve_paise": r.capital_reserve_paise if r else None,
            "minority_paise": r.minority_paise if r else None, "minority_profit_paise": r.minority_profit_paise if r else None,
            "earned_since_control_paise": r.earned_since_control_paise if r else None, "translation_reserve_paise": r.translation_reserve_paise if r else None,
        })
    return out


_WHY = {"temporary": "Control is meant to be temporary: it is held only to be sold in the near future.",
        "restricted": "It works under severe long-term restrictions on sending money to the parent."}


def _left_out(year: _Year) -> list[dict]:
    """AS 21, paragraph 11, and Schedule III, consolidated statements, paragraph 4: each subsidiary not consolidated, and why."""
    return [{"id": str(r["id"]), "name": r["name"], "ground": _WHY[str(r["left_out"])], "reason": r["left_out_reason"]} for r in year.rows if r.get("left_out")]


def interest_on(db: Any, *, client_id: str, member_client_id: str, control_from: str, current_user: dict) -> dict:
    """What a company whose books are kept here had as capital and reserves at the end of the day before control began, read from its books."""
    if not can_access_client(current_user, member_client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    day = (date.fromisoformat(control_from) - timedelta(days=1)).isoformat()
    sheet = scoped_reporting_service(current_user).balance_sheet(current_user["firm_id"], member_client_id, day, basis="accrual")
    figures, _ = bucket_amounts({}, sheet)
    capital = figures.get(SHARE_CAPITAL, 0)
    return {"as_on": day, "capital_paise": capital, "reserves_paise": net_assets(figures) - capital, "nothing_posted": not figures}

