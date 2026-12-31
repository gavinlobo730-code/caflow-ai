"""Relief on arrears (IT Act s.89) and on a payment in lieu of salary."""

from fastapi import HTTPException
from core.authz import assert_client_access
from domain.payroll import arrears as arrears_domain
from domain.payroll import in_lieu_relief
from models.payroll_requests import ArrearsReliefIn, InLieuReliefIn


def arrears_relief(*, employee_id: str, body: ArrearsReliefIn, current_user: dict):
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
    return {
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
    }


def in_lieu_relief_on_a_payment(*, employee_id: str, body: InLieuReliefIn, current_user: dict):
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
    return {"employee_id": employee_id, "kind": body.kind, "receipt_fy": body.receipt_fy, **r.__dict__,
                               "disclaimer": "CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The form is the employee's to furnish; nothing here files it."}
