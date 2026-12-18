"""The section 80JJAA / section 146 working for one client and year, with its facts taken from payroll (POST-A-610).

The rule is `domain/income_tax/section_80jjaa.py`. This module only gathers what that rule is worked from:

  * FROM PAYROLL, where the client's payroll is kept here: who joined in the year (and who joined in the year before with
    fewer than the minimum days, whom the deeming proviso brings into this year), each one's days of employment in the year
    (joining date to leaving date, the leaving date from the full and final settlement), each month's emoluments (the gross
    on the slips of released runs; employer PF and pension contributions are never in the gross, and the settlement's lump
    sums are not read), whether they participate in the provident fund (an EPF scheme is a recognised provident fund by
    s.2(38) of the 1961 Act), the number employed on each year-end, and whether each run was paid through a bank account.
  * FROM THE CA, always: the business's own facts, whether the Government pays the entire EPS contribution for anyone, and
    whether every payment through the bank was by account payee cheque or draft, ECS or a prescribed electronic mode. Payroll
    records that a run was paid from a bank account, not how, so that is confirmed and never assumed.
  * A HEADCOUNT THE CA TYPES OUTRANKS PAYROLL'S, because payroll here may not hold everyone the business employs; the answer
    says which was used.

Nothing is stored: the working is recomputed on every read from the books and the answers the screen sends.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds
from domain.income_tax import section_80jjaa as rule

#: `payroll_runs.status` values that mean the emoluments are paid or payable (the pair the bonus register reads).
RELEASED_RUN_STATUSES = ("finalized", "paid")


@dataclass
class YearAnswers:
    """What the CA says about one year that payroll cannot."""
    first_year_of_new_business: bool = False
    #: True once the CA has accepted payroll's two headcounts; a typed number is an answer by itself.
    headcount_confirmed: bool = False
    employees_on_preceding_year_end: Optional[int] = None
    employees_on_year_end: Optional[int] = None
    #: True once the CA has ticked every employee for whom the Government pays the entire EPS contribution (none, if none).
    eps_confirmed: bool = False
    government_pays_entire_eps: set[str] = field(default_factory=set)
    #: True once the CA has said how the year's emoluments were paid; the keys are those paid otherwise.
    payments_confirmed: bool = False
    paid_otherwise: set[str] = field(default_factory=set)


def _day(value: Any) -> Optional[date]:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        # Not a date: the employee has no joining or leaving day to work from, and `year_facts` names them in
        # `source["without_joining_date"]` rather than counting them on a guess.
        return None


def _days_in(start: date, end: date, joined: Optional[date], left: Optional[date]) -> int:
    first = max(start, joined) if joined else start
    last = min(end, left) if left else end
    return max(0, (last - first).days + 1)


def _employed_on(day: date, joined: Optional[date], left: Optional[date]) -> bool:
    return joined is not None and joined <= day and (left is None or left >= day)


def _bounds(fy: str) -> tuple[date, date]:
    start, end = fy_bounds(fy)
    return date.fromisoformat(str(start)[:10]), date.fromisoformat(str(end)[:10])


def read_payroll(db, *, firm_id: str, client_id: str, financial_years: list[str]) -> dict:
    """The employees, leaving dates and each month's gross for the years asked, in three reads and one more per run set."""
    employees = fetch_all(
        lambda: privileged_for(db).table("payroll_employees")
        .select("id, name, employee_code, joining_date, pf_applicable")
        .eq("firm_id", firm_id).eq("client_id", client_id),
        key="id", label="s80jjaa.employees")
    settlements = fetch_all(
        lambda: privileged_for(db).table("payroll_settlements").select("id, employee_id, leaving_date")
        .eq("firm_id", firm_id).eq("client_id", client_id),
        key="id", label="s80jjaa.settlements")
    first = min(str(fy_bounds(fy)[0])[:7] for fy in financial_years)
    last = max(str(fy_bounds(fy)[1])[:7] for fy in financial_years)
    runs = fetch_all(
        lambda: privileged_for(db).table("payroll_runs").select("id, month, status, paid_at, paid_from_account_id")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .in_("status", list(RELEASED_RUN_STATUSES))
        .gte("month", first).lte("month", last),
        key="id", label="s80jjaa.runs")
    run_ids = [str(r["id"]) for r in runs]
    # `payroll_slips` has no firm_id; it is scoped through its run, which the read above carries.
    slips = fetch_all(
        lambda: privileged_for(db).table("payroll_slips").select("id, run_id, employee_id, gross_paise")
        .in_("run_id", run_ids),
        key="id", label="s80jjaa.slips") if run_ids else []
    left: dict[str, date] = {}
    for s in settlements:
        d = _day(s.get("leaving_date"))
        eid = str(s.get("employee_id"))
        if d and (eid not in left or d > left[eid]):
            left[eid] = d
    return {"employees": employees, "left": left, "runs": runs, "slips": slips}


