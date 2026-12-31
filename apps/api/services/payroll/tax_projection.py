"""What the coming months' payslips will deduct as tax, worked by the function the run pays from."""

from fastapi import HTTPException
from typing import Any, Optional
from datetime import date
from core.authz import assert_client_access
from services import employer_nps_service, pay_head_service, personal_data_access
import calendar
from domain.tds.provisions import provision
from services import greater_chennai_tax_service, yearly_professional_tax_service
from core import db_provider
from domain.payroll import opening_position as opening_domain
from domain.payroll import other_employer as other_employer_domain
from models.fy import FYLabel
from services.compliance_obligation_service import fy_months
from domain.money_sentence import rupee_text
from domain.payroll.run_status import PAYROLL_RELEASED as _PAYROLL_RELEASED
from services.payroll import contributions, pay_revisions, payroll_scope, pt_schedule, slip_engine, slip_inputs

_db = db_provider.service_db


# ─── Statutory position, computed here rather than in the browser ─────────────

def tds_projection(*, client_id: str, employee_id: str, financial_year: FYLabel, current_user: dict):
    """The STAFF door onto one employee's §192 projection.

    The computation itself is `compute_tds_projection` below, because an
    employee may now ask for their own through `routers/portal_employee.py`
    (PAY-26) and two implementations of a withholding figure is the thing this
    endpoint exists to have undone once already. This door decides only WHO may
    ask: rbac, then the caller's assignment scope.
    """
    assert_client_access(current_user, client_id)
    try:
        projection = compute_tds_projection(
            _db(), firm_id=current_user["firm_id"], client_id=client_id,
            employee_id=employee_id, fy=financial_year)
    except EmployeeNotFound:
        # The employee door answers 403 for the same condition, because there the id came from the principal and a miss means the principal is
        # wrong, not the request.
        raise HTTPException(status_code=404, detail="Employee not found") from None
    personal_data_access.record(current_user, kind="payroll", what="an employee's projected tax for the year",
                                route="/api/payroll/tds-projection", client_id=client_id,
                                record_type="payroll_employee", record_id=employee_id)
    return projection


class EmployeeNotFound(Exception):
    """No such employee under this firm and client.

    Its own exception rather than a return value, because the two doors owe
    DIFFERENT answers — 404 for staff, 403 for an employee — and
    a sentinel return is one `if` away from being read as a real projection of
    zero.
    """


