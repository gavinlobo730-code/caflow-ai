"""Reading a client's year for the statutory bonus register (PAY-23).

This module FETCHES; `domain/payroll/bonus_register.py` and
`domain/payroll/bonus.py` DECIDE. Nothing here applies a section.

WHAT IT HAS TO GO AND GET, AND WHY EACH SOURCE

  THE YEAR'S WAGES come off the RELEASED payslips, month by month (POST-A-666).
  It was the employee master's basic and dearness allowance as they stand
  today, times the months worked: a rise in March re-priced the whole year and
  a month with unpaid leave counted in full. `month_wages` reads each slip
  under each law: the 1965 Act's basic plus dearness allowance, and the Code's
  s. 2(y) wage, which is the PF wage the slip already stores for a month from
  21-11-2025. `gross_paise` is neither.

  MONTHS WORKED are months with a RELEASED payroll run — `finalized` or `paid`.
  A DRAFT run has paid nobody (PAY-04's reasoning: reading one credits an
  employee with something that never happened), and here it would put a month
  of salary into a statutory debt on the strength of a run the CA has not
  approved.

  WORKING DAYS come from `attendance.days_present` over the accounting year's
  twelve months. §8 counts days actually WORKED, so `days_present` is the
  column and `working_days` (the establishment's days in the month) is not.
  Where no attendance row exists for the year the answer is None — the domain
  module decides what an unknown count means, and it deliberately does not read
  it as nil.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from core.db_paging import fetch_all
from core.ist_clock import fy_bounds
from domain.payroll import bonus, bonus_register, pay_heads, wage_base
from domain.payroll.run_status import PAYROLL_RELEASED
from core.db_provider import privileged_for

#: `payroll_runs.status` values that mean somebody was actually paid. The same pair as `domain/payroll/run_status.PAYROLL_RELEASED`, which migration 323
#: made RLS agree with.
RELEASED_RUN_STATUSES = PAYROLL_RELEASED


def _fy_months(accounting_year: str) -> list:
    """The twelve (year, month) pairs of the accounting year.

    `fy_bounds` answers ISO STRINGS, not dates — taken as they come rather than
    parsed, because the two things wanted from them here are a (year, month)
    pair and a `YYYY-MM` prefix, and both are already in the string.
    """
    start, end = (str(x)[:7] for x in fy_bounds(accounting_year))
    out = []
    y, m = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    while (y, m) <= (ey, em):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def month_wages(slip: dict, month: str) -> tuple[dict, list[str]]:
    """One released payslip as a `MonthWage` under each law, and what the slip cannot settle.

    THE 1965 ACT: basic plus dearness allowance, with the one-off pay the slip counted as PF wages (arrears of the two, before the Code).
    THE CODE: the s. 2(y) wage. A slip for a month the Code governs stores it. For an earlier month of 2025-26 the same arithmetic is run on the
    slip's own components, without that month's one-off exclusions, which the slip does not itemise."""
    n = {k: int(slip.get(k) or 0) for k in (
        "basic_paise", "da_paise", "hra_paise", "lta_paise", "medical_paise", "special_allowance_paise", "other_allowances_paise",
        "pf_wages_paise", "one_time_pf_wages_paise", "one_time_earnings_paise", "own_earnings_paise", "working_days", "lop_days")}
    working = n["working_days"] or 26
    paid = max(0, working - n["lop_days"])
    one_off = n["one_time_pf_wages_paise"]
    basic_da = n["basic_paise"] + n["da_paise"]
    own_wages = sum(int(x["amount_paise"]) for x in pay_heads.lines_of(slip, pay_heads.EARNING) if x.get("pf_wages"))
    recurring = wage_base.code_wages(
        wage_components_paise=basic_da + n["medical_paise"] + n["special_allowance_paise"] + n["other_allowances_paise"] + own_wages,
        excluded_components_paise=n["hra_paise"] + n["lta_paise"] + n["own_earnings_paise"] - own_wages).wages_paise
    stored = bool(slip.get("pf_wages_rule_applied")) and n["pf_wages_paise"] > 0
    code_earned = (n["pf_wages_paise"] if stored else recurring) + one_off
    out = {
        bonus.ACT_1965: bonus.MonthWage(month, basic_da + one_off, basic_da, paid, working),
        bonus.CODE_2019: bonus.MonthWage(month, code_earned, recurring, paid, working),
    }
    problems = []
    if stored and one_off:
        problems.append(bonus.ACT_1965)
    if not stored and n["one_time_earnings_paise"] != one_off:
        problems.append(bonus.CODE_2019)
    return out, problems


#: What is said of an employee whose slips carry one-off pay the reader cannot place under a law, keyed by that law.
ONE_OFF_NOT_PLACED = {
    bonus.ACT_1965: ("One-off pay counted as PF wages in {months} is included. Under the Payment of Bonus Act 1965, the law before 21-11-2025, only "
                     "arrears of basic pay and dearness allowance are salary: check what it was."),
    bonus.CODE_2019: ("One-off pay in {months} was left out of wages, and its share of the one-half test in the Code on Wages, section 2(y), is not "
                      "worked out for a month before 21-11-2025."),
}


def read_register(db, *, firm_id: str, client_id: str,
                  accounting_year: str) -> dict:
    """The register for one client's accounting year, plus its declaration."""
    declaration = _declaration(db, firm_id=firm_id, client_id=client_id,
                              accounting_year=accounting_year)

    employees = fetch_all(
        lambda: privileged_for(db).table("payroll_employees")
        .select("id, name")
        .eq("firm_id", firm_id).eq("client_id", client_id),
        key="id", label="bonus.employees")

    paid = _year_wages(db, firm_id=firm_id, client_id=client_id,
                       accounting_year=accounting_year)
    days = _working_days(db, firm_id=firm_id, accounting_year=accounting_year,
                         employee_ids={str(e["id"]) for e in employees})
    disqualified = _disqualifications(db, firm_id=firm_id, client_id=client_id,
                                     accounting_year=accounting_year)

    rows = []
    for e in employees:
        eid = str(e.get("id"))
        months, gaps = paid.get(eid, ({}, []))
        rows.append({
            "employee_id": eid,
            "name": e.get("name"),
            "months": months,
            "gaps": gaps,
            "working_days": _days_if_known(days.get(eid), months),
            "disqualified_ground": disqualified.get(eid),
        })

    register = bonus_register.build(
        accounting_year=accounting_year,
        employees=rows,
        rate_bps=(declaration or {}).get("rate_bps"),
        minimum_wage_monthly_paise=(declaration or {}).get("minimum_wage_monthly_paise"),
        scheduled_employment=(declaration or {}).get("scheduled_employment"),
        governing_law=(declaration or {}).get("governing_law"),
    )
    out = register.as_dict()
    out["declaration"] = declaration
    out["section_9_grounds"] = [
        {"value": k, "label": v} for k, v in bonus_register.SECTION_9_GROUNDS.items()
    ]
    out["disqualified"] = [{"employee_id": eid, "ground": g} for eid, g in sorted(disqualified.items())]
    if not employees:
        out["gaps"].append(
            "No employees are on this client's payroll master, so there is "
            "nothing to compute. Bonus reaches an establishment in which twenty or more persons are employed on any day "
            "of the accounting year (section 41(2) of the Code on Wages; section 1(3) of the Payment of Bonus Act 1965 "
            "before 21-11-2025); whether this client is one is not decided here.")
    return out


