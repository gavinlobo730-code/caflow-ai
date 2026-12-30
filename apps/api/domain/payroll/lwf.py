"""The Labour Welfare Fund: a State's own small contribution, from the employee and the employer, counted on fixed days of the year (POST-A-934).

WHAT THE TWO ACTS HELD HERE SAY (docs/compliance/sources/state-labour-welfare-fund/, both read 27-12-2026)

MAHARASHTRA (Act 40 of 1953, section 6BB, the text as on 6 May 2024). Everyone "whose name appears in the register of an establishment on the 30th June and
31st December": Rs 25 from the employee and "thrice the amount" from the employer, for each six months. Taken only from the wages of June and of December,
and paid to the Board "before the 15th day of July and 15th day of January", which is by the 14th. An establishment is a factory, or a shop or commercial
establishment that employs five or more, or did on any working day of the last twelve months (section 2(4)). An employee is anybody employed for hire or
reward, through a contractor too, except one mainly in a managerial capacity, a supervisor drawing over Rs 3,500 a month, and an apprentice under the
Apprentices Act, 1961 (section 2(2)).

KARNATAKA (Act 15 of 1965, section 7A). Everyone "whose name stands in the register of an establishment on 31st December": Rs 50 from the employee and
Rs 100 from the employer for the year, from 10-01-2025 (Rs 20 and Rs 40 from 06-04-2017 to then). Taken only from December's wages, and paid "on or before
15th January". An establishment is a factory, a motor omnibus service, a plantation or a workshop, or one that carries on a trade or business and employs
ten or more, or did on any working day of the last twelve months; more than fifty before 07-01-2026 (section 2(4)). An employee is one "employed for wages
to do any work skilled or unskilled, manual or clerical".

WHAT IS RECORDED AND NEVER INFERRED. Whether the client is an establishment the Act reaches (it turns on the count of the last twelve months and on what the
establishment is), and which people the Act leaves out. Nothing is deducted until the first is answered, and the run says so.

A LATE DEDUCTION IS NOT MADE. Both Acts let a deduction that was missed be taken from a later month only with the Inspector's written permission, so a month
other than those named never carries one. The employer owes the Board both shares whether or not it took the employee's.

EVERY OTHER STATE THAT LEVIES ONE is named and not computed, until the firm records what it read in that State's own notification (POST-B-159:
`lwf_recorded`). A wrong deduction is worse than a named gap, because the employee is short-paid and the employer still owes the right figure. What a firm
recorded travels WITH the client's answers (`Recorded.acts`), so a caller that has the one has the other.
"""
from __future__ import annotations

from calendar import monthrange
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Literal, Mapping, Optional

from domain.compliance_engine import lwf_due_date
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

#: States and union territories with a Labour Welfare Fund Act under which employers and employees contribute.
LEVYING_STATES: dict[str, str] = {
    "AP": "Andhra Pradesh", "CG": "Chhattisgarh", "DL": "Delhi",
    "GA": "Goa", "GJ": "Gujarat", "HR": "Haryana",
    "KA": "Karnataka", "KL": "Kerala", "MP": "Madhya Pradesh",
    "MH": "Maharashtra", "OD": "Odisha", "PB": "Punjab",
    "TG": "Telangana", "TN": "Tamil Nadu", "WB": "West Bengal",
    "CH": "Chandigarh",
}

MANAGER, SUPERVISOR, APPRENTICE, OTHER_WORK = "manager", "supervisor", "apprentice", "other_work"


@dataclass(frozen=True)
class Rate:
    #: The first day the amounts are known for. A count day before the earliest of a State's is a gap.
    known_from: date
    employee_paise: int
    employer_paise: int


@dataclass(frozen=True)
class Act:
    state: str
    act: str
    section: str
    #: The days of the year everybody on the register is counted on, as (month, day).
    count_days: tuple[tuple[int, int], ...]
    #: Newest first.
    rates: tuple[Rate, ...]
    #: The Act's own words for the day the money is paid by; the day itself is `compliance_engine.lwf_due_date`.
    paid_by_words: str
    #: Who the Act counts as an establishment, for the person who answers whether the client is one: newest first, each from the day it began.
    establishment: tuple[tuple[date, str], ...]
    #: From how many people it reaches a shop or an ordinary business, newest first. A recorded "no" is questioned from there.
    from_people: tuple[tuple[date, int], ...]
    #: The people it leaves out: what is recorded on the employee -> the Act's words.
    leaves_out: Mapping[str, str] = field(default_factory=dict)
    #: A State the firm recorded: (how many months after the count, which day) the money is paid by, and the notification it was read in.
    pay_by: Optional[tuple[int, int]] = None
    read_in: str = ""

    @property
    def name(self) -> str:
        return LEVYING_STATES[self.state]

    def paid_by(self, on: date) -> date:
        """The last day the fund counted on `on` is paid by."""
        if self.pay_by is None:
            return lwf_due_date(self.state, on)
        months, day = self.pay_by
        year, month = divmod(on.year * 12 + on.month - 1 + months, 12)
        return date(year, month + 1, min(day, monthrange(year, month + 1)[1]))


