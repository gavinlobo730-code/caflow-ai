"""
Form 24Q Q4 Annexure II — the annual salary detail behind Form 16.

WHY THIS AND NOT A FORM 16 GENERATOR

Because a self-generated Form 16 cannot lawfully be issued. CBDT Notification
09/2019 of 06-05-2019 requires Part B of the salary TDS certificate to be
DOWNLOADED FROM TRACES for every deduction made on or after 01-04-2018 — Part A
had been TRACES-only for years already. An employer who prints their own Form 16
has issued nothing; the employee's certificate is the one TRACES generated.

And TRACES generates Part B from ONE input: Annexure II of the Q4 24Q return, in
the format Notification 36/2019 substituted. Get that wrong and the portal
refuses with "Data Available in 24Q Annexure II is not as per prescribed format
to generate Form 16 Part B", which is a fault the CA discovers in June with the
issue deadline days away.

So the useful thing to build — the thing that actually produces Form 16 — is a
correct Annexure II. This module builds it from the payslips already finalised
and posted for the year, and it computes no tax.

WHAT PAYROLL KNOWS, AND WHAT IT CANNOT

The salary side is ours: §17(1) salary from the year's payslips, §16(iii)
professional tax actually deducted, §16(ia) standard deduction from the
FY-versioned rates, and the tax actually deducted.

The rest belongs to the employee, not the employer's books:

  * §17(2) perquisites: valued and recorded for the year where the CA records
    them. §17(3) profits in lieu: counted where they were recorded as such, in a
    month's one-time earnings, a final settlement or a payment after leaving.
  * exemptions under §10 — HRA under §10(13A) needs rent actually paid, LTA
    under §10(5) needs journeys actually taken. The payslip carries an HRA
    ALLOWANCE, which is not the same thing as an HRA exemption, and treating
    one as the other is the single most common way a Form 16 overstates relief.
  * Chapter VI-A — 80C, 80D and the rest are the employee's declarations with
    proofs behind them.
  * other income the employee reported to the employer under §192(2B), and the
    tax others deducted or collected: carried where the declaration holds them.

None of that is invented here. Each is returned as an explicit gap naming what
is missing and who holds it, so the CA fills it in before filing Q4 rather than
discovering it when TRACES rejects the certificate.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from domain.income_tax.statutory_rates import new_regime_is_the_default
from domain.money_sentence import rupee_text
from domain.pan import is_pan
from domain.payroll import claims
from domain.spreadsheet_file import safe_writer
from domain.tds.provisions import provision
from domain.tds.vocabulary import ACT_1961, act_for_fy



@dataclass
class AnnexureIIRow:
    """One employee's annual salary detail.

    Every figure is in paise and every one of them came off a payslip, except
    the standard deduction, which is statutory.
    """
    employee_id: str
    name: str
    pan: str
    months_paid: int

    salary_17_1_paise: int              # §17(1) — salary as defined
    perquisites_17_2_paise: int = 0     # §17(2) — NOT modelled; see gaps
    profits_in_lieu_17_3_paise: int = 0  # §17(3): the settlement's, a payment after leaving and a month's own (POST-B-166)

    exempt_under_10_paise: int = 0      # §10 — employee's, see gaps
    standard_deduction_16_ia_paise: int = 0
    professional_tax_16_iii_paise: int = 0

    chapter_vi_a_paise: int = 0         # employee's declarations, see gaps, with the deduction for the employer's NPS contribution
    #: The employer's NPS contribution inside the salary, and what of it is inside the deductions (§17(1)(viii), §80CCD(2); migration 978).
    employer_nps_paise: int = 0
    employer_nps_deducted_paise: int = 0
    tds_deducted_paise: int = 0

    # WHAT THE EMPLOYEE FURNISHED OF SALARY FROM ANOTHER EMPLOYER IN THE YEAR (POST-A-084): the statement's "Reported Taxable
    # Amount on which tax is deducted by previous employer(s)" and "Reported amount of tax deducted at source by other
    # employer(s)", read 25-12-2026 in Protean's file format for the Q4 salary detail record (docs/compliance/sources/protean/),
    # whose "Total amount of salary" is this employer's taxable amount plus the reported one, with the section 16 deductions
    # taken once from that total. Nil where nothing was furnished. The professional tax is what the other employer deducted,
    # s.16(iii) being "any sum paid by the assessee on account of a tax on employment".
    other_employer_salary_paise: int = 0
    other_employer_tds_paise: int = 0
    other_employer_professional_tax_paise: int = 0

    # WHAT ELSE THE EMPLOYEE REPORTED UNDER §192(2B) (POST-A-929): other income offered for TDS, and "other tax deducted at source or tax
    # collected at source, other than (388)", column 388A, asked for from FY 2024-25 (Protean's Q4 format, field 81). This employer
    # deducted on the first and gave credit for the second, so a statement without them would not tie to the tax it shows.
    reported_other_income_paise: int = 0
    reported_other_tax_paise: int = 0

    # HOW MUCH OF THE ROW THIS PRODUCT DID NOT PAY (POST-A-082). THIS employer paid it before the product ran its payroll, off the
    # employee's opening position. It is INSIDE the salary, tax, professional tax and months above, because the statement's own
    # fields are this employer's for the whole year ("Total Amount of tax deducted at source by the current employer for the whole
    # year [aggregate ... for all the four quarters]", Protean's Q4 format, field 36), and is kept here so a reader can see it.
    before_product_months: int = 0
    before_product_salary_paise: int = 0
    before_product_tds_paise: int = 0

    # 24Q Annexure II carries "Whether opting for taxation u/s 115BAC" as a
    # field of its own, and every deduction above has to be consistent with it.
    # Defaults to the new regime because §115BAC(1A) is the default and an
    # employee who intimated nothing is withheld on that basis.
    uses_new_regime: bool = True

    @property
    def gross_salary_paise(self) -> int:
        return (self.salary_17_1_paise + self.perquisites_17_2_paise
                + self.profits_in_lieu_17_3_paise)

    @property
    def total_salary_paise(self) -> int:
        """This employer's salary and the salary reported from another employer: the statement's "Total amount of salary"."""
        return self.gross_salary_paise + self.other_employer_salary_paise

    @property
    def net_salary_paise(self) -> int:
        return self.total_salary_paise - self.exempt_under_10_paise

    @property
    def total_tds_paise(self) -> int:
        """Tax deducted for the whole year: this employer's and what another employer reported deducting."""
        return self.tds_deducted_paise + self.other_employer_tds_paise

    @property
    def allowable_professional_tax_paise(self) -> int:
        """§16(iii) professional tax, but only where the regime allows it.

        §115BAC(2)(i) computes total income without any deduction under section
        16 SAVE clause (ia) — the standard deduction, which Finance Act 2023 put
        back for the new regime. Clause (ii) entertainment allowance and clause
        (iii) professional tax stay excluded.

        This was claimed for everyone until now, and since payroll withholds on
        the new regime by default that meant it was claimed for everyone it was
        NOT available to. It understates income under the salary head, so the
        annexure disagrees with TRACES' own computation of Part B — a Form 16
        that is wrong in the employee's favour and traceable to the employer.
        """
        return 0 if self.uses_new_regime else (self.professional_tax_16_iii_paise + self.other_employer_professional_tax_paise)

    @property
    def income_under_salaries_paise(self) -> int:
        """§15-17 head total, after the §16 deductions. Floored at zero: the
        salary head cannot produce a loss."""
        return max(0, self.net_salary_paise
                   - self.standard_deduction_16_ia_paise
                   - self.allowable_professional_tax_paise)


