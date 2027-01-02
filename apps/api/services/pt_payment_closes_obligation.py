"""A professional tax payment recorded on the payroll hand-off closes that state's month on the compliance calendar, by the ESI rule (POST-A-894).

WHAT WAS WRONG
    The calendar has carried professional tax dates since 26-12-2026 for the states whose own rules have been read (POST-B-152), one obligation
    type per state. The hand-off is where a CA records the payment, and recording one left the month open on the calendar, so it went on to
    read Overdue: the split `esi_deposit_closes_obligation` closed for ESI.

THE RULE is `esi_deposit_closes_obligation.decide`, asked of one STATE's month: the payment is recorded as paid, payroll has a finalised run
    whose payslips deducted professional tax from employees of that state, the amount is at least that sum, and it was paid on or before the
    state's own date. A late or a short payment is left open with its own sentence.

WHERE A RETURN GOES WITH THE TAX. Karnataka asks a monthly statement by the same day as the tax (section 6A) and Maharashtra's monthly filer
    a return (rule 11(3)), so there the obligation is both. An entry holds the day the return was submitted beside the day it was paid; the
    later of the two is the date the month is closed on, a return submitted after the due date leaves it open, and the answer says that the
    entry is what says the return was filed. West Bengal's return is yearly and is an obligation of its own.

GREATER CHENNAI'S TAX (POST-A-885) is a city's, for a half-year, taken in August and in January. The entry is made for Tamil Nadu and that month, and it
    closes the half-year by the same rule: paid on or before 30 September or 31 March, and at least what that month's payslips took from the staff in
    Tamil Nadu. An entry for any other month closes nothing. KERALA'S (POST-A-1005) is the same shape, taken in August and in February and paid by the last day
    of each.

WHAT IT DOES NOT DO
    * A Maharashtra client that files yearly has one date for the year. One month's payment does not meet it, so nothing is closed and the
      answer says so.
    * Jharkhand's tax is paid for the quarter and Punjab's Rules name no monthly day (`NO_MONTHLY_LINE`): one month's payment closes nothing there either.
    * A state with no date on the calendar answers nothing: there is nothing to close.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records a payment the CA has already made at the state's site. It transmits nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain import compliance_engine as ce
from domain.compliance import dates_in_force
from domain.day_text import day_text
from domain.payroll import greater_chennai as chennai
from domain.payroll import half_yearly_professional_tax as half_yearly
from repositories.compliance_records_repository import compliance_records_repo
from services import esi_deposit_closes_obligation as esi
from services.obligation_closure import FROM_COMPLIANCE, NOT_ON_THE_CALENDAR, answer

SCHEME = "professional_tax"

#: The states whose monthly obligation is the tax AND a return due the same day.
RETURN_GOES_WITH_THE_TAX = {"AS": "return", "GJ": "return", "KA": "statement", "MH": "return", "TG": "return", "TR": "return"}
#: The states whose tax is taken by the month and has no monthly line on the calendar: what one month's payment is told instead (POST-A-935).
NO_MONTHLY_LINE = {"JH": "is paid for the quarter, so one month's payment closes nothing. When the quarter's three months are paid:",
                   "PB": "has no monthly date in its Rules, so one month's payment closes nothing. When the year's return is furnished with its challans:"}


def _state_of(remittance: dict) -> str:
    return str(remittance.get("state") or "").strip().upper()


def _what(state: str, wage_month: str) -> str:
    year, mon = int(wage_month[:4]), int(wage_month[5:7])
    return f"{ce.PT_DATED_STATES[state]} professional tax obligation for {esi._MONTH_NAMES[mon - 1]} {year}"


def pt_owed(db, firm_id: str, client_id: str, wage_month: str, state: str) -> Optional[int]:
    """The professional tax the finalised run's payslips deducted from this state's employees, or None when there is no finalised run. The state is
    read off the employee, as the deduction and the hand-off's own figure read it."""
    reader = privileged_for(db)
    runs = (reader.table("payroll_runs").select("id, status").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("month", wage_month).execute().data) or []
    run = next((r for r in runs if r.get("status") in esi.FINAL_RUN_STATUSES), None)
    if run is None:
        return None
    staff = fetch_all(lambda: reader.table("payroll_employees").select("id, pt_state").eq("firm_id", firm_id).eq("client_id", client_id),
                      label="pt_owed.employees")
    here = {e["id"] for e in staff if str(e.get("pt_state") or "").strip().upper() == state}
    slips = fetch_all(lambda: reader.table("payroll_slips").select("id, employee_id, pt_paise").eq("run_id", run["id"]), label="pt_owed.slips")
    return sum(int(s.get("pt_paise") or 0) for s in slips if s.get("employee_id") in here)


