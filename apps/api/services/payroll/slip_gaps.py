"""What a payroll run says it did not compute, in words a CA can act on."""

from typing import Mapping, Optional
from datetime import date
from domain.payroll import employer_nps, pay_formula, pay_heads, pf_terms
from domain.tds.provisions import provision
from domain.payroll import lwf as lwf_domain
from domain.payroll.professional_tax import classify_for_employee as classify_pt_for_employee
from domain.payroll import age as age_domain
from domain.payroll import declarations as decl_domain
from domain.payroll import claims as claims_domain
from domain.payroll import opening_position as opening_domain
from domain.income_tax.statutory_rates import fy_rate_gap as income_tax_rate_gap
from services.payroll import payroll_scope, run_builder, slip_inputs


def _attendance_gap(emp: dict, attendance_entered: bool) -> list[str]:
    """The gap when NOBODY entered attendance for this employee this month.

    _compute_slip defaults working_days and days_present to 26 and lop_days to
    0, and public.attendance's own columns default the same way (migration
    027). So a client who has sent nothing produces a run that pays every
    employee a full month — and the slip, and the payslip PDF that prints
    "Working Days 26 / Days Present 26", assert as fact something nobody
    established.

    The same shape as _statutory_gaps and for the same reason: a zero LOP
    because a human confirmed full attendance and a zero LOP because nobody
    said anything are the same number meaning opposite things.

    WARNS RATHER THAN BLOCKS, matching statutory_gaps exactly. A run is a DRAFT
    — nothing is posted, nothing is paid, no journal exists until Finalize —
    so refusing to compute it would stop a CA seeing the very figures that tell
    them what is missing. Inventing a second convention for a second kind of
    gap is how a screen ends up with two ideas of what "incomplete" means.
    """
    if attendance_entered:
        return []
    who = emp.get("name") or emp.get("id") or "employee"
    return [f"{who}: no attendance entered for this month — paid a full month "
            f"on the 26-day default. Enter it, or confirm the default is right."]


def _opening_position_gap(emp: dict, month: str, fy: str, tds_ytd: dict) -> list[str]:
    """A named gap for an employee this product has no earlier month for in the year and who was employed before this month
    (POST-A-082). Listed with the run like the other statutory gaps; it blocks nothing, because a client that really started the
    employee this month, or whose first run this is in April, is the ordinary case and has nothing to record. An opening position
    of nil months is an answer and silences it. An unreadable joining date cannot rule an earlier month out, so it is named.

    A `tds_ytd` whose read FAILED (`_UnreadYtd`) is not "nothing on file": the earlier months or the positions may well exist, so
    every employee who could have had an earlier month is named with what could not be read, whether or not they are in it."""
    if month[5:7] == "04":
        return []
    joined = str(emp.get("joining_date") or "")[:7]
    if joined and joined >= month[:7] and len(joined) == 7:
        return []
    if getattr(tds_ytd, "unread", False):
        return [opening_domain.unread_sentence(emp.get("name") or "An employee", month)]
    if emp.get("id") in tds_ytd:
        return []
    return [opening_domain.gap_sentence(emp.get("name") or "An employee", month)]


