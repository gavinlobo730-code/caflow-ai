"""Perquisites valued under their Rules and recorded for a year."""

from fastapi import HTTPException
from datetime import datetime, timezone
from core.authz import assert_client_access
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from domain.tds.provisions import provision
from domain.payroll import perquisites as perq_domain
from core import db_provider
from domain.money_sentence import rupee_whole_text
from models.payroll_requests import PerquisiteRecordIn, PerquisiteValuationIn

_db = db_provider.service_db


def _not_said(body: PerquisiteValuationIn) -> list[str]:
    """What the value of a benefit turns on and nobody gave (POST-A-998). A year's twelve months, a house the employer owns in a city of forty lakh, a car of
    1.4 litres whose costs the employer bears: each stood in for an answer, and the value was recorded in the employee's taxable salary."""
    asked: list[tuple[str, object]] = []
    if body.accommodation:
        asked += [("the salary for valuing benefits", body.salary_for_rule_3_paise), ("the months the accommodation was provided", body.accommodation_months),
                  ("whether the employer owns the house or has it on lease", body.employer_owns_accommodation)]
        if body.employer_owns_accommodation is True:
            asked.append(("the city's population", body.population_lakh))
        if body.employer_owns_accommodation is False:
            asked.append(("the lease rent the employer pays", body.actual_lease_rent_paise))
    if body.motor_car:
        use = None if body.car_wholly_official is None or body.car_wholly_personal is None else True
        asked.append(("how the car is used", use))
        if use and not body.car_wholly_official:
            asked += [("the months the car was provided", body.car_months), ("who bears the car's running costs", body.employer_bears_running_costs)]
            if not body.car_wholly_personal:
                asked += [("the engine's capacity", body.engine_litres), ("whether a driver is provided", body.with_driver), ("whether the car is electric", body.car_is_electric)]
    if body.loan:
        asked.append(("whether the loan is for the treatment of a disease the rule names", body.loan_for_specified_disease))
        if body.loan_for_specified_disease is False:
            asked += [("the most owed on the loan in the year", body.loan_maximum_outstanding_paise), ("the months the loan was owed", body.loan_months)]
    return [what for what, given in asked if given is None]


def value_perquisites(*, employee_id: str, body: PerquisiteValuationIn, current_user: dict):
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
    unsaid = _not_said(body)
    if unsaid:
        raise HTTPException(status_code=422, detail="Nothing is valued yet. Enter " + (", ".join(unsaid[:-1]) + " and " if len(unsaid) > 1 else "") + unsaid[-1] + ".")

    result = perq_domain.PerquisiteResult()

    if body.accommodation:
        item, gaps = perq_domain.value_accommodation(
            fy=body.fy,
            salary_for_rule_3_paise=body.salary_for_rule_3_paise or 0,
            population_lakh=body.population_lakh or 0,   # a leased house is valued without it
            months=body.accommodation_months or 0,
            employer_owns=body.employer_owns_accommodation is True,
            actual_lease_rent_paise=body.actual_lease_rent_paise or 0,
            rent_recovered_from_employee_paise=body.rent_recovered_from_employee_paise,
        )
        result.items.append(item)
        result.gaps.extend(gaps)

    if body.motor_car:
        item, gaps = perq_domain.value_motor_car(
            fy=body.fy, is_electric=body.car_is_electric is True,
            months=body.car_months or 0, engine_litres=body.engine_litres or 0,
            employer_bears_running_costs=body.employer_bears_running_costs is True,
            with_driver=body.with_driver is True,
            wholly_official=body.car_wholly_official is True,
            wholly_personal=body.car_wholly_personal is True,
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
            maximum_monthly_outstanding_paise=body.loan_maximum_outstanding_paise or 0,
            sbi_rate_bps_on_first_day=body.sbi_rate_bps,
            interest_actually_charged_paise=body.loan_interest_charged_paise,
            months=body.loan_months or 0,
            for_specified_disease=body.loan_for_specified_disease is True,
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

    return {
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
    }


def record_perquisites(*, employee_id: str, body: PerquisiteRecordIn, current_user: dict):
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
    return {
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
    }
