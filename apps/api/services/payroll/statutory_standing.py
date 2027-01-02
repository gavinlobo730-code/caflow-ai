"""Where a client stands on every payroll law at once."""

from fastapi import HTTPException
from datetime import date
from models.calendar_month import MonthLabel
from core.authz import assert_client_access
from services import personal_data_access
from domain.payroll import pay_heads
import calendar
from domain.payroll.statutory import admin_charge_for_establishment as payroll_admin_charge
from domain.payroll import gratuity as gratuity_domain
from core import db_provider
from domain.income_tax.statutory_rates import current_fy
from services.payroll import contributions, leaver_settlement, pay_revisions, payroll_scope

_db = db_provider.service_db


def statutory_position(*, client_id: str, month: MonthLabel, current_user: dict):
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
    fy = payroll_scope._fy_for_month(month)

    db = _db()

    emps = (db.table("payroll_employees").select("*")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .eq("status", "active").execute().data) or []

    esi_covered_earlier = contributions._members_contributing_earlier_this_period(
        db, current_user["firm_id"], client_id, month)
    # THE PAY THIS MONTH, not the master's current value. Without this the
    # projection described the pay somebody was on before their revision took
    # effect, while the run for the same month paid — and deducted on — the
    # revised figure.
    revisions = pay_revisions._salary_in_force(db, current_user["firm_id"], client_id, month)
    emps = pay_revisions._with_the_months_own_items(db, current_user["firm_id"], client_id, month, emps)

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

    client_pf = contributions._client_pf(db, current_user["firm_id"], client_id)

    rows: list[dict] = []
    gaps: list[str] = []
    # Read only for the people no run has covered: a slip carries its own.
    voluntary_chosen = {} if len(slips_by_emp) >= len(emps) else contributions._voluntary_pf_to_project(db, current_user["firm_id"], client_id, month, gaps)
    totals = {"pf_employee_paise": 0, "pf_employer_paise": 0,
              "pf_employer_eps_paise": 0, "pf_employer_epf_paise": 0,
              "edli_paise": 0, "pf_admin_paise": 0,
              "esi_employee_paise": 0, "esi_employer_paise": 0,
              "gratuity_paise": 0}

    for emp in emps:
        emp = pay_revisions._pay_in_force(emp, revisions)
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
            da = contributions._percent_of(basic, emp.get("da_percent", 0))
            hra = contributions._percent_of(basic, emp.get("hra_percent", 0))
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
            _pw = contributions._pf_wage(emp, components, client_pf=client_pf)
            _wb, pf, pf_elected = _pw.base, _pw.pf, _pw.elected
            wb_other = _pw.other_wages_paise
            wb_counted = None if wb_other is None else bool(client_pf.employer_pf_counted)
            # The run's own ESI wage (POST-A-751): s.2(88) for a month the Code governs, gross before it.
            esi = (contributions._compute_esi(contributions._esi_wage_of(components, own, _pw, gross, 0), fy,
                                covered_at_period_start=emp["id"] in esi_covered_earlier, wage_limit_paise=contributions._esi_wage_limit(emp, fy))
                   if emp.get("esi_applicable") else {"employee": 0, "employer": 0})
            esi = contributions._esi_shares_payable(emp, esi, fy, m)
            wb_wages_paise = _wb.wages_paise
            wb_addback_paise = _wb.deemed_addback_paise
            wb_rule_applied = _wb.rule_applied
            pf, voluntary_paise = contributions._pf_with_voluntary_projected(
                pf, emp, voluntary_chosen.get(str(emp["id"])), gross=gross, wages=wb_wages_paise, esi_employee=esi["employee"], elected=pf_elected,
                month=month, fy=fy or current_fy(as_at), gaps=gaps, reduced=client_pf.reduced)

        joining = emp.get("joining_date")
        grat = gratuity_domain.for_an_employer(
            **contributions._gratuity_wages(emp, as_at, client_pf),
            joining=date.fromisoformat(str(joining)) if joining else None,
            leaving=as_at,
            reached=emp.get("gratuity_act_covered", True),
            **leaver_settlement._fixed_term_for_gratuity(emp, as_at),
        )
        for r in grat.reasons:
            # Not eligible yet is the ordinary case, not a problem worth
            # reporting for every junior employee in the firm. A MISSING
            # joining date is, because it is the one that looks identical.
            if not joining:
                gaps.append(f"{emp.get('name') or emp['id']}: {r}")

        gaps.extend(f"{emp.get('name') or emp['id']}: {q}" for q in grat.questions if grat.payable_is_asked)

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
            "eps_eligible": emp.get("eps_eligible", True),
            "esi_employee_paise": esi["employee"],
            "esi_employer_paise": esi["employer"],
            "joining_date": joining,
            # None: what is payable turns on whether the gratuity law reaches the employer, which is not recorded and is asked in the gaps (POST-A-998).
            "gratuity_payable_paise": None if grat.payable_is_asked else grat.payable_paise,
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
    return {
        "month": month, "financial_year": fy,
        "rows": rows, "totals": totals, "gaps": gaps,
    }