def _statutory_gaps(emp: dict, pt_covered: Optional[set] = None, on: Optional[date] = None, *,
                    fund: Mapping[str, lwf_domain.Act] = lwf_domain.ACTS) -> list[str]:
    """Statutory deductions this employee's state levies that we did not compute.

    A zero PT for Delhi and a zero PT for Gujarat are the same number meaning
    opposite things — "nothing is due" and "something is due and nobody worked
    it out". _compute_pt cannot tell them apart, because it returns an int; this
    does, so the run can report it.

    The Labour Welfare Fund is here for every State that levies one and is not
    worked out (`fund`): Maharashtra and Karnataka are, and any State the firm
    recorded itself. What a run cannot say of those is asked once a State, not
    once an employee (`lwf.gaps`).
    """
    gaps: list[str] = []
    who = emp.get("name") or emp.get("id") or "employee"
    if unsaid := pf_terms.membership_not_said(emp.get("pf_applicable"), emp.get("eps_eligible", True), f"{who} is"):
        gaps.append(f"{unsaid} Until then the whole of the employer's share is shown as provident fund.")
    if emp.get("pt_applicable"):
        state = (emp.get("pt_state") or "").strip().upper()
        # The EMPLOYEE-level question, not the state-level one (PAY-05). A
        # blank state is "not a gap" as a statement about a state code and is
        # exactly a gap once the CA has ticked pt_applicable: nothing is
        # withheld, month after month, with nothing to show it.
        pt = classify_pt_for_employee(True, emp.get("pt_state"), on, emp.get("pt_local_body"))
        # A state the FIRM has recorded usable slabs for is no longer a gap —
        # the deduction was computed, from a notification somebody read
        # (migration 327). Covered is decided once per run, because whether a
        # recorded set is usable depends on the payroll month's date and on the
        # bands covering every wage, not merely on rows existing.
        if pt.is_gap and state not in (pt_covered or set()):
            gaps.append(f"{(emp.get('name') or emp.get('id') or 'employee')}: {pt.note}")
    lwf = lwf_domain.classify_state(emp.get("pt_state"), fund)
    if lwf.is_gap:
        gaps.append(f"{(emp.get('name') or emp.get('id') or 'employee')}: {lwf.note}")
    return gaps


def _age_gap(emp: dict, declaration, fy: Optional[str]) -> list[str]:
    """An OLD-regime employee whose date of birth nobody recorded.

    Part III of the First Schedule widens the nil band at 60 and again at 80,
    and `domain/payroll/age.senior_status` returns not-senior for an unknown
    date — which is the right DEFAULT and might be the wrong ANSWER. A zero for
    "under sixty" and a zero for "we do not know" are the same number meaning
    opposite things, which is the mistake this list exists to stop.

    ONLY on the old regime, and that is not a shortcut. §115BAC(1A) has one
    ladder for every individual regardless of age, and payroll withholds on the
    new regime by default — so reporting a missing date of birth for every
    employee would put a line on every run that changes nothing, and a gap list
    nobody can act on is a gap list nobody reads.
    """
    if declaration is None or declaration.uses_new_regime:
        return []
    if not age_domain.senior_status_unknown(emp.get("date_of_birth"), fy):
        return []
    who = emp.get("name") or emp.get("id") or "employee"
    return [f"{who}: on the old regime with no date of birth on file, so the "
            f"general slab was used. Part III of the First Schedule widens the "
            f"nil band at 60 and at 80; if they are 60 or over this "
            f"over-deducts."]


def _employer_nps_gaps(slips: list[dict], by_id: dict, month: str, fy: str, declarations: dict) -> list[str]:
    """What a run and its release say of the employer's NPS contribution (POST-B-155): the year's limit on the employer's contributions, and a figure an
    employee declared that payroll does not hold. `by_id` are the employees with the contribution on their rows."""
    out: list[str] = []
    for slip in slips:
        emp = by_id.get(str(slip.get("employee_id"))) or {}
        who, months = emp.get("name") or "An employee", max(1, slip_inputs._months_employed_in_fy(emp.get("joining_date"), fy))
        year = employer_nps.of_the_year(emp, int(slip.get("nps_employer_paise") or 0), month=month, months_left=run_builder._months_to_march(month))
        out.extend(employer_nps.over_the_years_limit(who=who, fy=fy, employer_pf_paise=int(slip.get("pf_employer_paise") or 0), nps_of_the_year_paise=year,
                                                     months_in_year=months))
        declared = declarations.get(slip.get("employee_id"))
        out.extend(employer_nps.declared_and_not_recorded(
            who=who, fy=fy, declared_paise=declared.total_for(decl_domain.SECTION_80CCD2, verified_only=False) if declared else 0, nps_of_the_year_paise=year))
    return out


