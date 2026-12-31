"""Presumptive income of a business, a profession and a goods carriage (IT Act ss.44AD, 44ADA and 44AE)."""

from __future__ import annotations


from typing import Optional
from domain.income_tax.presumptive import compute_44ad, compute_44ada, compute_44ae, GoodsCarriage, PartnerPayment
from models.income_tax_requests import Compute44ADARequest, Compute44ADRequest, Compute44AERequest
from services.income_tax import return_working


def _presumptive_payload(r, fy: Optional[str]) -> dict:
    from domain.income_tax.presumptive import limits_for, limits_gap
    gap = limits_gap(fy)
    return {
        "section": r.section,
        # The year whose limits were USED, and whether they are the year
        # asked's own (POST-A-732): for a year not held they are not.
        "fy": limits_for(fy).fy,
        "rates_verified": gap is None,
        "rate_gap": gap,
        "eligible": r.eligible,
        "presumptive_income_paise": r.presumptive_income_paise,
        "declared_income_paise": r.declared_income_paise,
        # The declared figure less a firm's partners' salary and interest: what the return takes as the business income.
        "partners_deduction_paise": r.partners_deduction_paise,
        "business_income_paise": r.business_income_paise,
        "turnover_limit_paise": r.turnover_limit_paise,
        "enhanced_limit_applied": r.enhanced_limit_applied,
        "reasons": list(r.reasons),
        "workings": list(r.workings),
    }


def compute_presumptive_44ad(*, req: Compute44ADRequest, current_user: dict):
    """§44AD — presumptive income of an eligible business. Persists nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return return_working._about_year(_presumptive_payload(compute_44ad(
        assessee_kind=req.assessee_kind,
        is_resident=req.is_resident,
        turnover_paise=req.turnover_paise,
        digital_turnover_paise=req.digital_turnover_paise,
        cash_receipts_paise=req.cash_receipts_paise,
        declared_income_paise=req.declared_income_paise,
        fy=req.fy,
    ), req.fy), req.fy)


def compute_presumptive_44ada(*, req: Compute44ADARequest, current_user: dict):
    """§44ADA — presumptive income of a specified profession. Persists nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return return_working._about_year(_presumptive_payload(compute_44ada(
        assessee_kind=req.assessee_kind,
        is_resident=req.is_resident,
        gross_receipts_paise=req.gross_receipts_paise,
        cash_receipts_paise=req.cash_receipts_paise,
        declared_income_paise=req.declared_income_paise,
        fy=req.fy,
    ), req.fy), req.fy)


def compute_presumptive_44ae(*, req: Compute44AERequest, current_user: dict):
    """§44AE — presumptive income from goods carriages. Persists nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return return_working._about_year(_presumptive_payload(compute_44ae(
        vehicles=[GoodsCarriage(gross_vehicle_weight_kg=v.gross_vehicle_weight_kg,
                                months_owned=v.months_owned)
                  for v in req.vehicles],
        declared_income_paise=req.declared_income_paise,
        most_owned_at_once=req.most_owned_at_once,
        partners=[PartnerPayment(**p.model_dump()) for p in req.partners],
        book_profit_paise=req.book_profit_paise,
        fy=req.fy,
    ), req.fy), req.fy)
