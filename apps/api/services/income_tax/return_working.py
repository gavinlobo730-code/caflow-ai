"""The tax on a year's income from the figures a CA states, and the years this build can work."""

from __future__ import annotations


from fastapi import HTTPException
from typing import Any, Literal, Optional
from domain.money_sentence import rupee_whole_text
from models.common import api_response
from core.authz import assert_client_access
from domain.income_tax.itr_engine import ITRComputeRequest, Deductions80C, Deductions80D, Donation80G, HRADetails, itr_engine
from domain.income_tax.statutory_rates import current_fy
from domain.income_tax.assessee import (
    ALL_ASSESSEE_KINDS, BASIS_NOTE, DEFAULT_ITR_FORM, SLAB_KINDS, SOCIETY_KINDS, assessee_kind_for_entity_type, implies_business_income,
    normalise_entity_type, is_entity as _is_entity_kind,
)
from domain.income_tax.relief_reach import unavailable_for
from domain.income_tax.aop_boi import is_aop_or_boi
from domain.income_tax.chapter_vi_a import ChapterVIAClaims
from domain.income_tax import act_2025_places, rounding, startup_esop, trust_basis
from domain.income_tax.loss_set_off import BroughtForwardLoss
from models.income_tax_requests import ChapterVIAInput, ComputeITRRequest


def _about_year(data: Any, financial_year: Optional[str]) -> dict:
    """The answer of a route about one financial year (the running one where the caller named none, as the engines read it): from tax year 2026-27 its
    sentences cite the Income-tax Act 2025 (POST-B-119)."""
    return api_response(True, act_2025_places.say(data, financial_year or current_fy()))