def _own_head_gaps(slips: list[dict], by_id: dict, month: str, held: dict) -> list[str]:
    """What a release says of the client's own pay heads: a deduction with no room for it, and a head changed after the payslip was worked out. `by_id` carries the pay in force."""
    out: list[str] = []
    for slip in slips:
        who = str(slip.get("employee_id"))
        emp = by_id.get(who) or {}
        name = emp.get("name") or "An employee"
        now = pay_heads.held_by(pay_heads.put_on(emp, held.get(who, ())), pay_formula.Days.of(slip))
        out.extend(pay_heads.changed_since(slip, now, who=name, month=month))
        out.extend(pay_heads.said_of(slip, who=name, month=month))
    return out


def _withholding_rate_gap(fy: str) -> list[str]:
    """§192 withholding on a year whose income-tax rates nobody has confirmed.

    `statutory_rates.verified` was never read by payroll. A run for FY 2026-27
    — whose registry entry is last year's figures carried forward — withheld
    tax, posted the journal and released with no sign of it, although §192(1)
    makes the EMPLOYER liable for a shortfall, with §201(1A) interest on top
    (PAYROLL-09). It is a GAP, not a refusal, in the same list as the state and
    attendance gaps, so finalising needs the typed reason that list already
    demands — and the next April repeats it without anyone remembering.

    The sentence is the registry's own (`statutory_rates.fy_rate_gap`) under a
    prefix saying what rests on it, so the screen and the ITR computation say
    the same thing about the same figures. A year that is verified adds nothing.
    """
    gap = income_tax_rate_gap(fy)
    if not gap:
        return []
    return [f"Income tax withheld under {provision('salary_tax', fy_label=fy)} for FY {fy} is computed at rates "
            f"nobody has confirmed. {gap}"]


def _contribution_rate_gap(fy: str) -> list[str]:
    """The registry's own sentence (`statutory.contribution_rate_gap`) when the run's year holds no PF or ESI rates, in the same
    list as the other gaps, so finalising needs the typed reason that list demands. A held year adds nothing."""
    from domain.payroll.statutory import contribution_rate_gap
    gap = contribution_rate_gap(fy)
    return [gap] if gap else []


def _wage_ceiling_gap(slips: list[dict], by_id: dict[str, dict], month: str) -> list[str]:
    """What the change of the wage ceiling on 17-09-2026 leaves to a person, for a run of September 2026 or later (POST-A-906).

    The month itself is worked in two parts by EPFO's own FAQs. The people its examples do not reach, or whose case turns on a fact not
    recorded here, are named by `domain/payroll/ceiling_change` off the SLIPS, so the draft and the release ask one question. An earlier
    month adds nothing.
    """
    try:
        m = int(month[5:7])
    except (ValueError, TypeError, IndexError) as unreadable:
        # The run's month cannot be read, so a ceiling change that falls inside it cannot be named in the run's gaps: said (POST-A-505).
        from core.observability import capture_soft_failure
        capture_soft_failure(unreadable, operation="payroll.wage_ceiling_gap_month_unreadable", month=str(month)[:20])
        return []
    from domain.payroll import ceiling_change
    return ceiling_change.gaps(slips, by_id, payroll_scope._fy_for_month(month), m)


def _claim_gaps(slips: list[dict], by_id: dict, month: str, rows: list[dict]) -> list[str]:
    """What a release says where the claims approved for the month are not what its payslips pay."""
    due: dict[str, list[dict]] = {}
    for r in rows:
        due.setdefault(str(r["employee_id"]), []).append(r)
    out: list[str] = []
    for slip in slips:
        who = str(slip.get("employee_id"))
        out.extend(claims_domain.left_out_of(slip, due.pop(who, ()), who=(by_id.get(who) or {}).get("name") or "An employee", month=month))
    for who, mine in due.items():
        out.extend(claims_domain.left_out_of({}, mine, who=(by_id.get(who) or {}).get("name") or "An employee with no payslip in this run", month=month))
    return out