@dataclass(frozen=True)
class _HalfYear:
    """A tax taken for a half-year in one month of it, and the row of the calendar that month's payment closes."""
    whose: str
    state_name: str
    obligation_type: str
    deducted_in: dict[int, int]
    #: The day the tax taken in a month is paid by.
    due: Callable[[date], Optional[date]]

    def what(self, half: date) -> str:
        return f"{self.whose} professional tax obligation for {half_yearly.label(half)}"


def _keralas_due(month: date) -> Optional[date]:
    row = dates_in_force.professional_tax_for_month("KL", month.year, month.month)
    return row and row["due_date"]


_HALF_YEARS: dict[str, _HalfYear] = {
    chennai.STATE: _HalfYear("Greater Chennai", "Tamil Nadu", ce.GREATER_CHENNAI_PT_TYPE, chennai.DEDUCTED_IN,
                             lambda month: dates_in_force.greater_chennai_deposit(half_yearly.half_of(month))),
    "KL": _HalfYear("Kerala", "Kerala", ce.PT_OBLIGATION_TYPES[("KL", ce.PT_HALF_YEARLY)], half_yearly.DEDUCTED_IN, _keralas_due),
}


def _close_the_half_year(*, db, firm_id: str, client_id: str, remittance: dict, start: date, **who: Any) -> list[dict[str, Any]]:
    """The half-year, closed by the entry for the month its tax is taken in."""
    state = _state_of(remittance)
    tax = _HALF_YEARS[state]
    due = tax.due(start) if start.month in tax.deducted_in else None
    if due is None:
        return []
    half, wage_month = half_yearly.half_of(start), start.isoformat()[:7]

    def rule() -> esi.Decision:
        return esi.decide(
            today=ist_today(), due=due, month_start=start, what=tax.what(half),
            owed_paise=pt_owed(db, firm_id, client_id, wage_month, state), paid_paise=int(remittance.get("amount_paise") or 0),
            paid_on=esi._as_date(remittance.get("paid_on")), challan_number=remittance.get("challan_number"),
            levy=f"{tax.whose} professional tax", made_of=f"deducted from the employees in {tax.state_name}")
    return esi.close_the_month(
        what=tax.what(half), obligation_type=tax.obligation_type, month_start=half, wage_month=wage_month, judge=rule,
        operation="pt_payment_closes_obligation.half_year", firm_id=firm_id, client_id=client_id, **who)


def judge(*, today: date, due: date, month_start: date, state: str, what: str, owed_paise: Optional[int], paid_paise: int,
          paid_on: Optional[date], submitted_on: Optional[date], challan_number: Optional[str]) -> esi.Decision:
    """The ESI rule for the payment, and then the return where the state takes one with it."""
    name = ce.PT_DATED_STATES[state]
    paid = esi.decide(today=today, due=due, month_start=month_start, what=what, owed_paise=owed_paise, paid_paise=paid_paise,
                      paid_on=paid_on, challan_number=challan_number, levy=f"{name} professional tax",
                      made_of=f"deducted from the employees in {name}")
    form = RETURN_GOES_WITH_THE_TAX.get(state)
    if paid.filed_on is None or form is None:
        return paid
    if submitted_on is None or submitted_on > today or submitted_on > due:
        when = ("no day it was submitted is recorded" if submitted_on is None
                else f"the entry says it was submitted on {day_text(submitted_on)}, when it was due by {day_text(due)}")
        return esi.Decision(sentence=f"The {what} was left open: {name} takes the month's {form} with the tax; {when}. {FROM_COMPLIANCE}")
    return esi.Decision(filed_on=max(paid.filed_on, submitted_on), reference=paid.reference,
                        sentence=f"{name} takes the month's {form} with the tax, and this entry says it was submitted on "
                                 f"{day_text(submitted_on)}. If only the money went, the obligation has to be reopened.")


def _month_start(remittance: dict) -> Optional[date]:
    try:
        return date.fromisoformat(f"{str(remittance.get('wage_month') or '')[:7]}-01")
    except ValueError as unreadable:
        capture_soft_failure(unreadable, operation="pt_payment_closes_obligation.wage_month_unreadable",
                             wage_month=str(remittance.get("wage_month"))[:20])
        return None


