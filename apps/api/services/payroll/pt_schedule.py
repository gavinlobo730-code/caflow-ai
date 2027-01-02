"""Professional tax: what a month or a year owes under the employee's State, and the rates a firm records for a State the product holds none for."""

from fastapi import HTTPException
from typing import Callable, Optional
from datetime import date
import logging
from models.payroll import PTSlabSetIn
from core.ist_clock import ist_today
from domain.payroll import age as age_domain
from domain.payroll import firm_rates
from domain.payroll import greater_chennai
from domain.payroll import half_yearly_professional_tax as half_pt
from domain.payroll import salary_for_professional_tax as counted
from domain.payroll import yearly_professional_tax as yearly_pt
from domain.payroll import professional_tax as pt_domain
from domain.payroll import work_state
from dataclasses import dataclass
from core import db_provider
from core.query_day import query_day
from services.payroll import payroll_scope

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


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
    for m in payroll_scope._FY_MONTH_ORDER[12 - n:]:
        gross = run_month_gross_paise if m == run_month else monthly_gross_paise
        total += _compute_pt(gross, state, month=m, gender=gender,
                             firm_slabs=firm_slabs, on=payroll_scope._month_end_in_the_fy_of(on, m))
    return total


@dataclass(frozen=True)
class _YearlyPt:
    """What decides a professional tax charged by the year (`domain/payroll/yearly_professional_tax`), for one employee in the month being paid."""
    facts: yearly_pt.YearFacts
    before: yearly_pt.PaidSoFar
    months_left: int
    #: What the State's Act leaves out of this month's one-time pay.
    once_left_out_paise: int = 0


def _yearly_pt_of(emp: dict, *, before: Optional[yearly_pt.PaidSoFar], salary_of_the_year_paise: int, months_left: int, pay: dict, fy: Optional[str],
                  taxable: Callable[[], tuple[int, int]]) -> Optional[_YearlyPt]:
    """None for an employee whose State does not charge by the year. `salary_of_the_year_paise` is section 192's estimate, from which what the State's Act does
    not count is left out here, of the months paid, of this one (`pay`, its parts by a payslip's own column names) and of the months to come; `taxable` is asked
    for Punjab alone, which goes by the year's taxable income."""
    if not emp.get("pt_applicable") or greater_chennai.is_inside(emp) or not yearly_pt.is_yearly(emp.get("pt_state")):
        return None
    before = before or yearly_pt.PaidSoFar()
    schedule = yearly_pt.schedule_on(emp.get("pt_state"), None)
    income, free = taxable() if schedule is not None and schedule.by == yearly_pt.BY_TAXABLE_INCOME else (None, None)
    once = counted.one_time_paise(emp.get("pt_state"), pay.get("one_time_lines"))
    return _YearlyPt(yearly_pt.YearFacts(
        salary_paise=max(0, salary_of_the_year_paise - before.not_salary_paise - once - counted.regular_paise(emp.get("pt_state"), pay) * months_left),
        taxable_income_paise=income, not_chargeable_paise=free, senior=age_domain.senior_status(emp.get("date_of_birth"), fy)[0]), before, months_left, once)


@dataclass(frozen=True)
class _HalfYearlyPt:
    """What decides a professional tax charged by the half-year (`domain/payroll/half_yearly_professional_tax`), for one employee in the month being paid."""
    joined: Optional[date]
    this_month_paise: int
    each_month_paise: int
    before: half_pt.ThisHalf
    paid_this_year_paise: int


def _half_yearly_pt_of(emp: dict, *, before: Optional[yearly_pt.PaidSoFar], pay: dict, recurring_paise: int, gross_paise: int) -> Optional[_HalfYearlyPt]:
    """None for an employee whose State does not charge by the half-year."""
    state = emp.get("pt_state")
    if not emp.get("pt_applicable") or not half_pt.is_half_yearly(state):
        return None
    left_out = counted.regular_paise(state, pay)
    return _HalfYearlyPt(half_pt.joined_on(emp), max(0, gross_paise - left_out - counted.one_time_paise(state, pay.get("one_time_lines"))), max(0, recurring_paise - left_out),
                         before.half if before is not None else half_pt.ThisHalf(), before.paid_paise if before is not None else 0)