@dataclass
class AnnexureII:
    rows: list[AnnexureIIRow] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def is_ready(self) -> bool:
        """Ready to FILE. Gaps do not block — they are things only the CA can
        supply, and an Annexure II with no Chapter VI-A is correct for an
        employee who declared none. Problems do block."""
        return bool(self.rows) and not self.problems

    def totals(self) -> dict:
        return {
            "employees": len(self.rows),
            "gross_salary_paise": sum(r.gross_salary_paise for r in self.rows),
            "income_under_salaries_paise": sum(r.income_under_salaries_paise for r in self.rows),
            "tds_paise": sum(r.tds_deducted_paise for r in self.rows),
            # Reported from other employers, apart: this employer deducted none of it and remits none of it.
            "other_employer_salary_paise": sum(r.other_employer_salary_paise for r in self.rows),
            "other_employer_tds_paise": sum(r.other_employer_tds_paise for r in self.rows),
            "reported_other_income_paise": sum(r.reported_other_income_paise for r in self.rows),
            "reported_other_tax_paise": sum(r.reported_other_tax_paise for r in self.rows),
        }


_SALARY_COMPONENTS = (
    "basic_paise", "hra_paise", "da_paise", "lta_paise", "medical_paise",
    "special_allowance_paise", "other_allowances_paise",
    # One-time and variable earnings (migration 331) — bonus, incentive,
    # ex-gratia, arrears — all salary under §17(1)(iv).
    #
    # DELIBERATELY one_time_TAXABLE_paise and not one_time_earnings_paise. The
    # slip stores both because they differ: a genuine reimbursement of
    # expenditure is paid to the employee, is in gross and in net, and is not
    # their income. This is the exact case the comment below anticipated when it
    # said summing components rather than gross keeps a non-salary component out
    # of the salary figure — the first component to actually be one.
    "one_time_taxable_paise",
    # The client's own pay heads (migration 967), the part of them that is salary. The same distinction, for the same reason.
    "own_taxable_paise",
)