def _declaration(db, *, firm_id: str, client_id: str,
                 accounting_year: str) -> Optional[dict]:
    rows = (
        privileged_for(db).table("bonus_declarations")
        .select("id, accounting_year, rate_bps, allocable_surplus_paise, "
                "minimum_wage_monthly_paise, scheduled_employment, governing_law, notes")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("accounting_year", accounting_year).limit(1).execute().data
    ) or []
    return rows[0] if rows else None


def _year_wages(db, *, firm_id: str, client_id: str, accounting_year: str) -> dict:
    """For each employee, the year's months under each law of the year, oldest first, and what those months leave unsaid.

    Two reads, not one per employee: the year's RELEASED runs, then their slips
    by run id. `payroll_slips` has no `firm_id` — it is scoped through its run,
    which is what the parent read carries.
    """
    # `payroll_runs.month` is TEXT in `YYYY-MM`, which sorts lexically the way
    # it sorts chronologically — so a range filter is exact here, unlike the
    # MMYYYY periods `gstr9_service` has to name one by one.
    first, last = (str(x)[:7] for x in fy_bounds(accounting_year))
    runs = fetch_all(
        lambda: privileged_for(db).table("payroll_runs").select("id, month, status")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .in_("status", list(RELEASED_RUN_STATUSES))
        .gte("month", first).lte("month", last),
        key="id", label="bonus.runs")
    run_ids = [str(r["id"]) for r in runs]
    if not run_ids:
        return {}
    slips = fetch_all(
        lambda: privileged_for(db).table("payroll_slips").select(
            "id, run_id, employee_id, basic_paise, da_paise, hra_paise, lta_paise, medical_paise, special_allowance_paise, "
            "other_allowances_paise, pf_wages_paise, pf_wages_rule_applied, one_time_pf_wages_paise, one_time_earnings_paise, "
            "own_heads, own_earnings_paise, working_days, lop_days")
        .in_("run_id", run_ids),
        key="id", label="bonus.slips")
    by_run = {str(r["id"]): str(r.get("month") or "") for r in runs}
    laws = bonus.governing_laws(accounting_year)
    by_employee: dict = {}
    for s in slips:
        # One month counts once however many slips it carries — a re-run or a
        # correction is not a second month of service.
        by_employee.setdefault(str(s.get("employee_id")), {}).setdefault(by_run.get(str(s.get("run_id")), ""), s)
    out: dict = {}
    for eid, months in by_employee.items():
        wages: dict = {law: [] for law in laws}
        unplaced: dict = {law: [] for law in laws}
        for month in sorted(months):
            read, problems = month_wages(months[month], month)
            for law in laws:
                wages[law].append(read[law])
                if law in problems:
                    unplaced[law].append(month)
        out[eid] = (wages, [ONE_OFF_NOT_PLACED[law].format(months=", ".join(ms)) for law, ms in unplaced.items() if ms])
    return out