def _pt_of_the_month(emp: dict, gross_paise: int, *, month: Optional[int], firm_slabs: Optional[list[dict]], on: Optional[date],
                     chennai: Optional["greater_chennai.Position"], bonus_paise: int = 0, by_the_year: Optional[_YearlyPt] = None,
                     by_the_half: Optional[_HalfYearlyPt] = None) -> int:
    """One employee's professional tax for the month: Greater Chennai's half-yearly tax for somebody who works inside its limits, a State's that charges by the
    year (`by_the_year`) or by the half-year (`by_the_half`), else the state's own table (`_compute_pt`). Nil for an employee it does not apply to."""
    if not emp.get("pt_applicable"):
        return 0
    if greater_chennai.is_inside(emp):
        return chennai.deducted_in(on, gross_paise) if chennai is not None and on is not None else 0
    if by_the_year is not None:
        return 0 if on is None else yearly_pt.deducted_in(
            emp["pt_state"], on=on, month_salary_paise=gross_paise - by_the_year.once_left_out_paise, facts=by_the_year.facts, before=by_the_year.before)
    if by_the_half is not None:
        return 0 if on is None else half_pt.deducted_in(
            emp["pt_state"], on=on, joined=by_the_half.joined, this_month_paise=by_the_half.this_month_paise, each_month_paise=by_the_half.each_month_paise,
            before=by_the_half.before)
    if str(emp.get("pt_state") or "").strip().upper() in pt_domain.BONUS_IS_NOT_SALARY:
        gross_paise -= bonus_paise
    return _compute_pt(gross_paise, emp.get("pt_state"), month=month, gender=emp.get("gender"), firm_slabs=firm_slabs, on=on)


def _pt_of_the_year(emp: dict, monthly_gross_paise: int, run_month_gross_paise: int, *, month: Optional[int], firm_slabs: Optional[list[dict]],
                    on: Optional[date], chennai: Optional["greater_chennai.Position"], months_employed: int, bonus_paise: int = 0,
                    this_month_paise: int = 0, by_the_year: Optional[_YearlyPt] = None, by_the_half: Optional[_HalfYearlyPt] = None) -> int:
    """The year's professional tax on this employer's pay, for the section 16(iii) deduction (`_annual_pt_paise`; Greater Chennai's two halves; what a State
    that charges by the year or the half-year has taken, takes this month and has still to take)."""
    if not emp.get("pt_applicable"):
        return 0
    if greater_chennai.is_inside(emp):
        return chennai.of_the_year(on, months_employed) if chennai is not None and on is not None else 0
    if by_the_year is not None:
        return 0 if on is None else yearly_pt.of_the_year(
            emp["pt_state"], on=on, this_month_paise=this_month_paise, month_salary_paise=monthly_gross_paise, facts=by_the_year.facts, before=by_the_year.before,
            months_left=by_the_year.months_left)
    if by_the_half is not None:
        return 0 if on is None else by_the_half.paid_this_year_paise + this_month_paise + half_pt.still_to_take(
            emp["pt_state"], on=on, joined=by_the_half.joined, each_month_paise=by_the_half.each_month_paise)
    if str(emp.get("pt_state") or "").strip().upper() in pt_domain.BONUS_IS_NOT_SALARY:
        run_month_gross_paise -= bonus_paise
    return _annual_pt_paise(
        monthly_gross_paise=monthly_gross_paise, run_month_gross_paise=run_month_gross_paise, state=emp.get("pt_state"), gender=emp.get("gender"),
        firm_slabs=firm_slabs, on=on, run_month=month, months_employed_in_fy=months_employed)


def _states_pt_is_deducted_in(emps: list[dict], covered: set[str]) -> set[str]:
    """The states this run can deduct professional tax in for these employees: the built-in ones and those the firm recorded slabs for. In any other
    nothing is deducted, so nothing is said there about the certificate a deposit needs. Greater Chennai's tax is paid under the Corporation's own account
    number and not a State's certificate, which the hand-off asks for."""
    return {code for e in emps if e.get("pt_applicable") and not greater_chennai.is_inside(e)
            and (code := (e.get("pt_state") or "").strip().upper()) in (_PT_MODELLED_STATES | covered)}


