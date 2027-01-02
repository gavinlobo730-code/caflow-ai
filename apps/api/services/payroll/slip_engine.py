"""One month's payslip.

IT Act s.192 (2025 Act s.392): tax on salary is a month's share of the tax on the year's estimated salary.
"""

from typing import Optional
from datetime import date
from domain.payroll import employer_nps, pay_formula, pay_heads
from domain.payroll import greater_chennai
from domain.payroll import yearly_professional_tax as yearly_pt
from domain.payroll import professional_tax as pt_domain
from domain.payroll import contribution_rate
from domain.payroll.contribution_rate import ClientPf
from domain.payroll import declarations as decl_domain
from domain.payroll import one_time_earnings as one_time_domain
from dataclasses import replace as _replace
from domain.payroll import other_employer as other_employer_domain
from domain.income_tax.statutory_rates import (
    rates_for, slab_tax_paise, apply_rebate_87a, apply_surcharge_with_marginal_relief, cess_paise, current_fy,
)
from services.payroll import contributions, payroll_scope, pt_schedule


def _what_the_year_is_expected_to_be(
        *, emp: dict, fy: str | None, pt_month: int | None, declaration: decl_domain.Declaration | None, months_already_paid: int,
        gross_already_paid_paise: int, months_employed_in_fy: int, firm_pt_slabs: list[dict] | None, pt_on: date | None, perquisites_paise: int,
        other_employer: other_employer_domain.Reported | None, chennai: greater_chennai.Position | None, pt_so_far: yearly_pt.PaidSoFar | None,
        basic: int, da: int, gross: int, hra: int, lta: int, medical: int, ot: one_time_domain.Bundle, own: pay_heads.Earned, recurring: int
) -> tuple[int, int, int, int, int, int, int]:
    """The year this month's tax is a share of: what was paid, what is still to come, and what section 16 and the employer's own pension payment do to it."""
    # IT Act §192: TDS on salary, on the year's PROJECTED income. What the
    # employee declared decides the regime and the deductions; §192(3) decides
    # how the resulting annual figure is spread over what is left of the year.
    # The year's ESTIMATED salary, not twelve times this month's. What has
    # already been paid this year is a fact; the rest of the year is this
    # month's pay times the months still to come — which for a mid-year joiner
    # is fewer than twelve, and for a mid-year RAISE picks the new rate up for
    # the remaining months without rewriting the ones already paid.
    months_left = max(0, months_employed_in_fy - max(0, months_already_paid))
    # THE ONE-TIME AMOUNT IS ADDED ONCE, NOT PROJECTED. `gross * months_left`
    # is right for a monthly rate and catastrophic for a decided figure: a
    # ₹50,000 Diwali bonus paid in April would be multiplied by the twelve
    # months still to come and the projection would withhold tax on ₹6 lakh of
    # income the employee will never receive.
    #
    # And the direction of the remaining error is deliberate. §192(1) charges
    # tax on the "estimated income of the assessee under the head Salaries". A
    # variable payment already made is a fact; one not yet made is a guess about
    # somebody else's discretion, so a bonus is estimated as nil until it is
    # paid and then estimated in full. That under-withholds by at most one
    # month, and §192(3) corrects it in the very next run because the run reads
    # what this deductor has already deducted. Projecting the guess forward
    # instead over-withholds every remaining month and refunds at assessment —
    # an error that does not self-correct and that the employee funds.
    #
    # `gross_already_paid_paise` needs no adjustment: earlier months' one-time
    # amounts are in the gross that was actually paid, which is exactly right.
    # §17(2) PERQUISITES ARE SALARY, AND §192 ESTIMATES ON SALARY (PAY-07).
    #
    # §17(1)(iv) puts "the value of any perquisite" inside salary and §192(1)
    # charges the employer to deduct on "the estimated income of the assessee
    # under the head 'Salaries' for that financial year". So the year's valued
    # perquisites belong in the estimate, and were not in it: the value reached
    # Form 16 Part B through 24Q Annexure II in May and never reached a
    # payslip, which under-withheld every month of the year and left the
    # employee with the whole liability on assessment.
    #
    # Added to the ANNUAL figure, not to this month's gross, and that is the
    # distinction that matters: a perquisite is a year's value, and §192(3)
    # then spreads the resulting tax over the months that are left — which is
    # exactly what a perquisite valued in December needs. It is deliberately
    # NOT added to gross pay: the employee is not paid it in cash, so adding it
    # to gross would inflate net pay, PF wages and ESI alike.
    #
    # §192(1A)'s option — the employer paying the tax on a non-monetary
    # perquisite itself — is not taken, because taking it is an act somebody
    # has to perform and nothing in this product performs it.
    perquisites_in_estimate = max(0, perquisites_paise)
    annual_gross = (max(0, gross_already_paid_paise)
                    + (recurring - own.not_taxable_paise) * months_left
                    + ot.taxable_paise
                    + perquisites_in_estimate)
    # Professional tax is on the whole of what is earned in the month. The state
    # Acts levy on "salary or wage" without the exclusions the EPF and ESI Acts
    # carry, so gross here is gross — one-time earnings included, but for the bonus
    # where the state's own Act leaves it out (`pt_domain.BONUS_IS_NOT_SALARY`). Four
    # states read the YEAR's salary, or its taxable income, and Kerala the half-year's.
    bonus = pt_domain.bonus_in(ot.lines)
    parts = {"hra_paise": hra, "lta_paise": lta, "medical_paise": medical, "own_heads": own.lines, "one_time_lines": ot.lines}
    by_the_half = pt_schedule._half_yearly_pt_of(emp, before=pt_so_far, pay=parts, recurring_paise=recurring, gross_paise=gross)
    by_the_year = pt_schedule._yearly_pt_of(
        emp, before=pt_so_far, salary_of_the_year_paise=annual_gross + max(0, other_employer.salary_paise if other_employer else 0), months_left=months_left,
        pay=parts, fy=fy, taxable=lambda: decl_domain.estimated_taxable_income(
            decl=_with_payrolls_hra(declaration, (basic + da) * max(0, months_employed_in_fy), hra * max(0, months_employed_in_fy)),
            projected_annual_salary_paise=annual_gross + max(0, other_employer.salary_paise if other_employer else 0), fy=fy,
            verified_only=_verified_only_from_month(pt_month, declaration), date_of_birth=emp.get("date_of_birth")))
    pt = pt_schedule._pt_of_the_month(emp, gross, month=pt_month, firm_slabs=firm_pt_slabs, on=pt_on, chennai=chennai, bonus_paise=bonus, by_the_year=by_the_year,
                                      by_the_half=by_the_half)
    # THE YEAR IS AS LONG AS THE EMPLOYMENT, HERE TOO.
    #
    # `annual_gross` above is already months-employed aware, and these three
    # figures were not: each was this month's amount times TWELVE, for an
    # employee the very same computation knows is paid for six months. Every one
    # of them is a per-year total feeding a per-year rule, so a twelve-month
    # figure sitting beside a six-month salary gets the rule wrong:
    #
    #   * §10(13A) with Rule 2A — the exemption is the least of the HRA
    #     received, 50%/40% of salary, and rent paid less 10% of salary, all
    #     "for the period during which the accommodation was occupied". A
    #     doubled salary doubles the 10% subtracted from rent and can wipe the
    #     third limb out entirely, so the exemption collapses and the tax rises.
    #     Measured on an October joiner at ₹1,00,000 basic + 50% HRA paying
    #     ₹20,000 a month of metro rent: ₹85,800 of annual tax against ₹73,320.
    #   * §16(iii) — professional tax is deductible as ACTUALLY PAID, and a
    #     six-month employee pays it for six months.
    #
    # `months_employed_in_fy` is what §192(1)'s "estimated income ... for that
    # financial year" already rests on for the salary; the reliefs against that
    # salary have to be estimated over the same period. Floored at zero for the
    # employee whose joining date falls after this year ends — the projection is
    # then zero salary, and a relief against nothing is nothing.
    months_in_year = max(0, months_employed_in_fy)
    # THE EMPLOYER'S NPS CONTRIBUTION (POST-B-155) is salary, s.17(1)(viii), and is deducted up to a percentage of basic pay and DA, s.80CCD(2). It is
    # added to the estimate and handed to the engine, which takes the deduction, so only what passes the limit is taxed. Nothing of it is in gross or net.
    nps_of_the_month = employer_nps.of_the_month(emp, basic + da)
    nps_of_the_year = employer_nps.of_the_year(emp, nps_of_the_month, month=payroll_scope._month_label(fy, pt_month), months_left=months_left)
    annual_gross += nps_of_the_year
    # THE YEAR'S PROFESSIONAL TAX ON THIS EMPLOYER'S PAY.
    # NOT `pt * months_in_year`. Professional tax is not the same amount in
    # every month of the year in two of the four states this file models —
    # see _annual_pt_paise, which is where the whole argument is written.
    own_annual_pt = pt_schedule._pt_of_the_year(
        emp, recurring, gross, month=pt_month, firm_slabs=firm_pt_slabs, on=pt_on, chennai=chennai, months_employed=months_in_year,
        bonus_paise=bonus, this_month_paise=pt, by_the_year=by_the_year, by_the_half=by_the_half)
    return annual_gross, months_in_year, nps_of_the_month, nps_of_the_year, own_annual_pt, perquisites_in_estimate, pt