def _chapter_vi_a_claims(inp: "ChapterVIAInput") -> ChapterVIAClaims:
    """The API shape into the domain shape, with the one DATE parsed here.

    The boundary parses; the rule does not. `housing_loan_sanctioned_on`
    arrives as a string and `chapter_vi_a.housing_loan_section` takes a `date`,
    so a malformed one becomes None — which that function reads as "no date
    given" and answers by allowing NOTHING, because §80EE's and §80EEA's limits
    differ by ₹1,00,000 and there is no safe default between them.
    """
    from datetime import date as _date

    sanctioned = None
    raw = (inp.housing_loan_sanctioned_on or "").strip()
    if raw:
        try:
            sanctioned = _date.fromisoformat(raw[:10])
        except ValueError:
            # Text that is not a date: no sanction date is passed on. The docstring says why none is assumed: there is no safe default.
            sanctioned = None
    return ChapterVIAClaims(
        education_loan_interest_paise=inp.education_loan_interest_paise,
        education_loan_year=inp.education_loan_year,
        housing_loan_extra_interest_paise=inp.housing_loan_extra_interest_paise,
        housing_loan_sanctioned_on=sanctioned,
        has_disabled_dependant=inp.has_disabled_dependant,
        dependant_disability_is_severe=inp.dependant_disability_is_severe,
        assessee_is_disabled=inp.assessee_is_disabled,
        assessee_disability_is_severe=inp.assessee_disability_is_severe,
        specified_disease_spend_paise=inp.specified_disease_spend_paise,
        specified_disease_reimbursed_paise=inp.specified_disease_reimbursed_paise,
        patient_is_senior=inp.patient_is_senior,
        rent_paid_paise=inp.rent_paid_paise,
        receives_hra=inp.receives_hra,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────

def _what_the_engine_is_asked(*, req: ComputeITRRequest, kind: str, losses_to_compute: list[dict]) -> ITRComputeRequest:
    """The request as the engine takes it: the figures sent, and the losses the record says are still there to use."""
    return ITRComputeRequest(
        fy=req.fy,
        assessee_kind=kind,
        aop_shares_determinate=req.aop_shares_determinate,
        aop_any_member_over_exemption=req.aop_any_member_over_exemption,
        trust_nature=req.trust_nature, trust_in_writing=req.trust_in_writing, trust_shares_known=req.trust_shares_known, trust_exception=req.trust_exception,
        trust_income_paise=req.trust_income_paise, specified_income_115bbi_paise=req.specified_income_115bbi_paise,
        anonymous_donations_115bbc_paise=req.anonymous_donations_115bbc_paise,
        society_regime=req.society_regime or "normal", society_other_income_paise=req.society_other_income_paise, deduction_80p_paise=req.deduction_80p_paise,
        company_regime=req.company_regime or "normal", company_other_income_paise=req.company_other_income_paise,
        company_is_registered_charity=req.company_is_registered_charity,
        special_purpose_vehicle=req.special_purpose_vehicle,
        turnover_in_reference_year_paise=req.turnover_in_reference_year_paise,
        book_profit_paise=req.book_profit_paise,
        claimed_specified_deduction=req.claimed_specified_deduction,
        assessment_year_end=req.assessment_year_end,
        mat_credit_brought_forward=[c.model_dump() for c in req.mat_credit_brought_forward],
        gross_salary_paise=req.gross_salary_paise,
        other_income_paise=req.other_income_paise,
        dividend_income_paise=req.dividend_income_paise,
        house_property_income_paise=req.house_property_income_paise,
        business_income_paise=req.business_income_paise,
        disallowances_paise=req.disallowances_paise,
        presumptive_income_paise=req.presumptive_income_paise,
        brought_forward_losses=[BroughtForwardLoss(**l) for l in losses_to_compute],
        losses_against_gains=({"stcg": req.losses_against_gains.stcg_paise, "ltcg": req.losses_against_gains.ltcg_paise,
                               "ltcg_other": req.losses_against_gains.ltcg_other_paise} if req.losses_against_gains else {}),
        capital_gains_stcg_paise=req.capital_gains_stcg_paise,
        capital_gains_ltcg_paise=req.capital_gains_ltcg_paise,
        capital_gains_ltcg_other_paise=req.capital_gains_ltcg_other_paise,
        capital_gains_before_split=({"stcg": req.capital_gains_before_split.stcg_paise,
                                     "ltcg": req.capital_gains_before_split.ltcg_paise,
                                     "ltcg_other": req.capital_gains_before_split.ltcg_other_paise}
                                    if req.capital_gains_before_split is not None else None),
        exempt_income_paise=req.exempt_income_paise,
        use_new_regime=req.use_new_regime,
        is_senior_citizen=req.is_senior_citizen,
        is_very_senior_citizen=req.is_very_senior_citizen,
        is_resident=req.is_resident,
        s80c=Deductions80C(
            ppf_paise=req.s80c.ppf_paise,
            elss_paise=req.s80c.elss_paise,
            lic_paise=req.s80c.lic_paise,
            nsc_paise=req.s80c.nsc_paise,
            home_loan_principal_paise=req.s80c.home_loan_principal_paise,
            tuition_fees_paise=req.s80c.tuition_fees_paise,
            fd_5yr_paise=req.s80c.fd_5yr_paise,
            sukanya_samriddhi_paise=req.s80c.sukanya_samriddhi_paise,
            ulip_paise=req.s80c.ulip_paise,
            other_paise=req.s80c.other_paise,
        ),
        nps_80ccd1b_paise=req.nps_80ccd1b_paise,
        employer_nps_80ccd2_paise=req.employer_nps_80ccd2_paise,
        is_government_employee=req.is_government_employee,
        salary_for_80ccd2_paise=req.salary_for_80ccd2_paise,
        s80d=Deductions80D(
            self_family_premium_paise=req.s80d.self_family_premium_paise,
            self_family_is_senior=req.s80d.self_family_is_senior,
            parents_premium_paise=req.s80d.parents_premium_paise,
            parents_is_senior=req.s80d.parents_is_senior,
            self_family_preventive_paise=req.s80d.self_family_preventive_paise,
            parents_preventive_paise=req.s80d.parents_preventive_paise,
            self_family_medical_paise=req.s80d.self_family_medical_paise,
            parents_medical_paise=req.s80d.parents_medical_paise,
        ),
        chapter_vi_a=_chapter_vi_a_claims(req.chapter_vi_a),
        donations_80g=[
            Donation80G(
                description=d.description,
                amount_paise=d.amount_paise,
                deduction_pct=d.deduction_pct,
                subject_to_qualifying_limit=d.subject_to_qualifying_limit,
                paid_in_cash=d.paid_in_cash,
            ) for d in req.donations_80g
        ],
        savings_interest_80tta_paise=req.savings_interest_80tta_paise,
        hra=HRADetails(
            basic_salary_paise=req.hra.basic_salary_paise,
            hra_received_paise=req.hra.hra_received_paise,
            rent_paid_paise=req.hra.rent_paid_paise,
            is_metro=req.hra.is_metro,
        ),
        home_loan_interest_24b_paise=req.home_loan_interest_24b_paise,
        other_deductions_paise=req.other_deductions_paise,
        tds_deducted_paise=req.tds_deducted_paise,
        advance_tax_paid_paise=req.advance_tax_paid_paise,
        relief_90_90a_paise=req.relief_90_90a_paise,
        relief_91_paise=req.relief_91_paise,
        startup_esop_perquisite_paise=req.startup_esop_perquisite_paise,
        startup_esop_tax_deferred_paise=req.startup_esop_tax_deferred_paise,
        startup_esop_tax_due_now_paise=req.startup_esop_tax_due_now_paise,
    )


def compute_itr(*, req: ComputeITRRequest, current_user: dict):
    """
    Compute ITR tax liability from income and deduction inputs.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    Returns full computation working, deduction breakdown, and net payable/refund.
    """
    # Resolve WHO is being assessed before anything is computed. An unmapped
    # entity type is REFUSED rather than defaulted to "individual": the default
    # is what produced the defect, and it produced it silently.
    kind = req.assessee_kind
    if kind is None:
        if req.entity_type is None:
            kind = "individual"
        else:
            kind, refusal = assessee_kind_for_entity_type(req.entity_type, req.society_kind)
            if kind is None:
                raise HTTPException(status_code=422, detail=refusal)
    elif kind not in ALL_ASSESSEE_KINDS:
        raise HTTPException(
            status_code=422,
            detail=(f"Unknown assessee kind {kind!r}. Expected one of "
                    f"{', '.join(ALL_ASSESSEE_KINDS)}."))

    unsaid = {"domestic_company": ("company", req.company_regime), "cooperative_society": ("society", req.society_regime)}.get(kind)
    if unsaid and unsaid[1] is None:
        raise HTTPException(status_code=422, detail=(
            f"Choose the rates this {unsaid[0]} is taxed at: the ordinary ones, or the 22% or 15% it has opted for. The choice is the {unsaid[0]}'s own, and no record here holds it."))
    has_an_exemption = kind == "trust" or (kind == "domestic_company" and req.company_is_registered_charity)
    if not has_an_exemption and (req.trust_income_paise or req.specified_income_115bbi_paise or req.anonymous_donations_115bbc_paise):
        raise HTTPException(status_code=422, detail="The amounts of the trust worksheet are for a trust, or for a company registered as a charity. This client is not computed as either. Clear them.")
    if kind != "cooperative_society" and req.deduction_80p_paise:
        raise HTTPException(status_code=422, detail="Section 80P is a deduction of a co-operative society, and this client is not assessed as one. Clear it.")
    if req.dividend_income_paise is not None and req.dividend_income_paise > max(0, req.other_income_paise):
        raise HTTPException(status_code=422, detail=(
            f"The dividend ({rupee_whole_text(req.dividend_income_paise)}) is more than the other income it is part of "
            f"({rupee_whole_text(req.other_income_paise)}). Enter the dividend in Other Income as well."))

    # A loss named by its record id is offered at what the record says THIS year may use (POST-A-073); one without an id is as typed.
    from services import bf_loss_service
    if req.client_id:
        assert_client_access(current_user, req.client_id)
    try:
        losses_to_compute, loss_notes = bf_loss_service.resolve_for_compute(
            current_user,
            [{**l.model_dump(), "id": str(l.id) if l.id else None} for l in req.brought_forward_losses],
            req.fy or current_fy(), req.client_id)
    except bf_loss_service.LossNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (bf_loss_service.DuplicateLoss, bf_loss_service.ClientNotNamed) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    engine_req = _what_the_engine_is_asked(req=req, kind=kind, losses_to_compute=losses_to_compute)

    result = itr_engine.compute(engine_req)

    return _about_year({
        "regime": result.regime,
        "fy": result.fy,
        "rates_verified": result.rates_verified,
        # WHO was assessed, and on what basis. Reported rather than inferred
        # from `regime`: a firm has no regime at all, and a screen reading
        # `regime === "new" ? "New" : "Old"` printed "Old Regime" for one.
        "assessee": {
            "kind": result.assessee_kind,
            "rate_percent": result.entity_rate_percent,
            # The year the 25%/30% turnover test looks at — two back, never the
            # year being taxed.
            "turnover_reference_fy": result.turnover_reference_fy,
            "workings": result.entity_workings,
            # Whether §87A was available to this assessee AT ALL — false for a
            # HUF, an AOP, a BOI and every entity. `tax.rebate_87a_paise == 0`
            # cannot say it: an individual above the threshold also gets nil.
            "rebate_87a_applies": result.rebate_87a_applies,
            # §167B, for an AOP or a BOI, and §§161 to 164A for a trust:
            # "maximum_marginal_rate" or "slab", and what the basis leaves out.
            # Empty for everyone else.
            "basis": result.assessee_basis,
            "caveats": result.assessee_caveats,
        },
        # §115JB / §115JC. `credit_paise` is the point: §115JAA and §115JD carry
        # the excess forward for fifteen assessment years, and charging the
        # floor without recording the credit turns a timing difference into a
        # permanent cost that is invisible in the year it is incurred.
        "minimum_tax": {
            "section": result.minimum_tax_section,
            "applies": result.minimum_tax_applies,
            "minimum_tax_paise": result.minimum_tax_paise,
            "applied": result.minimum_tax_applied,
            "credit_paise": result.minimum_tax_credit_paise,
            "credit_expires_after_ay": result.minimum_tax_credit_expires_after_ay,
            "reasons": result.minimum_tax_reasons,
            # §115JAA credit brought forward (POST-A-637): set off this year by s. 206(3) of the 2025 Act, carried
            # forward, or lapsed, with the limb that applied and why. Reduces what is left to pay, not the charge.
            "brought_forward_credit": {
                "set_off_paise": result.mat_credit_set_off_paise,
                "carried_forward_paise": result.mat_credit_carried_forward_paise,
                "lapsed_paise": result.mat_credit_lapsed_paise,
                "limb": result.mat_credit_limb,
                "reasons": result.mat_credit_reasons,
            },
        },
        "income": {
            "gross_total_paise": result.gross_total_income_paise,
            "standard_deduction_paise": result.standard_deduction_paise,
            "total_deductions_paise": result.total_deductions_paise,
            "deductions_not_used_paise": result.deductions_not_used_paise,
            "taxable_income_paise": result.taxable_income_paise,
            # s.288A (s.516 of the 2025 Act): what taking the total to the nearest ten rupees added or took away, and the sentence for it.
            "rounding_paise": result.total_income_rounding_paise,
            "rounding_note": rounding.note(result.taxable_income_paise - result.total_income_rounding_paise, result.taxable_income_paise,
                                           rounding.SECTION_TOTAL_INCOME, result.fy),
        },
        # WHAT EACH HEAD CAME TO (IT-17). These are the figures a CA keys into
        # Part B-TI, and they are NOT the request's own inputs: salary is after
        # the §16(ia) standard deduction, business after the disallowances were
        # added back and any presumptive substitution applied, and a head that is
        # a loss is nil. The form's head lines ask for income CHARGEABLE UNDER
        # THE HEAD, before the losses set off, which are its items 7 and 9 and
        # are here under their own keys.
        #
        # A firm, an LLP, a company and a society have them too since POST-A-962:
        # until then the entity branch kept none, so ITR-5 and ITR-6 showed no head.
        "income_heads": result.income_heads_paise,
        # A trust's income beside the heads, and the 30% on the last two (POST-C-104). Nil for everyone else.
        "trust": {
            "trust_income_paise": result.trust_income_paise,
            "specified_income_115bbi_paise": result.specified_income_115bbi_paise,
            "anonymous_donations_115bbc_paise": result.anonymous_donations_115bbc_paise,
            "tax_at_30_paise": result.tax_at_30_paise,
        },
        "deductions": {
            "s80c_paise": result.deduction_80c_paise,
            "s80ccd_paise": result.deduction_80ccd_paise,
            "s80ccd2_paise": result.deduction_80ccd2_paise,
            "s80d_paise": result.deduction_80d_paise,
            "s80g_paise": result.deduction_80g_paise,
            "s80tta_paise": result.deduction_80tta_paise,
            "s80p_paise": result.deduction_80p_paise,
            "hra_paise": result.deduction_hra_paise,
            "s24b_paise": result.deduction_24b_paise,
            # IT-32. §80E, §80EE/§80EEA, §80DD, §80DDB, §80U and §80GG, ONE
            # LINE EACH — what was claimed, what was allowed, and the sentence
            # naming the ceiling that bit. A total alone would restate exactly
            # what `other_deductions_paise` was: these are the deductions most
            # likely to be questioned, and the CA is the one who has to defend
            # the working. `restricted_paise` on a line is the part the section
            # did NOT allow, which is invisible in any total.
            "chapter_vi_a_paise": result.chapter_vi_a_paise,
            "chapter_vi_a_lines": result.chapter_vi_a_lines,
        },
        "tax": {
            "tax_before_cess_paise": result.tax_before_cess_paise,
            "rebate_87a_paise": result.rebate_87a_paise,
            "surcharge_paise": result.surcharge_paise,
            "surcharge_basis": result.surcharge_basis,
            "cess_paise": result.cess_paise,
            "total_tax_paise": result.total_tax_paise,
        },
        # THE CAPITAL-GAINS WORKING, WHICH NOTHING USED TO CARRY OUT OF THE
        # ENGINE. `basic_exemption_absorbed_paise` and
        # `basic_exemption_absorption` were computed and documented as existing
        # "so a CA can see WHICH gain the exemption was set against"; a grep
        # across the routers and the whole frontend returned nothing. So the
        # screen showed ₹20,800 of tax on a ₹5,00,000 STCG and no account of
        # the ₹4,00,000 that vanished — the right number with its reasoning
        # withheld, on a working the CA is the one who has to defend.
        #
        # The absorption is a CHOICE the statute does not make: the provisos to
        # §111A(1), §112(1)(a)(ii) and §112A(2) fix no order between the three,
        # and this engine takes the highest rate first because that is most
        # beneficial. A reader is entitled to check that, which they cannot do
        # from a total.
        "capital_gains": {
            "lines": result.capital_gains_lines,
            "tax_paise": result.capital_gains_tax_paise,
            "basic_exemption_absorbed_paise": result.basic_exemption_absorbed_paise,
            "basic_exemption_absorption": result.basic_exemption_absorption,
        },
        # §10 income, echoed rather than acted on. It does not enter total
        # income and the tax is right without it — but the field is on the
        # request, the client Tax Computation tab renders an input for it, and
        # until now `compute()` never read it, so a CA typed a figure that
        # changed nothing and nothing said so. Reported here so the screen can
        # say "received, not taxable" instead of silently discarding it.
        "exempt_income": {
            "reported_paise": result.exempt_income_reported_paise,
            "note": "Section 10 income is reported (Schedule EI) and is not "
                    "part of total income, so it does not change the tax.",
        },
        # A start-up's shares: the two figures for the tax on them and the last day it can be paid (POST-B-127). {} where there are none.
        "startup_esop": startup_esop.share_of_the_tax(engine_req, result, itr_engine.compute),
        "payable": {
            "startup_esop_tax_deferred_paise": result.startup_esop_tax_deferred_paise,
            "startup_esop_tax_due_now_paise": result.startup_esop_tax_due_now_paise,
            "relief_90_90a_paise": result.relief_90_90a_paise,
            "relief_91_paise": result.relief_91_paise,
            "tds_and_advance_paise": result.tds_and_advance_paise,
            "net_payable_paise": result.net_payable_paise,
            "is_refund": result.net_payable_paise < 0,
            # s.288B (s.516 of the 2025 Act): the same of the one figure that is paid or refunded.
            "rounding_paise": result.net_payable_rounding_paise,
            "rounding_note": rounding.note(result.net_payable_paise - result.net_payable_rounding_paise, result.net_payable_paise,
                                           rounding.SECTION_AMOUNT_PAYABLE, result.fy),
        },
        # A loss of the YEAR ITSELF against the other heads (s.71): where it
        # went, and what is left of it.
        "current_year": {
            "set_off_paise": result.current_year_set_off_paise,
            "lines": result.current_year_set_off,
        },
        # What the brought-forward losses actually relieved, and the working
        # behind it: which section reached which head, and what is carried
        # forward still. A total with no breakdown is not checkable, and a
        # loss the statute would not let through has to be visibly NOT set off
        # rather than quietly absent.
        "brought_forward": {
            "set_off_paise": result.brought_forward_set_off_paise,
            "lines": result.brought_forward_set_off,
            # Each loss whose offered figure the record changed, and why (POST-A-073). Empty when every figure was as sent.
            "offered_from_record": loss_notes,
        },
        "warnings": result.warnings,
        "validation_errors": result.validation_errors,
        # THE REQUEST AS COMPUTED, kept with the answer (POST-A-068). The computation screen saves this whole answer as the snapshot, so
        # a snapshot now carries the inputs the CA typed and the choices they made, and the filing season's bulk re-run
        # (`services/filing_season_service`) can compute the same inputs again at today's rates and records without asking for them
        # twice. A snapshot saved before this key existed has no inputs, and the bulk run says so for it and re-runs nothing.
        "inputs": req.model_dump(mode="json"),
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        "ca_review_required": True,
    }, req.fy)


def supported_financial_years(*, current_user: dict):
    """The financial years this build can actually compute.

    THE DEAD-CONTROL RULE, applied to a dropdown.
        statutory_rates.rates_for() falls back to the latest verified year for
        any FY not in its registry. That is right for a FUTURE year — the
        Finance Act has not been passed, so carrying the last known rates
        forward and flagging them is the honest answer. It is wrong for a PAST
        year, whose rates are settled, published and different: FY 2023-24 has
        its own new-regime slabs, its own ₹7,00,000 §87A threshold and its own
        pre-Budget-2024 capital gains rates.

        The tax workspace's picker offered three years and the registry held
        two of them, so two of the three silently computed at the wrong year's
        rates with nothing on screen to say so. A screen must not offer a year
        the engine cannot compute; only the server knows which those are.
    """
    from domain.income_tax import computable_years as cy
    from domain.compliance import dates_in_force
    # A year is offered only when EVERY registry the computation reads holds it (POST-A-721): one held by the slab registry and
    # not by the entity or minimum-tax one would compute partly at another year's rates.
    years = cy.computable_years()
    fy_now = current_fy()
    return {
        "financial_years": [
            # `capital_gains_split_on`: the day inside the year on which its capital-gains rates changed (FY 2024-25:
            # 2024-07-23), so the screen asks how much of each gain arose before it. None for every other year.
            # `default_regime`: the one a person is on who chose nothing, which was the old one before FY 2023-24.
            {"fy": fy, "verified": cy.is_verified(fy), "capital_gains_split_on": cy.capital_gains_split_on(fy),
             "default_regime": cy.default_regime(fy)}
            for fy in years
        ],
        "current_fy": fy_now,
        # THE INSTALMENT CALENDAR FOR THE YEAR THIS RESPONSE ALREADY NAMES
        # (IT-33). The Income Tax hub carried four hardcoded strings — "15 Jun
        # 2025" through "15 Mar 2026" — under a heading that also hardcoded
        # "FY 2025-26", so on any date in FY 2026-27 the first panel of the
        # module showed four elapsed instalments for the wrong year. §211's
        # dates are derived by `compliance_engine.advance_tax_due_dates` and
        # always were; nothing called it from here.
        #
        # Served beside `current_fy` rather than from a new endpoint, and from
        # the SERVER rather than computed in the browser from `new Date()`:
        # `current_fy` is IST (core.ist_clock), and a browser in another zone
        # flips the financial year on 31 March.
        # The dates in force, a recorded extension included (POST-A-624).
        "current_fy_advance_tax": dates_in_force.advance_tax_due_dates(int(fy_now[:4]) + 1),
    }


def resolve_assessee_kind(*, entity_type: str, current_user: dict, society_kind: Optional[Literal["cooperative", "charitable"]] = None):
    """Which assessee a client's entity type makes them, and why not.

    THE SAME RULE AS /financial-years, applied to a form rather than a dropdown.
    A screen has to know BEFORE it computes whether to offer a §115BAC new/old
    election or a §115BAA/§115BAB one, and whether to ask for book profit —
    and that answer is statutory (a PROPRIETORSHIP is an individual; a society
    is one of two and is refused until it is said which). CLAUDE.md keeps
    statutory rules in apps/api, so the screen asks rather than deciding.

    A refusal comes back as `kind: null` with the sentence, so the screen can
    say WHAT is missing instead of offering a computation that will 422.

    `implies_business_income` answers a SECOND statutory question the same
    call is needed for: a Proprietorship, Partnership or LLP carries business
    income by construction, which `kind` alone cannot say (a Proprietorship
    and a purely salaried Individual are both "individual"). Serving it here
    keeps that judgment out of the screen, which otherwise has no way to ask
    it without re-deriving the entity-type mapping itself.
    """
    kind, refusal = assessee_kind_for_entity_type(entity_type, society_kind)
    return {
        "entity_type": entity_type,
        "kind": kind,
        "is_entity": kind is not None and _is_entity_kind(kind),
        "implies_business_income": implies_business_income(entity_type),
        # The ITR form a NEW filing starts on, SERVED so the filing screen holds
        # a fallback and not the rule — the Schedule III caption shape.
        # `assessee.DEFAULT_ITR_FORM` is the authority; null where the entity
        # type was refused.
        "default_itr_form": DEFAULT_ITR_FORM.get(kind) if kind else None,
        # An AOP or a BOI is charged under §167B on facts about its members the
        # computation asks for (`aop_shares_determinate`,
        # `aop_any_member_over_exemption`). Served so the screen offers those
        # two questions only to the assessee they are asked of.
        "asks_about_members": is_aop_or_boi(kind),
        # Which society this is, asked of a client recorded as one, and what the
        # deed says, asked of a trust (POST-C-104). The choices are the server's.
        "society_kinds": ([{"key": k, "label": label} for k, (label, _k) in SOCIETY_KINDS.items()]
                          if normalise_entity_type(entity_type) == "society" else []),
        "asks_about_trust": ({"natures": [{"key": k, "label": v} for k, v in trust_basis.NATURES.items()],
                              "exceptions": [{"key": k, "label": v} for k, v in trust_basis.EXCEPTIONS.items()]} if kind == "trust" else None),
        # The reliefs on the slab path this assessee does NOT get, by key, so
        # the screen hides the boxes the compute call would refuse. Empty for an
        # individual (who gets all of them) and for a firm, an LLP and a company,
        # whose own branch already refuses an individual's inputs by name.
        "unavailable_reliefs": unavailable_for(kind) if kind in SLAB_KINDS else [],
        # What to tell the CA before anything is computed. Null for an assessee
        # whose basis needs no note.
        "basis_note": BASIS_NOTE.get(kind) if kind else None,
        "refusal": refusal,
    }
