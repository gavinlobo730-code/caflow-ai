"""Interest for a return furnished late and for advance tax not paid (IT Act ss.234A and 234B)."""

from __future__ import annotations


from datetime import date
from core.ist_clock import ist_today
from domain.income_tax import self_assessment as sa_domain
from domain.income_tax.advance_tax_interest_engine import compute_234a_interest, compute_234b_interest, SENIOR_WITHOUT_BUSINESS_INCOME
from services.compliance_obligation_service import itr_due_date_for_client, fy_end_year
from models.income_tax_requests import ComputeSection234ABRequest
from services.income_tax import advance_tax_desk, return_working


def _section_interest_payload(r) -> dict:
    return {
        "section": r.section,
        "applies": r.applies,
        "base_paise": r.base_paise,
        "months": r.months,
        # What the 1% was applied to: the base rounded down to a multiple of ₹100 (Rule 119A(c); rule 269(c)).
        "rounded_base_paise": r.rounded_base_paise,
        "interest_paise": r.interest_paise,
        "from_date": r.from_date.isoformat() if r.from_date else None,
        "to_date": r.to_date.isoformat() if r.to_date else None,
        # Shown, not summarised: each sentence names the rule it applied and
        # the figures it applied it to, which is what a CA checks.
        "reasons": list(r.reasons),
    }


def compute_234ab_interest(*, req: ComputeSection234ABRequest, current_user: dict):
    """Stateless §234A and §234B interest — persists nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    from domain.compliance import dates_in_force
    from domain.compliance.due_date_extensions import CLOCK_INTEREST
    resolved = itr_due_date_for_client(
        req.fy,
        entity_type=req.entity_type,
        has_tax_audit_engagement=req.has_tax_audit_engagement,
        has_transfer_pricing_report=req.has_transfer_pricing_report,
    )
    # §234A runs from its own clock: a recorded extension of the return's date moves it only where the notification says it moves
    # the interest too, and the answer says so when it does not (POST-A-624).
    fye = fy_end_year(req.fy)
    due = dates_in_force.itr_resolved(resolved, fye, clock=CLOCK_INTEREST)
    due_date = date.fromisoformat(due["due_date"])
    interest_note = dates_in_force.charged_from_note(
        "interest", date.fromisoformat(dates_in_force.itr_resolved(resolved, fye)["due_date"]), due_date)
    assessment_date = date.fromisoformat(req.assessment_date) if req.assessment_date else ist_today()
    furnished = date.fromisoformat(req.return_furnished_on) if req.return_furnished_on else None

    s234a = compute_234a_interest(
        tax_on_total_income_paise=req.tax_on_total_income_paise,
        tds_tcs_paise=req.tds_tcs_paise,
        advance_tax_paid_paise=req.advance_tax_paid_paise,
        relief_paise=req.relief_paise,
        due_date=due_date,
        return_furnished_on=furnished,
        assessment_date=assessment_date,
    )
    # §234B runs from 1 April of the ASSESSMENT year — not the end of the
    # financial year, and not any instalment date.
    s234b = compute_234b_interest(
        tax_on_total_income_paise=(req.assessed_tax_paise
                                   if req.assessed_tax_paise is not None
                                   else req.tax_on_total_income_paise),
        advance_tax_paid_paise=req.advance_tax_paid_paise,
        tds_tcs_paise=req.tds_tcs_paise,
        relief_paise=req.relief_paise,
        assessment_year_start=date(fy_end_year(req.fy), 4, 1),
        assessment_date=assessment_date,
    )
    b_payload = _section_interest_payload(s234b)
    if s234b.applies and advance_tax_desk._may_be_free_of_advance_tax(req.entity_type):
        b_payload["reasons"].append(SENIOR_WITHOUT_BUSINESS_INCOME)
    return return_working._about_year({
        "fy": req.fy,
        "section_234a": _section_interest_payload(s234a),
        "section_234b": b_payload,
        "total_interest_paise": s234a.interest_paise + s234b.interest_paise,
        # §140A(1)'s own figure — the tax payable on the basis of the return
        # after the credits the section names. Served from HERE because this
        # endpoint already has all four inputs and the screen must not
        # subtract them itself: the §140A panel passes this straight through
        # as the tax due. Computed by `self_assessment.tax_payable_on_return`
        # rather than read off §234A's base, which happens to be the same
        # figure under a different provision.
        "section_140a_tax_due_paise": sa_domain.tax_payable_on_return(
            tax_on_total_income_paise=req.tax_on_total_income_paise,
            tds_tcs_paise=req.tds_tcs_paise,
            advance_tax_paid_paise=req.advance_tax_paid_paise,
            relief_paise=req.relief_paise),
        # The provenance of the date §234A is charged from. `decided: false`
        # means the statute does not settle it on facts held here and the
        # EARLIER date was taken — the interest below is then a floor, not a
        # figure to rely on, and statutory_gaps names what would settle it.
        "itr_due_date": due,
        "interest_note": interest_note,
        "assessment_date": assessment_date.isoformat(),
        "return_furnished_on": furnished.isoformat() if furnished else None,
    }, req.fy)