def _compute_slip(emp: dict, attendance: Optional[dict] = None, fy: Optional[str] = None,
                  esi_covered_at_period_start: bool = False,
                  pt_month: Optional[int] = None,
                  declaration: Optional["decl_domain.Declaration"] = None,
                  tds_already_deducted_paise: int = 0,
                  months_already_paid: int = 0,
                  loan_instalment_paise: int = 0,
                  gross_already_paid_paise: int = 0,
                  months_employed_in_fy: int = 12,
                  firm_pt_slabs: Optional[list[dict]] = None,
                  pt_on: Optional[date] = None,
                  perquisites_paise: int = 0,
                  one_time: Optional["one_time_domain.Bundle"] = None,
                  client_pf: ClientPf = contribution_rate.NOTHING_RECORDED,
                  other_employer: Optional["other_employer_domain.Reported"] = None,
                  chennai: Optional["greater_chennai.Position"] = None,
                  pt_so_far: Optional[yearly_pt.PaidSoFar] = None) -> dict:
    """
    Compute a single payroll slip in integer paise. No floating point on final values.
    IT Act Section 192: TDS on salary — simplified monthly deduction (annual
    projected / 12). `fy` should be the financial year the payroll month
    falls in (see current_fy()) so a retroactively-run payroll for an earlier
    FY doesn't pick up a later year's rates; defaults to today's FY if omitted.
    `pt_month` is the calendar month (1-12) of the payroll run — required for the
    states whose Professional Tax depends on the month (Maharashtra's February
    and Karnataka's February differential).

    `firm_pt_slabs` are the slabs THIS FIRM recorded off a state notification
    (migration 327), used only for states this file does not model, and only
    where they cover every wage. `pt_on` is the payroll month's end date, which
    picks the version in force — a run for an earlier month must compute at the
    figures that applied to it. Both are loaded once per run, not per employee.

    `one_time` is this employee's one-time and variable earnings for the month
    (migration 331) — incentive, bonus, ex-gratia, arrears — already summed into
    the four bases they feed. It is NOT prorated by attendance and it does NOT
    recur in the §192 projection; both of those are the point of the type. See
    domain/payroll/one_time_earnings.py.

    `other_employer` is what the employee furnished of salary from another employer
    in the same year and the tax deducted from it (s.192(2), Form 12B; s.392(4) of
    the 2025 Act, Form 122), added up over the records that count for this month.
    `chennai` is what Greater Chennai's half-yearly professional tax is read against, for an employee
    recorded as working inside its limits (domain/payroll/greater_chennai): last year's income, which
    nothing in the month being paid holds.
    See domain/payroll/other_employer.py, which also says what is done where the
    particulars would LOWER the month's tax in a year under the 2025 Act.
    """
    working_days  = (attendance or {}).get("working_days", 26)
    days_present  = (attendance or {}).get("days_present", 26)
    lop_days      = (attendance or {}).get("lop_days", 0)

    # Integer/Decimal-only proration (CLAUDE.md: rupee calculations must never
    # use floating point — the previous `(working_days - lop_days) / working_days`
    # float division, then multiplying HRA/DA's fractional percent via
    # float(hra_percent), produced verified off-by-one-paise mismatches
    # against exact Decimal arithmetic). working_days is floored at 1 to avoid
    # a divide-by-zero on malformed attendance data; lop_days is clamped to
    # [0, working_days] so a negative lop_days (or one exceeding working_days)
    # can no longer push the proration factor above 1.0 and pay an employee
    # more than their declared salary, nor below 0.
    working_days = max(1, int(working_days))
    lop_days = min(max(0, int(lop_days)), working_days)
    present_days = working_days - lop_days

    def _prorate(amount_paise) -> int:
        return (int(amount_paise or 0) * present_days) // working_days

    basic     = _prorate(emp.get("basic_paise", 0))
    hra       = contributions._percent_of(basic, emp.get("hra_percent", 0))
    da        = contributions._percent_of(basic, emp.get("da_percent", 0))
    lta       = _prorate(emp.get("lta_paise", 0))
    medical   = _prorate(emp.get("medical_paise", 0))
    special   = _prorate(emp.get("special_allowance_paise", 0))
    # other_allowances_paise is a real employee-master field (models/payroll.py,
    # captured by the Add-Employee form and the CSV importer) that was
    # previously dropped from gross entirely — understating gross AND net for
    # any employee who had one. LOP-prorated like every other fixed component.
    other     = _prorate(emp.get("other_allowances_paise", 0))

    # One-time and variable earnings (migration 331). Added to gross AFTER the
    # proration and deliberately outside _prorate: every component above is a
    # MONTHLY RATE, and a rate earned over 22 of 26 days is worth 22/26 of
    # itself. A bonus is not a rate — it is a decided figure — and scaling a
    # decided figure by attendance pays somebody a fraction of an amount that
    # was never per-day.
    ot = one_time or one_time_domain.EMPTY
    # The client's own allowances (POST-A-086): recurring pay like the rest, cut by unpaid days where the head says so.
    own = pay_heads.earned(pay_heads.held_by(emp, pay_formula.Days(present_days, working_days)), _prorate)
    recurring = basic + hra + da + lta + medical + special + other + own.total_paise
    gross     = recurring + ot.total_paise

    # THE PF WAGE BASE, WHICH CHANGED ON 21-11-2025 — see _pf_wage_base, which
    # holds the rule and which /statutory-position calls too, so there is one
    # classification rather than the two that had drifted apart.
    components = dict(basic_paise=basic, da_paise=da, hra_paise=hra, lta_paise=lta, medical_paise=medical,
                      special_allowance_paise=special, other_allowances_paise=other, own_wages_paise=own.pf_wages_paise,
                      own_excluded_paise=own.pf_excluded_paise, fy=fy, month=pt_month)
    _pw = contributions._pf_wage(emp, components, client_pf=client_pf,
                   one_time_excluded_paise=ot.pf_excluded_paise, one_time_pf_wages_paise=ot.pf_wages_paise)
    _wb, pf, pf_elected = _pw.base, _pw.pf, _pw.elected
    # One-time earnings that ARE wages stay outside the §2(88) test and are added after it: putting them in the total
    # would raise the half and shrink the add-back. Before the Code that was in practice arrears of basic and DA alone,
    # EPF Act §2(b) excluding "any bonus, commission or any other similar allowance". One-time earnings the clause
    # EXCLUDES are inside the test (POST-A-524): see wage_base, "ONE-TIME PAYMENTS THE CLAUSE EXCLUDES".
    # THE ESI WAGE CHANGED ON 21-11-2025 TOO (POST-A-751). For a month the Code
    # governs, ESI is charged on "the wages payable" (Social Security (Central)
    # Rules 2026, rule 19(1)) and wages are s.2(88), the same figure as the PF
    # base above: ESIC's circular of 11-12-2025 applies s.2(88) "for purpose
    # under the Code including ESIC" in place of ESI Act s.2(22). Before then,
    # ESI Act s.2(22) took every recurring component, and only the one-time
    # earnings paid at intervals not exceeding two months. Either way this is
    # the figure the coverage ceiling is tested against, and the one-time
    # earnings counted are the ones the row marks as ESI wages.
    # The same figure unless a row or a pay head was marked wages for one of the two and not the other.
    esi_wages = contributions._esi_wage_of(components, own, _pw, recurring, ot.esi_excluded_paise) + ot.esi_wages_paise
    # Cover is tested on the month's wage WITHOUT what a one-off exclusion adds to it, and charged on the wage with it: see
    # `_esi_one_off_gap`, which names each person this decides.
    coverage_wages = contributions._esi_wage_of(components, own, _pw, recurring, 0) + ot.esi_wages_paise
    esi  = (contributions._compute_esi(esi_wages, fy, covered_at_period_start=esi_covered_at_period_start, coverage_wages_paise=coverage_wages,
                         wage_limit_paise=contributions._esi_wage_limit(emp, fy))
            if emp.get("esi_applicable") else {"employee": 0, "employer": 0})
    # Rule 19(2): no employer's share for a person with disability, for up to three years (POST-A-746).
    esi = contributions._esi_shares_payable(emp, esi, fy, pt_month)
    annual_gross, months_in_year, nps_of_the_month, nps_of_the_year, own_annual_pt, perquisites_in_estimate, pt = _what_the_year_is_expected_to_be(
        emp=emp, fy=fy, pt_month=pt_month, declaration=declaration, months_already_paid=months_already_paid,
        gross_already_paid_paise=gross_already_paid_paise, months_employed_in_fy=months_employed_in_fy, firm_pt_slabs=firm_pt_slabs, pt_on=pt_on,
        perquisites_paise=perquisites_paise, other_employer=other_employer, chennai=chennai, pt_so_far=pt_so_far, basic=basic, da=da, gross=gross,
        hra=hra, lta=lta, medical=medical, ot=ot, own=own, recurring=recurring)
    tds_on_own_salary = _monthly_tds(
        declaration=declaration,
        annual_gross_paise=annual_gross,
        employer_nps_paise=nps_of_the_year,
        # Deliberately the RECURRING basic and DA, with no one-time amount in
        # them even where the CA recorded arrears as PF wages. This figure is
        # the §10(13A) salary base against which the HRA exemption's 10% and
        # 40/50% tests run, and arrears of an earlier year inflating it would
        # cut this year's exemption on rent that was paid against this year's
        # salary. Arrears relief has its own path — §89 and Form 10E,
        # domain/payroll/arrears.py — which is where the earlier year belongs.
        basic_plus_da_paise=(basic + da) * months_in_year,
        # The SAME figure, and deliberately so. §10(13A) and the Explanation to
        # §80CCD both mean basic plus DA; they are one fact about the salary,
        # read by two sections. Whether an earlier year's ARREARS belong in the
        # §80CCD(2) base is genuinely unsettled (OPEN-QUESTIONS §A1) — this
        # takes the recurring figure, which is the smaller one, so an arrears
        # month cannot enlarge the cap and under-withhold.
        salary_for_80ccd2_paise=(basic + da) * months_in_year,
        hra_received_paise=hra * months_in_year,
        professional_tax_paise=own_annual_pt,
        fy=fy,
        month=pt_month,
        tds_already_deducted_paise=tds_already_deducted_paise,
        months_already_paid=months_already_paid,
        date_of_birth=emp.get("date_of_birth"),
        months_employed_in_fy=months_in_year,
    )
    # SALARY FROM ANOTHER EMPLOYER IN THE SAME YEAR (POST-A-084). s.192(2): the
    # employer "shall take into account the details so furnished for the purposes
    # of making the deduction under sub-section (1)"; s.392(4)(a) of the 2025 Act
    # the same. The statement's own arithmetic is followed (24Q Q4 salary detail,
    # columns 338 + 339 and 374 + 388): the reported salary is added to this
    # employer's BEFORE the section 16 deductions, so the standard deduction is
    # given once on the year's total, and the tax the other employer deducted is
    # counted with what this one has. It is NOT added to the months this employer
    # has paid: the s.192(3) spread is over this employer's remaining months.
    # The reliefs measured on THIS employer's pay (HRA's salary base, the
    # s.80CCD(2) cap) keep this employer's figures; professional tax paid through
    # the other employer is the employee's own s.16(iii) deduction and is added.
    tds_monthly = tds_on_own_salary
    other_employer_tax = None
    if other_employer is not None and other_employer.employers:
        tds_with_particulars = _monthly_tds(
            declaration=declaration,
            annual_gross_paise=annual_gross + max(0, other_employer.salary_paise),
            employer_nps_paise=nps_of_the_year,
            basic_plus_da_paise=(basic + da) * months_in_year,
            salary_for_80ccd2_paise=(basic + da) * months_in_year,
            hra_received_paise=hra * months_in_year,
            professional_tax_paise=own_annual_pt + max(0, other_employer.professional_tax_paise),
            fy=fy,
            month=pt_month,
            tds_already_deducted_paise=tds_already_deducted_paise + max(0, other_employer.tds_paise),
            months_already_paid=months_already_paid,
            date_of_birth=emp.get("date_of_birth"),
            months_employed_in_fy=months_in_year,
        )
        # Which of the two is withheld: the particulars as furnished, except where
        # they would LOWER the month's tax in a year under the 2025 Act, whose
        # s.392(4)(b) is not settled on the point (the module says why).
        other_employer_tax = other_employer_domain.month_tax(
            with_particulars_paise=tds_with_particulars, stand_alone_paise=tds_on_own_salary, fy=fy or current_fy())
        tds_monthly = other_employer_tax.tds_paise

    statutory_deductions = pf["employee"] + esi["employee"] + pt + tds_monthly

    # A loan instalment is recovered AFTER the statutory deductions and only out
    # of what is left. An employer may not recover an advance from money that
    # was never there: PF, ESI, professional tax and TDS are owed to somebody
    # else and come first, and a recovery that pushed net pay below zero would
    # be an overdrawn payslip rather than a debt collected. From 21-11-2025 it also
    # stays within half of the month's wages with everything else that was deducted
    # (Code on Wages, s.18(2)(f) with s.18(3)); what is not recovered stays owed on the loan.
    loan_recovery = min(max(0, loan_instalment_paise), pay_heads.room_paise({
        "gross_paise": gross, "net_paise": gross - statutory_deductions, "one_time_earnings_paise": ot.total_paise,
        "one_time_pf_wages_paise": ot.pf_wages_paise, "own_heads": own.lines}, payroll_scope._month_label(fy, pt_month)))

    deductions = statutory_deductions + loan_recovery
    net = gross - deductions

    return {
        "gross_paise":        gross,
        "basic_paise":        basic,
        "hra_paise":          hra,
        "da_paise":           da,
        "lta_paise":          lta,
        "medical_paise":      medical,
        "special_allowance_paise": special,
        "other_allowances_paise":  other,
        # Stored, not recomputed from payroll_one_time_earnings at payslip time.
        # Those rows can be edited or deleted after a run and a released payslip
        # has to keep saying what it said; and the two statutory bases cannot be
        # derived back out of a single total once they are gone. Same reasoning
        # as the PF EPS/EPF split (migration 295).
        "one_time_earnings_paise":  ot.total_paise,
        "one_time_pf_wages_paise":  ot.pf_wages_paise,
        "one_time_esi_wages_paise": ot.esi_wages_paise,
        "one_time_taxable_paise":   ot.taxable_paise,
        # The part of it that is a profit in lieu of salary, for the year's salary statement (migration 968).
        "one_time_in_lieu_paise":   ot.in_lieu_paise,
        # Each of them by name, with an hour's or a shift's rate where it was recorded so (migration 980).
        "one_time_lines": list(ot.lines),
        # The client's own pay heads, each line as it was paid (migration 967). The deductions among them are added by `pay_heads.with_deductions`.
        "own_heads": list(own.lines), "own_earnings_paise": own.total_paise, "own_taxable_paise": own.total_paise - own.not_taxable_paise,
        "own_deductions_paise": 0,
        "nps_employer_paise": nps_of_the_month,
        "esi_wages_paise": esi_wages,
        # The §2(88) working, kept so a CA reconciling a challan can see WHY the
        # base differs from basic + DA rather than only that it does. Zero and
        # false for every month before 21-11-2025.
        "pf_wages_paise":              _wb.wages_paise,
        "pf_wages_addback_paise":      _wb.deemed_addback_paise,
        "pf_wages_rule_applied":       _wb.rule_applied,
        # The other reading of the one-half test, and which one this slip followed; both None where the two agree (migration 861).
        "pf_wages_employer_pf_counted": None if _pw.other_wages_paise is None else bool(client_pf.employer_pf_counted),
        "pf_wages_other_reading_paise": _pw.other_wages_paise,
        # THE ELECTION THAT WAS APPLIED, stored with the contribution it
        # produced (migration 477). The ECR reads THIS and not the employee row:
        # it declares what was remitted, and the row can be edited or the
        # election withdrawn after a month is finalised. False on every slip
        # written before 477, which is true of all of them — nothing could elect.
        "pf_on_actual_wages": pf_elected,
        "pf_employee_paise":  pf["employee"],
        "pf_employer_paise":  pf["employer"],
        # Stored, not recomputed at ECR time: the return must agree with the
        # ledger, and two implementations of one split drift. Migration 295.
        "pf_employer_eps_paise": pf["employer_eps"],
        "pf_employer_epf_paise": pf["employer_epf"],
        "edli_paise":            pf["edli"],
        "pf_admin_paise":        pf["admin"],
        "esi_employee_paise": esi["employee"],
        "esi_employer_paise": esi["employer"],
        "pt_paise":           pt,
        "tds_paise":          tds_monthly,
        # What the §192 estimate above was computed on, so a CA reading a slip
        # whose TDS moved can see why (migration 368). Deliberately NOT in
        # gross_paise — a perquisite is a benefit, not cash.
        "perquisites_in_tds_estimate_paise": perquisites_in_estimate,
        # What another employer reported that this month's tax took in, kept on the
        # slip because the record can be edited after the month is released
        # (migration 901). Nil where no record counted, and nil where a record
        # counted but the month was held at this employer's own figure. The pair
        # below is NULL unless a record counted: the month's tax with the
        # particulars, and on this employer's salary alone.
        "other_employer_salary_in_tds_estimate_paise": (
            other_employer.salary_paise if other_employer and other_employer_tax and not other_employer_tax.held_at_stand_alone else 0),
        "other_employer_tds_credited_paise": (
            other_employer.tds_paise if other_employer and other_employer_tax and not other_employer_tax.held_at_stand_alone else 0),
        "tds_with_other_employer_paise": other_employer_tax.with_particulars_paise if other_employer_tax else None,
        "tds_on_own_salary_alone_paise": other_employer_tax.stand_alone_paise if other_employer_tax else None,
        "loan_recovery_paise": loan_recovery,
        "net_paise":          net,
        "working_days":       working_days,
        "days_present":       days_present,
        "lop_days":           lop_days,
    }