def compute_tds_projection(db, *, firm_id: str, client_id: str,
                           employee_id: str, fy: str) -> dict:
    """One employee's §192 withholding for a financial year, month by month.

    NO AUTHORISATION HAPPENS HERE and that is deliberate: this function is
    reached by a staff caller who has passed rbac and an assignment check, and
    by an employee resolved to their OWN ids by `get_current_portal_employee`.
    Putting a check inside would have to know which, and a function that asks
    "who is this?" from ids alone is the shape that gets it wrong.

    THIS EXISTS BECAUSE THE FRONTEND WAS COMPUTING IT (PAY-10), and the copy
    it replaces is the same story /statutory-position tells one screen over.
    `lib/services/payrollTdsEstimate.ts` carried its own slab ladder, its own
    §87A rebate and its own §2(29C) surcharge brackets, hard-coded to FY
    2025-26 and deliberately not FY-versioned — its own docstring said so.
    Four things followed from that:

      * IT IS LAST YEAR'S LADDER. Nothing moves those constants when a Finance
        Act does, so from 1 April the projection is confidently wrong and
        nothing says which year it computed.
      * NO OLD REGIME. §115BAC(1A) makes the new regime the default, but an
        employee who intimates the old one under CBDT Circular 04/2023 is
        withheld on it, and this projected the new-regime figure for them.
      * NO DECLARATION. §10(13A), §80C, §80D and the rest never entered it, so
        an employee who had proved ₹1,50,000 of §80C was still shown the
        undeclared figure.
      * NO §192(3). The whole projection was annual-tax-over-twelve, which is
        the arithmetic §192(3) exists to displace: it is the sub-section that
        makes a December declaration work at all.

    So this answers off `_compute_slip` — the SAME function the payroll run
    pays from — rather than a second engine. What comes back is the run's own
    figure for a month it has not run yet.

    WHAT IT DOES NOT SEE, AND SAYS SO
        A projection has no attendance, no one-time earnings not yet decided
        and no perquisite not yet valued. Attendance is deliberate: LOP is a
        fact about a month that has happened, and assuming a full month is the
        only honest assumption about one that has not. The one-time and
        perquisite figures ALREADY RECORDED for the year do reach it, through
        the same readers the run uses; what cannot is a bonus nobody has
        decided, and `gaps` says that rather than implying the year is settled.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """

    # BOTH ids, always. The employee door supplies them from the resolved
    # principal, so this triple is what makes an employee unable to read
    # another client's row even if their own client_id were ever wrong.
    emps = (db.table("payroll_employees").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("id", employee_id).execute().data) or []
    if not emps:
        raise EmployeeNotFound(employee_id)

    months = [f"{y:04d}-{m:02d}" for y, m in fy_months(fy)]
    gaps: list[str] = []

    # What each month of the year ACTUALLY carried, from released runs only.
    # A draft run has deducted nothing (PAY-04) and showing its figure as
    # actual would credit the employee with tax nobody withheld.
    runs = (db.table("payroll_runs").select("id, month, status")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_PAYROLL_RELEASED)).execute().data) or []
    run_month = {r["id"]: r.get("month") for r in runs
                 if r.get("month") and payroll_scope._fy_for_month(r["month"]) == fy}
    actual: dict[str, dict] = {}
    if run_month:
        slips = (db.table("payroll_slips")
                 .select("run_id, employee_id, gross_paise, tds_paise, one_time_earnings_paise, one_time_taxable_paise, own_earnings_paise, "
                         "own_taxable_paise")
                 .in_("run_id", list(run_month))
                 .eq("employee_id", employee_id).execute().data) or []
        for sl in slips:
            mo = run_month.get(sl.get("run_id"))
            if mo:
                actual[mo] = {"gross_paise": int(sl.get("gross_paise") or 0), "salary_paise": slip_inputs._salary_paid(sl),
                              "tds_paise": int(sl.get("tds_paise") or 0)}

    # The FIRST month with no released slip is the one the projection is FOR.
    # §192(3) spreads what is left over the months that remain, so that single
    # figure IS the projection for every remaining month — computing each one
    # separately would re-spread an already-spread number.
    # AN OPENING POSITION covers the months before the product ran payroll for this client (POST-A-082): they are not
    # "to come", they have no slip, and what they carried is added to what was deducted and paid.
    opening = next((opening_domain.as_opening(r) for r in slip_inputs._opening_positions(db, firm_id, client_id, fy)
                    if str(r["employee_id"]) == str(employee_id)), None)
    opening_first = opening.first_month if opening else None
    # A MONTH BEFORE THE EMPLOYEE JOINED IS NOT A MONTH TO COME (POST-A-876): nothing is paid for it, so it is neither projected
    # nor counted among the months the year's tax is spread over. Only for a joining date that falls inside this year; one that
    # cannot be read keeps all twelve months, which is `_months_employed_in_fy`'s own direction.
    employed = slip_inputs._months_employed_in_fy(emps[0].get("joining_date"), fy)
    joined_month = months[12 - employed] if 0 < employed < 12 else None
    next_month = next((mo for mo in months if mo not in actual and (opening_first is None or mo >= opening_first)
                       and (joined_month is None or mo >= joined_month)), None)

    deducted = sum(a["tds_paise"] for a in actual.values()) + (opening.tds_paise if opening else 0)
    months_paid = len(actual) + (opening.months_paid if opening else 0)

    projected_monthly = 0
    projected_gross = 0
    other_employer = None
    if next_month is None:
        gaps.append(
            f"Every month of FY {fy} has a released payroll run, so there is "
            f"nothing left to project — the figures below are what was actually "
            f"deducted.")
    else:
        y, m = int(next_month[:4]), int(next_month[5:7])
        emp = pay_revisions._pay_in_force(pay_head_service.put_on_all(db, firm_id, client_id, next_month, emps)[0],
                            pay_revisions._salary_in_force(db, firm_id, client_id, next_month))
        emp = employer_nps_service.put_nps_on_all(db, firm_id, client_id, next_month, [emp])[0]
        declarations = slip_inputs._declarations_for_run(db, firm_id, client_id, fy)
        decl = declarations.get(employee_id)
        if decl is None:
            gaps.append(
                "No submitted tax declaration for this employee, so the "
                f"projection is the default of {provision('default_regime', fy_label=fy)} — new regime, standard "
                "deduction only. A declaration submitted later changes it, and "
                f"{provision('salary_catch_up', fy_label=fy, short=True)} then settles the difference inside the year.")
        # What the employee furnished of salary from another employer, as the RUN for this month would read it: the same
        # reader, the same month, so the projection stays the run's own figure. A failed read is said, never a nil.
        reported = slip_inputs._other_employer_reported(db, firm_id, client_id, next_month, fy)
        slip = slip_engine._compute_slip(
            emp, None, fy=fy, pt_month=m,
            esi_covered_at_period_start=False,
            declaration=decl,
            tds_already_deducted_paise=deducted,
            months_already_paid=months_paid,
            gross_already_paid_paise=sum(a["salary_paise"] for a in actual.values()) + (opening.gross_paise if opening else 0),
            months_employed_in_fy=slip_inputs._months_employed_in_fy(emp.get("joining_date"), fy),
            firm_pt_slabs=pt_schedule._read_firm_pt_slabs(db, firm_id),
            pt_on=date(y, m, calendar.monthrange(y, m)[1]),
            perquisites_paise=slip_inputs._perquisites_for_run(db, firm_id, client_id, fy).get(employee_id, 0),
            one_time=None,
            client_pf=contributions._client_pf(db, firm_id, client_id),
            other_employer=reported[0].get(str(employee_id)),
            chennai=greater_chennai_tax_service.positions(
                db, firm_id=firm_id, client_id=client_id, month=next_month, employees=[emp]).get(str(employee_id)),
            pt_so_far=yearly_professional_tax_service.so_far(
                db, firm_id=firm_id, client_id=client_id, month=next_month, employees=[emp]).get(str(employee_id)),
        )
        other_employer = _other_employer_in_projection(slip, reported, str(employee_id), emp.get("name"), next_month, fy, gaps)
        projected_monthly = int(slip.get("tds_paise") or 0)
        # The GROSS the projection rests on, served too. The screen showed an
        # "Est. Annual Gross" of its own — the last slip's gross times twelve,
        # which is wrong for a mid-year joiner and for anyone whose pay was
        # revised. This is the figure _compute_slip actually estimated on.
        projected_gross = int(slip.get("gross_paise") or 0)
        gaps.append(
            "A projected month assumes a full month's attendance, and no "
            "one-time earning or perquisite beyond what is already recorded "
            f"for the year. The year's tax is estimated on salary ({provision('salary_estimate', fy_label=fy)}), and a payment nobody "
            f"has decided yet is not salary — {provision('salary_catch_up', fy_label=fy, short=True)} picks it up in the month "
            "it is actually paid.")

    rows: list[dict[str, Any]] = []
    for mo in months:
        a = actual.get(mo)
        before_opening = opening_first is not None and mo < opening_first and a is None
        before_joining = joined_month is not None and mo < joined_month and a is None and not before_opening
        rows.append({
            "month": mo,
            "actual": a is not None or before_opening,
            # Not employed here yet: no pay, no tax and nothing projected, sent as null and said by the flag.
            "before_joining": before_joining,
            # A month before the product ran carries no figure of its own: its pay is the opening position's, IN TOTAL, so
            # the month's own gross and tax are unknown and are sent as null, never as a paid zero. A screen shows the
            # position's totals (`opening_position`) once, beside the months it covers.
            "opening": before_opening,
            "gross_paise": a["gross_paise"] if a else (None if before_opening or before_joining else projected_gross),
            "tds_paise": a["tds_paise"] if a else (None if before_opening or before_joining else projected_monthly),
        })

    remaining = sum(1 for r in rows if not r["actual"] and not r["before_joining"])
    return {
        "financial_year": fy,
        "employee_id": employee_id,
        "months": rows,
        "deducted_so_far_paise": deducted,
        "months_paid": months_paid,
        "projected_monthly_paise": projected_monthly,
        "projected_monthly_gross_paise": projected_gross,
        # The year's estimate is what has been withheld plus what the spread
        # will withhold — NOT twelve times the monthly figure, which double
        # counts the months already run.
        "estimated_annual_tds_paise": deducted + projected_monthly * remaining,
        "estimated_annual_gross_paise": sum(r["gross_paise"] or 0 for r in rows) + (opening.gross_paise if opening else 0),
        "opening_position": ({"first_month_here": opening.first_month, "months_paid": opening.months_paid,
                              "gross_paise": opening.gross_paise, "tds_paise": opening.tds_paise} if opening else None),
        # What another employer reported and the projected month took in (POST-A-084); None where nothing counts.
        "other_employer": other_employer,
        "gaps": gaps,
    }


