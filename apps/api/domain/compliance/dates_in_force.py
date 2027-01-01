"""The due date the law now sets for each kind of obligation, worked out on the spot (POST-A-624).

`domain/compliance_engine` holds the RULES: the 11th, the 20th, 31 July, Rule 30(2)'s seventh. A recorded extension
(`domain/compliance/due_date_extensions`) moves a date for every firm at once. The calendar's STORED obligations are moved by the
database (`public.apply_due_date_extensions`, migration 803), but a date computed on the spot (a workspace's next due date, a late
fee's or an interest's clock, a filing walk-through's deadline, a home page's list) used to read the rule alone, so after an
extension a late fee could still be counted from the rule's date.

Each function here asks the engine for the rule's date and `due_date_extensions.in_force` for the date in force, passing the
obligation's own type and period start exactly as the calendar's generator writes them, so a date worked out here and the same
obligation on the calendar always agree. The generator itself keeps the rule's date: the database records it as the obligation's
statutory date and moves it, which is what lets a withdrawn extension put it back.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from domain import compliance_engine as ce
from domain.compliance.due_date_extensions import CLOCK_DEADLINE, EXTENSIONS, in_force

#: The quarter each TDS return covers, as its first day, for a financial year ending in `fye` (Rule 31A).
_TDS_QUARTER_START = {"Q1": (-1, 4), "Q2": (-1, 7), "Q3": (-1, 10), "Q4": (0, 1)}

#: The three TDS statement kinds the calendar keeps. One date per quarter whatever the form (Rule 31A(2)); an extension may still
#: reach one form and not another. The statement of tax COLLECTED is a kind apart, with dates of its own up to FY 2025-26 (Rule 31AA(2)).
TDS_RETURN_TYPES = ("TDS24Q", "TDS26Q", "TDS27Q")
TCS_RETURN_TYPE = "TDS27EQ"


def gst_period_start(period_year: int, period_month: int, frequency: str) -> date:
    """The first day of the period a return covers: its month, or for a quarterly filer the quarter's first month."""
    if frequency == ce.QUARTERLY:
        qy, qm = ce.gst_quarter_bounds(period_year, period_month)
        # gst_quarter_bounds gives the quarter's LAST month; its first is two before
        first = qm - 2
        return date(qy if first > 0 else qy - 1, first if first > 0 else first + 12, 1)
    return date(period_year, period_month, 1)