def _months_remaining_for_spread(months_already_paid: int, months_employed_in_fy: int = 12) -> int:
    """Months to spread the year's outstanding tax over, this one included.

    THE MONTHS THIS EMPLOYER PAYS THE EMPLOYEE IN THE YEAR, LESS THE MONTHS IT HAS
    PAID (POST-A-876). s.192(1) deducts "on the amount payable at the average rate
    of income-tax ... on the estimated income of the assessee under this head for
    that financial year", and s.2(10) makes the average rate the tax on the income
    divided by the income (s.392(1) and s.2(16) of the Income-tax Act 2025 say the
    same; all read 25-12-2026 in docs/compliance/sources/income-tax/). So the whole
    of the year's tax is deducted across the payments this employer makes in the
    year. An employee who JOINED in October is paid six times, and until
    25-12-2026 the year's tax was still divided by twelve for them: Rs 12,566 a
    month on a year's tax of Rs 1,50,800, so half of it was never deducted and
    s.192(1) leaves that with the employer. `months_employed_in_fy` is
    `_months_employed_in_fy`'s count from the joining month to March, and 12 for
    an employee employed all year or whose joining date is not known, which is
    the reasoning below unchanged.

    Deliberately counted from what THIS EMPLOYER has already paid in the
    financial year, not from the calendar. §192(3) adjusts for "excess or
    deficiency arising out of any previous deduction ... during the financial
    year" — previous deductions by this deductor, which are the only ones it
    knows or answers for.

    Using the calendar instead is a trap with a factor-of-two blast radius. A
    firm that onboards to this system in October has been deducting since April
    through whatever they used before; those deductions are real, are on the
    employee's 26AS, and are invisible here. Spreading the WHOLE year's tax over
    the six months that remain would double every payslip's TDS, and nothing on
    the payslip would look wrong.

    Counting paid months instead degrades to 12 — a plain annual/12, exactly
    what payroll did before §192(3) was applied — whenever this system has no
    history for the year, which is precisely the case where it cannot know what
    was withheld earlier.
    """
    employed = min(12, max(0, int(12 if months_employed_in_fy is None else months_employed_in_fy)))
    return max(1, employed - max(0, int(months_already_paid or 0)))


