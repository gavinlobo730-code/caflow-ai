"""Provident fund and ESI on a month's wages.

Employees' Provident Funds Scheme, 2026 para 18 (which replaced EPF Act s.6 and the 1952 Scheme on 29-06-2026): the employer pays 12% of the
PF wage, capped at the NOTIFIED wage ceiling (domain/payroll/statutory). ESI: 0.75% of wages from the employee and 3.25% from the employer.
"""

from typing import Any, NamedTuple, Optional
from datetime import date
from decimal import Decimal as _Decimal, ROUND_HALF_UP as _ROUND_HALF_UP
import logging
from services import pf_rate_service, voluntary_pf_service
from domain.payroll import employer_nps, pay_heads
from domain.payroll import voluntary_pf as voluntary_pf_domain
from domain.payroll import wage_base
from domain.payroll.statutory import esi_contribution_period
from domain.payroll import contribution_rate
from domain.payroll.contribution_rate import ClientPf, Reduced
from domain.payroll.statutory import rates_for as payroll_rates_for
from domain.payroll import gratuity as gratuity_domain
from domain.payroll import pf_wage_election as pf_election
from domain.payroll import pf_terms
from dataclasses import replace as _replace
from domain.payroll import opening_position as opening_domain
from domain.money_sentence import rupee_text, rupee_whole_text
from services.payroll import payroll_scope, slip_inputs

_logger = logging.getLogger("caflow.payroll")