def gstr1(period_year: int, period_month: int, frequency: str = ce.MONTHLY, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    return in_force("GSTR1", gst_period_start(period_year, period_month, frequency),
                    ce.gstr1_due_date(period_year, period_month, frequency), state_code, clock=clock)


def gstr3b(period_year: int, period_month: int, frequency: str = ce.MONTHLY, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    return in_force("GSTR3B", gst_period_start(period_year, period_month, frequency),
                    ce.gstr3b_due_date(period_year, period_month, frequency, state_code), state_code, clock=clock)


def pmt06(period_year: int, period_month: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> Optional[date]:
    rule = ce.pmt06_due_date(period_year, period_month)
    return None if rule is None else in_force("PMT06", date(period_year, period_month, 1), rule, state_code, clock=clock)


def other_gst_return(form: str, period_year: int, period_month: int, state_code: Optional[str] = None, *, registration_ended_on: Optional[date] = None,
                     clock: str = CLOCK_DEADLINE) -> date:
    """GSTR-5, 6, 7 or 8 (`form` is the calendar's own key, GSTR7), each for one calendar month."""
    return in_force(form, date(period_year, period_month, 1), ce.other_gst_return_due_date(form, period_year, period_month, registration_ended_on), state_code, clock=clock)


def gstr9(financial_year_end: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    return in_force("GSTR9", date(financial_year_end - 1, 4, 1), ce.gstr9_due_date(financial_year_end), state_code, clock=clock)


def gstr9_latest(financial_year_end: int) -> date:
    """The latest due date any State's registration had for this year's annual return (POST-A-888). For a period counted FROM the due date
    where the registration is not known: FY 2017-18's date was 5 February 2020 in some States and 7 February in the rest, and a record is
    kept to the later of the two."""
    start = date(financial_year_end - 1, 4, 1)
    rule = ce.gstr9_due_date(financial_year_end)
    return max([rule] + [in_force("GSTR9", start, rule, state, clock=CLOCK_DEADLINE) for e in EXTENSIONS if e.obligation_type == "GSTR9"
                         and e.covers_from <= start <= e.covers_to for state in (e.state_codes or (None,))])


def itr(financial_year_end: int, *, is_audit: bool = False, has_transfer_pricing_report: bool = False,
        business_income_not_audited: bool = False, state_code: Optional[str] = None, clock: str = CLOCK_DEADLINE) -> date:
    rule = ce.itr_due_date(financial_year_end, is_audit=is_audit, has_transfer_pricing_report=has_transfer_pricing_report,
                           business_income_not_audited=business_income_not_audited)
    return in_force("ITR", date(financial_year_end - 1, 4, 1), rule, state_code, clock=clock)


def itr_resolved(resolved: dict, financial_year_end: int, state_code: Optional[str] = None, *,
                 clock: str = CLOCK_DEADLINE) -> dict:
    """`compliance_obligation_service.itr_due_date_for_client`'s answer with the date in force. That resolver decides WHICH of
    s.139(1)'s dates a client has, and the generator stores what it decides as the rule's date; this applies a recorded extension
    on top, keeps the rule's date beside it and says so in `basis`. The answer is unchanged where nothing extends it."""
    rule = date.fromisoformat(resolved["due_date"])
    moved = in_force("ITR", date(financial_year_end - 1, 4, 1), rule, state_code, clock=clock)
    if moved == rule:
        return resolved
    return {**resolved, "due_date": moved.isoformat(), "rule_due_date": rule.isoformat(),
            "basis": f"{resolved.get('basis') or ''} Extended from {_date_text(rule)} to {_date_text(moved)} by a recorded "
                     f"notification.".strip()}


def itr_extended_from(financial_year_end: int, shown: date, **kind) -> str:
    """" (extended from <the rule's date> by CBDT <notification>)" where a recorded extension moved the s.139(1) date `shown` for this
    year and kind (`itr`'s keywords), else "" (POST-A-718): a date shown that is not the one the section states says why."""
    rule = ce.itr_due_date(financial_year_end, **kind)
    if shown == rule:
        return ""
    from domain.compliance.due_date_extensions import extended_by
    number = extended_by("ITR", date(financial_year_end - 1, 4, 1), shown)
    return f" (extended from {rule.strftime('%d %b %Y')} by CBDT {number})"


def tax_audit_report(financial_year_end: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE,
                     has_transfer_pricing_report: bool = False) -> date:
    return in_force("TAX_AUDIT", date(financial_year_end - 1, 4, 1),
                    ce.tax_audit_report_due_date(financial_year_end, has_transfer_pricing_report), state_code, clock=clock)


def tax_audit_extended_note(financial_year_end: int) -> Optional[str]:
    """Which of the year's two audit dates (the s.44AB report and the s.139(1) return where audit applies) a recorded extension moved,
    from what and by which notification, or None where neither moved (POST-A-718): a screen that shows an extended date says so."""
    from domain.compliance.due_date_extensions import extended_by
    start = date(financial_year_end - 1, 4, 1)
    moved = []
    report, rule_report = tax_audit_report(financial_year_end), ce.tax_audit_report_due_date(financial_year_end)
    if report != rule_report:
        moved.append(("the report", rule_report, extended_by("TAX_AUDIT", start, report)))
    ret, rule_return = itr(financial_year_end, is_audit=True), ce.itr_due_date(financial_year_end, is_audit=True)
    if ret != rule_return:
        moved.append(("the return", rule_return, extended_by("ITR", start, ret)))
    if not moved:
        return None
    if len({by for _, _, by in moved}) == 1:
        return f"Extended by CBDT {moved[0][2]}: " + "; ".join(f"{what} from {_date_text(was)}" for what, was, _ in moved) + "."
    return "Extended: " + "; ".join(f"{what} from {_date_text(was)} by CBDT {by}" for what, was, by in moved) + "."


def tds_quarter_start(quarter: str, financial_year_end: int) -> date:
    dy, month = _TDS_QUARTER_START[quarter]
    return date(financial_year_end + dy, month, 1)


def tds_return(quarter: str, financial_year_end: int, obligation_type: Optional[str] = None,
               state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    """One TDS statement's date, or the TCS statement's where that is the one named. With no form named, the EARLIEST date in force across
    the three TDS ones: a list that names no form must not show the later date one form was given while another kept the rule's."""
    rule = (ce.tcs_statement_due_date if obligation_type == TCS_RETURN_TYPE else ce.tds_return_due_date)(quarter, financial_year_end)
    start = tds_quarter_start(quarter, financial_year_end)
    kinds = (obligation_type,) if obligation_type else TDS_RETURN_TYPES
    return min(in_force(k, start, rule, state_code, clock=clock) for k in kinds)


def tds_return_due_dates_for_fy(financial_year_end: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> list[dict]:
    return [{"quarter": q, "due_date": tds_return(q, financial_year_end, state_code=state_code, clock=clock)} for q in ("Q1", "Q2", "Q3", "Q4")]


def tds_deposit(period_year: int, period_month: int, obligation_type: str = "TDS_NON_SALARY_DEPOSIT",
                state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    return in_force(obligation_type, date(period_year, period_month, 1), ce.tds_deposit_due_date(period_year, period_month),
                    state_code, clock=clock)


def tcs_deposit(period_year: int, period_month: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    """Tax a client collected from its buyers in the month (POST-A-590): a deposit and a challan of its own, so an extension of its own."""
    return in_force("TCS_DEPOSIT", date(period_year, period_month, 1), ce.tcs_deposit_due_date(period_year, period_month), state_code, clock=clock)


def salary_tds_deposit(wage_year: int, wage_month: int, paid_on: Optional[date] = None, state_code: Optional[str] = None, *,
                       clock: str = CLOCK_DEADLINE) -> date:
    """The salary TDS deposit of a wage month, dated from the day its salary was paid (`ce.salary_tds_deposit_due_date`,
    POST-A-466), with a recorded extension applied the way the calendar applies one to the stored obligation."""
    return in_force("TDS_SALARY_DEPOSIT", date(wage_year, wage_month, 1),
                    ce.salary_tds_deposit_due_date(wage_year, wage_month, paid_on), state_code, clock=clock)


def epf_deposit(period_year: int, period_month: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    return in_force("EPF_DEPOSIT", date(period_year, period_month, 1), ce.epf_deposit_due_date(period_year, period_month),
                    state_code, clock=clock)


def esi_deposit(period_year: int, period_month: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    return in_force("ESI_DEPOSIT", date(period_year, period_month, 1), ce.esi_deposit_due_date(period_year, period_month),
                    state_code, clock=clock)


#: payroll_deposit_due_dates' labels, as the calendar's generator keys them.
_PAYROLL_TYPE = {"EPF contribution": "EPF_DEPOSIT", "ESI contribution": "ESI_DEPOSIT", "TDS on salary": "TDS_SALARY_DEPOSIT"}


def payroll_deposit_due_dates(period_year: int, period_month: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> list[dict]:
    out = []
    for d in ce.payroll_deposit_due_dates(period_year, period_month):
        out.append({**d, "due_date": in_force(_PAYROLL_TYPE[d["label"]], date(period_year, period_month, 1), d["due_date"],
                                              state_code, clock=clock)})
    return sorted(out, key=lambda d: d["due_date"])


def professional_tax_for_month(state: str, wage_year: int, wage_month: int, how_often: Optional[str] = None, *,
                               clock: str = CLOCK_DEADLINE) -> Optional[dict]:
    """The row by which one month's professional tax is paid (`ce.professional_tax_date_for_month`), or None where there is no date.
    The state is in the obligation's own key, so an extension of it needs no state code."""
    row = ce.professional_tax_date_for_month(state, wage_year, wage_month, how_often)
    return row and {**row, "due_date": in_force(ce.PT_OBLIGATION_TYPES[(state, row["kind"])], row["period_start"], row["due_date"],
                                                clock=clock)}


def greater_chennai_deposit(half_year_start: date, *, clock: str = CLOCK_DEADLINE) -> date:
    """The day the Greater Chennai Corporation's professional tax for one half-year is paid by (`ce.greater_chennai_pt_due_date`)."""
    return in_force(ce.GREATER_CHENNAI_PT_TYPE, half_year_start, ce.greater_chennai_pt_due_date(half_year_start), clock=clock)


def lwf_deposit(state: str, period_start: date, paid_by: date, *, clock: str = CLOCK_DEADLINE) -> date:
    """The day a State's Labour Welfare Fund for one period is paid by: `paid_by` is its Act's own day (`lwf.Act.paid_by`)."""
    return in_force(ce.LWF_OBLIGATION_TYPES[state], period_start, paid_by, clock=clock)


def advance_tax_due_dates(financial_year_end: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> list[dict]:
    """Each instalment's period start is its own rule date, as the generator writes it. The engine gives the dates as ISO text,
    and so does this, so a reader that showed them shows them unchanged."""
    out = []
    for i in ce.advance_tax_due_dates(financial_year_end):
        rule = date.fromisoformat(str(i["due_date"]))
        out.append({**i, "due_date": in_force("ADVANCE_TAX", rule, rule, state_code, clock=clock).isoformat()})
    return out


_MCA_TYPE = {"ADT-1": "MCA_ADT1", "AOC-4": "MCA_AOC4", "MGT-7": "MCA_MGT7"}


def mca(agm_date: date, form_type: str, financial_year_end: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    """An ROC filing's date from the AGM, for the financial year the AGM adopts (period start 1 April, as the generator writes)."""
    return in_force(_MCA_TYPE[form_type], date(financial_year_end - 1, 4, 1), ce.mca_due_date(agm_date, form_type), state_code, clock=clock)


def opc_financial_statements(financial_year_end: int, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    """AOC-4 of a One Person Company: counted from the close of the year and not from a meeting (s.137(1), third proviso)."""
    return in_force("MCA_AOC4", date(financial_year_end - 1, 4, 1), ce.opc_financial_statements_due_date(financial_year_end),
                    state_code, clock=clock)


def mca_for_agm(agm_date: date, form_type: str, state_code: Optional[str] = None, *, clock: str = CLOCK_DEADLINE) -> date:
    """An ROC filing's date where only the AGM is known. The year it is filed under is the one the calendar names for that AGM
    (`compliance_obligation_service.financial_year_of_agm`, the same rule, held to it by a test): the year that ended on the
    31 March before a meeting held from 1 April to 31 December. An AGM in January to March adopts no year that rule can name, so
    no extension can be matched to it and the rule's date is given."""
    if agm_date.month < 4:
        return ce.mca_due_date(agm_date, form_type)
    return mca(agm_date, form_type, agm_date.year, state_code, clock=clock)


def _date_text(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def charged_from_note(what: str, deadline: date, charged_from: date) -> Optional[str]:
    """The sentence an answer carries when the date shown is an extension's and a figure is still charged from the rule's date,
    because the extension's notification does not say it moves that figure's clock too. None when the two agree."""
    if charged_from >= deadline:
        return None
    return (f"The due date was extended to {_date_text(deadline)} by a recorded notification that does not say it moves the "
            f"{what} as well, so the {what} is counted from {_date_text(charged_from)}, the date the rule sets.")