ACTS: dict[str, Act] = {
    "MH": Act(
        "MH", "Maharashtra Labour Welfare Fund Act, 1953", "section 6BB", ((6, 30), (12, 31)),
        # The rates of Mah. 25 of 2024 are in the text as on 6 May 2024. The day they began is not in it, so no count day before that text is worked.
        (Rate(date(2024, 5, 6), 2500, 7500),), "before 15 July and 15 January",
        ((date.min, "a factory, or a shop or commercial establishment that employs five or more people or did on any working day of the last twelve months"),),
        ((date.min, 5),),
        {MANAGER: "employed mainly in a managerial capacity", SUPERVISOR: "a supervisor drawing over Rs 3,500 a month, or whose work is mainly managerial",
         APPRENTICE: "an apprentice under the Apprentices Act, 1961"}),
    "KA": Act(
        "KA", "Karnataka Labour Welfare Fund Act, 1965", "section 7A", ((12, 31),),
        (Rate(date(2025, 1, 10), 5000, 10000), Rate(date(2017, 4, 6), 2000, 4000)), "on or before 15 January",
        ((date(2026, 1, 7), "a factory, a motor omnibus service, a plantation or a workshop, or any other business that employs ten or more people or did on any "
                            "working day of the last twelve months"),
         (date.min, "a factory, a motor omnibus service, a plantation or a workshop, or any other business that employs more than fifty people or did on any "
                    "working day of the last twelve months")),
        ((date(2026, 1, 7), 10), (date.min, 51)),
        {OTHER_WORK: "work that is neither skilled or unskilled, manual nor clerical"}),
}
MODELLED_STATES: frozenset[str] = frozenset(ACTS)
#: What an employee can be recorded as, in any State.
LEFT_OUT_AS: tuple[str, ...] = (MANAGER, SUPERVISOR, APPRENTICE, OTHER_WORK)
#: The same four, as the type of the box that asks (a test holds the two together).
LeftOutAs = Literal["manager", "supervisor", "apprentice", "other_work"]


# ── which states ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class LWFResult:
    modelled: bool
    note: str = ""

    @property
    def is_gap(self) -> bool:
        return not self.modelled


def classify_state(state: Optional[str], acts: Mapping[str, Act] = ACTS) -> LWFResult:
    """Whether a contribution may be owed in this State that is not worked out here at all. One that is worked out has gaps of its own (`gaps`)."""
    code = (state or "").strip().upper()
    if not code:
        return LWFResult(True, "No state set; no labour welfare fund contribution.")
    if code not in LEVYING_STATES:
        return LWFResult(True, f"{code} has no Labour Welfare Fund Act on this list.")
    if code in acts:
        return LWFResult(True, f"{LEVYING_STATES[code]}'s contribution is worked out here.")
    return LWFResult(False, (
        f"{LEVYING_STATES[code]} levies a Labour Welfare Fund contribution and the amounts are not modelled here, so NOTHING has been deducted. The rate, the "
        f"wage threshold and the periodicity are all set by the state, so read the current notification. If it is a fixed sum on fixed months, record it under Settings, Statutory values; until then deduct it outside "
        f"this system."))


# ── one month ────────────────────────────────────────────────────────────────

def count_day(state: str, year: int, month: int, acts: Mapping[str, Act] = ACTS) -> Optional[date]:
    """The day of this month everybody on the register is counted on, or None in a month with none."""
    act = acts.get(state)
    return next((date(year, m, min(d, monthrange(year, m)[1])) for m, d in act.count_days if m == month), None) if act else None


def rate_on(state: str, day: date, acts: Mapping[str, Act] = ACTS) -> Optional[Rate]:
    return next((r for r in acts[state].rates if r.known_from <= day), None)


def establishment_words(act: Act, day: date) -> str:
    return next(words for began, words in act.establishment if began <= day)


def reaches_from(act: Act, day: date) -> int:
    return next(n for began, n in act.from_people if began <= day)


@dataclass(frozen=True)
class Registration:
    """What is recorded of the client in one State: whether it is an establishment the Act reaches, and since when. `reached` None is not answered."""
    reached: Optional[bool] = None
    since: Optional[date] = None
    number: str = ""

    def reaches(self, day: date) -> Optional[bool]:
        return False if self.reached and self.since and day < self.since else self.reached


