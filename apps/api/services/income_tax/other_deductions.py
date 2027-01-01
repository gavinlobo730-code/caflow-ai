"""The deduction for new employees (IT Act s.80JJAA; 2025 Act s.146), and what a late payment to a small supplier adds back (s.43B(h))."""

from __future__ import annotations


from fastapi import HTTPException
from fastapi.responses import Response
from typing import Literal, Optional
from services.audit_service import log_event
from core.authz import assert_client_access
from domain.income_tax import act_2025_places
from services import personal_data_access
from models.fy import FYLabel
from core.ist_clock import normalise_fy_label
from core import db_provider
from models.income_tax_requests import EarlierDisallowanceIn
from services.income_tax import return_working, tax_audit_desk

_db = db_provider.service_db


def _ids(text: Optional[str]) -> set[str]:
    return {t.strip() for t in (text or "").split(",") if t.strip()}


def _stated_costs(text: Optional[str]) -> dict[str, int]:
    """'2024-25=1234500,2023-24=0' -> {'2024-25': 1234500, '2023-24': 0}; anything else is a 422 in words."""
    out: dict[str, int] = {}
    for part in (text or "").split(","):
        if not part.strip():
            continue
        year, _, amount = part.partition("=")
        try:
            fy = normalise_fy_label(year.strip())
            paise = int(amount.strip())
        except (ValueError, TypeError) as e:
            raise HTTPException(422, detail=f"A stated cost is written year=paise, as 2024-25=1234500; '{part.strip()}' "
                                            "is not.") from e
        if paise < 0:
            raise HTTPException(422, detail=f"The cost stated for {fy} cannot be below nil.")
        out[fy] = paise
    return out


def section_80jjaa_working(*, client_id: str, financial_year: FYLabel, audit_section_applies: Optional[bool] = None,
                           gross_total_income_includes_business_profits: Optional[bool] = None, formed_by_splitting_or_reconstruction: Optional[bool]
                           = None, revival_saved_by_the_act: Optional[bool] = None, acquired_by_transfer_or_reorganisation: Optional[bool] = None,
                           report_furnished_by_specified_date: Optional[bool] = None, apparel_footwear_leather: bool = False,
                           first_year_of_new_business: bool = False, headcount_confirmed: bool = False, employees_on_preceding_year_end: Optional[int]
                           = None, employees_on_year_end: Optional[int] = None, eps_confirmed: bool = False, government_pays_entire_eps: Optional[str]
                           = None, payments_confirmed: bool = False, paid_otherwise: Optional[str] = None, stated_costs: Optional[str] = None,
                           current_user: dict):
    """The deduction for additional employee cost: s.80JJAA of the 1961 Act, s.146 of the 2025 Act (POST-A-610).

    Thirty per cent of the additional employee cost of the year and of each of the two years before it. The year's cost is
    worked from payroll where the client's payroll is kept here (who joined, their days, each month's emoluments, the
    provident fund, the two year-end headcounts and whether each run was paid through a bank account); the business's facts,
    the Government's EPS contribution and how the bank payments were made are the CA's answers, sent with the request and
    stored nowhere. An earlier year's cost is the CA's figure from that year's accountant's report (`stated_costs`). Every
    point the Act leaves open comes back as two figures in `readings` with neither chosen; a missing answer is a gap and
    gives no deduction. See domain/income_tax/section_80jjaa.py for the sections read.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal. This computes a working; it writes nothing.
    """
    assert_client_access(current_user, client_id)
    stated = _stated_costs(stated_costs)
    db = _db()
    from domain.income_tax import section_80jjaa as s80jjaa
    from services import section_80jjaa_service as svc
    business = s80jjaa.BusinessFacts(
        audit_section_applies=audit_section_applies,
        gross_total_income_includes_business_profits=gross_total_income_includes_business_profits,
        formed_by_splitting_or_reconstruction=formed_by_splitting_or_reconstruction,
        revival_saved_by_the_act=revival_saved_by_the_act,
        acquired_by_transfer_or_reorganisation=acquired_by_transfer_or_reorganisation,
        report_furnished_by_specified_date=report_furnished_by_specified_date,
        apparel_footwear_leather=apparel_footwear_leather)
    answers = svc.YearAnswers(
        first_year_of_new_business=first_year_of_new_business, headcount_confirmed=headcount_confirmed,
        employees_on_preceding_year_end=employees_on_preceding_year_end, employees_on_year_end=employees_on_year_end,
        eps_confirmed=eps_confirmed, government_pays_entire_eps=_ids(government_pays_entire_eps),
        payments_confirmed=payments_confirmed, paid_otherwise=_ids(paid_otherwise))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the section 80JJAA working",
                                route="/api/income-tax/section-80jjaa", client_id=client_id)
    return return_working._about_year(svc.working(
        db, firm_id=current_user.get("firm_id") or "", client_id=client_id, financial_year=financial_year,
        business=business, answers=answers, stated_costs=stated), financial_year)