def _other_employer_in_projection(slip: dict, reported: tuple, employee_id: str, name, month: str, fy: str,
                                  gaps: list) -> Optional[dict]:
    """What the projection says about salary reported from another employer, and the sentences it adds to `gaps`."""
    by_employee, unread = reported
    if unread:
        gaps.append("The records of salary from another employer could not be read, so this projection is on this employer's "
                    "salary alone.")
        return None
    r = by_employee.get(employee_id)
    if r is None:
        return None
    form, rule, section = other_employer_domain.form_for(fy)
    held = bool(other_employer_domain.floor_applies(fy)
                and int(slip.get("tds_with_other_employer_paise") or 0) < int(slip.get("tds_on_own_salary_alone_paise") or 0))
    if held:
        gaps.append(other_employer_domain.held_sentence(
            name or "This employee", month, int(slip.get("tds_with_other_employer_paise") or 0),
            int(slip.get("tds_on_own_salary_alone_paise") or 0)))
    else:
        gaps.append(
            f"The projection takes into account {rupee_text(r.salary_paise)} of salary and {rupee_text(r.tds_paise)} of tax "
            f"reported from {r.employers} other employer{'s' if r.employers != 1 else ''} ({form}, {rule}; {section}): the "
            f"salary is added to the year's estimate and the tax to what has been deducted.")
    return {"form": form, "employers": r.employers, "salary_paise": r.salary_paise, "tds_paise": r.tds_paise,
            "professional_tax_paise": r.professional_tax_paise,
            "tds_with_other_employer_paise": slip.get("tds_with_other_employer_paise"),
            "tds_on_own_salary_alone_paise": slip.get("tds_on_own_salary_alone_paise"),
            "held_at_own_salary": held}