def _verified_reliefs(decl, salary_17_1_paise: int) -> tuple:
    """(§10 exemptions, Chapter VI-A) a verified declaration supports.

    Reads only what the CA actually verified. An unverified declaration
    contributes nothing here even though it may have reduced withholding for the
    first three quarters — the two are different questions. Withholding is an
    estimate the year can still correct under §192(3); the annexure is the input
    to a certificate, and there is no correcting that after TRACES issues it.

    The regime gate is the same one the tax engine applies, restated in terms of
    the annexure's own columns rather than recomputed: under §115BAC(2) the new
    regime allows no §10(13A), no §10(5), and of Chapter VI-A only §80CCD(2).
    """
    from domain.payroll import declarations as _d

    if not getattr(decl, "proofs_verified", False):
        return 0, 0

    # §80CCD(2) is the one Chapter VI-A head that survives §115BAC(2) for a salaried employee, and it is not the employee's to claim here: the contribution is
    # the employer's, taken from payroll's own record with the salary it is part of (`_employer_nps_allowed`).
    if decl.uses_new_regime:
        return 0, 0

    hra_exempt = 0
    rent = decl.rent_paid(verified_only=True)
    if rent > 0:
        from domain.income_tax.itr_engine import HRADetails
        hra_exempt = HRADetails(
            basic_salary_paise=decl.hra_basic_plus_da_paise,
            hra_received_paise=decl.hra_received_paise,
            rent_paid_paise=rent,
            is_metro=decl.rent_is_metro,
        ).exemption_paise()
    lta_exempt = decl.lta_verified_paise if decl.proofs_verified else 0
    exempt_10 = min(hra_exempt + max(0, lta_exempt), salary_17_1_paise)

    chapter_vi_a = sum(
        decl.total_for(sec, verified_only=True) for sec in _d.VALID_SECTIONS if sec != _d.SECTION_80CCD2)
    return exempt_10, chapter_vi_a