def msme_section_43bh(*, client_id: str, fy: FYLabel, bank_rate_bps: Optional[int] = None, bank_rate_since_bps: Optional[int] = None,
                      current_user: dict):
    """What §43B(h) adds back this year, and what it releases — DERIVED (PUR-15).

    The Finance Act 2023 inserted clause (h) with effect from AY 2024-25: a sum
    payable to a MICRO or SMALL enterprise beyond the MSMED §15 time limit is
    deductible only in the year it is actually paid. **The first proviso to
    §43B does not reach clause (h)**, so paying before the §139(1) return date
    does not save it — the commonest mistake with this clause, and it is on
    every answer.

    THE LIMIT IS FIFTEEN DAYS unless a written agreement says otherwise
    (MSMED §2(b)), and at most forty-five even then (the proviso to §15).
    Forty-five is the number everybody quotes and it is the exception.

    Read from `purchase_bills`, their payment allocations and
    `vendors.msme_status` — not from a table the CA re-keys. Correct a bill and
    this figure changes with it. A vendor whose MSMED classification is not
    recorded is NAMED, never assumed either way: whether a supplier is micro or
    small is a fact about their Udyam registration that no ledger holds.

    Every live bill is read, not only the year's own — an earlier year's bill
    paid late during this year comes back as a deduction now.

    AND `msmed_interest` IS THE OTHER NUMBER. §43B(h) defers a DEDUCTION; MSMED
    §16 makes the buyer liable to the SUPPLIER for compound interest with
    monthly rests at three times the RBI Bank Rate, which §23 then disallows
    outright — so paying it never releases it, and the two add-backs are
    independent. A working that reports only the deferral reports the smaller
    figure.

    **THE BANK RATE IS READ FROM THE RBI'S OWN NOTICES, AND A TYPED RATE WINS**
    (POST-A-596). `domain/income_tax/msmed_interest.BANK_RATE_HISTORY` holds
    every change since 8 February 2023. Omitted, each monthly rest is charged at
    the rate in force on its last day. A rest after the day the notices were
    last read takes `bank_rate_since_bps`, and the charge waits where none is
    recorded (POST-A-998). The working still names which bills are accruing, from when and
    over how many monthly rests.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal. This
    # computes a working for the tax computation; it writes nothing.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    from services.msme_43bh_service import MSME43BHError, for_financial_year
    try:
        return return_working._about_year(for_financial_year(
            db, current_user["firm_id"], client_id, fy,
            bank_rate_bps=bank_rate_bps, bank_rate_since_bps=bank_rate_since_bps), fy)
    except MSME43BHError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def state_earlier_disallowance(*, req: EarlierDisallowanceIn, current_user: dict):
    """State what an earlier return disallowed on a bill carried over from the client's old system (POST-B-124). s.43B(h) allows it in the
    year the bill is paid, and no row in these books can show it."""
    assert_client_access(current_user, req.client_id)
    from services import msme_43bh_service
    was = msme_43bh_service.record_earlier_disallowance(
        tax_audit_desk._live_db(), firm_id=current_user["firm_id"], client_id=req.client_id, bill_id=req.bill_id, disallowed_paise=req.disallowed_paise)
    log_event(current_user["firm_id"], "purchase_bill", req.bill_id, "update", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data=was, new_data={"disallowed_43b_h_paise": req.disallowed_paise})
    return {"bill_id": req.bill_id, "disallowed_paise": req.disallowed_paise}


def msme_section_43bh_export(*, client_id: str, fy: FYLabel, format: Literal["pdf", "xlsx"], bank_rate_bps: Optional[int] = None,
                             bank_rate_since_bps: Optional[int] = None, current_user: dict):
    """The section 43B(h) working as a server-made PDF or spreadsheet (POST-B-171): the same working the screen shows, computed by the
    same function under the same permission, laid out by export_builders and headed by the practice and the client.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working for the tax computation; it files nothing.
    """
    from domain.reporting import export_builders as B
    from domain.reporting.export_document import ExportRefused
    from services import report_export_service as exports
    assert_client_access(current_user, client_id)
    db = _db()
    from services.msme_43bh_service import MSME43BHError, for_financial_year
    try:
        working = act_2025_places.say(for_financial_year(db, current_user["firm_id"], client_id, fy, bank_rate_bps=bank_rate_bps,
                                                        bank_rate_since_bps=bank_rate_since_bps), fy)
        out = exports.export_built(B.msme_43bh_document(working), format, db=db, firm_id=current_user["firm_id"], client_id=client_id)
    except (MSME43BHError, ExportRefused) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return Response(content=out.content, media_type=out.media_type,
                    headers={"Content-Disposition": f'attachment; filename="{out.filename}"'})
