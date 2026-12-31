"""
Payroll router — Employee master, salary structures, payroll runs, statutory, reports.

IT Act §192: TDS on salary (monthly deduction, annual projected basis).
Employees' Provident Funds Scheme, 2026 para 18 (which replaced EPF Act §6 and the 1952 Scheme on 29-06-2026): employer PF = 12% of the PF wage, capped
at the NOTIFIED wage ceiling (Rs 25,000 from 17-09-2026, Rs 15,000 before; domain/payroll/statutory) → Rs 3,000 at most from October 2026.
ESI Act: Employee ESI = 0.75% of gross; Employer ESI = 3.25% of gross (applicable when gross ≤ ₹21,000/month).
PT: State-specific professional tax slab, keyed on the employee's pt_state; an
    unset/unrecognised state withholds nothing (no silent single-state default).
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from typing import Annotated, Any, Callable, Literal, Mapping, NamedTuple, Optional
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal as _Decimal, ROUND_HALF_UP as _ROUND_HALF_UP

from pydantic import BaseModel, EmailStr, Field, ValidationError, field_validator, model_validator

import re
import logging

from domain.day_text import day_text
from models.calendar_month import MonthLabel, OptionalMonthLabel
from models.common import api_response
from models.clearable import patch_dict, removed_identifier_problem
from models.payroll import (EMPLOYEE_IDENTIFIER_WHY, EMPLOYEE_IDENTIFIERS, EMPLOYEE_KEPT_FACTS, EmployeeIn, EmployeeUpdateIn, SalaryStructureIn, PayrollRunIn,
                           RunStatusIn, PayrollDisburseIn, DeclarationIn, DeclarationVerifyIn,
                           StatutoryIdentityIn, PTRegistrationIn,
                           AttendanceIn, LeaveBalanceIn, PayrollSettingsIn, PTSlabSetIn,
                           OneTimeEarningsIn, PayrollEnablementIn, OpeningPositionIn, OpeningPositionsIn, OpeningPositionsImportIn,
                           OtherEmployerSalaryIn,
                           ReleaseIn, ApplyStructureIn, EmployeeImportIn)
from core.authz import assert_client_access, filter_by_client
from core.db_paging import fetch_all
from core.ist_clock import ist_today, month_end_date, ist_fy_label
from core.observability import capture_soft_failure
from core.permissions import can_user, rbac
from domain import compliance_engine as ce
from services.audit_service import audited
from services import payroll_report_service
from services.timeline_service import timeline_service
from services import employee_portal_service
from services import it_declaration_service
from services import practice_staff_link_service
from services import cost_centre_service
from services.document_centres import centre_or_refuse
from services.internal_client_service import assert_practice_payroll_is_the_partners, get_internal_client_id, is_partner
from services import employer_nps_service, expense_claim_service, lwf_service, pay_head_formula_service, pay_head_service, payslip_email_service, personal_data_access, pf_rate_service, pf_terms_service, voluntary_pf_service
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from domain.payroll import employer_nps, pay_formula, pay_heads
from domain.payroll import voluntary_pf as voluntary_pf_domain


def _the_firms_clients_only(current_user: dict, rows: list[dict]) -> list[dict]:
    """A payroll list that names no client is a list across the firm's CLIENTS: narrowed to the caller's own, and WITHOUT the
    practice's own staff.

    Guardrail G2 says the practice is not one of the firm's clients to list or count. That cost nothing here while the practice
    could have no payroll (G4 was a cap until 21-11-2026). Now that the firm runs its own staff's payroll on the practice client
    (POST-A-532), every list below that answers across clients (the roster with no client named, the runs, the attendance and
    declaration boards, the hub, the exceptions) would have put a Partner's own colleagues among their clients' employees, under
    a client name the screens cannot show because every client picker leaves the practice out. So the firm-wide answer leaves it
    out too, for everybody, and the practice's payroll is reached by NAMING the practice (from My practice), where the door asks
    whose it is. `filter_by_client` is the assignment narrowing, unchanged; this is that, and then G2."""
    rows = filter_by_client(current_user, rows)
    practice = get_internal_client_id(current_user.get("firm_id"))
    if not practice:
        return rows
    return [r for r in rows if str(r.get("client_id") or "") != str(practice)]


def _the_practice_when_named(current_user: dict, client_id: Optional[str]) -> Optional[str]:
    """The practice's client id when a firm-wide payroll list was opened FOR the practice, by a Partner; None otherwise.

    The firm-wide lists leave the practice out (`_the_firms_clients_only`, G2), and three of them are the only place a
    thing about the firm's own staff can be read at all: the attendance sheet, the leave ledger, and the line on a
    client's Payroll page that says whether payroll is switched on. Each takes the client its screen was opened for and
    adds that one client's rows when it is the practice. Any OTHER id is ignored here and never refused: on these
    lists it only preselects a picker, the list itself is already narrowed to the caller's clients, and a stale id in
    a bookmarked address must not turn the whole sheet into a 404. The practice named by somebody who is not a Partner
    IS refused, as not found (G1), by the same two checks every payroll door for one client makes."""
    if not client_id:
        return None
    practice = get_internal_client_id(current_user.get("firm_id"))
    if not practice or str(practice) != str(client_id):
        return None
    assert_client_access(current_user, client_id)
    assert_practice_payroll_is_the_partners(client_id, current_user)
    return str(practice)
import calendar

from domain.payroll import wage_base
from domain.payroll.ecr import build_ecr, ecr_file_name
from domain.payroll import ecr_sequence
from domain.tds import vocabulary as tds_vocabulary
from domain.tds.provisions import provision
from domain.dpdp import retention as dpdp_retention
from services import epfo_ecr_filing_service as ecr_filings
from services import statutory_remittance_service as remittances
from services import greater_chennai_tax_service, yearly_professional_tax_service
# The deposit dates in force, a recorded extension included (POST-A-624).
from domain.compliance import dates_in_force
from domain.payroll.esic import build_esic_return
from domain.payroll import esic_mapped_ips
from domain.payroll import annexure2 as annexure2_domain
from domain.payroll.annexure2 import build_annexure_ii
from domain.payroll import lwf as lwf_domain
from domain.payroll.professional_tax import (
    classify_for_employee as classify_pt_for_employee,
)
from domain.payroll import identity as identity_domain
from domain.payroll import handoff as handoff_domain
from domain.payroll import remittance_match
from domain.payroll import age as age_domain
from domain.payroll import attendance as attendance_domain
from domain.payroll import firm_rates
from domain.payroll import greater_chennai
from domain.payroll import yearly_professional_tax as yearly_pt
from domain.payroll import salary_structure as structure_domain
from domain.payroll import professional_tax as pt_domain
from domain.payroll.form24q import (
    build_24q_from_payroll, months_in_quarter, QUARTER_MONTHS, months_before as form24q_months_before)
from domain.tds.tds_computer import TDSDeducteeRecord
from domain.payroll.statutory import esi_contribution_period
from domain.payroll import contribution_rate
from domain.payroll.contribution_rate import ClientPf, Reduced
from domain.payroll.statutory import rates_for as payroll_rates_for
from domain.payroll.statutory import admin_charge_for_establishment as payroll_admin_charge
from domain.payroll import declarations as decl_domain
from domain.payroll import gratuity as gratuity_domain
from domain.payroll import bonus as bonus_domain
from domain.payroll import leave_encashment as leave_domain
from domain.payroll import settlement as settlement_domain
from domain.payroll import arrears as arrears_domain
from domain.payroll import in_lieu, in_lieu_relief
from domain.payroll import claims as claims_domain
from domain.payroll import one_time_earnings as one_time_domain
from domain.payroll import overtime
from domain.payroll import perquisites as perq_domain
from domain.payroll import pf_wage_election as pf_election
from domain.payroll import pf_terms
from dataclasses import dataclass, replace as _replace
from core import db_provider


# Every "read failed, carry on with the safe default" branch below logs through
# this. It was referenced in five of them and never defined, so the first real
# read failure would have raised NameError from inside the except — turning a
# graceful degradation into a 500, and only ever on the day something was
# already going wrong. The `caflow.` prefix matches the rest of the app's
# logging (CLAUDE.md notes the prefix is legacy naming and stays).
_logger = logging.getLogger("caflow.payroll")


def _month_label(fy: Optional[str], month: Optional[int]) -> str:
    """"YYYY-MM" for a calendar month of a financial year, or "" where the period is not known, which no rule that begins on a day reads as begun."""
    end = wage_base.month_end(fy, month)
    return end.isoformat()[:7] if end else ""


def _fy_for_month(month: str) -> Optional[str]:
    """Indian FY label for a "YYYY-MM" payroll month — April to March."""
    try:
        y, m = int(month[:4]), int(month[5:7])
    except (ValueError, IndexError):
        # Not a YYYY-MM month: None, no financial year, never a guessed one.
        return None
    start = y if m >= 4 else y - 1
    return f"{start}-{str(start + 1)[2:]}"
from domain.payroll import opening_position as opening_domain
from domain.payroll import other_employer as other_employer_domain
from domain.income_tax.statutory_rates import (
    rates_for, slab_tax_paise, apply_rebate_87a,
    apply_surcharge_with_marginal_relief, cess_paise, current_fy,
    fy_rate_gap as income_tax_rate_gap,
)
from models.fy import FYLabel, OptionalFYLabel
from models.iso_date import IsoDate, OptionalIsoDate, a_real_date
from services.compliance_obligation_service import fy_months
from core.query_day import query_day
from domain.money_sentence import rupee_text, rupee_whole_text

router = APIRouter(prefix="/api/payroll", tags=["payroll"])

# A route that releases, pays, reverses or settles asks `payroll:finalize` (a Partner's act) AND `payroll:read` (POST-A-219).
# A Partner whom the Team screen has blocked from READING payroll but not from finalising it used to pass the finalize guard and then
# fail later on a message about something else; refusing at the door says what is wrong. Declared as a route-level dependency so it is
# resolved BEFORE the endpoint's own `rbac("payroll", "finalize")`, and `tests/test_a_finalise_act_also_asks_for_payroll_read.py` holds the rule.
_NEEDS_PAYROLL_READ = [Depends(rbac("payroll", "read"))]

# Mock mode is determined per-request by _db() returning None when SUPABASE_URL
# is unset (dev/test). No module-level flag — the live backend always uses the
# real Supabase client. _MOCK_FINALIZED_RUNS only holds state under that fallback.
_MOCK_FINALIZED_RUNS: set[str] = set()  # tracks finalized run IDs in mock mode


# Every write below is already gated by rbac() and assert_client_access(),
# so this is the privileged path get_service_supabase()'s own docstring
# names. get_supabase() would be silently downgraded to the RLS-enforced
# `authenticated` client under USE_USER_JWT — which lacks INSERT/UPDATE on
# client_payroll_settings and would 503 the "is payroll switched on" check
# on every write, and lacks any write grant on journal_entries/journal_lines
# once a run is finalized. Same fix as routers/fixed_assets.py (PR #626).
_db = db_provider.service_db_or_none



# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router did not import core.authz at all, and
# it is the most sensitive surface the sweep has reached: individual salaries,
# PAN, PF/ESI numbers, employee bank details, and endpoints that finalize,
# DISBURSE and reverse a payroll run.
#
#   * `payroll_employees`, `payroll_runs`, `salary_structures` — client_id
#     NOT NULL. Guarded directly.
#   * `payroll_slips` — a `run_id` and an `employee_id` and NOTHING else: no
#     client_id, and no firm_id either. One person's payslip is stored in a
#     table with no tenant column at all, so it is scoped through its run.
#     (Tenant scoping for the PDF already lived in payslip_pdf_service; what
#     was missing is the client check on top of it.)

def _run_client_id(db, current_user: dict, run_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for a payroll run, firm-scoped."""
    rows = (db.table("payroll_runs").select("client_id")
            .eq("id", run_id).eq("firm_id", current_user["firm_id"])
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_run_scope(db, current_user: dict, run_id: str) -> Optional[str]:
    """404 unless the caller may act on this payroll run's client.

    404 rather than 403, and the same 404 as "no such run" — otherwise the
    status code becomes an oracle for which run ids are real.
    """
    if not db:
        return None                      # mock mode: no assignments table
    found, client_id = _run_client_id(db, current_user, run_id)
    if not found:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    assert_client_access(current_user, client_id, detail="Payroll run not found")
    return client_id


def _assert_employee_scope(db, current_user: dict, employee_id: str) -> Optional[str]:
    if not db:
        return None
    rows = (db.table("payroll_employees").select("client_id")
            .eq("id", employee_id).eq("firm_id", current_user["firm_id"])
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Employee not found")
    assert_client_access(current_user, rows[0].get("client_id"), detail="Employee not found")
    return rows[0].get("client_id")


def _assert_slip_scope(db, current_user: dict, slip_id: str) -> Optional[str]:
    """A payslip has no tenant column of its own — resolve its run first.

    Two hops, and the FIRST one cannot be firm-scoped because payroll_slips has
    no firm_id: the run lookup is what establishes both the firm and the client,
    which is why it must not be skipped when the slip row is found.
    """
    if not db:
        return None
    rows = (db.table("payroll_slips").select("run_id")
            .eq("id", slip_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Salary slip not found")
    return _assert_run_scope(db, current_user, rows[0]["run_id"])


# ─── Professional tax ──────────────────────────────────────────────────────────
# Levied under each STATE's own Act, so the rate follows the employee's pt_state and there is no national default. The built-in rates, each
# with the day it began and the text it was read from, are data in domain/payroll/professional_tax.BUILT_IN_SCHEDULES.

#: The states whose rates are built in. For these the code wins over anything a
#: firm records — see firm_rates.slabs_recorded_against_a_modelled_state for why
#: the disagreement is reported rather than resolved either way in silence.
_PT_MODELLED_STATES = pt_domain.MODELLED_STATES


def _compute_pt(gross_paise: int, state: Optional[str] = None,
                month: Optional[int] = None, gender: Optional[str] = None,
                firm_slabs: Optional[list[dict]] = None,
                on: Optional[date] = None) -> int:
    """Professional Tax for the run month in paise. IT Act §16(iii) — PT actually
    paid is deductible from salary income; the PT liability itself is fixed by
    the employee's state. A state whose rates are built in is worked at the rates
    in force on `on`, the wage month's last day (`month` decides February's
    instalment, `gender` Maharashtra's exemption for women). Every other levying
    state is the firm's recorded slabs or a reported gap. An unset
    or unrecognised state returns 0 rather than falling back to any one state's
    rate — the CA must set pt_state explicitly for PT to be withheld."""
    code = (state or "").strip().upper()
    if code in _PT_MODELLED_STATES:
        return pt_domain.monthly_tax(code, gross_paise, month=month, on=on, gender=gender)

    # Not modelled here. The firm's own reading of the state notification, if it
    # has recorded one and it covers every wage (migration 327). Anything less
    # stays 0 AND stays a reported gap — firm_rates returns usable=False, and
    # _statutory_gaps names the state — so this is never a silent fall-back.
    if firm_slabs and on is not None:
        result = firm_rates.professional_tax(
            firm_slabs, gross_paise=gross_paise, month=month, on=on, state=code)
        if result.usable:
            return result.employee_paise
    return 0


#: The financial year's calendar months in order — April (4) to March (3).
_FY_MONTH_ORDER = (4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3)


def _month_end_in_the_fy_of(on: Optional[date], month: int) -> Optional[date]:
    """The last day of `month` (1-12) in the financial year `on` falls in; no date stays no date (current law)."""
    if on is None:
        return None
    opening = on.year if on.month >= 4 else on.year - 1
    return date.fromisoformat(month_end_date(f"{opening if month >= 4 else opening + 1}-{month:02d}"))


def _annual_pt_paise(*, monthly_gross_paise: int, run_month_gross_paise: int,
                     state: Optional[str], gender: Optional[str],
                     firm_slabs: Optional[list[dict]], on: Optional[date],
                     run_month: Optional[int], months_employed_in_fy: int) -> int:
    """The YEAR's professional tax, for the §16(iii) deduction in the §192
    projection. Summed MONTH BY MONTH, because a state may not levy the same
    amount every month (Maharashtra and Karnataka charge more in February, and
    West Bengal's rates changed in the middle of FY 2026-27).

    What this replaced was `pt * months_in_year` — this month's professional tax
    times the months employed — and for a full-year employee that is bit-for-bit
    `pt * 12`, which is why the earlier change from `* 12` to `* months_in_year`
    looked like a fix and was not. It is only right where the levy is a flat
    monthly slab (Karnataka before 01-04-2025, or a firm's recorded slab). It is
    wrong otherwise, in both directions:

      * A HALF-YEARLY levy (Tamil Nadu's; Greater Chennai's is `_pt_of_the_year`'s own case) is
        deducted in two months and nil in ten, so `pt * 12` in a deduction
        month claimed six times the year's §16(iii) and in the other months
        nothing at all.
      * MAHARASHTRA charges ₹300 in February and ₹200 in the other eleven
        months, so that the year totals the ₹2,500 cap.
        `pt * 12` gives ₹3,600 in February and ₹2,400 in every other month.
        Neither is ₹2,500.

    WHICH months: `months_employed_in_fy` counts inclusively from the joining
    month to March, so the months employed are the LAST n of the April-to-March
    order — so an October joiner's year is October to March, February
    included, and not the months before they joined.

    WHICH gross: the run month is taken at its actual gross (one-time earnings
    included, as the state Acts levy on "salary or wage" without the EPF and
    ESI exclusions), and every other month at the RECURRING gross. Projecting
    a bonus month's slab across the year would overstate the deduction, and a
    §16(iii) overstatement under-withholds — which §192(1) makes the employer
    answerable for.

    WHICH rates: each month at ITS OWN end, `on` being the run month's. Until
    25-12-2026 the run's date served all twelve months, which was wrong for any
    state whose rates move inside a year: West Bengal's did on 01-10-2026.
    """
    if months_employed_in_fy <= 0:
        return 0
    n = min(12, months_employed_in_fy)
    total = 0
    for m in _FY_MONTH_ORDER[12 - n:]:
        gross = run_month_gross_paise if m == run_month else monthly_gross_paise
        total += _compute_pt(gross, state, month=m, gender=gender,
                             firm_slabs=firm_slabs, on=_month_end_in_the_fy_of(on, m))
    return total


@dataclass(frozen=True)
class _YearlyPt:
    """What decides a professional tax charged by the year (`domain/payroll/yearly_professional_tax`), for one employee in the month being paid."""
    facts: yearly_pt.YearFacts
    before: yearly_pt.PaidSoFar
    months_left: int


def _yearly_pt_of(emp: dict, *, before: Optional[yearly_pt.PaidSoFar], salary_of_the_year_paise: int, months_left: int, bonus_paise: int, fy: Optional[str],
                  taxable: Callable[[], tuple[int, int]]) -> Optional[_YearlyPt]:
    """None for an employee whose State does not charge by the year. `salary_of_the_year_paise` is section 192's estimate, from which the bonus paid and being
    paid is left out here; `taxable` is asked for Punjab alone, which goes by the year's taxable income."""
    if not emp.get("pt_applicable") or greater_chennai.is_inside(emp) or not yearly_pt.is_yearly(emp.get("pt_state")):
        return None
    before = before or yearly_pt.PaidSoFar()
    schedule = yearly_pt.schedule_on(emp.get("pt_state"), None)
    income, free = taxable() if schedule is not None and schedule.by == yearly_pt.BY_TAXABLE_INCOME else (None, None)
    return _YearlyPt(yearly_pt.YearFacts(
        salary_paise=max(0, salary_of_the_year_paise - before.not_salary_paise - bonus_paise), taxable_income_paise=income, not_chargeable_paise=free,
        senior=age_domain.senior_status(emp.get("date_of_birth"), fy)[0]), before, months_left)


def _pt_of_the_month(emp: dict, gross_paise: int, *, month: Optional[int], firm_slabs: Optional[list[dict]], on: Optional[date],
                     chennai: Optional["greater_chennai.Position"], bonus_paise: int = 0, by_the_year: Optional[_YearlyPt] = None) -> int:
    """One employee's professional tax for the month: Greater Chennai's half-yearly tax for somebody who works inside its limits, a State's that charges by the
    year (`by_the_year`), else the state's own table (`_compute_pt`). Nil for an employee it does not apply to."""
    if not emp.get("pt_applicable"):
        return 0
    if greater_chennai.is_inside(emp):
        return chennai.deducted_in(on, gross_paise) if chennai is not None and on is not None else 0
    if by_the_year is not None:
        return 0 if on is None else yearly_pt.deducted_in(
            emp["pt_state"], on=on, month_salary_paise=gross_paise - bonus_paise, facts=by_the_year.facts, before=by_the_year.before)
    if str(emp.get("pt_state") or "").strip().upper() in pt_domain.BONUS_IS_NOT_SALARY:
        gross_paise -= bonus_paise
    return _compute_pt(gross_paise, emp.get("pt_state"), month=month, gender=emp.get("gender"), firm_slabs=firm_slabs, on=on)


def _pt_of_the_year(emp: dict, monthly_gross_paise: int, run_month_gross_paise: int, *, month: Optional[int], firm_slabs: Optional[list[dict]],
                    on: Optional[date], chennai: Optional["greater_chennai.Position"], months_employed: int, bonus_paise: int = 0,
                    this_month_paise: int = 0, by_the_year: Optional[_YearlyPt] = None) -> int:
    """The year's professional tax on this employer's pay, for the section 16(iii) deduction (`_annual_pt_paise`; Greater Chennai's two halves; what a State
    that charges by the year has taken, takes this month and has still to take)."""
    if not emp.get("pt_applicable"):
        return 0
    if greater_chennai.is_inside(emp):
        return chennai.of_the_year(on, months_employed) if chennai is not None and on is not None else 0
    if by_the_year is not None:
        return 0 if on is None else yearly_pt.of_the_year(
            emp["pt_state"], on=on, this_month_paise=this_month_paise, month_salary_paise=monthly_gross_paise, facts=by_the_year.facts, before=by_the_year.before,
            months_left=by_the_year.months_left)
    if str(emp.get("pt_state") or "").strip().upper() in pt_domain.BONUS_IS_NOT_SALARY:
        run_month_gross_paise -= bonus_paise
    return _annual_pt_paise(
        monthly_gross_paise=monthly_gross_paise, run_month_gross_paise=run_month_gross_paise, state=emp.get("pt_state"), gender=emp.get("gender"),
        firm_slabs=firm_slabs, on=on, run_month=month, months_employed_in_fy=months_employed)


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


def _states_pt_is_deducted_in(emps: list[dict], covered: set[str]) -> set[str]:
    """The states this run can deduct professional tax in for these employees: the built-in ones and those the firm recorded slabs for. In any other
    nothing is deducted, so nothing is said there about the certificate a deposit needs. Greater Chennai's tax is paid under the Corporation's own account
    number and not a State's certificate, which the hand-off asks for."""
    return {code for e in emps if e.get("pt_applicable") and not greater_chennai.is_inside(e)
            and (code := (e.get("pt_state") or "").strip().upper()) in (_PT_MODELLED_STATES | covered)}


def _built_in_pt_gaps(slips: list[dict], emps: dict[str, dict], on: date) -> list[str]:
    """What the run cannot establish about professional tax in a state whose rates are built in: once for each state, that this month is
    before the rates held or was worked from an old copy of them; and for each West Bengal employee, that the perquisites on their slip
    could move them up a band (section 2(j) of its 1979 Act)."""
    taxed = [(s, e, (e.get("pt_state") or "").strip().upper()) for s in slips
             if (e := emps.get(str(s.get("employee_id")))) and e.get("pt_applicable")]
    gaps = [note for state in sorted({st for _, _, st in taxed} & _PT_MODELLED_STATES) if (note := pt_domain.held_rates_gap(state, on))]
    for slip, emp, state in taxed:
        note = "" if state != "WB" else pt_domain.west_bengal_perquisite_gap(
            cash_paise=int(slip.get("gross_paise") or 0), on=on,
            perquisites_of_the_year_paise=int(slip.get("perquisites_in_tds_estimate_paise") or 0))
        if note:
            gaps.append(f"{emp.get('name') or emp.get('id') or 'employee'}: {note}")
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
                           _opening_positions(db, firm_id, client_id, _fy_for_month(month) or "")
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


def _months_employed_in_fy(joining_date, fy: Optional[str]) -> int:
    """How many months of THIS financial year this employee is paid for.

    §192(1) requires TDS on "the estimated income of the assessee under the head
    Salaries" FOR THAT FINANCIAL YEAR. For someone who joined on 1 October that
    estimate is six months of salary, not twelve — and projecting twelve
    over-deducts severely, because the excess cannot be recovered through §192(3)
    (the projection itself is what is wrong) and is refundable only on
    assessment, a year later.

    Measured at ₹1,00,000 a month: an October joiner earning ₹6,00,000 in the
    year owes nothing after the §16(ia) deduction and the §87A rebate, and a
    twelve-month projection withholds ₹1,46,250 from them.

    An unknown joining date returns 12. That is the pre-existing behaviour and
    the safe direction — §192(1) makes the EMPLOYER liable for an under-
    deduction — but it is also why the joining date is worth capturing: with it,
    the employee keeps their money.
    """
    if not joining_date or not fy:
        return 12
    try:
        joined = date.fromisoformat(str(joining_date)[:10])
        fy_start_year = int(str(fy)[:4])
    except (ValueError, TypeError) as unreadable:
        # A joining date or year that cannot be read keeps the twelve-month projection (the direction §192(1) leaves the employer safe in), and
        # says so: the employee keeps their money only when the date is readable (POST-A-505).
        from core.observability import capture_soft_failure
        capture_soft_failure(unreadable, operation="payroll.months_employed_unreadable", joining_date=str(joining_date)[:40], fy=str(fy)[:12])
        return 12
    fy_start = date(fy_start_year, 4, 1)
    if joined <= fy_start:
        return 12            # employed for the whole year
    if joined >= date(fy_start_year + 1, 4, 1):
        return 0             # joins after this year ends
    # Inclusive count of the months from the joining month to March.
    return 12 - ((joined.year - fy_start_year) * 12 + joined.month - 4)


#: What a revision can change. `payroll_salary_revisions` (migration 300)
#: records PAY and nothing else, so everything outside this set — PF
#: applicability, the PT state, EPS eligibility, the joining date — still comes
#: from the master row.
_REVISABLE_COMPONENTS = (
    "basic_paise", "hra_percent", "da_percent", "lta_paise",
    "medical_paise", "special_allowance_paise", "other_allowances_paise",
)


def _pay_in_force(emp: dict, revisions: dict) -> dict:
    """The employee row with this month's revision merged over it.

    ONE merge with two readers, because the two have already disagreed. The
    payroll run has merged revisions since migration 300; `statutory_position`
    read `payroll_employees` directly and never did, so a revision recorded
    through the employee drawer moved the payslip, the PF wage base, the ECR
    and the ledger, and left the Statutory Deductions screen projecting the
    old pay. That is the same defect PAY-20 closed — two PF figures for one
    employee, and no way for a CA to tell which one the challan will carry —
    reopened through a different input.

    MERGED OVER, never substituted for: a revision that omits a component
    leaves the master's in place, which is why this is a key-wise update and
    not a replacement.
    """
    rev = revisions.get(emp.get("id"))
    if not rev:
        return emp
    return {**emp, **{k: rev[k] for k in _REVISABLE_COMPONENTS if k in rev}}


def _with_the_months_own_items(db, firm_id: str, client_id: str, month: str, emps: list[dict]) -> list[dict]:
    """Each employee's row with what this client records about their pay for this month beside it: its own pay heads, the employer's NPS contribution, and the terms of a joint option
    for provident fund (POST-B-161)."""
    emps = pf_terms_service.put_pf_terms_on_all(db, firm_id, client_id, emps)
    return employer_nps_service.put_nps_on_all(db, firm_id, client_id, month, pay_head_service.put_on_all(db, firm_id, client_id, month, emps))


def _salary_in_force(db, firm_id: str, client_id: str, month: str, *, strict: bool = False) -> dict:
    """{employee_id: the component set to pay them this month}.

    An employee's pay lives on payroll_employees as one current value.
    payroll_salary_revisions (migration 300) records what it was and from when,
    so a month uses the LATEST revision effective on or before that month's
    first day — which is what makes a revision enterable in advance, and a
    backdated one recoverable as arrears.

    An employee with no revision is absent from the result and the caller falls
    back to the master. That is deliberate rather than a backfill: inventing an
    effective date for the pay someone happens to be on today would put a fact
    in the record that nobody established.

    Empty on failure, which pays everyone their current master rate — the
    behaviour before revisions existed, and never a stopped payroll. `strict`
    raises instead: a leaver's settlement worked on a pay that was only ASSUMED
    to be in force is paid once and corrected by reversal (POST-A-805).
    """
    try:
        first_of_month = f"{month}-01"
        # Columns named rather than "*", so every one of them is checked against
        # the real schema by tests/test_backend_columns_exist_pg.py — the insert
        # that writes them takes a list variable, which that scanner cannot read.
        rows = (db.table("payroll_salary_revisions")
                .select("employee_id, effective_from, basic_paise, hra_percent, "
                        "da_percent, lta_paise, medical_paise, "
                        "special_allowance_paise, other_allowances_paise, "
                        "reason, source_structure_id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .execute().data) or []
        latest: dict = {}
        for r in rows:
            # Compared here rather than in the query: the row count is bounded
            # by headcount times revisions, which is small, and an inequality
            # filter is not part of the query surface the in-memory source
            # implements. ISO dates compare correctly as strings.
            if str(r.get("effective_from") or "") > first_of_month:
                continue
            emp = r.get("employee_id")
            best = latest.get(emp)
            if best is None or str(r.get("effective_from")) > str(best.get("effective_from")):
                latest[emp] = r
        return latest
    except Exception:
        if strict:
            raise
        _logger.exception("could not read salary revisions for %s %s", client_id, month)
        return {}


def _loan_instalments_for_run(db, firm_id: str, client_id: str) -> dict:
    """{employee_id: instalment to recover this month}, capped at what is owed.

    An instalment larger than the balance would over-recover, which is the
    employer taking money they are not owed. Closed loans are excluded by the
    query, not filtered afterwards, so a settled loan cannot come back.

    Empty on failure — recovering nothing is recoverable next month; recovering
    twice is not.
    """
    try:
        rows = (db.table("payroll_loans").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("closed_on", "null").execute().data) or []
        out: dict = {}
        for r in rows:
            owed = int(r.get("outstanding_paise") or 0)
            due = min(int(r.get("monthly_instalment_paise") or 0), max(0, owed))
            if due > 0:
                emp = r.get("employee_id")
                out[emp] = out.get(emp, 0) + due
        return out
    except Exception:
        _logger.exception("could not read employee loans for %s", client_id)
        return {}


def _record_loan_movement(db, firm_id: str, client_id: str, loan: dict,
                          run_id: str, amount_paise: int, kind: str,
                          closed_the_loan: bool, created_by: str | None) -> bool:
    """One append-only row saying what a run did to one loan (migration 367).

    `amount_paise` is given UNSIGNED and signed here from `kind`, so no caller
    has to remember the convention the CHECK enforces: positive recovers,
    negative gives back.

    Never raises. This is the history, not the balance — the balance has
    already been written by the caller, and refusing to finalise a correct
    payroll because a history row would not insert is the worse failure. A
    missing row degrades a later reversal to the fallback path, which SAYS it
    is falling back.

    Returns whether the row is on record (POST-A-253): the apply path needs to
    know, because a balance written down with no row behind it is the state a
    later reversal cannot see, and a rerun cannot tell from a loan that was
    never touched.
    """
    if amount_paise <= 0:
        return True
    try:
        db.table("payroll_loan_recoveries").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "loan_id": loan["id"],
            "run_id": run_id,
            "employee_id": loan["employee_id"],
            "amount_paise": (amount_paise if kind == "recovered" else -amount_paise),
            "kind": kind,
            "closed_the_loan": closed_the_loan,
            "created_by": created_by,
        }).execute()
        return True
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not record loan movement for run %s loan %s",
                          run_id, loan.get("id"))
        return False


def _net_recovered_per_loan(rows: list) -> dict:
    """{loan_id: what this run has taken from the loan and not given back}, from its signed history rows."""
    net: dict[str, int] = {}
    for row in rows:
        loan_id = row.get("loan_id")
        if loan_id:
            net[loan_id] = net.get(loan_id, 0) + int(row.get("amount_paise") or 0)
    return net


def _undo_loan_recoveries(db, firm_id: str, client_id: str, run_id: str,
                          created_by: str | None = None,
                          writedown_owed: bool = False) -> list[str]:
    """Put back what this run recovered. Returns anything the CA must be told.

    THE DEFECT THIS CLOSES (PAY-08). `_apply_loan_recoveries` writes a loan
    balance down at finalisation and reverse_run never put it back, so the
    ordinary correction cycle — finalise, spot a wrong attendance figure,
    reverse, correct, finalise again — wrote ONE recovery down TWICE. The
    employee's pay is only ever reduced once (the reversed run's journals are
    reversed), so the money that goes wrong is the EMPLOYER'S: the balance ends
    one instalment too low and the employer under-recovers. A loan the first
    run closed is worse — `closed_on` is set, the open-loans query stops
    reading it, and the last instalment is never recovered at all.

    EXACT WHERE THERE IS A RECORD. Migration 367 has the apply path write one
    row per loan it touched, so the undo is that row read back and negated —
    the right loan and the right amount. The row's `closed_the_loan` flag is
    history rather than an instruction: `_restore_one_loan` clears `closed_on`
    whatever it says, because money going back onto a loan means it is owed
    again however it stood before.

    HONEST WHERE THERE IS NOT. A run finalised BEFORE migration 367 has no
    rows, and its history cannot be reconstructed: the apply walk applied
    min(remaining, owed) in row order, so the balances afterwards do not say
    which loan moved. Rather than guess, those runs fall back to the slip's
    per-employee total spread over that employee's loans — newest first,
    reopening a closed one — and the caller is handed a sentence saying the
    balance was restored on a best-effort basis and should be checked. A
    restored balance that is right for a single-loan employee (which is nearly
    all of them) beats a balance left one instalment short with nothing said.

    A WRITE-DOWN THAT IS STILL OWED RESTORES NOTHING BY GUESSING (POST-A-253).
    `writedown_owed` is the run's own record that its release claimed the run and
    the loans were never (fully) written down. With no rows the slip-based
    fallback below would add `min(slip amount, principal - outstanding)` back
    onto a loan the run never reduced, and for a borrower with earlier
    repayments that is an instalment that was never taken. So a run that still
    owes its write-down and has no recovery rows restores nothing and says so;
    with SOME rows the exact path above puts back precisely what was taken.
    """
    notes: list[str] = []
    try:
        rows = (db.table("payroll_loan_recoveries").select("*")
                .eq("firm_id", firm_id).eq("run_id", run_id)
                .execute().data) or []
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not read loan recoveries for run %s", run_id)
        return ["This run's loan recoveries could not be read, so no loan "
                "balance was restored. Check each borrower's outstanding "
                "before re-finalising — it may be one instalment too low."]

    if rows:
        # THE NET, PER LOAN, ACROSS EVERY CYCLE — not "skip any loan this run
        # has reversed once".
        #
        # The first version read the `recovered` rows and the `reversed` rows
        # separately and skipped a loan whose id appeared in the second set. It
        # was right for one correction cycle and wrong for the second, which is
        # the cycle a CA reaches by doing exactly what this function exists to
        # support: finalise, reverse, correct, finalise, spot something else,
        # reverse again. By then there are TWO recovered rows and one reversed
        # row, and an id-keyed skip drops BOTH — the loan is written down twice
        # and given back once. That is PAY-08's own arithmetic, one cycle later.
        #
        # `amount_paise` is already signed by `_record_loan_movement` (positive
        # recovers, negative gives back, enforced by migration 367's CHECK), so
        # the whole question is a sum. A positive net is what this run has taken
        # and not yet returned; zero or negative means it is square and there is
        # nothing to do. This is the invariant migration 367's own test names —
        # the balance reconstructs from the history — rather than a second rule
        # sitting beside it.
        net = _net_recovered_per_loan(rows)
        for loan_id, outstanding in net.items():
            if outstanding > 0:
                _restore_one_loan(db, firm_id, client_id, loan_id,
                                  outstanding, run_id, created_by)
        return notes

    # ── A release whose write-down never happened ───────────────────────────
    if writedown_owed:
        return ["This run was released but its loan balances were never written "
                "down, so there was nothing to put back and no balance was "
                "changed."]

    # ── Fallback: a run finalised before migration 367 ──────────────────────
    try:
        slips = ((db.table("payroll_slips").select("employee_id, loan_recovery_paise")
                  .eq("run_id", run_id).execute().data) or [])
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not read slips to undo loan recoveries for %s", run_id)
        return ["This run's loan recoveries could not be read, so no loan "
                "balance was restored. Check each borrower's outstanding."]

    owed_back: dict = {}
    for sl in slips:
        amount = int(sl.get("loan_recovery_paise") or 0)
        if amount:
            owed_back[sl["employee_id"]] = owed_back.get(sl["employee_id"], 0) + amount
    if not owed_back:
        return notes

    for employee_id, amount in owed_back.items():
        try:
            loans = (db.table("payroll_loans").select("*")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("employee_id", employee_id)
                     .order("created_at", desc=True).execute().data) or []
        except Exception:                                       # noqa: BLE001
            _logger.exception("could not read loans for employee %s", employee_id)
            continue
        left = amount
        for loan in loans:
            if left <= 0:
                break
            # Only up to what has actually been repaid on this loan — putting
            # back more than that would break payroll_loans' own
            # outstanding <= principal CHECK.
            room = int(loan.get("principal_paise") or 0) - int(loan.get("outstanding_paise") or 0)
            give = min(left, max(0, room))
            if give <= 0:
                continue
            _restore_one_loan(db, firm_id, client_id, loan["id"], give, run_id,
                              created_by)
            left -= give
        if len(loans) > 1:
            notes.append(
                f"This run was finalised before the software recorded WHICH loan "
                f"each recovery came off, and this employee has {len(loans)} "
                f"loans. {rupee_whole_text(amount)} was put back, newest loan first — "
                f"check the split before re-finalising.")
    return notes


def _restore_one_loan(db, firm_id: str, client_id: str, loan_id: str,
                      amount_paise: int, run_id: str,
                      created_by: str | None) -> None:
    """Add `amount_paise` back to one loan and record that we did.

    Reads the loan fresh rather than trusting a balance carried from the apply
    row: months may have passed and other runs may have recovered against it
    since. The offsetting history row is written even where the balance update
    fails, because a reversal that is recorded and not applied is findable, and
    one that is applied and not recorded is the state this whole table exists
    to prevent.
    """
    try:
        loan = (db.table("payroll_loans").select("*")
                .eq("id", loan_id).eq("firm_id", firm_id)
                .maybe_single().execute().data)
        if not loan:
            return
        restored = min(int(loan.get("principal_paise") or 0),
                       int(loan.get("outstanding_paise") or 0) + amount_paise)
        # Payload written INLINE with literal keys — a dict built in a variable
        # is invisible to tests/test_backend_columns_exist_pg.py's scanner, and
        # its unreadable-reference RATCHET caught this one at 448 against a
        # budget of 447. Same shape as the `{**header}` spread that tripped it
        # on migration 366: the budget is not raised, the reference is made
        # readable.
        #
        # `closed_on` is cleared UNCONDITIONALLY rather than under the
        # `reopen or restored > 0` branch the variable form carried, and that is
        # a simplification rather than a behaviour change: money is going back
        # ONTO this loan, so it is owed again whatever it was before. The one
        # case the branch distinguished — a loan whose principal is zero, so
        # `restored` is zero too — leaves an open loan with nothing outstanding,
        # which `_loan_recoveries_for_run` reads and computes min(instalment, 0)
        # = 0 against. It recovers nothing, which is right. A loan left CLOSED
        # with something outstanding is the failure that matters, and it is the
        # one this clears: such a loan is invisible to next month's recovery,
        # which is how the final instalment went missing.
        db.table("payroll_loans").update({
            "outstanding_paise": restored,
            "closed_on": None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", loan_id).execute()
        _record_loan_movement(db, firm_id, client_id, loan, run_id,
                              amount_paise, "reversed", False, created_by)
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not restore loan %s for run %s", loan_id, run_id)


def _apply_loan_recoveries(db, firm_id: str, client_id: str, run_id: str,
                           created_by: str | None = None) -> Optional[int]:
    """Reduce each loan's outstanding balance by what this run recovered.

    Done at FINALISATION and nowhere else. A draft run can be deleted and
    recomputed, so reducing a balance when the slips are first computed would
    let one recovery be applied twice — and the second application would look
    exactly like the first. Finalisation is guarded against running twice: the
    run is claimed by one conditional UPDATE (POST-A-239) and only the request
    that changed a row calls this, so it runs once per run.

    A loan whose balance reaches zero is closed, so it stops being read at all
    next month rather than being filtered out every time.

    RETURNS how many loans were written down, or NONE WHEN IT DID NOT COMPLETE
    (POST-A-253). It still never raises: the run's journal has already posted
    by the time this is called, and refusing to finalise a correct payroll
    because a balance could not be written down would be the worse failure. But
    "zero loans touched" and "the write-down failed" used to be the same
    return, so a release whose write-down died left a run that read as complete.
    The caller records the difference on the run (`loan_writedown_owed_at`,
    migration 508) and clears it only for an int.

    SAFE TO RUN AGAIN. A loan that already carries a positive net recovery row
    for THIS run was written down by an earlier attempt, so it is skipped:
    running the owed write-down a second time finishes the loans an interrupted
    first attempt did not reach and touches none it did. A balance written down
    whose history row would not insert is put back, because a balance moved with
    no row behind it is exactly what neither the reversal nor a rerun can see.
    """
    try:
        recovered: dict = {}
        for sl in ((db.table("payroll_slips").select("employee_id, loan_recovery_paise")
                    .eq("run_id", run_id).execute().data) or []):
            amount = int(sl.get("loan_recovery_paise") or 0)
            if amount:
                recovered[sl["employee_id"]] = recovered.get(sl["employee_id"], 0) + amount
        if not recovered:
            return 0

        history = (db.table("payroll_loan_recoveries").select("loan_id, employee_id, amount_paise")
                   .eq("firm_id", firm_id).eq("run_id", run_id).execute().data) or []
        already = _net_recovered_per_loan(history)
        # What an earlier attempt already took from each EMPLOYEE's slip amount, whichever of their loans it hit: a loan
        # that attempt closed is no longer in the open-loans list below, so its share has to come off the pool here or it
        # would be taken again from the next loan.
        for row in history:
            emp = row.get("employee_id")
            if emp in recovered:
                recovered[emp] = max(0, recovered[emp] - int(row.get("amount_paise") or 0))

        loans = (db.table("payroll_loans").select("*")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("closed_on", "null").execute().data) or []
        touched = 0
        complete = True
        for loan in loans:
            if already.get(loan.get("id"), 0) > 0:
                continue                      # written down by an earlier attempt; its share is off the pool above
            left = recovered.get(loan.get("employee_id"), 0)
            if left <= 0:
                continue
            owed = int(loan.get("outstanding_paise") or 0)
            # Oldest-first is not modelled; where an employee has two loans the
            # recovery is applied in the order the rows come back, and the
            # instalments were summed the same way when it was computed.
            applied = min(left, owed)
            recovered[loan["employee_id"]] = left - applied
            new_balance = owed - applied
            db.table("payroll_loans").update({
                "outstanding_paise": new_balance,
                "closed_on": (str(ist_today()) if new_balance == 0 else None),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", loan["id"]).execute()
            # WHICH loan took WHAT — migration 367. Written because the undo
            # cannot be derived: this walk applies min(remaining, owed) in
            # whatever order the rows came back, so with two loans the balances
            # afterwards do not say which one moved, and a loan this closes
            # drops out of the `closed_on IS NULL` query the undo would use to
            # find it. Also the loan's repayment history, which nothing held.
            if not _record_loan_movement(db, firm_id, client_id, loan, run_id, applied,
                                         "recovered", new_balance == 0, created_by):
                # Balance written, history not: put the balance back so a rerun
                # (which skips a loan by its row) cannot miss it and a reversal
                # does not restore an instalment nobody can see was taken.
                try:
                    db.table("payroll_loans").update({
                        "outstanding_paise": owed,
                        "closed_on": loan.get("closed_on"),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }).eq("id", loan["id"]).execute()
                except Exception:                               # noqa: BLE001
                    _logger.exception(
                        "could not put loan %s back after its history row failed for run %s; "
                        "its balance is %s paise lower than the record shows", loan.get("id"), run_id, applied)
                complete = False
                continue
            touched += 1
        return touched if complete else None
    except Exception:
        _logger.exception("could not apply loan recoveries for run %s", run_id)
        return None


def _clear_loan_writedown_owed(db, firm_id: str, run_id: str, stamp: str) -> None:
    """The write-down is done: clear the run's record that it was owed, if the record is still THIS release's.
    Never raises. A clear that fails leaves the debt on the run, and the owed write-down (which skips every loan already
    on record) finishes it and clears it."""
    try:
        (db.table("payroll_runs").update({"loan_writedown_owed_at": None})
           .eq("id", run_id).eq("firm_id", firm_id).eq("loan_writedown_owed_at", stamp).execute())
    except Exception:                                                       # noqa: BLE001
        _logger.exception("could not clear the owed loan write-down on payroll run %s", run_id)


def _perquisites_for_run(db, firm_id: str, client_id: str, fy: str) -> dict:
    """{employee_id: total §17(2) perquisite value for the year, in paise}.

    WHY §192 HAS TO SEE THESE (PAY-07). §17(1)(iv) makes "the value of any
    perquisite" part of salary, §17(2) says what a perquisite is, and §192(1)
    charges the employer to deduct on "the estimated income of the assessee
    under the head 'Salaries'". So a rent-free flat or a company car is salary
    the employer is estimating, and leaving it out under-withholds all year.
    §192(1A) — the employer's option to bear the tax on a NON-monetary
    perquisite itself — is an option somebody has to exercise, not the default,
    and nothing in this product exercises it.

    Until now `payroll_perquisites` was read by exactly one caller, the 24Q
    Annexure II builder, so a CA who valued a perquisite in the client
    workspace saw it confirmed, saw it on Form 16 Part B in May, and never saw
    it in a single month's deduction. The confirmation message read as
    reassurance.

    ONE QUERY FOR THE RUN, like the declarations beside it: the answer is
    bounded by headcount, and the alternative is a Singapore-to-Mumbai round
    trip per employee.

    Empty on failure. That is the pre-existing behaviour — no perquisite in the
    estimate — so a read failure cannot make a run worse than it was; and it is
    visible, because the figure is stated on the slip.
    """
    out: dict = {}
    try:
        for row in ((db.table("payroll_perquisites")
                     .select("employee_id, value_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("fy", fy).execute().data) or []):
            emp = row.get("employee_id")
            out[emp] = out.get(emp, 0) + max(0, int(row.get("value_paise") or 0))
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not read §17(2) perquisites for %s %s", client_id, fy)
        return {}
    return out


def _declarations_for_run(db, firm_id: str, client_id: str,
                          fy: Optional[str]) -> dict:
    """Every employee's §192 declaration for this financial year, by employee id.

    One query for the run rather than one per employee: the answer is bounded by
    headcount, not by transaction volume, and the alternative is N round trips
    to Mumbai from a service in Singapore (CLAUDE.md, "Reporting performance").

    A failure returns {} — no declarations, so everyone is withheld on the
    §115BAC(1A) default with only the standard deduction. That is the safe
    direction: it is what payroll did before declarations existed, and it
    over-deducts rather than under-deducts. An exception here must never stop a
    month's payroll running.
    """
    try:
        heads = (db.table("payroll_it_declarations").select("*")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("fy", fy).execute().data) or []
        if not heads:
            return {}
        items = (db.table("payroll_it_declaration_items").select("*")
                 .in_("declaration_id", [h["id"] for h in heads])
                 .execute().data) or []
        by_decl: dict = {}
        for it in items:
            by_decl.setdefault(it.get("declaration_id"), []).append(it)
        out: dict = {}
        for h in heads:
            # A draft is the employee still typing. It has no effect on payroll
            # until they submit it — withholding on a half-filled form would be
            # worse than withholding on the default.
            if h.get("status") == decl_domain.STATUS_DRAFT:
                continue
            out[h["employee_id"]] = _declaration_from_rows(h, by_decl.get(h["id"], []))
        return out
    except Exception:
        _logger.exception("could not read IT declarations for %s %s", client_id, fy)
        return {}


def _declaration_from_rows(head: dict, item_rows: list) -> "decl_domain.Declaration":
    """Map the two tables onto the domain object. Kept in one place so the
    endpoint and the payroll run cannot disagree about what a stored
    declaration means."""
    d = decl_domain.Declaration(
        employee_id=str(head.get("employee_id") or ""),
        fy=str(head.get("fy") or ""),
        regime=head.get("regime") or decl_domain.REGIME_NEW,
        status=head.get("status") or decl_domain.STATUS_DRAFT,
        rent_paid_declared_paise=int(head.get("rent_paid_declared_paise") or 0),
        rent_paid_verified_paise=int(head.get("rent_paid_verified_paise") or 0),
        landlord_name=head.get("landlord_name") or "",
        landlord_address=head.get("landlord_address") or "",
        landlord_pan=head.get("landlord_pan") or "",
        rent_is_metro=bool(head.get("rent_is_metro")),
        lta_declared_paise=int(head.get("lta_declared_paise") or 0),
        lta_verified_paise=int(head.get("lta_verified_paise") or 0),
        home_loan_interest_declared_paise=int(head.get("home_loan_interest_declared_paise") or 0),
        home_loan_interest_verified_paise=int(head.get("home_loan_interest_verified_paise") or 0),
        lender_name=head.get("lender_name") or "",
        lender_pan=head.get("lender_pan") or "",
        other_income_declared_paise=int(head.get("other_income_declared_paise") or 0),
        house_property_loss_declared_paise=int(head.get("house_property_loss_declared_paise") or 0),
        other_tds_declared_paise=int(head.get("other_tds_declared_paise") or 0),
        other_tcs_declared_paise=int(head.get("other_tcs_declared_paise") or 0),
        proofs_verified=bool(head.get("proofs_verified")),
    )
    for r in item_rows:
        d.items.append(decl_domain.DeclarationItem(
            section=r.get("section") or "",
            label=r.get("label") or "",
            amount_declared_paise=int(r.get("amount_declared_paise") or 0),
            amount_verified_paise=int(r.get("amount_verified_paise") or 0),
            status=r.get("status") or decl_domain.ITEM_DECLARED,
            proof_reference=r.get("proof_reference") or "",
            proof_attachments=r.get("proof_attachments") or [],
        ))
    return d


def _tds_already_deducted_this_fy(db, firm_id: str, client_id: str,
                                  month: str, fy: Optional[str]) -> dict:
    """TDS withheld so far this financial year, per employee.

    Returns {employee_id: (tds_paise, months_paid, gross_paise)}. §192(3) adjusts "any excess
    or deficiency arising out of any PREVIOUS deduction ... during the financial
    year", so the adjustment needs both halves: what was actually deducted in the
    FY's earlier months, and how many months those were. Not earlier years, and
    not this month, which is the one being computed.

    Empty on failure, which makes the month's tax the full annual figure spread
    over the remaining months. That over-deducts rather than under-deducts, and
    the employer's liability under §192(1) runs the other way.
    """
    try:
        # RELEASED RUNS ONLY (PAY-04). This is "what §192 tax has ALREADY BEEN
        # DEDUCTED this year", and a draft run has deducted none of it. Reading
        # drafts credits the employee with tax nobody withheld, so the month's
        # withholding comes out too SMALL — and §192(1) makes the EMPLOYER
        # liable for the shortfall, with §201(1A) interest at 1% a month on
        # top. The other readers of this table have filtered on
        # `_PAYROLL_RELEASED` since migration 323 made RLS agree; these two did
        # not, and there is no discard-and-recompute path (PAY-21), so a draft
        # left behind is permanent.
        runs = (db.table("payroll_runs").select("id, month, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("status", list(_PAYROLL_RELEASED))
                .execute().data) or []
        earlier = [r["id"] for r in runs
                   if r.get("month") and r["month"] < month
                   and _fy_for_month(r["month"]) == fy]
        if not earlier:
            return _with_opening_positions(db, firm_id, client_id, month, fy, {})
        # gross_paise IS SELECTED. It was not, and the accumulator two lines
        # below has always read `sl.get("gross_paise")` — which on a row that
        # never carried the column is None, so every month's
        # gross_already_paid_paise was zero. The §192 projection then estimated
        # the year as `gross * months_left` alone: a run for October with six
        # months already paid projected six months of income instead of twelve
        # and withheld tax at a slab the employee is not in. It fails in the
        # employee's favour and in the deductor's disfavour, which is why
        # nothing surfaced it — §192(1) makes the EMPLOYER liable for the
        # shortfall, and §201(1A) charges interest on it at 1% a month.
        #
        # PostgREST returns exactly the columns named, so a select list is a
        # contract with the code that reads the rows. This one was a select list
        # narrowed for performance while a reader of the dropped column stayed
        # behind. tests/test_backend_columns_exist_pg.py checks that a named
        # column EXISTS, not that every column read is named — the reverse
        # direction, which is why it stayed green.
        slips = (db.table("payroll_slips").select("employee_id, tds_paise, gross_paise, one_time_earnings_paise, one_time_taxable_paise, "
                                                  "own_earnings_paise, own_taxable_paise")
                 .in_("run_id", earlier).execute().data) or []
        out: dict = {}
        for sl in slips:
            tds, months, gross = out.get(sl["employee_id"], (0, 0, 0))
            out[sl["employee_id"]] = (tds + int(sl.get("tds_paise") or 0),
                                      months + 1,
                                      gross + _salary_paid(sl))
        return _with_opening_positions(db, firm_id, client_id, month, fy, out)
    except Exception:
        _logger.exception("could not read YTD TDS for %s %s", client_id, month)
        return _UnreadYtd()


def _salary_paid(slip: dict) -> int:
    """What a payslip paid that is salary for income tax: its gross less the money that is not (a reimbursement of what the person spent on the job)."""
    return (int(slip.get("gross_paise") or 0) - int(slip.get("one_time_earnings_paise") or 0) + int(slip.get("one_time_taxable_paise") or 0)
            - int(slip.get("own_earnings_paise") or 0) + int(slip.get("own_taxable_paise") or 0))


class _UnreadYtd(dict):
    """A year-to-date mapping that is not the whole answer, because a read behind it failed. It behaves as the dict every caller
    expects (empty, or the released runs without the opening positions), and `_opening_position_gap` reads the mark so a failed
    read is named as one and never reported as "nothing is on file" (POST-A-082)."""
    unread = True


def _employees_whose_opening_position_covers(db, firm_id: str, client_id: str, month: str, run_id: str) -> list[str]:
    """The names of the employees on run `run_id` whose opening position for the month's financial year starts AFTER `month`,
    so that the position already holds this month (POST-A-082). Read failures raise: the release door must not let a run
    through on a read it could not make, any more than it lets one through on a gap."""
    fy = _fy_for_month(month)
    if not fy:
        return []
    later = {str(r["employee_id"]) for r in _opening_positions(db, firm_id, client_id, fy)
             if str(r.get("first_month_here"))[:7] > month[:7]}
    if not later:
        return []
    on_run = {str(sl["employee_id"]) for sl in (db.table("payroll_slips").select("employee_id")
                                                 .eq("run_id", run_id).execute().data) or []}
    hit = on_run & later
    if not hit:
        return []
    names = {str(e["id"]): e.get("name") for e in (db.table("payroll_employees").select("id, name")
                                                    .eq("firm_id", firm_id).eq("client_id", client_id)
                                                    .in_("id", sorted(hit)).execute().data) or []}
    return sorted(names.get(i) or i for i in hit)


def _opening_positions(db, firm_id: str, client_id: str, fy: str) -> list[dict]:
    """The client's opening positions for a financial year (migration 641), through the API's privileged client."""
    return (db.table("payroll_opening_positions")
            .select("id, employee_id, first_month_here, financial_year, months_paid, gross_paise, tds_paise, pf_employee_paise, pf_employer_paise, esi_employee_paise, esi_employer_paise, pt_paise, esi_contributed_earlier_in_period, source_note")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", fy)
            .execute().data) or []


def _with_opening_positions(db, firm_id: str, client_id: str, month: str, fy: Optional[str], ytd: dict) -> dict:
    """`ytd` with each employee's opening position added on, for a run month on or after the position's first month (POST-A-082).

    A failed read leaves `ytd` as it was, which is the over-deducting direction (the whole year's tax is spread over the months
    left of twelve) and is logged: it must not fail a run, and it must not be mistaken for "there is no position"."""
    try:
        rows = [r for r in _opening_positions(db, firm_id, client_id, str(fy)) if opening_domain.applies(r, month)]
    except Exception:
        _logger.exception("could not read the opening positions for %s %s", client_id, fy)
        return _UnreadYtd(ytd)
    return opening_domain.add_to_ytd(ytd, {str(r["employee_id"]): opening_domain.as_opening(r) for r in rows})


def _other_employer_query(db, firm_id: str, client_id: str):
    """The one read of the table, under the firm and the client. Its columns are written in the query, where the test that asks the
    schema for every column a query names can read them."""
    return (db.table("payroll_other_employer_salary")
            .select("id, employee_id, financial_year, employer_name, employer_tan, period_from, period_to, salary_paise, tds_paise, "
                    "professional_tax_paise, furnished_on, proof_attachments, source_note, entered_by, created_at, updated_at")
            .eq("firm_id", firm_id).eq("client_id", client_id))


def _other_employer_records(db, firm_id: str, client_id: str, fy: str) -> list[dict]:
    """The client's records of salary from another employer for a financial year (migration 901, POST-A-084), through the API's
    privileged client, naming the firm and the client. A failed read raises: no caller may take it for "nothing was furnished"."""
    return fetch_all(
        lambda: _other_employer_query(db, firm_id, client_id).eq("financial_year", fy),
        "id", label="payroll_other_employer_salary", strict=True)


def _other_employer_reported(db, firm_id: str, client_id: str, month: str, fy: str) -> tuple[dict, bool]:
    """({employee id: Reported} over the records that count for the run month, whether the read FAILED).

    A draft run is not failed by a read that did not come back: the month is then worked on this employer's salary alone, which is
    what it was before the record existed, and the run names it so nobody takes the figure for one that took the record in."""
    try:
        return other_employer_domain.reported_for(_other_employer_records(db, firm_id, client_id, fy), month), False
    except Exception:
        _logger.exception("could not read the other-employer salary records for %s %s", client_id, fy)
        return {}, True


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


def _other_employer_gaps(slips: list[dict], names: dict, month: str, fy: str, reported: dict) -> list[str]:
    """What a run says about salary reported from another employer, read off the SLIPS so the draft and the release ask alike:
    a month held at this employer's own figure (the open reading of s.392(4)(b) of the 2025 Act), and a slip that did not take in
    a record that now counts for the month (recorded after the slip was computed)."""
    out: list[str] = []
    for slip in slips:
        emp_id = str(slip.get("employee_id"))
        who = names.get(emp_id) or "An employee"
        with_particulars, own = slip.get("tds_with_other_employer_paise"), slip.get("tds_on_own_salary_alone_paise")
        if with_particulars is None or own is None:
            if emp_id in reported:
                form = other_employer_domain.form_for(fy)[0]
                out.append(f"{who}: salary from another employer ({form}) is recorded for this year and this slip was computed "
                           f"without it. Recompute the run so the {month} tax takes it into account.")
            continue
        if other_employer_domain.floor_applies(fy) and int(with_particulars) < int(own):
            out.append(other_employer_domain.held_sentence(who, month, int(with_particulars), int(own)))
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
                       higher_pension=pf_terms.pension_on_higher_wages(pf_terms.held_by(emp), _month_label(fy, month), elected=elected)), elected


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
    """The run's gap where only the Rs 25,000 limit for a person with disability keeps the employee in ESI (POST-B-145).

    Asked of a month under the Code alone: ESIC's page states the limit for the Act before it. Not asked of somebody who contributed
    earlier in the contribution period, who stays covered either way, so it is said once a period and not every month. Read off the
    slip, so the draft and the release ask one question."""
    from domain.payroll import esi_disability
    if covered_earlier or not int(slip.get("esi_employee_paise") or 0) or not wage_base.rule_in_force(fy, month):
        return []
    charged = _esi_wage_charged(slip)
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
        own_excluded_paise=own.pf_excluded_paise, fy=_fy_for_month(on.isoformat()[:7]), month=on.month,
    ), client_pf=client_pf)
    return {**out, "code_wages_paise": wage.base.wages_paise,
            "code_wages_other_reading_paise": wage.other_wages_paise if client_pf.employer_pf_counted is None else None}


def _client_pf(db, firm_id: str, client_id: str) -> ClientPf:
    """Which reading of the one-half test this client's employer follows (None where nobody has recorded one), and whether the client is one of the
    employers who pay at ten per cent. Raises on a failed read, unlike `_payroll_settings`: see `pf_rate_service.of_client`."""
    if not db:
        return ClientPf(_MOCK_PAYROLL_SETTINGS.get((firm_id, client_id), {}).get("employer_pf_in_half_test"))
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


def _what_the_year_is_expected_to_be(
        *, emp: dict, fy: str | None, pt_month: int | None, declaration: decl_domain.Declaration | None, months_already_paid: int,
        gross_already_paid_paise: int, months_employed_in_fy: int, firm_pt_slabs: list[dict] | None, pt_on: date | None, perquisites_paise: int,
        other_employer: other_employer_domain.Reported | None, chennai: greater_chennai.Position | None, pt_so_far: yearly_pt.PaidSoFar | None,
        basic: int, da: int, gross: int, hra: int, ot: one_time_domain.Bundle, own: pay_heads.Earned, recurring: int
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
    # where the state's own Act leaves it out (`pt_domain.BONUS_IS_NOT_SALARY`). Three
    # states read the YEAR's salary, or its taxable income, and not the month's.
    bonus = pt_domain.bonus_in(ot.lines)
    by_the_year = _yearly_pt_of(
        emp, before=pt_so_far, salary_of_the_year_paise=annual_gross + max(0, other_employer.salary_paise if other_employer else 0), months_left=months_left,
        bonus_paise=bonus, fy=fy, taxable=lambda: decl_domain.estimated_taxable_income(
            decl=_with_payrolls_hra(declaration, (basic + da) * max(0, months_employed_in_fy), hra * max(0, months_employed_in_fy)),
            projected_annual_salary_paise=annual_gross + max(0, other_employer.salary_paise if other_employer else 0), fy=fy,
            verified_only=_verified_only_from_month(pt_month, declaration), date_of_birth=emp.get("date_of_birth")))
    pt = _pt_of_the_month(emp, gross, month=pt_month, firm_slabs=firm_pt_slabs, on=pt_on, chennai=chennai, bonus_paise=bonus, by_the_year=by_the_year)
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
    nps_of_the_year = employer_nps.of_the_year(emp, nps_of_the_month, month=_month_label(fy, pt_month), months_left=months_left)
    annual_gross += nps_of_the_year
    # THE YEAR'S PROFESSIONAL TAX ON THIS EMPLOYER'S PAY.
    # NOT `pt * months_in_year`. Professional tax is not the same amount in
    # every month of the year in two of the four states this file models —
    # see _annual_pt_paise, which is where the whole argument is written.
    own_annual_pt = _pt_of_the_year(
        emp, recurring, gross, month=pt_month, firm_slabs=firm_pt_slabs, on=pt_on, chennai=chennai, months_employed=months_in_year,
        bonus_paise=bonus, this_month_paise=pt, by_the_year=by_the_year)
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
    hra       = _percent_of(basic, emp.get("hra_percent", 0))
    da        = _percent_of(basic, emp.get("da_percent", 0))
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
    _pw = _pf_wage(emp, components, client_pf=client_pf,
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
    esi_wages = _esi_wage_of(components, own, _pw, recurring, ot.esi_excluded_paise) + ot.esi_wages_paise
    # Cover is tested on the month's wage WITHOUT what a one-off exclusion adds to it, and charged on the wage with it: see
    # `_esi_one_off_gap`, which names each person this decides.
    coverage_wages = _esi_wage_of(components, own, _pw, recurring, 0) + ot.esi_wages_paise
    esi  = (_compute_esi(esi_wages, fy, covered_at_period_start=esi_covered_at_period_start, coverage_wages_paise=coverage_wages,
                         wage_limit_paise=_esi_wage_limit(emp, fy))
            if emp.get("esi_applicable") else {"employee": 0, "employer": 0})
    # Rule 19(2): no employer's share for a person with disability, for up to three years (POST-A-746).
    esi = _esi_shares_payable(emp, esi, fy, pt_month)
    annual_gross, months_in_year, nps_of_the_month, nps_of_the_year, own_annual_pt, perquisites_in_estimate, pt = _what_the_year_is_expected_to_be(
        emp=emp, fy=fy, pt_month=pt_month, declaration=declaration, months_already_paid=months_already_paid,
        gross_already_paid_paise=gross_already_paid_paise, months_employed_in_fy=months_employed_in_fy, firm_pt_slabs=firm_pt_slabs, pt_on=pt_on,
        perquisites_paise=perquisites_paise, other_employer=other_employer, chennai=chennai, pt_so_far=pt_so_far, basic=basic, da=da, gross=gross,
        hra=hra, ot=ot, own=own, recurring=recurring)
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
        "one_time_pf_wages_paise": ot.pf_wages_paise, "own_heads": own.lines}, _month_label(fy, pt_month)))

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


# ─── Employee Master ──────────────────────────────────────────────────────────

@router.get("/employees")
def list_employees(
    client_id: Optional[str] = Query(None),
    include_inactive: bool = Query(False),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """client_id is optional — a firm-wide payroll dashboard lists every
    client's employees in one call; a per-client workspace passes client_id
    to scope the result.

    include_inactive=True also returns resigned/terminated employees (for the
    Employees roster's "show inactive" toggle); default keeps the historical
    active-only behaviour so existing dashboard/run callers are unaffected.

    The firm-wide branch is exactly why this needs narrowing rather than a bare
    check: an Executive assigned to two clients would otherwise get every
    employee in the firm, salary and PAN included, in one call."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])
    firm_id = current_user["firm_id"]

    def _query():
        q = db.table("payroll_employees").select("*").eq("firm_id", firm_id)
        if not include_inactive:
            q = q.eq("status", "active")
        if client_id:
            q = q.eq("client_id", client_id)
        return q

    # EVERY row, in the server's own pages: PostgREST cuts a response at about a thousand rows without a word, and a
    # firm-wide roster (the payroll reports page asks for it with the leavers) passes that at a hundred clients of ten
    # employees. The name order is applied after the read, because the pager's key is the id.
    rows = fetch_all(_query, "id", label="payroll_employees")
    rows.sort(key=lambda r: (str(r.get("name") or "").casefold(), str(r.get("id") or "")))
    if not client_id:
        rows = _the_firms_clients_only(current_user, rows)
    rows = pay_head_service.put_on_a_roster(db, firm_id, ist_today().isoformat()[:7], rows)
    # Who read whose employees is kept (POST-B-008), one row per client in the answer; a read not recorded is not served.
    personal_data_access.record_for_clients(current_user, (r.get("client_id") for r in rows), kind="payroll",
                                            what="the employee list (PAN, bank details and salary)",
                                            route="/api/payroll/employees", record_type="payroll_employees")
    return api_response(True, [_with_full_month_gross(r) for r in rows])


@router.post("/employees")
def create_employee(
    data: EmployeeIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"id": "mock-id", **data.model_dump()})
    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(data.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], data.client_id)
    payload = data.model_dump()
    payload["firm_id"] = current_user["firm_id"]
    payload["status"] = "active"
    # An employee created with NO election never names the election columns, so
    # the insert is the one it always was and its NULL is left for the column to
    # hold (migration 477). Only an election somebody actually made is written.
    if payload.get(pf_election.ELECTION) is None:
        for key in pf_election.ALL_KEYS:
            payload.pop(key, None)
    # The same for fixed-term employment (migration 770): an employee created without it never names its columns, so the insert is the
    # one it always was, and a deploy that reaches production a few minutes before the migration does cannot break an ordinary create.
    for key in ("fixed_term_employment", "fixed_term_end_date"):
        if payload.get(key) is None:
            payload.pop(key, None)
    # And for what Greater Chennai's professional tax reads (migration 939), which only an employee in Tamil Nadu has.
    for key in greater_chennai.EMPLOYEE_FIELDS:
        if payload.get(key) is None:
            payload.pop(key, None)
    if not centre_or_refuse(db, current_user["firm_id"], data.client_id, payload.get("cost_centre_id")):
        payload.pop("cost_centre_id", None)
    # The same again for the link to a team member (migration 776): an employee created without one never names the column. One created
    # WITH one is asked the three rules of a link first (the member is the firm's, the payroll is the firm's own, one person is one employee).
    if not payload.get("staff_user_id"):
        payload.pop("staff_user_id", None)
    else:
        practice_staff_link_service.the_member_may_be_linked(db, current_user["firm_id"], data.client_id, data.staff_user_id)
    row = db.table("payroll_employees").insert(payload).execute()
    emp = (row.data or [{}])[0]
    if payload.get(pf_election.ELECTION) is not None:
        _log_pf_election_change(current_user, emp.get("id"), None, payload)
    if payload.get("staff_user_id"):
        from services.audit_service import log_event
        log_event(
            current_user["firm_id"], "payroll_employee", str(emp.get("id") or ""), "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            old_data=None, new_data={"staff_user_id": payload["staff_user_id"]},
            metadata={"what": "team_member_link"},
        )
    timeline_service.log(data.client_id, "work", "Employee Added",
        f"{data.name} added to payroll", "info", firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return api_response(True, _without_papers(emp))


class StaffLinkIn(BaseModel):
    """The team member an employee of the firm's own payroll is, or null to remove the link (POST-A-540)."""
    staff_user_id: Optional[str] = None


@router.get("/practice-staff")
def practice_staff(current_user: dict = Depends(rbac("payroll", "read"))):
    """The firm's OWN payroll as the Team screen needs it (POST-A-540): whether there is one, whether it is switched on, and each
    employee with the team member they are linked to. A Partner's alone, and a non-Partner is told 404, the answer guardrail G1
    gives for everything of the practice: who the firm pays, and that it runs its own payroll at all, is not theirs to learn.
    No pay, no identifier and no bank detail is in the answer."""
    if not is_partner(current_user):
        raise HTTPException(status_code=404, detail="Not found")
    # The same two doors every payroll route for one client asks, of the one client this answer is about: the caller may open
    # it, and it is the practice's own payroll (G4). A firm with no practice has nothing to ask of.
    practice = get_internal_client_id(current_user.get("firm_id"))
    if practice:
        assert_client_access(current_user, practice, detail="Not found")
        assert_practice_payroll_is_the_partners(practice, current_user)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the practice's own staff list",
                                route="/api/payroll/practice-staff", client_id=get_internal_client_id(current_user["firm_id"]))
    return api_response(True, practice_staff_link_service.roster(_db(), current_user["firm_id"]))


@router.put("/employees/{employee_id}/staff-link")
def link_employee_to_team_member(
    employee_id: str,
    data: StaffLinkIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Say which team member an employee of the firm's own payroll is, or (null) that they are none (POST-A-540).

    A link, never a merge: neither record is changed otherwise. Not asked of the per-client payroll switch, because the link says
    who somebody is and pays nobody; an employee of a payroll that has been switched off is still a person."""
    db = _db()
    client_id = _assert_employee_scope(db, current_user, employee_id)
    if not db:
        return api_response(True, {"id": employee_id, "staff_user_id": data.staff_user_id})
    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(client_id, current_user)
    firm_id = current_user["firm_id"]
    if not data.staff_user_id and str(get_internal_client_id(firm_id) or "") != str(client_id or ""):
        # Removing a link from a client's employee: there is none to remove, and the door says whose payroll it is for.
        raise HTTPException(status_code=422, detail=practice_staff_link_service.A_CLIENTS_EMPLOYEE)
    before = (db.table("payroll_employees").select("staff_user_id")
              .eq("id", employee_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or [{}]
    row = practice_staff_link_service.set_link(db, firm_id, employee_id, client_id, data.staff_user_id)
    from services.audit_service import log_event
    log_event(
        firm_id, "payroll_employee", str(employee_id), "update",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={"staff_user_id": before[0].get("staff_user_id")},
        new_data={"staff_user_id": row.get("staff_user_id")},
        metadata={"what": "team_member_link"},
    )
    return api_response(True, row)


def _log_pf_election_change(current_user: dict, employee_id, old: Optional[dict],
                            new: dict) -> None:
    """Write the employer's PF election to the edit log, old values beside new.

    The election is the EMPLOYER'S ASSERTION that a joint option exists (paragraph 9(4) of the Employees' Provident Funds Scheme,
    2026), and it decides money in somebody's pay and the
    EPF wage on a statutory return. WHO recorded it and WHEN is the fact an
    inspector asks for, and the withdrawal clears the date and reference from
    the row (the database holds them only beside an election that is true), so
    the edit log is where the earlier values survive. The auth id is the actor,
    as `audit_log.actor_id` takes (tests/test_the_audit_log_names_one_kind_of_actor).
    """
    from services.audit_service import log_event
    keys = pf_election.ALL_KEYS
    log_event(
        current_user["firm_id"], "payroll_employee", str(employee_id or ""),
        "create" if old is None else "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        old_data=None if old is None else {k: old.get(k) for k in keys},
        new_data={k: new.get(k) for k in keys},
        metadata={"what": "pf_on_actual_wages_election"},
    )


@router.post("/employees/import")
def import_employees(
    data: EmployeeImportIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """A whole employee file, validated as a whole and refused as a whole.

    WHAT THIS REPLACES. The browser validated the spreadsheet — PAN's shape,
    Aadhaar's truncation, the default HRA — and then POSTed /employees once per
    row in a loop. Three problems, and the third is the one that hurt:

      * business logic in the frontend, which the house rules forbid;
      * one Singapore-to-Mumbai round trip per employee;
      * IT ACCEPTED PART OF A FILE. Thirty-one of fifty employees landed and the
        CA had no way to tell which nineteen were missing. Fixing the file and
        re-importing then created a SECOND copy of the thirty-one, because
        nothing identified an employee across two imports.

    Migration 333's `employee_code` is that identity, so a row whose code is
    already on file UPDATES rather than duplicates, and re-importing a corrected
    file is safe. Which is the only way "fix the spreadsheet and upload it
    again" can be the answer to a refusal.

    All-or-nothing, and there is no lenient mode to turn on: a partially
    imported payroll master is never what anybody wanted.
    """
    assert_client_access(current_user, data.client_id)
    from domain.payroll import employee_import as importer

    db = _db()
    if not db:
        result = importer.validate(data.rows, existing_by_code={}, centres=_centres_a_file_names(None, current_user["firm_id"], data))
        return api_response(True, result.summary())

    assert_practice_payroll_is_the_partners(data.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], data.client_id)

    # ONE query for every code already on file, not one per row — the whole
    # reason this endpoint exists is that the per-row shape crossed a region
    # boundary fifty times.
    # The identifiers come in the same read, so a row that would empty one on file is refused without a second query (POST-A-472).
    existing = (db.table("payroll_employees").select("id, employee_code, " + ", ".join(EMPLOYEE_IDENTIFIERS))
                .eq("firm_id", current_user["firm_id"])
                .eq("client_id", data.client_id).execute().data) or []
    existing_by_code = importer.code_index(existing)

    result = importer.validate(data.rows, existing_by_code=existing_by_code, centres=_centres_a_file_names(db, current_user["firm_id"], data))
    # An update row is the edit of an employee, so a blank cell over an identifier on file is refused in the edit's own sentence, keyed to
    # the spreadsheet row, and the whole file with it (POST-A-472). A column the file does not carry is not written at all (the importer).
    stored_by_id = {r["id"]: r for r in existing}
    for n, employee_id, emptied in result.emptied_identifiers:
        removed = removed_identifier_problem(EmployeeUpdateIn.model_construct(**{k: None for k in emptied}),
                                             stored_by_id.get(employee_id) or {}, EMPLOYEE_IDENTIFIERS, why=EMPLOYEE_IDENTIFIER_WHY)
        if removed:
            result.problems.append(f"Row {n}: {removed}")
    if not result.ok:
        # 422, not 400: the request is well-formed and the CONTENT is what is
        # refused. Every problem comes back at once, keyed to the row number the
        # CA sees in their spreadsheet — a file fixed one error at a time is a
        # file uploaded nineteen times.
        raise HTTPException(status_code=422, detail={
            "message": f"{len(result.problems)} problem(s); nothing was imported.",
            "problems": result.problems,
        })
    conflicts = _pf_election_conflicts_in_import(
        db, current_user["firm_id"], result.to_update)
    if conflicts:
        raise HTTPException(status_code=422, detail={
            "message": f"{len(conflicts)} problem(s); nothing was imported.",
            "problems": conflicts,
        })
    if data.dry_run:
        return api_response(True, {**result.summary(), "dry_run": True})

    created = 0
    if result.to_create:
        rows = [{**payload, "firm_id": current_user["firm_id"],
                 "client_id": data.client_id, "status": "active"}
                for payload in result.to_create]
        # One insert for the whole file. PostgREST takes a list, so fifty
        # employees are one round trip rather than fifty.
        created = len((db.table("payroll_employees").insert(rows).execute().data) or [])

    updated = 0
    for employee_id, payload in result.to_update:
        # An UPDATE per employee, unavoidably: each targets a different id, and
        # a bulk upsert would need every column of every row restated. This is
        # the branch a REPEATED import takes, not the first one, and a corrected
        # file usually changes a handful of people rather than all of them.
        (db.table("payroll_employees").update(payload)
         .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute())
        updated += 1

    timeline_service.log(
        data.client_id, "work", "Employees Imported",
        f"{created} added, {updated} updated from a bulk import", "info",
        firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return api_response(True, {"ok": True, "problems": [],
                               "created": created, "updated": updated, "notices": result.notices})


def _centres_a_file_names(db, firm_id: str, data: EmployeeImportIn) -> dict[str, str]:
    """The client's cost centres by code and by name, read only for a file that has the column (POST-A-965)."""
    from domain.payroll.employee_import import centre_index
    if not any(str(key).strip().lower() == "cost_centre" for row in data.rows for key in (row or {})):
        return {}
    return centre_index(cost_centre_service.list_centres(db, firm_id, data.client_id))


def _pf_election_conflicts_in_import(db, firm_id: str,
                                     to_update: list) -> list[str]:
    """Rows that would switch PF off for an employee with a recorded election.

    The import never sets the election (payroll-22: it is the employer's
    assertion of a joint request and is recorded one employee at a time), but an
    UPDATE row always writes `pf_applicable`, and the database refuses PF off
    beside an election. Left to Postgres that is a CHECK violation halfway
    through a file whose whole contract is all-or-nothing, so it is refused up
    front, row by row, in the importer's own voice. Reads only when some row
    switches PF off.
    """
    off = {emp_id: payload for emp_id, payload in to_update
           if payload.get("pf_applicable") is False}
    if not off:
        return []
    stored = (db.table("payroll_employees")
              .select("id, name, employee_code, pf_on_actual_wages")
              .eq("firm_id", firm_id).in_("id", list(off)).execute().data) or []
    return [
        f"{row.get('employee_code') or row.get('name') or row['id']}: PF is "
        f"switched off in the file but this employee has an election to "
        f"contribute on actual wages above the ceiling. Withdraw the election "
        f"on the employee first."
        for row in stored if row.get(pf_election.ELECTION) is True
    ]


@router.get("/employees/import-template.csv")
def employee_import_template(
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The header row this import actually reads.

    Header ONLY, no example rows. A template with examples in it gets uploaded
    with the examples still in, and "Ravi Kumar, 50000" becomes an employee.

    CsvImportModal also renders a template, from `EMPLOYEE_IMPORT_COLUMNS`. That
    is not a second implementation: it is the same list rendered where the CA
    already is, and `test_the_browser_s_column_list_mirrors_the_server_s` holds
    the two identical — a column the browser offers and this ignores is one a CA
    fills in that silently does nothing. This endpoint is the AUTHORITY, and the
    way to get the columns without opening the app.
    """
    from fastapi.responses import Response
    from domain.payroll import employee_import as importer

    return Response(
        content=importer.template_csv().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition":
                 'attachment; filename="employee-import-template.csv"'},
    )


@router.patch("/employees/{employee_id}")
def update_employee(
    employee_id: str,
    data: EmployeeUpdateIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    client_id = _assert_employee_scope(_db(), current_user, employee_id)
    db = _db()
    # POST-A-399. A designation or a department the person emptied is cleared (written NULL); every other null still reads "not sent".
    update = patch_dict(data)
    if not db:
        return api_response(True, update)
    centre_or_refuse(db, current_user["firm_id"], str(client_id), update.get("cost_centre_id"))
    # An identifier emptied over a stored one is refused in a sentence rather than kept while the screen says "saved". The row is read only when
    # the request sent one of them empty.
    # The employee code and the date of birth are corrected and not removed the same way, each with its own reason (EMPLOYEE_KEPT_FACTS).
    kept = (*EMPLOYEE_IDENTIFIERS, *EMPLOYEE_KEPT_FACTS)
    if any(k in data.model_fields_set and not str(getattr(data, k) or "").strip() for k in kept):
        held = (db.table("payroll_employees").select(", ".join(kept))
                .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data) or {}
        removed = removed_identifier_problem(data, held, EMPLOYEE_IDENTIFIERS, why=EMPLOYEE_IDENTIFIER_WHY)
        for field, (label, why) in EMPLOYEE_KEPT_FACTS.items():
            removed = removed or removed_identifier_problem(data, held, {field: label}, why=why)
        if removed:
            raise HTTPException(status_code=422, detail=removed)
    # The PF election (payroll-22) is judged against the row it lands on: a
    # request that switches PF off beside a recorded election, or hangs a date
    # on an election that is not made, is refused in a sentence rather than by
    # the database's CHECK. The row is read only when the request touches the
    # election or switches PF OFF, so every other edit is the one it was.
    stored = None
    if pf_election.needs_stored_row(update):
        stored = (db.table("payroll_employees")
                  .select("pf_applicable, pf_on_actual_wages, "
                          "pf_on_actual_wages_from, pf_on_actual_wages_reference")
                  .eq("id", employee_id).eq("firm_id", current_user["firm_id"])
                  .maybe_single().execute().data) or {}
        plan = pf_election.plan_update(stored, update)
        if plan.problems:
            raise HTTPException(status_code=422, detail=" ".join(plan.problems))
        update.update(plan.changes)
    # FIXED-TERM EMPLOYMENT (POST-A-526, migration 770). Withdrawing it clears the contract's end date with it, and an end date sent alone
    # lands only on an employee who IS on a fixed term, in a sentence rather than by the database's CHECK. The row is read only then.
    if update.get("fixed_term_employment") is False:
        update["fixed_term_end_date"] = None
    elif update.get("fixed_term_end_date") and update.get("fixed_term_employment") is not True:
        held = (db.table("payroll_employees").select("fixed_term_employment")
                .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data) or {}
        if held.get("fixed_term_employment") is not True:
            raise HTTPException(status_code=422, detail="A contract end date belongs to a fixed-term employee: tick fixed-term employment, or leave the date out.")
    row = db.table("payroll_employees").update(update).eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute()
    if stored is not None and any(k in update for k in pf_election.ALL_KEYS):
        after = (row.data or [{}])[0]
        before = {k: stored.get(k) for k in pf_election.ALL_KEYS}
        now = {k: after.get(k, update.get(k)) for k in pf_election.ALL_KEYS}
        if before != now:
            _log_pf_election_change(current_user, employee_id, before, now)
    return api_response(True, _without_papers((row.data or [{}])[0]))


def _payroll_retention_refusal(db, firm_id: str, slips: list[dict]) -> str:
    """Why this employee's payroll record cannot be erased, naming the statute
    and the date.

    The LATEST month drives it: retention runs from the financial year the
    record belongs to, so the most recent payslip is the one whose duty expires
    last. A month that cannot be read is skipped rather than guessed — and if
    none can be read the refusal falls back to the category-level sentence,
    which still names the statutes and still refuses.
    """
    # Bounded by the months this employee was paid for, not by transaction
    # volume — a career is a few hundred rows — and it runs only on the refusal
    # path of a Partner-initiated delete.
    run_ids = [s["run_id"] for s in slips if s.get("run_id")]
    runs: list = []
    if run_ids:
        runs = (db.table("payroll_runs").select("month")
                .in_("id", run_ids).eq("firm_id", firm_id).execute().data or [])

    # Parsed, not sorted as text: '2026-6' beside '2026-12' orders wrongly as a
    # string and would pick the earlier month, understating the retention by a
    # year. An unreadable month is dropped here rather than guessed.
    starts: list[date] = []
    for run in runs:
        try:
            year, month = str(run.get("month") or "").split("-")[:2]
            starts.append(date(int(year), int(month), 1))
        except (ValueError, TypeError):
            # An unreadable month is dropped rather than guessed (the note above the loop says why it is parsed).
            continue

    fy = ist_fy_label(max(starts)) if starts else None

    decision = dpdp_retention.erasure_decision("payroll", fy_label=fy)
    if decision.erasable:
        # EVERY DUTY HAS LAPSED, AND THE DELETE IS STILL REFUSED (POST-B-296, the owner's decision of 1-12-2026: a request to erase is
        # refused with a clear written reason while the data sits in records that are kept). The sentence below used to append "the
        # record stays, which is what the duty above requires" to a reason that said nothing refuses erasure, which contradicted itself
        # on the day the duty lapsed. The reason after that day is the books, as the customer, vendor and bank-account deletes say.
        return ("Statutory retention over this employee's payroll records has lapsed: no law now requires them kept. The employee "
                "still cannot be permanently deleted, because their payslips belong to this client's payroll runs (a released run is "
                "posted to the books, and the PF, ESI and TDS returns are prepared from the runs), and deleting the employee would take "
                "the payslips with it. To remove this employee from active payroll, deactivate them (mark resigned/terminated) instead.")
    return (f"{decision.reason} To remove this employee from active payroll, "
            f"deactivate them (mark resigned/terminated) instead — the record "
            f"stays, which is what the duty above requires.")


@router.delete("/employees/{employee_id}")
def delete_employee(
    employee_id: str,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Hard-delete an employee — allowed ONLY when they have never appeared in a
    payroll run. An employee with payslips is part of the statutory record (Form
    16, 24Q, PF/ESI returns) and must be preserved: the caller should deactivate
    (PATCH status=resigned/terminated) instead, so history stays intact. Mirrors
    the customer/vendor "delete-if-unused, else deactivate" guard."""
    _assert_employee_scope(_db(), current_user, employee_id)
    db = _db()
    if not db:
        return api_response(True, {"id": employee_id, "deleted": True})

    # Firm-scoped existence check (maybe_single: another firm's row 404s as missing).
    emp = (db.table("payroll_employees").select("id, name, client_id, attachments")
           .eq("id", employee_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    # The refusal has to say WHICH LAW and UNTIL WHEN, not merely that a row
    # points at this one. An employee asking to be erased under DPDP is a data
    # principal exercising a right, and "this employee has payroll history" is
    # not an answer to it — it names no statute, and it never lapses, so it
    # would still refuse in 2050. domain/dpdp/retention.py holds the position;
    # the run's month gives the financial year each duty is measured from.
    slips = (db.table("payroll_slips").select("run_id")
             .eq("employee_id", employee_id).execute().data or [])
    if slips:
        raise HTTPException(
            status_code=409,
            detail=_payroll_retention_refusal(db, current_user["firm_id"], slips),
        )
    # Their papers (POST-A-736) are named by this row and by nothing else, so a proof of identity would be left in storage with nobody able to see it.
    if emp.get("attachments"):
        raise HTTPException(status_code=409, detail="Papers are kept with this employee's record. Take them off first (open the employee, Papers), and then delete it.")

    db.table("payroll_employees").delete().eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute()
    timeline_service.log(emp["client_id"], "work", "Employee Deleted",
        f"{emp.get('name', 'Employee')} removed from payroll (no payroll history)", "info",
        firm_id=current_user.get("firm_id", ""), actor_id=current_user.get("auth_user_id"))
    return api_response(True, {"id": employee_id, "deleted": True})


# ─── Salary Structures ────────────────────────────────────────────────────────

@router.get("/salary-structures")
def list_salary_structures(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])
    res = db.table("salary_structures").select("*").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).order("name").execute()
    return api_response(True, res.data or [])


@router.post("/salary-structures")
def create_salary_structure(
    data: SalaryStructureIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"id": "mock-id", **data.model_dump()})
    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(data.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], data.client_id)
    payload = data.model_dump()
    payload["firm_id"] = current_user["firm_id"]
    row = db.table("salary_structures").insert(payload).execute()
    return api_response(True, (row.data or [{}])[0])


@router.post("/salary-structures/{structure_id}/apply")
@audited("salary_structure", "apply", id_in=("structure_id",), wrote=lambda d: isinstance(d, dict) and (d.get("applied") or 0) > 0)
def apply_salary_structure(
    structure_id: str,
    data: ApplyStructureIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Apply a named structure to employees, from a date.

    public.salary_structures has existed since migration 054 and NOTHING HAS
    EVER READ IT — a CA could create "Junior — 40/20", see it listed, and every
    employee's basic, HRA and DA still had to be keyed in one at a time.

    IT WRITES A REVISION, NOT A LINK. payroll_salary_revisions (migration 300)
    is what the run reads, so a structure applied from 1 October starts in
    October and does not restate September, which is posted to the ledger. A
    live salary_structure_id on the employee would mean editing a template
    silently restates everybody on it, months in the general ledger included.

    VALIDATED AND REFUSED WHOLE. A structure that does not fit one employee's
    gross — a fixed medical allowance larger than the percentages leave, say —
    stops the whole request. A partial application would leave half a roster on
    the new scale and half on the old, with nothing on the screen saying which.

    `preview` computes all of it, reports all of it, and writes nothing.
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    if not data.assignments:
        raise HTTPException(status_code=422,
                            detail="No employees were sent to apply the structure to.")

    if not db:
        return api_response(True, {"structure_id": structure_id, "applied": 0,
                                   "preview": data.preview, "employees": [],
                                   "notes": []})

    assert_practice_payroll_is_the_partners(data.client_id, current_user)
    assert_payroll_enabled(db, firm_id, data.client_id)

    structure = (db.table("salary_structures")
                 .select("id, name, basic_percent, hra_percent, da_percent, "
                         "lta_percent, medical_paise, special_percent")
                 .eq("id", structure_id).eq("firm_id", firm_id)
                 .eq("client_id", data.client_id).maybe_single().execute().data)
    if not structure:
        raise HTTPException(status_code=404, detail="Salary structure not found")

    # A row for somebody else's employee would be written under this client's id
    # and pay a person who does not work here.
    roster = {str(e["id"]): e for e in (
        db.table("payroll_employees")
        .select("id, name, other_allowances_paise")
        .eq("firm_id", firm_id).eq("client_id", data.client_id)
        .execute().data) or []}
    strangers = sorted({a.employee_id for a in data.assignments
                        if a.employee_id not in roster})
    if strangers:
        raise HTTPException(
            status_code=422,
            detail=("These employees are not on this client's roster: "
                    + ", ".join(strangers)))

    seen: set = set()
    rows: list[dict] = []
    reported: list[dict] = []
    notes: list[str] = []
    problems: list[str] = []

    for assignment in data.assignments:
        emp = roster[assignment.employee_id]
        who = emp.get("name") or assignment.employee_id
        if assignment.employee_id in seen:
            problems.append(f"{who}: sent twice in one request.")
            continue
        seen.add(assignment.employee_id)
        try:
            applied = structure_domain.apply_structure(
                structure, assignment.monthly_gross_paise)
        except structure_domain.StructureError as e:
            problems.append(f"{who}: {e}")
            continue

        notes.extend(structure_domain.drift_note(who, applied))
        revision = applied.as_revision()
        # Anything the CA had put in other_allowances is a separate decision and
        # no structure head produces it — carried forward rather than zeroed.
        revision["other_allowances_paise"] = int(emp.get("other_allowances_paise") or 0)
        rows.append({
            "firm_id": firm_id, "client_id": data.client_id,
            "employee_id": assignment.employee_id,
            "effective_from": data.effective_from,
            "source_structure_id": structure_id,
            "reason": (data.reason or f"Applied structure: {structure.get('name') or ''}").strip(),
            **revision,
        })
        reported.append({
            "employee_id": assignment.employee_id, "name": who,
            "monthly_gross_paise": applied.monthly_gross_paise,
            **{c.name: c.paise for c in applied.components},
        })

    if problems:
        raise HTTPException(status_code=422, detail={
            "message": ("The structure could not be applied to every employee "
                        "sent, so none of them were changed."),
            "problems": problems,
        })

    # A revision effective inside a month whose payroll is already released does
    # not change that month — the slips are stored — so it is REPORTED rather
    # than refused. Backdating is legitimate: it is how a pay rise agreed in
    # November and effective from September becomes arrears, which this system
    # computes (domain/payroll/arrears.py, IT Act s.89).
    released = (db.table("payroll_runs").select("month, status")
                .eq("firm_id", firm_id).eq("client_id", data.client_id)
                .in_("status", list(_PAYROLL_RELEASED)).execute().data) or []
    affected = sorted(r["month"] for r in released
                      if f"{r['month']}-01" >= data.effective_from[:7] + "-01")
    if affected:
        notes.append(
            "Payroll for " + ", ".join(affected) + " is already released and was "
            "paid at the old figures. Those months are not recomputed; the "
            f"difference is arrears, and the relief on them ({provision('arrears_relief', event_date=ist_today())}) is computed separately.")

    if data.preview:
        return api_response(True, {
            "structure_id": structure_id, "structure_name": structure.get("name"),
            "effective_from": data.effective_from, "preview": True,
            "applied": 0, "employees": reported, "notes": notes,
        })

    db.table("payroll_salary_revisions").insert(rows).execute()
    timeline_service.log(
        data.client_id, "work", "Salary Structure Applied",
        f"{structure.get('name') or 'Structure'} applied to {len(rows)} employee(s) "
        f"from {day_text(data.effective_from)}",
        "info", firm_id=firm_id, entity_type="client", entity_id=data.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {
        "structure_id": structure_id, "structure_name": structure.get("name"),
        "effective_from": data.effective_from, "preview": False,
        "applied": len(rows), "employees": reported, "notes": notes,
    })


# ─── Payroll Runs ─────────────────────────────────────────────────────────────

@router.get("/runs")
def list_runs(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """client_id is optional — see list_employees above for why."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])
    firm_id = current_user["firm_id"]

    def _query():
        q = db.table("payroll_runs").select("*").eq("firm_id", firm_id)
        if client_id:
            q = q.eq("client_id", client_id)
        return q

    # EVERY row, in the server's own pages: a run is a row per client per month, so a fifty-client practice passes the
    # thousand-row cut inside two years. Newest month first, ties on the id, applied after the read.
    rows = fetch_all(_query, "id", label="payroll_runs")
    rows.sort(key=lambda r: str(r.get("id") or ""))
    rows.sort(key=lambda r: str(r.get("month") or ""), reverse=True)
    if not client_id:
        rows = _the_firms_clients_only(current_user, rows)
    return api_response(True, rows)


def _employer_nps_gaps(slips: list[dict], by_id: dict, month: str, fy: str, declarations: dict) -> list[str]:
    """What a run and its release say of the employer's NPS contribution (POST-B-155): the year's limit on the employer's contributions, and a figure an
    employee declared that payroll does not hold. `by_id` are the employees with the contribution on their rows."""
    out: list[str] = []
    for slip in slips:
        emp = by_id.get(str(slip.get("employee_id"))) or {}
        who, months = emp.get("name") or "An employee", max(1, _months_employed_in_fy(emp.get("joining_date"), fy))
        year = employer_nps.of_the_year(emp, int(slip.get("nps_employer_paise") or 0), month=month, months_left=_months_to_march(month))
        out.extend(employer_nps.over_the_years_limit(who=who, fy=fy, employer_pf_paise=int(slip.get("pf_employer_paise") or 0), nps_of_the_year_paise=year,
                                                     months_in_year=months))
        declared = declarations.get(slip.get("employee_id"))
        out.extend(employer_nps.declared_and_not_recorded(
            who=who, fy=fy, declared_paise=declared.total_for(decl_domain.SECTION_80CCD2, verified_only=False) if declared else 0, nps_of_the_year_paise=year))
    return out


def _months_to_march(month: str) -> int:
    """The months of the financial year from this one to its end, this one counted."""
    return 12 - (int(month[5:7]) - 4) % 12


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


def _with_own_deductions(slip: dict, emp: dict, month: str, gaps: list[str]) -> dict:
    """The slip with the deductions under the client's own pay heads in it; what had no room goes to `gaps`."""
    out = pay_heads.with_deductions(slip, pay_heads.held_by(emp, pay_formula.Days.of(slip)), month=month)
    gaps.extend(pay_heads.said_of(out, who=emp.get("name") or "An employee", month=month))
    return out


def _with_the_fund(slip: dict, emp: dict, *, year: int, month: int, recorded: dict, gaps: list[str]) -> dict:
    """The slip with the State's Labour Welfare Fund in it, in the months its Act counts; what has to be said of it goes to `gaps`."""
    due = lwf_domain.of_employee(emp, year=year, month=month, registrations=recorded, wages_left_paise=slip["net_paise"] + slip["loan_recovery_paise"])
    gaps.extend([due.note] if due.note else [])
    return lwf_domain.on_the_slip(slip, due)


def _compute_and_store_slips(db, firm_id: str, client_id: str, month: str,
                             run_id: str) -> dict:
    """Compute every slip for `run_id` and store them, and stamp the run's totals.

    ONE COMPUTATION, TWO DOORS (PAY-21). This was the body of `create_run`, and
    `POST /runs/{run_id}/recompute` needs exactly it — a CA who entered the
    attendance after creating the run, or corrected a salary revision, has to be
    able to rebuild the month from the same inputs. Copying two hundred lines
    would be two payrolls that agree until the day one of them is changed.

    IT WRITES SLIPS AND A RUN HEADER AND NOTHING ELSE. No journal is posted, no
    TDS is registered, no loan recovery is recorded — those all happen at
    FINALISE — which is what makes recomputing a draft safe. PAY-04's rule is
    the other half of that: `_tds_already_deducted_this_fy` reads only RELEASED
    runs, so deleting and rebuilding a draft cannot disturb what an earlier
    month withheld. `_members_contributing_earlier_this_period` reads every
    earlier run of the ESI period (POST-B-146): it asks about wages, which a
    draft records, and not about what was withheld.

    The caller owns the run row: on a create it deletes the header if this
    raises, and on a recompute it leaves the row in place with no slips, which
    is recoverable by recomputing again.
    """
    # Fetch active employees, each with this month's own pay heads on the row (POST-A-086), read where basic pay is.
    emps = _with_the_months_own_items(db, firm_id, client_id, month, db.table("payroll_employees").select("*").eq("firm_id", firm_id).eq(
        "client_id", client_id).eq("status", "active").execute().data or [])

    m, y = int(month.split("-")[1]), int(month.split("-")[0])
    fy = current_fy(date(y, m, 1))  # FY of the payroll period, not "today"

    slips = []
    totals = {"gross": 0, "net": 0, "pf": 0, "esi": 0, "pt": 0, "tds": 0,
              "loan_recovery": 0, "edli": 0, "admin": 0, "one_time": 0}

    # ESI Rule 50: someone whose wages rise above the ceiling PART WAY THROUGH a
    # contribution period stays in the scheme until that period ends. Answering
    # that needs the payroll history, which _compute_slip cannot see — so it is
    # resolved once here, for the whole run, and passed in.
    #
    # "Was this member contributing earlier in THIS period?" is read off the
    # slips already posted for the same period rather than inferred from their
    # current wage, because the current wage is exactly the thing that changed.
    esi_covered_earlier = _members_contributing_earlier_this_period(
        db, firm_id, client_id, month)

    # What each employee declared under §192, and what has already been withheld
    # from them this financial year. Both are read once for the whole run.
    declarations = _declarations_for_run(
        db, firm_id, client_id, fy)
    tds_ytd = _tds_already_deducted_this_fy(
        db, firm_id, client_id, month, fy)
    # What each employee furnished of salary from another employer in the year
    # (s.192(2), Form 12B; s.392(4) of the 2025 Act, Form 122), for this month.
    other_reported, other_unread = _other_employer_reported(db, firm_id, client_id, month, fy)
    # The year's §17(2) valuations, which §192 estimates on and which nothing
    # but the 24Q Annexure II builder had ever read (PAY-07).
    perquisites = _perquisites_for_run(db, firm_id, client_id, fy)

    # The pay in force this month, and any advance being recovered from it.
    revisions = _salary_in_force(db, firm_id, client_id, month)
    loan_due = _loan_instalments_for_run(db, firm_id, client_id)

    # Statutory deductions this run did NOT compute because the state's rules are
    # not modelled. Collected per employee and returned with the run: a zero PT
    # for Delhi and a zero PT for Gujarat are the same number meaning opposite
    # things, and only one of them is a liability nobody has settled.
    statutory_gaps: list[str] = []
    if other_unread:
        statutory_gaps.append(
            f"The records of salary from another employer could not be read, so the {month} tax of every employee was worked on "
            f"this employer's salary alone. Recompute the run before releasing it.")
    voluntary_chosen, voluntary_unread = _voluntary_pf_chosen(db, firm_id, client_id, month)
    if voluntary_unread:
        statutory_gaps.append(f"The voluntary provident fund contributions recorded for the client could not be read, so none was deducted for {month}. "
                              "Recompute the run before releasing it.")

    # The firm's own reading of the state PT notifications (migration 327), read
    # ONCE for the whole run rather than per employee — a 200-employee run in
    # three states is one query, and the slabs cannot change mid-run. `pt_on` is
    # the payroll MONTH's end, not today: a run for an earlier month computes at
    # the figures that applied to it.
    firm_pt_slabs = _read_firm_pt_slabs(db, firm_id)
    pt_on = date.fromisoformat(month_end_date(month))
    pt_covered = _states_the_firm_covers(firm_pt_slabs, pt_on)
    # Recorded against a state the code models: reported, never applied. One
    # typo must not replace a table verified against the state Act for every
    # client of this firm.
    statutory_gaps.extend(firm_rates.slabs_recorded_against_a_modelled_state(
        firm_pt_slabs, _PT_MODELLED_STATES))
    statutory_gaps.extend(firm_rates.slabs_of_a_tax_that_ended(firm_pt_slabs, pt_on))
    # The income-tax rates §192 is withheld at, when the registry has not
    # confirmed them for this year. Once per run: it is a fact about the year.
    statutory_gaps.extend(_withholding_rate_gap(fy))
    # The contribution rates, when the year is not one the registry holds (POST-A-732): named, never silently another year's.
    statutory_gaps.extend(_contribution_rate_gap(fy))
    # A member whose 58th (or, deferring, 60th) birthday falls in this wage month: the month's pension share is not settled by any text.
    statutory_gaps.extend(_pension_age_gaps(emps, month))
    # An employee whose three years of rule 19(2) ESI relief have just ended: a longer period is not held (POST-A-746).
    statutory_gaps.extend(_esi_disability_gaps(emps, month))
    # Employees for whom NOBODY entered attendance this month. Reported with
    # the run, never silently defaulted — see _attendance_gap.
    attendance_gaps: list[str] = []

    # ONE query for the whole roster, not one per employee. This read used to
    # sit inside the loop, so a 200-employee run made 200 sequential round
    # trips to Mumbai for rows totalling a few kilobytes.
    #
    # Through _attendance_for so the run and the attendance screen read the
    # same shape, and so the firm filter lives in one place. The employee ids
    # are already firm-scoped, but the service-role key bypasses RLS and
    # CLAUDE.md is explicit that the app-layer firm filter is the primary
    # isolation control rather than an optimisation — this query omitted it.
    attendance_by_emp = _attendance_for(
        db, firm_id, [e["id"] for e in emps], y, m)

    # One-time and variable earnings for the month (migration 331), also one
    # query for the whole run.
    one_time_by_emp = _one_time_for(db, firm_id, client_id, month, declarations)
    client_pf = _client_pf(db, firm_id, client_id)
    chennai = greater_chennai_tax_service.positions(db, firm_id=firm_id, client_id=client_id, month=month, employees=emps)
    pt_so_far = yearly_professional_tax_service.so_far(db, firm_id=firm_id, client_id=client_id, month=month, employees=emps)
    lwf_recorded = lwf_service.registrations(db, firm_id, client_id)

    for emp in emps:
        # None means NOT ENTERED, and that is now recorded on the slip rather
        # than being indistinguishable from a confirmed full month.
        attendance = attendance_by_emp.get(str(emp["id"]))

        # A revision in force REPLACES the master's components for this month.
        # Through the shared merge, so the projection on the Statutory
        # Deductions screen cannot describe a different employee from the one
        # this run pays.
        emp = _pay_in_force(emp, revisions)

        slip = _compute_slip(emp, attendance, fy=fy, pt_month=m,
                             esi_covered_at_period_start=emp["id"] in esi_covered_earlier,
                             declaration=declarations.get(emp["id"]),
                             tds_already_deducted_paise=tds_ytd.get(emp["id"], (0, 0, 0))[0],
                             months_already_paid=tds_ytd.get(emp["id"], (0, 0, 0))[1],
                             gross_already_paid_paise=tds_ytd.get(emp["id"], (0, 0, 0))[2],
                             months_employed_in_fy=_months_employed_in_fy(
                                 emp.get("joining_date"), fy),
                             loan_instalment_paise=loan_due.get(emp["id"], 0),
                             firm_pt_slabs=firm_pt_slabs, pt_on=pt_on,
                             perquisites_paise=perquisites.get(emp["id"], 0),
                             one_time=one_time_by_emp.get(str(emp["id"])),
                             client_pf=client_pf,
                             other_employer=other_reported.get(str(emp["id"])),
                             chennai=chennai.get(str(emp["id"])), pt_so_far=pt_so_far.get(str(emp["id"])))
        # The State's Labour Welfare Fund, before the voluntary provident fund: that one is taken only out of what the law's own deductions leave.
        # The client's own deductions come between the two: a voluntary contribution is taken from what the deductions of section 18(2) leave (para 19(1)).
        slip = _with_own_deductions(_with_the_fund(slip, emp, year=y, month=m, recorded=lwf_recorded, gaps=statutory_gaps), emp, month, statutory_gaps)
        slip, voluntary_said = _with_voluntary_pf(slip, voluntary_chosen.get(str(emp["id"])), who=emp.get("name") or "An employee", month=month,
                                                  fy=fy, pf_applicable=bool(emp.get("pf_applicable")), reduced=client_pf.reduced)
        statutory_gaps.extend(voluntary_said)
        statutory_gaps.extend(_statutory_gaps(emp, pt_covered, pt_on, fund=lwf_recorded.acts))
        statutory_gaps.extend(
            _age_gap(emp, declarations.get(emp["id"]), fy))
        statutory_gaps.extend(_opening_position_gap(emp, month, fy, tds_ytd))
        statutory_gaps.extend(_esi_one_off_gap(emp, slip, emp["id"] in esi_covered_earlier, fy))
        statutory_gaps.extend(_esi_higher_limit_gap(emp, slip, emp["id"] in esi_covered_earlier, fy, m))
        attendance_gaps.extend(_attendance_gap(emp, attendance is not None))
        # The cost centre is the one they worked in that month: a move later changes no month before it (POST-A-965).
        slip.update(run_id=run_id, employee_id=emp["id"], cost_centre_id=emp.get("cost_centre_id"), attendance_entered=attendance is not None)

        slips.append(slip)
        totals["gross"] += slip["gross_paise"]
        totals["net"]   += slip["net_paise"]
        totals["pf"]    += slip["pf_employee_paise"] + slip["pf_employer_paise"]
        # EDLI and the administrative charge are EMPLOYER costs outside the 12%,
        # deducted from nobody and remitted on the same challan. They were
        # computed, stored on the slip and shown on the statutory card, and they
        # never reached the ledger — see migration 329.
        totals["edli"]  += int(slip.get("edli_paise") or 0)
        totals["admin"] += int(slip.get("pf_admin_paise") or 0)
        totals["esi"]   += slip["esi_employee_paise"] + slip["esi_employer_paise"]
        totals["pt"]    += slip["pt_paise"]
        totals["tds"]   += slip["tds_paise"]
        totals["loan_recovery"] += slip.get("loan_recovery_paise", 0)
        totals["one_time"] += slip.get("one_time_earnings_paise", 0)

    by_id = {str(e["id"]): e for e in emps}
    statutory_gaps.extend(_built_in_pt_gaps(slips, by_id, pt_on) + greater_chennai_tax_service.gaps(chennai, emps, slips, month)
                          + yearly_professional_tax_service.gaps(pt_so_far, emps, slips, fy))
    statutory_gaps.extend(lwf_domain.gaps(emps, year=y, month=m, registrations=lwf_recorded))
    statutory_gaps.extend(_wage_ceiling_gap(slips, by_id, month) + _employer_nps_gaps(slips, by_id, month, fy, declarations))
    statutory_gaps.extend(_half_test_gap(slips, {str(e["id"]): e.get("name") for e in emps}, client_pf.employer_pf_counted))
    statutory_gaps.extend(contribution_rate.gaps(slips, month, fy, client_pf.reduced))
    statutory_gaps.extend(_other_employer_gaps(slips, {str(e["id"]): e.get("name") for e in emps}, month, fy, other_reported))

    # THE HEADER ROW IS THE CALLER'S, so a failure here simply propagates.
    # `create_run` deletes the run it just inserted — without that, a failed
    # slip insert strands an empty run whose (firm, client, month)
    # duplicate-guard then 409s every retry and permanently blocks that month.
    # `recompute_run` deliberately does NOT: the run already existed, and
    # leaving it with no slips is recoverable by recomputing again, while
    # deleting it would destroy a row a CA has been working on because one
    # round trip to Mumbai failed.
    if slips:
        db.table("payroll_slips").insert(slips).execute()

    # The ₹500-per-ESTABLISHMENT floor on the admin charge can only be settled
    # here: it is not per member, so summing payslips under-states it for every
    # small client. One rule, in domain/payroll/statutory.py, shared with
    # /statutory-position — which had the floor and was the only place that did.
    totals["admin"] = payroll_admin_charge(totals["admin"], fy)

    # Update run totals
    header = db.table("payroll_runs").update({
        "total_gross_paise": totals["gross"],
        "total_net_paise":   totals["net"],
        "total_pf_paise":    totals["pf"],
        "total_esi_paise":   totals["esi"],
        "total_pt_paise":    totals["pt"],
        "total_own_deductions_paise": sum(s["own_deductions_paise"] for s in slips),
        "total_lwf_paise":   sum(s["lwf_employee_paise"] + s["lwf_employer_paise"] for s in slips),
        "total_nps_paise":   sum(s["nps_employer_paise"] for s in slips),
        "total_tds_paise":   totals["tds"],
        "total_loan_recovery_paise": totals["loan_recovery"],
        "total_edli_paise":     totals["edli"],
        "total_pf_admin_paise": totals["admin"],
        # How much of this month's gross was NOT the recurring salary bill —
        # the single number that answers "why is this month bigger than last
        # month" before anybody opens a slip.
        "total_one_time_paise": totals["one_time"],
        "headcount":         len(emps),
    }).eq("id", run_id).in_("status", list(_PAYROLL_UNRELEASED)).execute()
    if not header.data:
        # POST-A-254. The run was released between the status check at the top of the request and this write. Its slips
        # have just been rebuilt under a journal that was posted from the old ones, so say so instead of reporting a
        # rebuild: the way back is to reverse the run (which posts the contra entry) and recompute the reopened run.
        raise HTTPException(
            status_code=409,
            detail="This payroll run was released while it was being rebuilt, so its totals were not updated. The "
                   "slips may no longer match the journal that was posted: reverse the run, then recompute it.")

    # States this run deducts professional tax in with no PTRC on file. Added
    # to statutory_gaps rather than a list of its own: it is the same kind of
    # fact — a deduction the employer cannot settle — and a screen with three
    # ideas of "incomplete" teaches nobody to read any of them.
    #
    # Reported once per STATE, not once per employee: the registration is a
    # fact about the employer there, and naming it forty times because forty
    # people work in Karnataka would bury every other gap. See
    # domain/payroll/identity.py::pt_registration_gaps.
    _, pt_registrations = _read_statutory_identity(db, firm_id, client_id)
    statutory_gaps.extend(identity_domain.pt_registration_gaps(
        _states_pt_is_deducted_in(emps, pt_covered), pt_registrations))

    # Returned WITH the run rather than logged: an omitted statutory deduction
    # that only appears in a log is an omitted statutory deduction.
    return {
        "totals": totals,
        "headcount": len(emps),
        "statutory_gaps": statutory_gaps,
        "attendance_gaps": attendance_gaps,
    }


@router.post("/runs")
def create_run(
    data: PayrollRunIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """
    Create a draft payroll run and compute slips for all active employees.
    Computation is deterministic from employee master + attendance.
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    client_id = data.client_id
    month     = data.month  # e.g. "2026-06"

    if not db:
        return api_response(True, {"id": "mock-run", "month": month, "status": "draft"})

    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], client_id)

    # Check for duplicate run
    existing = db.table("payroll_runs").select("id").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("month", month).execute()
    if existing.data:
        raise HTTPException(status_code=409, detail=f"Payroll run for {month} already exists")

    # task #229 audit finding: the SELECT above is a check-then-act race with
    # no backing DB constraint until migration 237 — two concurrent requests
    # for the same (firm, client, month) could both pass it and both insert a
    # run row. The UNIQUE index (migration 237) is the authoritative backstop
    # for the race this SELECT can't close; translate a concurrent collision
    # into the same friendly 409 instead of a raw 500, mirroring
    # routers/sales_invoices.py's identical duplicate-number guard.
    from services.numbering import is_unique_violation
    try:
        run_res = db.table("payroll_runs").insert({
            "firm_id":   current_user["firm_id"],
            "client_id": client_id,
            "month":     month,
            "status":    "draft",
        }).execute()
    except Exception as e:
        if is_unique_violation(e):
            raise HTTPException(status_code=409, detail=f"Payroll run for {month} already exists") from e
        raise
    run = (run_res.data or [{}])[0]
    run_id = run["id"]

    try:
        computed = _compute_and_store_slips(
            db, current_user["firm_id"], client_id, month, run_id)
    except Exception:
        # Atomicity: the header row went in first and PostgREST exposes no
        # multi-statement transaction, so a failure here would strand an empty
        # run whose (firm, client, month) duplicate-guard then 409s every retry,
        # permanently blocking that month. (The compensation used to sit around
        # the slip INSERT alone; it covers the whole computation now, which is
        # where it belonged — a fetch that fails strands the run just as badly.)
        db.table("payroll_runs").delete().eq("id", run_id).eq("firm_id", current_user["firm_id"]).execute()
        raise

    run["totals"] = computed["totals"]
    run["headcount"] = computed["headcount"]
    timeline_service.log(
        client_id, "work", "Payroll Run Created",
        f"Draft payroll run for {month} created with {computed['headcount']} employees",
        "info", firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"),
    )
    # Returned WITH the run rather than logged: an omitted statutory deduction
    # that only appears in a log is an omitted statutory deduction.
    return api_response(True, {**run,
                               "statutory_gaps": computed["statutory_gaps"],
                               "attendance_gaps": computed["attendance_gaps"]})



#: The statuses a run may still be rebuilt or thrown away in. NOT the inverse of
#: `_PAYROLL_RELEASED`: the two lists answer different questions — that one says
#: which runs COUNT (for the FY TDS aggregate and the ESI period test), this one
#: says which have not yet paid anybody or posted anything — and writing either
#: as `not the other` would make a fifth status silently join both.
from domain.payroll.run_status import (  # noqa: E402
    PAYROLL_UNRELEASED as _PAYROLL_UNRELEASED,
)


def _assert_run_is_unreleased(db, run_id: str, firm_id: str, verb: str) -> dict:
    """The run row, or a 409 naming what has already happened to it (PAY-21).

    A finalised run has posted a journal, registered its §192 TDS and recorded
    its loan recoveries; a paid one has also disbursed. Rebuilding or deleting
    either would leave the ledger describing slips that no longer exist, so both
    are refused and `POST /runs/{run_id}/reverse` is named instead — that path
    exists, posts the reversal and puts the loans back.
    """
    rows = (db.table("payroll_runs").select("id, client_id, month, status")
            .eq("id", run_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    run = rows[0]
    status = str(run.get("status") or "")
    if status not in _PAYROLL_UNRELEASED:
        raise HTTPException(
            status_code=409,
            detail=(f"This run is {status}, so it cannot be {verb}. A finalised run has "
                    "posted its journal and registered the tax deducted from its salaries; reverse it first "
                    "(the reversal posts the contra entry and puts any loan recovery "
                    "back), then recompute or delete the reopened run."))
    return run


@router.post("/runs/{run_id}/recompute")
def recompute_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Rebuild every slip in a draft run from the master data as it stands now.

    WHAT THIS EXISTS FOR (PAY-21). A run computed before the attendance was
    entered, or before a salary revision was recorded, or while an employee was
    still missing from the roster, could not be fixed at all: creating the month
    again 409s on migration 237's unique index, there was no delete, and
    reversing a finalised run reopened it at `review` with the SAME slips — so
    re-finalising posted the identical wrong figures. The only escape was a
    direct edit against the database.

    IT IS THE CREATE PATH, NOT A SECOND ONE. `_compute_and_store_slips` is the
    same function `create_run` calls, so a recomputed month cannot differ from a
    month created today on the same inputs.

    NOTHING IS UNWOUND, BECAUSE A DRAFT DID NOTHING. No journal was posted, no
    TDS was registered and no loan recovery was recorded — all three happen at
    FINALISE. The slips are deleted and rebuilt; the run row, its id and its
    month stay, so anything already pointing at the run still does.

    # CA REVIEW REQUIRED — the rebuilt figures are a draft, exactly as the
    # first computation was.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": run_id, "status": "draft", "recomputed": True})

    _assert_run_scope(db, current_user, run_id)
    firm_id = current_user["firm_id"]
    run = _assert_run_is_unreleased(db, run_id, firm_id, "recomputed")
    client_id, month = run["client_id"], run["month"]

    # The status read above told this request what it saw, not what is true by now (POST-A-254). Hold it with one
    # conditional UPDATE that only a run still in the status we saw satisfies, BEFORE the slips are deleted: a release
    # that landed in between would otherwise lose its slips to this request. A release can still land after this and
    # before the totals are written; that is caught there and said.
    if not (db.table("payroll_runs").update({"status": run["status"]})
            .eq("id", run_id).eq("firm_id", firm_id).eq("status", run["status"]).execute().data):
        raise HTTPException(
            status_code=409,
            detail="This payroll run changed while it was being recomputed, so nothing was rebuilt. Reload and try "
                   "again.")

    # The slips go first and the run keeps its header. If the computation below
    # fails the run is left with none, which is recoverable by recomputing
    # again — deliberately NOT the create path's compensating delete, which
    # would destroy a row the CA has been working on because one round trip to
    # Mumbai failed.
    db.table("payroll_slips").delete().eq("run_id", run_id).execute()

    computed = _compute_and_store_slips(db, firm_id, client_id, month, run_id)

    from services.audit_service import log_event
    log_event(firm_id, "payroll_run", run_id, "update",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              metadata={"what": "recompute", "month": month,
                        "headcount": computed["headcount"]})
    timeline_service.log(
        client_id, "work", "Payroll Run Recomputed",
        f"Payroll run for {month} rebuilt from current master data "
        f"({computed['headcount']} employees)",
        "info", firm_id=firm_id,
        entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {**run, "totals": computed["totals"],
                               "headcount": computed["headcount"],
                               "statutory_gaps": computed["statutory_gaps"],
                               "attendance_gaps": computed["attendance_gaps"]})


@router.delete("/runs/{run_id}")
def delete_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Throw away a draft run — the month becomes creatable again (PAY-21).

    The other half of recompute, and it is not the same thing: recompute keeps
    the month and rebuilds it, while this is for a run that should not exist at
    all — created against the wrong client, or for a month the engagement had
    not started. Without it, migration 237's unique index makes that month
    permanently uncreatable.

    THE CHILDREN CASCADE. `payroll_slips`, the release-override row (migration
    328) and any loan-recovery rows (367) are `ON DELETE CASCADE` on `run_id`,
    and the ECR and remittance tables are `ON DELETE SET NULL` — so nothing is
    orphaned and nothing that survives points at a run that is gone. A draft has
    none of the last three anyway; they are named because the guarantee is the
    schema's, not this function's.

    Refused on anything released, for the reason `_assert_run_is_unreleased`
    gives.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": run_id, "deleted": True})

    _assert_run_scope(db, current_user, run_id)
    firm_id = current_user["firm_id"]
    run = _assert_run_is_unreleased(db, run_id, firm_id, "deleted")
    client_id, month = run["client_id"], run["month"]

    # WHAT IT WAS, read BEFORE the row goes (the slips cascade with it). A delete that logs only an id
    # leaves an audit trail nobody can read afterwards — the same reason a
    # journal deletion writes the whole entry and its lines (migration 275).
    slips = (db.table("payroll_slips").select("employee_id, gross_paise, net_paise")
             .eq("run_id", run_id).execute().data) or []

    # CONDITIONAL ON STILL BEING A DRAFT (POST-A-254). The status was read by `_assert_run_is_unreleased` and a release
    # can land before this DELETE; an unconditional delete would then remove a finalized run whose journal is posted,
    # and the cascade takes its slips and its transition log with it. Only a delete that removed a row is logged, so the
    # edit log never says a run was deleted when it was not.
    removed = (db.table("payroll_runs").delete().eq("id", run_id).eq("firm_id", firm_id)
               .in_("status", list(_PAYROLL_UNRELEASED)).execute())
    if not removed.data:
        raise HTTPException(
            status_code=409,
            detail="This payroll run was released while it was being deleted, so it was not deleted. A released run "
                   "has posted its journal: reverse it first, then delete the reopened run.")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_run", run_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data={"month": month, "client_id": client_id,
                        "status": run.get("status"),
                        "slip_count": len(slips),
                        "total_gross_paise": sum(int(x.get("gross_paise") or 0) for x in slips),
                        "total_net_paise": sum(int(x.get("net_paise") or 0) for x in slips)})

    timeline_service.log(
        client_id, "work", "Payroll Run Deleted",
        f"Draft payroll run for {month} deleted ({len(slips)} slips)",
        "warning", firm_id=firm_id,
        entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {"id": run_id, "month": month, "deleted": True,
                               "slip_count": len(slips)})


def _parse_timestamp(value) -> Optional[datetime]:
    """A PostgREST timestamptz string as an aware `datetime`, or None.

    apex-payroll-yearend-04 (code half). Comparing two ISO strings lexically
    (as services/reconciliation_service.py does elsewhere) is only safe when
    both carry the same fractional-second precision, which `entered_at` and
    `created_at` do not promise to — so these are parsed rather than compared
    as text. `str(...)` first because a bare `datetime` can already reach here
    from mock mode's in-memory rows.
    """
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        # Not a timestamp. A timestamptz column always reads back as ISO text, so a stored instant never lands here: this is an absent value or a
        # hand-built one, and None says there is no instant.
        return None


def _stamp_attendance_staleness(db, run: dict, slips: list[dict]) -> None:
    """Marks each slip `attendance_changed_since_compute` (apex-payroll-
    yearend-04, the code half of FA-04's naming — a payroll month, not a
    depreciation one). A slip's earnings were computed off `attendance` as it
    stood at the moment the run was (re)computed; a CA correcting an
    employee's days afterwards leaves that slip silently wrong, with nothing
    on the Register tab to say so until somebody notices the figures do not
    match what was entered.

    ONLY ASKED PRE-FINALISATION. `_PAYROLL_UNRELEASED` (draft, review) is the
    only state `POST .../recompute` accepts — PAY-04/PAY-21, migration 251 —
    so the flag would name a staleness a finalised or paid run has no action
    for. Every slip on a released run reads False.

    `attendance.entered_at` is the fact of when a row was entered or last
    amended (migration 326); a row written before that migration carries no
    author or entered_at and falls back to `created_at`, the row's own
    insertion time. Compared against the SLIP's own `created_at` — fresh on
    every compute and recompute, since `_compute_and_store_slips` deletes and
    re-inserts every slip — rather than `payroll_runs.generated_at`, which
    nothing in this router ever updates on a recompute and so is stale from
    the moment a draft is rebuilt even once.
    """
    for s in slips:
        s["attendance_changed_since_compute"] = False
    if run.get("status") not in _PAYROLL_UNRELEASED:
        return

    month_str = str(run.get("month") or "")
    try:
        year, month = int(month_str[:4]), int(month_str[5:7])
    except (ValueError, IndexError):
        # The run's month cannot be read: every slip keeps the False set above (no staleness is claimed).
        return

    emp_ids = [s.get("employee_id") for s in slips if s.get("employee_id")]
    if not emp_ids:
        return

    rows = (db.table("attendance").select("employee_id, entered_at, created_at")
            .eq("year", year).eq("month", month)
            .in_("employee_id", emp_ids).execute().data) or []
    touched_at: dict[str, datetime] = {}
    for r in rows:
        eid = r.get("employee_id")
        stamp = _parse_timestamp(r.get("entered_at")) or _parse_timestamp(r.get("created_at"))
        if eid and stamp:
            touched_at[eid] = stamp

    for s in slips:
        eid = s.get("employee_id")
        slip_created = _parse_timestamp(s.get("created_at"))
        attendance_stamp = touched_at.get(eid) if eid else None
        s["attendance_changed_since_compute"] = bool(
            slip_created and attendance_stamp and attendance_stamp > slip_created)


@router.get("/runs/{run_id}/slips")
def get_run_slips(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """R2.10 fix: payroll_slips has no firm_id column (migrations 014/093 —
    it's tenant-scoped transitively via run_id -> payroll_runs.firm_id, same
    as the RLS policy). The previous .eq("firm_id", ...) filter directly on
    payroll_slips referenced a column that doesn't exist, which PostgREST
    rejects outright against a real (non-mock) database — this endpoint
    could never return data in production. Fixed to verify the run belongs
    to the caller's firm first (like salary_register below), then query
    slips by run_id alone."""
    run_client = _assert_run_scope(_db(), current_user, run_id)
    db = _db()
    if not db:
        return api_response(True, [])
    run = db.table("payroll_runs").select("id, month, status").eq("id", run_id).eq("firm_id", current_user["firm_id"]).execute()
    if not run.data:
        raise HTTPException(status_code=404, detail=f"Payroll run {run_id} not found")
    slips = db.table("payroll_slips").select("*, payroll_employees(name, pan, designation, department)").eq("run_id", run_id).execute()
    rows = slips.data or []
    # apex-payroll-yearend-04 (code half): a draft's attendance can be entered
    # or corrected AFTER the slip was generated, and nothing said so.
    _stamp_attendance_staleness(db, run.data[0], rows)
    if rows:
        personal_data_access.record(current_user, kind="payroll", what=f"the salary slips of the {run.data[0].get('month')} run",
                                    route="/api/payroll/runs/{run_id}/slips", client_id=run_client,
                                    record_type="payroll_run", record_id=run_id)
    return api_response(True, rows)


@router.get("/runs/summary")
def get_run_summaries(
    client_id: Optional[str] = Query(None),
    financial_year: OptionalFYLabel = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The statutory table's five figures per RUN, in one call.

    What this replaced was one `GET /runs/{id}/slips` PER RUN, issued
    concurrently on mount for a tab that is not the default, each returning
    every column of every payslip in the run — to render a count, a gross, a
    TDS and two member counts. CLAUDE.md's reporting rule: what crosses the
    wire is the size of the ANSWER, and the answer is one row per month.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"runs": []})

    def _runs():
        q = (db.table("payroll_runs")
             .select("id, client_id, month, status")
             .eq("firm_id", current_user["firm_id"]))
        if client_id:
            q = q.eq("client_id", client_id)
        if financial_year:
            # payroll_runs has NO financial_year column — it carries `month`, and
            # the year is derived from it. April to March, so January to March
            # belong to the year that started the previous April.
            q = q.in_("month", payroll_report_service.months_of_fy(financial_year))
        return q

    # Paged (POST-A-535): with no client and no year named this is every run the firm has, and one request answers at
    # most a thousand rows, so the oldest months dropped off the table with no word. The pager walks on `id`; the
    # newest-month-first order the table shows is put back here.
    runs = sorted(fetch_all(_runs, label="payroll.run_summaries", strict=True),
                  key=lambda r: (str(r.get("month") or ""), str(r.get("id") or "")), reverse=True)
    if not client_id:
        runs = _the_firms_clients_only(current_user, runs)

    summaries = payroll_report_service.run_summaries(
        db, current_user["firm_id"], [str(r["id"]) for r in runs])
    return api_response(True, {"runs": [
        {**r,
         "financial_year": payroll_report_service.fy_of_month(str(r.get("month") or "")),
         **summaries.get(str(r["id"]), {})}
        for r in runs]})


@router.get("/slips")
def get_slips(
    run_id: Optional[str] = Query(None),
    month: Annotated[OptionalMonthLabel, Query(description="YYYY-MM")] = None,
    employee_id: Optional[str] = Query(None),
    financial_year: OptionalFYLabel = None,
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Payslips for ONE run, ONE month, or ONE employee — never a whole firm.

    The refusal is the point. Every screen that shows payslips shows a slice,
    and both firm-level screens asked for the entire history because nothing
    stopped them; an endpoint that will hand over the whole table is one the
    next screen will ask. See services/payroll_report_service.assert_narrowed.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    try:
        payroll_report_service.assert_narrowed(run_id, month, employee_id)
    except payroll_report_service.PayrollReportRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    db = _db()
    if not db:
        return api_response(True, {"slips": []})

    # The runs this request may see, resolved FIRST: payroll_slips has no
    # firm_id (migrations 014/093 — it is tenant-scoped transitively through
    # run_id), so filtering it directly on the firm names a column that does
    # not exist and PostgREST rejects it outright.
    rq = (db.table("payroll_runs").select("id, client_id, month")
          .eq("firm_id", current_user["firm_id"]))
    if run_id:
        rq = rq.eq("id", run_id)
    if month:
        rq = rq.eq("month", month)
    if financial_year:
        # Derived from `month` — see get_run_summaries above.
        rq = rq.in_("month", payroll_report_service.months_of_fy(financial_year))
    if client_id:
        rq = rq.eq("client_id", client_id)
    runs = rq.execute().data or []
    if not client_id:
        runs = _the_firms_clients_only(current_user, runs)
    if not runs:
        return api_response(True, {"slips": [], "runs": []})

    sq = (db.table("payroll_slips")
          .select("*, payroll_employees(name, pan, designation, department)")
          .in_("run_id", [str(r["id"]) for r in runs]))
    if employee_id:
        sq = sq.eq("employee_id", employee_id)
    slips = sq.execute().data or []
    run_client = {str(r["id"]): r.get("client_id") for r in runs}
    personal_data_access.record_for_clients(current_user, (run_client.get(str(x.get("run_id"))) for x in slips), kind="payroll",
                                            what="salary slips" + (" of one employee" if employee_id else ""),
                                            route="/api/payroll/slips", record_type="payroll_slips")
    return api_response(True, {"slips": slips, "runs": runs})


@router.get("/reports/year-end")
def get_year_end_summary(
    financial_year: Annotated[FYLabel, Query()],
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """One row per EMPLOYEE for a financial year, plus the years on file.

    An aggregate rather than a narrowed slip read, and the distinction is the
    point: a run's payslips or a month's are a row set the same size as the
    table they render, so fetching the rows IS fetching the answer. A firm's
    whole financial year is not — a hundred employees over twelve months is
    1,200 payslips to render a hundred rows.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"rows": [], "financial_years": []})
    if client_id:
        assert_practice_payroll_is_the_partners(client_id, current_user)

    # WITH NO CLIENT NAMED THIS IS A LIST ACROSS CLIENTS, AND IT WAS NOT NARROWED AT ALL (found by the review of
    # POST-A-532): the service reads every run of the firm through the privileged client, so a Manager assigned to
    # nothing read the name, PAN, gross, net and TDS of every employee of every client. The runs are narrowed here, in
    # the handler where the scope audit reads it, to the caller's clients and without the practice's own staff (G2).
    def _runs_in_reach(runs: list[dict]) -> list[dict]:
        return runs if client_id else _the_firms_clients_only(current_user, runs)

    rows = payroll_report_service.employee_year_totals(
        db, current_user["firm_id"], financial_year, client_id, narrow=_runs_in_reach)
    if rows:
        # Who read whose year is kept (POST-B-008); the rows carry no client, so across clients the clients are read off the
        # year's runs in the caller's reach.
        clients = [client_id] if client_id else [r.get("client_id") for r in _runs_in_reach(fetch_all(
            lambda: db.table("payroll_runs").select("id, client_id").eq("firm_id", current_user["firm_id"])
            .in_("month", payroll_report_service.months_of_fy(financial_year)), "id", label="payroll_runs"))]
        personal_data_access.record_for_clients(current_user, clients, kind="payroll",
                                                what=f"every employee's pay for {financial_year}",
                                                route="/api/payroll/reports/year-end", record_type="payroll_year")
    return api_response(True, {
        "rows": rows,
        "financial_years": payroll_report_service.financial_years(
            db, current_user["firm_id"], narrow=_runs_in_reach),
    })


@router.get("/salary-slips/{slip_id}/pdf")
def download_salary_slip_pdf(
    slip_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """
    Render and download a salary slip (payslip) PDF.

    Shows firm/employer header, employee name + PAN, pay period, an earnings
    table, a deductions table (PF/ESI/PT/TDS), gross & net pay, and a footer.
    All rupee amounts are formatted from integer paise — no float arithmetic.
    Firm-scoped: the slip's payroll run must belong to the caller's firm.
    """
    slip_client = _assert_slip_scope(_db(), current_user, slip_id)
    from fastapi.responses import Response
    from services.payslip_pdf_service import get_payslip_pdf

    if not _db():
        raise HTTPException(status_code=503, detail="Payslip PDF unavailable in mock mode")

    try:
        pdf_bytes, filename = get_payslip_pdf(slip_id, current_user.get("firm_id"))
    except ValueError as e:
        # `str(e)`, not a fixed sentence. The service raises "Salary slip not
        # found" itself when the slip is genuinely missing, but it also refuses
        # when the RUN carries no client — because a payslip whose employer is
        # unknown would go out headed with the CA firm's name (PAY-03). Mapping
        # both to "not found" told the CA the slip does not exist when it does,
        # and hid the one thing they could act on. The runs ZIP route below has
        # always done this correctly; this one had not.
        raise HTTPException(status_code=404, detail=str(e)) from e
    except PermissionError as _cause:
        raise HTTPException(status_code=403, detail="Access denied") from _cause

    personal_data_access.record(current_user, kind="payroll", what="a salary slip (PDF)",
                                route="/api/payroll/salary-slips/{slip_id}/pdf", client_id=slip_client,
                                record_type="payroll_slip", record_id=slip_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/payslips.zip")
def download_run_payslips(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Every payslip in one run, as a zip. The month-end pack, in one action.

    The single-slip endpoint above is unchanged and still right for one
    employee asking for theirs. This is for the CA who has thirty and was
    clicking thirty times — and getting thirty files called
    `payslip-2026-08.pdf`, because that endpoint's filename carries the month
    and not the person.

    A SLIP THAT WILL NOT RENDER IS NAMED, NOT SKIPPED. The zip still contains
    the ones that worked — twenty-nine payslips are worth having — but the
    names of the ones that did not come back on a header rather than vanishing,
    because a zip quietly one file short is a trap nobody counts their way out
    of.
    """
    zip_client = _assert_run_scope(_db(), current_user, run_id)
    from fastapi.responses import Response
    from services.payslip_pdf_service import build_run_payslip_zip

    if not _db():
        raise HTTPException(status_code=503, detail="Payslip PDFs unavailable in mock mode")

    try:
        blob, filename, problems = build_run_payslip_zip(run_id, current_user.get("firm_id"))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except PermissionError as _cause:
        raise HTTPException(status_code=403, detail="Access denied") from _cause

    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if problems:
        # A header, because the body is a zip and cannot carry a message. The
        # frontend reads it and says which employees are missing from the file.
        headers["X-Payslip-Problems"] = "; ".join(problems)[:900]
    personal_data_access.record(current_user, kind="payroll", what="every salary slip of a run (ZIP)",
                                route="/api/payroll/runs/{run_id}/payslips.zip", client_id=zip_client,
                                record_type="payroll_run", record_id=run_id)
    return Response(content=blob, media_type="application/zip", headers=headers)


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
    return ceiling_change.gaps(slips, by_id, _fy_for_month(month), m)


# ── The defensible release ───────────────────────────────────────────────────
# Migration 328. create_run returns two lists of things it could not establish —
# statutory_gaps and attendance_gaps — and both were advice. Nothing stopped a
# run being FINALISED with them outstanding, and finalising posts a real,
# immutable general-ledger journal: the warnings stopped being advice at exactly
# the moment nothing was enforcing them.

#: Matches the CHECK in migration 328. A floor under "ok", "-" and ".", which is
#: what a required free-text field collects when nothing asks for more.
_OVERRIDE_REASON_MIN = 20


def _release_gaps(db, firm_id: str, run: dict) -> list[str]:
    """What this run still cannot establish, RECOMPUTED now.

    Not read from the draft. A CA who records the missing state slabs
    (migration 327) or enters the missing attendance (326) between drafting and
    finalising has genuinely closed the gap, and a stored list would still be
    refusing — which teaches people that the block is noise.

    Reads the same things create_run does, once each for the whole run: the
    roster, the firm's PT slabs, the client's PT registrations and the slips.
    """
    if not db:
        return []
    client_id = run.get("client_id")
    month = str(run.get("month") or "")

    emps = (db.table("payroll_employees")
            .select("id, name, joining_date, pt_applicable, pt_state, pt_local_body, pt_half_yearly_income_paise, pt_half_yearly_income_fy, "
                    "pf_applicable, eps_eligible, date_of_birth, eps_deferred_to_60, "
                    "esi_applicable, esi_disability_relief_from, person_with_disability, lwf_left_out_as")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "active").execute().data) or []

    firm_pt_slabs = _read_firm_pt_slabs(db, firm_id)
    try:
        on = date.fromisoformat(month_end_date(month))
    except (ValueError, AttributeError):
        # An unparseable month cannot be dated, so no firm slab can be judged in
        # force. Falling back to today reports MORE gaps, not fewer, which is
        # the safe direction: the other one releases silently.
        on = ist_today()
    covered = _states_the_firm_covers(firm_pt_slabs, on)

    gaps: list[str] = []
    gaps.extend(firm_rates.slabs_recorded_against_a_modelled_state(
        firm_pt_slabs, _PT_MODELLED_STATES))
    gaps.extend(firm_rates.slabs_of_a_tax_that_ended(firm_pt_slabs, on))
    # The FY of the payroll period, not today's — the same date the run was
    # computed against, so the gap a CA saw on the draft is the gap asked again.
    gaps.extend(_withholding_rate_gap(current_fy(on)))
    gaps.extend(_contribution_rate_gap(current_fy(on)))
    gaps.extend(_pension_age_gaps(emps, month))
    gaps.extend(_esi_disability_gaps(emps, month))
    gaps.extend(identity_domain.pt_registration_gaps(
        _states_pt_is_deducted_in(emps, covered), _read_statutory_identity(db, firm_id, client_id)[1]))
    fund = lwf_service.registrations(db, firm_id, client_id)
    for emp in emps:
        gaps.extend(_statutory_gaps(emp, covered, on, fund=fund.acts))

    # Attendance is read off the SLIPS, not off public.attendance: the slip
    # records what was true when it was computed (migration 324), and an
    # attendance row added afterwards did not go into the figures being
    # released. NULL predates migration 324 and is genuinely unknown, so it is
    # reported rather than assumed in either direction.
    slips = (db.table("payroll_slips").select("employee_id, gross_paise, perquisites_in_tds_estimate_paise, "
                                              "pf_employee_paise, pf_voluntary_paise, pf_on_actual_wages, one_time_pf_wages_paise, "
                                              "pt_paise, tds_paise, loan_recovery_paise, working_days, lop_days, net_paise, lwf_employee_paise, lwf_employer_paise, "
                                              "attendance_entered, esi_employee_paise, pf_wages_paise, "
                                              "pf_wages_rule_applied, one_time_esi_wages_paise, "
                                              "pf_wages_employer_pf_counted, pf_wages_other_reading_paise, "
                                              "tds_with_other_employer_paise, tds_on_own_salary_alone_paise, "
                                              "own_heads, own_deductions_paise, esi_wages_paise, one_time_earnings_paise, one_time_lines, "
                                              "basic_paise, da_paise, pf_employer_paise, nps_employer_paise")
             .eq("run_id", run.get("id")).execute().data) or []
    by_id = {str(e["id"]): e for e in emps}
    client_pf = _client_pf(db, firm_id, client_id)
    gaps.extend(_built_in_pt_gaps(slips, by_id, on))
    gaps.extend(greater_chennai_tax_service.gaps(greater_chennai_tax_service.positions(
        db, firm_id=firm_id, client_id=client_id, month=month, employees=emps), emps, slips, month))
    gaps.extend(yearly_professional_tax_service.gaps(yearly_professional_tax_service.so_far(
        db, firm_id=firm_id, client_id=client_id, month=month, employees=emps), emps, slips, _fy_for_month(month)))
    gaps.extend(lwf_domain.gaps(emps, year=on.year, month=on.month, registrations=fund))
    gaps.extend(lwf_domain.stored_gaps(slips, by_id, year=on.year, month=on.month, registrations=fund))
    gaps.extend(_wage_ceiling_gap(slips, by_id, month))
    gaps.extend(_half_test_gap(slips, {i: e.get("name") for i, e in by_id.items()}, client_pf.employer_pf_counted))
    gaps.extend(contribution_rate.gaps(slips, month, _fy_for_month(month) or "", client_pf.reduced))
    # Salary reported from another employer, read NOW and not through the draft's forgiving reader: a read that does not come
    # back raises, because the release door does not let a run through on a read it could not make.
    run_fy = current_fy(on)
    gaps.extend(_other_employer_gaps(
        slips, {i: e.get("name") for i, e in by_id.items()}, month, run_fy,
        other_employer_domain.reported_for(_other_employer_records(db, firm_id, client_id, run_fy), month)))
    gaps.extend(_voluntary_pf_gaps(slips, by_id, month, run_fy, voluntary_pf_service.in_force_for(db, firm_id, client_id, month),
                                   client_pf.reduced))
    held_now = pay_head_service.held_for(db, firm_id, client_id, month)
    pay_now = _salary_in_force(db, firm_id, client_id, month, strict=True) if held_now else {}
    gaps.extend(_own_head_gaps(slips, {i: _pay_in_force(e, pay_now) for i, e in by_id.items()}, month, held_now))
    gaps.extend(_claim_gaps(slips, by_id, month, _claim_rows_for(db, firm_id, client_id, month)))
    with_nps = {str(e["id"]): e for e in employer_nps_service.put_nps_on_all(db, firm_id, client_id, month, emps)}
    for slip in slips:
        gaps.extend(employer_nps.changed_since(slip, with_nps.get(str(slip.get("employee_id"))) or {}, month=month,
                                               who=(by_id.get(str(slip.get("employee_id"))) or {}).get("name") or "An employee"))
    gaps.extend(_employer_nps_gaps(slips, with_nps, month, run_fy, _declarations_for_run(db, firm_id, client_id, run_fy)))
    contributed_earlier = {str(i) for i in _members_contributing_earlier_this_period(db, firm_id, client_id, month)}
    for slip in slips:
        entered = slip.get("attendance_entered")
        emp = by_id.get(str(slip.get("employee_id")))
        who = (emp or {}).get("name") or slip.get("employee_id") or "employee"
        earlier = str(slip.get("employee_id")) in contributed_earlier
        gaps.extend(_esi_one_off_gap(emp or {"name": who}, slip, earlier, current_fy(on)))
        gaps.extend(_esi_higher_limit_gap(emp or {"name": who}, slip, earlier, current_fy(on), on.month))
        if entered is False:
            gaps.extend(_attendance_gap(emp or {"name": who}, False))
        elif entered is None:
            gaps.append(
                f"{who}: this slip predates the attendance record-keeping, so "
                f"whether anybody entered attendance for it cannot be "
                f"established. Recompute the run to find out — it rebuilds "
                f"every slip from the master data as it stands now.")
    return gaps


#: How long a disbursement claim holds the run before another request may take it over. A claim is released the moment the
#: posting fails or the run is marked paid, so this only matters when the process died between the claim and either of
#: them; it is longer than any posting takes and short enough that a Partner is not locked out of paying salaries.
_DISBURSEMENT_LEASE = timedelta(minutes=15)


def _claim_the_run_for_disbursement(db, firm_id: str, run_id: str) -> Optional[str]:
    """Take the lease on a finalized run. Returns the claim's own timestamp if THIS call changed a row, else None.

    Two attempts, each one atomic UPDATE: first the run nobody holds, then the run whose claim has lapsed. A second
    request that arrives while the first holds a live claim changes no row in either, which is the whole point. (One
    `or_()` filter would do it in a single call, but the column names would then sit in a string built at run time, where
    the columns-exist guard cannot read them.) The timestamp is returned because it is the claim's identity: the write
    that marks the run paid and the release are conditional on it, so a request whose lease lapsed and was taken over
    cannot finish, or release, the new holder's claim."""
    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.isoformat()
    lapsed = (now_utc - _DISBURSEMENT_LEASE).isoformat()

    def attempt():
        return (db.table("payroll_runs").update({"disbursement_claimed_at": stamp})
                .eq("id", run_id).eq("firm_id", firm_id).eq("status", "finalized"))

    if attempt().is_("disbursement_claimed_at", "null").execute().data:
        return stamp
    if attempt().lt("disbursement_claimed_at", lapsed).execute().data:
        return stamp
    return None


#: How long a reversal claim holds the run. Released the moment the reversal finishes or fails; this only matters when the
#: process died in the middle of it.
_REVERSAL_LEASE = timedelta(minutes=15)


def _claim_the_run_for_reversal(db, firm_id: str, run_id: str) -> Optional[str]:
    """Take the reversal lease on a released run (POST-A-254). Returns the claim's timestamp if THIS call changed a row.

    The same shape as `_claim_the_run_for_disbursement`, for the same reason: `reverse_entry` hands a second request the
    first one's reversal entry instead of refusing it, so two overlapping reversals both get past it and both go on to
    put the loans back. One conditional UPDATE per attempt (the run nobody holds, then the run whose claim lapsed), and
    only the request whose UPDATE changed a row reverses anything."""
    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.isoformat()
    lapsed = (now_utc - _REVERSAL_LEASE).isoformat()

    def attempt():
        return (db.table("payroll_runs").update({"reversal_claimed_at": stamp})
                .eq("id", run_id).eq("firm_id", firm_id).in_("status", ["finalized", "paid"]))

    if attempt().is_("reversal_claimed_at", "null").execute().data:
        return stamp
    if attempt().lt("reversal_claimed_at", lapsed).execute().data:
        return stamp
    return None


def _release_reversal_claim(db, firm_id: str, run_id: str, stamp: str) -> None:
    """Give the run back after a reversal that did not finish, if the claim is still THIS request's. Never raises."""
    try:
        (db.table("payroll_runs").update({"reversal_claimed_at": None})
           .eq("id", run_id).eq("firm_id", firm_id).eq("reversal_claimed_at", stamp).execute())
    except Exception:                                                       # noqa: BLE001
        _logger.exception("could not release the reversal claim on payroll run %s", run_id)


def _release_disbursement_claim(db, firm_id: str, run_id: str, stamp: str) -> None:
    """Give the run back after a posting that did not happen, if the claim is still THIS request's.
    Never raises: the lease expires on its own."""
    try:
        (db.table("payroll_runs").update({"disbursement_claimed_at": None})
           .eq("id", run_id).eq("firm_id", firm_id).eq("disbursement_claimed_at", stamp).execute())
    except Exception:                                                       # noqa: BLE001
        _logger.exception("could not release the disbursement claim on payroll run %s", run_id)


def _a_disbursement_entry_dated_otherwise(db, run: dict, payment_date: str) -> Optional[str]:
    """The date of a live disbursement entry already in the books for this run's month, if it is not `payment_date`.

    The journal kernel dedupes on (client, reference, ENTRY DATE), so a retry after a crash or a timeout that carries a
    different payment date than the first attempt is not seen as a repeat and would credit the bank a second time. An
    entry on the SAME date needs no check: the kernel hands that one back and the run is marked paid with it."""
    rows = (db.table("journal_entries").select("id, entry_date")
            .eq("firm_id", run["firm_id"]).eq("client_id", run["client_id"])
            .eq("reference_no", f"PAY-DISB-{run['month']}")
            .neq("is_reversed", True).is_("deleted_at", "null").execute().data) or []
    for row in rows:
        existing = str(row.get("entry_date") or "")[:10]
        if existing and existing != payment_date:
            return existing
    return None


def _undo_orphaned_disbursement(db, run: dict, journal_id: str, current_user: dict, stamp: str) -> str:
    """Deal with a disbursement entry whose run could not be marked paid. Never raises. Returns what happened:

      * "kept"   the entry may be another request's payment and is left alone: the run records THIS entry as its
                 payment already, or another request now holds the lease (this request's lapsed and was taken over) and
                 the kernel may have handed it the same entry, so reversing it could undo the payment that request is
                 about to record;
      * "undone" the entry was reversed (a reversal posts, so it is dated the Indian business day);
      * "failed" it could not be reversed, or the run could not be read to decide. The entry may still be in the books,
                 so this is logged at ERROR with its id and the caller says so on the screen."""
    try:
        now = (db.table("payroll_runs").select("status, disbursement_journal_entry_id, disbursement_claimed_at")
               .eq("id", run["id"]).eq("firm_id", run["firm_id"]).maybe_single().execute().data)
        if now and now.get("disbursement_journal_entry_id") == journal_id:
            return "kept"
        if now and now.get("status") == "finalized" and now.get("disbursement_claimed_at") not in (None, stamp):
            return "kept"
        from services.phase2_journal_service import phase2_journal_service
        phase2_journal_service.reverse_entry(
            db, run["firm_id"], journal_id, ist_today().isoformat(),
            narration=f"Reversal of payroll disbursement for {run['month']}: the run was reopened while it was posted",
            created_by=current_user.get("id"))
        return "undone"
    except Exception:                                                       # noqa: BLE001
        _logger.error("payroll run %s could not be marked paid and entry %s could NOT be reversed; reverse it by hand",
                      run.get("id"), journal_id, exc_info=True)
        return "failed"


def _log_transition(db, firm_id: str, run: dict, to_status: str,
                    actor_id: Optional[str], gaps: Optional[list] = None,
                    override_reason: Optional[str] = None) -> None:
    """Append one row to the transition log, and never let that break the move.

    Written AFTER the transition it records, and swallowed rather than raised:
    a run that finalised and posted its journal HAS finalised, and reporting a
    500 at that point would invite a re-finalisation — the one thing the
    immutability guards exist to prevent.
    """
    if not db:
        return
    try:
        db.table("payroll_run_transitions").insert({
            "firm_id": firm_id,
            "run_id": run.get("id"),
            "from_status": run.get("status"),
            "to_status": to_status,
            "gaps": gaps or [],
            "override_reason": (override_reason or "").strip() or None,
            "actor_id": actor_id,
        }).execute()
    except Exception:
        _logger.exception("payroll transition log failed for run=%s -> %s",
                          run.get("id"), to_status)


def _reason_for_releasing_with(gaps: list, override_reason: Optional[str]) -> str:
    """Return the reason to record, or raise the refusal that blocks the release.

    The gaps are NAMED in the refusal. A count would send the CA back to the
    draft screen to work out which; the sentences are the whole point of having
    collected them.
    """
    reason = (override_reason or "").strip()
    if not gaps:
        return reason
    if not reason:
        raise HTTPException(status_code=409, detail={
            "message": (
                f"This run has {len(gaps)} thing(s) it could not establish, and "
                f"finalising posts a journal that cannot be changed afterwards. "
                f"Resolve them, or record why you are releasing anyway."),
            "gaps": gaps,
        })
    if len(reason) < _OVERRIDE_REASON_MIN:
        raise HTTPException(status_code=422, detail=(
            f"Say why in at least {_OVERRIDE_REASON_MIN} characters. This reason "
            f"goes on the release log beside the {len(gaps)} outstanding item(s) "
            f"and is what a reviewer reads months later."))
    return reason


@router.patch("/runs/{run_id}/status")
def update_run_status(
    run_id: str,
    data: RunStatusIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Move run to 'review' or back to 'draft'. Finalization is a separate endpoint.

    Immutability guard covers BOTH terminal states, not just "finalized": a
    "paid" run has already had its accrual AND disbursement journals posted,
    so reverting it to draft/review would let finalize_run (which only checks
    for "finalized") re-post a second full accrual journal for the same
    month — journal_for_payroll's idempotency dedup keys on
    (firm, client, reference_no=PAY-{month}, entry_date=today), not the
    payroll period, so re-finalizing on a later calendar day does not match
    the original entry and silently double-posts."""
    _assert_run_scope(_db(), current_user, run_id)
    db = _db()
    new_status = data.status
    if not db:
        # Mock: track finalized runs to enforce immutability
        if run_id in _MOCK_FINALIZED_RUNS:
            raise HTTPException(status_code=409, detail="Run already finalized — cannot change status")
        return api_response(True, {"id": run_id, "status": new_status})
    # Read before the update so the log can record what it moved FROM. The
    # update's own .not_.in_ guard still decides whether the move happens, so
    # this read is for the log and not a check-then-act.
    before = (db.table("payroll_runs").select("id, status, client_id, month")
              .eq("id", run_id).eq("firm_id", current_user["firm_id"])
              .maybe_single().execute().data) or {"id": run_id}

    row = (db.table("payroll_runs").update({"status": new_status}).eq("id", run_id)
           .eq("firm_id", current_user["firm_id"])
           .not_.in_("status", ["finalized", "paid"]).execute())
    if not row.data:
        raise HTTPException(status_code=404, detail="Run not found or already finalized/paid")

    # No gap check: draft <-> review posts no journal and pays nobody, so gaps
    # there are information. Requiring a reason to move a run to review would
    # only teach people to type "n/a" before the moment it matters. The
    # transition is still logged, because the log is a record of what happened
    # rather than a record of what was refused.
    _log_transition(db, current_user["firm_id"], before, new_status,
                    current_user.get("id"))
    return api_response(True, row.data[0])


@router.post("/runs/{run_id}/finalize", dependencies=_NEEDS_PAYROLL_READ)
@audited("payroll_run", "finalize")
def finalize_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "finalize")),
    # APPENDED, not inserted. Every caller of this function passes run_id and
    # current_user positionally, so putting the new parameter second silently
    # bound the caller into `data` and left current_user as its Depends
    # sentinel — which surfaced as "'Depends' object is not subscriptable" from
    # inside the scope guard. FastAPI does not care about the order; Python's
    # callers do.
    data: Optional[ReleaseIn] = None,
    background: BackgroundTasks = None,  # type: ignore[assignment]  # FastAPI fills it; a direct caller sends no mail
):
    """
    Finalize payroll run — Partner only. Immutable after this point.
    Creates journal entry per Product Bible immutability rules:

    Dr  Salaries Expense        (gross wages — IT Act s.17(1))
    Dr  Contribution to Provident and Other Funds
                                (employer PF + EDLI + admin charge + employer ESI)
      Cr  Net Salary Payable    (total net pay)
      Cr  PF Payable            (employee + employer PF, EDLI, admin charge)
      Cr  ESI Payable           (employee + employer ESI)
      Cr  PT Payable
      Cr  TDS Payable - Salary  (feeds 24Q)

    TWO debits since PAY-25 — Schedule III Part II presents Employee Benefits
    Expense split, and one combined line made "contribution to provident and
    other funds" nil on every payroll client's note.

    IT Act §192 TDS recorded for 24Q return. The run is marked finalized ONLY if
    the journal actually posts, so a posting failure leaves the run re-runnable
    rather than immutably finalized with no GL entry.

    BLOCKED BY AN UNRESOLVED GAP (migration 328). Statutory and attendance gaps
    were shown on the draft and enforced nowhere, so they stopped being advice
    at exactly the moment the figures became immutable. They are RECOMPUTED
    here — a CA who has since recorded the state slabs or entered the
    attendance has genuinely closed the gap — and a release with any
    outstanding needs a Partner's typed reason, which goes on the transition
    log beside them.
    """
    _assert_run_scope(_db(), current_user, run_id)
    db = _db()
    if not db:
        if run_id in _MOCK_FINALIZED_RUNS:
            raise HTTPException(status_code=409, detail="Run already finalized")
        _MOCK_FINALIZED_RUNS.add(run_id)
        return api_response(True, {"id": run_id, "status": "finalized"})

    # F1/F4 fix: scope by firm_id -- an unscoped lookup let any Partner finalize
    # (and post a real, immutable GL journal for) another firm's payroll run by
    # guessing its run_id. maybe_single() (not single()) so a run belonging to
    # a different firm is indistinguishable from a nonexistent one -- both
    # cleanly 404 instead of the query raising.
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    # A "paid" run must be just as terminal as a "finalized" one here: it has
    # already had its accrual journal posted (that's how it reached "paid" in
    # the first place), so re-finalizing it would post a SECOND accrual
    # journal for the same month. journal_for_payroll's idempotency dedup
    # keyed on (client, reference_no=PAY-{month}, entry_date) with the entry
    # dated the month's last day, so a repeat is caught by the kernel today;
    # this guard stays as the cheap first refusal and the backstop if that
    # dating ever changes.
    if run["status"] in ("finalized", "paid"):
        raise HTTPException(status_code=409, detail=f"Run already {run['status']}")

    client_id = run["client_id"]
    firm_id   = run["firm_id"]

    # Nothing to post (no active employees / all-zero run) — refuse gracefully
    # instead of building an empty journal that the kernel rejects (would 500).
    if int(run.get("total_gross_paise") or 0) <= 0:
        raise HTTPException(status_code=400, detail="Cannot finalize an empty payroll run (no computed salary).")

    # A MONTH INSIDE AN OPENING POSITION (POST-A-082). The position already counts this month's pay and tax, so releasing a
    # slip for it here counts them twice in every later month's §192(3) spread, the projection and a settlement. The PUT that
    # records a position refuses the same overlap the other way round (a released month before its first month).
    clash = _employees_whose_opening_position_covers(db, firm_id, client_id, str(run.get("month") or ""), run_id)
    if clash:
        raise HTTPException(status_code=409, detail=(
            f"{', '.join(clash)}: {run.get('month')} is before the first month of their opening position, so its pay and tax "
            f"are already counted in that position; releasing this run would count them twice. Move the position's first "
            f"month back to {run.get('month')} (and take this month out of its figures), or remove the position."))

    # BEFORE the journal, because a refusal after posting would be a run that is
    # not finalized carrying an entry that says it is.
    gaps = _release_gaps(db, firm_id, run)
    reason = _reason_for_releasing_with(gaps, (data.override_reason if data else None))

    # Post the payroll journal FIRST; only mark the run finalized if it posted.
    from services.phase2_journal_service import Phase2JournalService
    journal_svc = Phase2JournalService()
    journal_id = journal_svc.journal_for_payroll(run, firm_id, client_id, created_by=current_user.get("id"))
    if not journal_id:
        # As of task #103, journal_for_payroll re-raises unexpected posting
        # failures instead of swallowing them into a None return — so a
        # falsy journal_id here can now only happen in _USE_MOCK mode. Kept
        # as a defensive guard: do NOT mark the run finalized — leaving it
        # re-runnable so the Partner can retry once the cause is cleared (a retry is
        # safe: the kernel dedupes on reference_no=PAY-{month}). Prevents an
        # immutable "finalized" run with no GL entry reported as success.
        raise HTTPException(status_code=500, detail="Payroll journal could not be posted. The run was not finalized; please retry.")

    # THE CLAIM (POST-A-239). Everything above is a read, or a posting that cannot be doubled: the accrual journal is
    # dated the payroll month's last day and keyed on PAY-{month}, so two requests that both reach it get the same entry
    # back. What cannot be doubled safely is what follows, the write-down of the loans, which reads each balance and
    # writes a new one. So the run is moved to finalized by ONE conditional UPDATE that only a run not yet released
    # satisfies, and only the request whose UPDATE changed a row goes on to touch the loans. The status read at the top
    # told this request what it saw, not what is true by now: a second Partner's click, a retry after a timeout and a
    # double-submitted form all arrive here with the same `draft` in their hands. Claimed before the write-down, which
    # is how that function already treats failure: it never raises and a missed write-down leaves the balance too high,
    # visible on the next payslip, so a run that is finalized with the write-down missed is a state it already named.
    owed_stamp = datetime.now(timezone.utc).isoformat()
    claimed = (db.table("payroll_runs").update({
        "status":          "finalized",
        "finalized_at":    datetime.now(timezone.utc).isoformat(),
        "journal_entry_id": journal_id,
        # THE WRITE-DOWN IS OWED FROM THE MOMENT THE RUN IS CLAIMED (POST-A-253, migration 508), in the same UPDATE, and
        # is cleared only when `_apply_loan_recoveries` reports it completed. A process that dies between the claim and
        # the write-down, or a write-down that fails part-way, leaves this set: the screen offers to finish it, and a
        # reversal does not guess at what was taken.
        "loan_writedown_owed_at": owed_stamp,
        # A lease left on a run that was reopened while a payment was in flight (reverse_run clears it too; this is the
        # second hand on the same switch) must not block the payment of the run released here.
        "disbursement_claimed_at": None,
    }).eq("id", run_id).eq("firm_id", firm_id)
      .not_.in_("status", ["finalized", "paid"]).execute())
    if not claimed.data:
        raise HTTPException(status_code=409, detail="Run already finalized or paid by another request")

    # The recovery is real now that the run has released: write the balances down. Once, by the request that won.
    # An int means it completed (the number of loans touched, possibly none), and only then is the debt on the run
    # cleared; None means it did not, and the run keeps saying so.
    writedown = _apply_loan_recoveries(db, firm_id, client_id, run_id, current_user.get("id"))
    if writedown is not None:
        _clear_loan_writedown_owed(db, firm_id, run_id, owed_stamp)

    # The claim made the run `finalized` before this write-down, so a reversal can land in between: it passes its status
    # check, reverses the journals and reopens the run, and finds no recovery rows to put back because none exist yet.
    # Read the run again. If it is no longer the release this request made, the write-down just applied belongs to a
    # run that is back in review: put it back from the rows it has now recorded, and say so instead of reporting a
    # release (and logging a transition) that was undone before it finished.
    still = (db.table("payroll_runs").select("status, journal_entry_id").eq("id", run_id)
             .eq("firm_id", firm_id).maybe_single().execute().data)
    if not still or still.get("status") != "finalized" or still.get("journal_entry_id") != journal_id:
        _undo_loan_recoveries(db, firm_id, client_id, run_id, current_user.get("id"))
        raise HTTPException(
            status_code=409,
            detail="This payroll run was reversed while it was being released, so it was not released and the loan "
                   "balances were left as they were. Correct it and finalize it again.")

    _log_transition(db, firm_id, run, "finalized", current_user.get("id"),
                    gaps=gaps, override_reason=reason)

    timeline_service.log(client_id, "work", "Payroll Finalized",
        f"Payroll for {run['month']} finalized — {run.get('headcount', 0)} employees"
        + (f" with {len(gaps)} item(s) overridden" if gaps else ""),
        "warning" if gaps else "success", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))

    # Each employee who uses the portal is told their payslip is ready (POST-B-158), once the answer has gone: the release does not
    # wait for a mail, and `announce_release` never raises.
    if background is not None:
        background.add_task(payslip_email_service.announce_release, firm_id, run_id)

    return api_response(True, {"id": run_id, "status": "finalized",
                               "journal_entry_id": journal_id,
                               "overridden_gaps": gaps,
                               "loan_writedown_owed": writedown is None})


@router.get("/runs/{run_id}/payslip-emails")
def payslip_emails(run_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """How the emails that tell a released run's employees their payslips are ready stand, employee by employee (POST-B-158): emailed,
    not sent, not on the portal, or chose not to be told. No figure and no address is in the answer."""
    client_id = _assert_run_scope(_db(), current_user, run_id)
    view = payslip_email_service.standing(current_user["firm_id"], run_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Run not found")
    personal_data_access.record(current_user, kind="payroll", what="who has been emailed about their payslip",
                                route="/api/payroll/runs/{run_id}/payslip-emails", client_id=client_id,
                                record_type="payroll_runs", record_id=run_id)
    return api_response(True, view)


@router.post("/runs/{run_id}/payslip-emails", dependencies=_NEEDS_PAYROLL_READ)
@audited("payroll_run", "email_payslips")
def send_payslip_emails(run_id: str, current_user: dict = Depends(rbac("payroll", "write"))):
    """Email the employees of a released run who are to be told and have not been: the first send where the release could not make it,
    and the retry of what failed. Nobody gets a second email for one release (POST-B-158)."""
    client_id = _assert_run_scope(_db(), current_user, run_id)
    view = payslip_email_service.send(current_user["firm_id"], run_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Run not found")
    personal_data_access.record(current_user, kind="payroll", what="who has been emailed about their payslip",
                                route="/api/payroll/runs/{run_id}/payslip-emails", client_id=client_id,
                                record_type="payroll_runs", record_id=run_id)
    return api_response(True, view)


@router.post("/runs/{run_id}/loan-writedown", dependencies=_NEEDS_PAYROLL_READ)
@audited("payroll_run", "write_down_loans", wrote=lambda d: isinstance(d, dict) and bool(d.get("written_down")))
def write_down_owed_loans(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "finalize")),
):
    """Finish the loan write-down a release did not complete (POST-A-253) — Partner only.

    A release claims the run and writes each borrower's balance down afterwards; if the process died between the two,
    or the write-down failed part-way, the run says so (`loan_writedown_owed_at`, migration 508) and this is the way to
    finish it. It is SAFE TO PRESS TWICE: the debt is taken off the run by one conditional UPDATE first (the request that
    changed a row proceeds, the other answers 409), every loan already on record for the run is skipped, and a write-down
    that fails again puts the debt back on the run.

    # CA REVIEW REQUIRED — it moves loan balances: look at the Loans list afterwards.
    """
    _assert_run_scope(_db(), current_user, run_id)
    db = _db()
    if not db:
        return api_response(True, {"id": run_id, "written_down": 0, "loan_writedown_owed": False})

    firm_id = current_user["firm_id"]
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", firm_id).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    owed_at = run.get("loan_writedown_owed_at")
    if not owed_at or run.get("status") not in ("finalized", "paid"):
        raise HTTPException(status_code=409,
                            detail="No loan write-down is owed on this payroll run.")

    taken = (db.table("payroll_runs").update({"loan_writedown_owed_at": None})
             .eq("id", run_id).eq("firm_id", firm_id).eq("loan_writedown_owed_at", owed_at)
             .in_("status", ["finalized", "paid"]).execute())
    if not taken.data:
        raise HTTPException(status_code=409,
                            detail="Another request is already writing these loan balances down, or the run was "
                                   "reversed. Reload to see where it stands.")

    written = _apply_loan_recoveries(db, firm_id, run["client_id"], run_id, current_user.get("id"))
    if written is None:
        # Put the debt back, so the screen keeps offering it. Only onto a run nobody has since marked owed or reversed.
        try:
            (db.table("payroll_runs").update({"loan_writedown_owed_at": owed_at})
               .eq("id", run_id).eq("firm_id", firm_id).is_("loan_writedown_owed_at", "null")
               .in_("status", ["finalized", "paid"]).execute())
        except Exception:                                                   # noqa: BLE001
            _logger.exception("could not put the owed loan write-down back on payroll run %s", run_id)
        raise HTTPException(status_code=500, detail=(
            "The loan balances could not be written down. Nothing was left half-done that a retry cannot finish: the write-down is still owed on this run, "
            "so try again, and check the Loans list if it keeps failing."))

    timeline_service.log(run["client_id"], "work", "Payroll Loan Write-down Completed",
        f"Loan balances written down for the payroll run of {run['month']} ({written} loan(s) updated)",
        "success", firm_id=firm_id, entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"))
    return api_response(True, {"id": run_id, "written_down": written, "loan_writedown_owed": False})


@router.post("/runs/{run_id}/disburse", dependencies=_NEEDS_PAYROLL_READ)
def disburse_run(
    run_id: str,
    data: PayrollDisburseIn,
    current_user: dict = Depends(rbac("payroll", "finalize"))
):
    """
    Mark a FINALIZED payroll run as PAID — Partner only.

    Posts the salary disbursement journal, clearing the Net Salary Payable
    liability raised at finalization against the bank the salaries were paid from:

        Dr  Net Salary Payable   (total net pay)
          Cr  Bank               (total net pay)

    The run is marked paid ONLY if the journal actually posts, so a posting
    failure leaves it re-runnable rather than 'paid' with no GL entry.
    """
    _assert_run_scope(_db(), current_user, run_id)
    db = _db()
    if not db:
        return api_response(True, {"id": run_id, "status": "paid"})

    # Firm-scoped lookup (maybe_single: another firm's run 404s like a missing one).
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run["status"] == "paid":
        raise HTTPException(status_code=409, detail="Payroll run already marked paid.")
    if run["status"] != "finalized":
        raise HTTPException(status_code=400, detail="Only a finalized payroll run can be disbursed. Finalize it first.")
    if int(run.get("total_net_paise") or 0) <= 0:
        raise HTTPException(status_code=400, detail="This payroll run has no net pay to disburse.")

    # Resolve the chosen bank account (same client + firm) and its linked GL account.
    bank = (db.table("bank_accounts").select("id, coa_account_id, bank_name, is_active")
            .eq("id", data.bank_account_id).eq("firm_id", current_user["firm_id"])
            .eq("client_id", run["client_id"]).maybe_single().execute().data)
    if not bank:
        raise HTTPException(status_code=404, detail="Bank account not found for this client.")
    if not bank.get("coa_account_id"):
        raise HTTPException(status_code=400,
                            detail=f"Link {bank.get('bank_name', 'this bank account')} to a ledger account before disbursing salaries from it.")

    # ist_today(), not the UTC date. A disbursement posts on the day the money
    # left, and that day is the Indian business day: between midnight and 05:30
    # IST the UTC date is still YESTERDAY, so a payment made at 2am on the 1st
    # posted into the previous month — and period_validation_service then
    # validated it against the wrong financial year. Same bug the accrual had.
    payment_date = data.payment_date or ist_today().isoformat()

    # THE CLAIM (POST-A-239). The status read above said `finalized` to every request that arrived before the first one
    # finished, and the disbursement journal is deduped on (client, PAY-DISB-{month}, ENTRY DATE): two requests with
    # different payment dates both post, and the bank is credited twice for one payroll. So the run is claimed before
    # anything is posted, by one conditional UPDATE that only a finalized run nobody holds satisfies, and only the
    # request that changed a row posts. The claim is a lease (`disbursement_claimed_at`, migration 504), because the
    # status cannot carry it: migration 498 allows `paid` only with the disbursement journal already on the row.
    stamp = _claim_the_run_for_disbursement(db, current_user["firm_id"], run_id)
    if stamp is None:
        raise HTTPException(
            status_code=409,
            detail="This payroll run cannot be paid now: another request is paying it, it has just been paid, or it "
                   "was reopened. A payment in progress that died holds the run for up to fifteen minutes. Reload to "
                   "see where it stands before paying it again.")

    from services.phase2_journal_service import Phase2JournalService
    journal_svc = Phase2JournalService()
    try:
        # A retry after a crash or a timeout may carry a different date than the attempt that did post; the kernel
        # would not see them as the same payment, so look for it first and say where it is.
        earlier = _a_disbursement_entry_dated_otherwise(db, run, payment_date)
        if earlier:
            raise HTTPException(
                status_code=409,
                detail=f"An entry for this payroll's payment, dated {day_text(earlier)}, is already in the books. Pay with that "
                       "date to record it against the run, or reverse that entry first. Nothing new was posted.")
        journal_id = journal_svc.journal_for_payroll_disbursement(
            run, bank["coa_account_id"], run["firm_id"], run["client_id"], payment_date,
            created_by=current_user.get("id"))
    except Exception:
        _release_disbursement_claim(db, run["firm_id"], run_id, stamp)
        raise
    if not journal_id:
        # Only reachable in mock mode (the service re-raises real posting failures);
        # defensive — do NOT mark paid without a GL entry.
        _release_disbursement_claim(db, run["firm_id"], run_id, stamp)
        raise HTTPException(status_code=500, detail="Salary disbursement journal could not be posted. The run was not marked paid; please retry.")

    paid = (db.table("payroll_runs").update({
        "status":                        "paid",
        "paid_at":                       datetime.now(timezone.utc).isoformat(),
        "disbursement_journal_entry_id": journal_id,
        "paid_from_account_id":          data.bank_account_id,
        "payment_reference":             (data.payment_reference or None),
        "disbursement_claimed_at":       None,
    }).eq("id", run_id).eq("firm_id", current_user["firm_id"]).eq("status", "finalized")
      .eq("disbursement_claimed_at", stamp).execute())
    if not paid.data:
        # The run is not where this request left it: it was reopened while the payment was posting (the claim keeps other
        # payers out, not a reversal), or this request's claim lapsed and another request took over. Decide what the
        # entry just posted is, and tell the Partner the truth about it.
        outcome = _undo_orphaned_disbursement(db, run, journal_id, current_user, stamp)
        _release_disbursement_claim(db, run["firm_id"], run_id, stamp)
        if outcome == "kept":
            raise HTTPException(
                status_code=409,
                detail="Another request is paying or has paid this payroll run while this one was recording it, and the "
                       "entry this one posted may be the same one, so it was left in place. Reload to see where the run "
                       "stands. Nothing further was posted.")
        if outcome == "undone":
            raise HTTPException(
                status_code=409,
                detail="This payroll run was reversed while the payment was being recorded, so it was not marked paid "
                       "and the entry that had just been posted was reversed. Nothing was paid out through the software.")
        raise HTTPException(
            status_code=409,
            detail="This payroll run was reversed while the payment was being recorded, so it was not marked paid. The "
                   f"entry that had just been posted (journal {journal_id}) could NOT be reversed automatically and is "
                   "still in the books: reverse it from the Journal screen before paying this run again.")

    _net = int(run.get("total_net_paise") or 0)  # integer paise → ₹ display, no float
    timeline_service.log(run["client_id"], "work", "Salary Disbursed",
        f"Payroll for {run['month']} paid from {bank.get('bank_name', 'bank')} "
        f"({rupee_text(_net)} net)", "success",
        firm_id=run["firm_id"], entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"))

    # Logged, not gap-checked. Disbursement pays out figures that were already
    # released at finalize, where the check belongs — re-refusing here would
    # strand money that has left the bank in a run the software will not admit
    # was paid.
    _log_transition(db, run["firm_id"], run, "paid", current_user.get("id"))
    _redate_the_salary_deposit(run, payment_date)

    return api_response(True, {"id": run_id, "status": "paid",
                              "disbursement_journal_entry_id": journal_id})


def _redate_the_salary_deposit(run: dict, paid_on: Optional[str]) -> None:
    """Date the wage month's salary TDS deposit on the calendar from the day the salary was paid, or back from the wage month when
    the payment is reversed (`paid_on` None). POST-A-466: tax on salary is deducted at payment (section 192(1); section 392(1) of the
    2025 Act), so the deposit is due from the PAYMENT month (Rule 30(2); rule 218(2)). NEVER FAILS THE PAYMENT OR THE REVERSAL:
    the money has moved either way, and a calendar left on the wage month's date shows the earliest date the law can set."""
    try:
        from services.compliance_obligation_service import redate_salary_deposit_obligation
        redate_salary_deposit_obligation(run["firm_id"], run["client_id"], str(run["month"])[:7],
                                         date.fromisoformat(paid_on[:10]) if paid_on else None)
    except Exception as exc:  # noqa: BLE001 - reported with the run named, never swallowed
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="payroll.redate_salary_deposit", firm_id=run.get("firm_id"),
                             client_id=run.get("client_id"), run_id=run.get("id"))


#: The shortest reason the Release tab's prompt accepts, and the shortest this door accepts when one is sent.
_REVERSAL_REASON_MIN = 10
_REVERSAL_REASON_MAX = 500


class ReverseRunIn(BaseModel):
    """What the Release tab sends with a reversal: the reason the CA wrote.

    OPTIONAL, as a body and as a field, so every caller written before it (a direct call, a script, an older
    browser tab) behaves exactly as it did. The screen has always asked for a reason and has always said "the
    server records it"; until this body existed the request carried none, so the sentence a CA wrote while they
    knew why was discarded and the log said only that a run was reopened.
    """
    reason: Optional[str] = None


def _reversal_reason(body: Optional[ReverseRunIn]) -> Optional[str]:
    """The reason to record, or None when none was sent; a refusal when one was sent and is not a reason.

    A blank reason is no reason (an older client sending an empty string is not saying anything), a short one is
    refused with the screen's own sentence so the two cannot disagree about what "enough" is, and a very long one
    is refused rather than truncated, because a reason cut off mid-sentence is worse than none.
    """
    if body is None or body.reason is None:
        return None
    reason = body.reason.strip()
    if not reason:
        return None
    if len(reason) < _REVERSAL_REASON_MIN:
        raise HTTPException(
            status_code=422,
            detail=f"A reversal needs a reason of at least {_REVERSAL_REASON_MIN} characters.")
    if len(reason) > _REVERSAL_REASON_MAX:
        raise HTTPException(
            status_code=422,
            detail=f"Keep the reason to {_REVERSAL_REASON_MAX} characters or fewer.")
    return reason


@router.post("/runs/{run_id}/reverse", dependencies=_NEEDS_PAYROLL_READ)
def reverse_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "finalize")),
    body: Optional[ReverseRunIn] = None,
):
    """
    Reverse a finalized or paid payroll run — Partner only. Reverses the
    disbursement journal (if the run was paid) and the accrual journal, then
    reopens the run at 'review' so it can be corrected and re-finalized.

    THE REASON THE CA WRITES IS RECORDED (optional body `{"reason": "…"}`). It goes on the timeline event and on
    the audit log, with the AUTH id as actor. It is deliberately NOT written to `payroll_run_transitions`:
    `override_reason` means "this release went ahead over gaps", migration 328's CHECK ties it to a move INTO
    finalized or paid, and putting a reversal's reason there would make the log say the opposite of what it
    means. A column of its own would be a migration, and is not built here.

    Payroll needs its own reversal path because the generic
    POST /api/journal/{id}/reverse explicitly refuses to reverse a
    "Payment"-typed entry (it redirects the caller to
    /api/purchase-payments/{id}/reverse, which does not apply to payroll —
    there is no purchase_payments row for a salary disbursement, a dead
    end), and even for the accrual journal (entry_type="Journal", which that
    endpoint DOES allow) it has no awareness of payroll_runs: it never
    resets status/journal_entry_id, so the run stays stuck 'finalized'/'paid'
    with a journal_entry_id pointing at a now-reversed entry, and
    finalize_run's own guard then permanently blocks re-posting a corrected
    run for that month.
    """
    _assert_run_scope(_db(), current_user, run_id)
    reason = _reversal_reason(body)
    db = _db()
    if not db:
        return api_response(True, {"id": run_id, "status": "review"})

    firm_id = current_user["firm_id"]
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", firm_id).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run["status"] not in ("finalized", "paid"):
        raise HTTPException(status_code=400,
                            detail="Only a finalized or paid payroll run can be reversed.")

    from services.period_validation_service import period_validation_service
    # A reversal is a NEW posting dated when it happens — which is the Indian
    # business day, not the UTC one. Before 05:30 IST they are different days,
    # and on 1 April they are different FINANCIAL YEARS: a reversal made at 2am
    # IST on 1 April would post to 31 March, into a year a CA may have just
    # locked, and be validated against it below.
    reversal_date = ist_today().isoformat()
    # FY-lock: a reversal is a new posting — block it if its date is in a locked year.
    period_validation_service.validate_posting_date(firm_id, reversal_date)

    # THE CLAIM (POST-A-254). Everything from here puts something back, and `reverse_entry` hands a second request the
    # first one's reversal entry instead of refusing it, so two overlapping reversals both pass it and both go on to
    # restore the loans. One conditional UPDATE decides which request reverses; the other answers 409 and writes nothing.
    claim = _claim_the_run_for_reversal(db, firm_id, run_id)
    if claim is None:
        raise HTTPException(
            status_code=409,
            detail="This payroll run is already being reversed by another request. Wait for it to finish, then reload.")
    try:
        return _reverse_a_claimed_run(db, firm_id, run_id, run, claim, reason, reversal_date, current_user)
    except Exception:
        _release_reversal_claim(db, firm_id, run_id, claim)
        raise


def _reverse_a_claimed_run(db, firm_id: str, run_id: str, run: dict, claim: str, reason: Optional[str],
                           reversal_date: str, current_user: dict):
    """The body of `reverse_run`, run by the one request that holds the reversal claim."""
    from services.phase2_journal_service import phase2_journal_service

    # Undo in reverse order: disbursement (if any) depends on the accrual
    # having been posted first, so it must be reversed before the accrual.
    if run.get("disbursement_journal_entry_id"):
        phase2_journal_service.reverse_entry(
            db, firm_id, run["disbursement_journal_entry_id"], reversal_date,
            narration=f"Reversal of payroll disbursement for {run['month']}",
            created_by=current_user.get("id"),
        )
    if run.get("journal_entry_id"):
        phase2_journal_service.reverse_entry(
            db, firm_id, run["journal_entry_id"], reversal_date,
            narration=f"Reversal of payroll accrual for {run['month']}",
            created_by=current_user.get("id"),
        )

    # PUT THE LOAN BALANCES BACK (PAY-08). The journals above undo the money;
    # this undoes what the run did to each borrower's outstanding. Without it,
    # the ordinary correction cycle — finalise, reverse, correct, finalise —
    # wrote one recovery down twice, leaving the balance an instalment too low
    # and, where the first run closed the loan, stopping the final instalment
    # from ever being recovered.
    #
    # AFTER the journals and BEFORE the status reset: a failure here must not
    # leave a run still reading 'finalized' with its accrual reversed, and the
    # status reset is what makes the run re-finalisable — so the balances have
    # to be back before that becomes possible.
    loan_notes = _undo_loan_recoveries(db, firm_id, run["client_id"], run_id,
                                       current_user.get("id"),
                                       writedown_owed=bool(run.get("loan_writedown_owed_at")))

    reopened = db.table("payroll_runs").update({
        "status":                        "review",
        "journal_entry_id":              None,
        "disbursement_journal_entry_id": None,
        "finalized_at":                  None,
        "paid_at":                       None,
        "paid_from_account_id":          None,
        "payment_reference":             None,
        # A payment that was in flight when the run was reversed must not leave its lease on the reopened run.
        "disbursement_claimed_at":       None,
        # The run is reopened: it owes no write-down (its release is undone) and nobody holds its reversal any more.
        "loan_writedown_owed_at":        None,
        "reversal_claimed_at":           None,
    }).eq("id", run_id).eq("firm_id", firm_id).eq("reversal_claimed_at", claim).execute()
    if not reopened.data:
        # This request's claim lapsed and another request took the run over (or it was reopened under us): that request
        # owns the reopen and the log entries. The journals above are the same entries it reversed (the kernel hands the
        # same one to both), so nothing is doubled, and nothing more is written here.
        raise HTTPException(
            status_code=409,
            detail="This payroll run's reversal was taken over by another request, so this one stopped. Reload to see "
                   "where the run stands.")

    # ONTO THE TRANSITION LOG, like every other status move (migration 328).
    # It was the only one that did not reach it — and it is the move a reviewer
    # would most want there, because it is the one that UNDOES a release. The
    # log said a run was finalised on the 3rd and paid on the 5th, and nothing
    # at all about the reversal on the 6th that took both back; a month later
    # the run reads as a draft that was never released.
    #
    # `run` still carries the pre-update status, so from_status records what was
    # actually reversed — finalized or paid — rather than the 'review' it has
    # just become.
    _log_transition(db, firm_id, run, "review", current_user.get("id"))
    if run.get("status") == "paid":
        # The payment is taken back, so the deposit goes back to the wage month's own date until the run is paid again.
        _redate_the_salary_deposit(run, None)

    timeline_service.log(run["client_id"], "work", "Payroll Reversed",
        f"Payroll for {run['month']} reversed and reopened for correction"
        + (f". Reason: {reason}" if reason else ""), "warning",
        firm_id=firm_id, entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"))

    # The reason the CA wrote, on the edit log as well as the timeline. `old_data` is the status the run was
    # reversed OUT of (the transition row above records it too), which is what a reader of this log asks.
    # Written only when a reason was sent: a reversal with none is exactly what it was before this body existed.
    if reason:
        from services.audit_service import log_event
        log_event(firm_id, "payroll_run", run_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": run["status"]}, new_data={"status": "review"},
                  metadata={"what": "reverse", "month": run["month"], "reason": reason})

    # `loan_notes` is non-empty only where the undo could not be exact — a run
    # finalised before migration 367, for an employee with more than one loan.
    # Returned rather than logged, because the person who must check the split
    # is the one who just pressed Reverse.
    return api_response(True, {"id": run_id, "status": "review",
                               "loan_notes": loan_notes})


# ─── Reports ──────────────────────────────────────────────────────────────────

@router.get("/reports/salary-register")
def salary_register(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"month": month, "slips": []})
    run = db.table("payroll_runs").select("id, status, total_gross_paise, total_net_paise, headcount").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("month", month).execute()
    if not run.data:
        return api_response(True, {"month": month, "run": None, "slips": []})
    run_id = run.data[0]["id"]
    slips = db.table("payroll_slips").select("*, payroll_employees(name, pan, designation, department, bank_account_no, bank_ifsc)").eq("run_id", run_id).execute()
    if slips.data:
        personal_data_access.record(current_user, kind="payroll", what=f"the salary register of {month}",
                                    route="/api/payroll/reports/salary-register", client_id=client_id,
                                    record_type="payroll_run", record_id=run_id)
    return api_response(True, {"month": month, "run": run.data[0], "slips": slips.data or []})


@router.get("/reports/salary-register.csv")
def salary_register_csv(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The salary register as a file.

    The JSON endpoint above has always existed and a register has always been a
    DOCUMENT — it goes to the client, into the audit file, and beside the bank
    advice. There was no way to get one out of this software except by reading a
    screen and retyping it.

    Column order and the rupee conversion live in domain/payroll/register.py, so
    the file a CA gets in August has the same columns in the same places as the
    one they got in April. A register whose columns move between months cannot
    be diffed, and diffing two months is most of what a register is for.
    """
    assert_client_access(current_user, client_id)
    from fastapi.responses import Response
    from domain.payroll import register as register_domain

    db = _db()
    if not db:
        return Response(content=register_domain.to_csv([]), media_type="text/csv")

    run = (db.table("payroll_runs").select("id")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404,
                            detail=f"No payroll run for {month}.")

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, pan, designation, department, "
                     "bank_account_no, bank_ifsc)")
             .eq("run_id", run["id"]).execute().data) or []

    personal_data_access.record(current_user, kind="export", what=f"the salary register of {month} (CSV)",
                                route="/api/payroll/reports/salary-register.csv", client_id=client_id,
                                record_type="payroll_run", record_id=run["id"])
    return Response(
        content=register_domain.to_csv(slips),
        media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="salary-register-{month}.csv"'},
    )


@router.get("/reports/month-on-month")
def payroll_month_on_month(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query(description="YYYY-MM — the month being looked at")],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Why is this month's payroll bigger than last month's, and by whom (PAY-27).

    The first question anyone asks on the 3rd, and nothing answered any of it.

    THE TWO MONTHS ARE NOT HELD TO THE SAME STANDARD. The BASELINE must be a
    RELEASED run — PAY-04's rule that a draft has paid nobody, so a draft
    baseline compares this month against something that never happened — while
    the month being looked at may be any status, because catching a ₹2.4 lakh
    jump on the 2nd is the whole point and refusing until the run is finalised
    puts the check after the moment it could prevent anything.

    The baseline is the PRECEDING calendar month and is never reached past: a
    client with no August run is told so, rather than given a silent comparison
    against July labelled last month.
    """
    assert_client_access(current_user, client_id)
    from domain.payroll import month_on_month as mom

    prior = mom.preceding_month(month)
    db = _db()
    if not db:
        return api_response(True, mom.compare(month, [], prior, [], False).to_dict())

    def _run(m: str):
        return (db.table("payroll_runs").select("id, status")
                .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                .eq("month", m).maybe_single().execute().data)

    def _slips(run):
        if not run:
            return []
        return (db.table("payroll_slips")
                .select("*, payroll_employees(name, department)")
                .eq("run_id", run["id"]).execute().data) or []

    this_run, prior_run = _run(month), _run(prior)
    prior_released = mom.is_released((prior_run or {}).get("status"))
    out = mom.compare(month, _slips(this_run), prior,
                      _slips(prior_run) if prior_released else [],
                      prior_released)
    if this_run and not mom.is_released(this_run.get("status")):
        out.notes.insert(0, mom.A_DRAFT_IS_STILL_WORTH_COMPARING)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's pay against last month",
                                route="/api/payroll/reports/month-on-month", client_id=client_id)
    return api_response(True, out.to_dict())


@router.get("/reports/department-cost")
def payroll_department_cost(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """What each department cost this month (PAY-27).

    `department` has been on the employee master since the module was built and
    nothing ever grouped by it. COST is gross PLUS the employer's own
    contributions — PAY-25's two debits, Schedule III Division I Part II (a)
    and (b) — reported apart, because a single blended figure lets a reader
    take it for either and because the two columns are the two accounts this
    table has to tie to. Net pay is NOT cost and is absent.
    """
    assert_client_access(current_user, client_id)
    from domain.payroll import department_cost as dept

    db = _db()
    if not db:
        return api_response(True, dept.split([], month).to_dict())

    run = (db.table("payroll_runs").select("id")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        return api_response(True, dept.split([], month).to_dict())

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, department)")
             .eq("run_id", run["id"]).execute().data) or []
    return api_response(True, dept.split(slips, month).to_dict())


@router.get("/reports/bank-advice")
def payroll_bank_advice(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Who this run pays, how much, and who it cannot pay (PAY-27).

    PREPARE ONLY. Nothing here reaches a bank, holds a credential or schedules
    anything — the CA downloads the CSV below and uploads it to their own
    bank's portal, where their own authorised signatory approves it.

    A DRAFT RUN IS REFUSED: a bank advice built from one is an instruction to
    pay figures nobody has approved, in a file whose whole purpose is that
    somebody uploads it without re-reading every line.
    """
    assert_client_access(current_user, client_id)
    from domain.payroll import bank_advice as advice

    db = _db()
    if not db:
        return api_response(True, advice.build([], month, None).to_dict())

    run = (db.table("payroll_runs").select("id, status")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail=f"No payroll run for {month}.")

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, bank_account_no, bank_ifsc)")
             .eq("run_id", run["id"]).execute().data) or []
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the bank advice (each employee's account and pay)",
                                route="/api/payroll/reports/bank-advice", client_id=client_id)
    return api_response(True, advice.build(slips, month,
                                           run_status=run.get("status")).to_dict())


@router.get("/reports/bank-advice.csv")
def payroll_bank_advice_csv(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The payment advice as a file the CA uploads to their own bank.

    ONLY THE PAYABLE ROWS. An employee with no account number, no IFSC or a
    malformed one is held out and named in the JSON above — never emitted as a
    row with blanks, because some banks reject the whole upload on a malformed
    row and some process the rest and drop it SILENTLY, which leaves a CA
    believing everybody was paid.

    A 409 rather than a file on an unreleased run: a download that succeeds is
    a download somebody uploads.
    """
    assert_client_access(current_user, client_id)
    from fastapi.responses import Response
    from domain.payroll import bank_advice as advice

    db = _db()
    if not db:
        return Response(content=advice.to_csv(advice.build([], month, None)),
                        media_type="text/csv")

    run = (db.table("payroll_runs").select("id, status")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail=f"No payroll run for {month}.")

    refusal = advice.refusal_for_status(run.get("status"))
    if refusal:
        raise HTTPException(status_code=409, detail=refusal)

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, bank_account_no, bank_ifsc)")
             .eq("run_id", run["id"]).execute().data) or []
    built = advice.build(slips, month, run_status=run.get("status"))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the bank advice (CSV)",
                                route="/api/payroll/reports/bank-advice.csv", client_id=client_id)
    return Response(
        content=advice.to_csv(built),
        media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="bank-advice-{month}.csv"'},
    )


# ── The firm's own reading of the state PT slabs ─────────────────────────────
# Migration 327. domain/payroll/professional_tax.py models four of the
# twenty-two states that levy PT and reports the rest as gaps. That refusal is
# right (a nil nobody can see is the fault; who is liable for it is each state's
# own Act, not read here) and it is also not a product: the only remedy on offer was
# that somebody edits Python.
#
# So the CA records what they READ, once per firm, with the notification it came
# from. See domain/payroll/firm_rates.py for the rules on using one.

_MOCK_PT_SLABS: dict[tuple, list[dict]] = {}

#: Selected everywhere firm slabs are read, so the columns are checked against
#: the real schema by tests/test_backend_columns_exist_pg.py.
def _read_firm_pt_slabs(db, firm_id: str) -> list[dict]:
    if not db:
        return [dict(r) for rows in
                [v for k, v in sorted(_MOCK_PT_SLABS.items()) if k[0] == firm_id]
                for r in rows]
    try:
        return (db.table("firm_pt_slabs")
                # Named inline, and including recorded_by, so every column of
                # this table is checked against the real schema by
                # tests/test_backend_columns_exist_pg.py — the insert is a list
                # comprehension, which that scanner cannot read.
                .select("id, state, effective_from, basis, from_paise, to_paise, "
                        "amount_paise, months, notification_reference, "
                        "notification_date, note, recorded_by")
                .eq("firm_id", firm_id).order("state").execute().data) or []
    except Exception:
        # Degrades to "nothing recorded", which leaves the state a reported gap.
        # The other direction — treating a failed read as "covered" — would
        # deduct nothing and say nothing.
        _logger.exception("firm PT slab read failed for firm=%s", firm_id)
        return []


def _pt_slabs_by_state(slabs: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in slabs:
        out.setdefault(str(row.get("state") or "").strip().upper(), []).append(row)
    return out


def _states_the_firm_covers(slabs: list[dict], on: date) -> set[str]:
    """States whose recorded slabs are usable for a run on `on`.

    Usable means: a version effective on or before that date, whose bands start
    at zero and meet end to start. A half-recorded state is NOT covered — a wage
    falling in a hole would otherwise come out as a silent nil, which is the
    fault this whole mechanism exists to avoid importing.

    Excludes the states the code models: for those the code wins and the
    disagreement is reported (firm_rates.slabs_recorded_against_a_modelled_state).
    """
    covered: set[str] = set()
    for state, rows in _pt_slabs_by_state(slabs).items():
        if state in _PT_MODELLED_STATES:
            continue
        version = firm_rates.in_force(rows, on)
        if version and firm_rates.bands_cover_every_wage(version):
            covered.add(state)
    return covered


@router.get("/statutory-values")
def get_statutory_values(
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What this firm has recorded, and which states still need it.

    Returns the levying/modelled/recorded sets alongside the rows so the Settings
    screen can say "eighteen states levy this, you have recorded three" without
    holding its own copy of who levies what.
    """
    slabs = _read_firm_pt_slabs(_db(), current_user["firm_id"])
    covered = _states_the_firm_covers(slabs, ist_today())
    return api_response(True, {
        "pt_slabs": slabs,
        "pt_levying_states": pt_domain.levying_states(ist_today()),
        "pt_modelled_states": sorted(_PT_MODELLED_STATES),
        "pt_recorded_states": sorted(covered),
        "pt_conflicts": firm_rates.slabs_recorded_against_a_modelled_state(
            slabs, _PT_MODELLED_STATES) + firm_rates.slabs_of_a_tax_that_ended(slabs, ist_today()),
    })


@router.put("/statutory-values/pt")
@audited("pt_slabs", "update")
def put_pt_slabs(
    body: PTSlabSetIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record one state's slab set, as at one notification.

    THE WHOLE SET IN ONE REQUEST, and that is the point. The bands have to start
    at zero and meet end to start, and a per-band endpoint would let a
    half-recorded state exist between two calls — during which a wage in the hole
    would come out as a silent nil. So the set is validated whole, refused
    whole, and REPLACES that (state, effective_from) rather than adding to it.

    A revision is a NEW effective_from, never an edit of an old one: a run for an
    earlier month must keep computing at the figures that applied to it, and
    those months are posted to the general ledger.
    """
    bands = [b.model_dump() for b in body.bands]
    if not firm_rates.bands_cover_every_wage(bands):
        raise HTTPException(status_code=422, detail=(
            "These slabs do not cover every wage. They must start at 0, each "
            "band's upper bound must be the next band's lower bound, and the "
            "highest band must be left open ('and above'). A wage falling in a "
            "hole would come out as nil, which is indistinguishable from a state "
            "saying nothing is due."))

    bases = {b.get("basis") or "monthly" for b in bands}
    if len(bases) > 1:
        raise HTTPException(status_code=422, detail=(
            "Every band in one slab set must share the same basis — a state "
            "reads its slab against the month or against six months, not both."))

    db = _db()
    firm_id = current_user["firm_id"]
    key = (firm_id, body.state, body.effective_from)
    rows = [{"state": body.state, "effective_from": body.effective_from,
             "notification_reference": body.notification_reference.strip(),
             "notification_date": body.notification_date,
             "note": (body.note or "").strip() or None, **band}
            for band in bands]

    if not db:
        _MOCK_PT_SLABS[key] = rows
        return api_response(True, {"state": body.state,
                                   "effective_from": body.effective_from,
                                   "bands": len(rows)})

    if body.state in _PT_MODELLED_STATES:
        # Recorded, not refused: the CA may well be right that the notification
        # has moved. It is REPORTED on every run rather than applied, so the
        # disagreement reaches somebody who can make the code change.
        _logger.info("caflow.payroll firm %s recorded PT slabs for modelled state %s",
                     firm_id, body.state)

    # Replace rather than merge: a set that was six bands and is now five must
    # not leave the sixth behind, where it would overlap and make the lookup
    # order-dependent.
    (db.table("firm_pt_slabs").delete()
     .eq("firm_id", firm_id).eq("state", body.state)
     .eq("effective_from", body.effective_from).execute())
    db.table("firm_pt_slabs").insert(
        [{"firm_id": firm_id, "recorded_by": current_user.get("id"), **row}
         for row in rows]).execute()

    return api_response(True, {"state": body.state,
                               "effective_from": body.effective_from,
                               "bands": len(rows)})


@router.delete("/statutory-values/pt")
@audited("pt_slabs", "delete")
def delete_pt_slabs(
    state: str = Query(..., description='Two-letter state code, e.g. "GJ"'),
    effective_from: str = Query(..., description="The version to remove, YYYY-MM-DD"),
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Remove one recorded version.

    The state goes back to being a reported gap if nothing earlier remains,
    which is the correct outcome: an employer deducting on slabs nobody stands
    behind is exactly what the gap says.
    """
    state = (state or "").strip().upper()
    db = _db()
    firm_id = current_user["firm_id"]
    effective_from = query_day(effective_from, "effective_from", required=True)
    if not db:
        _MOCK_PT_SLABS.pop((firm_id, state, effective_from), None)
        return api_response(True, {"state": state, "effective_from": effective_from,
                                   "deleted": True})
    (db.table("firm_pt_slabs").delete()
     .eq("firm_id", firm_id).eq("state", state)
     .eq("effective_from", effective_from).execute())
    return api_response(True, {"state": state, "effective_from": effective_from,
                               "deleted": True})


# ── Attendance: the server-side contract ─────────────────────────────────────
# Migration 326. Until now the ONLY thing that wrote public.attendance was
# app/payroll/attendance/page.tsx, straight through PostgREST — no validation,
# and a Save that wrote a confident default row for every employee in the firm
# whether or not the CA had looked at them. See domain/payroll/attendance.py
# for what that erased and what the identity is.

#: Both tuples MOVED to `domain/payroll/run_status.py` and are re-exported
#: here, so every existing importer is untouched. The move was forced by
#: `services/client_metrics_service.py`, which needs PAY-04's rule and must not
#: import a router to get it — the wrong direction, and one refactor from a
#: cycle. See that module for why the two are not each other's inverse.
from domain.payroll.run_status import (  # noqa: E402
    PAYROLL_RELEASED as _PAYROLL_RELEASED,
)

_MOCK_ATTENDANCE: dict[tuple, dict] = {}
_MOCK_ONE_TIME: dict[tuple, dict] = {}
_MOCK_PAYROLL_SETTINGS: dict[tuple, dict] = {}

def _payroll_settings(db, firm_id: str, client_id: str) -> dict:
    """This client's payroll configuration, or {} — never a default.

    A firm that has not agreed a cut-off with this client has not agreed one,
    and cutoff_state reports that as `agreed: false` rather than as being on
    time. See migration 326.
    """
    if not db:
        return dict(_MOCK_PAYROLL_SETTINGS.get((firm_id, client_id), {}))
    try:
        return (db.table("client_payroll_settings")
                .select("inputs_due_day, note, payroll_enabled, "
                        "payroll_enabled_by, payroll_enabled_on")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .maybe_single().execute().data) or {}
    except Exception:
        _logger.exception("payroll settings read failed for client=%s", client_id)
        return {}


def _client_roster(db, firm_id: str, client_id: str) -> list[dict]:
    # status = active, matching create_run's own roster query exactly. Showing
    # a leaver here would invite attendance for somebody the run will not
    # compute a slip for, which then reads as entered and explains nothing.
    return (db.table("payroll_employees")
            .select("id, name, designation, status")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "active")
            .execute().data) or []


def _attendance_for(db, firm_id: str, emp_ids: list[str], year: int, month: int) -> dict:
    """Every entered row for these employees in this month, keyed by employee.

    Firm-filtered as well as employee-filtered. The employee ids are already
    firm-scoped by the caller, so this is belt and braces — but the service-role
    key bypasses RLS and CLAUDE.md is explicit that the app-layer firm filter is
    the primary isolation control, not an optimisation.

    Chunked because PostgREST puts the id list in the URL.
    """
    out: dict[str, dict] = {}
    for i in range(0, len(emp_ids), 200):
        # Columns named inline, not via a constant: a select list is the only
        # place these get checked against the real schema by
        # tests/test_backend_columns_exist_pg.py, and it cannot read a Name.
        rows = (db.table("attendance")
                .select("employee_id, working_days, days_present, casual_leaves, "
                        "sick_leaves, earned_leaves, other_leaves, lop_days, entered_by, entered_at")
                .eq("firm_id", firm_id)
                .in_("employee_id", emp_ids[i:i + 200])
                .eq("month", month).eq("year", year)
                .execute().data) or []
        for r in rows:
            out[str(r.get("employee_id"))] = r
    return out


def _claim_rows_for(db, firm_id: str, client_id: str, month: str, declarations: Optional[dict] = None) -> list[dict]:
    """The approved claims this month pays, as one-time rows (POST-B-149). Some are left out of salary under the old tax regime only, so each person's is asked."""
    regimes = {str(e): decl_domain.REGIME_NEW if d.uses_new_regime else decl_domain.REGIME_OLD for e, d in (declarations or {}).items()}
    return expense_claim_service.claim_rows_of_a_month(db, firm_id, client_id, month, regimes)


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


def _one_time_for(db, firm_id: str, client_id: str, month: str, declarations: Optional[dict] = None) -> dict:
    """Every one-time earning recorded for this client-month, and every claim approved into it, bundled per employee.

    ONE query for the whole run, like the attendance read above and for the same
    reason: a 200-employee run must not make 200 round trips to Mumbai. Scoped
    by client as well as firm — the earnings belong to a client-month the same
    way the run does — and the firm filter is the primary isolation control
    because the service-role key bypasses RLS.

    `month` is the run's "YYYY-MM"; the column is a DATE pinned to the first of
    the month by migration 331's CHECK, so the equality is exact.
    """
    rows = (db.table("payroll_one_time_earnings")
            # Columns named inline, not `*`: a select list is the only place
            # these get checked against the real schema by
            # tests/test_backend_columns_exist_pg.py.
            .select("id, employee_id, kind, label, amount_paise, quantity, rate_paise, "
                    "pf_wages, esi_wages, taxable, payment_interval_months")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("month", f"{month}-01")
            .execute().data) or []
    return one_time_domain.bundles_by_employee([*rows, *_claim_rows_for(db, firm_id, client_id, month, declarations)])


@router.get("/attendance")
def get_attendance(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query(description='Payroll month, e.g. "2026-08"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """This client's roster for the month, each employee entered or NOT ENTERED.

    `entered` is the absence or presence of a row and nothing else. There is no
    third value and no flag: having no row is what not-entered IS, and the
    moment a default row exists the question can never be asked again — which
    is precisely what the old bulk save did to every employee in the firm.
    """
    assert_client_access(current_user, client_id)
    try:
        year, mon = attendance_domain.parse_month(month)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        rows = [dict(v) for k, v in sorted(_MOCK_ATTENDANCE.items())
                if k[0] == firm_id and k[1] == client_id and k[2] == month]
        return api_response(True, {
            "client_id": client_id, "month": month,
            "days_in_month": attendance_domain.days_in_month(month),
            "employees": rows, "entered_count": len(rows), "not_entered_count": 0,
            "cutoff": attendance_domain.cutoff_state(month, None, ist_today()),
            "locked": False,
        })

    roster = _client_roster(db, firm_id, client_id)
    entered = _attendance_for(db, firm_id, [e["id"] for e in roster], year, mon)

    employees = []
    for emp in roster:
        row = entered.get(str(emp["id"]))
        employees.append({
            "employee_id": emp["id"],
            "name": emp.get("name"),
            "designation": emp.get("designation"),
            "status": emp.get("status"),
            "entered": row is not None,
            **{f: (row or {}).get(f) for f in attendance_domain.DAY_FIELDS},
            "entered_at": (row or {}).get("entered_at"),
        })

    settings = _payroll_settings(db, firm_id, client_id)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's attendance",
                                route="/api/payroll/attendance", client_id=client_id)
    return api_response(True, {
        "client_id": client_id,
        "month": month,
        "days_in_month": attendance_domain.days_in_month(month),
        "employees": employees,
        "entered_count": sum(1 for e in employees if e["entered"]),
        "not_entered_count": sum(1 for e in employees if not e["entered"]),
        "cutoff": attendance_domain.cutoff_state(
            month, settings.get("inputs_due_day"), ist_today()),
        "locked": _attendance_is_locked(db, firm_id, client_id, month) is not None,
        # Migration 332. Reported on the screen a CA opens first, because a
        # client payroll is switched OFF for still answers every read — the
        # roster, last month's slips — and would otherwise look ordinary right
        # up until Save is refused.
        "payroll_enabled": bool(settings.get("payroll_enabled")),
        "payroll_enabled_on": settings.get("payroll_enabled_on"),
    })


def _firm_employees(db, firm_id: str) -> list[dict]:
    """Every employee of the firm, leavers included: id, name, designation, client and nothing else. The CALLER narrows them to
    the clients the user is assigned to (`filter_by_client`), in the handler, where the client-scope audit can see it.

    The attendance and leave screens need a name beside a row and the client the row belongs to; they do not need a PAN,
    a salary or a bank account, and a read that served them would be handing those to a screen that never shows them. The
    columns are named here, in the query, so the column-existence guard reads them."""
    rows = fetch_all(
        lambda: db.table("payroll_employees").select("id, name, designation, client_id")
        .eq("firm_id", firm_id),
        "id", label="payroll_employees")
    rows.sort(key=lambda r: str(r.get("id") or ""))
    return rows


@router.get("/attendance-board")
def attendance_board(
    month: Annotated[MonthLabel, Query(description='Payroll month, e.g. "2026-08"')],
    # `Annotated` with a real default, so a direct call (a test, another handler) gets None and not the `Query` object.
    client_id: Annotated[Optional[str], Query(description="The client the screen was opened for, whose roster is included even when it is the firm's own practice")] = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The firm-wide attendance sheet for one month: every employee the caller may see, and the attendance rows entered.

    The Attendance screen used to read `payroll_employees` and `attendance` straight from PostgREST (POST-A-010). This is
    exactly what it loaded: the employees (leavers included, four columns) and the month's rows, both in the server's own
    pages and both narrowed to the clients the caller is assigned to. A row is an entered month; an employee with no row
    has none entered, and the screen says so (the per-client `GET /attendance` is the one that reports `entered`).

    THE PRACTICE'S OWN STAFF ARE ON THE SHEET ONLY WHEN THE PRACTICE IS NAMED (POST-A-532). The firm-wide sheet is the firm's
    clients' and leaves the practice out (guardrail G2). But this screen is the one editor of attendance, and a client's Payroll
    page links to it with its own client and month; opened that way for the practice, by a Partner, it must show the practice's
    roster or the firm's own staff could have no attendance entered at all. `client_id` adds that one client's roster to the
    sheet, after the scope check and the practice check, and the answer says so (`practice_client_id`) so the screen can name it."""
    try:
        year, mon = attendance_domain.parse_month(month)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    db = _db()
    if not db:
        return api_response(True, {"month": month, "employees": [], "attendance": [], "practice_client_id": None})
    firm_id = current_user["firm_id"]
    everyone = _firm_employees(db, firm_id)
    employees = _the_firms_clients_only(current_user, everyone)
    practice_client_id = _the_practice_when_named(current_user, client_id)
    if practice_client_id:
        employees = employees + [e for e in everyone if str(e.get("client_id") or "") == practice_client_id]
    reach = {str(e["id"]) for e in employees}
    rows = fetch_all(
        lambda: db.table("attendance").select(
            "id, employee_id, working_days, days_present, casual_leaves, sick_leaves, earned_leaves, other_leaves")
        .eq("firm_id", firm_id).eq("month", mon).eq("year", year),
        "id", label="attendance")
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record_for_clients(current_user, (e.get("client_id") for e in employees), kind="payroll",
                                            what="each employee's attendance", route="/api/payroll/attendance-board")
    return api_response(True, {
        "month": month,
        "employees": employees,
        "attendance": [r for r in rows if str(r.get("employee_id")) in reach],
        # The practice's client id when its roster was added because the practice was named, else null. Always present.
        "practice_client_id": practice_client_id,
    })


@router.get("/leave-ledger")
def leave_ledger(
    year: int = Query(..., ge=2000, le=2100, description="The calendar year the rows are kept under, e.g. 2026"),
    *,
    client_id: Annotated[Optional[str], Query(description="The client the screen was opened for, whose staff are included even when it is the firm's own practice")] = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """One line per employee the caller may see: the leave entitlement recorded for the year, and the leave taken in it.

    The Attendance screen's Leave tab used to read `leave_balances` and a year of `attendance` straight from PostgREST
    and add the days taken up in the browser (POST-A-010). The sum is the server's now, over every attendance row of the
    year in its own pages (an unpaged read stopped at a thousand rows and the total came out SHORT, which overstates the
    balance left to everybody past the cut). An entitlement nobody recorded is `null`, never a default: nothing in this
    product accrues leave, so there is no figure to derive."""
    db = _db()
    if not db:
        return api_response(True, {"year": year, "rows": []})
    firm_id = current_user["firm_id"]
    everyone = _firm_employees(db, firm_id)
    employees = _the_firms_clients_only(current_user, everyone)
    # The practice's own staff, when the sheet was opened for the practice by a Partner (see `attendance_board`): the Leave
    # tab draws only the lines it is sent, so without this the firm's own staff could have no entitlement recorded.
    practice_client_id = _the_practice_when_named(current_user, client_id)
    if practice_client_id:
        employees = employees + [e for e in everyone if str(e.get("client_id") or "") == practice_client_id]
    # The lines are built from the employees in reach, so a balance or an attendance row of anyone else is never looked up.
    balances = {
        str(b.get("employee_id")): b
        for b in fetch_all(
            lambda: db.table("leave_balances").select(
                "id, employee_id, casual_leave_balance, sick_leave_balance, earned_leave_balance")
            .eq("firm_id", firm_id).eq("year", year),
            "id", label="leave_balances")}
    used: dict[str, dict[str, int]] = {}
    for a in fetch_all(
            lambda: db.table("attendance").select("id, employee_id, casual_leaves, sick_leaves, earned_leaves")
            .eq("firm_id", firm_id).eq("year", year),
            "id", label="attendance"):
        taken = used.setdefault(str(a.get("employee_id")), {"casual": 0, "sick": 0, "earned": 0})
        taken["casual"] += a.get("casual_leaves") or 0
        taken["sick"] += a.get("sick_leaves") or 0
        taken["earned"] += a.get("earned_leaves") or 0
    rows = []
    for e in employees:
        key = str(e["id"])
        recorded = balances.get(key) or {}
        taken = used.get(key) or {"casual": 0, "sick": 0, "earned": 0}
        rows.append({
            "id": recorded.get("id"),
            "employee_id": e["id"],
            "year": year,
            "casual_leave_balance": recorded.get("casual_leave_balance"),
            "sick_leave_balance": recorded.get("sick_leave_balance"),
            "earned_leave_balance": recorded.get("earned_leave_balance"),
            "casual_used": taken["casual"],
            "sick_used": taken["sick"],
            "earned_used": taken["earned"],
        })
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record_for_clients(current_user, (e.get("client_id") for e in employees), kind="payroll",
                                            what="each employee's leave", route="/api/payroll/leave-ledger")
    return api_response(True, {"year": year, "rows": rows})


def _attendance_is_locked(db, firm_id: str, client_id: str, month: str) -> Optional[str]:
    """The status of a released run for this client-month, or None.

    Attendance is what the slips were computed FROM. Editing it under a
    finalised run does not change a single figure on that run — the slips are
    stored — it just makes the inputs stop explaining the output, and the ECR's
    NCP days stop agreeing with the attendance somebody can now read. Refused
    rather than allowed-and-warned, because nothing downstream re-reads it.
    """
    run = (db.table("payroll_runs").select("status")
           .eq("firm_id", firm_id).eq("client_id", client_id).eq("month", month)
           .maybe_single().execute().data)
    status = (run or {}).get("status")
    return status if status in _PAYROLL_RELEASED else None


@router.put("/attendance")
def put_attendance(
    body: AttendanceIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record attendance for the employees in this request, and no others.

    ONLY THE EMPLOYEES SENT. The old page saved its whole editor, which seeded a
    default 26/26 row for everybody with none — so one Save asserted a confident
    full month for the entire firm and there was never a gap to report again.

    Validated and refused WHOLE (domain/payroll/attendance.py): a partial write
    leaves some of a client-month saved and some not, and the ones that failed
    are then indistinguishable from the ones nobody entered.
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)

    if db:
        locked = _attendance_is_locked(db, firm_id, body.client_id, body.month)
        if locked:
            raise HTTPException(
                status_code=409,
                detail=(f"Payroll for {body.month} is {locked}. Its payslips were "
                        f"computed from this attendance and are already posted, so "
                        f"changing it now would leave the inputs disagreeing with "
                        f"the payslips and the ECR. Reverse the run first."))
        roster = {str(e["id"]): (e.get("name") or "") for e in
                  _client_roster(db, firm_id, body.client_id)}
    else:
        roster = {}

    sent_ids = [str(r.employee_id or "").strip() for r in body.rows]
    if db:
        # A row for somebody else's employee would be written under this firm's
        # id and be invisible to the client it actually belongs to.
        strangers = sorted({i for i in sent_ids if i and i not in roster})
        if strangers:
            raise HTTPException(
                status_code=422,
                detail=("These employees are not on this client's roster: "
                        + ", ".join(strangers)))

    try:
        rows = attendance_domain.build_rows(
            [r.model_dump() for r in body.rows], period=body.month,
            names_by_id=roster)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    year, mon = attendance_domain.parse_month(body.month)
    # UTC on disk, as every timestamptz in this schema is. CLAUDE.md's IST
    # rule is about REPORTING a time, not storing one.
    stamped = datetime.now(timezone.utc).isoformat()
    if not db:
        for row in rows:
            _MOCK_ATTENDANCE[(firm_id, body.client_id, body.month, row.employee_id)] = {
                **row.as_write(), "entered_at": stamped}
        return api_response(True, {"client_id": body.client_id, "month": body.month,
                                   "saved": len(rows)})

    db.table("attendance").upsert(
        [{"firm_id": firm_id, "month": mon, "year": year,
          "entered_by": current_user.get("id"), "entered_at": stamped,
          **row.as_write()} for row in rows],
        on_conflict="employee_id,month,year").execute()

    timeline_service.log(
        body.client_id, "work", "Attendance Entered",
        f"Attendance recorded for {len(rows)} employee(s) for {body.month}",
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {"client_id": body.client_id, "month": body.month,
                               "saved": len(rows)})


_MOCK_LEAVE_BALANCES: dict[tuple, dict] = {}


@router.put("/leave-balance")
def put_leave_balance(
    body: LeaveBalanceIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record one employee's leave allotment for a calendar year (POST-A-235).

    The attendance screen used to upsert `leave_balances` straight over PostgREST, where the only rule was the ROLE (a
    Manager passed, whatever the per-person grid said about payroll:write). It asks the grid here, like every other payroll
    write, and migration 515 takes the signed-in write away.

    The employee is resolved first and refused as "no such employee" when it is not in the caller's firm or client scope.
    A row of three empty boxes is refused: it would say "recorded" and hold no entitlement (migration 428). The change is
    written to the audit log with what it replaced, because an entitlement is what the leave in a payslip is judged against.
    """
    db = _db()
    firm_id = current_user["firm_id"]
    _assert_employee_scope(db, current_user, body.employee_id)

    allotment = {
        "casual_leave_balance": body.casual_leave_balance,
        "sick_leave_balance": body.sick_leave_balance,
        "earned_leave_balance": body.earned_leave_balance,
    }
    if all(v is None for v in allotment.values()):
        raise HTTPException(
            status_code=422,
            detail=("Give at least one of casual, sick or earned leave. A row with none of them would say the allotment was "
                    "recorded and hold no entitlement."))

    if not db:
        key = (firm_id, body.employee_id, body.year)
        _MOCK_LEAVE_BALANCES[key] = {"firm_id": firm_id, "employee_id": body.employee_id, "year": body.year, **allotment}
        return api_response(True, _MOCK_LEAVE_BALANCES[key])

    before = (db.table("leave_balances")
              .select("id, casual_leave_balance, sick_leave_balance, earned_leave_balance")
              .eq("firm_id", firm_id).eq("employee_id", body.employee_id).eq("year", body.year)
              .limit(1).execute().data) or []
    saved = (db.table("leave_balances")
             .upsert({"firm_id": firm_id, "employee_id": body.employee_id, "year": body.year,
                      "casual_leave_balance": allotment["casual_leave_balance"],
                      "sick_leave_balance": allotment["sick_leave_balance"],
                      "earned_leave_balance": allotment["earned_leave_balance"]},
                     on_conflict="employee_id,year")
             .execute().data) or []
    row = saved[0] if saved else {}
    old = {k: before[0].get(k) for k in allotment} if before else None
    from services.audit_service import log_event
    log_event(
        firm_id, "leave_balance", str(row.get("id") or body.employee_id), "update" if before else "create",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data=old, new_data={"employee_id": body.employee_id, "year": body.year, **allotment},
    )
    return api_response(True, row)


#: What an opening position carries and what it does not, in words the screen shows beside the form (POST-A-082).
_OPENING_CARRIES = ("The months already paid, the gross, the tax withheld, the employee's and employer's PF and ESI and the "
                    "professional tax, for the part of the financial year before this product ran payroll for the client, "
                    "as read off the old system. The tax calculation, the spreading of the year's tax over the months left and the ESI coverage "
                    "rule read it.")
_OPENING_DOES_NOT_CARRY = (
    "It is not a payroll run: nothing is posted to the ledger, no payslip is made and nothing is remitted from it. It holds no "
    "salary or tax of another employer (Form 12B or Form 122): that is a different fact, recorded under Other employers. It holds no gratuity or leave-"
    "encashment exemption already used. The year's salary detail (Annexure II) counts it with the months run here and says how much "
    "came from it; a quarter's own statement cannot, because a position is one total and not a month's figure, so tax deducted in "
    "that quarter before the first month here is added from the old system. A payroll run already released keeps the figures it "
    "was computed with.")


def _roster_all(db, firm_id: str, client_id: str) -> dict:
    return {str(e["id"]): e for e in (db.table("payroll_employees")
                                      .select("id, name, status, joining_date")
                                      .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []}


@router.get("/opening-positions")
def get_opening_positions(
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The client's opening positions for a financial year, the employees who have none, and what a position does and does not carry."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"client_id": client_id, "financial_year": financial_year, "rows": [], "without": [],
                                   "carries": _OPENING_CARRIES, "does_not_carry": _OPENING_DOES_NOT_CARRY})
    roster = _roster_all(db, firm_id, client_id)
    rows = _opening_positions(db, firm_id, client_id, financial_year)
    have = {str(r["employee_id"]) for r in rows}
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's opening position for the year",
                                route="/api/payroll/opening-positions", client_id=client_id)
    return api_response(True, {
        "client_id": client_id, "financial_year": financial_year,
        "rows": [{**r, "employee_name": (roster.get(str(r["employee_id"])) or {}).get("name")} for r in rows],
        "without": [{"employee_id": i, "employee_name": e.get("name"), "joining_date": e.get("joining_date")}
                    for i, e in roster.items() if i not in have and e.get("status") == "active"],
        "carries": _OPENING_CARRIES, "does_not_carry": _OPENING_DOES_NOT_CARRY,
    })


@router.put("/opening-positions")
def put_opening_positions(
    body: OpeningPositionsIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record (or replace) each named employee's opening position. Refused whole, with every problem at once.

    Validated by `domain/payroll/opening_position.validate` against the employee's joining date, and refused for an employee who
    already has a released payslip in a month before the first month (that month would be counted twice). Posts nothing.
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"client_id": body.client_id, "saved": len(body.rows)})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    roster = _roster_all(db, firm_id, body.client_id)
    # An employee id the request names is refused unless it is on this client's roster (read by firm and client above).
    strangers = [f"Row {i}: that employee is not on this client's roster." for i, r in enumerate(body.rows, start=1)
                 if str(r.employee_id) not in roster]
    if strangers:
        raise HTTPException(status_code=422, detail=" ".join(strangers))
    problems, prepared = _opening_problems(roster, list(enumerate(body.rows, start=1)), by_row=False)
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))
    clashes = _opening_clashes_with_released_runs(db, firm_id, body.client_id, roster, prepared)
    if clashes:
        raise HTTPException(status_code=409, detail=clashes[0])
    _write_opening_positions(db, current_user, body.client_id, prepared)
    return api_response(True, {"client_id": body.client_id, "saved": len(prepared), "does_not_carry": _OPENING_DOES_NOT_CARRY})


def _opening_problems(roster: dict, numbered: list, *, by_row: bool) -> tuple[list[str], list[dict]]:
    """Every problem with these positions, and the rows to write. `numbered` is [(row number, OpeningPositionIn)]. The form names an
    employee by name; the file (`by_row`) by its spreadsheet row and the name, so the CA can find the line."""
    problems: list[str] = []
    prepared: list[dict] = []
    seen: set = set()
    for i, r in numbered:
        name = (roster.get(str(r.employee_id)) or {}).get("name")
        who = (f"Row {i} ({name})" if name else f"Row {i}") if by_row else (name or f"row {i}")
        if str(r.employee_id) not in roster:
            problems.append(f"Row {i}: that employee is not on this client's roster.")
            continue
        fy = _fy_for_month(r.first_month_here[:7])
        if not fy or len(r.first_month_here) != 7:
            problems.append(f"{who}: the first month is not a month (use YYYY-MM).")
            continue
        if (str(r.employee_id), fy) in seen:
            problems.append(f"{who}: named twice for {fy}.")
            continue
        seen.add((str(r.employee_id), fy))
        data = r.model_dump()
        for msg in opening_domain.validate(data, fy=fy, joining_date=roster[str(r.employee_id)].get("joining_date")):
            problems.append(f"{who}: {msg}")
        prepared.append({**data, "financial_year": fy, "first_month_here": f"{r.first_month_here}-01"})
    return problems, prepared


def _opening_clashes_with_released_runs(db, firm_id: str, client_id: str, roster: dict, prepared: list[dict]) -> list[str]:
    """A month this product has already RELEASED for the employee, before the first month, would be counted twice."""
    out: list[str] = []
    for fy in sorted({p["financial_year"] for p in prepared}):
        runs = (db.table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("status", list(_PAYROLL_RELEASED)).execute().data) or []
        by_run = {r["id"]: r["month"] for r in runs if r.get("month") and _fy_for_month(r["month"]) == fy}
        if not by_run:
            continue
        slips = (db.table("payroll_slips").select("run_id, employee_id").in_("run_id", list(by_run)).execute().data) or []
        for p in prepared:
            if p["financial_year"] != fy:
                continue
            clash = sorted(by_run[sl["run_id"]] for sl in slips
                           if str(sl["employee_id"]) == str(p["employee_id"]) and by_run[sl["run_id"]] < p["first_month_here"][:7])
            if clash:
                out.append(
                    f"{roster[str(p['employee_id'])].get('name')} already has a released payslip for {', '.join(clash)}, before "
                    f"the first month {p['first_month_here'][:7]}: those months would be counted twice. Make the first month the "
                    f"earliest month this product ran, or leave this employee's position out.")
    return out


def _write_opening_positions(db, current_user: dict, client_id: str, prepared: list[dict]) -> None:
    firm_id = current_user["firm_id"]
    stamped = datetime.now(timezone.utc).isoformat()
    for p in prepared:
        before = (db.table("payroll_opening_positions").select("id, first_month_here, months_paid, gross_paise, tds_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                  .eq("employee_id", p["employee_id"]).eq("financial_year", p["financial_year"]).limit(1).execute().data) or []
        db.table("payroll_opening_positions").upsert(
            {"firm_id": firm_id, "client_id": client_id, "employee_id": p["employee_id"],
                           "financial_year": p["financial_year"], "first_month_here": p["first_month_here"],
                           "months_paid": p["months_paid"], "gross_paise": p["gross_paise"], "tds_paise": p["tds_paise"],
                           "pf_employee_paise": p["pf_employee_paise"], "pf_employer_paise": p["pf_employer_paise"],
                           "esi_employee_paise": p["esi_employee_paise"], "esi_employer_paise": p["esi_employer_paise"],
                           "pt_paise": p["pt_paise"],
                           "esi_contributed_earlier_in_period": p["esi_contributed_earlier_in_period"],
                           "source_note": p["source_note"], "entered_by": current_user.get("id"), "updated_at": stamped},
            on_conflict="firm_id,client_id,employee_id,financial_year").execute()
        from services.audit_service import log_event
        log_event(firm_id, "payroll_opening_position", str(p["employee_id"]), "update" if before else "create",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  old_data=before[0] if before else None, new_data=p,
                  metadata={"client_id": client_id, "financial_year": p["financial_year"]})
    timeline_service.log(
        client_id, "work", "Payroll Opening Positions Recorded",
        f"{len(prepared)} payroll opening position(s) recorded", "info", firm_id=firm_id,
        entity_type="client", entity_id=client_id, actor_id=current_user.get("auth_user_id"))


@router.post("/opening-positions/import")
def import_opening_positions(
    body: OpeningPositionsImportIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """A spreadsheet of opening positions, read and decided here as a whole and refused as a whole (POST-A-082, part 2).

    The browser sends the file's cells as text; `domain/payroll/opening_position_import.read` turns them into the rows the form's own
    PUT takes, naming each employee by its code, and then the file is asked exactly what the form is asked (the months against the
    joining date, tax against gross, the ESI answer against its period, a released month before the first month). One problem
    anywhere and nothing is written; every problem comes back at once, keyed to the spreadsheet row. A dry run says what would be
    recorded and writes nothing. Posts nothing, makes no payslip and remits nothing, like the form.
    """
    assert_client_access(current_user, body.client_id)
    from domain.payroll import opening_position_import as reader

    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        result = reader.read(body.rows, employee_by_code={})
        return api_response(True, {"ok": result.ok, "problems": result.problems, "would_record": len(result.rows)})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    roster_rows = (db.table("payroll_employees").select("id, name, status, joining_date, employee_code")
                   .eq("firm_id", firm_id).eq("client_id", body.client_id).execute().data) or []
    roster = {str(e["id"]): e for e in roster_rows}
    from domain.payroll.employee_import import code_index
    result = reader.read(body.rows, employee_by_code=code_index(roster_rows))
    problems = list(result.problems)
    numbered = []
    for n, row in result.rows:
        try:
            numbered.append((n, OpeningPositionIn(**row)))
        except ValidationError as exc:
            problems.append(f"Row {n}: " + "; ".join(str(e.get("msg")) for e in exc.errors()))
    more, prepared = _opening_problems(roster, numbered, by_row=True)
    problems.extend(more)
    if not problems:
        problems.extend(_opening_clashes_with_released_runs(db, firm_id, body.client_id, roster, prepared))
    if problems:
        raise HTTPException(status_code=422, detail={
            "message": f"{len(problems)} problem(s); nothing was recorded.", "problems": problems})
    if body.dry_run:
        return api_response(True, {"ok": True, "problems": [], "would_record": len(prepared), "dry_run": True})
    _write_opening_positions(db, current_user, body.client_id, prepared)
    return api_response(True, {"ok": True, "problems": [], "recorded": len(prepared), "does_not_carry": _OPENING_DOES_NOT_CARRY})


@router.delete("/opening-positions/{employee_id}")
def delete_opening_position(
    employee_id: str,
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Take an employee's opening position back. A released run keeps what it was computed with; a draft is recomputed."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"deleted": 0})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, firm_id, client_id)
    _employee_of_client(db, current_user, employee_id, client_id)
    gone = (db.table("payroll_opening_positions").delete().eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("employee_id", employee_id).eq("financial_year", financial_year).execute().data) or []
    if not gone:
        raise HTTPException(status_code=404, detail="No opening position for that employee and year")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_opening_position", employee_id, "delete",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=gone[0], new_data=None, metadata={"client_id": client_id, "financial_year": financial_year})
    return api_response(True, {"deleted": len(gone)})


# ── Salary from another employer in the same year (POST-A-084, migration 901) ───────────────────────────────────────────
def _other_employer_notes(fy: str) -> dict:
    """What a record of another employer's salary is and is not, in the words the screen shows beside the form."""
    form, rule, section = other_employer_domain.form_for(fy)
    return {
        "form": form, "rule": rule, "section": section,
        "which_figure": (
            "Enter the salary the other employer reported for the year AFTER any exemption that employer allowed and BEFORE the "
            "standard deduction and professional tax: the deductions from salary are made once, on the year's total, here. If "
            "the paper shows income chargeable under the head Salaries, add back the standard deduction and professional tax "
            "it took off. Enter the tax that employer deducted, and any professional tax it deducted, separately."),
        "carries": (
            f"From the month the employee furnished it ({form}, {rule}; {section}), the salary is added to the year's "
            "estimated salary and the tax to what has already been deducted, and what is left is spread over this employer's "
            "remaining months. Professional tax the other employer deducted is allowed with this employer's where the regime "
            "allows it. The year's salary detail carries the salary and the tax in their own columns."),
        "does_not_carry": (
            "It is a fact about somebody else's payroll: nothing is posted to the ledger, no payslip is made and nothing is "
            "remitted from it, and it changes no contribution worked here. It is not the opening position, which is this "
            "employer's own pay before this product ran. Provident fund the other employer deducted is not read from here: it "
            "is claimed like the rest of the employee's savings, on their declaration. If the regime intimated here differs "
            "from the one the other employer applied, an exemption that employer allowed may not be available: enter the "
            "salary as it stands under the regime intimated here. A payroll run already released keeps the figures it was "
            "computed with; a draft takes the record in when it is recomputed."),
        "open_reading": (
            "Where the other employer deducted so much that its figures would LOWER this employer's monthly deduction below "
            "what its own salary bears, the month is withheld on this employer's salary alone and the run says so. Section "
            "392(4)(b) of the Income-tax Act 2025 says the tax deductible from salary shall not be reduced except for a "
            "house-property loss and tax deducted under other provisions of the Chapter, and whether that reaches another "
            "employer's particulars is not confirmed." if other_employer_domain.floor_applies(fy) else None),
    }


def _other_employer_row(db, firm_id: str, client_id: str, record_id: str) -> dict:
    """The record, read under the firm AND the client the caller named, so a missing record and one of another client say the
    same words. The caller has already asserted the client."""
    rows = _other_employer_query(db, firm_id, client_id).eq("id", record_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="That record of another employer's salary was not found.")
    return rows[0]


def _other_employer_values(db, current_user: dict, body: OtherEmployerSalaryIn, emp: dict, *,
                           replacing: Optional[dict] = None) -> dict:
    """The row to write, or the refusal: every problem at once (422), a record already there for that employer and period (409).
    `emp` is the employee as the HANDLER read it under the firm and the client; an uploaded proof must be a document of this
    client."""
    firm_id = current_user["firm_id"]
    data = body.model_dump()
    data["employer_name"] = (body.employer_name or "").strip()
    data["employer_tan"] = (body.employer_tan or "").strip().upper() or None
    problems = other_employer_domain.validate(data, fy=body.financial_year, today=ist_today())
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))
    same = [r for r in _other_employer_records(db, firm_id, body.client_id, body.financial_year)
            if str(r["employee_id"]) == str(body.employee_id) and str(r["id"]) != str((replacing or {}).get("id"))
            and str(r.get("employer_name") or "").strip().casefold() == data["employer_name"].casefold()
            and str(r.get("period_from"))[:10] == body.period_from and str(r.get("period_to"))[:10] == body.period_to]
    if same:
        raise HTTPException(
            status_code=409,
            detail=f"{emp.get('name') or 'This employee'} already has a record for {data['employer_name']} for that period in "
                   f"{body.financial_year}. Change that record, or give this one its own period.")
    values = {k: data[k] for k in ("employer_name", "employer_tan", "period_from", "period_to", "salary_paise", "tds_paise",
                                   "professional_tax_paise", "furnished_on")}
    values["source_note"] = (body.source_note or "").strip() or None
    if body.proof_attachments is not None:
        from services import named_row_ownership
        named_row_ownership.attachments_are_the_clients(db, firm_id, body.client_id, body.proof_attachments)
        values["proof_attachments"] = body.proof_attachments
    return values


@router.get("/other-employer-salary")
def get_other_employer_salary(
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """What each employee of the client furnished of salary from another employer in the year, and what a record does."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    notes = _other_employer_notes(financial_year)
    if not db:
        return api_response(True, {"client_id": client_id, "financial_year": financial_year, "rows": [], "employees": [], **notes})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    roster = _roster_all(db, firm_id, client_id)
    rows = sorted(_other_employer_records(db, firm_id, client_id, financial_year),
                  key=lambda r: (str((roster.get(str(r["employee_id"])) or {}).get("name") or ""), str(r.get("period_from")),
                                 str(r.get("id"))))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's salary from another employer for the year",
                                route="/api/payroll/other-employer-salary", client_id=client_id)
    have = {str(r["employee_id"]) for r in rows}
    return api_response(True, {
        "client_id": client_id, "financial_year": financial_year,
        "rows": [{**r, "employee_name": (roster.get(str(r["employee_id"])) or {}).get("name")} for r in rows],
        # Who a record can be made for: the client's active roster (and anyone who already has one), read by firm and client.
        "employees": sorted(({"employee_id": i, "employee_name": e.get("name"), "joining_date": e.get("joining_date")}
                             for i, e in roster.items() if e.get("status") == "active" or i in have),
                            key=lambda e: (str(e["employee_name"] or ""), e["employee_id"])),
        **notes,
    })


@router.post("/other-employer-salary")
def record_other_employer_salary(
    body: OtherEmployerSalaryIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record what an employee furnished of salary from another employer in the year. Refused whole, with every problem at once.
    Posts nothing; a draft run takes it in when it is recomputed."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"client_id": body.client_id, "saved": 1})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    emp = _employee_of_client(db, current_user, body.employee_id, body.client_id, "id, name")
    values = _other_employer_values(db, current_user, body, emp)
    row = (db.table("payroll_other_employer_salary").insert({
        "firm_id": firm_id, "client_id": body.client_id, "employee_id": body.employee_id,
        "financial_year": body.financial_year, **values, "entered_by": current_user.get("id"),
    }).execute().data or [{}])[0]
    from services.audit_service import log_event
    log_event(firm_id, "payroll_other_employer_salary", str(row.get("id") or body.employee_id), "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=None, new_data={"employee_id": body.employee_id, "financial_year": body.financial_year, **values},
              metadata={"client_id": body.client_id, "financial_year": body.financial_year})
    timeline_service.log(
        body.client_id, "work", "Salary From Another Employer Recorded",
        "Salary an employee reported from another employer was recorded for the year's tax", "info", firm_id=firm_id,
        entity_type="client", entity_id=body.client_id, actor_id=current_user.get("auth_user_id"))
    return api_response(True, {**row, **_other_employer_notes(body.financial_year)})


@router.put("/other-employer-salary/{record_id}")
def change_other_employer_salary(
    record_id: str,
    body: OtherEmployerSalaryIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Replace a record's particulars. The employee and the year it belongs to do not change: take the record back and record
    it again for those. A released run keeps what it was computed with."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"client_id": body.client_id, "saved": 1})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    emp = _employee_of_client(db, current_user, body.employee_id, body.client_id, "id, name")
    before = _other_employer_row(db, firm_id, body.client_id, record_id)
    if str(before["employee_id"]) != str(body.employee_id) or before["financial_year"] != body.financial_year:
        raise HTTPException(status_code=422, detail="A record keeps its employee and its financial year. Take this one back and "
                                                    "record it again for the other.")
    values = _other_employer_values(db, current_user, body, emp, replacing=before)
    saved = (db.table("payroll_other_employer_salary")
             .update({**values, "updated_at": datetime.now(timezone.utc).isoformat()})
             .eq("id", record_id).eq("firm_id", firm_id).eq("client_id", body.client_id).execute().data) or []
    if not saved:
        raise HTTPException(status_code=404, detail="That record of another employer's salary was not found.")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_other_employer_salary", record_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={k: before.get(k) for k in values}, new_data=values,
              metadata={"client_id": body.client_id, "financial_year": body.financial_year})
    return api_response(True, {**saved[0], **_other_employer_notes(body.financial_year)})


@router.delete("/other-employer-salary/{record_id}")
def delete_other_employer_salary(
    record_id: str,
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Take a record back. A released run keeps what it was computed with; a draft is recomputed."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"deleted": 0})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, firm_id, client_id)
    gone = (db.table("payroll_other_employer_salary").delete().eq("id", record_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).execute().data) or []
    if not gone:
        raise HTTPException(status_code=404, detail="That record of another employer's salary was not found.")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_other_employer_salary", record_id, "delete",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=gone[0], new_data=None,
              metadata={"client_id": client_id, "financial_year": gone[0].get("financial_year")})
    return api_response(True, {"deleted": len(gone)})


@router.get("/one-time-earnings")
def get_one_time_earnings(
    client_id: str,
    month: MonthLabel,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """This client-month's one-time earnings, and what the statute says of each.

    `divergence` is the sentence where a saved row disagrees with the statutory
    default — a CA may know something the default cannot, but a disagreement in
    what the ECR and the ESIC return are built from should be VISIBLE rather
    than silent.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    if not db:
        rows = [r for (f, c, m, _eid), r in _MOCK_ONE_TIME.items()
                if f == firm_id and c == client_id and m == month]
    else:
        rows = (db.table("payroll_one_time_earnings")
                .select("id, employee_id, kind, label, amount_paise, quantity, rate_paise, pf_wages, "
                        "esi_wages, taxable, payment_interval_months, note, "
                        "entered_by, entered_at")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("month", f"{month}-01")
                .execute().data) or []

    by_hour = [r for r in rows if r.get("kind") == "overtime" and r.get("rate_paise") is not None]
    wages = _wages_of_a_month(db, firm_id, client_id, month) if db and by_hour and one_time_domain.governed_by_code(month) else {}
    out = []
    for r in rows:
        name, a_month = wages.get(str(r["employee_id"]), ("", 0)) if r in by_hour else ("", 0)
        low = overtime.below_the_least(name, r["rate_paise"], a_month) if a_month else None
        out.append({**r, "divergence": " ".join(x for x in (one_time_domain.divergence_note(r, month), low) if x) or None})

    b = one_time_domain.bundle(rows)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's one-time earnings",
                                route="/api/payroll/one-time-earnings", client_id=client_id)
    return api_response(True, {
        "client_id": client_id, "month": month, "rows": out,
        "total_paise": b.total_paise,
        "pf_wages_paise": b.pf_wages_paise,
        "esi_wages_paise": b.esi_wages_paise,
        "taxable_paise": b.taxable_paise,
        "locked": (_attendance_is_locked(db, firm_id, client_id, month) is not None
                   if db else False),
        # Migration 332. Reported here as well as on the attendance read,
        # because this is the tab the switch lives on and a client payroll is
        # off for still answers every read — the screen would look ordinary
        # right up until Save is refused.
        "payroll_enabled": bool(
            (_payroll_settings(db, firm_id, client_id) or {}).get("payroll_enabled")),
        "kinds": list(one_time_domain.KINDS),
    })


def _wages_of_a_month(db, firm_id: str, client_id: str, month: str) -> dict[str, tuple[str, int]]:
    """Employee id -> (name, the month's wages by the Code's definition at the rate of pay in force), overtime and loss of pay left out: what a rate of overtime is
    measured by. Where the client has not recorded which reading of the one-half test it follows, the higher of the two, so a rate below either is said."""
    year, number = attendance_domain.parse_month(month)
    last = date(year, number, calendar.monthrange(year, number)[1])
    staff = fetch_all(lambda: db.table("payroll_employees").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "active"),
                      label="payroll.overtime_staff")
    client_pf, revisions = _client_pf(db, firm_id, client_id), _salary_in_force(db, firm_id, client_id, month)
    out = {}
    for emp in _with_the_months_own_items(db, firm_id, client_id, month, staff):
        found = _gratuity_wages(_pay_in_force(emp, revisions), last, client_pf)
        out[str(emp["id"])] = (str(emp.get("name") or "An employee"), max(found.get("code_wages_paise") or 0, found.get("code_wages_other_reading_paise") or 0))
    return out


@router.get("/one-time-earnings/overtime-rates")
def overtime_rates(client_id: str, month: MonthLabel, current_user: dict = Depends(rbac("payroll", "read"))):
    """The least an hour of overtime may be paid at for each employee in this month: twice the normal rate (section 14 of the Code on Wages, 2019)."""
    assert_client_access(current_user, client_id)
    assert_practice_payroll_is_the_partners(client_id, current_user)
    db, governed = _db(), one_time_domain.governed_by_code(month)
    wages = _wages_of_a_month(db, current_user["firm_id"], client_id, month) if db and governed else {}
    personal_data_access.record(current_user, kind="payroll", what="the least overtime rate of each employee",
                                route="/api/payroll/one-time-earnings/overtime-rates", client_id=client_id)
    return api_response(True, {
        "month": month,
        "how": overtime.HOW_THE_RATE_IS_WORKED if governed else overtime.BEFORE_THE_CODE,
        "rates": [{"employee_id": i, "least_rate_paise": overtime.least_rate_paise(w)} for i, (_name, w) in wages.items() if w > 0]})


@router.put("/one-time-earnings")
@audited("payroll_one_time_earnings", "update")
def put_one_time_earnings(
    body: OneTimeEarningsIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Replace this client-month's one-time earnings for the employees named.

    REPLACE, PER EMPLOYEE. An employee named in `cleared_employee_ids` has their earnings for
    the month cleared; an employee not sent at all is untouched. Upserting row
    by row instead would make "I deleted the duplicate bonus" impossible to
    express, and keying on (employee, month, kind) would make two separate
    incentives in one month collide into one.

    Refused whole, like attendance: a partial write leaves half a client-month
    saved with nothing on the screen saying which half.
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)

    if db:
        # The same refusal attendance carries, for the same reason: the slips
        # are STORED, so editing the inputs under a released run does not change
        # a figure — it just stops the inputs explaining the output, and stops
        # the ECR's PF wages agreeing with anything a CA can now read.
        locked = _attendance_is_locked(db, firm_id, body.client_id, body.month)
        if locked:
            raise HTTPException(
                status_code=409,
                detail=(f"Payroll for {body.month} is {locked}. Its payslips already "
                        f"carry these earnings, so changing them now would leave the "
                        f"inputs disagreeing with the payslips, the ECR and the "
                        f"ledger. Reverse the run first."))
        roster = {str(e["id"]) for e in _client_roster(db, firm_id, body.client_id)}
        strangers = sorted({str(i or "").strip() for i in (*(r.employee_id for r in body.rows), *body.cleared_employee_ids)}
                           - roster - {""})
        if strangers:
            raise HTTPException(
                status_code=422,
                detail=("These employees are not on this client's roster: "
                        + ", ".join(strangers)))

    try:
        attendance_domain.parse_month(body.month)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    # Whole-request validation. Every problem at once, addressed to a row a CA
    # can find on the screen, rather than the first one the loop happens to hit.
    rows = [one_time_domain.worked(r.model_dump()) for r in body.rows]
    problems = [f"Row {i}: {msg}" for i, r in enumerate(rows, start=1) for msg in one_time_domain.validate(r)]
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))

    touched = sorted({str(i).strip() for i in (*(r["employee_id"] for r in rows), *body.cleared_employee_ids)})
    stamped = datetime.now(timezone.utc).isoformat()

    if not db:
        for key in list(_MOCK_ONE_TIME):
            f, c, m, _rid = key
            if (f, c, m) == (firm_id, body.client_id, body.month) and \
               str(_MOCK_ONE_TIME[key].get("employee_id")) in touched:
                del _MOCK_ONE_TIME[key]
        for i, r in enumerate(rows):
            _MOCK_ONE_TIME[(firm_id, body.client_id, body.month, f"mock-ote-{i}")] = {
                "id": f"mock-ote-{i}", **{k: r[k] for k in ("label", "quantity", "rate_paise", "payment_interval_months", "note", "pf_wages", "esi_wages", "taxable")},
                "employee_id": str(r["employee_id"]).strip(), "kind": r["kind"].strip().lower(), "amount_paise": int(r["amount_paise"]), "entered_at": stamped,
            }
        return api_response(True, {"client_id": body.client_id, "month": body.month,
                                   "saved": len(body.rows),
                                   "employees_touched": len(touched)})

    # Delete-then-insert, scoped to the employees in the request. Not a
    # transaction — PostgREST exposes none here — so the insert is attempted
    # first for a single employee's worth of rows only after that employee's
    # rows are gone, and a failure leaves the month emptier rather than
    # doubled. Duplicated earnings are the worse outcome: they are paid.
    for i in range(0, len(touched), 200):
        (db.table("payroll_one_time_earnings").delete()
         .eq("firm_id", firm_id).eq("client_id", body.client_id)
         .eq("month", f"{body.month}-01")
         .in_("employee_id", touched[i:i + 200]).execute())

    if rows:
        db.table("payroll_one_time_earnings").insert(
            [{"firm_id": firm_id, "client_id": body.client_id,
              "month": f"{body.month}-01",
              "employee_id": str(r["employee_id"]).strip(),
              "kind": r["kind"].strip().lower(),
              "label": r["label"],
              "amount_paise": int(r["amount_paise"]),
              "quantity": None if r["quantity"] is None else str(r["quantity"]),
              "rate_paise": r["rate_paise"],
              "pf_wages": bool(r["pf_wages"]),
              "esi_wages": bool(r["esi_wages"]),
              "taxable": bool(r["taxable"]),
              "payment_interval_months": r["payment_interval_months"],
              "note": r["note"],
              "entered_by": current_user.get("id"),
              "entered_at": stamped} for r in rows]).execute()

    timeline_service.log(
        body.client_id, "work", "Payroll Earnings Recorded",
        f"{len(body.rows)} one-time earning(s) recorded for {body.month}",
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {"client_id": body.client_id, "month": body.month,
                               "saved": len(body.rows),
                               "employees_touched": len(touched)})


@router.get("/one-time-earnings/defaults")
def one_time_earning_defaults(
    kind: str,
    payment_interval_months: Optional[int] = None,
    month: OptionalMonthLabel = None,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What the three Acts say about this kind of payment, with the reasoning.

    A PROPOSAL for the form to prefill, not a decision. The row stores what was
    saved, because the interval test means "an incentive" answers differently at
    two clients and because a slip has to stay readable after these defaults
    change.
    """
    if month is not None and not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month):
        raise HTTPException(status_code=422, detail="The month is written YYYY-MM, for example 2026-12.")
    try:
        # `month` decides which law answers (POST-A-751): the Code's s.2(88) for a month from 21-11-2025.
        d = one_time_domain.statutory_defaults(kind, payment_interval_months,
                                               code_governs=one_time_domain.governed_by_code(month), month=month)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return api_response(True, {
        "kind": kind, "payment_interval_months": payment_interval_months, "month": month,
        "pf_wages": d.pf_wages, "esi_wages": d.esi_wages, "taxable": d.taxable,
        "reason": d.reason,
    })


@router.put("/attendance/settings")
@audited("payroll_settings", "update")
def put_payroll_settings(
    body: PayrollSettingsIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record the day of the month this client has agreed to send inputs by.

    PATCH-shaped like the statutory identity: an explicit null clears the
    cut-off, which is a firm saying it has no agreed date — different from not
    saying, and the read reports the two differently.
    """
    assert_client_access(current_user, body.client_id)
    sent = body.model_dump(exclude_unset=True)
    update: dict[str, Any] = {k: sent[k] for k in ("inputs_due_day", "note", "employer_pf_in_half_test") if k in sent}
    if not update:
        raise HTTPException(status_code=422, detail="Nothing was sent to record.")
    if isinstance(update.get("note"), str):
        update["note"] = update["note"].strip() or None

    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        row = {**_MOCK_PAYROLL_SETTINGS.get((firm_id, body.client_id), {}), **update}
        _MOCK_PAYROLL_SETTINGS[(firm_id, body.client_id)] = row
        return api_response(True, {"client_id": body.client_id, **row})

    # Inline, not a payload variable, so the fixed column names are readable to
    # tests/test_backend_columns_exist_pg.py — see its MAX_UNREADABLE note.
    row = (db.table("client_payroll_settings")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "updated_by": current_user.get("id"), **update},
                   on_conflict="firm_id,client_id").execute().data or [{}])[0]
    return api_response(True, {"client_id": body.client_id,
                               "inputs_due_day": row.get("inputs_due_day"),
                               "note": row.get("note"),
                               "employer_pf_in_half_test": row.get("employer_pf_in_half_test")})


@router.get("/wage-definition")
def payroll_wage_definition(
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The one point the definition of wages leaves to the employer: its two readings with their sources, and the recorded answer (POST-A-768)."""
    assert_client_access(current_user, client_id)
    return api_response(True, {
        "client_id": client_id,
        "employer_pf_in_half_test": _client_pf(_db(), current_user["firm_id"], client_id).employer_pf_counted,
        "question": wage_base.EMPLOYER_PF_QUESTION,
        "readings": list(wage_base.EMPLOYER_PF_READINGS),
        "note": wage_base.EMPLOYER_PF_NOTE,
    })


@router.get("/client-states")
def payroll_client_states(
    month: Annotated[OptionalMonthLabel, Query(description='Payroll month, e.g. "2026-08". Defaults to the current IST month.')] = None,
    *,
    client_id: Annotated[Optional[str], Query(description="The client whose Payroll page is asking, whose line is included even when it is the firm's own practice")] = None,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Where every client of this firm stands on one payroll month.

    THE PRACTICE'S OWN LINE IS IN THE ANSWER ONLY WHEN THE PRACTICE ASKS (POST-A-532). A client's Payroll page reads its
    own line here to say whether payroll is switched on. The list leaves the practice out (G2), so the practice's own
    page found no line and said "Payroll is off" while every write succeeded. Named by a Partner, the practice's line
    is added; the firm-wide queue (no client named) never carries it.

    THE FIRM GRAIN. Every other payroll read in this router answers for ONE
    client, because that is where a month is completed. This one answers for the
    firm, because that is where a month is FOUND — and a CA firm's client list
    is the screen they actually open first.

    TWO QUERIES FOR THE WHOLE FIRM, not two per client. Both tables hold at most
    one row per client, so this is a few kilobytes whatever the firm's size; the
    per-client loop that would otherwise sit here is the shape
    docs/architecture/10-payroll.md's reporting rule exists to forbid.

    A client with payroll switched off is REPORTED, not omitted. "We do not run
    payroll for them" and "we do and have not started" are different answers,
    and a list that shows only the second cannot tell a CA which is which.

    SCOPED TO THE CALLER'S CLIENTS, not merely to their firm. This is the one
    payroll endpoint that answers for many clients at once, so it is also the
    one where firm scoping alone would be a leak: an Executive assigned to four
    clients would otherwise read the headcount and net pay of all forty. The
    filter is filter_by_client (core/authz.py), the same helper every other
    firm-wide list in this codebase uses, applied to the assembled rows rather
    than to each query — the rows are already keyed by client_id, and filtering
    once is both cheaper and impossible to apply to only half the data.
    """
    db = _db()
    firm_id = current_user["firm_id"]
    month = (month or ist_today().strftime("%Y-%m")).strip()

    if not db:
        return api_response(True, {"month": month, "clients": []})

    enabled = {}
    for row in ((db.table("client_payroll_settings")
                 .select("client_id, payroll_enabled, inputs_due_day")
                 .eq("firm_id", firm_id).execute().data) or []):
        enabled[str(row.get("client_id"))] = row

    runs = {}
    for row in ((db.table("payroll_runs")
                 .select("client_id, status, headcount, total_net_paise")
                 .eq("firm_id", firm_id).eq("month", month)
                 .execute().data) or []):
        runs[str(row.get("client_id"))] = row

    # The NAME, because a queue keyed by UUID is not a queue anybody can work.
    # A third small query for the whole firm rather than one per row, and rather
    # than making the browser fetch `clients` itself — this endpoint returns
    # finished rows, which is what docs/architecture/10-payroll.md's reporting
    # rule asks of a screen a bureau opens every morning.
    names = {}
    for row in ((db.table("clients").select("id, client_name")
                 .eq("firm_id", firm_id).execute().data) or []):
        names[str(row.get("id"))] = row.get("client_name")

    out = []
    for cid in sorted(set(enabled) | set(runs)):
        setting = enabled.get(cid) or {}
        run = runs.get(cid)
        out.append({
            "client_id": cid,
            # A client row that exists in payroll but not in `clients` is a
            # deleted client with payroll history. Named as such rather than
            # blank, because a blank cell reads as a rendering fault.
            "client_name": names.get(cid) or "(client no longer on file)",
            "payroll_enabled": bool(setting.get("payroll_enabled")),
            "inputs_due_day": setting.get("inputs_due_day"),
            # None means no run for this month — which for an ENABLED client is
            # "not started" and for a disabled one is simply not applicable.
            # Left as None rather than invented, so the screen can say which.
            "run_status": (run or {}).get("status"),
            "headcount": (run or {}).get("headcount"),
            "total_net_paise": (run or {}).get("total_net_paise"),
        })
    clients = _the_firms_clients_only(current_user, out)
    practice_client_id = _the_practice_when_named(current_user, client_id)
    if practice_client_id:
        clients = clients + [c for c in out if c["client_id"] == practice_client_id]
    return api_response(True, {"month": month, "clients": clients})


@router.get("/employee-exceptions")
def payroll_employee_exceptions(
    financial_year: Annotated[OptionalFYLabel, Query(
        description='e.g. "2026-27". Defaults to the current IST financial year.')] = None,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Which employees will make a statutory output fail, before it is built.

    THE EXCEPTION INDEX (docs/architecture/10-payroll.md, the People screen).

    Every statutory file payroll produces already refuses the rows it cannot
    honestly carry — the ECR a member with no UAN, the ESIC return an employee
    with no IP number, Form 24Q a deductee with no valid PAN (§206AA). Each
    refusal is correct and each happens AT FILE-BUILD TIME: on the 7th, when
    the CA is trying to file, having already finalised the run and posted the
    journal. The information was on the employee master all along.

    This asks the same questions of the roster instead, for the whole firm, at
    any time. It computes nothing and writes nothing.

    THE FIRM GRAIN, and therefore filter_by_client. Like /client-states this is
    one of the few payroll reads that answers for many clients at once, so firm
    scoping alone would be a leak: an Executive assigned to four clients would
    otherwise read the roster of all forty.

    FOUR QUERIES FOR THE WHOLE FIRM, not four per employee. What crosses the
    wire is bounded by headcount, not by transaction volume.
    """
    db = _db()
    firm_id = current_user["firm_id"]
    fy = financial_year or ist_fy_label()

    if not db:
        return api_response(True, {"financial_year": fy, "exceptions": [],
                                   "summary": {}, "employees_checked": 0})

    from domain.payroll import exceptions as exceptions_domain

    # Only clients payroll is actually switched on for. A client the firm does
    # not run payroll for has no statutory output to block, and listing their
    # staff would bury the employees somebody has to chase.
    enabled = {str(r.get("client_id")) for r in
               ((db.table("client_payroll_settings")
                 .select("client_id, payroll_enabled")
                 .eq("firm_id", firm_id).execute().data) or [])
               if r.get("payroll_enabled")}
    if not enabled:
        return api_response(True, {"financial_year": fy, "exceptions": [],
                                   "summary": {}, "employees_checked": 0})

    employees = (db.table("payroll_employees")
                 .select("id, client_id, name, pan, uan, esi_number, date_of_birth, "
                         "bank_account_no, bank_ifsc, pf_applicable, esi_applicable, "
                         "pt_applicable, pt_state, pt_local_body, status")
                 .eq("firm_id", firm_id).execute().data) or []
    # A leaver is not an exception. They are off the roster, their history stays
    # readable, and chasing a resigned employee for a UAN is noise.
    employees = [e for e in employees
                 if str(e.get("client_id")) in enabled
                 and (e.get("status") or "active") == "active"]

    names = {}
    for row in ((db.table("clients").select("id, client_name")
                 .eq("firm_id", firm_id).execute().data) or []):
        names[str(row.get("id"))] = row.get("client_name")

    # WHICH EMPLOYEES ARE ON THE OLD REGIME, because a missing date of birth
    # blocks nothing for anybody else — §115BAC(1A) has one ladder for every
    # individual regardless of age. One query for the firm's declarations rather
    # than one per client.
    old_regime: set = set()
    try:
        for row in ((db.table("payroll_it_declarations")
                     .select("employee_id, regime, fy")
                     .eq("firm_id", firm_id).eq("fy", fy).execute().data) or []):
            if str(row.get("regime") or "").lower() == "old":
                old_regime.add(str(row.get("employee_id")))
    except Exception:                                        # noqa: BLE001
        # No declarations table reachable means nobody has intimated the old
        # regime, which is the §115BAC(1A) default and the safe reading: it
        # reports FEWER date-of-birth gaps, never invented ones.
        _logger.exception("could not read declarations for the exception index")

    out = []
    for emp in employees:
        for gap in exceptions_domain.for_employee(
                emp, fy=fy, old_regime=str(emp.get("id")) in old_regime):
            gap["client_id"] = str(emp.get("client_id"))
            gap["client_name"] = names.get(str(emp.get("client_id"))) or ""
            out.append(gap)

    out = _the_firms_clients_only(current_user, out)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record_for_clients(current_user, (x.get("client_id") for x in out), kind="payroll",
                                            what="the employees with missing details", route="/api/payroll/employee-exceptions")
    return api_response(True, {
        "financial_year": fy,
        "exceptions": out,
        "summary": exceptions_domain.summarise(out),
        # The denominator. "14 employees need a UAN" means something different
        # out of 20 than out of 400, and a list with no total invites the first
        # reading.
        "employees_checked": len(_the_firms_clients_only(
            current_user, [{"client_id": str(e.get("client_id"))} for e in employees])),
    })


@router.put("/enablement")
@audited("payroll_settings", "update")
def put_payroll_enablement(
    body: PayrollEnablementIn,
    current_user: dict = Depends(rbac("payroll", "enable"))
):
    """Switch payroll on or off for one client. PARTNER ONLY.

    THE COST BRAKE (migration 332, docs/architecture/10-payroll.md). Payroll is
    bundled into the subscription rather than priced per employee, so what bounds
    the firm's cost is a decision somebody made rather than how many clients
    happen to exist. It also keeps payroll off the screen for the clients that
    have none, which is most of them.

    A SEPARATE ENDPOINT FROM /attendance/settings, which writes the same row.
    That one is Manager+ — a Manager agreeing an input cut-off with a client is
    doing their job. This one commits the firm to running payroll for a client,
    which is a commercial act. Migration 332 also revokes the column from
    `authenticated` outright, so the browser cannot reach it through PostgREST
    under any policy and this is the only door.

    SWITCHING OFF DESTROYS NOTHING. Every payroll record stays readable — Form
    16s, the ECR history, payslips the employee portal serves — and only WRITES
    are refused. A switch that lost history would be one nobody dared use.
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)

    db = _db()
    firm_id = current_user["firm_id"]
    # UTC on disk, as every timestamptz in this schema is. CLAUDE.md's IST rule
    # is about REPORTING a time, not storing one.
    stamped = datetime.now(timezone.utc).isoformat()

    if not db:
        row = {**_MOCK_PAYROLL_SETTINGS.get((firm_id, body.client_id), {}),
               "payroll_enabled": body.enabled,
               "payroll_enabled_by": current_user.get("id"),
               "payroll_enabled_on": stamped}
        if body.note is not None:
            row["note"] = (body.note or "").strip() or None
        _MOCK_PAYROLL_SETTINGS[(firm_id, body.client_id)] = row
        return api_response(True, {"client_id": body.client_id, **row})

    # Inline, not a payload variable, so the fixed column names are readable to
    # tests/test_backend_columns_exist_pg.py — see its MAX_UNREADABLE note.
    row = (db.table("client_payroll_settings")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "payroll_enabled": body.enabled,
                    "payroll_enabled_by": current_user.get("id"),
                    "payroll_enabled_on": stamped,
                    "updated_by": current_user.get("id")},
                   on_conflict="firm_id,client_id").execute().data or [{}])[0]

    timeline_service.log(
        body.client_id, "work",
        "Payroll " + ("Enabled" if body.enabled else "Disabled"),
        ("Payroll switched on for this client"
         if body.enabled else
         "Payroll switched off for this client. Existing records stay readable."),
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {
        "client_id": body.client_id,
        "payroll_enabled": row.get("payroll_enabled"),
        "payroll_enabled_by": row.get("payroll_enabled_by"),
        "payroll_enabled_on": row.get("payroll_enabled_on"),
    })


# ── The client's own statutory registrations ─────────────────────────────────
# Migration 325. Three finished returns below — the ECR, the ESIC contribution
# file and Form 24Q — are returns BY AN ESTABLISHMENT, and until now nothing
# here held the number that identifies it. routers/tds.py still shows the hole:
# Compute24QRequest takes tan, deductor_name, deductor_pan and deductor_address
# in the request BODY, because there was nowhere to read them from.
#
# See domain/payroll/identity.py for why only the TAN is format-checked, and
# why a missing EPF or ESIC code is reported BESIDE a file rather than folded
# into its problems list.

#: Mock-mode store, keyed (firm_id, client_id) and (firm_id, client_id, state).
#: Same device as _MOCK_FINALIZED_RUNS above and for the same reason: the
#: ~7,000-test mock suite runs with SUPABASE_URL unset, and an endpoint that
#: echoed its input back without storing it could not exercise the gap logic
#: that is the whole point of the table.
from services.mock_statutory_identity import MOCK_IDENTITY as _MOCK_IDENTITY  # noqa: E402 - beside the routes that use it
_MOCK_PT_REGISTRATIONS: dict[tuple, dict] = {}

_IDENTITY_COLUMNS = ("tan", "epf_establishment_code", "esic_employer_code", "lin", "note")


def _read_statutory_identity(db, firm_id: str, client_id: str) -> tuple[dict, list[dict]]:
    """The client's entity registrations and its per-state PT registrations.

    Returns ({}, []) rather than None when nothing is recorded: an absent row
    and a row with every field blank mean the same thing here, and callers all
    ask "is this identifier present", never "does a row exist".
    """
    if not db:
        ident = _MOCK_IDENTITY.get((firm_id, client_id), {})
        pt = [v for k, v in sorted(_MOCK_PT_REGISTRATIONS.items())
              if k[0] == firm_id and k[1] == client_id]
        return (dict(ident), [dict(r) for r in pt])
    try:
        # Columns named rather than "*" so tests/test_backend_columns_exist_pg.py
        # checks them against the real schema — a select list is the only place
        # in this file that names the five identifier columns literally.
        ident = (db.table("client_statutory_identity")
                 .select("tan, epf_establishment_code, esic_employer_code, lin, note")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .maybe_single().execute().data) or {}
        pt = (db.table("client_pt_registrations")
              .select("state, ptrc_number, ptec_number, note, return_frequency, return_frequency_fy")
              .eq("firm_id", firm_id).eq("client_id", client_id)
              .order("state").execute().data) or []
    except Exception:
        # Degrades to "nothing recorded", which reports gaps rather than
        # emitting a return with a blank TAN. The other direction — treating a
        # failed read as "the identifier is fine" — is the one that files.
        _logger.exception("statutory identity read failed for client=%s", client_id)
        return ({}, [])
    return (ident, pt)


@router.get("/statutory-identity")
def get_statutory_identity(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What this client files its statutory returns under, and what is missing.

    The `fields` block is the Setup screen's own description of itself — name,
    label and what each identifier is for — so the form and the API cannot
    drift into disagreeing about which registrations exist.
    """
    assert_client_access(current_user, client_id)
    ident, pt = _read_statutory_identity(_db(), current_user["firm_id"], client_id)
    return api_response(True, {
        "client_id": client_id,
        "identity": {k: ident.get(k) for k in _IDENTITY_COLUMNS},
        # What was recorded before its shape was checked and could not be recorded today, named beside its box (POST-A-911).
        "identity_problems": identity_domain.stored_problems(ident),
        "pt_registrations": pt,
        "pt_filing_frequency": _pt_filing_frequency(),
        "fields": [{"name": n, "label": lab, "used_for": use}
                   for n, lab, use in identity_domain.ENTITY_FIELDS],
    })


def _pt_filing_frequency() -> dict:
    """What the Setup screen asks about a registration whose due dates turn on how often the employer files: the states that ask it,
    the year asked about, the choices, and the rule in words. Served, so the screen holds no copy of the rule."""
    return {
        "states": sorted(ce.PT_STATES_ASKING_HOW_OFTEN),
        "financial_year": ist_fy_label(),
        "choices": [{"value": ce.PT_MONTHLY, "label": "Monthly"}, {"value": ce.PT_YEARLY, "label": "Yearly"}],
        "note": ("In Maharashtra an employer files monthly where its professional tax of the year before was Rs 1,00,000 or more, or where "
                 "it was registered during this year, and yearly where it was less (rule 11(3) and rule 11A). The department shows it on "
                 "the registration's own profile. It is asked again each year, and the due dates on the compliance calendar follow it."),
    }


# What put_statutory_identity may record for a client payroll is not switched
# on for: the TAN serves every TDS statement, and a note is not a registration.
_NOT_PAYROLL_REGISTRATIONS = frozenset({"tan", "note"})


@router.put("/statutory-identity")
@audited("statutory_identity", "update")
def put_statutory_identity(
    body: StatutoryIdentityIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record or amend the entity's registrations.

    PATCH-shaped: only the fields present in the request body are written, so
    a form that edits the EPF code cannot silently clear a TAN it never showed.
    An explicit empty string clears — that is a CA saying this client has none,
    which is a real answer and different from not saying.
    """
    assert_client_access(current_user, body.client_id)
    sent = body.model_dump(exclude_unset=True)

    update: dict = {}
    if "tan" in sent:
        try:
            update["tan"] = identity_domain.normalise_tan(sent["tan"])
        except identity_domain.IdentityError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    if "esic_employer_code" in sent:
        try:
            update["esic_employer_code"] = identity_domain.normalise_esic_employer_code(sent["esic_employer_code"])
        except identity_domain.IdentityError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    for col in ("epf_establishment_code", "lin"):
        if col in sent:
            update[col] = identity_domain.normalise_code(sent[col])
    if "note" in sent:
        update["note"] = (sent["note"] or "").strip() or None

    if not update:
        raise HTTPException(status_code=422,
                            detail="Nothing to record. Send at least one registration number.")

    db = _db()
    firm_id = current_user["firm_id"]
    # ONLY THE PAYROLL REGISTRATIONS need payroll switched on. The TAN is the
    # DEDUCTOR's number for every TDS statement (§203A) — 26Q and 27Q as much
    # as 24Q — and `domain/tds/deductor.resolve` reads it from this very row for
    # all of them. Gating it on payroll meant a client that deducts TDS on its
    # rent and professional fees but runs no payroll could never record its
    # TAN, so its 26Q could never be computed — and the 422 telling the CA to
    # record it here sent them to a door that was locked (sweep-tds-mca-05).
    if set(update) - _NOT_PAYROLL_REGISTRATIONS:
        assert_practice_payroll_is_the_partners(body.client_id, current_user)
        assert_payroll_enabled(db, firm_id, body.client_id)
    if not db:
        row = {**_MOCK_IDENTITY.get((firm_id, body.client_id), {}), **update}
        _MOCK_IDENTITY[(firm_id, body.client_id)] = row
        return api_response(True, {"client_id": body.client_id,
                                   "identity": {k: row.get(k) for k in _IDENTITY_COLUMNS},
                                   "identity_problems": identity_domain.stored_problems(row)})

    # UNIQUE (firm_id, client_id) — migration 325 — is what makes this one row
    # per client rather than a new row every time somebody corrects a digit.
    #
    # Written INLINE rather than as a `payload` variable so that
    # tests/test_backend_columns_exist_pg.py can read the three fixed column
    # names and check them against the real schema; a dict built in a variable
    # is invisible to it. The `**update` spread stays unreadable to that
    # scanner by construction — its keys are chosen at runtime from what the
    # request sent, which is the whole point of the PATCH shape — and the GET
    # above names all four of them literally.
    row = (db.table("client_statutory_identity")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "updated_by": current_user.get("id"), **update},
                   on_conflict="firm_id,client_id").execute().data or [{}])[0]
    timeline_service.log(
        body.client_id, "work", "Statutory Identity Updated",
        "Recorded " + ", ".join(sorted(update)) + " for statutory returns",
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {"client_id": body.client_id,
                               "identity": {k: row.get(k) for k in _IDENTITY_COLUMNS},
                               "identity_problems": identity_domain.stored_problems(row)})


@router.put("/statutory-identity/pt")
@audited("pt_registration", "update")
def put_pt_registration(
    body: PTRegistrationIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record one state's professional-tax registration.

    One row per (client, state): PT is a state levy under Article 276(2) and an
    employer with staff in two states holds two independent registrations.
    """
    assert_client_access(current_user, body.client_id)
    sent = body.model_dump(exclude_unset=True)
    update: dict = {}
    for col in ("ptrc_number", "ptec_number"):
        if col in sent:
            update[col] = identity_domain.normalise_code(sent[col])
    if "note" in sent:
        update["note"] = (sent["note"] or "").strip() or None
    if "return_frequency" in sent:
        if body.return_frequency and body.state not in ce.PT_STATES_ASKING_HOW_OFTEN:
            raise HTTPException(status_code=422, detail="How often an employer files is asked for Maharashtra only: no other state's "
                                                        "due dates held here turn on it.")
        update["return_frequency"] = body.return_frequency
        update["return_frequency_fy"] = body.return_frequency_fy
    if not update:
        raise HTTPException(status_code=422,
                            detail="Nothing to record. Send a PTRC or PTEC number.")

    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    key = (firm_id, body.client_id, body.state)
    if not db:
        row = {**_MOCK_PT_REGISTRATIONS.get(key, {}),
               "client_id": body.client_id, "state": body.state, **update}
        _MOCK_PT_REGISTRATIONS[key] = row
        return api_response(True, {**row, "calendar": _pt_dates_after(current_user, body)})

    # Inline for the same reason as the identity upsert above.
    row = (db.table("client_pt_registrations")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "state": body.state, "updated_by": current_user.get("id"),
                    **update},
                   on_conflict="firm_id,client_id,state").execute().data or [{}])[0]
    return api_response(True, {**row, "calendar": _pt_dates_after(current_user, body)})


def _pt_dates_after(current_user: dict, body: PTRegistrationIn) -> Optional[str]:
    """After how often an employer files is recorded, put that year's dates on the calendar and say what happened; None when the
    request did not say it. NEVER FAILS THE SAVING: the nightly run adds the dates as well."""
    if not body.return_frequency:
        return None
    later = " They are added by tonight's run, or now from Compliance by someone who may write it."
    if not can_user(current_user, "compliance", "write"):
        return "Saved. Your access does not include Compliance, so the due dates were not added just now." + later
    from services import compliance_obligation_service as obligations
    try:
        out = obligations.generate_due(current_user["firm_id"], client_id=body.client_id, financial_year=body.return_frequency_fy,
                                       actor=current_user)
    except Exception as exc:  # noqa: BLE001 - the answer is saved; a calendar that could not be written is reported and said
        capture_soft_failure(exc, operation="payroll.pt_dates_after_registration", firm_id=current_user["firm_id"],
                             client_id=body.client_id)
        return "Saved, but the due dates could not be added to the compliance calendar just now." + later
    if out.get("generated"):
        return f"Saved. {out['generated']} due date(s) for FY {body.return_frequency_fy} were added to the compliance calendar."
    return ("Saved. No new due date was added to the compliance calendar: either they are there already, or this client has no active "
            "payroll engagement, which is what brings payroll dates.")


@router.delete("/statutory-identity/pt")
@audited("pt_registration", "delete")
def delete_pt_registration(
    client_id: str = Query(...),
    state: str = Query(..., description='Two-letter state code, e.g. "MH"'),
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Remove a state's PT registration — the client no longer employs there.

    Deleting puts the state back into the run's statutory_gaps if anybody is
    still marked pt_applicable in it, which is the correct outcome: an employer
    deducting in a state it is not registered in is exactly what the gap says.
    """
    state = (state or "").strip().upper()
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        _MOCK_PT_REGISTRATIONS.pop((firm_id, client_id, state), None)
        return api_response(True, {"client_id": client_id, "state": state, "deleted": True})
    (db.table("client_pt_registrations").delete()
     .eq("firm_id", firm_id).eq("client_id", client_id).eq("state", state).execute())
    return api_response(True, {"client_id": client_id, "state": state, "deleted": True})


def _finalised_run_inputs(db, current_user: dict, run_id: str, *, what: str):
    """(run, month, days_in_month, slips, employees_by_id) — fetched ONCE.

    Every statutory return a wage month produces reads the same two things: the
    run's payslips, and the employees behind them. The ECR builder and the ESIC
    builder each used to fetch both for themselves, which was harmless while
    they were two separate downloads and is not once ONE screen asks for both —
    apps/api runs in Singapore and Postgres is in Mumbai, so each fetch is a
    cross-region round trip.

    The employee select is the UNION of what the two returns need plus the two
    professional-tax columns, named literally so
    tests/test_backend_columns_exist_pg.py checks every one of them against the
    real schema. A handful of extra columns on one row per employee costs
    nothing; a second round trip to Mumbai does.

    `what` names the return in the 409, because "the ECR reports contributions
    actually made" and "the return reports contributions actually made" are the
    same refusal about two different documents and a CA should be told which.
    """
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.get("status") not in ("finalized", "paid"):
        raise HTTPException(
            status_code=409,
            detail=f"This run is not finalised yet. The {what} reports "
                   f"contributions actually made, and a draft run's figures can "
                   f"still change.")

    slips = (db.table("payroll_slips").select("*")
             .eq("run_id", run_id).execute().data) or []
    emp_ids = [s.get("employee_id") for s in slips if s.get("employee_id")]
    employees: list = []
    if emp_ids:
        employees = (db.table("payroll_employees")
                     .select("id, name, uan, pf_applicable, eps_eligible, "
                             "pf_on_actual_wages, "
                             "esi_number, esi_applicable, pt_applicable, pt_state, pt_local_body")
                     .eq("firm_id", current_user["firm_id"])
                     .in_("id", emp_ids).execute().data) or []
    by_id = {e["id"]: e for e in employees}

    month = str(run.get("month") or "")
    try:
        y, m = int(month[:4]), int(month[5:7])
        days_in_month = calendar.monthrange(y, m)[1]
    except (ValueError, IndexError) as _cause:
        # An unparseable month must not silently become 31 and let a bad NCP
        # figure through the day-count check.
        raise HTTPException(status_code=422,
                            detail=f"Run month {month!r} is not YYYY-MM; cannot bound NCP days.") from _cause
    return run, month, days_in_month, slips, by_id


def _build_run_ecr(db, current_user: dict, run_id: str, inputs=None):
    """(run, month, ECRFile) for a finalised run, or the right HTTP refusal.

    ONE implementation, called by the download, by the record-what-you-filed
    endpoint and by the handoff screen. The members frozen onto a filing record
    have to be the members the CA actually uploaded, and the surest way to
    guarantee that is for every path to come through the same builder rather
    than assembling the figures again.

    `inputs` lets a caller that has already fetched the month pass it in rather
    than fetching it twice; it is the same tuple _finalised_run_inputs returns.
    """
    run, month, days_in_month, slips, by_id = (
        inputs or _finalised_run_inputs(db, current_user, run_id, what="ECR"))

    # The ceiling of the wage month the run is FOR (a run for August keeps Rs 15,000, one for October takes Rs 25,000, and September 2026
    # works each wage in two parts), the same rule the slips were computed on, so the file's wage columns and its contributions agree.
    pf_rates = contribution_rate.rates(_fy_for_month(month), int(month[5:7]), _client_pf(db, current_user["firm_id"], run["client_id"]).reduced)
    return run, month, build_ecr(slips=slips, employees_by_id=by_id,
                                 days_in_month=days_in_month,
                                 wage_ceiling_for=pf_rates.ceiling_for,
                                 employee_rate_bps=pf_rates.employee_rate_bps, eps_rate_bps=pf_rates.eps_rate_bps)


def _build_run_esic(db, current_user: dict, run_id: str, inputs=None):
    """(run, month, ESICReturn) for a finalised run, or the right HTTP refusal.

    The ESIC twin of _build_run_ecr, extracted for the same reason: the download
    and the handoff screen must be looking at the same return, and two
    assemblies of one statutory file drift.
    """
    run, month, days_in_month, slips, by_id = (
        inputs or _finalised_run_inputs(db, current_user, run_id, what="return"))
    # The run's own ESI employee rate, so a slip whose deduction does not agree with the declared wage is named.
    esi_rates = payroll_rates_for(_fy_for_month(month)).esi
    return run, month, build_esic_return(slips=slips, employees_by_id=by_id,
                                         days_in_month=days_in_month,
                                         employee_rate_bps=esi_rates.employee_rate_bps)


@router.get("/runs/{run_id}/ecr")
def run_ecr(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Build the EPFO Electronic Challan cum Return for a finalised run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Returns the file's text for a human to download and upload at
    unifiedportal-emp.epfindia.gov.in. Nothing here transmits anything, and
    nothing is written.

    Every figure comes off the stored payslips. The split between EPS and EPF is
    read, never recomputed — a return that disagreed with the general ledger
    would be worse than no return, and two implementations of one statutory
    split drift the first time a ceiling moves.

    A run that is not yet finalised is refused rather than filed: the ECR is a
    return of contributions actually made, and a draft run's figures can still
    change. `problems` names every member the file cannot carry — no UAN, a
    ceiling breached, absent all month yet contributing — so they are fixed
    before the upload rather than after the portal rejects the batch.
    """
    db = _db()
    if not db:
        return api_response(True, {
            "run_id": run_id, "lines": "", "members": [], "problems": [],
            "totals": {}, "filable": False, "outstanding_months": [],
            "blocking_months": [], "sequence_note": "",
            "required_returns": [], "return_type_reason": "",
            "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE})
    run_client = _assert_run_scope(db, current_user, run_id)
    run, month, ecr = _build_run_ecr(db, current_user, run_id)

    # BESIDE the file, never inside ecr.problems. The establishment code is not
    # a field on an ECR — EPFO takes the establishment from the portal login —
    # so folding a missing one into problems would flip is_filable and withhold
    # a correct return over a piece of reference data. See
    # domain/payroll/identity.py.
    ident, _pt = _read_statutory_identity(db, current_user["firm_id"], run.get("client_id"))
    estab_gaps = identity_domain.ecr_gaps(ident)

    # WHERE THIS MONTH SITS IN THE CLIENT'S FILING ORDER. Reported BESIDE the
    # file for the same reason the establishment code is (domain/payroll/
    # identity.py): a blocked month's file is not WRONG, and folding this into
    # ecr.problems would flip is_filable and withhold a correct return. What it
    # changes is whether the portal will accept the upload today, which the CA
    # needs to know before they try, not after.
    prior = ecr_filings.read_filings(db, firm_id=current_user["firm_id"],
                                     client_id=run.get("client_id"))
    sequence = ecr_sequence.sequence_for(
        month,
        finalised_months=ecr_filings.finalised_months(
            db, firm_id=current_user["firm_id"], client_id=run.get("client_id")),
        filings=prior)
    decision = ecr_sequence.decide_returns(
        month, members=ecr_filings.members_from_ecr(ecr), filings=prior)

    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the PF return (ECR) of a run",
                                route="/api/payroll/runs/{run_id}/ecr", client_id=run_client)
    return api_response(True, {
        "run_id": run_id,
        "month": month,
        "filename": ecr_file_name(month),
        "lines": ecr.to_text(),
        "members": [m.to_line() for m in ecr.members],
        "problems": ecr.problems,
        "totals": ecr.totals(),
        "filable": ecr.is_filable,
        "establishment_code": ident.get("epf_establishment_code"),
        "identity_gaps": [g.note for g in estab_gaps],
        # The revamped ECR, effective wage month September 2025. The file format
        # did not change; the workflow around it did. See
        # docs/compliance/04-mca-epfo-esic.md.
        "outstanding_months": list(sequence.outstanding),
        "blocking_months": list(sequence.blocking),
        "sequence_note": sequence.note,
        "required_returns": list(decision.required_returns),
        "return_type_reason": decision.reason,
        "new_members": list(decision.new_members),
        "changed_members": list(decision.changed_members),
        "withdrawn_members": list(decision.withdrawn_members),
        "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
        "disclaimer": "CA REVIEW REQUIRED — upload this to the EPFO portal yourself. "
                      "Nothing has been transmitted.",
    })


def _a_day_the_portal_has_already_seen(value: Optional[str], name: str) -> Optional[str]:
    """A date the CA wrote down about the portal (PRE-A-015): blank is the same as absent, anything else is a real day, and a day that has not come
    yet is refused for the date of a thing ALREADY DONE (these two doors record what a person did at a portal; they plan nothing). That includes the
    date printed on the challan the portal gave (the thirteenth slice judged it as a day only, and the seventeenth refuses a day ahead as it does the
    TDS challan's: a challan exists once the portal or the bank has produced it, and the model records what was done, after it was done).

    WHAT WAS WRONG: the record models took these dates as bare strings, the services compared them as TEXT (`paid_on < submitted_on`) and stored them
    in DATE columns, so a caller that is not the screen sent "30/09/2026" or "soon" and got a 500 from Postgres with no sentence, and a day ahead was
    stored as a payment already made. The sentence names the field the caller sent (`models/iso_date.a_real_date`)."""
    if value is None or str(value).strip() == "":
        return None
    day = a_real_date(value, name)
    if date.fromisoformat(day) > ist_today():
        raise ValueError(f"{name} cannot be in the future: this records what was already done at the portal.")
    return day


class ECRFiledIn(BaseModel):
    """What the CA did at the EPFO portal, recorded after they did it."""
    return_type: str = ecr_sequence.REGULAR
    status: str = ecr_sequence.SUBMITTED
    submitted_on: Optional[str] = None
    approved_on: Optional[str] = None
    #: The RETURN's reference, the Return File ID the portal gives when the file passes its checks (POST-A-518, migration 769).
    return_file_id: Optional[str] = Field(default=None, max_length=64)
    #: The CHALLAN's reference, issued when the dues are prepared for payment after the return is approved.
    trrn: Optional[str] = None

    @field_validator("submitted_on", "approved_on")
    @classmethod
    def _dates_of_what_was_already_done(cls, v, info):
        return _a_day_the_portal_has_already_seen(v, info.field_name)


@router.post("/runs/{run_id}/ecr/filed")
@audited("epfo_ecr_filing", "create", id_in=("filing.id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("filing")))
def record_ecr_filed(
    run_id: str,
    body: ECRFiledIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record that this run's ECR was filed with EPFO.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    This transmits nothing and files nothing. It writes down what a human
    already did on unifiedportal-emp.epfindia.gov.in, because there is no EPFO
    API to observe it with, and because without that record the product cannot
    tell which months are outstanding or whether the next return is a Regular,
    a Supplementary or a Revised.

    Nothing else in the codebase infers a filing. Finalising a run closes the
    books; it does not upload anything, and treating it as a filing would mark
    every month clear and blind the CA to the sequence exactly when it matters.

    The member figures frozen onto the record come from the run's own ECR,
    rebuilt through the one builder the download uses, so what is stored is what
    was uploaded rather than a second reading of the payslips.
    """
    db = _db()
    if not db:
        return api_response(True, {"run_id": run_id, "recorded": False,
                                   "reason": "mock mode: nothing is stored"})
    _assert_run_scope(db, current_user, run_id)
    run, month, ecr = _build_run_ecr(db, current_user, run_id)

    try:
        row = ecr_filings.record_filing(
            db, firm_id=current_user["firm_id"], client_id=run.get("client_id"),
            wage_month=month, return_type=body.return_type, status=body.status,
            submitted_on=body.submitted_on, approved_on=body.approved_on,
            trrn=body.trrn, return_file_id=body.return_file_id, run_id=run_id,
            members=ecr_filings.members_from_ecr(ecr),
            recorded_by=current_user.get("id"))
    except ecr_filings.ECRFilingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    prior = ecr_filings.read_filings(db, firm_id=current_user["firm_id"],
                                     client_id=run.get("client_id"))
    sequence = ecr_sequence.sequence_for(
        month,
        finalised_months=ecr_filings.finalised_months(
            db, firm_id=current_user["firm_id"], client_id=run.get("client_id")),
        filings=prior)
    return api_response(True, {
        "run_id": run_id, "month": month, "filing": row,
        "outstanding_months": list(sequence.outstanding),
        "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
    })


class RemittanceIn(BaseModel):
    """What the CA did at the ESIC, EPFO or professional-tax portal, after they did it.

    NO CREDENTIAL FIELD AND NO OTP FIELD, and that is not an oversight. This
    product never signs in to a portal on anybody's behalf — an OTP box here
    would be a credential-capture surface whatever it was labelled, and the code
    is typed on the portal, never in the software that prepared the return.
    """
    scheme: str
    wage_month: MonthLabel
    state: Optional[str] = None
    status: str = remittances.SUBMITTED
    submitted_on: Optional[str] = None
    paid_on: Optional[str] = None
    challan_number: Optional[str] = None
    challan_date: Optional[str] = None
    amount_paise: int = 0
    run_id: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("submitted_on", "paid_on", "challan_date")
    @classmethod
    def _dates_of_what_was_already_done(cls, v, info):
        return _a_day_the_portal_has_already_seen(v, info.field_name)


class RemittancePaymentIn(BaseModel):
    """The journal entry that paid a remittance already recorded."""
    journal_entry_id: str


@router.get("/clients/{client_id}/remittances")
def list_remittances(
    client_id: str,
    wage_month: OptionalMonthLabel = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Every ESI, professional-tax and provident fund payment recorded for a client.

    `unlinked` is the one a CA acts on at month end: a remittance marked paid
    with no journal entry tied to it. Without that distinction a statutory
    liability nobody has paid and one that was paid but never matched to its
    bank line look identical on the ledger — both sit uncleared.
    """
    db = _db()
    if not db:
        return api_response(True, {"client_id": client_id, "remittances": [],
                                   "unlinked": []})
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    return api_response(True, {
        "client_id": client_id,
        "remittances": remittances.read(db, firm_id=firm_id, client_id=client_id,
                                        wage_month=wage_month),
        "unlinked": remittances.unlinked(db, firm_id=firm_id, client_id=client_id),
    })


def _obligation_closer(remittance: dict):
    """The module that closes the calendar's month for this remittance: ESI's, provident fund's, or professional tax's, which asks one state's month."""
    from services import epf_payment_closes_obligation, esi_deposit_closes_obligation, lwf_payment_closes_obligation, pt_payment_closes_obligation
    return {remittances.PROFESSIONAL_TAX: pt_payment_closes_obligation,
            remittances.EPF: epf_payment_closes_obligation, remittances.LWF: lwf_payment_closes_obligation}.get(remittance.get("scheme"), esi_deposit_closes_obligation)


def _close_the_deposit_obligation(db, current_user: dict, client_id: str, remittance: dict) -> list[dict]:
    """Close the wage month's ESI, EPF, professional tax or Labour Welfare Fund obligation when the remittance just recorded paid it on time and in full, and say
    what became of it (POST-A-267, POST-A-894). NEVER FAILS THE RECORDING: the remittance is stored. Whatever stops the obligation closing comes
    back in the answer for the screen to show and goes to the error reporter."""
    from core.observability import capture_soft_failure
    from core.permissions import can_user
    firm_id = current_user["firm_id"]
    try:
        return _obligation_closer(remittance).close_for_recorded_remittance(
            db=db, firm_id=firm_id, client_id=client_id, remittance=remittance, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"),
            # The route asks payroll:write only, the closer reads payroll with the privileged client and its sentences name the
            # figures it read, so a person blocked from READING payroll is not shown them (the write-without-read shape of
            # POST-A-219).
            may_read_payroll=can_user(current_user, "payroll", "read"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="payroll.close_the_deposit_obligation", firm_id=firm_id, client_id=client_id)
        return [{"state": "not_closed", "closed": False, "obligation_id": None, "month": remittance.get("wage_month"),
                 "needs_action": True,
                 "message": "The remittance is recorded, but the compliance calendar could not be updated just now. "
                            "Mark the month's obligation filed from Compliance."}]


def _calendar_note_after_retraction(db, firm_id: str, client_id: str, row: Optional[dict]) -> Optional[str]:
    """Say that a retraction leaves a closed ESI, EPF, professional tax or Labour Welfare Fund obligation closed (reopening is its own door, with a reason). NEVER FAILS
    THE RETRACTION: the sentence is a courtesy and the entry is already gone."""
    if not row:
        return None
    from core.observability import capture_soft_failure
    try:
        return _obligation_closer(row).note_after_retraction(db=db, firm_id=firm_id, client_id=client_id, remittance=row)
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="payroll.calendar_note_after_retraction", firm_id=firm_id, client_id=client_id)
        return None


@router.post("/clients/{client_id}/remittances")
@audited("statutory_remittance", "create", id_in=("remittance.id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("remittance")))
def record_remittance(
    client_id: str,
    body: RemittanceIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record an ESI, EPF or PT payment the CA made at the portal.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here reaches any portal;
    this writes down what a human already did on the scheme's or the state's own
    site, because there is no API to observe it with.

    Recording the payment UPDATES the filing rather than adding a row: filing
    the return and paying the challan are two entries about one remittance, and
    migration 365's unique index would reject the second as a duplicate.
    """
    db = _db()
    if not db:
        return api_response(True, {"client_id": client_id, "recorded": False,
                                   "reason": "mock mode: nothing is stored"})
    assert_client_access(current_user, client_id)
    # `statutory_remittances.run_id` is a global foreign key: another client's run id was stored on this client's remittance (POST-A-353).
    from services import named_row_ownership
    named_row_ownership.payroll_run_is_the_clients(db, current_user["firm_id"], client_id, body.run_id)
    try:
        row = remittances.record(
            db, firm_id=current_user["firm_id"], client_id=client_id,
            scheme=body.scheme, wage_month=body.wage_month, state=body.state,
            status=body.status, submitted_on=body.submitted_on,
            paid_on=body.paid_on, challan_number=body.challan_number,
            challan_date=body.challan_date, amount_paise=body.amount_paise,
            run_id=body.run_id, notes=body.notes,
            recorded_by=current_user.get("id"))
    except remittances.RemittanceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return api_response(True, {"client_id": client_id, "remittance": row,
                               "compliance_obligations": _close_the_deposit_obligation(db, current_user, client_id, row)})


@router.patch("/clients/{client_id}/remittances/{remittance_id}/payment")
def link_remittance_payment(
    client_id: str,
    remittance_id: str,
    body: RemittancePaymentIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Tie a remittance to the journal entry that paid it.

    A LINK, NEVER A POSTING. services/bank_posting_service.post already writes
    Dr <liability> / Cr Bank when the CA passes the bank statement line, and it
    is the one path for money movement — posting from here as well would debit
    the statutory liability twice.
    """
    db = _db()
    if not db:
        return api_response(True, {"remittance_id": remittance_id, "linked": False})
    assert_client_access(current_user, client_id)
    try:
        linked = remittances.link_payment(
            db, firm_id=current_user["firm_id"], client_id=client_id,
            remittance_id=remittance_id, journal_entry_id=body.journal_entry_id)
    except remittances.RemittanceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not linked:
        raise HTTPException(status_code=404, detail="Remittance not found")
    from services.audit_service import log_event
    log_event(current_user["firm_id"], "statutory_remittance", remittance_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"journal_entry_id": None}, new_data={"journal_entry_id": body.journal_entry_id},
              metadata={"client_id": client_id, "change": "payment_linked"})
    return api_response(True, {"remittance_id": remittance_id, "linked": True})


@router.delete("/clients/{client_id}/remittances/{remittance_id}/payment")
def unlink_remittance_payment(
    client_id: str,
    remittance_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Take back the link between a remittance and a ledger entry (POST-A-272). The remittance and the entry are untouched: the remittance
    reads "paid, not tied to an entry" again and is offered its candidates. For a link whose entry was later reversed, deleted or never
    posted (`remittance-reconciliation` lists those in `stale_links`, in the server's words). Audited as the person who took it back.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this edits the practice's own register and transmits nothing."""
    db = _db()
    if not db:
        return api_response(True, {"remittance_id": remittance_id, "unlinked": False})
    assert_client_access(current_user, client_id)
    was = remittances.unlink_payment(db, firm_id=current_user["firm_id"], client_id=client_id, remittance_id=remittance_id)
    if not was:
        raise HTTPException(status_code=404, detail="Remittance not found, or it is not tied to a ledger entry.")
    from services.audit_service import log_event
    log_event(current_user["firm_id"], "statutory_remittance", remittance_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"journal_entry_id": was}, new_data={"journal_entry_id": None},
              metadata={"client_id": client_id, "change": "payment_unlinked"})
    return api_response(True, {"remittance_id": remittance_id, "unlinked": True, "was": was})


@router.delete("/clients/{client_id}/remittances/{remittance_id}")
@audited("statutory_remittance", "retract")
def retract_remittance(
    client_id: str,
    remittance_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Retract a remittance recorded in error — a SOFT delete.

    The challan number, the date and the amount that actually left the bank are
    held nowhere else, so a row that simply vanished would leave no trace that a
    liability had ever been reported settled.
    """
    db = _db()
    if not db:
        return api_response(True, {"remittance_id": remittance_id, "retracted": False})
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    # Read before it is retracted: the sentence below needs the wage month, and the row is gone from the live register afterwards.
    row = next((r for r in remittances.read(db, firm_id=firm_id, client_id=client_id) if r.get("id") == remittance_id), None)
    if not remittances.retract(db, firm_id=firm_id, client_id=client_id, remittance_id=remittance_id):
        raise HTTPException(status_code=404, detail="Remittance not found")
    return api_response(True, {"remittance_id": remittance_id, "retracted": True,
                               "calendar_note": _calendar_note_after_retraction(db, firm_id, client_id, row)})


@router.get("/clients/{client_id}/remittance-reconciliation")
def remittance_reconciliation(
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Statutory remittances paid with no journal entry tied to them (F4).

    THE QUESTION THIS ANSWERS, and it is the reason migration 365 carries a
    journal_entry_id at all: on the ledger, a statutory liability NOBODY HAS
    PAID and one that was PAID AND NEVER TIED BACK look identical. Both sit
    uncleared on ESI Payable at year end, and a CA closing the books has to
    open the bank statement to tell them apart, one account at a time.

    Each row comes back with the entries that could be its payment, ranked, so
    the second kind can be matched and only the first kind is left to chase.
    A THIRD KIND is listed apart, in `stale_links`: a remittance that IS tied, to an entry that was later reversed or deleted, is still a
    remittance whose liability the ledger shows uncleared. It says so in the server's words and the link can be taken back.

    NOTHING IS LINKED HERE. This endpoint reads; PATCH
    /clients/{client_id}/remittances/{id}/payment is the one that writes, and
    it writes a LINK — never a posting. services/bank_posting_service.post
    already writes Dr <liability> / Cr Bank when the CA passes the bank
    statement line, and posting from here as well would debit the statutory
    liability twice.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here reaches a portal.
    """
    db = _db()
    if not db:
        return api_response(True, {"client_id": client_id, "unmatched": [], "stale_links": []})
    assert_client_access(current_user, client_id)
    return api_response(True, {
        "client_id": client_id,
        "unmatched": remittances.unmatched_with_candidates(
            db, firm_id=current_user["firm_id"], client_id=client_id),
        # Remittances TIED to an entry that no longer records the payment (reversed, deleted, still a draft, a reversal, gone), each with the
        # server's own label and note. They are not in `unmatched` (they have a link) and a live link is not listed.
        "stale_links": remittances.stale_links(db, firm_id=current_user["firm_id"], client_id=client_id),
        "window_days": remittance_match.DEFAULT_WINDOW_DAYS,
    })


@router.get("/clients/{client_id}/ecr-sequence")
def client_ecr_sequence(
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Which of this client's wage months EPFO is still waiting for, in order.

    The queue view for the revamped ECR's blocking rule. `outstanding` is the
    months this system holds a finalised run for with no approved Regular
    return recorded — oldest first, which is the order they have to be filed in.

    A month the client ran elsewhere, or in which it had no employees, counts
    once the CA declares it (`POST .../ecr-months`). Read `months_known_from`
    and `unknown_between` with the list: an empty one means "nothing outstanding
    that we know about", never "nothing outstanding".
    """
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"client_id": client_id, "outstanding": [],
                                   "filings": [], "months_known_from": None,
                                   "note": ecr_sequence.outstanding_note((), None),
                                   "unknown_between": [], "declared_kinds": _declared_kinds(),
                                   "interest_and_damages":
                                       ecr_sequence.INTEREST_AND_DAMAGES_NOTE})
    firm_id = current_user["firm_id"]
    known = ecr_filings.finalised_months(db, firm_id=firm_id, client_id=client_id)
    prior = ecr_filings.read_filings(db, firm_id=firm_id, client_id=client_id)
    rows = (db.table("epfo_ecr_filings")
            .select("id, wage_month, return_type, status, return_file_id, trrn, "
                    "submitted_on, approved_on, run_id, declared_kind")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .is_("deleted_at", "null").execute().data) or []
    # apex-payroll-yearend-11: asked ONLY to tell `outstanding_note` apart a
    # client with a genuine draft on the Month selector from one with no run
    # of any status at all — `known` (finalised_months) cannot see the
    # difference, and neither can EPFO's own sequence, which this run does
    # not enter until it is finalised.
    latest_draft = (ecr_filings.latest_unreleased_month(
        db, firm_id=firm_id, client_id=client_id) if not known else None)
    months = ecr_sequence.known_months(finalised_months=known, filings=prior)
    outstanding = ecr_sequence.outstanding_months(finalised_months=known, filings=prior)
    unknown = ecr_sequence.unknown_between(finalised_months=known, filings=prior)
    return api_response(True, {
        "client_id": client_id,
        "outstanding": list(outstanding),
        "months_known_from": months[0] if months else None,
        "unknown_between": list(unknown),
        "note": ecr_sequence.outstanding_note(outstanding, months[0] if months else None, latest_draft, unknown),
        "filings": sorted(({**r, "description": ecr_sequence.describe(r)} for r in rows),
                          key=lambda r: (str(r.get("wage_month") or ""), str(r.get("return_type") or ""))),
        "declared_kinds": _declared_kinds(),
        "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
    })


def _declared_kinds() -> list[dict]:
    return [{"value": k, **words} for k, words in ecr_sequence.DECLARED_KINDS.items()]


class DeclaredMonthIn(BaseModel):
    """A wage month that was not run here, as the CA states it."""
    wage_month: MonthLabel
    kind: str
    #: Whether its return is filed and approved, or, for a month with no employees, its charge is paid.
    done: bool
    done_on: Optional[str] = None
    return_file_id: Optional[str] = Field(default=None, max_length=64)
    trrn: Optional[str] = Field(default=None, max_length=64)

    @field_validator("done_on")
    @classmethod
    def _a_day_already_seen(cls, v, info):
        return _a_day_the_portal_has_already_seen(v, info.field_name)


@router.post("/clients/{client_id}/ecr-months")
@audited("epfo_ecr_filing", "declare", id_in=("filing.id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("recorded")))
def declare_ecr_month(
    client_id: str,
    body: DeclaredMonthIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Declare a wage month run elsewhere, or one with no employees, so the filing order can count it (POST-B-165).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Nothing is filed or transmitted, and the month is shown as declared, never as a return filed from here."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"recorded": False, "reason": "mock mode: nothing is stored"})
    try:
        row = ecr_filings.declare_month(
            db, firm_id=current_user["firm_id"], client_id=client_id, wage_month=body.wage_month, kind=body.kind, done=body.done,
            done_on=body.done_on, return_file_id=body.return_file_id, trrn=body.trrn, recorded_by=current_user.get("id"))
    except ecr_filings.ECRFilingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return api_response(True, {"recorded": True, "filing": row, "description": ecr_sequence.describe(row)})


@router.post("/ecr-filings/{filing_id}/retract")
@audited("epfo_ecr_filing", "retract")
def retract_ecr_filing(
    filing_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Withdraw a filing recorded in error.

    Soft delete, never a hard one. Retracting a Regular re-opens its month and
    every later month with it, so the row stays with `deleted_at` set rather
    than vanishing — a sequence that changed with nothing recording that it had
    is worse than a wrong entry somebody can see.
    """
    db = _db()
    if not db:
        return api_response(True, {"filing_id": filing_id, "retracted": False,
                                   "reason": "mock mode: nothing is stored"})
    row = (db.table("epfo_ecr_filings").select("client_id")
           .eq("id", filing_id).eq("firm_id", current_user["firm_id"])
           .maybe_single().execute().data)
    if not row:
        raise HTTPException(status_code=404, detail="Filing record not found")
    assert_client_access(current_user, row.get("client_id"), detail="Filing record not found")
    done = ecr_filings.retract_filing(db, firm_id=current_user["firm_id"],
                                      filing_id=filing_id)
    if not done:
        raise HTTPException(status_code=409,
                            detail="That filing record is already retracted.")
    return api_response(True, {"filing_id": filing_id, "retracted": True})


@router.get("/runs/{run_id}/esic")
def run_esic(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Build the ESIC monthly contribution return for a finalised run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Returns CSV for a human to upload at esic.gov.in. Nothing transmits.

    A member with no wages this month comes back as a PROBLEM rather than a row:
    ESIC wants a reason code and, for some reasons, a last working day, and this
    system does not record why somebody was unpaid. Guessing would be a false
    statement about their service on a filed return. See domain/payroll/esic.py.
    """
    db = _db()
    if not db:
        return api_response(True, {"run_id": run_id, "csv": "", "problems": [],
                                   "totals": {}, "filable": False})
    run_client = _assert_run_scope(db, current_user, run_id)
    run, month, ret = _build_run_esic(db, current_user, run_id)

    _esic_identity, _ = _read_statutory_identity(
        db, current_user["firm_id"], run.get("client_id"))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the ESI return of a run",
                                route="/api/payroll/runs/{run_id}/esic", client_id=run_client)
    return api_response(True, {
        "run_id": run_id,
        "month": month,
        "contribution_period": esi_contribution_period(month),
        "filename": f"ESIC_{month.replace('-', '')}.csv",
        "csv": ret.to_csv(),
        "problems": ret.problems,
        "totals": ret.totals(),
        "filable": ret.is_filable,
        # Beside the file, for the same reason the ECR's establishment code is:
        # esic.gov.in takes the employer from the portal login, so a missing
        # code does not make the return wrong.
        "employer_code": _esic_identity.get("esic_employer_code"),
        "identity_gaps": [g.note for g in identity_domain.esic_gaps(_esic_identity)],
        "disclaimer": "CA REVIEW REQUIRED — upload this to the ESIC portal yourself. "
                      "Nothing has been transmitted.",
    })


def _quarter_months_paid_before_the_product(positions: list[dict], months: list[str]) -> list[str]:
    """The months of a quarter that fall before the first month run here for an employee whose opening position says they were paid."""
    firsts = [str(p.get("first_month_here"))[:7] for p in positions if int(p.get("months_paid") or 0) > 0]
    return [m for m in months if any(m < first for first in firsts)]


def _assemble_24q_source(db, current_user: dict, client_id: str,
                         financial_year: str, quarter: str):
    """Everything a quarter's 24Q needs, assembled ONCE.

    Two endpoints render this — the JSON source a screen reads and the CSV
    working paper a CA keeps — and they must not be two assemblies. A second
    one would drift, and the drift would be invisible: both would look like a
    perfectly reasonable 24Q, and only one would carry the §206AA refusal.

    Returns (Form24QSource, months, deductor_block).
    """
    if quarter not in QUARTER_MONTHS:
        raise HTTPException(status_code=422,
                            detail=f"Quarter must be one of {sorted(QUARTER_MONTHS)}.")

    months = months_in_quarter(financial_year, quarter)
    # THE QUARTER'S OWN WAGE MONTHS AND THE THREE BEFORE (POST-A-745). Tax on salary is deducted when the salary is paid
    # (s.192(1)), so a month whose salary was paid in this quarter belongs here whatever its wage month: the builder decides each
    # slip by the day its run was paid (`services/salary_paid_on`), and a salary paid more than three months late is not looked for.
    candidates = form24q_months_before(months[0], 3) + months
    runs = (db.table("payroll_runs")
            .select("id, month, status")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .in_("month", candidates).execute().data) or []
    # Only finalised runs: a draft's figures can still change, and a return
    # built on them would be filed against numbers that later moved.
    usable = [r for r in runs if r.get("status") in ("finalized", "paid")]
    draft_months = sorted(r["month"] for r in runs if r not in usable and r.get("month") in months)
    from services.salary_paid_on import salary_paid_on_by_month
    paid_on_by_month = salary_paid_on_by_month(current_user["firm_id"], client_id, candidates, db=db)

    slips_by_month: dict = {}
    emp_ids: set = set()
    for run in usable:
        rows = (db.table("payroll_slips").select("*")
                .eq("run_id", run["id"]).execute().data) or []
        slips_by_month.setdefault(run["month"], []).extend(rows)
        emp_ids |= {r.get("employee_id") for r in rows if r.get("employee_id")}

    # ── A LEAVER'S SETTLEMENT IS A DEDUCTEE ROW TOO (PAY-14) ─────────────────
    # `record_settlement` computes §192 on the taxable part of a full and final,
    # deposits it and posts it to TDS Payable — and this assembled the quarter
    # from `payroll_runs` alone, so the deduction was on the challan and off the
    # statement. The annual Annexure II DOES read `payroll_settlements`, so the
    # two annexures disagreed by exactly the settlement TDS: Annexure II's total
    # larger than the four quarters of Annexure I, which TRACES reads as a
    # short-deduction default, while the employee gets no 26AS credit until the
    # Q4 filing.
    #
    # Emitted as a SLIP-SHAPED row into the same month bucket rather than
    # handled separately, so it goes through the identical PAN validation, the
    # identical §206AA refusal and the identical challan matching. A second
    # assembly path for the same statement is how the two annexures came to
    # disagree in the first place.
    settlements = (db.table("payroll_settlements")
                   .select("employee_id, leaving_date, later_payment_on, taxable_paise, tds_paise")
                   .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                   .in_("fy", [financial_year]).execute().data) or []
    for st in settlements:
        # The quarter is decided by the date the sum was PAID, which for a full
        # and final is the leaving date the settlement was computed on, and for
        # a payment made to somebody who had already left is its own day.
        paid_day = settlement_domain.paid_on(st)
        month = paid_day[:7]
        if month not in months:
            continue
        slips_by_month.setdefault(month, []).append({
            "employee_id": st.get("employee_id"),
            # §17(1) salary for the year of receipt. `taxable_paise` is what
            # §192 was charged on, which is the figure the deductee row reports
            # — not `gross_paise`, which includes the exempt part.
            "gross_paise": int(st.get("taxable_paise") or 0),
            "tds_paise": int(st.get("tds_paise") or 0),
            # The row is dated the day the money was paid (POST-A-745).
            "paid_on": paid_day,
        })
        if st.get("employee_id"):
            emp_ids.add(st.get("employee_id"))

    employees: list = []
    if emp_ids:
        employees = (db.table("payroll_employees").select("id, name, pan")
                     .eq("firm_id", current_user["firm_id"])
                     .in_("id", list(emp_ids)).execute().data) or []

    challans = (db.table("tds_challans")
                .select("challan_no, bsr_code, payment_date, section, tds_paise")
                .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                .eq("financial_year", financial_year).eq("quarter", quarter)
                .execute().data) or []

    src = build_24q_from_payroll(
        slips_by_month=slips_by_month,
        employees_by_id={e["id"]: e for e in employees},
        challans=challans,
        record_cls=TDSDeducteeRecord,
        financial_year=financial_year,
        quarter=quarter,
        paid_on_by_month=paid_on_by_month,
    )
    before_here = _quarter_months_paid_before_the_product(
        _opening_positions(db, current_user["firm_id"], client_id, financial_year), months)
    if before_here:
        src.notes.append(
            f"Salary for {', '.join(before_here)} was paid before this product ran the payroll (opening positions are recorded from a later "
            "month). A position is one total for those months, so their tax is not on this statement: add each employee's row for them "
            "from the old system, or the quarter is short.")
    if draft_months:
        src.problems.append(
            "Payroll for " + ", ".join(draft_months) + " is not finalised, so it is "
            "not in this return. Finalise those runs first, or the quarter will be "
            "short.")

    # The deductor header — the four fields routers/tds.py's Compute24QRequest
    # has always taken from the request BODY, because until migration 325 there
    # was nowhere to read them from. A CA re-keyed the TAN every quarter, for
    # every client, and one wrong character files the quarter against somebody
    # else's account.
    #
    # UNLIKE the ECR and ESIC identifiers, a missing TAN is a PROBLEM and
    # therefore clears `ready`: the TAN is IN the return (IT Act s.203A).
    client_row = (db.table("clients")
                  .select("client_name, legal_name, pan, address_line1, address_line2, "
                          "city, state, pincode")
                  .eq("id", client_id).eq("firm_id", current_user["firm_id"])
                  .maybe_single().execute().data) or {}
    identity, _pt = _read_statutory_identity(db, current_user["firm_id"], client_id)
    deductor, deductor_problems = identity_domain.deductor_block(
        identity, client_row, financial_year=financial_year,
        form_no=tds_vocabulary.statement_form(tds_vocabulary.SALARY, fy_label=financial_year))
    src.problems.extend(deductor_problems)
    return src, months, deductor


def _fund_obligations(db, firm_id: str, client_id: str, month: str, slips: list[dict], by_id: dict, recorded: list[dict]) -> list:
    """The Labour Welfare Fund's panels, a State each, for a month whose payslips carry it."""
    shares: dict[str, tuple[int, int, int]] = {}
    for slip in slips:
        mine = (int(slip.get("lwf_employee_paise") or 0), int(slip.get("lwf_employer_paise") or 0))
        state = str((by_id.get(slip.get("employee_id")) or {}).get("pt_state") or "").strip().upper()
        if any(mine):
            people, employees, employer = shares.get(state, (0, 0, 0))
            shares[state] = (people + 1, employees + mine[0], employer + mine[1])
    if not shares:
        return []
    fund = lwf_service.registrations(db, firm_id, client_id)
    return handoff_domain.labour_welfare_fund_obligations(
        wage_month=month, shares=shares, numbers={s: r.number for s, r in fund.items()}, acts=fund.acts,
        recorded_by_state={str(r.get("state") or "").strip().upper(): r for r in recorded if r.get("scheme") == remittances.LWF})


@router.get("/runs/{run_id}/handoff")
def run_handoff(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Everything a CA needs to settle this month's statutory dues, in one place.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This transmits nothing, files
    nothing and signs nothing. It answers "what do I type in which box" for a
    human who has the portal open in the next tab, which is step 4 of the seven
    between correct books and a closed obligation — and the only one of the six
    that are ours that nothing did. See
    docs/compliance/08-government-api-access-the-verified-position.md §5.

    WHAT IT REFUSES TO CONTAIN

    No credential field, no OTP field, no embedded portal frame — for EPFO, for
    ESIC or for any state. A password box here is a credential-capture surface
    whatever it is labelled, and an EVC or OTP is typed on the portal, never in
    the software that prepared the return. Those are the same three refusals the
    GST filing demo and the Account Aggregator consent flow already make, and
    they do not weaken when a real filing integration exists: they are what makes
    one safe to build.

    WHY THE ASSEMBLY IS HERE AND NOT IN THE SCREEN

    Which obligations a month raises, in what order, with which warnings, is a
    statutory judgement. Professional tax has no due date this product will
    state, ESI's period is not the wage month, and EPFO's blocking rule can make
    a correct file unacceptable today. domain/payroll/handoff.py holds all of
    that with its own tests; this endpoint only feeds it the figures.

    ONE FETCH OF THE MONTH. The ECR and the ESIC return read the same slips and
    the same employees, and this screen wants both — so _finalised_run_inputs
    reads them once and both builders are handed the result. apps/api runs in
    Singapore and Postgres is in Mumbai.
    """
    db = _db()
    if not db:
        return api_response(True, {"run_id": run_id, "month": None,
                                   "obligations": [], "recorded": []})
    run_client = _assert_run_scope(db, current_user, run_id)

    firm_id = current_user["firm_id"]
    # A run not finalised yet is a 409 with the sentence that says so, which every screen that asks for the hand-off shows (POST-A-033).
    inputs = _finalised_run_inputs(db, current_user, run_id,
                                   what="statutory return")
    run, month, _days, slips, by_id = inputs
    client_id = run.get("client_id")
    y, m = int(month[:4]), int(month[5:7])

    _run, _month, ecr = _build_run_ecr(db, current_user, run_id, inputs=inputs)
    _run, _month, esic = _build_run_esic(db, current_user, run_id, inputs=inputs)
    ident, pt_registrations = _read_statutory_identity(db, firm_id, client_id)

    # WHERE THIS MONTH SITS IN EPFO'S QUEUE. The revamped ECR will not accept a
    # month while an earlier one is unapproved, which is a fact about the upload
    # rather than about the file — so it reaches the panel as `blocking`, beside
    # the download and never instead of it.
    prior = ecr_filings.read_filings(db, firm_id=firm_id, client_id=client_id)
    sequence = ecr_sequence.sequence_for(
        month,
        finalised_months=ecr_filings.finalised_months(
            db, firm_id=firm_id, client_id=client_id),
        filings=prior)
    decision = ecr_sequence.decide_returns(
        month, members=ecr_filings.members_from_ecr(ecr), filings=prior)
    # THE MONTH'S SETTLED RETURN, as a row, and only when the month needs nothing further. `prior` is a list of RecordedFiling
    # dataclasses, which have no `.get`: this line called it, so the hand-off raised AttributeError for every client the moment
    # any return was recorded for it, and the panel could never show one (found under POST-A-518). A Regular that is submitted
    # but not approved, or a month that still needs a Supplementary or a Revised, keeps the record form on the screen.
    epf_recorded = (ecr_filings.settled_filing_for_month(
        db, firm_id=firm_id, client_id=client_id, wage_month=month)
        if decision.nothing_to_file else None)

    # What has already been recorded for this month, so the screen shows a
    # settled obligation as settled rather than asking for it again.
    recorded = remittances.read(db, firm_id=firm_id, client_id=client_id,
                                wage_month=month)
    esic_recorded = next((r for r in recorded
                          if r.get("scheme") == remittances.ESIC), None)
    epf_paid = next((r for r in recorded if r.get("scheme") == remittances.EPF), None)
    pt_recorded = {(r.get("state") or "").strip().upper(): r for r in recorded
                   if r.get("scheme") == remittances.PROFESSIONAL_TAX}

    # ── professional tax, per state ─────────────────────────────────────────
    # Summed from the SLIPS, not from the run header: payroll_runs.total_pt_paise
    # is one number for the month, and one number cannot be paid when a client
    # has staff in two states. The state comes off the employee, which is where
    # _compute_pt reads it from too.
    pt_by_state: dict[str, int] = {}
    pt_heads: dict[str, int] = {}
    chennai_paise = chennai_heads = 0
    unattributed = 0
    for slip in slips:
        pt = int(slip.get("pt_paise") or 0)
        if pt <= 0:
            continue
        emp = by_id.get(slip.get("employee_id")) or {}
        state = (emp.get("pt_state") or "").strip().upper()
        if not state:
            # _compute_pt cannot withhold without a state, so this should be
            # unreachable — REPORTED rather than dropped, because a deduction
            # nobody can attribute is money withheld from an employee that no
            # authority will be paid.
            unattributed += pt
            continue
        pt_by_state[state] = pt_by_state.get(state, 0) + pt
        pt_heads[state] = pt_heads.get(state, 0) + 1
        if greater_chennai.is_inside(emp):
            chennai_paise, chennai_heads = chennai_paise + pt, chennai_heads + 1

    obligations = [
        handoff_domain.epf_obligation(
            wage_month=month,
            due_date=dates_in_force.epf_deposit(y, m).isoformat(),
            establishment_code=ident.get("epf_establishment_code"),
            identity_gaps=[g.note for g in identity_domain.ecr_gaps(ident)],
            file_totals=ecr.totals(),
            edli_paise=int(run.get("total_edli_paise") or 0),
            admin_paise=int(run.get("total_pf_admin_paise") or 0),
            problems=list(ecr.problems),
            filable=bool(ecr.is_filable),
            filename=ecr_file_name(month),
            blocking_months=list(sequence.blocking),
            sequence_note=sequence.note,
            required_returns=list(decision.required_returns),
            return_type_reason=decision.reason,
            interest_note=ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
            recorded=epf_recorded,
            # The rate the payslips (and so the file) were built at, for the upload form's rate box (POST-A-520).
            employee_rate_bps=contribution_rate.rates(
                _fy_for_month(month), int(month[5:7]), _client_pf(db, firm_id, client_id).reduced).employee_rate_bps,
            one_time_pf_wages=ecr.one_time_pf_wages(),
            payment_recorded=epf_paid,
        ),
        handoff_domain.esic_obligation(
            wage_month=month,
            contribution_period=esi_contribution_period(month),
            due_date=dates_in_force.esi_deposit(y, m).isoformat(),
            employer_code=ident.get("esic_employer_code"),
            identity_gaps=[g.note for g in identity_domain.esic_gaps(ident)],
            file_totals=esic.totals(),
            employee_share_paise=sum(int(s.get("esi_employee_paise") or 0)
                                     for s in slips),
            employer_share_paise=sum(int(s.get("esi_employer_paise") or 0)
                                     for s in slips),
            problems=list(esic.problems),
            filable=bool(esic.is_filable),
            filename=f"ESIC_{month.replace('-', '')}.csv",
            recorded=esic_recorded,
        ),
    ] + handoff_domain.professional_tax_obligations(
        wage_month=month,
        by_state=pt_by_state,
        headcount_by_state=pt_heads,
        registrations=pt_registrations,
        recorded_by_state=pt_recorded,
        greater_chennai=(chennai_heads, chennai_paise),
    ) + _fund_obligations(db, firm_id, client_id, month, slips, by_id, recorded)

    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the hand-off pack of a run",
                                route="/api/payroll/runs/{run_id}/handoff", client_id=run_client)
    return api_response(True, {
        "run_id": run_id,
        "client_id": client_id,
        "month": month,
        "obligations": [o.to_dict() for o in obligations],
        "unattributed_pt_paise": unattributed,
        "disclaimer": "CA REVIEW REQUIRED — every filing below is made by you, "
                      "on the portal. Nothing here is transmitted, and nothing "
                      "here asks for a password or an OTP.",
    })


class MappedIPsIn(BaseModel):
    """The ESIC portal's own list of mapped insured persons, as pasted.

    TEXT, not a file, and that is deliberate. ESIC's manual forbids uploading
    any sheet but the portal's own template, which is Excel 97-2003 — reading
    one would need xlrd/xlwt/xlutils, two of them without a release since 2017
    and one of them parsing an untrusted upload inside the service that holds
    every client's ledger. A list of insurance numbers is a list of numbers;
    asking for it in a file format would take on that cost for no gain.
    """
    mapped_ips: str = ""


@router.post("/runs/{run_id}/esic/mapped-ips")
def esic_mapped_ip_check(
    run_id: str,
    body: MappedIPsIn,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Who ESIC has mapped, against who is in this month's contribution file.

    THE RULE THIS ENFORCES IS ESIC'S OWN, and it is the reason the check is
    worth more than a nicety. The manual: "successful transaction only when all
    the Employees' (who are currently mapped in the system) details are entered
    perfectly". A file missing ONE insured person is not partially imported —
    the whole upload is rejected, after the CA has assembled it and waited.

    Nothing is transmitted and nothing is stored: the pasted list is compared
    and discarded. It is the portal's data about the client's own staff, and
    keeping a copy would make this product the second place it lives for no
    reason — the answer is wanted now, not next month.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reaches no portal.
    """
    db = _db()
    if not db:
        return api_response(True, {"run_id": run_id, "reconciliation": None})
    _assert_run_scope(db, current_user, run_id)
    _run, month, esic = _build_run_esic(db, current_user, run_id)
    return api_response(True, {
        "run_id": run_id,
        "month": month,
        "reconciliation": esic_mapped_ips.reconcile(
            mapped_raw=body.mapped_ips,
            file_ip_numbers=[m.ip_number for m in esic.members],
        ).to_dict(),
    })


@router.get("/24q-source")
def form_24q_from_payroll(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    quarter: str = Query(..., description="Q1 | Q2 | Q3 | Q4"),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Assemble Form 24Q's deductee rows from finalised payroll.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    Until now routers/tds.py's compute_24q took every deductee from the request
    body, so a CA who had just run payroll re-keyed each employee's name, PAN,
    gross and tax by hand for all three months. Beyond the labour, that is where
    the return stops agreeing with the books — and the mismatch surfaces as a
    TRACES default months later.

    Nothing here computes tax. The TDS is what payroll deducted and what the
    ledger was credited; this only puts it in the shape 24Q wants.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"financial_year": financial_year, "quarter": quarter,
                                   "deductees": [], "problems": [], "totals": {},
                                   "deductor": {}, "ready": False})

    src, months, deductor = _assemble_24q_source(
        db, current_user, client_id, financial_year, quarter)

    form_no = tds_vocabulary.statement_form(tds_vocabulary.SALARY, fy_label=financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what=f"each employee's Form {form_no} figures",
                                route="/api/payroll/24q-source", client_id=client_id)
    return api_response(True, {
        "deductor": deductor,
        "client_id": client_id,
        "financial_year": financial_year,
        "quarter": quarter,
        "months": months,
        "deductees": [d.__dict__ for d in src.deductees],
        "challans": src.challans,
        "problems": src.problems,
        "notes": src.notes,
        "employees_with_nil_tds": src.employees_with_nil_tds,
        "totals": src.totals(),
        "ready": src.is_ready,
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Review every row, "
                      "then file it yourself on the e-filing portal under the deductor's TAN.",
    })


@router.get("/24q-source.csv")
def form_24q_csv(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    quarter: str = Query(..., description="Q1 | Q2 | Q3 | Q4"),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The quarter's 24Q working paper, as a file.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working paper, not a return:
    # the FVU-validated file is deliberately not built (10-payroll.md,
    # "Deferred with reasons"). Nothing here transmits anything.

    THIS REPLACES A CSV THE BROWSER BUILT. `generateTds24QData` in
    apps/web/app/payroll/page.tsx assembled a 24Q from whatever payslips that
    screen had loaded, and disagreed with this module on the thing that matters:

      * it wrote "PAN NOT AVAILABLE" into the PAN column and carried on. §206AA
        requires tax at the HIGHER of the specified rate or 20% where PAN is not
        furnished, so a row declaring tax deducted at slab rates against no PAN
        declares a SHORT deduction — and the employer carries it, not the
        employee. domain/payroll/form24q refuses the row.
      * it never looked for a §192 challan, so it would produce a quarter's
        return with nothing showing the tax was deposited.
      * it never checked the runs were FINALISED, so a draft month's figures
        could be filed and then move.
      * it divided paise by 100 in floating point.

    A NOT-READY QUARTER STILL DOWNLOADS, and the reasons are IN the file. This
    is not the return — it is the working paper a CA checks BEFORE filing, and
    refusing to produce it is refusing to show them what is wrong. The refusals
    that matter are enforced where they bind: a deductee with no valid PAN is
    not a row at all, and the banner says the quarter is not ready.
    """
    assert_client_access(current_user, client_id)
    from fastapi.responses import Response
    from domain.payroll import form24q as form24q_domain

    db = _db()
    if not db:
        if quarter not in QUARTER_MONTHS:
            raise HTTPException(status_code=422,
                                detail=f"Quarter must be one of {sorted(QUARTER_MONTHS)}.")
        blob = form24q_domain.to_csv(form24q_domain.Form24QSource(),
                                     financial_year=financial_year, quarter=quarter)
    else:
        src, _months, _deductor = _assemble_24q_source(
            db, current_user, client_id, financial_year, quarter)
        blob = form24q_domain.to_csv(src, financial_year=financial_year, quarter=quarter)

    # The FILENAME carries the form number too, and it is on the artifact rather
    # than on a screen — a file called 24Q-2026-27-Q1.csv whose contents say
    # "Form 138" contradicts itself in the CA's downloads folder, months after
    # whatever produced it is gone.
    form_no = tds_vocabulary.statement_form(tds_vocabulary.SALARY,
                                            fy_label=financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what=f"each employee's Form {form_no} figures (CSV)",
                                route="/api/payroll/24q-source.csv", client_id=client_id)
    return Response(
        content=blob, media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="{form_no}-{financial_year}-{quarter}.csv"'},
    )


def _settlements_of_the_year(db, firm_id: str, client_id: str, financial_year: str) -> dict:
    """Each leaver's settlement of the year, and anything paid to them after they had left, by the line of the salary statement it belongs on.

    A settlement is salary of the year of receipt (§15) and belongs in the statement like any other month's pay. It is read as head-wise totals so the
    builder can put leave encashment (§17(1)(va)) on the salary line and gratuity and compensation (§17(3)) on their own. ADDED UP, because one person
    may have the settlement and a later payment in the same year (POST-B-166)."""
    out: dict = {}
    for row in ((db.table("payroll_settlements").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("fy", financial_year).execute().data) or []):
        parts = (db.table("payroll_settlement_components").select("*")
                 .eq("settlement_id", row["id"]).execute().data) or []
        earnings = [p for p in parts if p.get("kind") != "deduction"]
        so_far = out.setdefault(str(row.get("employee_id")), {"gross_17_1_paise": 0, "gross_17_3_paise": 0, "exempt_paise": 0, "tds_paise": 0})
        for key, head in (("gross_17_1_paise", settlement_domain.HEAD_17_1), ("gross_17_3_paise", settlement_domain.HEAD_17_3)):
            so_far[key] += sum(int(p.get("gross_paise") or 0) for p in earnings if p.get("tax_head") == head)
        so_far["exempt_paise"] += int(row.get("exempt_paise") or 0)
        so_far["tds_paise"] += int(row.get("tds_paise") or 0)
    return out


def _assemble_annexure_ii(current_user: dict, client_id: str,
                          financial_year: str) -> "annexure2_domain.AnnexureII":
    """The annual salary detail that TRACES turns into Form 16 Part B.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    THERE IS NO FORM 16 GENERATOR HERE, AND THERE SHOULD NOT BE. CBDT
    Notification 09/2019 requires Part B of the salary TDS certificate to be
    DOWNLOADED FROM TRACES for every deduction on or after 01-04-2018; Part A
    had been TRACES-only for years. An employer who prints their own Form 16 has
    issued nothing.

    TRACES builds Part B from one input — Annexure II of the Q4 24Q return, in
    the format Notification 36/2019 substituted. So this is the thing that
    actually produces Form 16, and it is what payroll can honestly supply.

    `gaps` names what payroll cannot know and the employee holds: §17(2)
    perquisites, exemptions under §10, Chapter VI-A. They do not block — an
    annexure with no Chapter VI-A is correct for someone who declared none — but
    they are stated rather than left as silent zeroes.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return annexure2_domain.AnnexureII()

    months = [m for q in ("Q1", "Q2", "Q3", "Q4")
              for m in months_in_quarter(financial_year, q)]
    runs = (db.table("payroll_runs").select("id, month, status")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .in_("month", months).execute().data) or []
    usable = [r for r in runs if r.get("status") in ("finalized", "paid")]

    slips: list = []
    emp_ids: set = set()
    for run in usable:
        rows = (db.table("payroll_slips").select("*")
                .eq("run_id", run["id"]).execute().data) or []
        slips.extend(rows)
        emp_ids |= {r.get("employee_id") for r in rows if r.get("employee_id")}

    # What this employer paid and deducted before the product ran its payroll (POST-A-082): the statement is the whole year's.
    # Read without a net: a failed read must stop the annexure, never leave those months out of it in silence.
    openings = {str(o["employee_id"]): o for o in _opening_positions(db, current_user["firm_id"], client_id, financial_year)}
    settlements = _settlements_of_the_year(db, current_user["firm_id"], client_id, financial_year)
    emp_ids |= set(openings) | set(settlements)

    employees: list = []
    if emp_ids:
        employees = (db.table("payroll_employees").select("id, name, pan, joining_date")
                     .eq("firm_id", current_user["firm_id"])
                     .in_("id", list(emp_ids)).execute().data) or []

    # Each employee's declaration for the year, so the annexure can carry the
    # regime they were withheld on and the reliefs their proofs supported. The
    # §10(13A) formula needs the employer's own figures, so the year's basic+DA
    # and HRA are totalled off the payslips and attached before the build.
    declarations = _declarations_for_run(
        db, current_user["firm_id"], client_id, financial_year)
    for emp_id, decl in declarations.items():
        emp_slips = [sl for sl in slips if sl.get("employee_id") == emp_id]
        declarations[emp_id] = _replace(
            decl,
            hra_basic_plus_da_paise=sum(int(sl.get("basic_paise") or 0)
                                        + int(sl.get("da_paise") or 0)
                                        for sl in emp_slips),
            hra_received_paise=sum(int(sl.get("hra_paise") or 0) for sl in emp_slips),
        )

    # §17(2) perquisites, valued under Rule 3 and recorded for the year
    # (migration 299). Read rather than recomputed: the annexure must agree with
    # what the CA reviewed, and two implementations of one valuation drift.
    perquisites: dict = {}
    for row in ((db.table("payroll_perquisites").select("*")
                 .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                 .eq("fy", financial_year).execute().data) or []):
        perquisites.setdefault(row.get("employee_id"), []).append(row)

    rates = rates_for(financial_year)
    ann = build_annexure_ii(
        slips=slips,
        employees_by_id={e["id"]: e for e in employees},
        financial_year=financial_year,
        # BOTH figures, because §16(ia) is not the same number under the two
        # regimes: Finance (No. 2) Act 2024 took the new regime's to ₹75,000 and
        # left the old regime's at ₹50,000. Passing only the new one gave every
        # old-regime employee ₹25,000 too much and understated income under the
        # head Salaries on the annexure TRACES builds Form 16 Part B from. The
        # builder selects per row on the regime the employee was withheld on.
        standard_deduction_paise=rates.new_regime_standard_deduction_paise,
        old_regime_standard_deduction_paise=rates.old_regime_standard_deduction_paise,
        months_expected=len(usable) or 12,
        declarations_by_employee=declarations,
        perquisites_by_employee=perquisites,
        settlements_by_employee=settlements,
        # Every record of the year, whichever month it was furnished in: the detail is the year's, and a record's own
        # validation keeps the day it was furnished inside the year. Read strictly, so a failed read is not a nil column.
        other_employer_by_employee=other_employer_domain.reported_for(
            _other_employer_records(db, current_user["firm_id"], client_id, financial_year), "9999-12"),
        opening_by_employee=openings,
    )
    ann.gaps.extend(annexure2_domain.months_not_run_gaps(
        sorted(set(months) - {r["month"] for r in usable}), openings,
        {str(e["id"]): e for e in employees}))

    return ann


@router.get("/24q-annexure-ii")
def form_24q_annexure_ii(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The annual salary detail that TRACES turns into Form 16 Part B.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    See _assemble_annexure_ii for why this is not a Form 16 generator.
    """
    ann = _assemble_annexure_ii(current_user, client_id, financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    heading = annexure2_domain.salary_detail_heading(financial_year)
    personal_data_access.record(current_user, kind="payroll", what=f"{heading} (each employee's year)",
                                route="/api/payroll/24q-annexure-ii", client_id=client_id)
    return api_response(True, {
        "client_id": client_id,
        "financial_year": financial_year,
        "rows": [{**r.__dict__,
                  "regime": "new" if r.uses_new_regime else "old",
                  "gross_salary_paise": r.gross_salary_paise,
                  "total_salary_paise": r.total_salary_paise,
                  "total_tds_paise": r.total_tds_paise,
                  "net_salary_paise": r.net_salary_paise,
                  "allowable_professional_tax_paise": r.allowable_professional_tax_paise,
                  "income_under_salaries_paise": r.income_under_salaries_paise}
                 for r in ann.rows],
        "problems": ann.problems,
        "gaps": ann.gaps,
        "totals": ann.totals(),
        "ready": ann.is_ready,
        # What the year's detail is called and what TRACES makes of it, by the year's Act (POST-A-629).
        "heading": heading,
        "note": annexure2_domain.salary_detail_note(financial_year),
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.",
    })


@router.get("/24q-annexure-ii.csv")
def form_24q_annexure_ii_csv(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The same annexure, as the file the CA keys into the FVU utility.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    ONE ASSEMBLY, TWO RENDERINGS. The screen reads the JSON above and this
    writes the CSV, both from _assemble_annexure_ii — so what a CA approved on
    screen is what leaves in the file. A CSV built in the browser from the JSON
    would be a second answer to "what is income under the head Salaries", and
    the §16(iii) treatment alone (§115BAC(2)(i) allows clause (ia) and nothing
    else) is enough to make the two disagree.

    A NOT-READY YEAR STILL DOWNLOADS, and the reasons are IN the file — same
    rule as the 24Q working paper. This is what a CA checks BEFORE filing Q4,
    and refusing to produce it refuses to show them what is wrong.
    """
    from fastapi.responses import Response

    ann = _assemble_annexure_ii(current_user, client_id, financial_year)
    blob = annexure2_domain.to_csv(ann, financial_year=financial_year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what=f"{annexure2_domain.salary_detail_heading(financial_year)} (CSV)",
                                route="/api/payroll/24q-annexure-ii.csv", client_id=client_id)
    return Response(
        content=blob, media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="annual-salary-detail-{financial_year}.csv"'},
    )


@router.get("/reports/statutory-summary")
def statutory_summary(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {})
    run = db.table("payroll_runs").select("*").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("month", month).execute()
    if not run.data:
        return api_response(True, None)
    r = run.data[0]

    # WHAT GOES ON THE EPFO CHALLAN IS NOT total_pf_paise.
    #
    # That column is the 12% either side — employee and employer — and there
    # are two more amounts remitted on the SAME challan, which migration 329
    # added and this summary never learned about:
    #
    #   EDLI          0.5% of PF wages (the insurance rate is "as notified": owner list S49)
    #   admin charge  0.5%, floored at Rs 500 per ESTABLISHMENT per month
    #
    # So a CA reconciling this screen against the challan they are about to pay
    # was short by roughly 1% of PF wages every month — about Rs 150 a member at
    # the Rs 15,000 ceiling — and had no line to explain the difference. The
    # LEDGER was fixed for exactly this in migration 329; this screen was not.
    #
    # Both are reported separately AND totalled, because the separation is what
    # the ECR needs and the total is what gets paid.
    pf_contributions = int(r.get("total_pf_paise") or 0)
    edli = int(r.get("total_edli_paise") or 0)
    pf_admin = int(r.get("total_pf_admin_paise") or 0)

    # apex-payroll-yearend-10: `pf_admin` above is `payroll_admin_charge`'s own
    # FLOORED figure (create_run/recompute_run apply the ₹500-per-establishment
    # minimum once, on the RUN total, because the floor is not per member —
    # domain/payroll/statutory.admin_charge_for_establishment). Each SLIP still
    # carries its own true, unfloored 0.5% — the salary register and the
    # payslip PDF both read it — so summing the slips never foots to this
    # screen's challan figure for a small client the floor actually bit. A
    # reconciling line says why, from the two real figures rather than from a
    # third recomputation: the per-slip sum, and what the floor added on top.
    slip_admin_rows = (
        db.table("payroll_slips").select("pf_admin_paise")
        .eq("run_id", r["id"]).execute().data) or []
    pf_admin_per_slip_paise = sum(int(s.get("pf_admin_paise") or 0) for s in slip_admin_rows)
    pf_admin_topup_paise = max(0, pf_admin - pf_admin_per_slip_paise)
    pf_admin_reconciliation = (
        f"PF Admin (0.5%, per employee) {rupee_text(pf_admin_per_slip_paise)}"
        + (f" + statutory minimum top-up {rupee_text(pf_admin_topup_paise)}"
           if pf_admin_topup_paise else "")
        + f" = {rupee_text(pf_admin)} challan total"
    )

    return api_response(True, {
        "month":          month,
        "pf_total_paise": pf_contributions,
        "edli_paise":     edli,
        "pf_admin_paise": pf_admin,
        # The figure to pay EPFO. Named for the challan rather than for the
        # columns it is made of, because that is the number a CA is reconciling.
        "pf_challan_total_paise": pf_contributions + edli + pf_admin,
        # apex-payroll-yearend-10: the per-slip figures (the salary register
        # CSV, the payslip PDF) are each employee's true 0.5% and never carry
        # the ₹500-per-establishment floor — that floor is settled once, here,
        # on the run total. Serving both numbers, plus the sentence that
        # reconciles them, is what lets the two screens agree instead of
        # silently disagreeing by whatever the floor added.
        "pf_admin_per_slip_paise": pf_admin_per_slip_paise,
        "pf_admin_topup_paise": pf_admin_topup_paise,
        "pf_admin_reconciliation": pf_admin_reconciliation,
        "esi_total_paise": r.get("total_esi_paise", 0),
        "pt_total_paise": r.get("total_pt_paise", 0),
        "tds_24q_paise":  r.get("total_tds_paise", 0),
        "gross_paise":    r.get("total_gross_paise", 0),
        # How much of the gross was NOT the recurring salary bill (migration
        # 331). Reported here because a month whose gross jumped is the first
        # thing a CA looks at on this screen, and a bonus is the usual reason.
        "one_time_paise": int(r.get("total_one_time_paise") or 0),
        "net_paise":      r.get("total_net_paise", 0),
        "headcount":      r.get("headcount", 0),
        "status":         r.get("status"),
    })


# ─── Employee portal provisioning ────────────────────────────────────────────
# Migration 262 made the employee portal readable; migration 264 + these three
# endpoints are what actually links an employee to a login. Guarded by
# rbac("payroll", "write") — Manager and up, the same tier that edits salaries,
# because handing someone access to salary data is a payroll decision.

class EmployeePortalInviteIn(BaseModel):
    email: EmailStr


class PayHeadFormulaTryIn(BaseModel):
    client_id: str
    formula: str = Field(max_length=400)
    month: MonthLabel


@router.post("/pay-heads/{head_id}/formula-preview")
def try_a_pay_head_formula(head_id: str, body: PayHeadFormulaTryIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """What a formula would give each active employee for a full month on the pay in force then. Nothing is saved (POST-B-153)."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"head": "", "formula": body.formula, "people": [], "total_paise": 0})
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    emps = (db.table("payroll_employees").select("*").eq("firm_id", firm_id).eq("client_id", body.client_id).eq("status", "active").execute().data) or []
    revisions = _salary_in_force(db, firm_id, body.client_id, body.month, strict=True)
    answer = pay_head_formula_service.try_a_head_formula(db, firm_id=firm_id, client_id=body.client_id, head_id=head_id, formula=body.formula,
                                                         people=[_pay_in_force(e, revisions) for e in emps])
    personal_data_access.record(current_user, kind="payroll", what="what a pay head's formula gives each employee", route="/api/payroll/pay-heads/{head_id}/formula-preview",
                                client_id=body.client_id)
    return api_response(True, answer)


@router.post("/employees/{employee_id}/portal-invite")
def invite_employee_portal(
    employee_id: str,
    data: EmployeePortalInviteIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Invite one employee to the payslip portal: the server mails them a single-use activation link.

    THE LINK IS RETURNED TO NOBODY (POST-A-552). It signs its holder in as the invitation's address, so it exists only
    in the mail the server sends; the answer says whether that mail went (`mail.sent`, and `mail.problem` in one
    sentence when it did not). Re-inviting mints a new link and the earlier one stops working.
    """
    _assert_employee_scope(_db(), current_user, employee_id)
    result = employee_portal_service.invite_employee(
        current_user["firm_id"], employee_id, str(data.email), actor=current_user)
    return api_response(True, result)


@router.post("/employees/{employee_id}/portal-revoke")
def revoke_employee_portal(
    employee_id: str,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Withdraw portal access. Clears the identity binding as well as the flag,
    so re-enabling later cannot silently restore an ex-employee's access."""
    _assert_employee_scope(_db(), current_user, employee_id)
    return api_response(True, employee_portal_service.revoke_employee_portal(
        current_user["firm_id"], employee_id, actor=current_user))


@router.get("/employees/{employee_id}/portal-status")
def employee_portal_status(
    employee_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Whether this employee has been invited / activated. Never returns the
    token hash."""
    emp_client = _assert_employee_scope(_db(), current_user, employee_id)
    personal_data_access.record(current_user, kind="payroll", what="an employee's portal status",
                                route="/api/payroll/employees/{employee_id}/portal-status", client_id=emp_client,
                                record_type="payroll_employee", record_id=employee_id)
    return api_response(True, employee_portal_service.portal_status(
        current_user["firm_id"], employee_id, actor=current_user))


# ─── Employee income-tax declarations (IT Act §192, Rule 26C / Form 12BB) ─────
#
# Three statutory objects, kept apart — see domain/payroll/declarations.py for
# why conflating any two of them gets §192 wrong:
#   * the REGIME INTIMATION to the employer (Circular 04/2023) — withholding;
#   * the §115BAC(6) ELECTION (Form 10-IEA or the return) — the assessment;
#   * the FORM 12BB statement (Rule 26C) — the evidence.

@router.put("/declarations")
def upsert_declaration(
    body: DeclarationIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record or replace an employee's declaration for a financial year.

    Submitted, not draft: a declaration reaching this endpoint is one the
    employee is standing behind, and payroll withholds on it from the next run.
    Its Chapter VI-A lines are replaced wholesale rather than merged — a
    declaration is a statement of the whole year's intent, and merging would
    leave a withdrawn investment silently in place.

    Validation refuses what cannot be given effect (a missing landlord PAN
    above the Rule 26C threshold, a section this module does not compute) and
    reports separately, without refusing, the things a CA must know — chiefly
    that an old-regime intimation is not a §115BAC(6) election.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)

    candidate = decl_domain.Declaration(
        employee_id=body.employee_id,
        fy=body.fy,
        regime=body.regime,
        status=decl_domain.STATUS_SUBMITTED,
        rent_paid_declared_paise=max(0, body.rent_paid_declared_paise),
        landlord_name=body.landlord_name or "",
        landlord_address=body.landlord_address or "",
        landlord_pan=(body.landlord_pan or "").upper(),
        rent_is_metro=bool(body.rent_is_metro),
        lta_declared_paise=max(0, body.lta_declared_paise),
        home_loan_interest_declared_paise=max(0, body.home_loan_interest_declared_paise),
        lender_name=body.lender_name or "",
        lender_pan=(body.lender_pan or "").upper(),
        other_income_declared_paise=max(0, body.other_income_declared_paise),
        house_property_loss_declared_paise=max(0, body.house_property_loss_declared_paise),
        other_tds_declared_paise=max(0, body.other_tds_declared_paise),
        other_tcs_declared_paise=max(0, body.other_tcs_declared_paise),
    )
    for it in body.items:
        candidate.items.append(decl_domain.DeclarationItem(
            section=it.section,
            label=it.label or "",
            amount_declared_paise=max(0, it.amount_declared_paise),
            proof_reference=it.proof_reference or "",
            proof_attachments=it.proof_attachments or [],
        ))

    problems = decl_domain.validate(candidate)
    if problems:
        raise HTTPException(status_code=422, detail={"message": "The declaration was not saved.", "problems": problems})

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    if not db:
        return api_response(True, {"declaration": None, "problems": [],
                                   "notices": decl_domain.notices(candidate)})
    _employee_of_client(db, current_user, body.employee_id, body.client_id)

    # ONE TRANSACTION (migration 548, POST-A-340): the header is written, every verified column is RESET, the lines are replaced
    # wholesale and the declaration's row is locked meanwhile, all inside `file_it_declaration`. It used to be an upsert on the
    # (employee_id, fy) index, a delete of the old lines and an insert per line, with no put-back at all, so two filings at the
    # same instant could leave the header of one beside the lines of the other. The staff door replaces a VERIFIED declaration as it
    # always has (`refuse_verified=False`): re-declaring means the figures claimed are no longer the figures the CA checked, and
    # carrying the old verdict forward would let a raised claim inherit the proof for a smaller one.
    try:
        decl_id = it_declaration_service.file_declaration(
            db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=body.employee_id, fy=body.fy,
            regime=body.regime,
            rent_paid_declared_paise=max(0, body.rent_paid_declared_paise),
            landlord_name=body.landlord_name or "", landlord_address=body.landlord_address or "",
            landlord_pan=(body.landlord_pan or "").upper(), rent_is_metro=bool(body.rent_is_metro),
            lta_declared_paise=max(0, body.lta_declared_paise),
            home_loan_interest_declared_paise=max(0, body.home_loan_interest_declared_paise),
            lender_name=body.lender_name or "", lender_pan=(body.lender_pan or "").upper(),
            other_income_declared_paise=max(0, body.other_income_declared_paise),
            house_property_loss_declared_paise=max(0, body.house_property_loss_declared_paise),
            other_tds_declared_paise=max(0, body.other_tds_declared_paise),
            other_tcs_declared_paise=max(0, body.other_tcs_declared_paise),
            # Already parsed and normalised by DeclarationItemIn: what is stored is the shape `domain/attachments` produced,
            # never what the caller sent.
            items=[{"section": i.section, "label": i.label, "amount_declared_paise": i.amount_declared_paise,
                    "proof_reference": i.proof_reference, "proof_attachments": i.proof_attachments or []}
                   for i in candidate.items],
            refuse_verified=False)
    except it_declaration_service.DeclarationBusy as exc:
        raise HTTPException(status_code=409, detail="This declaration was being changed at the same moment. Reload it and "
                                                    "record it again.") from exc
    except it_declaration_service.DeclarationOutOfScope as exc:
        raise HTTPException(status_code=404, detail="Employee not found.") from exc

    timeline_service.log(
        body.client_id, "work", "IT Declaration Recorded",
        f"Tax declaration recorded for {body.fy} on the "
        f"{body.regime} regime", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_it_declaration", entity_id=decl_id,
        actor_id=current_user.get("auth_user_id"))

    return api_response(True, {
        "declaration_id": decl_id,
        "problems": [],
        "notices": decl_domain.notices(candidate),
    })


#: The provisions the declarations screen names beside a claim (domain/tds/provisions.py holds both Acts' words).
_DECLARED_PROVISIONS = ("reported_to_employer", "rent_allowance", "leave_travel", "home_loan_interest", "declared_deductions", "standard_deduction", "default_regime",
                        "salary_estimate")


@router.get("/declarations")
def list_declarations(
    client_id: str = Query(...),
    *,
    fy: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Every declaration for a client and financial year, with what is wrong
    with it and what the CA must know about it.

    PROBLEMS are reasons a claim cannot be allowed as it stands — a missing
    landlord PAN above the Rule 26C threshold, a section this module cannot
    give effect to. NOTICES are things that do not block: an old-regime
    intimation that still needs Form 10-IEA, a claim the new regime disallows,
    proofs outstanding with the fourth quarter approaching.

    Both are computed here rather than by the caller. A declaration an employee filed before 25-10-2026 was written straight
    through PostgREST and never passed through validate(), so for those this list is the first place anyone sees what is wrong
    with what they filed; since then the employee's own door (`PUT /api/portal/employee/tax-declaration`) applies the same
    validation before anything is stored.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    # What each claim's provision is called in this year's Act, so the screen labels a claim without knowing which Act that is (POST-A-899).
    named = {name: provision(name, fy_label=fy, short=True) for name in _DECLARED_PROVISIONS}
    named.update({key: provision(f"claim_{key}", fy_label=fy, short=True) for key in decl_domain.VALID_SECTIONS})
    if not db:
        return api_response(True, {"declarations": [], "provisions": named})

    heads = (db.table("payroll_it_declarations").select("*")
             .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
             .eq("fy", fy).execute().data) or []
    items_by_decl: dict = {}
    if heads:
        rows = (db.table("payroll_it_declaration_items").select("*")
                .in_("declaration_id", [h["id"] for h in heads]).execute().data) or []
        for r in rows:
            items_by_decl.setdefault(r.get("declaration_id"), []).append(r)

    out = []
    for h in heads:
        d = _declaration_from_rows(h, items_by_decl.get(h["id"], []))
        out.append({**h,
                    "items": items_by_decl.get(h["id"], []),
                    # PROBLEMS as well as notices, because an employee filing
                    # through the portal writes the tables directly and never
                    # passes through this module's validate(). Rule 26C lives
                    # here, in one place; this list is where the person who has
                    # to act on it sees it. A declaration missing the landlord's
                    # PAN is a claim that cannot be allowed as it stands, and
                    # the CA needs to know that before Q4, not after.
                    "problems": decl_domain.validate(d),
                    "notices": decl_domain.notices(d)})
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the employees' tax declarations",
                                route="/api/payroll/declarations", client_id=client_id)
    return api_response(True, {"declarations": out, "provisions": named})


@router.post("/declarations/{declaration_id}/verify")
@audited("payroll_it_declaration", "verify")
def verify_declaration(
    declaration_id: str,
    body: DeclarationVerifyIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record what the proofs actually support.

    A verified amount may be LESS than what was declared and never more; the
    domain layer refuses the reverse and migration 296 carries the same rule as
    a CHECK constraint, because a table's own rules are the last line of defence for a write that reaches it by any door.

    `proofs_verified` is the switch that matters. Until it is set, the declared
    figures keep reducing tax for the first three quarters; from the fourth they
    stop, because §192(1) makes the EMPLOYER answerable for a correct deduction
    and an unproved claim left in place becomes a Q4 shortfall with no salary
    left to recover it from.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"declaration_id": declaration_id, "problems": []})

    head = (db.table("payroll_it_declarations").select("*")
            .eq("id", declaration_id).eq("firm_id", current_user["firm_id"])
            .eq("client_id", body.client_id)
            .maybe_single().execute().data)
    if not head:
        raise HTTPException(status_code=404, detail="Declaration not found")

    rows = (db.table("payroll_it_declaration_items").select("*")
            .eq("declaration_id", declaration_id).execute().data) or []
    by_section = {r.get("section"): r for r in rows}

    def _proved(value, declared_field: str, label: str) -> int:
        """A proof may support LESS than was claimed, never more."""
        declared = int(head.get(declared_field) or 0)
        if value is None:
            return int(head.get(declared_field.replace("declared", "verified")) or 0)
        if value > declared:
            raise HTTPException(
                status_code=422,
                detail=f"{label}: {rupee_text(value)} verified against "
                       f"{rupee_text(declared)} declared. A proof can support less "
                       f"than was claimed, never more — raise the declaration first.")
        return max(0, int(value))

    now = datetime.now(timezone.utc).isoformat()

    for it in body.items:
        row = by_section.get(it.section)
        if not row:
            raise HTTPException(
                status_code=422,
                detail=f"No {it.section} line was declared, so there is nothing to "
                       f"verify against it.")
        declared = int(row.get("amount_declared_paise") or 0)
        verified = int(it.amount_verified_paise or 0)
        if verified > declared:
            raise HTTPException(
                status_code=422,
                detail=f"{it.section}: {rupee_text(verified)} verified against "
                       f"{rupee_text(declared)} declared. A proof can support less "
                       f"than was claimed, never more — raise the declaration first.")
        # Spelled out rather than assembled so the column check can read it.
        # `proof_attachments` is omitted entirely when the request did not send
        # it: None means UNCHANGED and an empty list REMOVES, so writing
        # `or []` here would wipe an employee's uploads every time a CA saved
        # a verified amount without re-sending them.
        patch = {
            "amount_verified_paise": max(0, verified),
            "status": it.status or decl_domain.ITEM_VERIFIED,
            "proof_reference": it.proof_reference or row.get("proof_reference") or "",
        }
        if it.proof_attachments is not None:
            patch["proof_attachments"] = it.proof_attachments
        db.table("payroll_it_declaration_items").update(
            patch).eq("id", row["id"]).execute()

    # Spelled out rather than assembled, so the column check can read it.
    db.table("payroll_it_declarations").update({
        "proofs_verified": bool(body.proofs_verified),
        "rent_paid_verified_paise": _proved(
            body.rent_paid_verified_paise, "rent_paid_declared_paise", "Rent"),
        "lta_verified_paise": _proved(
            body.lta_verified_paise, "lta_declared_paise", "Leave travel"),
        "home_loan_interest_verified_paise": _proved(
            body.home_loan_interest_verified_paise,
            "home_loan_interest_declared_paise", "Home loan interest"),
        "status": (decl_domain.STATUS_VERIFIED if body.proofs_verified
                   else head.get("status") or decl_domain.STATUS_SUBMITTED),
        "verified_at": now if body.proofs_verified else head.get("verified_at"),
        "verified_by": (current_user.get("id") if body.proofs_verified
                        else head.get("verified_by")),
        "updated_at": now,
    }).eq("id", declaration_id).execute()

    timeline_service.log(
        body.client_id, "work", "IT Declaration Verified",
        f"Investment proofs reviewed for {head.get('fy')}", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_it_declaration", entity_id=declaration_id,
        actor_id=current_user.get("auth_user_id"))

    return api_response(True, {"declaration_id": declaration_id, "problems": []})


# ─── Statutory position, computed here rather than in the browser ─────────────

@router.get("/tds-projection")
def tds_projection(
    client_id: str = Query(...),
    employee_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    current_user: dict = Depends(rbac("payroll", "read")),
):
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
    return api_response(True, projection)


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
    if not db:
        return {
            "financial_year": fy, "employee_id": employee_id,
            "months": [], "estimated_annual_tds_paise": 0,
            "deducted_so_far_paise": 0, "months_paid": 0,
            "projected_monthly_paise": 0, "gaps": [],
        }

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
                 if r.get("month") and _fy_for_month(r["month"]) == fy}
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
                actual[mo] = {"gross_paise": int(sl.get("gross_paise") or 0), "salary_paise": _salary_paid(sl),
                              "tds_paise": int(sl.get("tds_paise") or 0)}

    # The FIRST month with no released slip is the one the projection is FOR.
    # §192(3) spreads what is left over the months that remain, so that single
    # figure IS the projection for every remaining month — computing each one
    # separately would re-spread an already-spread number.
    # AN OPENING POSITION covers the months before the product ran payroll for this client (POST-A-082): they are not
    # "to come", they have no slip, and what they carried is added to what was deducted and paid.
    opening = next((opening_domain.as_opening(r) for r in _opening_positions(db, firm_id, client_id, fy)
                    if str(r["employee_id"]) == str(employee_id)), None)
    opening_first = opening.first_month if opening else None
    # A MONTH BEFORE THE EMPLOYEE JOINED IS NOT A MONTH TO COME (POST-A-876): nothing is paid for it, so it is neither projected
    # nor counted among the months the year's tax is spread over. Only for a joining date that falls inside this year; one that
    # cannot be read keeps all twelve months, which is `_months_employed_in_fy`'s own direction.
    employed = _months_employed_in_fy(emps[0].get("joining_date"), fy)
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
        emp = _pay_in_force(pay_head_service.put_on_all(db, firm_id, client_id, next_month, emps)[0],
                            _salary_in_force(db, firm_id, client_id, next_month))
        emp = employer_nps_service.put_nps_on_all(db, firm_id, client_id, next_month, [emp])[0]
        declarations = _declarations_for_run(db, firm_id, client_id, fy)
        decl = declarations.get(employee_id)
        if decl is None:
            gaps.append(
                "No submitted tax declaration for this employee, so the "
                f"projection is the default of {provision('default_regime', fy_label=fy)} — new regime, standard "
                "deduction only. A declaration submitted later changes it, and "
                f"{provision('salary_catch_up', fy_label=fy, short=True)} then settles the difference inside the year.")
        # What the employee furnished of salary from another employer, as the RUN for this month would read it: the same
        # reader, the same month, so the projection stays the run's own figure. A failed read is said, never a nil.
        reported = _other_employer_reported(db, firm_id, client_id, next_month, fy)
        slip = _compute_slip(
            emp, None, fy=fy, pt_month=m,
            esi_covered_at_period_start=False,
            declaration=decl,
            tds_already_deducted_paise=deducted,
            months_already_paid=months_paid,
            gross_already_paid_paise=sum(a["salary_paise"] for a in actual.values()) + (opening.gross_paise if opening else 0),
            months_employed_in_fy=_months_employed_in_fy(emp.get("joining_date"), fy),
            firm_pt_slabs=_read_firm_pt_slabs(db, firm_id),
            pt_on=date(y, m, calendar.monthrange(y, m)[1]),
            perquisites_paise=_perquisites_for_run(db, firm_id, client_id, fy).get(employee_id, 0),
            one_time=None,
            client_pf=_client_pf(db, firm_id, client_id),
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


@router.get("/statutory-position")
def statutory_position(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query(description='"YYYY-MM"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """PF, ESI and gratuity for every employee of a client, as at a month.

    Distinct from /reports/statutory-summary, which reports what a FINALISED RUN
    actually deducted. This one projects from the employee master and answers
    "where does each employee stand today" — including people no run has covered
    yet, and gratuity, which no run computes.

    THIS EXISTS BECAUSE THE FRONTEND WAS COMPUTING IT

    app/payroll/statutory/page.tsx carried its own calcPF, calcESIC and
    calcGratuity in TypeScript, with its own copies of the ₹15,000 and ₹21,000
    ceilings — against CLAUDE.md's rule that computation lives in apps/api. They
    had drifted from the backend in four ways, each of them wrong in a
    different direction:

      * PF was computed on BASIC ALONE. §6 of the EPF Act says basic wages plus
        dearness allowance, which task #229 fixed on the backend and never here.
        Every employee with a DA component had their PF understated.
      * the employer's 12% was split as a flat 3.67% / 8.33%. The EPS half is
        capped at 8.33% of the ceiling (₹1,250), so above the ceiling the split
        is not 3.67/8.33 at all — and eps_eligible (migration 295) was not
        considered, so a member excluded from EPS by GSR 609(E) was shown a
        pension contribution they do not get.
      * ESI ignored Rule 50: someone whose wages cross the ceiling mid-period
        stays in the scheme until the period ends.
      * gratuity read `emp.date_of_joining`, WHICH IS NOT A COLUMN. The column
        is joining_date (migration 093). Because the page selected "*", PostgREST
        returned rows without that key rather than erroring, so the value was
        undefined for everyone and GRATUITY DISPLAYED AS ZERO FOR EVERY
        EMPLOYEE, silently, for as long as the page has existed.

    All four are now one implementation, here, with the tests that already
    guard it.

    `as at a month` matters for gratuity: length of service is measured to the
    end of that month, so the figure is "what would be payable if they left
    now" — which is what a provision is for.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)

    # Validated BEFORE the database is reached: whether the input is well formed
    # has nothing to do with whether there is a database behind it, and a
    # malformed month that returns an empty result instead of a 422 tells the
    # caller their query found nothing rather than that they asked wrongly.
    try:
        y, m = int(month[:4]), int(month[5:7])
        as_at = date(y, m, calendar.monthrange(y, m)[1])
    except (ValueError, IndexError) as _cause:
        raise HTTPException(status_code=422, detail='month must be "YYYY-MM"') from _cause
    fy = _fy_for_month(month)

    db = _db()
    if not db:
        return api_response(True, {"month": month, "rows": [], "totals": {},
                                   "gaps": []})

    emps = (db.table("payroll_employees").select("*")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .eq("status", "active").execute().data) or []

    esi_covered_earlier = _members_contributing_earlier_this_period(
        db, current_user["firm_id"], client_id, month)
    # THE PAY THIS MONTH, not the master's current value. Without this the
    # projection described the pay somebody was on before their revision took
    # effect, while the run for the same month paid — and deducted on — the
    # revised figure.
    revisions = _salary_in_force(db, current_user["firm_id"], client_id, month)
    emps = _with_the_months_own_items(db, current_user["firm_id"], client_id, month, emps)

    # THE MONTH'S OWN RUN, WHEN ONE EXISTS — not just its revision. Reading the
    # standing structure and re-projecting a full month is right for a client
    # with no run yet (the docstring's "people no run has covered"), and wrong
    # for one who already has: attendance and LOP are facts about THIS month
    # that only the run's own slips carry — `_pay_in_force` resolves WHICH
    # salary applied, never how many days of it were actually worked. An
    # employee with a single day of LOP in September showed a full month's PF
    # here while the real September run — draft or finalised, it makes no
    # difference; a draft has computed the month even though it has not yet
    # PAID it (PAY-04 is about crediting withholding/contribution HISTORY that
    # has not happened, not about which figure is more accurate for the month
    # itself) — correctly deducted on the LOP-adjusted figure. Any status
    # qualifies for exactly that reason: draft, review, finalized or paid all
    # carry the same `_compute_slip` output, the same one the Payslip Summary
    # report reads via `useSlips({run_id})`.
    run_rows = (db.table("payroll_runs").select("id")
               .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
               .eq("month", month).limit(1).execute().data) or []
    slips_by_emp: dict[str, dict] = {}
    if run_rows:
        slip_rows = (db.table("payroll_slips").select("*")
                    .eq("run_id", run_rows[0]["id"]).execute().data) or []
        slips_by_emp = {str(s["employee_id"]): s for s in slip_rows}

    client_pf = _client_pf(db, current_user["firm_id"], client_id)

    rows: list[dict] = []
    gaps: list[str] = []
    # Read only for the people no run has covered: a slip carries its own.
    voluntary_chosen = {} if len(slips_by_emp) >= len(emps) else _voluntary_pf_to_project(db, current_user["firm_id"], client_id, month, gaps)
    totals = {"pf_employee_paise": 0, "pf_employer_paise": 0,
              "pf_employer_eps_paise": 0, "pf_employer_epf_paise": 0,
              "edli_paise": 0, "pf_admin_paise": 0,
              "esi_employee_paise": 0, "esi_employer_paise": 0,
              "gratuity_paise": 0}

    for emp in emps:
        emp = _pay_in_force(emp, revisions)
        slip = slips_by_emp.get(str(emp["id"]))

        if slip is not None:
            # THE RUN'S OWN FIGURES, ALREADY COMPUTED ON THIS MONTH'S REAL
            # ATTENDANCE — read, never recomputed, for the same reason a
            # released payslip's PF/EPS split is stored rather than re-derived
            # at ECR time (migration 295): two implementations of one figure
            # drift, and this screen is not the one that gets to be the second.
            basic = int(slip.get("basic_paise") or 0)
            da = int(slip.get("da_paise") or 0)
            gross = int(slip.get("gross_paise") or 0)
            pf = {"employee": int(slip.get("pf_employee_paise") or 0),
                  "employer": int(slip.get("pf_employer_paise") or 0),
                  "employer_eps": int(slip.get("pf_employer_eps_paise") or 0),
                  "employer_epf": int(slip.get("pf_employer_epf_paise") or 0),
                  "edli": int(slip.get("edli_paise") or 0),
                  "admin": int(slip.get("pf_admin_paise") or 0)}
            esi = {"employee": int(slip.get("esi_employee_paise") or 0),
                  "employer": int(slip.get("esi_employer_paise") or 0)}
            wb_wages_paise = int(slip.get("pf_wages_paise") or 0)
            wb_addback_paise = int(slip.get("pf_wages_addback_paise") or 0)
            wb_rule_applied = bool(slip.get("pf_wages_rule_applied"))
            # What the run applied, read off the slip like every other figure
            # here — never re-decided from the employee row, which may have
            # changed since the month was computed.
            pf_elected = bool(slip.get("pf_on_actual_wages"))
            voluntary_paise = int(slip.get("pf_voluntary_paise") or 0)
            wb_counted, wb_other = slip.get("pf_wages_employer_pf_counted"), slip.get("pf_wages_other_reading_paise")
        else:
            basic = int(emp.get("basic_paise") or 0)
            da = _percent_of(basic, emp.get("da_percent", 0))
            hra = _percent_of(basic, emp.get("hra_percent", 0))
            lta = int(emp.get("lta_paise") or 0)
            medical = int(emp.get("medical_paise") or 0)
            special = int(emp.get("special_allowance_paise") or 0)
            other = int(emp.get("other_allowances_paise") or 0)
            own = pay_heads.earned(pay_heads.held_by(emp))
            gross = basic + hra + da + lta + medical + special + other + own.total_paise

            # THE SAME WAGE BASE THE RUN DEDUCTS ON, through the same helper.
            # This projected `basic + da`, which has been the wrong rule since
            # the Labour Codes commenced on 21-11-2025 — so this screen showed
            # ₹1,200 of employee PF for an employee the payroll run deducted
            # ₹1,680 from (₹10,000 basic, ₹18,000 HRA: exclusions are 64% of
            # total, the excess over half is deemed wages and the base is
            # ₹14,000). Two PF figures for one employee, and the CA has no way
            # to tell which the challan will carry. The month decides which
            # side of commencement this sits on, so a position asked for an
            # earlier month still answers at that month's rule.
            components = dict(
                basic_paise=basic, da_paise=da, hra_paise=hra, lta_paise=lta,
                medical_paise=medical, special_allowance_paise=special,
                other_allowances_paise=other, own_wages_paise=own.pf_wages_paise, own_excluded_paise=own.pf_excluded_paise,
                fy=fy, month=m,
            )
            _pw = _pf_wage(emp, components, client_pf=client_pf)
            _wb, pf, pf_elected = _pw.base, _pw.pf, _pw.elected
            wb_other = _pw.other_wages_paise
            wb_counted = None if wb_other is None else bool(client_pf.employer_pf_counted)
            # The run's own ESI wage (POST-A-751): s.2(88) for a month the Code governs, gross before it.
            esi = (_compute_esi(_esi_wage_of(components, own, _pw, gross, 0), fy,
                                covered_at_period_start=emp["id"] in esi_covered_earlier, wage_limit_paise=_esi_wage_limit(emp, fy))
                   if emp.get("esi_applicable") else {"employee": 0, "employer": 0})
            esi = _esi_shares_payable(emp, esi, fy, m)
            wb_wages_paise = _wb.wages_paise
            wb_addback_paise = _wb.deemed_addback_paise
            wb_rule_applied = _wb.rule_applied
            pf, voluntary_paise = _pf_with_voluntary_projected(
                pf, emp, voluntary_chosen.get(str(emp["id"])), gross=gross, wages=wb_wages_paise, esi_employee=esi["employee"], elected=pf_elected,
                month=month, fy=fy or current_fy(as_at), gaps=gaps, reduced=client_pf.reduced)

        joining = emp.get("joining_date")
        grat = gratuity_domain.compute(
            **_gratuity_wages(emp, as_at, client_pf),
            joining=date.fromisoformat(str(joining)) if joining else None,
            leaving=as_at,
            covered_by_the_act=bool(emp.get("gratuity_act_covered", True)),
            **_fixed_term_for_gratuity(emp, as_at),
        )
        for r in grat.reasons:
            # Not eligible yet is the ordinary case, not a problem worth
            # reporting for every junior employee in the firm. A MISSING
            # joining date is, because it is the one that looks identical.
            if not joining:
                gaps.append(f"{emp.get('name') or emp['id']}: {r}")

        rows.append({
            "employee_id": emp["id"],
            "name": emp.get("name"),
            "basic_paise": basic,
            "da_paise": da,
            "gross_paise": gross,
            # The §2(88) working, the same three fields the payslip stores
            # (migration 334), so a CA reconciling this screen against a
            # challan can see WHY the base differs from basic + DA.
            "pf_wages_paise": wb_wages_paise,
            "pf_wages_addback_paise": wb_addback_paise,
            "pf_wages_rule_applied": wb_rule_applied,
            "pf_wages_employer_pf_counted": wb_counted,
            "pf_wages_other_reading_paise": wb_other,
            "pf_applicable": bool(emp.get("pf_applicable")),
            # Always present (a screen cannot tell an absent key from a false
            # one): PF is on ACTUAL wages above the ceiling by the employer's
            # recorded election (payroll-22). The screen labels the row; it
            # decides nothing.
            "pf_on_actual_wages": pf_elected,
            # How much of the employee's figure below is their own voluntary contribution, which the employer does not match (POST-A-806).
            "pf_voluntary_paise": voluntary_paise,
            "esi_applicable": bool(emp.get("esi_applicable")),
            "pf_employee_paise": pf["employee"],
            "pf_employer_paise": pf["employer"],
            "pf_employer_eps_paise": pf["employer_eps"],
            "pf_employer_epf_paise": pf["employer_epf"],
            "edli_paise": pf["edli"],
            "pf_admin_paise": pf["admin"],
            "eps_eligible": bool(emp.get("eps_eligible", True)),
            "esi_employee_paise": esi["employee"],
            "esi_employer_paise": esi["employer"],
            "joining_date": joining,
            "gratuity_payable_paise": grat.payable_paise,
            "gratuity_eligible": grat.eligible,
            # The monthly wage the figure is on (section 2(88)'s from 21-11-2025), which is not this month's basic and DA (POST-C-132).
            "gratuity_wages_paise": grat.wages_paise,
            "gratuity_basis": grat.basis,
            # `completed_years` — the plain §4(1) floor, the SAME figure
            # `grat.reasons` states ("N completed years of service. §4(1)
            # requires five..."). `service_years_counted` is a DIFFERENT
            # number: §4(2)'s "part thereof in excess of six months" rounds
            # UP for the PAYABLE formula once eligible, so an employee at
            # 4 years 9 months read completed_years=4 in the reason and
            # service_years_counted=5 here — the screen and its own tooltip
            # disagreeing about the same employee. Displaying the counted
            # figure is right only once inside gratuity_payable_paise's own
            # arithmetic; as a stated "years of service" it is never this.
            "gratuity_years": grat.completed_years,
            "gratuity_reasons": grat.reasons,
        })
        totals["pf_employee_paise"] += pf["employee"]
        totals["pf_employer_paise"] += pf["employer"]
        totals["pf_employer_eps_paise"] += pf["employer_eps"]
        totals["pf_employer_epf_paise"] += pf["employer_epf"]
        totals["edli_paise"] += pf["edli"]
        totals["pf_admin_paise"] += pf["admin"]
        totals["esi_employee_paise"] += esi["employee"]
        totals["esi_employer_paise"] += esi["employer"]
        totals["gratuity_paise"] += grat.payable_paise

    # The EPF administrative charge has a statutory MINIMUM of ₹500 a month per
    # ESTABLISHMENT, not per member — so it can only be settled on the run
    # total, never on one payslip. MOVED to domain/payroll/statutory.py rather
    # than copied when create_run needed the same rule: two implementations of
    # one statutory floor drift, and this one was the only place that had it.
    totals["pf_admin_paise"] = payroll_admin_charge(totals["pf_admin_paise"], fy)

    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's PF, ESI and gratuity position",
                                route="/api/payroll/statutory-position", client_id=client_id)
    return api_response(True, {
        "month": month, "financial_year": fy,
        "rows": rows, "totals": totals, "gaps": gaps,
    })


# ─── Full and final settlement ───────────────────────────────────────────────

class InLieuIn(BaseModel):
    """One other payment for leaving, with the facts its exemption turns on (section 17(3); domain/payroll/in_lieu.py)."""
    kind: str
    amount_paise: int
    label: str = Field(default="", max_length=80)
    approved_scheme: bool = False
    section_25f_paise: int = 0
    vrs_conditions_met: Optional[bool] = None

    def payment(self) -> "in_lieu.Payment":
        return in_lieu.Payment(**self.model_dump())


class SettlementIn(BaseModel):
    """What only a human knows about a departure.

    Everything else — length of service, wages, PF, the gratuity and leave
    formulae — comes off the employee master and the year's payslips. These are
    the facts no record holds: why they left, what the contract says about
    notice, and what they still owe.
    """
    client_id: str
    leaving_date: IsoDate                      # ISO
    on_death_or_disablement: bool = False
    # A fixed-term employee's five years are waived on the EXPIRY of the term (section 53(1), second proviso), so the person recording
    # the settlement says whether that is why the employment ended; a recorded contract end date that has been reached says it too
    # (POST-A-526, `_fixed_term_for_gratuity`). Meaningless for an employee not recorded as on fixed-term employment.
    fixed_term_contract_expired: bool = False
    # A fixed-term employee who left BEFORE the term ended: the employer pays on one year of service, the Ministry's reading, where the
    # section's own words need five (POST-C-132). The person recording the settlement says it; nothing assumes it.
    fixed_term_one_year_though_left_early: bool = False
    on_retirement: bool = True             # decides §10(10AA) entirely
    is_government_employee: bool = False

    salary_to_last_day_paise: int = 0
    leave_days_encashed: int = 0
    leave_encashment_paise: int = 0

    # §12 of the Bonus Act compares ₹7,000 with the minimum wage for the
    # scheduled employment. There is no table of those; supplying it is a
    # human step.
    bonus_accounting_year: Optional[str] = None
    bonus_rate_bps: int = 833
    bonus_months_worked: int = 0
    bonus_working_days: int = 0
    minimum_wage_monthly_paise: Optional[int] = None

    notice_pay_recovered_paise: int = 0
    loans_outstanding_paise: int = 0
    other_recoveries_paise: int = 0

    # Lifetime limits under §10(10) and §10(10AA) are aggregated across
    # employers. Absent, the full limit is assumed and the response says so.
    gratuity_exemption_already_used_paise: Optional[int] = None
    leave_exemption_already_used_paise: Optional[int] = None
    gratuity_amount_actually_paid_paise: Optional[int] = None
    average_last_ten_months_paise: Optional[int] = None

    # Compensation for the employment ending, retrenchment or voluntary-retirement money, a Keyman policy's sum (POST-B-166).
    in_lieu: list[InLieuIn] = []


def _parse_leaving_date(value: str) -> date:
    """Validated BEFORE the database is reached, in both settlement endpoints.

    Whether the input is well formed has nothing to do with whether there is a
    database behind it, and a malformed date that returns an empty result
    instead of a 422 tells the caller their request found nothing rather than
    that they asked wrongly.
    """
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError) as _cause:
        raise HTTPException(status_code=422,
                            detail="leaving_date must be ISO (YYYY-MM-DD)") from _cause


def _fixed_term_for_gratuity(emp: dict, on: date, stated_expired: bool = False) -> dict:
    """The two facts `gratuity.compute` takes about fixed-term employment, read off the employee row (POST-A-526).

    `fixed_term` is the record. `fixed_term_expired` is true only for a recorded fixed-term employee whose term has expired: stated by the
    person recording the settlement, or the contract's recorded end date reached on `on`. Both callers of the computation read it here so
    a third cannot forget one.
    """
    recorded = bool(emp.get("fixed_term_employment"))
    end = emp.get("fixed_term_end_date")
    try:
        end_date = date.fromisoformat(str(end)[:10]) if end else None
    except ValueError:
        # fixed_term_end_date is a DATE column; unreadable text is no recorded end date, so expiry rests on what the person stated.
        end_date = None
    return {
        "fixed_term": recorded,
        "fixed_term_expired": recorded and (bool(stated_expired) or gratuity_domain.fixed_term_has_expired(end_date, on)),
    }


def _leaver_on_the_pay_in_force(db, current_user: dict, emp: dict, body: "SettlementIn") -> tuple[dict, ClientPf]:
    """(the employee at the pay in force in the month they leave, what the client's settings decide of its provident fund).

    A salary revision is a row of its own and does not touch the employee's row, so reading the row alone settled a leaver on the pay they
    were FIRST given: gratuity, leave encashment and bonus all short after a raise (POST-A-805). The payroll run has read the revisions
    since migration 300, and this is the same merge for the same month. A failed read raises: see `_salary_in_force`."""
    month = _parse_leaving_date(body.leaving_date).isoformat()[:7]
    revisions = _salary_in_force(db, current_user["firm_id"], body.client_id, month, strict=True)
    emp = _with_the_months_own_items(db, current_user["firm_id"], body.client_id, month, [emp])[0]
    return _pay_in_force(emp, revisions), _client_pf(db, current_user["firm_id"], body.client_id)


def _compose_settlement(emp: dict, body: "SettlementIn", client_pf: ClientPf = contribution_rate.NOTHING_RECORDED):
    """(settlement, gratuity result, leaving date) from an employee and the facts.

    ONE computation path, shared by the preview and the recording. A second copy
    would drift, and the drift would be invisible: a CA would approve one set of
    figures on screen and a different set would reach the ledger.
    """
    leaving = _parse_leaving_date(body.leaving_date)

    basic = int(emp.get("basic_paise") or 0)
    da = _percent_of(basic, emp.get("da_percent", 0))
    joining = emp.get("joining_date")

    grat = gratuity_domain.compute(
        **_gratuity_wages(emp, leaving, client_pf),
        joining=date.fromisoformat(str(joining)) if joining else None,
        leaving=leaving,
        covered_by_the_act=bool(emp.get("gratuity_act_covered", True)),
        **_fixed_term_for_gratuity(emp, leaving, body.fixed_term_contract_expired),
        one_year_before_expiry=body.fixed_term_one_year_though_left_early,
        on_death_or_disablement=body.on_death_or_disablement,
        amount_actually_paid_paise=body.gratuity_amount_actually_paid_paise,
        exemption_already_used_paise=body.gratuity_exemption_already_used_paise,
        average_last_ten_months_paise=body.average_last_ten_months_paise,
    )

    leave = None
    if body.leave_encashment_paise or body.leave_days_encashed:
        leave = leave_domain.compute(
            amount_received_paise=body.leave_encashment_paise,
            average_monthly_salary_paise=(body.average_last_ten_months_paise
                                          if body.average_last_ten_months_paise is not None
                                          else basic + da),
            completed_years_of_service=grat.completed_years,
            leave_days_encashed=body.leave_days_encashed,
            on_retirement=body.on_retirement,
            retired_on=leaving,
            is_government_employee=body.is_government_employee,
            exemption_already_used_paise=body.leave_exemption_already_used_paise,
        )
        if body.average_last_ten_months_paise is None:
            leave.gaps.append(leave_domain.ten_month_average_note(leaving))

    bon = None
    if body.bonus_accounting_year:
        bon = _leavers_bonus(emp, body)

    other_lines, workings, unknown = _in_lieu_lines(body.in_lieu, in_lieu.AT_LEAVING, leaving)
    s_ = settlement_domain.build(
        salary_to_last_day_paise=body.salary_to_last_day_paise,
        gratuity=grat if (grat.eligible or grat.reasons) else None,
        leave=leave,
        bonus=bon,
        notice_pay_recovered_paise=body.notice_pay_recovered_paise,
        loans_outstanding_paise=body.loans_outstanding_paise,
        other_recoveries_paise=body.other_recoveries_paise,
        left_on=leaving,
        in_lieu=other_lines,
    )
    s_.workings.extend(workings)
    s_.gaps.extend(unknown)
    # A gratuity that is simply not due yet is an answer, not a gap — but it has
    # to be visible, or a CA cannot tell "nil" from "not computed".
    if grat.reasons:
        s_.gaps.extend(grat.reasons)
    return s_, grat, leaving


def _in_lieu_lines(asked: list[InLieuIn], kinds: dict, paid_on: date) -> tuple:
    """The lines a settlement or a later payment is made of, or a 422 naming each line that cannot be read."""
    payments = [x.payment() for x in asked]
    wrong = in_lieu.problems(payments, kinds)
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    return in_lieu.components(payments, paid_on=paid_on, fy=_fy_for_month(paid_on.isoformat()[:7]) or "", kinds=kinds)


def _leavers_bonus(emp: dict, body) -> "bonus_domain.BonusResult":
    """A leaver's bonus for the year they name, under the law of that year (POST-A-666).

    The months are the CA's own count at the pay in force now, because the last months have no payslip yet. For 2025-26 the law recorded on the
    bonus register is followed; with none recorded the higher of the two is used and the other is named."""
    basic = int(emp.get("basic_paise") or 0)
    da = _percent_of(basic, emp.get("da_percent", 0))
    own = pay_heads.earned(pay_heads.held_by(emp))
    wages = {
        bonus_domain.ACT_1965: basic + da,
        bonus_domain.CODE_2019: wage_base.code_wages(
            wage_components_paise=basic + da + own.pf_wages_paise + sum(int(emp.get(k) or 0) for k in (
                "medical_paise", "special_allowance_paise", "other_allowances_paise")),
            excluded_components_paise=_percent_of(basic, emp.get("hra_percent", 0)) + int(emp.get("lta_paise") or 0) + own.pf_excluded_paise).wages_paise,
    }
    year = body.bonus_accounting_year
    laws = bonus_domain.governing_laws(year)
    recorded = None
    db = _db()
    if len(laws) > 1 and db and emp.get("client_id"):
        rows = (db.table("bonus_declarations").select("governing_law").eq("firm_id", emp.get("firm_id")).eq("client_id", emp["client_id"])
                .eq("accounting_year", year).limit(1).execute().data) or []
        recorded = rows[0].get("governing_law") if rows else None
    answer = bonus_domain.settle([bonus_domain.compute(
        accounting_year=year, law=law, monthly_salary_paise=wages[law], months_worked=body.bonus_months_worked,
        working_days_in_year=body.bonus_working_days, rate_bps=body.bonus_rate_bps,
        minimum_wage_monthly_paise=body.minimum_wage_monthly_paise) for law in laws], recorded)
    if answer.undecided:
        answer.used.gaps.insert(0, "Bonus: " + bonus_domain.undecided_sentence(answer))
    return answer.used


def _settlement_payload(employee_id: str, emp: dict, s, grat, body) -> dict:
    """The response shape, shared so a preview and a recording describe the same
    thing in the same words."""
    return {
        "employee_id": employee_id,
        "employee_name": emp.get("name"),
        "leaving_date": body.leaving_date,
        "components": [
            {"label": c.label, "gross_paise": c.gross_paise,
             "exempt_paise": c.exempt_paise, "taxable_paise": c.taxable_paise,
             "statute": c.statute, "tax_head": c.tax_head,
             "exempt_section": c.exempt_section,
             # The stored key in the words of the Act of the day they left (POST-A-899).
             "exempt_words": settlement_domain.exempt_words(c.exempt_section, body.leaving_date)}
            for c in s.components
        ],
        "deductions": [
            {"label": d.label, "gross_paise": d.gross_paise, "statute": d.statute}
            for d in s.deductions
        ],
        "totals": {
            "gross_paise": s.gross_paise,
            "exempt_paise": s.exempt_paise,
            # What belongs in the salary head for the year. Recoveries do not
            # reduce it — taking notice pay back does not un-earn the salary.
            "taxable_paise": s.taxable_paise,
            "deductions_paise": s.deductions_paise,
            "net_payable_paise": s.net_payable_paise,
            "gross_17_1_paise": s.gross_by_head(settlement_domain.HEAD_17_1),
            "gross_17_3_paise": s.gross_by_head(settlement_domain.HEAD_17_3),
        },
        "exempt_by_section": s.exempt_by_section(),
        "gratuity_detail": {
            "eligible": grat.eligible,
            "completed_years": grat.completed_years,
            "years_counted": grat.service_years_counted,
            "payable_paise": grat.payable_paise,
            "exempt_paise": grat.exempt_paise,
            "wages_paise": grat.wages_paise,
            "basis": grat.basis,
            "payable_on_basic_and_da_paise": grat.payable_on_basic_and_da_paise,
        },
        "workings": s.workings,
        "gaps": s.gaps,
        "problems": s.problems,
    }


@router.get("/profits-in-lieu/kinds")
def profits_in_lieu_kinds(current_user: dict = Depends(rbac("payroll", "read"))):
    """The other payments a settlement may hold and what may be paid to somebody who has already left: what each is and where the Act says it.
    No table is read and no client is named; the list is the same for every firm."""
    return api_response(True, in_lieu.for_the_screen(ist_today()))


@router.post("/employees/{employee_id}/settlement")
def preview_settlement(
    employee_id: str,
    body: SettlementIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What a leaver is owed — computed, not written.

    A leaver's last payment is not a payslip with a different date on it. It is
    a composition of separate entitlements, each with its own statute, its own
    base and its own tax treatment, netted against what the employee owes back.
    Each component is computed by the module that owns its statute
    (domain/payroll/gratuity.py, leave_encashment.py, bonus.py) and composed by
    settlement.py; nothing here re-derives any of them.

    Read-only on purpose. Recording it is a separate call, because settling an
    employee ends their employment, releases money, posts to the general ledger
    and fixes their §17(1) for the year — none of which should happen as a side
    effect of a preview.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    _parse_leaving_date(body.leaving_date)

    db = _db()
    if not db:
        return api_response(True, {"employee_id": employee_id, "components": [],
                                   "deductions": [], "totals": {}, "gaps": [],
                                   "problems": []})

    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    emp, client_pf = _leaver_on_the_pay_in_force(db, current_user, emp, body)

    s, grat, leaving = _compose_settlement(emp, body, client_pf)
    s.gaps.extend(lwf_domain.of_a_leaver(emp, leaving=leaving, registrations=lwf_service.registrations(db, current_user["firm_id"], body.client_id)))
    payload = _settlement_payload(employee_id, emp, s, grat, body)
    payload["disclaimer"] = ("CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing "
                             "here is written, paid or filed.")
    return api_response(True, payload)


def _tax_on_a_last_payment(db, current_user: dict, client_id: str, emp: dict, *, taxable_paise: int, fy: Optional[str], on: date, what: str) -> tuple:
    """(the §192 tax to deduct, a sentence about another employer's salary or None) on a settlement or on a payment made after leaving.

    Salary of the year of RECEIPT (§15). Added to what the year has already paid, by payslip, by settlement and by an earlier later payment, with the tax
    already deducted credited against it: §192(3)'s adjustment, exactly as a monthly run makes it. Floored at zero: §192 deducts tax, it does not refund it.

    A failed read of what the year has paid stops the act. It would otherwise be worked on this payment alone and deduct too little, and there is no later
    month to put it right."""
    firm_id, employee_id = current_user["firm_id"], str(emp["id"])
    ytd = _tds_already_deducted_this_fy(db, firm_id, client_id, "9999-99", fy)
    if getattr(ytd, "unread", False):
        raise HTTPException(status_code=503, detail="What this person was paid earlier in the year could not be read, so the tax cannot be worked out. "
                                                    "Nothing was recorded. Try again.")
    tds_paid, _months, gross_paid = ytd.get(employee_id, (0, 0, 0))
    for row in ((db.table("payroll_settlements").select("taxable_paise, tds_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("employee_id", employee_id).eq("fy", fy or "").execute().data) or []):
        gross_paid += int(row.get("taxable_paise") or 0)
        tds_paid += int(row.get("tds_paise") or 0)
    declarations = _declarations_for_run(db, firm_id, client_id, fy)
    # What the employer put into their NPS account in the year is salary of the year too, with its own deduction (POST-B-155).
    nps, nps_salary = employer_nps_service.of_the_released_months(db, firm_id, client_id, on.isoformat()[:7], before=False).get(employee_id, (0, 0))

    def tax(extra_salary_paise: int, extra_tds_paise: int) -> int:
        annual_tax = decl_domain.withholding_tax_paise(
            decl=declarations.get(employee_id), month=on.month,
            projected_annual_salary_paise=gross_paid + nps + taxable_paise + extra_salary_paise,
            employer_nps_paise=nps, salary_for_80ccd2_paise=nps_salary,
            fy=fy,
            # The end of the employment, so nothing is coming that could still be
            # proved. Only what was verified counts.
            verified_only=True,
            date_of_birth=emp.get("date_of_birth"),
        )
        return max(0, annual_tax - max(0, tds_paid) - extra_tds_paise)

    alone = tax(0, 0)
    # Salary the employee furnished from another employer in the year is taken into the last deduction as it is into a month's
    # (POST-A-084; s.192(2), s.392(4) of the 2025 Act), by the same rule for the year where the 2025 Act's s.392(4)(b) is open.
    # Read strictly: this releases money, and one worked without a record that exists is not put right by a later month.
    other = other_employer_domain.reported_for(
        _other_employer_records(db, firm_id, client_id, fy or ""), on.isoformat()[:7]).get(employee_id)
    if other is None:
        return alone, None
    taken = other_employer_domain.month_tax(
        with_particulars_paise=tax(max(0, other.salary_paise), max(0, other.tds_paise)), stand_alone_paise=alone, fy=fy)
    return taken.tds_paise, (
        other_employer_domain.held_sentence(emp.get("name") or "This employee", what, taken.with_particulars_paise, taken.stand_alone_paise)
        if taken.held_at_stand_alone else
        f"The tax on this {what} takes into account {rupee_text(other.salary_paise)} of salary and "
        f"{rupee_text(other.tds_paise)} of tax reported from another employer ({other_employer_domain.form_for(fy)[0]}).")


def _store_and_post(db, current_user: dict, client_id: str, emp: dict, s, *, fy: Optional[str], leaving: date, tds: int, net_paid: int, paid_on: str,
                    loan_recovery_paise: int = 0, cost_reductions_paise: int = 0, later_payment_on: Optional[date] = None) -> tuple:
    """(the stored row's id, its ledger entry or None): a settlement, or a payment to somebody who had already left, kept with its lines and posted.

    The row is kept before the posting. Rolling it back because the ledger refused would lose the computation a Partner just approved, and an unposted one is
    visible because `journal_entry_id` is null."""
    firm_id = current_user["firm_id"]
    row = (db.table("payroll_settlements").insert({
        "firm_id": firm_id,
        "client_id": client_id,
        "employee_id": emp["id"],
        "fy": fy or "",
        "leaving_date": leaving.isoformat(),
        "later_payment_on": later_payment_on.isoformat() if later_payment_on else None,
        "gross_paise": s.gross_paise,
        "exempt_paise": s.exempt_paise,
        "taxable_paise": s.taxable_paise,
        "deductions_paise": s.deductions_paise,
        "tds_paise": tds,
        "net_paid_paise": net_paid,
        "created_by": current_user.get("id"),
    }).execute().data or [{}])[0]
    settlement_id = row.get("id")
    for kind, lines in (("earning", s.components), ("deduction", s.deductions)):
        for c in lines:
            db.table("payroll_settlement_components").insert({
                "firm_id": firm_id,
                "settlement_id": settlement_id,
                "kind": kind,
                "label": c.label,
                "gross_paise": c.gross_paise,
                "exempt_paise": c.exempt_paise,
                "tax_head": c.tax_head,
                "exempt_section": c.exempt_section,
                "statute": c.statute,
            }).execute()

    journal_id = None
    try:
        from services.phase2_journal_service import Phase2JournalService
        journal_id = Phase2JournalService().journal_for_settlement(
            settlement={
                "id": settlement_id,
                "leaving_date": leaving.isoformat(),
                "payment_date": paid_on,
                "gross_paise": s.gross_paise,
                "tds_paise": tds,
                "net_paid_paise": net_paid,
                "loan_recovery_paise": loan_recovery_paise,
                "cost_reductions_paise": cost_reductions_paise,
                "employee_name": emp.get("name") or "",
                "cost_centre_id": emp.get("cost_centre_id"),
                "what": "Paid after leaving" if later_payment_on else "Full and final settlement",
            },
            firm_id=firm_id, client_id=client_id, created_by=current_user.get("id"))
        if journal_id:
            db.table("payroll_settlements").update(
                {"journal_entry_id": journal_id}).eq("id", settlement_id).execute()
    except Exception:
        # Kept above, and said to the person below: the row is retryable against the ledger and shows as unposted until then.
        _logger.exception("could not post the settlement journal for %s", settlement_id)
    return settlement_id, journal_id


#: How somebody can have left. The screen offered all four while the server and the database took the first and third (POST-B-166).
LEFT_STATUSES = ("resigned", "retired", "terminated", "deceased")


class SettlementRecordIn(SettlementIn):
    """Recording adds the two facts a preview does not need."""
    # Marks the employee. The Act does not distinguish, but the employer's own
    # records do, and §9 of the Bonus Act turns on dismissal rather than exit.
    new_status: str = "resigned"
    # Set when the money actually left, so the ledger date is the payment date
    # rather than the day someone happened to press the button.
    payment_date: OptionalIsoDate = None


@router.post("/employees/{employee_id}/settlement/record", dependencies=_NEEDS_PAYROLL_READ)
@audited("employee", "record_settlement", wrote=lambda d: not (isinstance(d, dict) and d.get("recorded") is False))
def record_settlement(
    employee_id: str,
    body: SettlementRecordIn,
    current_user: dict = Depends(rbac("payroll", "finalize"))
):
    """Record a leaver's settlement: store it, withhold on it, post it, close them.

    Until this existed the settlement was computed and NOTHING CONSUMED IT — no
    ledger entry, no withholding, and no §17(1) for the year, so a CA read the
    figures off a screen and re-entered the taxable part by hand before Q4.

    What this does, in the order it matters:

      1. COMPOSES the settlement through the same path the preview uses. One
         computation, so the figures a CA approved are the figures recorded.

      2. WITHHOLDS under §192. The taxable part is salary of the year of
         RECEIPT (§15), so it is added to the year's projected income and the
         tax already deducted is credited against it — §192(3)'s adjustment,
         the same one every month's payroll makes. Floored at zero: §192
         authorises deducting tax, not refunding it.

      3. POSTS to the general ledger, through the one posting kernel.

      4. MARKS the employee resigned or terminated with their leaving date, so
         no later run pays them again.

    Refused where the settlement has PROBLEMS — an employee owing more than the
    settlement covers has nothing to pay and a debt to collect separately, and
    posting a negative payment would be a fiction. Gaps do not block: a missing
    minimum wage or an unknown prior exemption makes a figure uncertain, not
    wrong, and blocking on them would stop a CA settling anybody.

    Guarded at payroll:finalize — Partner — because this releases money and ends
    an employment, which is the same weight as finalising a run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)

    if body.new_status not in LEFT_STATUSES:
        raise HTTPException(
            status_code=422,
            detail="Say how they left: resigned, retired, terminated or deceased.")
    _parse_leaving_date(body.leaving_date)

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    if not db:
        return api_response(True, {"employee_id": employee_id, "recorded": False})

    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    emp, client_pf = _leaver_on_the_pay_in_force(db, current_user, emp, body)

    s, grat, leaving = _compose_settlement(emp, body, client_pf)
    s.gaps.extend(lwf_domain.of_a_leaver(emp, leaving=leaving, registrations=lwf_service.registrations(db, current_user["firm_id"], body.client_id)))

    if s.problems:
        raise HTTPException(status_code=409, detail={"message": "The settlement was not recorded.", "problems": s.problems})

    already = (db.table("payroll_settlements").select("id, later_payment_on")
               .eq("firm_id", current_user["firm_id"])
               .eq("employee_id", employee_id)
               .eq("leaving_date", leaving.isoformat()).execute().data) or []
    if any(not a.get("later_payment_on") for a in already):
        raise HTTPException(
            status_code=409,
            detail="This departure has already been settled. Settling it twice "
                   "would double the gratuity, the ledger entry and the salary "
                   "figure — each of which looks correct on its own.")

    fy = _fy_for_month(leaving.isoformat()[:7])

    tds, other_employer_note = _tax_on_a_last_payment(db, current_user, body.client_id, emp, taxable_paise=s.taxable_paise, fy=fy, on=leaving, what="settlement")
    net_paid = max(0, s.net_payable_paise - tds)

    settlement_id, journal_id = _store_and_post(
        db, current_user, body.client_id, emp, s, fy=fy, leaving=leaving, tds=tds, net_paid=net_paid, paid_on=str(body.payment_date or leaving.isoformat()),
        loan_recovery_paise=max(0, body.loans_outstanding_paise), cost_reductions_paise=max(0, body.notice_pay_recovered_paise) + max(0, body.other_recoveries_paise))

    # ── Close the employee ───────────────────────────────────────────────────
    db.table("payroll_employees").update({
        "status": body.new_status,
        "is_active": False,
    }).eq("id", employee_id).eq("firm_id", current_user["firm_id"]).execute()

    timeline_service.log(
        body.client_id, "work", "Settlement Recorded",
        f"{emp.get('name') or 'Employee'} settled on {day_text(leaving)} — "
        f"net {rupee_text(net_paid)}", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_settlement", entity_id=settlement_id,
        actor_id=current_user.get("auth_user_id"))

    payload = _settlement_payload(employee_id, emp, s, grat, body)
    payload.update({
        "settlement_id": settlement_id,
        "financial_year": fy,
        "tds_paise": tds,
        "net_paid_paise": net_paid,
        "journal_entry_id": journal_id,
        "posted": bool(journal_id),
        "employee_status": body.new_status,
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Recorded and "
                      "posted; nothing has been filed with any authority.",
    })
    if other_employer_note:
        payload["gaps"] = list(payload.get("gaps") or []) + [other_employer_note]
    if not journal_id:
        payload["problems"] = list(payload.get("problems") or []) + [
            "The settlement is recorded but its ledger entry did not post. It is "
            "retryable, and until it posts the salary cost is missing from the "
            "books — see the server log for why."
        ]
    return api_response(True, payload)


@router.get("/settlements/{settlement_id}")
def get_settlement(
    settlement_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """One RECORDED full-and-final settlement, as it was stored (POST-A-096).

    The ledger names a settlement's journal by `payroll_settlements.id`, and nothing could open that id: the leaver's drawer computes a NEW
    settlement and shows none that was recorded. This is the stored row with its components, the employee it settled and the member who
    recorded it, read under the firm AND the client the caller named, so a missing settlement and one of another client say the same words.

    The components are listed in the order they were recorded (`created_at`, then `id`), which is the order the computation produced them:
    earnings first, then the recoveries. Nothing here is recomputed: a settlement is stored precisely so the ledger, Annexure II and 24Q
    read one agreed figure."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        # Mock mode records no settlement (the record route answers `recorded: false`), so there is none to open.
        raise HTTPException(status_code=404, detail="Settlement not found")
    firm_id = current_user["firm_id"]
    rows = (db.table("payroll_settlements").select("*")
            .eq("id", settlement_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Settlement not found")
    s = rows[0]
    components = (db.table("payroll_settlement_components")
                  .select("kind, label, gross_paise, exempt_paise, tax_head, exempt_section, statute, created_at, id")
                  .eq("settlement_id", s["id"]).eq("firm_id", firm_id)
                  .order("created_at").order("id").execute().data) or []
    emp = (db.table("payroll_employees").select("id, name, employee_code, status")
           .eq("id", s["employee_id"]).eq("firm_id", firm_id).eq("client_id", client_id)
           .limit(1).execute().data) or []
    recorder = None
    if s.get("created_by"):
        users = (db.table("users").select("full_name, email").eq("id", s["created_by"])
                 .eq("firm_id", firm_id).limit(1).execute().data) or []
        if users:
            recorder = users[0].get("full_name") or users[0].get("email")
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's final settlement",
                                route="/api/payroll/settlements/{settlement_id}", client_id=client_id)
    return api_response(True, {
        "settlement_id": s["id"],
        "employee_id": s["employee_id"],
        # None when the employee row cannot be read under this client: the settlement is still shown, and the screen says whose it is not known.
        "employee": ({"id": emp[0]["id"], "name": emp[0].get("name"), "employee_code": emp[0].get("employee_code"),
                      "status": emp[0].get("status")} if emp else None),
        "financial_year": s.get("fy"),
        "leaving_date": s.get("leaving_date"),
        # The day of a payment made to somebody who had already left; null for the settlement itself.
        "later_payment_on": s.get("later_payment_on"),
        "gross_paise": s.get("gross_paise"),
        "exempt_paise": s.get("exempt_paise"),
        "taxable_paise": s.get("taxable_paise"),
        "deductions_paise": s.get("deductions_paise"),
        "tds_paise": s.get("tds_paise"),
        "net_paid_paise": s.get("net_paid_paise"),
        "journal_entry_id": s.get("journal_entry_id"),
        "posted": bool(s.get("journal_entry_id")),
        "recorded_at": s.get("created_at"),
        "recorded_by": recorder,
        "components": [{**{k: c.get(k) for k in ("kind", "label", "gross_paise", "exempt_paise", "tax_head", "exempt_section", "statute")},
                        "head_words": settlement_domain.head_words(c.get("tax_head"), settlement_domain.paid_on(s)),
                        "exempt_words": settlement_domain.exempt_words(c.get("exempt_section"), settlement_domain.paid_on(s))}
                       for c in components],
    })


# ─── A payment to somebody who has already left ─────────────────────────────

class AfterLeavingIn(BaseModel):
    """Money paid to a former employee after their settlement: section 17(3)(iii)(B), or salary they had earned (domain/payroll/in_lieu.AFTER)."""
    client_id: str
    paid_on: IsoDate
    payments: list[InLieuIn] = []
    # Asked only where no settlement of theirs is on record, because they left before the product kept this client's payroll.
    leaving_date: OptionalIsoDate = None


def _after_leaving(db, current_user: dict, emp: dict, body: AfterLeavingIn) -> tuple:
    """(the employee, the payment, the day they left, its day, its year, the tax, what is said about the tax): one computation for the preview and the record."""
    employee_id = str(emp["id"])
    if emp.get("status") not in LEFT_STATUSES:
        raise HTTPException(status_code=409, detail=f"{emp.get('name') or 'This employee'} is still on the payroll. Pay them through the month's run, or record their "
                                                    "full and final settlement first.")
    settled = (db.table("payroll_settlements").select("leaving_date, later_payment_on").eq("firm_id", current_user["firm_id"]).eq("client_id", body.client_id)
               .eq("employee_id", employee_id).order("leaving_date", desc=True).order("id").execute().data) or []
    day = next((str(r["leaving_date"])[:10] for r in settled if not r.get("later_payment_on")), None) or str(body.leaving_date or "")[:10]
    if not day:
        raise HTTPException(status_code=422, detail="No settlement of theirs is recorded here, so enter the day they left.")
    left, paid = date.fromisoformat(day), date.fromisoformat(str(body.paid_on)[:10])
    if paid <= left:
        raise HTTPException(status_code=422, detail=f"They left on {day_text(left)}. A payment made on or before that day belongs in their settlement.")
    if any(str(r.get("later_payment_on") or "")[:10] == paid.isoformat() for r in settled):
        raise HTTPException(status_code=409, detail=f"A payment to them on {day_text(paid)} is already recorded. Recording it again would double it in the ledger and in the "
                                                    "year's salary statement.")
    if not body.payments:
        raise HTTPException(status_code=422, detail="Enter what is being paid.")
    s = settlement_domain.Settlement()
    lines, workings, unknown = _in_lieu_lines(body.payments, in_lieu.AFTER, paid)
    s.components, s.workings, s.gaps = lines, workings, unknown
    fy = _fy_for_month(paid.isoformat()[:7])
    tds, note = _tax_on_a_last_payment(db, current_user, body.client_id, emp, taxable_paise=s.taxable_paise, fy=fy, on=paid, what="payment")
    if note:
        s.gaps.append(note)
    return emp, s, left, paid, fy, tds


def _after_leaving_payload(employee_id: str, emp: dict, s, left: date, paid: date, fy: Optional[str], tds: int) -> dict:
    return {
        "employee_id": employee_id, "employee_name": emp.get("name"), "leaving_date": left.isoformat(), "paid_on": paid.isoformat(), "financial_year": fy,
        "components": [{"label": c.label, "gross_paise": c.gross_paise, "exempt_paise": c.exempt_paise, "taxable_paise": c.taxable_paise, "statute": c.statute,
                        "tax_head": c.tax_head, "exempt_section": c.exempt_section,
                        "exempt_words": settlement_domain.exempt_words(c.exempt_section, paid)} for c in s.components],
        "gross_paise": s.gross_paise, "taxable_paise": s.taxable_paise, "tds_paise": tds, "net_paid_paise": max(0, s.gross_paise - tds),
        "workings": s.workings, "gaps": s.gaps, "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here has been filed with any authority.",
    }


@router.post("/employees/{employee_id}/after-leaving")
def preview_payment_after_leaving(
    employee_id: str,
    body: AfterLeavingIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What a payment to a former employee comes to after tax. Computed and shown; nothing is written.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"employee_id": employee_id, "components": [], "workings": [], "gaps": []})
    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    return api_response(True, _after_leaving_payload(employee_id, *_after_leaving(db, current_user, emp, body)))


@router.post("/employees/{employee_id}/after-leaving/record", dependencies=_NEEDS_PAYROLL_READ)
@audited("employee", "record_payment_after_leaving", wrote=lambda d: not (isinstance(d, dict) and d.get("recorded") is False))
def record_payment_after_leaving(
    employee_id: str,
    body: AfterLeavingIn,
    current_user: dict = Depends(rbac("payroll", "finalize"))
):
    """Keep a payment to a former employee, deduct its tax and post it. It goes on the quarter's TDS statement of the day it is paid and on the year's salary
    statement, as the settlement does. Finalize, as the settlement is: it releases money.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    if not db:
        return api_response(True, {"employee_id": employee_id, "recorded": False})
    emp = _employee_of_client(db, current_user, employee_id, body.client_id, "*")
    _emp, s, left, paid, fy, tds = _after_leaving(db, current_user, emp, body)
    payload = _after_leaving_payload(employee_id, emp, s, left, paid, fy, tds)
    settlement_id, journal_id = _store_and_post(db, current_user, body.client_id, emp, s, fy=fy, leaving=left, tds=tds, net_paid=payload["net_paid_paise"],
                                                paid_on=paid.isoformat(), later_payment_on=paid)
    timeline_service.log(
        body.client_id, "work", "Payment After Leaving Recorded",
        f"{emp.get('name') or 'Former employee'} paid on {day_text(paid)}: net {rupee_text(payload['net_paid_paise'])}", "info",
        firm_id=current_user.get("firm_id", ""), entity_type="payroll_settlement", entity_id=settlement_id, actor_id=current_user.get("auth_user_id"))
    payload.update({"settlement_id": settlement_id, "journal_entry_id": journal_id, "posted": bool(journal_id), "problems": [] if journal_id else [
        "The payment is recorded but its ledger entry did not post. Until it does the cost is missing from the books: see the server log for why."]})
    return api_response(True, payload)


# ─── Arrears and §89(1) relief ───────────────────────────────────────────────

class ArrearSliceIn(BaseModel):
    fy: FYLabel
    amount_paise: int
    # The employee's total income for that year AS ORIGINALLY ASSESSED. It comes
    # off their own return, not from payroll — the employer never held it.
    total_income_that_year_paise: Optional[int] = None
    # The regime the employee was taxed under in THAT year, where it is known. None: the receipt year's is used and a note says so.
    use_new_regime: Optional[bool] = None


class ArrearsReliefIn(BaseModel):
    client_id: str
    receipt_fy: str
    total_income_receipt_year_paise: int
    arrears: list[ArrearSliceIn] = []
    use_new_regime: bool = True
    # §192(2A) with Rule 21AA (Form No. 10E); rule 73 of the 2026 Rules (Form No. 39) from tax year 2026-27: the employer gives the
    # relief on the form's particulars.
    form_10e_acknowledgement: Optional[str] = None


@router.post("/employees/{employee_id}/arrears-relief")
def arrears_relief(
    employee_id: str,
    body: ArrearsReliefIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """§89(1) relief on salary arrears, per Rule 21A(2).

    Salary is taxed in the year of RECEIPT (§15), so a revision backdated three
    years lands three years' arrears in one year's income and pushes the
    employee through slabs they would never have reached. §89 compares the tax
    with what would have been paid had each instalment fallen in its own year,
    and relieves the excess.

    Two refusals rather than plausible numbers:

      * a year the statutory rate registry does not hold. rates_for() returns
        the latest verified year's figures for a year it lacks — the documented
        convention — and §89 is a comparison of years AT THEIR OWN RATES, so a
        substitute turns the whole computation into a fiction that looks
        reasonable.
      * no Form 10E (Form No. 39 from tax year 2026-27). An employer takes the
        relief into account on the particulars the employee furnishes in it
        (§192(2A) with Rule 21AA; s.392(4)(a) and rule 73 of the 2026 Rules,
        whose sub-rule (3) asks for them by the due date of the return). The
        amount is still computed and shown, so the CA can see what the form is
        worth.

    Computes and returns; writes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)

    result = arrears_domain.compute_relief(
        receipt_fy=body.receipt_fy,
        total_income_receipt_year_paise=body.total_income_receipt_year_paise,
        arrears=[arrears_domain.ArrearSlice(
            fy=a.fy, amount_paise=a.amount_paise,
            total_income_that_year_paise=a.total_income_that_year_paise,
            use_new_regime=a.use_new_regime)
            for a in body.arrears],
        use_new_regime=body.use_new_regime,
        form_10e_acknowledgement=body.form_10e_acknowledgement,
    )
    return api_response(True, {
        "employee_id": employee_id,
        "receipt_fy": body.receipt_fy,
        "relief_paise": result.relief_paise,
        "available": result.available,
        "blocked_reason": result.blocked_reason,
        "tax_with_arrears_paise": result.tax_on_receipt_year_with_arrears_paise,
        "tax_without_arrears_paise": result.tax_on_receipt_year_without_arrears_paise,
        "difference_a_paise": result.difference_a_paise,
        "difference_b_paise": result.difference_b_paise,
        "per_year": result.per_year,
        "gaps": result.gaps,
        "notes": result.notes,
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Form No. 10E (Form No. 39 "
                      "from tax year 2026-27) is the employee's to furnish; nothing "
                      "here files it.",
    })


class EarlierYearIn(BaseModel):
    fy: FYLabel
    # Off the employee's own return of that year; payroll never held it.
    total_income_paise: Optional[int] = Field(default=None, ge=0)
    use_new_regime: Optional[bool] = None


class InLieuReliefIn(BaseModel):
    """Relief on gratuity, compensation or a commuted pension, by averaging rates (domain/payroll/in_lieu_relief.py)."""
    client_id: str
    kind: str
    receipt_fy: FYLabel
    # Only what is in the total income: an exempt part is left out before this is asked.
    amount_in_income_paise: int
    total_income_receipt_year_paise: int
    use_new_regime: bool = True
    service_years: Optional[int] = Field(default=None, ge=0, le=80)
    unexpired_years: Optional[int] = Field(default=None, ge=0, le=80)
    voluntary_retirement_exemption_claimed: bool = False
    earlier: list[EarlierYearIn] = []
    form_10e_acknowledgement: Optional[str] = None


@router.post("/employees/{employee_id}/in-lieu-relief")
def in_lieu_relief_on_a_payment(
    employee_id: str,
    body: InLieuReliefIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """§89 relief on a payment that is not arrears: Rule 21A(3) to (5), rule 73(1) of the 2026 Rules. Computes and returns; writes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    if body.kind not in in_lieu_relief.KINDS:
        raise HTTPException(status_code=422, detail="Choose what the payment was: " + ", ".join(v.lower() for v in in_lieu_relief.KINDS.values()) + ".")
    r = in_lieu_relief.compute(
        kind=body.kind, amount_in_income_paise=body.amount_in_income_paise, receipt_fy=body.receipt_fy,
        total_income_receipt_year_paise=body.total_income_receipt_year_paise, use_new_regime=body.use_new_regime,
        earlier=[in_lieu_relief.EarlierYear(fy=e.fy, total_income_paise=e.total_income_paise, use_new_regime=e.use_new_regime) for e in body.earlier],
        service_years=body.service_years, unexpired_years=body.unexpired_years,
        voluntary_retirement_exemption_claimed=body.voluntary_retirement_exemption_claimed, form_acknowledgement=body.form_10e_acknowledgement)
    return api_response(True, {"employee_id": employee_id, "kind": body.kind, "receipt_fy": body.receipt_fy, **r.__dict__,
                               "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The form is the employee's to furnish; nothing here files it."})


# ─── §17(2) perquisites, valued under Rule 3 ─────────────────────────────────

class PerquisiteValuationIn(BaseModel):
    """Rule 3's inputs. Each block is optional — an employee with a car and no
    flat sends only the car."""
    client_id: str
    fy: FYLabel
    salary_for_rule_3_paise: int = 0

    # Rule 3(1) — accommodation
    accommodation: bool = False
    population_lakh: int = 0
    accommodation_months: int = 12
    employer_owns_accommodation: bool = True
    actual_lease_rent_paise: int = 0
    rent_recovered_from_employee_paise: int = 0

    # Rule 3(2) — motor car
    motor_car: bool = False
    car_months: int = 12
    engine_litres: float = 1.4
    employer_bears_running_costs: bool = True
    with_driver: bool = False
    car_wholly_official: bool = False
    car_wholly_personal: bool = False
    car_amount_recovered_paise: int = Field(default=0, ge=0)
    # A wholly private car only: what the employer spent running it in the year, the driver included, and what it cost (POST-B-169).
    car_running_expenditure_paise: Optional[int] = Field(default=None, ge=0)
    car_actual_cost_paise: Optional[int] = Field(default=None, ge=0)
    # Rule 15(3) puts an electric car with the smaller engines, from FY 2026-27.
    car_is_electric: bool = False

    # Rule 3(7)(i) — concessional loan
    loan: bool = False
    loan_maximum_outstanding_paise: int = 0
    # SBI's rate on the first day of the year for a loan for the same purpose. Absent, the loan is not valued and the answer
    # lists what SBI published for that day (domain/payroll/sbi_loan_rates).
    sbi_rate_bps: Optional[int] = None
    loan_interest_charged_paise: int = 0
    loan_months: int = 12
    loan_for_specified_disease: bool = False

    # Rule 3(7)(iii) and (iv)
    meals_provided: int = 0
    cost_per_meal_paise: int = 0
    gifts_total_paise: int = 0
    # The rule makes the whole of the year's gifts the value once they reach its limit. True charges only what is over it.
    gifts_only_the_excess: bool = False


@router.post("/employees/{employee_id}/perquisites/value")
def value_perquisites(
    employee_id: str,
    body: PerquisiteValuationIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Value an employee's perquisites under Rule 3 of the 1962 Rules, or Rule 15 of the 2026 Rules from FY 2026-27. Computes only.

    Separate from recording them, because the two are different decisions: what
    Rule 3 says a benefit is worth, and whether the firm accepts that valuation
    for the year. The second changes an employee's taxable salary and their Form
    16, so it is an explicit act rather than a side effect of a calculation.

    Anything Rule 3 needs and payroll cannot supply comes back as a gap rather
    than a number: the SBI rate for a concessional loan, and what a car used
    wholly privately cost to buy and to run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)

    result = perq_domain.PerquisiteResult()

    if body.accommodation:
        item, gaps = perq_domain.value_accommodation(
            fy=body.fy,
            salary_for_rule_3_paise=body.salary_for_rule_3_paise,
            population_lakh=body.population_lakh,
            months=body.accommodation_months,
            employer_owns=body.employer_owns_accommodation,
            actual_lease_rent_paise=body.actual_lease_rent_paise,
            rent_recovered_from_employee_paise=body.rent_recovered_from_employee_paise,
        )
        result.items.append(item)
        result.gaps.extend(gaps)

    if body.motor_car:
        item, gaps = perq_domain.value_motor_car(
            fy=body.fy, is_electric=body.car_is_electric,
            months=body.car_months, engine_litres=body.engine_litres,
            employer_bears_running_costs=body.employer_bears_running_costs,
            with_driver=body.with_driver,
            wholly_official=body.car_wholly_official,
            wholly_personal=body.car_wholly_personal,
            amount_recovered_paise=body.car_amount_recovered_paise,
            running_expenditure_paise=body.car_running_expenditure_paise,
            actual_cost_paise=body.car_actual_cost_paise,
        )
        if item is not None:
            result.items.append(item)
        result.gaps.extend(gaps)

    if body.loan:
        item, gaps = perq_domain.value_concessional_loan(
            fy=body.fy,
            maximum_monthly_outstanding_paise=body.loan_maximum_outstanding_paise,
            sbi_rate_bps_on_first_day=body.sbi_rate_bps,
            interest_actually_charged_paise=body.loan_interest_charged_paise,
            months=body.loan_months,
            for_specified_disease=body.loan_for_specified_disease,
        )
        if item is not None:
            result.items.append(item)
        result.gaps.extend(gaps)

    if body.meals_provided:
        result.items.append(perq_domain.value_meals(
            fy=body.fy,
            meals_provided=body.meals_provided,
            cost_per_meal_paise=body.cost_per_meal_paise))

    if body.gifts_total_paise:
        result.items.append(perq_domain.value_gifts(
            fy=body.fy, only_the_excess=body.gifts_only_the_excess,
            total_gifts_paise=body.gifts_total_paise))

    return api_response(True, {
        "employee_id": employee_id,
        "fy": body.fy,
        "items": [{"label": i.label, "value_paise": i.value_paise,
                   "rule": i.rule, "note": i.note} for i in result.items],
        "total_paise": result.total_paise,
        "gaps": result.gaps,
        # Where these reach and which statement the employee is given, by the year's Act (POST-A-629).
        "statement_note": perq_domain.statement_note(body.fy),
        "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing is "
                      "recorded until it is saved separately.",
    })


class PerquisiteRecordIn(BaseModel):
    client_id: str
    fy: FYLabel
    items: list[dict] = []


@router.put("/employees/{employee_id}/perquisites")
@audited("employee", "record_perquisites", wrote=lambda d: isinstance(d, dict) and bool(d.get("recorded")))
def record_perquisites(
    employee_id: str,
    body: PerquisiteRecordIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record the year's perquisite valuations for an employee.

    Replaces the year's set wholesale rather than merging, for the same reason
    a declaration's Chapter VI-A lines are replaced: this is a statement of the
    whole year's position, and merging would leave a withdrawn benefit — a car
    returned in June — valued for the full year.

    These figures reach the employee's Form 16 through 24Q Annexure II, so they
    are written at payroll:write, the same tier that edits pay.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    if not db:
        return api_response(True, {"employee_id": employee_id, "recorded": 0})
    _employee_of_client(db, current_user, employee_id, body.client_id)

    db.table("payroll_perquisites").delete() \
        .eq("firm_id", current_user["firm_id"]) \
        .eq("employee_id", employee_id).eq("fy", body.fy).execute()

    recorded = 0
    for item in body.items:
        value = int(item.get("value_paise") or 0)
        if value < 0:
            raise HTTPException(
                status_code=422,
                detail=f"{item.get('label')}: a perquisite cannot be negative.")
        # Written out literally so tests/test_backend_columns_exist_pg.py can
        # read the column names — see the declaration endpoints for why.
        db.table("payroll_perquisites").insert({
            "firm_id": current_user["firm_id"],
            "client_id": body.client_id,
            "employee_id": employee_id,
            "fy": body.fy,
            "label": str(item.get("label") or "Perquisite"),
            "rule": str(item.get("rule") or ""),
            "value_paise": value,
            "note": str(item.get("note") or ""),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).execute()
        recorded += 1

    timeline_service.log(
        body.client_id, "work", "Perquisites Valued",
        f"Perquisites recorded for {body.fy} ({recorded} line"
        f"{'' if recorded == 1 else 's'})", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_employee", entity_id=employee_id,
        actor_id=current_user.get("auth_user_id"))

    # WHAT HAPPENS NEXT, SAID OUT LOUD (PAY-07). Until these figures reached
    # §192 this endpoint answered with a bare count, which read as
    # reassurance: the CA saw "recorded", saw the value on Form 16 Part B in
    # May, and never learned that not one of the twelve monthly deductions had
    # included it. They do now — but only from the NEXT run computed, because a
    # slip already computed was computed without them, and a month already paid
    # cannot be re-withheld.
    total = sum(max(0, int(i.get("value_paise") or 0)) for i in body.items)
    return api_response(True, {
        "employee_id": employee_id, "fy": body.fy, "recorded": recorded,
        "total_value_paise": total,
        "statement_note": perq_domain.statement_note(body.fy),
        "what_it_means": (
            f"{rupee_whole_text(total)} of perquisites ({provision('perquisites', fy_label=body.fy)}) is now part of this "
            f"employee's estimated tax for {body.fy}. It takes effect on the "
            f"NEXT payroll run you compute — a month already finalised was "
            f"withheld without it, and {provision('salary_catch_up', fy_label=body.fy, short=True)} spreads the catch-up over the "
            f"months that are left."
            if total else
            "No perquisite value is recorded for this employee this year, so "
            "nothing is added to their estimated tax."),
    })


# ─── Salary revisions and employee loans ─────────────────────────────────────

class SalaryRevisionIn(BaseModel):
    """The whole component set as at an effective date, not a delta.

    Deltas compose, and composing them across a backdated revision inserted
    between two others gives a different answer depending on the order they
    were entered.
    """
    client_id: str
    effective_from: IsoDate                    # ISO date
    basic_paise: int = 0
    hra_percent: float = 0
    da_percent: float = 0
    lta_paise: int = 0
    medical_paise: int = 0
    special_allowance_paise: int = 0
    other_allowances_paise: int = 0
    reason: str = ""


@router.post("/employees/{employee_id}/salary-revisions")
@audited("payroll_salary_revision", "create", id_in=("revision_id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("revision_id")))
def add_salary_revision(
    employee_id: str,
    body: SalaryRevisionIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record a salary revision effective from a date.

    A month's payroll uses the latest revision effective on or before that
    month's first day, so one may be entered in advance without affecting the
    months before it — and a BACKDATED one, which is the ordinary case since
    increments are usually agreed months after they take effect, gives arrears
    something to be computed from.

    Recording a revision does not re-run anything. Months already finalised keep
    the figures they were paid on, because payroll_slips stores each component
    as paid; what a backdated revision creates is a DIFFERENCE, and settling it
    is a separate decision (see /arrears-relief for the §89 side).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    try:
        effective = date.fromisoformat(body.effective_from)
    except ValueError as _cause:
        raise HTTPException(status_code=422,
                            detail="effective_from must be ISO (YYYY-MM-DD)") from _cause
    if body.basic_paise < 0:
        raise HTTPException(status_code=422, detail="basic cannot be negative")

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    if not db:
        return api_response(True, {"employee_id": employee_id, "recorded": False})
    _employee_of_client(db, current_user, employee_id, body.client_id)

    row = (db.table("payroll_salary_revisions").insert({
        "firm_id": current_user["firm_id"],
        "client_id": body.client_id,
        "employee_id": employee_id,
        "effective_from": effective.isoformat(),
        "basic_paise": body.basic_paise,
        "hra_percent": body.hra_percent,
        "da_percent": body.da_percent,
        "lta_paise": body.lta_paise,
        "medical_paise": body.medical_paise,
        "special_allowance_paise": body.special_allowance_paise,
        "other_allowances_paise": body.other_allowances_paise,
        "reason": body.reason,
        "created_by": current_user.get("id"),
    }).execute().data or [{}])[0]

    timeline_service.log(
        body.client_id, "work", "Salary Revised",
        f"Revision effective {effective.isoformat()}"
        f"{': ' + body.reason if body.reason else ''}", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_employee", entity_id=employee_id,
        actor_id=current_user.get("auth_user_id"))

    return api_response(True, {"employee_id": employee_id,
                               "revision_id": row.get("id"),
                               "effective_from": effective.isoformat()})


@router.get("/employees/{employee_id}/salary-revisions")
def list_salary_revisions(
    employee_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """An employee's pay history, newest first."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"revisions": []})
    _employee_of_client(db, current_user, employee_id, client_id)
    rows = (db.table("payroll_salary_revisions").select("*")
            .eq("firm_id", current_user["firm_id"])
            .eq("employee_id", employee_id).execute().data) or []
    rows.sort(key=lambda r: str(r.get("effective_from") or ""), reverse=True)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's salary revisions",
                                route="/api/payroll/employees/{employee_id}/salary-revisions", client_id=client_id)
    return api_response(True, {"revisions": rows})


class EmployeeLoanIn(BaseModel):
    client_id: str
    principal_paise: int
    monthly_instalment_paise: int
    # Rule 3(7)(i): below the SBI rate for the same kind of loan, the shortfall
    # is a perquisite. Zero means interest-free.
    interest_rate_bps: int = 0
    purpose: str = ""
    started_on: OptionalIsoDate = None


@router.post("/employees/{employee_id}/loans")
@audited("payroll_loan", "create", id_in=("loan_id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("loan_id")))
def add_employee_loan(
    employee_id: str,
    body: EmployeeLoanIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record a loan or advance to be recovered through the payslip.

    Recovery happens AFTER the statutory deductions and only out of what is
    left: PF, ESI, professional tax and TDS are owed to somebody else and come
    first, and a recovery that pushed net pay below zero would be an overdrawn
    payslip rather than a debt collected.

    An interest-free or concessional loan is also a PERQUISITE (Rule 3(7)(i) of the 1962 Rules, Rule 15(5) Table IV of the 2026
    Rules), valued at the SBI rate less what was charged. Recording the
    recovery does not value it — that is /perquisites/value — and the response
    says so when the rate is nil, because an employer who lends interest-free
    and records only the recovery has an unvalued perquisite in the employee's
    Form 16.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    if body.principal_paise <= 0:
        raise HTTPException(status_code=422, detail="principal must be positive")
    if body.monthly_instalment_paise <= 0:
        raise HTTPException(status_code=422, detail="instalment must be positive")

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    notices = []
    if body.interest_rate_bps == 0:
        # The Rules of the year it is valued in: this one, or the year it starts in where that is later.
        notices.append(perq_domain.loan_notice(ist_fy_label(max(str(body.started_on or ""), ist_today().isoformat()))))
    if not db:
        return api_response(True, {"employee_id": employee_id, "notices": notices})
    _employee_of_client(db, current_user, employee_id, body.client_id)

    row = (db.table("payroll_loans").insert({
        "firm_id": current_user["firm_id"],
        "client_id": body.client_id,
        "employee_id": employee_id,
        "principal_paise": body.principal_paise,
        "outstanding_paise": body.principal_paise,
        "monthly_instalment_paise": body.monthly_instalment_paise,
        "interest_rate_bps": body.interest_rate_bps,
        "purpose": body.purpose,
        "started_on": body.started_on,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).execute().data or [{}])[0]

    return api_response(True, {"employee_id": employee_id,
                               "loan_id": row.get("id"),
                               "outstanding_paise": body.principal_paise,
                               "notices": notices})


@router.get("/employees/{employee_id}/loans")
def list_employee_loans(
    employee_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"loans": []})
    _employee_of_client(db, current_user, employee_id, client_id)
    rows = (db.table("payroll_loans").select("*")
            .eq("firm_id", current_user["firm_id"])
            .eq("employee_id", employee_id).execute().data) or []
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's loans",
                                route="/api/payroll/employees/{employee_id}/loans", client_id=client_id)
    return api_response(True, {"loans": rows})


# ── The annual statutory bonus register (Payment of Bonus Act 1965, PAY-23) ───
#
# `domain/payroll/bonus.py` has implemented this Act since the payroll module
# was built and its only caller was a LEAVER'S settlement, so a client's
# continuing employees were never computed for. §10 makes the minimum payable
# "whether or not the employer has any allocable surplus", §19 makes it due
# within eight months of the year's close and §28 makes non-payment an offence
# — a debt the balance sheet owes, that nothing in the product produced.
#
# `domain/payroll/bonus_register.py` is the rule and
# `services/bonus_register_service.py` fetches its inputs. Nothing is decided
# here and nothing is posted: the provision is a journal the CA raises.


class BonusDeclarationIn(BaseModel):
    """The employer's own §10/§11 determination for one accounting year.

    `rate_bps` is where the ALLOCABLE SURPLUS under §§4-7 and the Second
    Schedule places them between §10's 8.33% and §11's 20% — their computation
    from their own accounts, which payroll cannot derive. It defaults to the
    minimum, which is what is owed whatever the surplus turns out to be.

    `minimum_wage_monthly_paise` is §12's comparator and is OPTIONAL: absent,
    the engine computes on ₹7,000 and says it did, which is the refusal
    `domain/payroll/bonus.py` has carried since it was written.
    """
    client_id: str
    accounting_year: FYLabel
    # OPTIONAL, so §10's 8.33% lives in ONE place. A default here would be a
    # second copy of a statutory figure, and the screen would then need a
    # third to pre-fill its own box.
    rate_bps: Optional[int] = None
    allocable_surplus_paise: Optional[int] = None
    minimum_wage_monthly_paise: Optional[int] = None
    scheduled_employment: Optional[str] = None
    notes: Optional[str] = None
    # Which law the employer follows for 2025-26, the year the Code commenced inside (POST-A-666); refused for any other year.
    governing_law: Optional[Literal["payment_of_bonus_act_1965", "code_on_wages_2019"]] = None

    @model_validator(mode="after")
    def only_the_year_with_two_laws(self):
        if self.governing_law and len(bonus_domain.governing_laws(self.accounting_year)) == 1:
            raise ValueError(f"Only the bonus of {bonus_domain.STRADDLING_YEAR} can be under either law, so there is nothing to record for "
                             f"{self.accounting_year}.")
        return self


class BonusDisqualificationIn(BaseModel):
    """§9 — forfeiture of the WHOLE bonus.

    `ground` is validated against `domain/payroll/bonus_register`'s own list,
    which is the two laws': a free-text reason would let "poor performance"
    forfeit a statutory debt, and §9 reaches DISMISSAL for fraud, riotous or
    violent behaviour on the premises, or theft, misappropriation or sabotage
    of the establishment's property — and nothing else.
    """
    client_id: str
    employee_id: str
    accounting_year: FYLabel
    ground: str
    dismissed_on: IsoDate
    notes: Optional[str] = None

    @field_validator("ground")
    @classmethod
    def a_ground_the_act_names(cls, v: str) -> str:
        from domain.payroll import bonus_register as br
        key = (v or "").strip().lower()
        if key not in br.SECTION_9_GROUNDS:
            raise ValueError(
                "Section 29 of the Code on Wages (section 9 of the Payment of "
                "Bonus Act 1965 before 21-11-2025) forfeits a bonus on DISMISSAL "
                "for fraud, riotous or violent behaviour on the premises, or "
                "theft, misappropriation or sabotage of the establishment's "
                "property; the Code adds conviction for sexual harassment. One of: "
                + ", ".join(sorted(br.SECTION_9_GROUNDS)))
        return key

    @model_validator(mode="after")
    def a_ground_the_year_has(self):
        from domain.payroll import bonus_register as br
        problem = br.ground_problem(self.ground, self.accounting_year, str(self.dismissed_on))
        if problem:
            raise ValueError(problem)
        return self


@router.get("/bonus-register")
def bonus_register_for_year(
    client_id: str = Query(...),
    *,
    accounting_year: Annotated[FYLabel, Query(description='e.g. "2025-26"')],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Who is owed statutory bonus for this accounting year, and why.

    Every employee on the master appears, INCLUDING those the Act does not
    reach — a register that silently drops them cannot be checked against the
    payroll. Each carries its own reason (§2(13)'s ceiling, §8's thirty days,
    §9's forfeiture) or its own gap.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, None)
    from services import bonus_register_service as svc
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the bonus register",
                                route="/api/payroll/bonus-register", client_id=client_id)
    return api_response(True, svc.read_register(
        db, firm_id=current_user.get("firm_id") or "",
        client_id=client_id, accounting_year=accounting_year))


@router.put("/bonus-declaration")
def put_bonus_declaration(
    data: BonusDeclarationIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record the employer's §10/§11 rate and §12 minimum wage for the year."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, None)
    from services import bonus_register_service as svc
    row = svc.save_declaration(
        db, firm_id=current_user.get("firm_id") or "", client_id=data.client_id,
        accounting_year=data.accounting_year, rate_bps=data.rate_bps,
        allocable_surplus_paise=data.allocable_surplus_paise,
        minimum_wage_monthly_paise=data.minimum_wage_monthly_paise,
        scheduled_employment=data.scheduled_employment, notes=data.notes,
        actor_id=current_user.get("id"), governing_law=data.governing_law,
    )
    from services.audit_service import log_event
    log_event(
        current_user.get("firm_id") or "", "bonus_declaration",
        str(row.get("id") or data.client_id), "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"accounting_year": data.accounting_year,
                  "rate_bps": data.rate_bps,
                  "governing_law": data.governing_law,
                  "minimum_wage_monthly_paise": data.minimum_wage_monthly_paise},
    )
    return api_response(True, row)


@router.put("/bonus-disqualification")
def put_bonus_disqualification(
    data: BonusDisqualificationIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record a §9 forfeiture for one employee for one accounting year.

    AUDITED, because it takes a statutory debt away from a person. Replacing
    an existing record for the same employee and year is an update rather than
    a second row — the UNIQUE key says so — so a correction is possible and a
    duplicate is not.
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, None)
    firm_id = current_user.get("firm_id") or ""
    _employee_of_client(db, current_user, data.employee_id, data.client_id)
    existing = (
        db.table("bonus_disqualifications").select("id")
        .eq("firm_id", firm_id).eq("employee_id", data.employee_id)
        .eq("accounting_year", data.accounting_year).limit(1).execute().data
    ) or []
    payload = {"ground": data.ground, "dismissed_on": data.dismissed_on,
               "notes": data.notes}
    if existing:
        # The tenant filter on the UPDATE as well as the id: the service-role
        # key bypasses RLS, so the app-layer filter is the isolation control.
        # Columns written out rather than passed as `payload`, so the column
        # ratchet can read which ones this touches.
        (db.table("bonus_disqualifications").update({
            "ground": data.ground,
            "dismissed_on": data.dismissed_on,
            "notes": data.notes,
         }).eq("firm_id", firm_id).eq("id", existing[0]["id"]).execute())
        row = {**existing[0], **payload}
    else:
        # Written out rather than spread, so the NOT NULL ratchet
        # (tests/test_backend_inserts_supply_every_required_column_pg.py) can
        # read what this insert actually supplies.
        inserted = db.table("bonus_disqualifications").insert({
            "firm_id": firm_id, "client_id": data.client_id,
            "employee_id": data.employee_id,
            "accounting_year": data.accounting_year,
            "created_by": current_user.get("id"),
            "ground": data.ground,
            "dismissed_on": data.dismissed_on,
            "notes": data.notes,
        }).execute()
        row = (inserted.data or [{}])[0]
    from services.audit_service import log_event
    log_event(
        firm_id, "bonus_disqualification", data.employee_id, "update",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data={"accounting_year": data.accounting_year,
                  "ground": data.ground, "dismissed_on": data.dismissed_on},
    )
    return api_response(True, row)


@router.delete("/bonus-disqualification")
def delete_bonus_disqualification(
    client_id: str = Query(...),
    employee_id: str = Query(...),
    *,
    accounting_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Undo a §9 forfeiture. It takes a statutory debt away from a person, so
    recording one in error must be correctable."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, None)
    firm_id = current_user.get("firm_id") or ""
    _employee_of_client(db, current_user, employee_id, client_id)
    db.table("bonus_disqualifications").delete().eq("firm_id", firm_id).eq(
        "employee_id", employee_id).eq("accounting_year", accounting_year).execute()
    from services.audit_service import log_event
    log_event(
        firm_id, "bonus_disqualification", employee_id, "delete",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        old_data={"accounting_year": accounting_year},
    )
    return api_response(True, {"removed": True})