class Recorded(dict[str, Registration]):
    """What is recorded of a client in each State, with every State's fund that can be worked out for its firm: the two held here and those the firm
    recorded itself."""

    def __init__(self, answers: Mapping[str, Registration], acts: Mapping[str, Act]):
        super().__init__(answers)
        self.acts = acts


def acts_for(registrations: Mapping[str, Registration]) -> Mapping[str, Act]:
    return registrations.acts if isinstance(registrations, Recorded) else ACTS


@dataclass(frozen=True)
class Due:
    """What one employee's slip carries, and what to say of it. `counted` is whether they are on the count at all."""
    employee_paise: int = 0
    employer_paise: int = 0
    counted: bool = False
    note: str = ""


NOTHING = Due()


def _day(value: object) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        # Not a day anybody recorded: the employee is then judged with no joining or leaving day, which the caller treats as unknown.
        return None


def of_employee(emp: Mapping, *, year: int, month: int, registrations: Mapping[str, Registration], wages_left_paise: int) -> Due:
    """One employee's contribution for this month. `wages_left_paise` is the pay the other statutory deductions leave."""
    state, acts = str(emp.get("pt_state") or "").strip().upper(), acts_for(registrations)
    on = count_day(state, year, month, acts)
    rate = rate_on(state, on, acts) if on else None
    if on is None or rate is None or registrations.get(state, Registration()).reaches(on) is not True:
        return NOTHING
    joined = _day(emp.get("joining_date"))
    if (joined and joined > on) or emp.get("lwf_left_out_as") in acts[state].leaves_out:
        return NOTHING
    if wages_left_paise >= rate.employee_paise:
        return Due(rate.employee_paise, rate.employer_paise, True)
    return Due(0, rate.employee_paise + rate.employer_paise, True,
               f"{emp.get('name') or 'An employee'} has no pay left in the month to take the Labour Welfare Fund's {_rs(rate.employee_paise)} from. The employer owes "
               f"it to the Board all the same, so it is in the employer's share. " + _LATER_MONTH.get(state, _LATER_MONTH_RECORDED))


#: What each of the two texts says of a deduction that was missed; of a State the firm recorded, nothing was read.
_LATER_MONTH = dict.fromkeys(ACTS, "It can be taken from a later month only with the Inspector's written permission.")
_LATER_MONTH_RECORDED = "Whether it may be taken from a later month is that State's own rule."


def on_the_slip(slip: dict, due: Due) -> dict:
    """The slip with the contribution in it. It comes before a loan's recovery, which is only ever taken out of what is left."""
    out = {**slip, "lwf_employee_paise": due.employee_paise, "lwf_employer_paise": due.employer_paise}
    if due.employee_paise:
        net, loan = int(slip["net_paise"]), int(slip.get("loan_recovery_paise") or 0)
        off_the_loan = max(0, due.employee_paise - net)
        out["net_paise"], out["loan_recovery_paise"] = net - due.employee_paise + off_the_loan, loan - off_the_loan
    return out


def _rs(paise: int) -> str:
    return rupee_whole_text(paise, "Rs ")


def _names(people: list[str]) -> str:
    shown, rest = people[:3], len(people) - 3
    return f"{', '.join(shown)} and {rest} more" if rest > 0 else " and ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)


def gaps(emps: Iterable[Mapping], *, year: int, month: int, registrations: Mapping[str, Registration]) -> list[str]:
    """What the run cannot work out for the States held here, one sentence a State, and only in a month with a count day."""
    said, acts = [], acts_for(registrations)
    people = Counter(str(e.get("pt_state") or "").strip().upper() for e in emps)
    for state in sorted(set(people) & set(acts)):
        act, on = acts[state], count_day(state, year, month, acts)
        if on is None:
            continue
        rate, reached = rate_on(state, on, acts), registrations.get(state, Registration()).reaches(on)
        if reached is False:
            if people[state] >= reaches_from(act, on):
                said.append(f"This client is recorded as outside {act.name}'s Labour Welfare Fund, and {people[state]} people are on this month's payroll there. The "
                            f"Act reaches {establishment_words(act, on)}. Check the record under Payroll, Setup.")
            continue
        if rate is None:
            said.append(f"{act.name}'s Labour Welfare Fund counts everyone on the register on {day_text(on)}, and the amounts of that year are not held here, so "
                        f"nothing was deducted. Read them in the Act as it stood then.")
        elif reached is None:
            said.append(f"{act.name}'s Labour Welfare Fund is owed for everyone on the register on {day_text(on)}: {_rs(rate.employee_paise)} from the employee and "
                        f"{_rs(rate.employer_paise)} from the employer. Nothing was deducted, because whether this client is an establishment the Act reaches is not "
                        f"recorded. It reaches {establishment_words(act, on)}. Say under Payroll, Setup, then rebuild this month.")
    return said