def _with_payrolls_hra(declaration, basic_plus_da_paise: int, hra_received_paise: int):
    """The declaration with this employer's own figures for the rent exemption. Two of section 10(13A)'s three limbs, the HRA actually received and 50% or 40% of
    salary, are the EMPLOYER's figures and not the employee's, so payroll supplies them rather than asking the employee to retype what is on their payslip.
    Copied, not mutated: a slip computation must not change the declaration its caller holds."""
    if declaration is None:
        return None
    return _replace(declaration, hra_basic_plus_da_paise=max(0, basic_plus_da_paise), hra_received_paise=max(0, hra_received_paise))


def _monthly_tds(
    *,
    declaration,
    annual_gross_paise: int,
    basic_plus_da_paise: int,
    salary_for_80ccd2_paise: int,
    hra_received_paise: int,
    professional_tax_paise: int,
    fy: Optional[str],
    month: Optional[int],
    tds_already_deducted_paise: int = 0,
    months_already_paid: int = 0,
    date_of_birth=None,
    months_employed_in_fy: int = 12,
    employer_nps_paise: int = 0,
) -> int:
    """This month's TDS under §192, after §192(3).

    §192(3) is the reason this is not simply annual-tax-over-twelve: "the person
    responsible for paying may, at the time of making any deduction, increase or
    reduce the amount to be deducted ... for the purpose of adjusting any excess
    or deficiency arising out of any previous deduction or failure to deduct
    during the financial year."

    That subsection is what makes a declaration submitted in December work at
    all. Without it, an employee who proves ₹1,50,000 of §80C in December has
    Apr-Nov withheld at the undeclared rate and no mechanism ever gives it back
    — the employer would have over-deducted and the employee would have to claim
    a refund in their return, a year later. Spreading the REMAINING tax over the
    REMAINING months settles it inside the year, which is what the section is
    for and what every payroll department actually does.

    The floor at zero is deliberate and is also the statute: §192 authorises
    DEDUCTING tax, not paying it back. Where someone has already had more
    withheld than the year now needs — a big declaration verified late — the
    excess is refunded on assessment, not through the payslip.
    """
    declaration = _with_payrolls_hra(declaration, basic_plus_da_paise, hra_received_paise)

    annual_tax = decl_domain.withholding_tax_paise(
        decl=declaration,
        month=month,
        projected_annual_salary_paise=annual_gross_paise,
        fy=fy,
        # Whether a declaration may rest on what was merely CLAIMED, or only on
        # what was proved, is a question about the month — see
        # _verified_only_from_month.
        verified_only=_verified_only_from_month(month, declaration),
        professional_tax_paise=professional_tax_paise,
        # §80CCD(2)'s cap is a percentage of SALARY, and the Explanation to
        # §80CCD defines that as basic plus DA where the terms of employment so
        # provide, "but excludes all other allowances and perquisites".
        #
        # Nothing passed it, so _build_request fell back to gross_salary_paise —
        # which is the allowances the Explanation excludes, plus the basic. On
        # ₹30,00,000 gross with ₹12,00,000 basic + DA and ₹2,50,000 of employer
        # NPS declared, the 10% cap was computed on ₹30,00,000 instead of
        # ₹12,00,000, allowing ₹2,50,000 where the section allows ₹1,20,000 and
        # under-withholding ₹40,560 for the year, per employee.
        #
        # The contribution is payroll's own record (POST-B-155). What an employee
        # DECLARES under the section is not deducted: it is the employer's
        # payment, and it is salary before it is a deduction.
        employer_nps_paise=employer_nps_paise,
        salary_for_80ccd2_paise=salary_for_80ccd2_paise,
        # Part III of the First Schedule — the OLD-regime nil band widens at 60
        # and again at 80. Nothing here supplied it before migration 333, so an
        # old-regime employee of 62 was withheld on the general ladder.
        date_of_birth=date_of_birth,
    )

    remaining_months = _months_remaining_for_spread(months_already_paid, months_employed_in_fy)
    outstanding = annual_tax - max(0, tds_already_deducted_paise)
    if outstanding <= 0:
        return 0
    return outstanding // max(1, remaining_months)


