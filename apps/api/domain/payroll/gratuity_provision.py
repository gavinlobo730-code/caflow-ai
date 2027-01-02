"""What a client owes its staff in gratuity at a year end, and whether its books say so (POST-B-163, migration 979).

THE TEXT. AS 15 (Employee Benefits) in the Companies (Accounting Standards) Rules, 2021, read from the Gazette (docs/compliance/sources/accounting-standards):
    gratuity is a defined benefit plan. Paragraph 70: "Employee service gives rise to an obligation under a defined benefit plan even if the benefits are conditional on
    future employment (in other words they are not vested)", so service short of the five years counts. The proviso after paragraph 116 excuses a small and medium-sized
    company from paragraphs 50 to 116 but adds: "such company should actuarially determine and provide for the accrued liability in respect of defined benefit plans".
    Paragraph 58 lets a detailed valuation be made at intervals not exceeding three years, reviewed at each balance sheet date.

TWO BASES, AND THE CLIENT'S CHOICE BETWEEN THEM IS RECORDED (the owner, 30-11-2026):
    an ACTUARY'S figure, typed with who made it and when; or
    the PRODUCT'S OWN, which is what everybody on the payroll that day has earned so far by the gratuity law's formula, the five years or not. It is no actuarial
    valuation: it discounts nothing and assumes nobody leaves early. The screen says that beside the figure, and quotes the proviso for a company.
    A third answer is that NO provision is made, with the reason. It is an answer: the year may then be finalised.

THE ENTRY IS THE DIFFERENCE between what is owed and what the ledger already says, so an opening provision, last year's entry and a gratuity paid out of it are never
    counted twice. Nothing here posts: the entry is a year-end adjustment that a person submits, approves and posts like any other.

INCOME TAX. Section 40A(7)(a) of the 1961 Act: "no deduction shall be allowed in respect of any provision ... made by the assessee for the payment of gratuity to his
    employees"; section 29(2)(a) of the 2025 Act says the same. A payment is deducted when it is made, unless the provision it came from was allowed (the Explanation;
    section 29(2)(b)). `income_tax/book_to_tax_bridge` adds back the year's movement on the ledger, up or down.

Pure: takes what was read, reads nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Mapping, Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_text, rupee_whole_text

ACTUARY, FORMULA, NOT_PROVIDED = "actuary", "formula", "not_provided"
BASES = (ACTUARY, FORMULA, NOT_PROVIDED)

#: Where a client's year stands. NOBODY and SETTLED ask for nothing; OPEN and PREPARED are the red alert, and the year is not finalised over either.
NOBODY, OPEN, PREPARED, SETTLED = "nobody", "open", "prepared", "settled"
ASKS = (OPEN, PREPARED)

NOT_A_VALUATION = (
    "This is what each person has earned so far by the gratuity law's formula: 15 days' wages for each year of service at the pay of that day, the five years completed or "
    "not. It is not an actuary's valuation: it is not discounted, and it takes no account of anybody leaving before gratuity is due to them.")
COMPANY_RULE = (
    'For a company, even a small one, Accounting Standard 15 says it "should actuarially determine and provide for the accrued liability in respect of defined benefit plans". '
    "A valuation may be up to three years old if it is reviewed at the year end (paragraph 58).")
TAX_NOTE = (
    "The provision is not deducted in working out taxable income (section 40A(7) of the 1961 Act; section 29(2) of the 2025 Act from tax year 2026-27). "
    "The step from the accounts to taxable income adds it back by itself.")
SHORT_TERM_NOTE = (
    "The whole figure is shown under long-term provisions. What is expected to be paid within twelve months belongs under short-term provisions: move it with a "
    "reclassification adjustment.")


@dataclass(frozen=True)
class Person:
    employee_id: str
    name: str
    years: int                      # completed years of service
    wages_paise: int                # the month's wages the formula is on
    earned_paise: int               # earned so far, whatever the service
    payable_now_paise: int          # what would be due if they left that day


@dataclass
class Working:
    people: list[Person] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def earned_paise(self) -> int:
        return sum(p.earned_paise for p in self.people)

    @property
    def payable_now_paise(self) -> int:
        return sum(p.payable_now_paise for p in self.people)


@dataclass(frozen=True)
class Position:
    state: str
    said: str
    people: int = 0


def on_the_roll(employees: Iterable[Mapping], left_on: Mapping[str, str], year_end: date) -> tuple[list[dict], list[str]]:
    """(who was employed on the last day of the year, the names nobody can place). `left_on`: employee id -> the leaving date of their settlement."""
    there, unsure, last = [], [], year_end.isoformat()
    for e in employees:
        if str(e.get("joining_date") or "")[:10] > last:
            continue
        left = str(left_on.get(str(e.get("id"))) or "")[:10]
        if left:
            if left > last:
                there.append(dict(e))
        elif str(e.get("status") or "active") == "active":
            there.append(dict(e))
        else:
            unsure.append(str(e.get("name") or "An employee"))
    return there, unsure


def unplaced_sentence(names: Iterable[str], year_end: date) -> Optional[str]:
    names = sorted(names)
    if not names:
        return None
    shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    return (f"{shown}: no longer on the payroll, with no settlement recorded, so whether they were employed on {day_text(year_end)} is not known. They are left out.")


def owed(obligation_paise: int, fund_paise: int) -> int:
    """What the books must carry: the obligation less what a gratuity fund or insurer already holds for it, never below nil. A fund that holds more is an asset the
    standard limits (paragraph 59), which is not worked here."""
    return max(0, obligation_paise - fund_paise)


def entry_paise(obligation_paise: int, fund_paise: int, in_the_ledger_paise: int) -> int:
    """The entry that takes the ledger to what is owed: positive charges the year, negative takes back what was provided and is not owed."""
    return owed(obligation_paise, fund_paise) - in_the_ledger_paise


def narration(financial_year: str, basis: str, entry: int) -> str:
    how = "as valued by an actuary" if basis == ACTUARY else "at what the staff have earned so far"
    return (f"Gratuity provided for FY {financial_year}, {how}" if entry >= 0 else f"Gratuity provided earlier and no longer owed, FY {financial_year}")


def _three_years_after(day: date) -> date:
    return date(day.year + 3, 2, 28) if (day.month, day.day) == (2, 29) else day.replace(year=day.year + 3)


def problems(values: Mapping[str, Any], year_end: date) -> list[str]:
    """What stops an answer being kept, in the words a person is shown."""
    basis, fund = values.get("basis"), int(values.get("fund_paise") or 0)
    if basis == NOT_PROVIDED:
        return [] if str(values.get("reason") or "").strip() else ["Say why no gratuity is provided for this year."]
    out = []
    if fund < 0:
        out.append("What the gratuity fund holds cannot be below nil.")
    if basis == ACTUARY:
        if values.get("obligation_paise") is None or int(values["obligation_paise"]) < 0:
            out.append("Type the actuary's figure for the gratuity owed at the year end.")
        if not str(values.get("valued_by") or "").strip():
            out.append("Name the actuary who made the valuation.")
        valued_on = values.get("valued_on")
        if valued_on is None:
            out.append("Type the date of the valuation.")
        elif _three_years_after(valued_on) < year_end:
            out.append(f"That valuation is more than three years older than {day_text(year_end)}. Accounting Standard 15 allows intervals not exceeding three years (paragraph 58).")
    return out


def _asked_for(financial_year: str, year_end: date, people: int) -> str:
    who = "1 person was" if people == 1 else f"{people} people were"
    return (f"Gratuity is not provided for in FY {financial_year}: {who} on the payroll on {day_text(year_end)}. Work it out, type an actuary's figure, or say why "
            "none is provided.")


def position(financial_year: str, year_end: date, *, people: int, row: Optional[Mapping], adjustment: Optional[Mapping], entry_stands: bool) -> Position:
    """Where the client's year stands. `adjustment` is the prepared entry's own row and `entry_stands` whether a posted one is still on the books."""
    if row is None:
        return Position(OPEN, _asked_for(financial_year, year_end, people), people) if people else Position(NOBODY, "", 0)
    if row["basis"] == NOT_PROVIDED:
        return Position(SETTLED, f"No gratuity is provided for FY {financial_year}: {row.get('reason')}", people)
    amount = int(row.get("entry_paise") or 0)
    if amount == 0:
        return Position(SETTLED, f"The books already carry {rupee_text(owed(int(row['obligation_paise']), int(row.get('fund_paise') or 0)))} of gratuity, which is what is "
                                 f"owed for FY {financial_year}. There is nothing to post.", people)
    status = (adjustment or {}).get("status")
    if status == "posted" and entry_stands:
        return Position(SETTLED, f"Gratuity for FY {financial_year} is provided: {rupee_text(owed(int(row['obligation_paise']), int(row.get('fund_paise') or 0)))}.", people)
    if status in ("draft", "pending_review", "approved"):
        return Position(PREPARED, f"The gratuity entry of {rupee_text(abs(amount))} for FY {financial_year} is prepared and not posted. Post it in this year end's adjustments.", people)
    how = "was rejected" if status == "rejected" else "was taken off the books" if status == "posted" else "is gone"
    return Position(OPEN, f"The gratuity entry prepared for FY {financial_year} {how}, so gratuity is not provided for. Record it again.", people)


def on_the_dashboard(financial_year: str, clients: Optional[int]) -> Optional[str]:
    """What the year-end tile says beside its figure. Nothing for none, or where they could not be counted."""
    if not clients:
        return None
    return (f"Gratuity is not provided for in FY {financial_year} for {clients} {'client' if clients == 1 else 'clients'}. Their year cannot be finalised until it is "
            "provided for or the reason it is not is recorded.")


def cannot_be_finalised(financial_year: str, said: str) -> str:
    return f"FY {financial_year} cannot be finalised yet. {said}"


def moved_since(recorded_paise: int, now_paise: int) -> Optional[str]:
    """Payroll changed after the figure was taken from it."""
    if recorded_paise == now_paise:
        return None
    return (f"Payroll now gives {rupee_whole_text(now_paise)} where {rupee_whole_text(recorded_paise)} was recorded. Record it again if the difference matters.")