def stored_gaps(slips: Iterable[Mapping], by_id: Mapping[str, Mapping], *, year: int, month: int, registrations: Mapping[str, Registration]) -> list[str]:
    """The same questions asked of the STORED slips at the release: who had no pay for it, and who the record now says another thing of than their slip."""
    said, changed = [], []
    for slip in slips:
        emp = by_id.get(str(slip.get("employee_id")))
        if emp is None:
            continue
        kept = int(slip.get("lwf_employee_paise") or 0)
        left = sum(int(slip.get(k) or 0) for k in ("net_paise", "loan_recovery_paise", "pf_voluntary_paise", "own_deductions_paise")) + kept
        due = of_employee(emp, year=year, month=month, registrations=registrations, wages_left_paise=left)
        if (due.employee_paise, due.employer_paise) != (kept, int(slip.get("lwf_employer_paise") or 0)):
            changed.append(str(emp.get("name") or "an employee"))
        elif due.note:
            said.append(due.note)
    if changed:
        said.append(f"What is recorded for the Labour Welfare Fund has changed since this month was computed, for {_names(changed)}. Rebuild the month "
                    "before releasing it.")
    return said


def of_a_leaver(emp: Mapping, *, leaving: date, registrations: Mapping[str, Registration]) -> list[str]:
    """The fund for somebody whose last day IS a count day. A settlement takes nothing by itself, and they are on no later month's payroll."""
    state, acts = str(emp.get("pt_state") or "").strip().upper(), acts_for(registrations)
    if count_day(state, leaving.year, leaving.month, acts) != leaving:
        return []
    due = of_employee(emp, year=leaving.year, month=leaving.month, registrations=registrations, wages_left_paise=10 ** 12)
    if due is NOTHING:
        return []
    return [f"They are on the register on {day_text(leaving)}, so {acts[state].name}'s Labour Welfare Fund is owed for them: {_rs(due.employee_paise)} from them and "
            f"{_rs(due.employer_paise)} from the employer. If this month's payroll does not pay them, enter {_rs(due.employee_paise)} under other recoveries and pay "
            f"both to the Board with the others."]


# ── what the screens are served ──────────────────────────────────────────────

def _listed(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def for_the_screen(today: date, acts: Mapping[str, Act] = ACTS) -> list[dict]:
    """Each State held here in words: what is owed, who counts, when it is taken and paid."""
    out = []
    for state, act in acts.items():
        rate = rate_on(state, today, acts) or act.rates[0]
        monthly = len(act.count_days) == 12
        days = "the last day of every month" if monthly else _listed(["the last day of February" if (m, d) == (2, 29) else f"{date(2000, m, d):%-d %B}"
                                                                      for m, d in act.count_days])
        months = "each month's" if monthly else _listed([f"{date(2000, m, 1):%B}" for m, _d in act.count_days])
        out.append({
            "state": state, "name": act.name, "act": act.act,
            "owed": f"{_rs(rate.employee_paise)} from each employee and {_rs(rate.employer_paise)} from the employer, for everyone on the register on {days}. Taken "
                    f"from {months} pay only, and paid to the Board {act.paid_by_words}.",
            "reaches": establishment_words(act, today), "read_in": act.read_in,
            "leaves_out": [{"value": value, "label": words[0].upper() + words[1:]} for value, words in act.leaves_out.items()],
        })
    return out


# ── the dates ────────────────────────────────────────────────────────────────

def period_start(act: Act, counted_on: date) -> date:
    """The first day of what a count day is for, which is the day after the count before it: the half-year in Maharashtra, the year in Karnataka."""
    months = sorted(m for m, _d in act.count_days)
    before = [m for m in months if m < counted_on.month]
    year, month = (counted_on.year, before[-1]) if before else (counted_on.year - 1, months[-1])
    return date(year + month // 12, month % 12 + 1, 1)


def period_words(act: Act, counted_on: date) -> str:
    start = period_start(act, counted_on)
    if (start.year, start.month) == (counted_on.year, counted_on.month):
        return f"{counted_on:%B %Y}"
    return f"{start:%B}{'' if start.year == counted_on.year else start.strftime(' %Y')} to {counted_on:%B %Y}"


def deposits_of_the_year(state: str, financial_year_end: int, acts: Mapping[str, Act] = ACTS) -> list[dict]:
    """The payments whose count day falls in this financial year: the period each is for, and the day it is paid by. None for a year with no amounts held."""
    out, act = [], acts[state]
    for month, _day_of in act.count_days:
        on = count_day(state, financial_year_end - 1 if month >= 4 else financial_year_end, month, acts)
        if on is not None and rate_on(state, on, acts) is not None:
            out.append({"period_start": period_start(act, on), "period_end": on, "due_date": act.paid_by(on), "label": period_words(act, on)})
    return out
