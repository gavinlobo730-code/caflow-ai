"""A group's cash flow statement for a year, from each company's own (POST-A-982). The rule is `domain.consolidation.cash`.

A company whose books are kept here has its own statement read from them; for any other it is stated. While one is missing there is no cash flow statement, and the group's
other two statements do not wait for it: a parent owes this one only where it presents one of its own (AS 21, paragraph 6).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional

from core.ist_clock import fy_bounds
from domain.consolidation import cash
from domain.consolidation import group as g
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.money_text import minor_units_text
from domain.reporting.cash_flow import funds_kind
from domain.reporting.model import Account
from domain.reporting.schedule_iii import classify
from services.consolidation.book import Book, began, ended, its_days, year_before

INR = "INR"


def _of_a_client(book: Book, client_id: str, start: str, end: str) -> cash.CashFlow:
    accounts = book.svc.accounts(book.firm_id, client_id)

    def line_of(activity: str, row: Mapping) -> str:
        account = accounts.get(str(row["account_id"])) or Account(str(row["account_id"]), str(row.get("account_code") or ""), str(row.get("account_name") or ""),
                                                                  str(row.get("account_type") or ""), row.get("account_subtype"))
        caption = classify(account.type, account.subtype, account.schedule_iii_mapping)[0] or ""
        return cash.line_of_an_account(activity=activity, caption=caption, is_funds=funds_kind(account) is not None, is_equity=account.type == "Equity")
    return cash.of_the_books(book.svc.cash_flow_statement(book.firm_id, client_id, start, end), line_of)


def _rate(value: Any) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def _stated(book: Book, row: dict, financial_year: str) -> tuple[Optional[cash.CashFlow], tuple[str, ...]]:
    """(the cash of a company whose books are kept elsewhere, in rupees; what is missing)."""
    first, last = its_days(row, financial_year)
    given = book.stated(row, financial_year).get("cash_flow")
    if not given:
        return None, (f"State its cash flows from {day_text(first)} to {day_text(last)}.",)
    own = cash.CashFlow(operating=int(given.get("operating") or 0), investing={k: int(v) for k, v in (given.get("investing") or {}).items()},
                        financing={k: int(v) for k, v in (given.get("financing") or {}).items()}, opening=int(given.get("opening") or 0), closing=int(given.get("closing") or 0),
                        working_capital=int(given.get("working_capital") or 0), income_tax=int(given.get("income_tax") or 0))
    currency, unit = str(row["currency"]), book.minor_units.get(str(row["currency"]), 2)
    if own.out_by:
        amount = rupee_text(abs(own.out_by)) if currency == INR else f"{currency} {minor_units_text(abs(own.out_by), unit)}"
        return None, (f"Its cash flows do not add up: its cash at the end is {'more' if own.out_by > 0 else 'less'} by {amount} than what it began with and what moved come to.",)
    if currency == INR:
        return own, ()
    stated = book.stated(row, financial_year)
    came_in = began(row) >= fy_bounds(financial_year)[0]
    opening = _rate(row.get("rate_at_control") if came_in else book.stated(row, year_before(financial_year)).get("closing_rate"))
    average, closing = _rate(stated.get("average_rate")), _rate(stated.get("closing_rate"))
    if opening is None or average is None or closing is None:
        return None, (f"State the closing rate of the year before for {currency}: its opening cash is brought in at it.",)
    return cash.in_rupees(own, minor_unit=unit, average=average, opening=opening, closing=closing), ()


def came_or_went(row: dict, financial_year: str) -> tuple[bool, bool]:
    """Whether a company whose cash is in the group's came into it in the year, and whether it left it. A branch is neither bought nor sold, and an associate's cash is not in."""
    if row["kind"] in (g.BRANCH, g.ASSOCIATE):
        return False, False
    start, end = fy_bounds(financial_year)
    return began(row) >= start, bool(ended(row)) and ended(row) < end


def _bought_or_sold(row: dict, financial_year: str, stated: dict) -> tuple[bool, int, int, tuple[str, ...]]:
    """(whether it came into the group in the year; paid for it in cash; got for it in cash; what is missing)."""
    came_in, went = came_or_went(row, financial_year)
    if came_in and went:
        return came_in, 0, 0, ("It came into the group and left it in one year, which the cash flow statement does not work out.",)
    if (came_in or went) and stated.get("consideration_cash_paise") is None:
        return came_in, 0, 0, (f"State what was {'paid for it' if came_in else 'got for it'} and how much of that was in cash (AS 3, paragraphs 37 and 38).",)
    amount = int(stated.get("consideration_cash_paise") or 0)
    return came_in, amount if came_in else 0, amount if went else 0, ()


def for_a_year(book: Book, financial_year: str, *, rows: Iterable[dict], members: Iterable[g.Member], result: g.Consolidated, adjustments: Iterable[g.Adjustment],
               between: Iterable[g.Adjustment]) -> tuple[Optional[cash.GroupCash], tuple[dict, ...], tuple[str, ...]]:
    """(the group's cash flow statement, or None; what is missing before there can be one; what its reader should know)."""
    by_id, problems, ready, notes = {str(r["id"]): r for r in rows}, [], [], []
    for m in members:
        if m.kind == g.ASSOCIATE:
            continue
        row = by_id[m.key]
        first, last = its_days(row, financial_year)
        own = row.get("member_client_id")
        flow, missing = (_of_a_client(book, str(own), first, last), ()) if own else _stated(book, row, financial_year)
        stated = book.stated(row, financial_year)
        came_in, paid, got, unsaid = _bought_or_sold(row, financial_year, stated)
        problems += [{"member_id": m.key, "name": m.name, "words": words} for words in (*missing, *unsaid)]
        if flow is not None and not missing and not unsaid:
            ready.append(cash.MemberCash(m, flow, came_in, paid, got))
            if came_in or m.ended:
                notes.append(f"{m.name} was {'bought' if came_in else 'sold'} for {rupee_text(int(stated['consideration_paise']))}, {rupee_text(paid or got)} of it in cash "
                             "(AS 3, paragraph 38).")
    if problems:
        return None, tuple(problems), ()
    start, end = fy_bounds(financial_year)
    out = cash.group_cash(_of_a_client(book, book.client_id, start, end), ready, result, adjustments=adjustments, between=between)
    closing = sum(out.closing.values())
    if closing != out.on_the_balance_sheet:
        notes.append(f"The cash at the end is {rupee_text(closing)} and the group's balance sheet has {rupee_text(out.on_the_balance_sheet)} as cash and cash equivalents. The "
                     "difference is in ledgers that are one and not the other, such as a bank overdraft (AS 3, paragraph 42).")
    if out.out_by:
        notes.append(f"The cash flow statement does not add up, by {rupee_text(abs(out.out_by))}, because one company's own does not.")
    return out, (), tuple(notes)