def _days_if_known(recorded: Optional[tuple], months: dict) -> Optional[int]:
    """The days worked in the year where the attendance settles the thirty the bonus needs, else None (POST-A-998). Thirty recorded days are
    thirty whatever else is missing; fewer are the year's only where every month the employee was paid for has its attendance."""
    if recorded is None:
        return None
    days, with_attendance = recorded
    paid = {m.month[:7] for wages in months.values() for m in wages}
    return days if days >= bonus.QUALIFYING_WORKING_DAYS or paid <= with_attendance else None


def _working_days(db, *, firm_id: str, accounting_year: str,
                  employee_ids: set) -> dict:
    """(days ACTUALLY worked in the year, the months recorded) by employee, or absent where nothing is recorded.

    A missing key means "not recorded" and the domain module decides what that
    means; a key present with 0 means the attendance says zero. The two are
    different facts and collapsing them is what would disqualify an employee
    on the strength of a row nobody wrote.
    """
    if not employee_ids:
        return {}
    months = _fy_months(accounting_year)
    years = sorted({y for y, _ in months})
    rows = fetch_all(
        lambda: privileged_for(db).table("attendance")
        .select("id, employee_id, month, year, days_present")
        .eq("firm_id", firm_id).in_("year", years),
        key="id", label="bonus.attendance")
    wanted = set(months)
    out: dict[str, Decimal] = {}
    recorded: dict[str, set] = {}
    for r in rows:
        eid = str(r.get("employee_id"))
        if eid not in employee_ids:
            continue
        try:
            pair = (int(r.get("year")), int(r.get("month")))
        except (TypeError, ValueError):
            # year and month are integer columns; a row without them belongs to no month and is not counted.
            continue
        if pair not in wanted:
            continue
        out[eid] = out.get(eid, Decimal(0)) + Decimal(str(r.get("days_present") or 0))
        recorded.setdefault(eid, set()).add(f"{pair[0]:04d}-{pair[1]:02d}")
    # Two halves are a day; a half left over at the end of the year is not one.
    return {eid: (int(days), recorded[eid]) for eid, days in out.items()}


def _disqualifications(db, *, firm_id: str, client_id: str,
                       accounting_year: str) -> dict:
    rows = fetch_all(
        lambda: privileged_for(db).table("bonus_disqualifications")
        .select("id, employee_id, ground, dismissed_on")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("accounting_year", accounting_year),
        key="id", label="bonus.disqualifications")
    return {str(r["employee_id"]): r.get("ground") for r in rows}


def save_declaration(db, *, firm_id: str, client_id: str, accounting_year: str,
                     rate_bps: int, allocable_surplus_paise: Optional[int],
                     minimum_wage_monthly_paise: Optional[int],
                     scheduled_employment: Optional[str], notes: Optional[str],
                     actor_id: Optional[str], governing_law: Optional[str] = None) -> dict:
    """Record or replace the employer's §10/§11 determination for the year."""
    existing = _declaration(db, firm_id=firm_id, client_id=client_id,
                            accounting_year=accounting_year)
    payload = {
        "rate_bps": int(rate_bps),
        "allocable_surplus_paise": allocable_surplus_paise,
        "minimum_wage_monthly_paise": minimum_wage_monthly_paise,
        "scheduled_employment": scheduled_employment,
        "governing_law": governing_law,
        "notes": notes,
    }
    if existing:
        from datetime import datetime, timezone
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        # The tenant filter on the UPDATE as well as the id: the service-role
        # key bypasses RLS, and an id that came from a read of another firm's
        # row would otherwise be written. The columns are written OUT rather
        # than passed as `payload`, so the column ratchet
        # (tests/test_backend_columns_exist_pg.py) can read which ones this
        # touches — a variable is invisible to it.
        (privileged_for(db).table("bonus_declarations").update({
            "rate_bps": payload["rate_bps"],
            "allocable_surplus_paise": payload["allocable_surplus_paise"],
            "minimum_wage_monthly_paise": payload["minimum_wage_monthly_paise"],
            "scheduled_employment": payload["scheduled_employment"],
            "governing_law": payload["governing_law"],
            "notes": payload["notes"],
            "updated_at": payload["updated_at"],
         }).eq("firm_id", firm_id).eq("id", existing["id"]).execute())
        return {**existing, **payload}
    inserted = privileged_for(db).table("bonus_declarations").insert({
        "firm_id": firm_id, "client_id": client_id,
        "accounting_year": accounting_year, "created_by": actor_id,
        "rate_bps": payload["rate_bps"],
        "allocable_surplus_paise": payload["allocable_surplus_paise"],
        "minimum_wage_monthly_paise": payload["minimum_wage_monthly_paise"],
        "scheduled_employment": payload["scheduled_employment"],
        "governing_law": payload["governing_law"],
        "notes": payload["notes"],
    }).execute()
    return (inserted.data or [{}])[0]