def close_for_recorded_remittance(*, db, firm_id: str, client_id: str, remittance: dict, actor: Optional[dict], may_write_compliance: bool,
                                  may_read_payroll: bool = True) -> list[dict[str, Any]]:
    """What became of the state's month when this payment was recorded, in the shape `esi.close_for_recorded_remittance` answers in."""
    state = _state_of(remittance)
    if remittance.get("scheme") != SCHEME or remittance.get("status") != "paid" or state not in {*ce.PT_DATED_STATES, chennai.STATE}:
        return []
    start = _month_start(remittance)
    if start is None:
        return []
    if state in _HALF_YEARS:
        return _close_the_half_year(db=db, firm_id=firm_id, client_id=client_id, remittance=remittance, start=start, actor=actor,
                                    may_write_compliance=may_write_compliance, may_read_payroll=may_read_payroll)
    wage_month = start.isoformat()[:7]
    if state in NO_MONTHLY_LINE:
        return [{**answer(NOT_ON_THE_CALENDAR, f"{ce.PT_DATED_STATES[state]} professional tax {NO_MONTHLY_LINE[state]} {FROM_COMPLIANCE}"),
                 "month": wage_month, "needs_action": False}]
    what = _what(state, wage_month)
    if state in ce.PT_STATES_ASKING_HOW_OFTEN and _the_longer_row(firm_id, client_id, state, start) is not None:
        often, period = {ce.PT_YEARLY: ("yearly", "year"), ce.PT_QUARTERLY: ("quarterly", "quarter")}[_the_other_kind(state)]
        return [{**answer(NOT_ON_THE_CALENDAR, f"This client files {ce.PT_DATED_STATES[state]} professional tax {often}, so one month's payment "
                                               f"closes nothing. When the {period} is paid and its return filed: {FROM_COMPLIANCE}"),
                 "month": wage_month, "needs_action": False}]

    def rule() -> esi.Decision:
        row = dates_in_force.professional_tax_for_month(state, start.year, start.month, ce.PT_MONTHLY)
        if row is None:
            return esi.Decision(sentence=f"The {what} was left open: no due date is held for it. {FROM_COMPLIANCE}")
        return judge(
            today=ist_today(), due=row["due_date"], month_start=start, state=state, what=what,
            owed_paise=pt_owed(db, firm_id, client_id, wage_month, state), paid_paise=int(remittance.get("amount_paise") or 0),
            paid_on=esi._as_date(remittance.get("paid_on")), submitted_on=esi._as_date(remittance.get("submitted_on")),
            challan_number=remittance.get("challan_number"))
    return esi.close_the_month(
        what=what, obligation_type=ce.PT_OBLIGATION_TYPES[(state, ce.PT_MONTHLY)], month_start=start, wage_month=wage_month, judge=rule,
        operation="pt_payment_closes_obligation.mark_filed", firm_id=firm_id, client_id=client_id, actor=actor,
        may_write_compliance=may_write_compliance, may_read_payroll=may_read_payroll)


def _the_other_kind(state: str) -> str:
    """How often a client files in this state when it is not monthly."""
    return next(k for k in ce.PT_HOW_OFTEN[state] if k != ce.PT_MONTHLY)


def _the_longer_row(firm_id: str, client_id: str, state: str, start: date) -> Optional[dict]:
    """The row on the calendar of a client that files there by the quarter or the year, for the period this month is in."""
    kind = ce.PT_OBLIGATION_TYPES[(state, _the_other_kind(state))]
    return next((r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id, compliance_type=esi.COMPLIANCE_TYPE)
                 if r.get("obligation_type") == kind
                 and str(r.get("period_start") or "")[:10] <= start.isoformat() <= str(r.get("period_end") or "")[:10]), None)


def note_after_retraction(*, db, firm_id: str, client_id: str, remittance: dict) -> Optional[str]:
    """The same sentence for a professional tax entry: a month this closed stays closed, and the person retracting is told."""
    state = _state_of(remittance)
    if remittance.get("scheme") == SCHEME and state in _HALF_YEARS:
        return _note_on_the_half_year(firm_id, client_id, remittance)
    if remittance.get("scheme") != SCHEME or state not in ce.PT_DATED_STATES or state in NO_MONTHLY_LINE:
        return None
    return esi.note_that_the_month_stays_closed(
        firm_id=firm_id, client_id=client_id, remittance=remittance, obligation_type=ce.PT_OBLIGATION_TYPES[(state, ce.PT_MONTHLY)],
        what=lambda month: _what(state, month))


def _note_on_the_half_year(firm_id: str, client_id: str, remittance: dict) -> Optional[str]:
    start, tax = _month_start(remittance), _HALF_YEARS[_state_of(remittance)]
    if start is None or start.month not in tax.deducted_in:
        return None
    half = half_yearly.half_of(start)
    return esi.note_that_the_month_stays_closed(
        firm_id=firm_id, client_id=client_id, remittance={**remittance, "wage_month": half.isoformat()[:7]},
        obligation_type=tax.obligation_type, what=lambda _month: tax.what(half))
