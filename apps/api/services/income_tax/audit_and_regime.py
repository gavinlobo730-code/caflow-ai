"""Whether a tax audit is owed (IT Act s.44AB), and what a client has recorded about the regime option (s.115BAC(6); 2025 Act s.202(4))."""

from __future__ import annotations


from datetime import date
from fastapi import HTTPException
from typing import Any, Literal, Optional, cast
from services.audit_service import log_event
from core.authz import assert_client_access
from services.compliance_obligation_service import fy_end_year
from models.fy import FYLabel, OptionalFYLabel
from core.ist_clock import normalise_fy_label
from models.iso_date import a_real_date
from core import db_provider
from models.income_tax_requests import RegimeElectionIn
from services.income_tax import return_working, tax_audit_desk

_db = db_provider.service_db


def tax_audit_applicability(*, nature: str, turnover_paise: int, financial_year: OptionalFYLabel = None, cash_receipts_paise: Optional[int],
                            cash_payments_paise: Optional[int], total_payments_paise: Optional[int], is_company: bool, declares_presumptive:
                            Optional[bool], presumptive_regime: Optional[Literal["44AD", "44ADA", "44AE", "44BB", "44BBB"]], claims_lower:
                            Optional[bool], income_exceeds_exemption: Optional[bool], opted_out_within_five_years: Optional[bool], current_user:
                            dict):
    """Whether §44AB requires a tax audit, on the facts stated.

    THE SCREEN USED TO DECIDE THIS ITSELF, AND GOT IT BACKWARDS (IT-11). The
    Tax Audit tracker read the NATURE of the activity off the AMOUNT — above
    ₹1 crore it said "business", between ₹50 lakh and ₹1 crore it said
    "profession" — so a trader with ₹60 lakh of turnover was told an audit was
    mandatory when clause (a) does not reach them at all. It also never
    applied the proviso to §44AB(a), so a client with ₹4 crore of turnover and
    2% of it in cash was told the same. CLAUDE.md: statutory rules live in
    apps/api.

    Reads nothing and writes nothing — this is arithmetic on figures the
    caller states, like the §32 and HRA endpoints beside it. It does NOT
    decide the ITR due date: `compliance_obligation_service.itr_due_date_for_client`
    is the authority for that and deliberately refuses where no audit
    engagement is recorded, because an applicability ANSWER is not the same
    fact as an audit actually being carried out.
    """
    from domain.income_tax import tax_audit as ta
    try:
        result = ta.answer(
            nature=nature,
            turnover_paise=turnover_paise,
            financial_year=financial_year,
            cash_receipts_paise=cash_receipts_paise,
            cash_payments_paise=cash_payments_paise,
            total_payments_paise=total_payments_paise,
            is_company=is_company,
            declares_presumptive=declares_presumptive,
            presumptive_regime=presumptive_regime,
            claims_lower=claims_lower,
            income_exceeds_exemption=income_exceeds_exemption,
            opted_out_within_five_years=opted_out_within_five_years,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    data = result.to_dict()
    # The SPECIFIED DATE, derived rather than restated — Explanation (ii) to
    # §44AB is one month before the §139(1) date, and compliance_engine owns
    # both so a CBDT extension of one moves the other.
    if result.required:
        from domain.compliance import dates_in_force  # the dates in force, a recorded extension included (POST-A-624)
        fye = fy_end_year(result.financial_year)
        data["report_due_date"] = dates_in_force.tax_audit_report(fye).isoformat()
        data["return_due_date"] = dates_in_force.itr(fye, is_audit=True).isoformat()
        data["due_dates_extension_note"] = dates_in_force.tax_audit_extended_note(fye)
    else:
        data["report_due_date"] = None
        data["return_due_date"] = None
        data["due_dates_extension_note"] = None
    return return_working._about_year(data, result.financial_year)


def regime_election(*, wants_old_regime: bool, has_business_income: bool, financial_year: FYLabel, form_10iea_filed_on: Optional[str], is_audit: bool,
                    has_transfer_pricing_report: bool, business_income_ceased: bool, prior: list[str], client_id: Optional[str], current_user: dict):
    """Which regime applies, and what the CA must do to get there.

    `domain/income_tax/regime_election.py` has held §115BAC(6) and Rule 21AGA
    since it was written and **had no caller at all** — the module's own
    docstring says why that mattered: a missed Form 10-IEA taxes a client on
    the new regime for a year they planned around the old one and CANNOT be
    cured after the due date, and a withdrawal made without realising it is
    final closes an option worth lakhs over a career. Neither failure is
    visible in the return, which computes cleanly either way.

    Writes nothing. The due date comes from `compliance_engine.itr_due_date`
    through the domain module, so a CBDT extension moves it here too.

    PRIOR-YEAR HISTORY IS THE CA'S RECORD, NEVER ASSUMED (POST-B-130). With a
    client named, the years come from `regime_elections`, where the CA records
    them once; without one they are the `prior` parameters. No year at all is
    answered as `history_unknown`, which is a DIFFERENT answer from
    "the option is available": assuming availability would tell a CA the old
    regime is open when their client spent it years ago, and that is the
    dangerous direction.
    """
    from domain.income_tax import regime_election as re_mod

    filed_on = None
    if form_10iea_filed_on:
        # The shared rule (POST-A-380): a real day, and no longer only its first ten characters.
        try:
            filed_on = date.fromisoformat(a_real_date(form_10iea_filed_on, "form_10iea_filed_on"))
        except ValueError as e:
            raise HTTPException(status_code=422, detail="The day Form 10-IEA was filed must be a date written YYYY-MM-DD.") from e

    # `FY:action`, parsed HERE rather than in the domain module: the wire
    # format is this endpoint's business and the rule is not.
    prior_elections: list[re_mod.PriorElection] = []
    for raw in prior:
        fy, _, action = str(raw).partition(":")
        action = action.strip().lower()
        if action not in re_mod.ACTION_WORDS:
            raise HTTPException(status_code=422, detail=(
                f"'{raw}' is not a prior election. Use FY:action, where action "
                f"is opted_out, withdrew or none_before, e.g. 2024-25:withdrew."))
        try:
            fy = normalise_fy_label(fy)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=f"'{raw}': {e}") from e
        prior_elections.append(re_mod.PriorElection(fy=fy, action=cast(Any, action)))

    facts = {
        "wants_old_regime": wants_old_regime, "has_business_income": has_business_income,
        "financial_year_end": fy_end_year(financial_year), "form_10iea_filed_on": filed_on, "is_audit": is_audit,
        "has_transfer_pricing_report": has_transfer_pricing_report, "business_income_ceased": business_income_ceased}
    record: dict = {}
    if client_id:
        assert_client_access(current_user, client_id)
        from services import regime_election_service
        rows = regime_election_service.recorded_elections(_db(), current_user.get("firm_id") or "", client_id)
        result = re_mod.evaluate_recorded(regime_election_service.as_elections(rows), financial_year=financial_year, **facts)
        record = regime_election_service.on_screen(rows)
    else:
        result = re_mod.evaluate_election(prior_elections=prior_elections or None, **facts)
    return return_working._about_year({
        **record,
        "financial_year": financial_year,
        "regime": result.regime,
        "route": result.route,
        "form_10iea_required": result.form_10iea_required,
        "due_date": result.due_date.isoformat() if result.due_date else None,
        "headline": re_mod.headline(result),
        "election_is_available": result.election_is_available,
        "history_unknown": result.history_unknown,
        "reasons": list(result.reasons),
    }, financial_year)