def _to_nearest_rupee(paise: int) -> int:
    """Round a contribution to the nearest rupee, half up, in integer paise.

    EPFO requires each member's contributions to be rounded to the rupee, and
    the difference is not cosmetic: 8.33% of the ₹15,000 ceiling is ₹1,249.50,
    which is why every published EPF table says ₹1,250 EPS and ₹550 EPF rather
    than ₹1,249.50 and ₹550.50, and 8.33% of the ₹25,000 ceiling (from
    17-09-2026) is ₹2,082.50, which is ₹2,083 and not ₹2,082. Carrying the paise
    through would put a figure on the ECR that the portal does not accept and
    that no CA would recognise.

    Integer arithmetic throughout — CLAUDE.md's rule, and the reason this is not
    round(paise / 100) * 100.
    """
    return ((paise + 50) // 100) * 100


def _members_contributing_earlier_this_period(db, firm_id: str, client_id: str,
                                              month: str) -> set:
    """Employee ids who already contributed to ESI in this contribution period.

    ESI Rule 50's continuation only applies to someone who WAS covered when the
    period began — not to a new joiner who starts above the ceiling, who is
    simply outside the scheme. The distinction cannot be made from this month's
    wage, so it is made from the months already run.

    A failure here returns the empty set rather than raising: the run must still
    be computable, and the empty set is the conservative answer (nobody is kept
    in past the ceiling) rather than the one that over-deducts from people who
    were never covered.
    """
    # An opening position that SAYS the employee contributed earlier in the period the position's first month falls in
    # (POST-A-082). Only an explicit TRUE counts: an unknown is not a contribution. Read in its OWN try, so a position table
    # that cannot be read (before migration 641 is applied, or any failure) costs only what the positions say and never the
    # coverage the earlier runs below establish. And a first month of April or October opens its period, so a TRUE there
    # describes the previous period and is not counted (the validation refuses it; this holds a row written before it did).
    try:
        period = esi_contribution_period(month)
        opening_covered = {str(r["employee_id"]) for r in
                           slip_inputs._opening_positions(db, firm_id, client_id, payroll_scope._fy_for_month(month) or "")
                           if r.get("esi_contributed_earlier_in_period") is True
                           and opening_domain.applies(r, month)
                           and esi_contribution_period(str(r["first_month_here"])[:7]) == period
                           and opening_domain.esi_answer_can_be_yes(
                               date.fromisoformat(f"{str(r['first_month_here'])[:7]}-01"))}
    except Exception:
        _logger.exception("could not read the opening positions for ESI coverage %s %s", client_id, month)
        opening_covered = set()
    try:
        period = esi_contribution_period(month)
        # EVERY EARLIER RUN OF THE PERIOD, RELEASED OR NOT (POST-B-146, the owner's decision of 1-12-2026). Coverage is a fact
        # about the employee's WAGES in the period, and a run not yet released still records them: PAY-04 read released runs only,
        # so an employee covered in an earlier month whose run was still a draft or in review dropped out of the continuation the
        # month their wages crossed the ceiling, and ESI was under-deducted, which the employer owes with interest. Nothing is
        # refused for an unreleased month. A draft that is deleted takes its slips with it, and one that is recomputed rewrites
        # them, so what is read is the period's wages as they now stand. (`_tds_already_deducted_this_fy` still reads released runs
        # only: that one asks what was WITHHELD, which a draft has not done.)
        runs = (db.table("payroll_runs").select("id, month, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .execute().data) or []
        earlier = [r["id"] for r in runs
                   if r.get("month") and r["month"] < month
                   and esi_contribution_period(r["month"]) == period]
        if not earlier:
            return opening_covered
        slips = (db.table("payroll_slips").select("employee_id, esi_employee_paise, esi_employer_paise")
                 .in_("run_id", earlier).execute().data) or []
        # Either share: the law may leave one of them out (`_esi_shares_payable`) and the person is covered all the same.
        return opening_covered | {s["employee_id"] for s in slips
                                  if int(s.get("esi_employee_paise") or 0) > 0 or int(s.get("esi_employer_paise") or 0) > 0}
    except Exception:
        _logger.exception("could not read ESI coverage history for %s %s", client_id, month)
        return set()


def _voluntary_pf_chosen(db, firm_id: str, client_id: str, month: str) -> tuple[dict, bool]:
    """({employee id: the voluntary provident fund choice in force for the month}, whether the read FAILED). A draft is not failed by a read that did not
    come back: nothing is deducted for it and the run says so, as `_other_employer_reported` does."""
    try:
        return voluntary_pf_service.in_force_for(db, firm_id, client_id, month), False
    except Exception:
        _logger.exception("could not read the voluntary provident fund records for %s %s", client_id, month)
        return {}, True


def _with_voluntary_pf(slip: dict, choice, *, who: str, month: str, fy: str, pf_applicable: bool,
                       reduced: Optional[Reduced] = None) -> tuple[dict, list[str]]:
    """The slip with the employee's voluntary contribution in it, and what the run says about it (POST-A-806; the rule is `domain/payroll/voluntary_pf`)."""
    r = contribution_rate.rates(fy, int(month[5:7]), reduced)
    ceiling = r.ceiling_for(voluntary_pf_domain.pf_wages_of(slip))
    worked = voluntary_pf_domain.of_slip(choice, slip, who=who, month=month, pf_applicable=pf_applicable, ceiling_paise=ceiling,
                                         statutory_rate_bps=r.employee_rate_bps)
    return voluntary_pf_domain.added_to(slip, worked, ceiling_paise=ceiling, admin_rate_bps=r.admin_rate_bps), list(worked.said)


def _voluntary_pf_to_project(db, firm_id: str, client_id: str, month: str, gaps: list[str]) -> dict:
    """The choices in force, for the people the statutory position projects because no run has covered them. A read that failed is said, not shown as none."""
    chosen, unread = _voluntary_pf_chosen(db, firm_id, client_id, month)
    if unread:
        gaps.append("The voluntary provident fund contributions recorded for the client could not be read, so none is shown.")
    return chosen


def _pf_with_voluntary_projected(pf: dict, emp: dict, choice, *, gross: int, wages: int, esi_employee: int, elected: bool, month: str, fy: str,
                                 gaps: list[str], reduced: Optional[Reduced] = None) -> tuple[dict, int]:
    """(the projected provident fund with the voluntary part in it, that part). The run's own rule on what a projection knows: no tax and no loan recovery,
    so more is left of the wages here than the run will find, and a limit the run meets may not show."""
    slip = {"gross_paise": gross, "pf_wages_paise": wages, "pf_employee_paise": pf["employee"], "esi_employee_paise": esi_employee,
            "pf_admin_paise": pf["admin"], "net_paise": gross, "pf_on_actual_wages": elected}
    slip, said = _with_voluntary_pf(slip, choice, who=emp.get("name") or "An employee", month=month, fy=fy, pf_applicable=bool(emp.get("pf_applicable")),
                                    reduced=reduced)
    gaps.extend(said)
    return {**pf, "employee": slip["pf_employee_paise"], "admin": slip["pf_admin_paise"]}, slip["pf_voluntary_paise"]


def _voluntary_pf_gaps(slips: list[dict], by_id: dict, month: str, fy: str, chosen: dict, reduced: Optional[Reduced] = None) -> list[str]:
    """The same sentences asked of the STORED slips at the release, and a record that changed after a slip was computed."""
    if not chosen and not any(slip.get("pf_voluntary_paise") for slip in slips):
        return []
    r = contribution_rate.rates(fy, int(month[5:7]), reduced)
    out: list[str] = []
    for slip in slips:
        i = str(slip.get("employee_id"))
        emp = by_id.get(i) or {}
        out.extend(voluntary_pf_domain.release_gaps(
            chosen.get(i), slip, who=emp.get("name") or "An employee", month=month, pf_applicable=bool(emp.get("pf_applicable")),
            ceiling_paise=r.ceiling_for(voluntary_pf_domain.pf_wages_of(slip)), statutory_rate_bps=r.employee_rate_bps))
    return out


def _compute_pf(pf_wages_paise: int, fy: Optional[str] = None,
                eps_eligible: bool = True,
                on_actual_wages: bool = False,
                month: Optional[int] = None,
                reduced: Optional[Reduced] = None,
                higher_pension: bool = False) -> dict:
    """
    PF per the Employees' Provident Funds Scheme, 2026 para 18 (G.S.R. 525(E), in force from 29-06-2026, replacing §6 of the 1952 Act and
    the 1952 Scheme), SPLIT as the Employees' Pension Scheme, 2026 requires.

    Para 18 sets the employee's contribution at 12% of the "wages payable", and the employer matches it. The wage ceiling applies to
    that same PF wage, not to Basic alone — task #229 fixed a caller that passed basic_paise only and silently under-computed both
    halves for anyone with a nonzero da_percent. THE CEILING IS THE NOTIFIED ONE, FOR THE WAGE MONTH (POST-A-516): Rs 15,000 up to
    August 2026 and Rs 25,000 from October 2026, resolved by domain/payroll/statutory.pf_rates_for_month from `month`; the month the
    change falls inside (September 2026) is worked in two parts, each under its own ceiling (`PFRates.ceiling_for`, EPFO's FAQs
    questions 7 to 9, POST-A-906). No retaining allowance is
    modelled here (it is not on the employee master), so pf_wages_paise is the wage base wage_base.py works out.

    WHAT CHANGED, AND WHY IT MATTERS BEYOND THE LEDGER

    This used to return a flat {"employee": 12%, "employer": 12%}. The
    employee's 12% is indeed all EPF, but the EMPLOYER's 12% is not: the Employees' Pension Scheme, 2026 para 4(1) takes 8.33% of the
    wages, up to the notified wage ceiling, out of it for the pension fund (Rs 1,250 at Rs 15,000, Rs 2,083 at Rs 25,000), and only
    the remainder stays in EPF. At or below the ceiling that is 8.33% pension + 3.67% provident fund; above it the pension amount stops
    rising and the EPF half absorbs the rest. (The Central Government's own 1.16%, limited to Rs 15,000 by G.S.R. 890(E), is not the
    employer's and is posted by nobody here.)

    Lumping the two together is not merely an imprecise trial balance. The
    EPFO's ECR return carries EPF wages, EPS wages, the EPF contribution, the
    EPS contribution and the difference between them as separate columns per
    member, so a single employer figure cannot produce a valid return at all.

    EDLI (0.5%, the insurance rate being "as notified": owner list S49) and administrative charges (0.5%) are returned too.
    Both are employer costs OUTSIDE the 12% and are deducted from nobody. The
    admin charge carries a minimum of ₹500 per ESTABLISHMENT per month, which no
    single payslip can settle — the per-employee 0.5% is computed here and the
    floor is applied when the run is totalled. EDLI admin has been nil since
    01-04-2017.

    Rates come from domain/payroll/statutory.py, versioned by FY, and the three ceilings by wage month.

    `on_actual_wages` (payroll-22) is the employer's recorded ELECTION to
    contribute on the whole PF wage rather than on the ceiling — paragraph 9(4) of the Employees' Provident Funds Scheme, 2026 (which
    replaced para 26(6) of the 1952 Scheme), a joint option in writing of employee and employer: nothing here checks that the option
    exists. It is decided by
    domain/payroll/pf_wage_election.applies and never inferred from the wage.
    ONLY THE EPF BASE MOVES with it: the employee's 12%, the employer's 12% (so
    the EPF half, which absorbs everything above the pension diversion) and the
    administrative charge, whose base follows the EPF wage `[S]`. The EPS wage
    and its Rs 1,250 diversion, and the EDLI wage, keep their OWN ceilings —
    they are separate figures in the statute — and the rounding is the same
    line it always was. With the flag False nothing below differs from before.

    `reduced` (POST-A-933) is the client's recorded place among the employers S.O. 3582(E) leaves at ten per cent.: both contributions are
    then ten and not twelve, and the pension share still comes out of the employer's (`domain/payroll/contribution_rate`).

    `higher_pension` (POST-B-161) is EPFO's recorded acceptance of the member's joint option for pension on higher wages: the pension share is then worked on the wage
    contributed on and not on the ceiling, at the two rates of `domain/payroll/pf_terms`. EDLI stays at the ceiling.
    """
    # The ceilings for the WAGE MONTH, not the year: the wage ceiling moves by notification (Rs 25,000 from 17-09-2026) and all three
    # 2026 schemes follow it, so EPF wages, the employer's EPS wages and EDLI wages are capped at one figure that changes inside a
    # financial year (POST-A-516, domain/payroll/statutory.pf_rates_for_month). `month` is the calendar month number inside `fy`;
    # without it the year's own figures are used, as before.
    r = contribution_rate.rates(fy, month, reduced)
    # The wage the EPF contributions and the administrative charge are computed
    # on. Everything that follows reads this and not `capped`, so the election
    # cannot reach EPS or EDLI by a stray use of the uncapped figure.
    at_ceiling = min(pf_wages_paise, r.ceiling_for(pf_wages_paise))
    capped = pf_wages_paise if on_actual_wages else at_ceiling

    # Employee's whole share is EPF.
    employee = _to_nearest_rupee(capped * r.employee_rate_bps // 10000)

    # Employer's share splits. EPS is computed on the ceiling whatever the election,
    # which is why it is not simply 8.33% of `capped`.
    employer_total = _to_nearest_rupee(capped * r.employer_rate_bps // 10000)
    employer_eps = _to_nearest_rupee(pf_terms.higher_pension_share(capped, eps_rate_bps=r.eps_rate_bps) if higher_pension else at_ceiling * r.eps_rate_bps // 10000)
    # Never let the pension half exceed the employer's total: if a future
    # notification moved the ceilings apart, the subtraction below must not go
    # negative and quietly credit EPF with a negative contribution.
    employer_eps = min(employer_eps, employer_total)
    # Employees' Pension Scheme, 2026 para 7(1) (which replaced para 6 of the 1995 Scheme as amended by GSR 609(E) w.e.f.
    # 01-09-2014; sub-para (iii) was added by G.S.R. 847(E)): someone who joined EPF on or after 01-09-2014 with pay above the
    # ceiling at JOINING, and still above it on 17-09-2026, is not a pension-scheme member, and the whole employer share stays in
    # EPF. Carried on the employee master rather than derived — see migration 295 for why pay-today cannot answer a question
    # about pay-at-joining.
    if not eps_eligible:
        employer_eps = 0
    employer_epf = employer_total - employer_eps

    edli = _to_nearest_rupee(at_ceiling * r.edli_rate_bps // 10000)
    admin = _to_nearest_rupee(capped * r.admin_rate_bps // 10000)

    return {
        "employee": employee,
        # Kept so every existing caller and every stored slip keeps its meaning:
        # the employer's total 12%, which is what "pf_employer_paise" has always
        # held and what the GL credits in aggregate.
        "employer": employer_total,
        "employer_eps": employer_eps,
        "employer_epf": employer_epf,
        "edli": edli,
        "admin": admin,
    }
_NO_PF = {"employee": 0, "employer": 0, "employer_eps": 0,
          "employer_epf": 0, "edli": 0, "admin": 0}


def _pf_for_slip(emp: dict, pf_wages_paise: int, fy: Optional[str],
                 month: Optional[int], reduced: Optional[Reduced] = None) -> tuple[dict, bool]:
    """(PF figures, whether they are on ACTUAL wages by the employer's election).

    ONE place that turns an employee row and a PF wage into contributions, for
    the payroll run (`_compute_slip`) and the Statutory Deductions projection
    alike — two copies of "does this employee's election apply this month" are
    two answers for one employee, the drift `_pf_wage_base` records for the
    wage itself. The election is read from the EMPLOYEE ROW at compute time and
    cached on nothing, so a draft run recomputed (PAY-21) after an election was
    recorded, withdrawn or dated picks up exactly what the row says now.
    """
    if not emp.get("pf_applicable"):
        return dict(_NO_PF), False
    elected = pf_election.applies(emp, fy_label=fy, month=month)
    return _compute_pf(pf_wages_paise, fy,
                       eps_eligible=emp.get("eps_eligible", True) and _pension_share_due(emp, fy, month),
                       on_actual_wages=elected, month=month, reduced=reduced,
                       higher_pension=pf_terms.pension_on_higher_wages(pf_terms.held_by(emp), payroll_scope._month_label(fy, month), elected=elected)), elected


def _pension_share_due(emp: dict, fy: Optional[str], month: Optional[int]) -> bool:
    """False only where the member is past the month of the 58th birthday with no deferral recorded, or past the 60th (POST-A-521,
    `domain/payroll/pension_age`). An unknown wage month or date of birth decides nothing, as before."""
    from domain.payroll import pension_age
    from domain.payroll.statutory import wage_month_of
    ym = wage_month_of(fy, month)
    if ym is None:
        return True
    state, _ = pension_age.pension_share(emp.get("date_of_birth"), ym[0], ym[1], bool(emp.get("eps_deferred_to_60")))
    return state != pension_age.NOT_DUE


def _esi_with_disability_relief(emp: dict, esi: dict, fy: Optional[str], month: Optional[int]) -> dict:
    """The ESI shares with the employer's taken off for a wage month rule 19(2) relieves (POST-A-746, `domain/payroll/esi_disability`).
    The employee's share is untouched. An unknown wage month relieves nothing."""
    from domain.payroll import esi_disability
    from domain.payroll.statutory import wage_month_of
    ym = wage_month_of(fy, month)
    if ym is None or not esi.get("employer"):
        return esi
    if esi_disability.relieved(emp.get("esi_disability_relief_from"), ym[0], ym[1]):
        return {**esi, "employer": 0}
    return esi


def _esi_shares_payable(emp: dict, esi: dict, fy: Optional[str], month: Optional[int]) -> dict:
    """The two ESI shares with what the law does not charge taken off: the employer's for a person with disability under rule 19(2), and,
    for a wage month before 08-05-2026 or from November 2026, the employee's own where a FULL month's wage averages Rs 176 a day or less
    (`statutory.esi_employee_share_exempt`, POST-A-732, POST-A-907). Days lost do not bring anybody under it."""
    from domain.payroll.statutory import esi_employee_share_exempt
    esi = _esi_with_disability_relief(emp, esi, fy, month)
    end = wage_base.month_end(fy, month)
    if not esi.get("employee") or not esi_employee_share_exempt(1, end):
        return esi
    own = pay_heads.earned(pay_heads.held_by(emp))
    basic = int(emp.get("basic_paise") or 0)
    base = _pf_wage_base(basic_paise=basic, da_paise=_percent_of(basic, emp.get("da_percent")), hra_paise=_percent_of(basic, emp.get("hra_percent")),
                         lta_paise=int(emp.get("lta_paise") or 0), medical_paise=int(emp.get("medical_paise") or 0),
                         special_allowance_paise=int(emp.get("special_allowance_paise") or 0),
                         other_allowances_paise=int(emp.get("other_allowances_paise") or 0), own_wages_paise=own.esi_wages_paise,
                         own_excluded_paise=own.esi_excluded_paise, fy=fy, month=month)
    full_month = _esi_wage_base(base, _full_month_gross_paise(emp) - own.esi_excluded_paise, fy, month)
    return {**esi, "employee": 0} if esi_employee_share_exempt(full_month, end) else esi


def _esi_disability_gaps(emps: list, month: str) -> list[str]:
    """The run's gap for each insured employee whose three years of rule 19(2) relief ended with the month before this wage month
    ("YYYY-MM"): a longer period the Central Government may specify is not held (POST-A-746)."""
    from domain.payroll import esi_disability
    try:
        year, mon = int(str(month)[:4]), int(str(month)[5:7])
    except ValueError:
        # Not a month: a run's month is written by the run's own door as YYYY-MM, so this is a row that was never a run's month.
        return []
    out = []
    for e in emps:
        if not e.get("esi_applicable") or not e.get("esi_disability_relief_from"):
            continue
        sentence = esi_disability.ended_gap(e.get("name") or "An employee", e.get("esi_disability_relief_from"), year, mon)
        if sentence:
            out.append(sentence)
    return out


def _pension_age_gaps(emps: list, month: str) -> list[str]:
    """The run's gap for each member whose 58th (or, deferring, 60th) birthday falls in the wage month ("YYYY-MM"): the month whose
    pension share no text read settles (POST-A-521). Named with the member, so finalising takes the CA's typed reason."""
    from domain.payroll import pension_age
    try:
        year, mon = int(str(month)[:4]), int(str(month)[5:7])
    except ValueError:
        # Not a month: a run's month is written by the run's own door as YYYY-MM, so this is a row that was never a run's month;
        # no birthday can fall in it and nothing is named.
        return []
    out = []
    for e in emps:
        if not e.get("pf_applicable") or not e.get("eps_eligible", True):
            continue
        state, sentence = pension_age.pension_share(e.get("date_of_birth"), year, mon, bool(e.get("eps_deferred_to_60")))
        if state == pension_age.BIRTHDAY_MONTH and sentence:
            out.append(f"{e.get('name') or 'An employee'}: {sentence}")
    return out


def _compute_esi(gross_paise: int, fy: Optional[str] = None,
                 covered_at_period_start: bool = False, *, coverage_wages_paise: Optional[int] = None,
                 wage_limit_paise: Optional[int] = None) -> dict:
    """
    ESI on the month's ESI wages: s.2(88) of the Code on Social Security for a
    month from 21-11-2025 and ESI Act s.2(22) before it (`_esi_wage_base`).
    Employee 0.75% and employer 3.25%: rule 19(1) of the Social Security
    (Central) Rules 2026 ("three and one-fourth" and "three-fourth per cent. of
    the wages payable", each "rounded to the next higher rupee"; read
    18-12-2026), and before them the notification of 13-06-2019. The ₹21,000 figure is an
    ELIGIBILITY threshold, not a cap — contribution is on the whole of a covered
    member's wages, with no ceiling on the amount.

    RULE 50: CROSSING THE CEILING DOES NOT END COVERAGE MID-PERIOD

    This used to return zero the moment gross exceeded ₹21,000 in any month.
    ESI Rule 50 says otherwise: contribution periods run April-September and
    October-March, and an employee whose wages rise above the ceiling PART WAY
    THROUGH a period remains an employee until that period ends. Someone on
    ₹20,500 in April raised to ₹24,000 in May contributes on the full ₹24,000
    every month to September, and leaves the scheme in October.

    Dropping them in May under-deducts the employee, under-pays the employer's
    share, and under-states the ESIC challan for five months — and it is the
    employer who is liable for the shortfall with interest, not the employee.

    `covered_at_period_start` is the caller's answer to "was this member
    contributing earlier in this same contribution period?", which only the
    payroll history knows. It defaults to False so a caller that has not been
    taught the rule behaves as before rather than silently over-deducting
    someone who was never covered.

    `coverage_wages_paise` is the wage the ceiling is tested on where it is not the wage charged: a one-off bonus or
    commission that is not itself wages can lift one month's wage past the ceiling through the one-half test, and
    `_esi_one_off_gap` says why that alone does not end cover. None tests the wage charged.

    `wage_limit_paise` is the limit asked of THIS employee: Rs 25,000 for one recorded as a person with disability
    (`esi_disability.wage_limit_paise`, POST-B-145). None is the ordinary limit.

    BOTH SHARES ROUND UP TO THE NEXT WHOLE RUPEE — NOT TO THE PAISE

    ESIC's own manual for filing the monthly contribution says of the figure the
    portal computes: "Employee Contribution will be calculated and displayed.
    This is rounded to next higher rupee." The same rounding has applied to the
    EMPLOYER's share since October 2004.

    This used to floor to the paise, and the paise is not a unit ESI works in.
    The consequence was not academic. On ₹15,500 of wages the employee share is
    ₹116.25 exactly; we deducted ₹116.25 and posted ₹116.25, while the portal
    demands ₹117 and the challan is raised for ₹117. Every wage that is not a
    clean multiple produced a books-to-challan difference in the same direction
    — short — across every covered employee, every month. Under-remitted ESI is
    the EMPLOYER's liability with interest, which is the same reasoning Rule 50
    above rests on.

    "Next higher rupee" is a CEILING, not half-up: any fraction of a rupee goes
    up, and 1 paise over rounds the same as 99. Rounding up is also the only
    direction that cannot under-deduct, so where a secondary source garbles the
    rule into "50 paise and above" this takes the primary reading.

    Integer arithmetic throughout, per the paise rule — no float touches a
    rupee figure here.
    """
    r = payroll_rates_for(fy).esi
    tested = gross_paise if coverage_wages_paise is None else coverage_wages_paise
    limit = r.wage_ceiling_paise if wage_limit_paise is None else wage_limit_paise
    if tested > limit and not covered_at_period_start:
        return {"employee": 0, "employer": 0}
    return {"employee": _esi_share_paise(gross_paise, r.employee_rate_bps),
            "employer": _esi_share_paise(gross_paise, r.employer_rate_bps)}


def _esi_share_paise(wages_paise: int, rate_bps: int) -> int:
    """One ESI share, rounded UP to the next whole rupee. See _compute_esi.

    Both shares go through here so the two cannot drift: a rounding rule
    implemented twice is a rounding rule implemented once correctly.

    wages x bps / 10000 is the exact share in paise; dividing by a further 100
    puts it in rupees, and the negated floor-divide is an integer ceiling.
    """
    rupees = -(-wages_paise * rate_bps // 1_000_000)
    return rupees * 100


def _esi_wage_base(wb, recurring_paise: int, fy: Optional[str], month: Optional[int]) -> int:
    """The recurring part of the ESI wage for one month, before one-time earnings (POST-A-751).

    A month ending on or after 21-11-2025: the Code's s.2(88) wage, which is `wb.wages_paise`, the PF base's own
    figure (one-half proviso included). ESIC's circular P-11/12/MinistryMol&E/2024-RevII of 11-12-2025 (stored,
    labour-codes/esic-wage-definition-s2-88.txt) says the new definition applies "for purpose under the Code
    including ESIC" and differs from s.2(22) of the ESI Act; rule 19(1) of the Social Security (Central) Rules 2026
    charges both shares on "the wages payable to an employee". An earlier month, or one whose period cannot be read:
    every recurring component, as ESI Act s.2(22) had it. `wage_base.rule_in_force` is the one test of which side a
    month is on, so the two bases cannot disagree about a month.
    """
    if wage_base.rule_in_force(fy, month):
        return int(wb.wages_paise)
    return int(recurring_paise)


def _esi_wage_of(components: dict, own: "pay_heads.Earned", wage: "_PfWage", recurring_paise: int, once_excluded_paise: int) -> int:
    """The recurring part of the ESI wage from the pay's own components, with each of the client's own pay heads on the side its ESI answer puts it (POST-A-086).

    `once_excluded_paise` is what was paid once and is not an ESI wage. Before the Code the ESI Act's s.2(22) took every recurring component but the ones it
    named, which a pay head answers for itself."""
    base = _pf_wage_base(**{**components, "own_wages_paise": own.esi_wages_paise, "own_excluded_paise": own.esi_excluded_paise},
                         one_time_excluded_paise=once_excluded_paise, employer_pf_paise=wage.share_paise)
    return _esi_wage_base(base, recurring_paise - own.esi_excluded_paise, components["fy"], components["month"])


def _esi_wage_limit(emp: dict, fy: Optional[str]) -> int:
    """The month's wage up to which this employee is within ESI: Rs 21,000, or Rs 25,000 for a person with disability (POST-B-145)."""
    from domain.payroll import esi_disability
    return esi_disability.wage_limit_paise(emp, payroll_rates_for(fy).esi)


def _esi_wage_charged(slip: dict) -> int:
    """The wage a month under the Code charged ESI on: kept on the slip since migration 967, and the provident fund wage with the one-time part before it."""
    if slip.get("esi_wages_paise") is not None:
        return int(slip["esi_wages_paise"])
    return int(slip.get("pf_wages_paise") or 0) + int(slip.get("one_time_esi_wages_paise") or 0)


def _esi_higher_limit_gap(emp: dict, slip: dict, covered_earlier: bool, fy: Optional[str], month: Optional[int]) -> list[str]:
    """The run's gap where only the Rs 25,000 limit for a person with disability keeps the employee in ESI (POST-B-145), or would if anybody had said they are one.

    Asked of a month under the Code alone: ESIC's page states the limit for the Act before it. Not asked of somebody who contributed
    earlier in the contribution period, who stays covered either way, so it is said once a period and not every month. Read off the
    slip, so the draft and the release ask one question."""
    from domain.payroll import esi_disability
    charged = _esi_wage_charged(slip)
    if emp.get("esi_applicable") and not covered_earlier and not int(slip.get("esi_employee_paise") or 0):
        unsaid = esi_disability.not_said_gap(emp, charged, payroll_rates_for(fy).esi)
        return [unsaid] if unsaid else []
    if covered_earlier or not int(slip.get("esi_employee_paise") or 0) or not wage_base.rule_in_force(fy, month):
        return []
    sentence = esi_disability.higher_limit_gap(emp, charged, payroll_rates_for(fy).esi)
    return [sentence] if sentence else []


def _esi_one_off_gap(emp: dict, slip: dict, covered_earlier: bool, fy: Optional[str]) -> list[str]:
    """The run's gap where a one-off payment, and nothing else, lifts the month's ESI wage past the ceiling (POST-A-524).

    A bonus or commission left out of wages still counts toward s.2(88)'s one-half, so in the month it is paid part of it is
    deemed wages. The Code's s.2(26) makes an employee one "drawing wages less than or equal to the wage ceiling" and the
    Ministry's answer is Rs 21,000 "per month wages" (FAQs of 25-10-2026, question 97); neither says whether one month's
    deemed wage ends cover, and no text held restates ESI Rule 50 for the Code. So the person is KEPT COVERED, because the
    other mistake leaves them uninsured and the employer owing both shares with interest, and the CA is told it is a reading.
    Nothing is said of somebody who contributed earlier in the period: they stay covered either way.

    Read off the SLIP, so the draft and the release ask one question: `_compute_esi` charges nothing past the ceiling to a
    person with no earlier contribution unless this rule kept them in, so a contribution there can have no other cause.
    """
    if covered_earlier or not slip.get("pf_wages_rule_applied") or not int(slip.get("esi_employee_paise") or 0):
        return []
    charged = _esi_wage_charged(slip)
    ceiling = _esi_wage_limit(emp, fy)
    if charged <= ceiling:
        return []
    return [f"{emp.get('name') or 'An employee'}: a one-off payment this month counts toward the one-half test and lifts the ESI wage to "
            f"{rupee_text(charged)}, above the {rupee_whole_text(ceiling)} limit. Their pay without it is within the limit, so they are kept "
            "in ESI and both shares are charged on the higher wage. The Code on Social Security does not say whether one such month ends "
            "cover, so check it before releasing."]


def _percent_of(base_paise: int, percent) -> int:
    """A percentage of a paise amount, half-rounded up, in exact decimal.

    Module level rather than nested in _compute_slip because the statutory
    summary derives HRA and DA the same way, and two derivations of one
    percentage drift. Decimal, not float: `float(hra_percent)` produced verified
    off-by-one-paise mismatches against exact arithmetic.
    """
    pct = _Decimal(str(percent or 0))
    return int((_Decimal(base_paise) * pct / 100).quantize(
        _Decimal("1"), rounding=_ROUND_HALF_UP))


def _full_month_gross_paise(emp: dict) -> int:
    """What an employee's recorded rates add up to for a FULL month, in paise: basic, HRA and DA at their
    percentages of basic (`_percent_of`, the slip's own half-up Decimal rounding), and the four fixed amounts.

    It is the recurring part of `_compute_slip`'s gross at full attendance and with no one-time earnings, and the
    test pinning the two to each other is `tests/test_the_people_screen_shows_the_servers_monthly_gross.py`. It is
    NOT the cost to company (that adds the employer's PF, ESI, EDLI and admin charge, which the CTC report reads
    off the slips) and NOT what a month pays (attendance and one-time earnings move that)."""
    basic = int(emp.get("basic_paise") or 0)
    return (basic
            + _percent_of(basic, emp.get("hra_percent"))
            + _percent_of(basic, emp.get("da_percent"))
            + int(emp.get("lta_paise") or 0)
            + int(emp.get("medical_paise") or 0)
            + int(emp.get("special_allowance_paise") or 0)
            + int(emp.get("other_allowances_paise") or 0)
            + pay_heads.earned(pay_heads.held_by(emp)).total_paise)


def _with_full_month_gross(emp: dict) -> dict:
    """The roster row plus `full_month_gross_paise`, or None for it when a component cannot be read. One unreadable
    row must not take the whole roster down, and an unknown is never shown as a zero."""
    try:
        gross = _full_month_gross_paise(emp)
    except (ArithmeticError, ValueError, TypeError):
        gross = None
    return {**_without_papers(emp), "full_month_gross_paise": gross}


def _without_papers(emp: dict) -> dict:
    """An employee's row as it is answered: the papers kept with it are read through their own routes, which record who opened them, and the key of
    a stored file is nobody's to read (POST-A-736)."""
    return {k: v for k, v in emp.items() if k not in ("attachments", pay_heads.ON_THE_ROW)}


def _pf_wage_base(*, basic_paise: int, da_paise: int, hra_paise: int,
                  lta_paise: int, medical_paise: int,
                  special_allowance_paise: int, other_allowances_paise: int,
                  fy: Optional[str], month: Optional[int], one_time_excluded_paise: int = 0,
                  employer_pf_paise: int = 0, own_wages_paise: int = 0, own_excluded_paise: int = 0):
    """The PF wage base for one employee-month, and its §2(88) working.

    Until 21-11-2025: EPF Act §6, PF wages = Basic + DA (task #229 — basic alone
    under-computed PF). From the commencement of the four Labour Codes the Code
    on Social Security subsumed the EPF Act and adopts its own definition of wages (§2(88)), which caps the listed EXCLUSIONS at
    half of total remuneration and deems the excess to be wages.

    HRA is clause (f) verbatim and LTA is clause (d), "the value of any
    travelling concession". Everything else — medical, special, other — stays on
    the wage side, which is both the correct reading (see the module) and the
    only direction that cannot under-deduct. domain/payroll/wage_base.py holds
    the reasoning and the period test; it returns the old figure unchanged for
    any month ending before 21-11-2025, so historic payslips recompute
    identically.

    MODULE LEVEL, AND CALLED FROM BOTH PLACES, BECAUSE THEY HAD DRIFTED.
    _compute_slip deducted on this base while /statutory-position projected PF
    on `basic + da` — the pre-Code rule — so the same employee on ₹10,000 basic
    with ₹18,000 HRA showed ₹1,200 of employee PF on one screen and ₹1,680 on
    the other, and only the second was remitted. Which components are wages and
    which are the clause (a)-(i) exclusions is a statutory reading, not an
    arithmetic detail, and two copies of it drift the way these two did.

    `own_wages_paise` and `own_excluded_paise` are the client's own pay heads (POST-A-086), each on the side the CA saved for it.
    """
    return wage_base.compute(
        wage_components_paise=(basic_paise + da_paise + medical_paise
                               + special_allowance_paise + other_allowances_paise + own_wages_paise),
        # A commission or a statutory bonus left out of wages counts toward the one-half too (POST-A-524).
        excluded_components_paise=hra_paise + lta_paise + one_time_excluded_paise + own_excluded_paise,
        # EPF Act §6 for any month before the Codes commenced: basic wages,
        # dearness allowance and retaining allowance, and nothing else. The
        # §2(88) aggregate above is the right base only from 21-11-2025 — passing
        # it for an earlier month deducted PF on medical and special allowance
        # too, which §6 never reached.
        pre_code_wages_paise=basic_paise + da_paise,
        fy_label=fy,
        month=month,
        employer_pf_paise=employer_pf_paise,
    )


class _PfWage(NamedTuple):
    """One employee-month's PF wage, its contributions, and the other reading of the one-half test (POST-A-768)."""
    base: Any
    pf: dict
    elected: bool
    #: The employer's contribution inside `base`: nil unless the employer counts it and it changes the wage.
    share_paise: int
    #: The wage on the reading not followed, or None where the two readings give the same wage.
    other_wages_paise: Optional[int]


def _held_to_the_agreed_wage(emp: dict, base: Any, one_time_paise: int, fy: Optional[str], month: Optional[int], reduced: Optional[Reduced]) -> Any:
    """The month's PF wage no higher than the wage the joint option states, where it states one (POST-B-161). The slip keeps what was contributed on, so the return, the charges and
    the arrears all read the one figure; a payment made once in the month comes inside the same limit."""
    terms = pf_terms.held_by(emp)
    if terms.agreed_wage_paise is None:
        return base
    whole = base.wages_paise + one_time_paise
    agreed = pf_terms.wage_contributed(terms, whole, ceiling_paise=contribution_rate.rates(fy, month, reduced).ceiling_for(whole),
                                       elected=pf_election.applies(emp, fy_label=fy, month=month))
    return base if agreed == whole else _replace(base, wages_paise=max(0, agreed - one_time_paise))


def _pf_wage(emp: dict, components: dict, *, client_pf: ClientPf, one_time_excluded_paise: int = 0,
             one_time_pf_wages_paise: int = 0) -> _PfWage:
    """The PF wage on the reading the employer follows, for the run and for the Statutory Deductions projection alike.

    The contribution counted is the one the wage bears with it left out, taken once: `wage_base` says why there is no closed answer."""
    fy, month = components["fy"], components["month"]
    # Clause (c) leaves out "any contribution paid by the employer to any pension or provident fund": the NPS one is counted, or not, with the PF one.
    nps = employer_nps.of_the_month(emp, int(components["basic_paise"] or 0) + int(components["da_paise"] or 0))
    left_out = _held_to_the_agreed_wage(emp, _pf_wage_base(**components, one_time_excluded_paise=one_time_excluded_paise), one_time_pf_wages_paise, fy, month, client_pf.reduced)
    pf, elected = _pf_for_slip(emp, left_out.wages_paise + one_time_pf_wages_paise, fy, month, client_pf.reduced)
    share = int(pf["employer"] or 0)
    counted = _held_to_the_agreed_wage(emp, _pf_wage_base(**components, one_time_excluded_paise=one_time_excluded_paise, employer_pf_paise=share + nps), one_time_pf_wages_paise,
                                       fy, month, client_pf.reduced)
    if counted.wages_paise == left_out.wages_paise:
        return _PfWage(left_out, pf, elected, 0, None)
    if not client_pf.employer_pf_counted:
        return _PfWage(left_out, pf, elected, 0, counted.wages_paise)
    pf, elected = _pf_for_slip(emp, counted.wages_paise + one_time_pf_wages_paise, fy, month, client_pf.reduced)
    return _PfWage(counted, pf, elected, share, left_out.wages_paise)


def _gratuity_wages(emp: dict, on: date, client_pf: ClientPf) -> dict:
    """The monthly wages `gratuity.compute` works on for an employment ending on `on`, at the RATE of pay in force (POST-C-132).

    Section 53(2): "based on the rate of wages last drawn". So the components are the employee's standing pay, never a month's payslip,
    which loss of pay has already cut. From 21-11-2025 the wage is section 2(88)'s, on the reading of the one-half test the client recorded
    (POST-A-768); where nobody has recorded one and the two differ, the other wage goes too, so the gratuity can name both figures.
    Before that day only basic and DA matter. Both callers of the computation read it here so a third cannot forget it."""
    basic = int(emp.get("basic_paise") or 0)
    da = _percent_of(basic, emp.get("da_percent", 0))
    out = {"basic_plus_da_paise": basic + da}
    if on < gratuity_domain.CODE_WAGES_FROM:
        return out
    own = pay_heads.earned(pay_heads.held_by(emp))
    wage = _pf_wage(emp, dict(
        basic_paise=basic, da_paise=da, hra_paise=_percent_of(basic, emp.get("hra_percent", 0)), lta_paise=int(emp.get("lta_paise") or 0),
        medical_paise=int(emp.get("medical_paise") or 0), special_allowance_paise=int(emp.get("special_allowance_paise") or 0),
        other_allowances_paise=int(emp.get("other_allowances_paise") or 0), own_wages_paise=own.pf_wages_paise,
        own_excluded_paise=own.pf_excluded_paise, fy=payroll_scope._fy_for_month(on.isoformat()[:7]), month=on.month,
    ), client_pf=client_pf)
    return {**out, "code_wages_paise": wage.base.wages_paise,
            "code_wages_other_reading_paise": wage.other_wages_paise if client_pf.employer_pf_counted is None else None}


def _client_pf(db, firm_id: str, client_id: str) -> ClientPf:
    """Which reading of the one-half test this client's employer follows (None where nobody has recorded one), and whether the client is one of the
    employers who pay at ten per cent. Raises on a failed read, unlike `_payroll_settings`: see `pf_rate_service.of_client`."""
    return pf_rate_service.of_client(db, firm_id, client_id)


def _half_test_gap(slips: list[dict], names: dict, recorded: Optional[bool]) -> list[str]:
    """The run's one sentence about the two readings of the one-half test (POST-A-768), or nothing where no wage turns on them.

    Read off the SLIPS, so the draft and the release ask one question. Two things are said: nobody has recorded which reading the
    employer follows, or the answer was recorded after the slips were built."""
    turning = [s for s in slips if s.get("pf_wages_other_reading_paise") is not None]
    if not turning:
        return []
    if recorded is not None:
        stale = [s for s in turning if bool(s.get("pf_wages_employer_pf_counted")) != bool(recorded)]
        return ["The answer to whether the employer's PF contribution counts toward the one-half in the definition of wages was changed "
                "after these payslips were worked out. Recompute the run so they follow it."] if stale else []
    shown = turning[0]
    who = names.get(str(shown.get("employee_id"))) or "one employee"
    rest = len(turning) - 1
    others = f" and {rest} other{'s' if rest > 1 else ''}" if rest else ""
    return [f"The PF and ESI wage of {who}{others} depends on whether the employer's own PF contribution counts toward the one-half in the "
            f"definition of wages. The Code's words leave it out, and that is what was used: {rupee_text(int(shown.get('pf_wages_paise') or 0))} "
            f"for {who}. The Ministry of Labour's answer of 16-03-2026 counts it: "
            f"{rupee_text(int(shown['pf_wages_other_reading_paise']))}. Record which one this employer follows under Setup, then recompute."]