def _built_in_pt_gaps(slips: list[dict], emps: dict[str, dict], on: date) -> list[str]:
    """What the run cannot establish about professional tax in a state whose rates are built in: once for each state, that this month is
    before the rates held or was worked from an old copy of them; and for each employee, that the perquisites on their slip could move them
    up a band, where the State counts them, or that the State's own print of their band cannot be meant."""
    taxed = [(s, e, (e.get("pt_state") or "").strip().upper()) for s in slips
             if (e := emps.get(str(s.get("employee_id")))) and e.get("pt_applicable")]
    gaps = [note for state in sorted({st for _, _, st in taxed} & _PT_MODELLED_STATES) if (note := pt_domain.held_rates_gap(state, on))]
    for slip, emp, state in taxed:
        cash = int(slip.get("gross_paise") or 0)
        for note in (pt_domain.perquisite_gap(state, cash_paise=cash, on=on, perquisites_of_the_year_paise=int(slip.get("perquisites_in_tds_estimate_paise") or 0)),
                     pt_domain.misprinted_band_gap(state, cash, on) if cash > 0 else ""):
            if note:
                gaps.append(f"{emp.get('name') or emp.get('id') or 'employee'}: {note}")
    return gaps


# ── The firm's own reading of the state PT slabs ─────────────────────────────
# Migration 327. domain/payroll/professional_tax.py works out the states whose
# own text was read (MODELLED_STATES) and reports the rest as gaps. That refusal is
# right (a nil nobody can see is the fault; who is liable for it is each state's
# own Act, not read here) and it is also not a product: the only remedy on offer was
# that somebody edits Python.
#
# So the CA records what they READ, once per firm, with the notification it came
# from. See domain/payroll/firm_rates.py for the rules on using one.

#: Selected everywhere firm slabs are read, so the columns are checked against
#: the real schema by tests/test_backend_columns_exist_pg.py.
def _read_firm_pt_slabs(db, firm_id: str) -> list[dict]:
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


def get_statutory_values(*, current_user: dict):
    """What this firm has recorded, and which states still need it.

    Returns the levying/modelled/recorded sets alongside the rows so the Settings
    screen can say "eighteen states levy this, you have recorded three" without
    holding its own copy of who levies what.
    """
    slabs = _read_firm_pt_slabs(_db(), current_user["firm_id"])
    covered = _states_the_firm_covers(slabs, ist_today())
    return {
        "pt_slabs": slabs,
        "pt_levying_states": pt_domain.levying_states(ist_today()),
        "states": work_state.STATES,
        "pt_modelled_states": sorted(_PT_MODELLED_STATES),
        "pt_recorded_states": sorted(covered),
        "pt_conflicts": firm_rates.slabs_recorded_against_a_modelled_state(
            slabs, _PT_MODELLED_STATES) + firm_rates.slabs_of_a_tax_that_ended(slabs, ist_today()),
    }


def work_states(*, current_user: dict) -> list[dict]:
    """Every State an employee may work in, each with what payroll works out there for this firm and what it does not (`domain/payroll/work_state`)."""
    from services import lwf_service
    db, firm_id, today = _db(), current_user["firm_id"], ist_today()
    return work_state.for_the_form(recorded=_states_the_firm_covers(_read_firm_pt_slabs(db, firm_id), today), acts=lwf_service.acts(db, firm_id), on=today)


def put_pt_slabs(*, body: PTSlabSetIn, current_user: dict):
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
    rows = [{"state": body.state, "effective_from": body.effective_from,
             "notification_reference": body.notification_reference.strip(),
             "notification_date": body.notification_date,
             "note": (body.note or "").strip() or None, **band}
            for band in bands]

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

    return {"state": body.state,
                               "effective_from": body.effective_from,
                               "bands": len(rows)}


def delete_pt_slabs(*, state: str, effective_from: str, current_user: dict):
    """Remove one recorded version.

    The state goes back to being a reported gap if nothing earlier remains,
    which is the correct outcome: an employer deducting on slabs nobody stands
    behind is exactly what the gap says.
    """
    state = (state or "").strip().upper()
    db = _db()
    firm_id = current_user["firm_id"]
    effective_from = query_day(effective_from, "effective_from", required=True)
    (db.table("firm_pt_slabs").delete()
     .eq("firm_id", firm_id).eq("state", state)
     .eq("effective_from", effective_from).execute())
    return {"state": state, "effective_from": effective_from,
                               "deleted": True}