def _employer_nps_allowed(slips: list[dict], *, uses_new_regime: bool, fy: str) -> tuple[int, int]:
    """(the employer's NPS contributions of the year, what §80CCD(2) deducts of them): the percentage of the year's basic pay and DA."""
    from domain.income_tax.itr_engine import section_80ccd2_cap_percent
    paid = sum(int(s.get("nps_employer_paise") or 0) for s in slips)
    if not paid:
        return 0, 0
    percent = section_80ccd2_cap_percent(is_government_employee=False, use_new_regime=uses_new_regime, fy=fy)
    return paid, min(paid, sum(int(s.get("basic_paise") or 0) + int(s.get("da_paise") or 0) for s in slips) * percent // 100)


def _reported_loss_gap(label: str, decl, reported_under: str) -> list[str]:
    """A house property loss is one figure with the other income in the statement (column 352), and only the admissible part of it."""
    if decl.uses_new_regime or decl.house_property_loss_declared_paise <= 0:
        return []
    return [
        f"{label}: a house property loss of {rupee_text(decl.house_property_loss_declared_paise)} was reported ({reported_under}) and is not in "
        "these columns. The statement takes it off the other income, and only the part that can be set off in the year."
    ]


def _rent_exemption_gap(label: str, decl, before_months: int) -> list[str]:
    """The rent exemption is worked on the HRA of the months run here; an opening position is one total and does not say how much of it was HRA."""
    if not before_months or decl.uses_new_regime or not decl.proofs_verified or decl.rent_paid(verified_only=True) <= 0:
        return []
    return [
        f"{label}: the exemption for rent is worked on the salary and HRA of the months run here. The {before_months} "
        "month(s) paid before are one total, which does not say how much of it was HRA, so the exemption may be less "
        "than the year's. Work the year's own figure from the old system's payslips."
    ]


def build_annexure_ii(
    *,
    slips: list[dict],
    employees_by_id: dict[str, dict],
    financial_year: str,
    standard_deduction_paise: int,
    old_regime_standard_deduction_paise: Optional[int] = None,
    months_expected: int = 12,
    declarations_by_employee: Optional[dict] = None,
    perquisites_by_employee: Optional[dict] = None,
    settlements_by_employee: Optional[dict] = None,
    other_employer_by_employee: Optional[dict] = None,
    opening_by_employee: Optional[dict] = None,
) -> AnnexureII:
    """Aggregate a financial year's finalised payslips into Annexure II rows.

    `slips` are every payroll_slips row for the year, across all twelve runs. `financial_year` is that year: the notes name each provision
    in the words of the Act that governs it (domain/tds/provisions.py), and no figure depends on it.

    `declarations_by_employee` maps employee id to a
    domain.payroll.declarations.Declaration. Where one exists it supplies the
    regime and the reliefs the employee claimed — which is how three of the four
    gaps below stop being gaps. Only VERIFIED figures are carried: an annexure
    is the input TRACES generates a certificate from, and a certificate resting
    on an unproved claim is the employer's exposure, not the employee's.

    THE TWO STANDARD DEDUCTIONS ARE DIFFERENT NUMBERS.

    `standard_deduction_paise` is §16(ia) for the NEW regime;
    `old_regime_standard_deduction_paise` is §16(ia) for the OLD one. §16(ia) is
    the single clause of section 16 that survives §115BAC(2)(i) — which is
    exactly why it is easy to treat as regime-blind — but Finance (No. 2) Act
    2024 raised only the new regime's figure to ₹75,000 and left the old one at
    ₹50,000. Giving every row the new regime's figure understates income under
    the head Salaries by ₹25,000 for each old-regime employee, on the annexure
    TRACES builds Form 16 Part B from. This row already knows which regime it
    is on: it consults `uses_new_regime` for professional tax a few lines below,
    and it now consults it here too.

    The old-regime figure is optional only so a caller with no old-regime
    employees need not supply it. Where one turns up and it was not supplied,
    the row keeps the figure that was given and the annexure says so as a gap
    — a wrong number nobody is told about is the thing this module exists to
    avoid.

    `other_employer_by_employee` maps employee id to what the employee furnished
    of salary from another employer in the year (`other_employer.Reported`): the
    salary, the tax that employer deducted and any professional tax it deducted.
    They are carried in their own columns and the section 16 deductions are
    taken once, from the total (see the row).

    `opening_by_employee` maps employee id to what THIS employer paid and
    deducted in the year before the product ran its payroll (the stored
    `payroll_opening_positions` row, POST-A-082). It is this employer's own, so
    it is added into the salary, the tax, the professional tax and the months,
    and a sentence says how much of each came from it. An employee who has a
    position and no payslip here (they left before the first run) still has a
    row: the statement is the year's.
    """
    out = AnnexureII()
    by_emp: dict[str, list[dict]] = {}
    for s in slips:
        by_emp.setdefault(s.get("employee_id"), []).append(s)
    openings = {str(k): o for k, o in (opening_by_employee or {}).items() if int(o.get("months_paid") or 0) > 0}
    # Somebody whose settlement, or whose payment after leaving, is the only thing the year paid them has a row too: tax was deducted from it.
    held = {str(k) for k in by_emp}
    by_emp.update({emp_id: [] for emp_id in [*openings, *map(str, settlements_by_employee or {})] if emp_id not in held})

    declarations_by_employee = declarations_by_employee or {}
    perquisites_by_employee = perquisites_by_employee or {}
    settlements_by_employee = settlements_by_employee or {}
    other_employer_by_employee = other_employer_by_employee or {}
    in_the_years_act = lambda name, short=False: provision(name, fy_label=financial_year, short=short)  # noqa: E731
    any_undeclared = False
    any_unvalued_perquisites = False

    for emp_id, emp_slips in sorted(by_emp.items(), key=lambda kv: str(kv[0])):
        emp = employees_by_id.get(emp_id) or {}
        name = (emp.get("name") or "").strip()
        label = name or emp_id or "unknown employee"

        pan = str(emp.get("pan") or "").strip().upper()
        if not is_pan(pan):
            out.problems.append(
                f"{label}: PAN {pan or 'missing'!r} is not valid. TRACES generates "
                f"the salary certificate (Form 16, or Form 130 from FY 2026-27) "
                f"against the PAN, so it cannot be issued at all without it."
            )
            continue

        # §17(1). Summed from the components rather than from gross_paise, so a
        # future component that is NOT salary (a reimbursement, say) cannot walk
        # into the salary figure just by being on the payslip.
        salary = sum(int(s.get(c) or 0) for s in emp_slips for c in _SALARY_COMPONENTS)
        pt = sum(int(s.get("pt_paise") or 0) for s in emp_slips)
        tds = sum(int(s.get("tds_paise") or 0) for s in emp_slips)
        opening = openings.get(str(emp_id)) or {}
        before_months, before_salary, before_tds = (int(opening.get(k) or 0) for k in ("months_paid", "gross_paise", "tds_paise"))
        salary += before_salary
        pt += int(opening.get("pt_paise") or 0)
        tds += before_tds

        # A leaver's settlement is salary of the year of RECEIPT (§15) and
        # belongs in this annexure like any other month's pay — which, until it
        # was wired in, it did not: the settlement was computed, shown, and
        # never reached anyone's Form 16.
        #
        # Its components land on the line the statute puts them on rather than
        # all being lumped into §17(1): §17(1)(va) expressly makes a payment for
        # leave not availed SALARY, while gratuity is a termination payment and
        # sits under §17(3). The §10 exemptions come off separately, which is
        # what the annexure's own format asks for.
        settled = settlements_by_employee.get(emp_id) or {}
        salary += int(settled.get("gross_17_1_paise") or 0)
        # What a month's pay carried of the same kind (POST-B-166): in the salary total above through `one_time_taxable_paise`, and moved to its own line.
        in_the_months = sum(int(s.get("one_time_in_lieu_paise") or 0) for s in emp_slips)
        salary -= in_the_months
        profits_in_lieu = int(settled.get("gross_17_3_paise") or 0) + in_the_months
        # A claim paid for something that is not the employer's work is a perquisite at what it cost the employer (POST-B-149): moved from salary to that line.
        claimed_perquisites = sum(claims.perquisite_of(s) for s in emp_slips)
        salary -= claimed_perquisites
        exempt_10 = int(settled.get("exempt_paise") or 0)
        tds += int(settled.get("tds_paise") or 0)

        perquisite_value = sum(int(p.get("value_paise") or 0)
                               for p in perquisites_by_employee.get(emp_id, [])) + claimed_perquisites
        if salary > 0 and not perquisites_by_employee.get(emp_id):
            any_unvalued_perquisites = True

        decl = declarations_by_employee.get(emp_id)
        if decl is None:
            any_undeclared = True
            uses_new_regime, chapter_vi_a = new_regime_is_the_default(financial_year), 0
        else:
            uses_new_regime = decl.uses_new_regime
            declared_exempt, chapter_vi_a = _verified_reliefs(decl, salary)
            out.gaps.extend(_rent_exemption_gap(label, decl, before_months))
            out.gaps.extend(_reported_loss_gap(label, decl, in_the_years_act("reported_to_employer", True)))
            exempt_10 += declared_exempt
            if not decl.proofs_verified:
                out.gaps.append(
                    f"{label}: a declaration exists but its proofs were never "
                    f"verified, so nothing from it is carried here. Verify it or "
                    f"file the annexure without it — a certificate resting on an "
                    f"unproved claim is the employer's exposure under {in_the_years_act('salary_estimate')}."
                )

        # §17(1)(viii) with §80CCD(2) (POST-B-155): the employer's NPS contribution is salary, and is deducted up to its limit at this employee's regime.
        nps, nps_allowed = _employer_nps_allowed(emp_slips, uses_new_regime=uses_new_regime, fy=financial_year)
        salary += nps
        chapter_vi_a += nps_allowed

        # §16(ia) at THIS employee's regime — see the docstring. The old-regime
        # figure is ₹50,000 where the new regime's is ₹75,000, and the row
        # already carries the regime it was withheld on.
        standard_deduction = standard_deduction_paise
        if not uses_new_regime:
            if old_regime_standard_deduction_paise is None:
                out.gaps.append(
                    f"{label}: on the OLD regime, but no old-regime "
                    f"standard deduction ({in_the_years_act('standard_deduction')}) was supplied, so the new regime's "
                    f"figure is used. The two differ — ₹75,000 against ₹50,000 "
                    f"— and TRACES computes Part B from what is filed here."
                )
            else:
                standard_deduction = old_regime_standard_deduction_paise

        reported = other_employer_by_employee.get(str(emp_id))
        other_salary = max(0, int(getattr(reported, "salary_paise", 0) or 0))

        out.rows.append(AnnexureIIRow(
            employee_id=str(emp_id),
            name=name.upper(),
            pan=pan,
            months_paid=len(emp_slips) + before_months,
            before_product_months=before_months,
            before_product_salary_paise=before_salary,
            before_product_tds_paise=before_tds,
            salary_17_1_paise=salary,
            profits_in_lieu_17_3_paise=profits_in_lieu,
            uses_new_regime=uses_new_regime,
            perquisites_17_2_paise=perquisite_value,
            exempt_under_10_paise=exempt_10,
            chapter_vi_a_paise=chapter_vi_a,
            employer_nps_paise=nps,
            employer_nps_deducted_paise=nps_allowed,
            # s.16(ia): the figure "or the amount of the salary, whichever is less". Salary includes perquisites and profits in lieu of salary
            # (s.17(1)(iv)), what is exempt under s.10 is no part of it, and it is the year's, from every employer the detail carries.
            standard_deduction_16_ia_paise=min(standard_deduction, max(0, salary + perquisite_value + profits_in_lieu - exempt_10) + other_salary),
            professional_tax_16_iii_paise=pt,
            tds_deducted_paise=tds,
            other_employer_salary_paise=other_salary,
            other_employer_tds_paise=max(0, int(getattr(reported, "tds_paise", 0) or 0)),
            other_employer_professional_tax_paise=max(0, int(getattr(reported, "professional_tax_paise", 0) or 0)),
            reported_other_income_paise=max(0, int(getattr(decl, "other_income_declared_paise", 0) or 0)),
            reported_other_tax_paise=max(0, int(getattr(decl, "other_tax_paise", 0) or 0)),
        ))

        if before_months:
            out.gaps.append(
                f"{label}: {before_months} month(s) before {str(opening.get('first_month_here') or '')[:7]} are carried from the opening "
                f"position recorded for them: {rupee_text(before_salary)} of salary and {rupee_text(before_tds)} of tax. The tax must be the "
                "tax the quarterly statements filed for those months show, because the year's figure here is the total of all four."
            )
        if settled and not emp_slips and not before_months:
            out.gaps.append(f"{label}: no month's pay in the year. What is here is their settlement, or what was paid to them after they left.")
        elif len(emp_slips) + before_months < months_expected:
            out.gaps.append(
                f"{label}: {len(emp_slips) + before_months} months of payroll, not {months_expected}. "
                + ("The salary and tax reported from another employer are carried in their own columns."
                   if reported is not None else
                   "If they joined mid-year, salary from the PREVIOUS employer that the employee furnished "
                   "belongs in this annexure: record it under Other employers and it is carried here.")
            )

    if any_unvalued_perquisites:
        # Narrowed from "nil for everyone" to "nil for those with nothing
        # valued": perquisites are now computed under Rule 3 and stored
        # (migration 299), so an employee WITH a valuation is no longer a gap.
        out.gaps.append(
            f"Some employees have no perquisite ({in_the_years_act('perquisites')}) valued for the year, so "
            "nil is reported for them. That is correct for anyone with no "
            "company car, accommodation, concessional loan or other benefit — "
            "and wrong for anyone who has one and was never valued. A profit in lieu of salary "
            f"({in_the_years_act('profits_in_lieu', True)}) is counted where it was recorded as one: in a month's one-time earnings, in a final settlement or "
            "as a payment after leaving."
        )
    if any_undeclared:
        out.gaps.append(
            "Some employees filed no declaration of their claims, so their exemptions under "
            f"{in_the_years_act('salary_exemptions')} and their deductions under {in_the_years_act('declared_deductions', True)} are nil here. That is the correct figure for "
            "someone who claimed nothing — and the wrong one for someone who simply "
            f"was never asked. HRA under {in_the_years_act('rent_allowance', True)} needs rent ACTUALLY PAID and LTA "
            f"under {in_the_years_act('leave_travel', True)} journeys actually taken; an HRA allowance on a payslip is "
            "not an HRA exemption, and treating one as the other is the commonest "
            "way a salary certificate overstates relief."
        )

    return out


def months_not_run_gaps(missing: list[str], openings: dict, employees: dict) -> list[str]:
    """What to say of the year's months with no finalised payroll here. A month before the first month an opening position names was paid
    before the product, so it is in the detail for an employee who has a position and missing for one who was employed then and has
    none: that person is named. Every other month missing is a month nobody ran."""
    if not missing:
        return []
    firsts = [str(o.get("first_month_here"))[:7] for o in openings.values()]
    before = [m for m in missing if firsts and m < max(firsts)]
    out = []
    not_run = [m for m in missing if m not in before]
    if not_run:
        out.append("No finalised payroll for " + ", ".join(not_run) + ". Annexure II covers the whole year, so any month missing here is "
                   "salary the certificate will not show.")
    if before:
        without = sorted(str(e.get("name") or i) for i, e in employees.items()
                         if i not in openings and str(e.get("joining_date") or "")[:7] <= before[-1])
        out.append(f"{before[0]} to {before[-1]} were before this product ran the payroll, so they are in this detail only for an employee "
                   "with an opening position." + (f" No position is recorded for {', '.join(without)}, who may have been paid then: record "
                                                  "one, with nil months where they were not." if without else ""))
    return out


# ── The annexure as a file ────────────────────────────────────────────────────
#
# Built HERE and not in the browser, for the same reason form24q.to_csv is: the
# column order and the §16 treatment are statutory, and a second implementation
# in TypeScript would be a second answer to "what is income under the head
# Salaries". The screen downloads what this produces.
#
# The column order follows Notification 36/2019's substituted Annexure II, which
# is also the order a CA reads it in: who, then gross under §17, then what §10
# takes out, then the §16 deductions, then Chapter VI-A, then the tax.
ANNEXURE_II_COLUMNS: tuple[tuple[str, str], ...] = (
    ("Employee Name", "name"),
    ("PAN", "pan"),
    ("Months Paid", "months_paid"),
    ("Regime", "_regime"),
    ("Salary u/s 17(1)", "salary_17_1_paise"),
    ("Perquisites u/s 17(2)", "perquisites_17_2_paise"),
    ("Profits in lieu u/s 17(3)", "profits_in_lieu_17_3_paise"),
    ("Gross Salary", "gross_salary_paise"),
    ("Salary reported by other employer(s)", "other_employer_salary_paise"),
    ("Total Salary", "total_salary_paise"),
    ("Exempt u/s 10", "exempt_under_10_paise"),
    ("Net Salary", "net_salary_paise"),
    ("Standard Deduction u/s 16(ia)", "standard_deduction_16_ia_paise"),
    ("Professional Tax u/s 16(iii)", "allowable_professional_tax_paise"),
    ("Income under the head Salaries", "income_under_salaries_paise"),
    ("Other income reported u/s 192(2B)", "reported_other_income_paise"),
    ("Chapter VI-A", "chapter_vi_a_paise"),
    ("Of it, for the employer's NPS contribution", "employer_nps_deducted_paise"),
    ("TDS Deducted", "tds_deducted_paise"),
    ("TDS reported by other employer(s)", "other_employer_tds_paise"),
    ("Other TDS and TCS reported u/s 192(2B)", "reported_other_tax_paise"),
)

#: The same columns for a year of the Income-tax Act 2025, where the section numbers differ: s.16 (salary), s.17 (perquisites), s.18 (profits in
#: lieu), s.19 (the standard deduction, professional tax, and gratuity and leave encashment, which that Act deducts and does not exempt),
#: Schedule III (rent and leave travel) and Chapter VIII.
_HEADINGS_2025_ACT: dict[str, str] = {
    "salary_17_1_paise": "Salary u/s 16",
    "perquisites_17_2_paise": "Perquisites u/s 17(1)",
    "profits_in_lieu_17_3_paise": "Profits in lieu u/s 18(1)",
    "exempt_under_10_paise": "Exempt under Schedule III, with gratuity and leave encashment u/s 19(1)",
    "standard_deduction_16_ia_paise": "Standard Deduction u/s 19(1)",
    "allowable_professional_tax_paise": "Professional Tax u/s 19(1)",
    "chapter_vi_a_paise": "Chapter VIII",
    "reported_other_income_paise": "Other income reported u/s 392(4)",
    "reported_other_tax_paise": "Other TDS and TCS reported u/s 392(4)",
}


def annexure_columns(financial_year: str) -> tuple[tuple[str, str], ...]:
    """The columns under the headings of the Act that governs the year."""
    if act_for_fy(financial_year) == ACT_1961:
        return ANNEXURE_II_COLUMNS
    return tuple((_HEADINGS_2025_ACT.get(key, heading), key) for heading, key in ANNEXURE_II_COLUMNS)


_MONEY_COLUMNS = frozenset(k for _h, k in ANNEXURE_II_COLUMNS if k.endswith("_paise"))


def _rupees(paise) -> str:
    """Integer paise to a plain rupee string. Never float (project rupee rule);
    unformatted because a spreadsheet must read the cell as a number."""
    p = int(paise or 0)
    sign = "-" if p < 0 else ""
    p = abs(p)
    return f"{sign}{p // 100}.{p % 100:02d}"


def to_csv(ann: "AnnexureII", *, financial_year: str) -> bytes:
    """Annexure II as a file a CA can check, keep and key into the FVU utility.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This is the working paper behind
    # Annexure II, not the return and not a Form 16: Part B is DOWNLOADED FROM
    # TRACES (CBDT Notification 09/2019) after Q4 is filed. Nothing here issues
    # a certificate and nothing here transmits anything.

    THE GAPS GO IN THE FILE. They name what the employer's books cannot know
    and the employee holds — §17(2), the §10 exemptions, Chapter VI-A — and a
    CSV of names and taxable salary that does not say what is missing gets
    forwarded, filed and turned into a certificate. A banner on the screen that
    produced it does not travel with it.
    """
    import io as _io

    buf = _io.StringIO()
    writer = safe_writer(buf)

    # The year's own form and certificate, as the screen shows them: a file headed "Form 24Q" for FY 2026-27 names a form that year has not got.
    writer.writerow([f"# {salary_detail_heading(financial_year)} — {financial_year}"])
    writer.writerow([f"# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. {salary_detail_note(financial_year)}"])
    for problem in ann.problems:
        writer.writerow([f"# NOT READY: {problem}"])
    for gap in ann.gaps:
        writer.writerow([f"# MISSING: {gap}"])
    writer.writerow([])

    writer.writerow([h for h, _k in annexure_columns(financial_year)])
    for row in ann.rows:
        writer.writerow([_annexure_cell(row, key, financial_year) for _h, key in ANNEXURE_II_COLUMNS])

    if ann.rows:
        totals = ann.totals()
        line = ["" for _ in ANNEXURE_II_COLUMNS]
        line[0] = "TOTAL"
        for header, key in (("Gross Salary", "gross_salary_paise"),
                            ("Income under the head Salaries",
                             "income_under_salaries_paise"),
                            ("TDS Deducted", "tds_paise")):
            index = [h for h, _k in ANNEXURE_II_COLUMNS].index(header)
            line[index] = _rupees(totals[key])
        writer.writerow(line)

    # utf-8-sig for the same reason the 24Q working paper carries one: this is
    # opened in a spreadsheet, not uploaded to a portal, and without the BOM
    # Excel reads an employee's name in the local code page.
    return buf.getvalue().encode("utf-8-sig")


def _annexure_cell(row: "AnnexureIIRow", key: str, financial_year: str) -> str:
    if key == "_regime":
        # The annexure carries "Whether opting for taxation u/s 115BAC" as a
        # field of its own, and every §16 figure above has to be consistent
        # with it — see allowable_professional_tax_paise.
        if not row.uses_new_regime:
            return "Old"
        return "115BAC (new)" if act_for_fy(financial_year) == ACT_1961 else "202 (new)"
    value = getattr(row, key, "")
    if key in _MONEY_COLUMNS:
        return _rupees(value)
    return "" if value is None else str(value)


# ── What the year's salary detail is called and what TRACES makes of it (POST-A-629) ────────────────────────────────────
#
# Up to FY 2025-26 the detail is Annexure II of Form 24Q and TRACES builds Part B of each employee's Form 16 from it (CBDT
# Notification 09/2019). From tax year 2026-27 the salary statement is Form 138 and the certificate Form 130, which has three
# parts where Form 16 had two (domain/tds/vocabulary). Which part of Form 130 carries this detail is not confirmed from a text
# held here, so the sentence for those years does not name one.
def salary_detail_heading(fy: str) -> str:
    from domain.tds import vocabulary
    statement = vocabulary.statement_form("salary", fy_label=fy)
    if vocabulary.act_for_fy(fy) == "1961":
        return f"Form {statement} Annexure II — annual salary detail"
    return f"Form {statement} — annual salary detail"


def salary_detail_note(fy: str) -> str:
    from domain.tds import vocabulary
    certificate = vocabulary.certificate_form("salary_certificate", fy_label=fy)
    if vocabulary.act_for_fy(fy) == "1961":
        return (f"Filed with Q4. TRACES builds each employee's Form {certificate} Part B from it — nothing here issues a "
                f"certificate, and Part B is downloaded from TRACES (CBDT Notification 09/2019).")
    return (f"The detail Form {vocabulary.statement_form('salary', fy_label=fy)} carries for each employee for the year. TRACES "
            f"generates Form {certificate}, and nothing here issues a certificate. Form {certificate} has three parts where Form 16 "
            "had two; which part carries this detail, and which quarter's statement carries it, are not confirmed from a text held "
            "here.")