# From this month of the financial year, a declaration stops being taken on
# trust. Month 1 is April, so 10 is January — the point by which employers
# collect proofs, and the last quarter in which a shortfall can still be
# recovered from salary. §192(1) makes the employer answerable for a correct
# deduction, so a claim with no proof behind it must stop reducing tax while
# there is still salary left to correct it against.
PROOF_CUTOFF_MONTH_OF_FY: int = 10


def _verified_only_from_month(month: Optional[int], declaration) -> bool:
    if declaration is None:
        return False
    if not month or not (1 <= int(month) <= 12):
        return False
    m = int(month)
    index_in_fy = m - 3 if m >= 4 else m + 9
    return index_in_fy >= PROOF_CUTOFF_MONTH_OF_FY


def _compute_tds_192(taxable_annual_paise: int, fy: Optional[str] = None) -> int:
    """
    IT Act Section 192: TDS on salary, computed on projected annual taxable
    income. Employees are withheld under the new tax regime by default —
    Section 115BAC(1A) makes the new regime the default for individuals, and
    absent an employee declaration opting for the old regime (not yet
    modelled by this payroll module — see roadmap), the employer withholds
    on the new-regime basis. Includes Section 87A rebate (with marginal
    relief) and Section 2(29C) surcharge (with marginal relief) — a
    correctly-configured employer payroll system applies both when
    projecting a high earner's annual withholding, not just the plain slab
    rate. Rates come from the FY-versioned registry (statutory_rates.py),
    the same source of truth used by the ITR engine. Integer paise
    throughout — never float (CLAUDE.md).
    """
    rates = rates_for(fy)
    slabs = rates.new_regime_slabs
    tax = slab_tax_paise(taxable_annual_paise, slabs)
    tax_after_rebate = apply_rebate_87a(taxable_annual_paise, tax, rates.new_regime_rebate)
    surcharge = apply_surcharge_with_marginal_relief(
        taxable_annual_paise, tax_after_rebate, rates.surcharge_brackets,
        rates.new_regime_surcharge_cap_percent,
        lambda income_paise: slab_tax_paise(income_paise, slabs),
    )
    annual_tax = tax_after_rebate + surcharge
    annual_tax += cess_paise(annual_tax, rates)
    return annual_tax // 12