def _months(payroll: dict, fy: str) -> tuple[dict[str, dict[str, int]], dict[str, set[str]], dict[str, int]]:
    """(employee -> month -> gross, employee -> runs not paid through a bank, counts of the year's runs by how they were paid)."""
    start, end = (str(x)[:7] for x in fy_bounds(fy))
    runs = {str(r["id"]): r for r in payroll["runs"] if start <= str(r.get("month") or "") <= end}
    gross: dict[str, dict[str, int]] = {}
    unpaid: dict[str, set[str]] = {}
    for s in payroll["slips"]:
        run = runs.get(str(s.get("run_id")))
        if run is None:
            continue
        eid, month = str(s.get("employee_id")), str(run.get("month"))
        gross.setdefault(eid, {})
        gross[eid][month] = gross[eid].get(month, 0) + int(s.get("gross_paise") or 0)
        if not (run.get("paid_at") and run.get("paid_from_account_id")):
            unpaid.setdefault(eid, set()).add(month)
    counts = {"runs": len(runs), "paid_through_a_bank_account": sum(
        1 for r in runs.values() if r.get("paid_at") and r.get("paid_from_account_id"))}
    return gross, unpaid, counts


def year_facts(payroll: dict, fy: str, answers: YearAnswers, *, apparel_footwear_leather: bool) -> tuple[rule.YearFacts, dict]:
    """The year's facts for the rule, and what the screen is told about where each came from."""
    start, end = _bounds(fy)
    prev_start, prev_end = _bounds(rule.fy_label(start.year - 1))
    need = rule.minimum_days(apparel_footwear_leather)
    gross, unpaid, counts = _months(payroll, fy)
    left = payroll["left"]

    candidates: list[rule.Employee] = []
    without_joining_date: list[str] = []
    on_before = on_after = 0
    for e in payroll["employees"]:
        eid = str(e["id"])
        joined, gone = _day(e.get("joining_date")), left.get(eid)
        on_before += _employed_on(prev_end, joined, gone)
        on_after += _employed_on(end, joined, gone)
        if joined is None:
            without_joining_date.append(str(e.get("name") or e.get("employee_code") or eid))
            continue
        joined_this_year = start <= joined <= end
        carried = prev_start <= joined <= prev_end and _days_in(prev_start, prev_end, joined, gone) < need
        if not (joined_this_year or carried):
            continue
        months = gross.get(eid, {})
        pays = None
        if answers.payments_confirmed:
            pays = eid not in answers.paid_otherwise
        candidates.append(rule.Employee(
            key=eid, name=str(e.get("name") or e.get("employee_code") or eid),
            days_employed=_days_in(start, end, joined, gone),
            monthly_emoluments_paise=[months[m] for m in sorted(months)],
            in_recognised_pf=e.get("pf_applicable") if isinstance(e.get("pf_applicable"), bool) else None,
            government_pays_entire_eps=(eid in answers.government_pays_entire_eps) if answers.eps_confirmed else None,
            paid_by_permitted_mode=pays,
            carried_from_previous_year=carried and not joined_this_year,
        ))

    before = answers.employees_on_preceding_year_end
    after = answers.employees_on_year_end
    # Payroll here may not hold everyone the business employed (a leaver from before its payroll came here is not in it),
    # so its headcount is used only once the CA accepts it; a typed number is an answer by itself.
    if before is None and answers.headcount_confirmed:
        before = on_before
    if after is None and answers.headcount_confirmed:
        after = on_after
    facts = rule.YearFacts(
        financial_year=fy, first_year_of_new_business=answers.first_year_of_new_business,
        employees_on_preceding_year_end=before, employees_on_year_end=after, candidates=candidates)
    source = {
        "payroll_headcount": {"preceding_year_end": on_before, "year_end": on_after},
        "headcount_from": {
            "preceding_year_end": "typed" if answers.employees_on_preceding_year_end is not None else (
                "payroll" if answers.headcount_confirmed else "not confirmed"),
            "year_end": "typed" if answers.employees_on_year_end is not None else (
                "payroll" if answers.headcount_confirmed else "not confirmed")},
        "runs": counts,
        "not_yet_paid": {k: sorted(v) for k, v in unpaid.items()},
        "carried": [c.key for c in candidates if c.carried_from_previous_year],
        "without_joining_date": without_joining_date,
    }
    return facts, source


