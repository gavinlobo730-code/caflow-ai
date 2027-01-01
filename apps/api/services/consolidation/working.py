"""A group's statements for a year, worked out from the books and what is recorded about its members (POST-B-191).

Nothing is stored. The parent's figures and those of a member whose books are kept here come from the reporting engine, under the caller's own reach: a
member the caller may not read is named as a thing that is missing, and no figure of it is shown. What is missing is listed in words, and while anything
is, there is no statement: a group with one company left out by accident is not the group.

The year before is worked the same way for the second column (AS 21, paragraph 30: not on the first occasion), and it gives what this year is measured
from: the profits already taken for a company abroad, the losses the majority took for the outside owners, the opening of the translation reserve.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fastapi import HTTPException

from core.authz import can_access_client
from core.ist_clock import fy_bounds
from domain.consolidation import group as g
from domain.consolidation.cash import GroupCash
from domain.consolidation.figures import SHARE_CAPITAL, Figures, net_assets
from domain.consolidation.statement import cash_flow_statement, statement
from domain.consolidation.translation import InOwnCurrency, InRupees, in_rupees
from domain.currency.conversion import to_base_minor
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.reporting.schedule_iii import bucket_amounts
from services.consolidation import cash, records, steps
from services.consolidation.book import Book, began, books_of, day_before, ended, in_the_group, its_days, year_before
from services.reporting_engine import scoped_reporting_service

INR = "INR"
#: What the statements do not have in them, said beside them every time.
NOT_IN_IT = (
    "What buying or selling a company did to the year's figures (AS 21, paragraph 29 (b)(ii)) is not worked out, and is for the notes.",
    "Shares bought or sold while a company stays in the group are worked out for a subsidiary or an associate whose books are in rupees. For any other, the difference they "
    "make is an adjustment to state.",
    "A company that left the group is taken to have been sold whole. Where shares were kept, what they are carried at from that day (AS 21, paragraph 24; AS 23, paragraph "
    "9; AS 27, paragraph 39) is an adjustment to state, and so is the change where an associate became a subsidiary.",
    "What is between the client and an associate or a jointly controlled company is not taken out by itself. Of an unrealised profit, the group's share comes out (AS 23, "
    "paragraph 13; AS 27, paragraphs 40 to 44), and is an adjustment to state.",
    "Contingent liabilities and capital commitments (AS 23, paragraph 21; AS 27, paragraphs 50 and 51) are for the notes.",
)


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
    cash: Optional[GroupCash] = None
    cash_problems: tuple[dict, ...] = ()
    cash_notes: tuple[str, ...] = ()


def _own_statement(book: Book, member: dict, stated: dict, start: str, end: str) -> tuple[Optional[Figures], Optional[str]]:
    """(its own figures for the part of the year control was held, why there are none)."""
    first, last = max(start, began(member)), min(end, ended(member) or end)
    own = member.get("member_client_id")
    if own:
        if not can_access_client(book.caller, str(own)):
            return None, "Its books are kept here and are not among your clients, so they are not read. Somebody who may assign clients can give you this one."
        return books_of(book, str(own), first, last)[0], None
    given = stated.get("statement") or {}
    if not given.get("balance_sheet"):
        return None, f"State its balance sheet as on {day_text(last)} and its income and expenses from {day_text(first)}."
    return Figures(given.get("balance_sheet") or {}, given.get("profit_and_loss") or {}), None


def _investment(member: dict, parent_sheet: dict) -> tuple[int, str]:
    """(what the investment stands at in the parent's books, the line it is on)."""
    lines = [line for section in parent_sheet.get("assets", []) for line in section.get("lines", [])]
    held = next((x for x in lines if str(x["account_id"]) == str(member.get("investment_account_id"))), None)
    caption = (held or {}).get("schedule_iii_caption") or ("Other current assets" if member["kind"] == g.BRANCH else "Non-current investments")
    amount = member["investment_paise"] if member.get("investment_paise") is not None else (held or {}).get("balance_paise", 0)
    return int(amount), str(caption)


def _decimal(value: Any) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def _translated(book: Book, member: dict, financial_year: str, parent_sheet: Optional[dict]) -> InRupees:
    """The member's statements in rupees for one year. The years before are asked only where this one needs what they came to."""
    start, end = fy_bounds(financial_year)
    stated = book.stated(member, financial_year)
    figures, missing = _own_statement(book, member, stated, start, end)
    if figures is None:
        return InRupees(Figures(), problems=(missing or "",))
    branch, foreign = member["kind"] == g.BRANCH, member["currency"] != INR
    before = stated.get("brought_forward_paise")
    if foreign and before is None and began(member) < start:
        earlier = _translated(book, member, year_before(financial_year), None)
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


def _preference(book: Book, row: dict, financial_year: str) -> int:
    """What its outside preference shareholders are owed of its net assets at the end of a year, in rupees."""
    stated = book.stated(row, financial_year)
    return _in_inr(row, book.minor_units, int(stated.get("preference_amount") or 0), _decimal(stated.get("closing_rate")))


def _absorbed(row: dict, rupees: InRupees, preference: int, day: str) -> int:
    """The part of the outside owners' losses the majority had taken by the end of a year (AS 21, paragraph 26)."""
    theirs = preference + g.part(net_assets(rupees.figures.balance_sheet) - preference, g.WHOLE - steps.held_on(row, day))
    return max(-theirs, 0)


def _member_as_recorded(book: Book, row: dict, financial_year: str, parent_sheet: dict) -> tuple[Optional[g.Member], tuple[str, ...]]:
    """(the member for one year, without what an earlier year's losses leave it; what is missing)."""
    stated = book.stated(row, financial_year)
    rupees = _translated(book, row, financial_year, parent_sheet)
    if rupees.problems:
        return None, rupees.problems
    closing_rate, average_rate, at_control = _decimal(stated.get("closing_rate")), _decimal(stated.get("average_rate")), _decimal(row.get("rate_at_control"))
    amount, caption = _investment(row, parent_sheet)
    preference_then = _in_inr(row, book.minor_units, int(row.get("preference_at_control") or 0), at_control)
    dividend = _in_inr(row, book.minor_units, int(stated.get("preference_dividend") or 0), average_rate)
    in_steps, missing = steps.of_the_year(book, row, financial_year, rupees, preference_at_control=preference_then, preference_dividend=dividend)
    if missing:
        return None, missing
    return g.Member(
        key=str(row["id"]), name=str(row["name"]), kind=str(row["kind"]), holding_bps=in_steps.bps if in_steps else int(row["holding_bps"]), rupees=rupees,
        investment_paise=amount, investment_caption=caption, operation=row.get("operation"), rate_at_control=at_control, closing_rate=closing_rate,
        minority_bears_losses=bool(row["minority_bears_losses"]), ended=bool(ended(row)) and ended(row) < fy_bounds(financial_year)[1],
        preference_paise=_preference(book, row, financial_year), preference_at_control_paise=preference_then, preference_dividend_paise=dividend, steps=in_steps), ()


def _lost_before(book: Book, row: dict, financial_year: str) -> int:
    """What the years before leave this one to make good: of a subsidiary, its outside owners' losses the majority took (AS 21, paragraph 26); of an associate, its losses
    not taken because the investment stood at nil (AS 23, paragraph 18)."""
    stated = book.stated(row, financial_year).get("absorbed_before_paise")
    if stated is not None:
        return int(stated)
    start, earlier = fy_bounds(financial_year)[0], year_before(financial_year)
    if began(row) >= start:
        return 0
    if row["kind"] == g.ASSOCIATE:
        sheet = book.svc.balance_sheet(book.firm_id, book.client_id, fy_bounds(earlier)[1], basis="accrual")
        was, _ = _member_as_recorded(book, row, earlier, sheet)
        return g.loss_not_taken(was) if was else 0
    if row["kind"] != g.SUBSIDIARY or row["minority_bears_losses"] or steps.held_on(row, day_before(start)) == g.WHOLE:
        return 0
    was_in_rupees = _translated(book, row, earlier, None)
    return 0 if was_in_rupees.problems else _absorbed(row, was_in_rupees, _preference(book, row, earlier), day_before(start))


def _member(book: Book, row: dict, financial_year: str, parent_sheet: dict) -> tuple[Optional[g.Member], tuple[str, ...]]:
    """(the member ready to be added, what is missing)."""
    member, missing = _member_as_recorded(book, row, financial_year, parent_sheet)
    return (replace(member, absorbed_before_paise=_lost_before(book, row, financial_year)), ()) if member else (None, missing)


def _sayings(row: dict, member: g.Member, stated: dict, parent_sheet: dict, end: str) -> list[str]:
    """What a reader of the statements should know about one member."""
    out = []
    ledger = _investment({**row, "investment_paise": None}, parent_sheet)[0] if row.get("investment_account_id") else None
    if ledger is not None and row.get("investment_paise") is not None and ledger != member.investment_paise:
        out.append(f"{member.name}: the account its investment is on stands at {rupee_text(ledger)} and {rupee_text(member.investment_paise)} is taken out for it.")
    if member.kind == g.BRANCH and row["currency"] == INR and member.rupees.equity_at_control_paise != member.investment_paise:
        out.append(f"{member.name}: the client's books show {rupee_text(member.investment_paise)} due from it and its own books show "
                   f"{rupee_text(member.rupees.equity_at_control_paise)} as the head office's. What is on its way between them is an adjustment to state.")
    if member.kind != g.BRANCH and row["currency"] == INR and not member.ended:
        capital = member.rupees.figures.balance_sheet.get(SHARE_CAPITAL, 0)
        if capital != int(row["capital_at_control"]):
            out.append(f"{member.name}: its share capital was {rupee_text(int(row['capital_at_control']))} when control began and is {rupee_text(capital)} now. "
                       "If it issued shares for money, state what the investment stands at with them.")
    drawn_to = str(stated.get("statement_to") or "")[:10]
    if drawn_to and drawn_to != end:
        out.append(f"{member.name}: its statements are drawn up to {day_text(drawn_to)}, not {day_text(end)} (AS 21, paragraphs 18 and 29).")
    if member.held.sold_share_paise:
        out.append(f"{member.name}: some of its shares were sold and it stays in the group. The client's books show the sale at what it got less what the shares cost. The group had "
                   f"already counted {rupee_text(member.held.sold_share_paise)} on them, which comes off. AS 21, paragraph 22 says this of a company that is sold, and the "
                   "standard has no words of its own for a sale that leaves control.")
    if stated.get("policy_note"):
        out.append(f"{member.name}: not on the group's own accounting policies. {str(stated['policy_note']).strip()}")
    return out


def _worked(book: Book, financial_year: str) -> _Year:
    start, end = fy_bounds(financial_year)
    rows = tuple(m for m in book.members if in_the_group(m, start, end))
    added = [m for m in rows if not m.get("left_out")]
    parent, sheet = books_of(book, book.client_id, start, end)
    problems, ready, notes = [], [], []
    for row in added:
        stated = book.stated(row, financial_year)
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
    if problems or not added:
        return _Year(financial_year, tuple(problems), tuple(ready), rows, tuple(sides), None, tuple(notes))

    def of(cash_kind: bool) -> list[g.Adjustment]:
        return [g.Adjustment(str(a["debit"]), str(a["credit"]), int(a["amount_paise"]), str(a["words"]),
                             str(a["shared_by"]) if a.get("shared_by") and str(a["shared_by"]) in keys else None) for a in sides if (a["kind"] == "cash") == cash_kind]
    adjustments = of(False)
    result = g.consolidate(parent, ready, adjustments)
    moved, missing, said = cash.for_a_year(book, financial_year, rows=added, members=ready, result=result, adjustments=adjustments, between=of(True))
    return _Year(financial_year, (), tuple(ready), rows, tuple(sides), result, tuple(notes), moved, missing, said)


def for_the_year(db: Any, *, client_id: str, financial_year: str, current_user: dict) -> dict:
    """The group's statements for a year with the year before beside them, or what is missing."""
    firm_id = current_user["firm_id"]
    found = (db.table("clients").select("id, client_name, legal_name").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not found:
        raise HTTPException(status_code=404, detail="Client not found")
    book = Book(db, scoped_reporting_service(current_user), firm_id, client_id, current_user, tuple(records.members(db, firm_id, client_id)),
                 records.years(db, firm_id, client_id), {r["code"]: r["minor_unit"] for r in records.currencies(db)})
    now = _worked(book, financial_year)
    start, end = fy_bounds(financial_year)
    name = found[0].get("legal_name") or found[0].get("client_name") or "The parent"
    before, why_none, was = None, None, None
    if now.result:
        earlier = year_before(financial_year)
        if not any(in_the_group(m, *fy_bounds(earlier)) and not m.get("left_out") for m in book.members):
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
        "cash_flow": cash_flow_statement(now.cash, prior=was.cash if was and before else None, parent_name=name, members=list(now.members)) if now.cash else None,
        "cash_flow_problems": list(now.cash_problems), "cash_flow_notes": list(now.cash_notes),
        "no_year_before": why_none, "notes": list(now.notes) + _of_the_result(now), "members": _listed(now), "left_out": _left_out(now),
        "adjustments": [dict(a) for a in now.adjustments], "not_in_it": list(NOT_IN_IT),
    }


_ENDED = {
    g.SUBSIDIARY: "control ended in the year, so its results are in to that day and its assets and debts are not here (AS 21, paragraph 22).",
    g.BRANCH: "the branch ended in the year, so its results are in to that day and its assets and debts are not here.",
    g.ASSOCIATE: "it stopped being an associate in the year, so the group's share of its profit is in to that day and it does not stand in the balance sheet by the equity method "
                 "(AS 23, paragraph 9).",
    g.JOINT_VENTURE: "joint control ended in the year, so the client's share of its results is in to that day and its assets and debts are not here (AS 27, paragraph 38).",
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
        if r.unrecognised_paise:
            out.append(f"{r.name}: the group's share of its losses is {rupee_text(r.unrecognised_paise)} more than the investment stood at, so it stands at nil and that much is not "
                       "taken (AS 23, paragraph 18). If the client has promised to meet its debts, what that will cost is an adjustment to state.")
        if r.ended:
            out.append(f"{r.name}: {_ENDED[by_key[r.key].kind]}")
    return out


def _listed(year: _Year) -> list[dict]:
    """AS 21, paragraph 29 (a), AS 23, paragraph 22 and AS 27, paragraph 52: every company, with where it is and how much of it is held; and what each came to."""
    results = {r.key: r for r in year.result.members} if year.result else {}
    out = []
    for row in year.rows:
        r = results.get(str(row["id"]))
        out.append({
            "id": str(row["id"]), "name": row["name"], "kind": row["kind"], "country": row["country"], "currency": row["currency"], "operation": row.get("operation"),
            "holding_bps": steps.held_on(row, its_days(row, year.financial_year)[1]), "voting_bps": row.get("voting_bps"), "control_nature": row.get("control_nature"),
            "control_from": row["control_from"], "control_to": row.get("control_to"), "left_out": bool(row.get("left_out")),
            "price": {(True, False): "paid", (False, True): "got"}.get(cash.came_or_went(row, year.financial_year)),
            "goodwill_paise": r.goodwill_paise if r else None, "capital_reserve_paise": r.capital_reserve_paise if r else None,
            "minority_paise": r.minority_paise if r else None, "minority_profit_paise": r.minority_profit_paise if r else None,
            "stands_at_paise": r.net_assets_paise if r and row["kind"] == g.ASSOCIATE else None,
            "profit_share_paise": r.profit_paise if r and row["kind"] == g.ASSOCIATE else None,
            "earned_since_control_paise": r.earned_since_control_paise if r else None, "translation_reserve_paise": r.translation_reserve_paise if r else None,
        })
    return out


_WHY = {
    "temporary": "It is held only to be sold in the near future",
    "restricted": "It works under severe long-term restrictions on sending money to the client",
}
#: The paragraph that lets each be left out, and asks that the reason be disclosed.
_MAY_BE = {g.SUBSIDIARY: "AS 21, paragraph 11", g.ASSOCIATE: "AS 23, paragraph 7", g.JOINT_VENTURE: "AS 27, paragraph 28"}


def _left_out(year: _Year) -> list[dict]:
    """Schedule III, consolidated statements, paragraph 4, and the standard of each: every company not consolidated, and why."""
    return [{"id": str(r["id"]), "name": r["name"], "ground": f"{_WHY[str(r['left_out'])]} ({_MAY_BE[str(r['kind'])]}).", "reason": r["left_out_reason"]} for r in year.rows if r.get("left_out")]


def interest_on(db: Any, *, client_id: str, member_client_id: str, control_from: str, current_user: dict) -> dict:
    """What a company whose books are kept here had as capital and reserves at the end of the day before control began, read from its books."""
    if not can_access_client(current_user, member_client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    day = day_before(control_from)
    sheet = scoped_reporting_service(current_user).balance_sheet(current_user["firm_id"], member_client_id, day, basis="accrual")
    figures, _ = bucket_amounts({}, sheet)
    capital = figures.get(SHARE_CAPITAL, 0)
    return {"as_on": day, "capital_paise": capital, "reserves_paise": net_assets(figures) - capital, "nothing_posted": not figures}