def _regime_event(current_user: dict, client_id: str, action: str, was: Optional[dict], now: Optional[dict]) -> None:
    log_event(current_user["firm_id"], "regime_election", client_id, action, actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data=was, new_data=now)


def record_regime_election(*, req: RegimeElectionIn, current_user: dict):
    """Record what a client did about the regime option in one year (s.115BAC(6); s.202(4) of the 2025 Act). Files nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: Form 10-IEA is filed by the taxpayer on the income-tax portal."""
    assert_client_access(current_user, req.client_id)
    from services import regime_election_service as svc
    db, firm_id = tax_audit_desk._live_db(), current_user["firm_id"]
    was = svc.record_election(db, firm_id=firm_id, client_id=req.client_id, financial_year=req.financial_year, action=req.action,
                     form_10iea_filed_on=req.form_10iea_filed_on, form_10iea_acknowledgement=req.form_10iea_acknowledgement,
                     recorded_by=current_user.get("id"))
    _regime_event(current_user, req.client_id, "update" if was else "create", was, req.model_dump(mode="json"))
    return svc.on_screen(svc.recorded_elections(db, firm_id, req.client_id))


def remove_regime_election(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """Take one year off a client's record of the option. The row as it stood stays in the audit log."""
    assert_client_access(current_user, client_id)
    from services import regime_election_service as svc
    db, firm_id = tax_audit_desk._live_db(), current_user["firm_id"]
    was = svc.remove_election(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year)
    _regime_event(current_user, client_id, "delete", was, None)
    return svc.on_screen(svc.recorded_elections(db, firm_id, client_id))