def working(db, *, firm_id: str, client_id: str, financial_year: str, business: rule.BusinessFacts,
            answers: YearAnswers, stated_costs: dict[str, int]) -> dict:
    """One year's working and the deduction it gives, as the screen draws them."""
    start = int(financial_year[:4])
    years = [rule.fy_label(start - back) for back in range(rule.YEARS_OF_DEDUCTION)]
    payroll = read_payroll(db, firm_id=firm_id, client_id=client_id, financial_years=[rule.fy_label(start - 1), financial_year])
    kept_here = bool(payroll["employees"])
    facts, source = year_facts(payroll, financial_year, answers, apparel_footwear_leather=business.apparel_footwear_leather)
    if kept_here:
        year = rule.additional_employee_cost(facts, apparel_footwear_leather=business.apparel_footwear_leather)
    else:
        year = rule.YearAnswer(financial_year=financial_year, gaps=[
            "This client's payroll is not kept here, so nothing can be worked from it: state the year's additional employee "
            "cost from the accountant's report."])
    given: dict[str, Any] = {y: v for y, v in stated_costs.items() if y in years}
    if financial_year not in given:
        given[financial_year] = year
    deduction = rule.deduction_for_year(financial_year, business, given)
    names = {str(e["id"]): str(e.get("name") or e.get("employee_code") or e["id"]) for e in payroll["employees"]}
    return {
        "financial_year": financial_year,
        "provision": rule.provision(financial_year),
        "report_form": rule.report_form(financial_year),
        "payroll_kept_here": kept_here,
        "minimum_days": rule.minimum_days(business.apparel_footwear_leather),
        "monthly_limit_paise": rule.MONTHLY_EMOLUMENTS_LIMIT_PAISE,
        "year": _year_dict(year, facts),
        "source": {**source, "not_yet_paid": [{"employee": names.get(k, k), "months": v}
                                              for k, v in source["not_yet_paid"].items()]},
        "deduction": _deduction_dict(deduction),
        "stated_costs": {y: v for y, v in stated_costs.items() if y in years and y != financial_year},
        "earlier_years": years[1:],
    }


def _year_dict(y: rule.YearAnswer, facts: rule.YearFacts) -> dict:
    carried = {c.key for c in facts.candidates if c.carried_from_previous_year}
    by_key = {c.key: c for c in facts.candidates}
    return {
        "financial_year": y.financial_year,
        "cost_paise": y.cost_paise, "low_paise": y.low_paise, "high_paise": y.high_paise,
        "employees_on_preceding_year_end": facts.employees_on_preceding_year_end,
        "employees_on_year_end": facts.employees_on_year_end,
        "first_year_of_new_business": facts.first_year_of_new_business,
        "lines": [{"key": ln.key, "name": ln.name, "emoluments_paise": ln.emoluments_paise, "counted": ln.counted,
                   "reason": ln.reason, "open_point": ln.open_point, "carried_from_previous_year": ln.key in carried,
                   "days_employed": by_key[ln.key].days_employed if ln.key in by_key else None,
                   "months": len(by_key[ln.key].monthly_emoluments_paise) if ln.key in by_key else 0}
                  for ln in y.lines],
        "readings": y.readings, "gaps": y.gaps, "notes": y.notes,
    }


def _deduction_dict(d: rule.Deduction) -> dict:
    return {
        "financial_year": d.financial_year, "provision": d.provision, "report_form": d.report_form,
        "allowed": d.allowed, "deduction_paise": d.deduction_paise, "low_paise": d.low_paise, "high_paise": d.high_paise,
        "shares": [{"employment_year": s.employment_year, "cost_paise": s.cost_paise, "low_paise": s.low_paise,
                    "high_paise": s.high_paise, "share_paise": s.share_paise, "share_low_paise": s.share_low_paise,
                    "share_high_paise": s.share_high_paise, "source": s.source, "rests_on_reading": s.rests_on_reading}
                   for s in d.shares],
        "bars": d.bars, "gaps": d.gaps, "readings": d.readings,
    }
