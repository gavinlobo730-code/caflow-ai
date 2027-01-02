"""Income tax routes. IT Act 1961 to AY 2026-27; the Income-tax Act 2025 from tax year 2026-27.

Each route reads the request, asks who may (`rbac`), calls `services/income_tax/` and wraps the answer. Nothing is worked out here and no table is
read here (POST-A-039); `services/income_tax/__init__.py` says which module holds what.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""

from __future__ import annotations


from fastapi import APIRouter, Depends, Query
from typing import Annotated, Literal, Optional
from models.answers import answers
from models.common import api_response
from models.depreciation_answers import RecordedAssetBlock
from models.gains_answers import RegisteredGain
from services.audit_service import audited
from core.permissions import rbac
from models.fy import FYLabel, OptionalFYLabel
from models.income_tax_requests import (
    BookToTaxBridgeRequest, CapitalGainSellingCostIn, Clause40ConcernIn, Clause40LedgerIn, Compute44ADARequest, Compute44ADRequest, Compute44AERequest,
    ComputeAdvanceTaxRequest, ComputeCapitalGainsRequest, ComputeITRRequest, ComputeSection234ABRequest, CreateCapitalGainsRequest,
    EarlierDisallowanceIn, Form3cdManualClauses, RegimeElectionIn, ReinvestmentIn, SaveAdvanceTaxRequest, Section32BlockIn, Section32BlockRemainsIn, Section32BlockRowIn, Section32BlockSellingCostIn,
    Section32BusinessIn, SelfAssessmentChallanIn,
)
from services.income_tax import (
    advance_tax_desk, audit_and_regime, depreciation_desk, gains_register, late_interest_desk, other_deductions, own_tax_challans,
    presumptive_desk, return_working, tax_audit_desk,
)
router = APIRouter(prefix="/api/income-tax", tags=["income-tax"])


@router.post("/compute")
def compute_itr(req: ComputeITRRequest, current_user: dict = Depends(rbac("income_tax", "compute"))):
    """Compute ITR tax liability from income and deduction inputs. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal Returns full computation
    working, deduction breakdown, and net payable/refund."""
    return return_working.compute_itr(req=req, current_user=current_user)


@router.get("/financial-years")
def supported_financial_years(current_user: dict = Depends(rbac("income_tax", "read"))):
    """The financial years this build can actually compute."""
    return api_response(True, return_working.supported_financial_years(current_user=current_user))


@router.get("/assessee-kind")
def resolve_assessee_kind(
    entity_type: str = Query(..., description="The raw clients.entity_type value"),
    current_user: dict = Depends(rbac("income_tax", "read")),
    society_kind: Annotated[Optional[Literal["cooperative", "charitable"]], Query(description="Which of the two a society is")] = None,
):
    """Which assessee a client's entity type makes them, and why not."""
    return api_response(True, return_working.resolve_assessee_kind(entity_type=entity_type, current_user=current_user, society_kind=society_kind))


@router.get("/tax-audit/applicability")
def tax_audit_applicability(
    nature: str = Query(..., description="business | profession — the ACTIVITY, never inferred from the amount"),
    turnover_paise: int = Query(..., ge=0, description="Sales/turnover for a business, gross receipts for a profession"),
    financial_year: Annotated[OptionalFYLabel, Query()] = None,
    cash_receipts_paise: Optional[int] = Query(None, ge=0),
    cash_payments_paise: Optional[int] = Query(None, ge=0),
    total_payments_paise: Optional[int] = Query(None, ge=0),
    is_company: bool = Query(False),
    declares_presumptive: Optional[bool] = Query(
        None, description="Whether profits are declared on the presumptive basis (s.44AD(1)/s.44ADA(1); from FY 2026-27 "
                          "s.58(2)/s.61(2) of the 2025 Act). Omit when not known: the answer then says what it would change"),
    presumptive_regime: Optional[Literal["44AD", "44ADA", "44AE", "44BB", "44BBB"]] = Query(
        None, description="The presumptive regime the person is under, by the 1961 Act's section (POST-A-611)"),
    claims_lower: Optional[bool] = Query(None, description="Whether profits are claimed below the deemed figure"),
    income_exceeds_exemption: Optional[bool] = Query(
        None, description="Whether total income exceeds the maximum amount not chargeable to tax"),
    opted_out_within_five_years: Optional[bool] = Query(
        None, description="Whether s.44AD(4) (s.58(7) of the 2025 Act) applies: the scheme left within five years"),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """Whether §44AB requires a tax audit, on the facts stated."""
    return audit_and_regime.tax_audit_applicability(nature=nature, turnover_paise=turnover_paise, financial_year=financial_year,
                                                    cash_receipts_paise=cash_receipts_paise, cash_payments_paise=cash_payments_paise,
                                                    total_payments_paise=total_payments_paise, is_company=is_company,
                                                    declares_presumptive=declares_presumptive, presumptive_regime=presumptive_regime,
                                                    claims_lower=claims_lower, income_exceeds_exemption=income_exceeds_exemption,
                                                    opted_out_within_five_years=opted_out_within_five_years, current_user=current_user)


@router.get("/regime-election")
def regime_election(
    wants_old_regime: bool = Query(..., description="What the client wants for this year"),
    has_business_income: bool = Query(..., description="THE FACT THE WHOLE RULE TURNS ON — §115BAC(6) has two clauses, not one rule with variations"),
    *,
    financial_year: Annotated[FYLabel, Query()],
    form_10iea_filed_on: Optional[str] = Query(None, description="The date it was ACTUALLY filed (YYYY-MM-DD); omit if it has not been"),
    is_audit: bool = Query(False),
    has_transfer_pricing_report: bool = Query(False),
    business_income_ceased: bool = Query(False, description="§115BAC(6)(i)'s escape — clause (ii) becomes available instead"),
    prior: list[str] = Query(default_factory=list, description="An earlier year's election as FY:action, e.g. 2024-25:opted_out or 2025-26:withdrew. Repeat the parameter. Ignored where client_id is given."),
    client_id: Optional[str] = Query(None, description="Read this client's recorded years instead of `prior`, and serve them for the screen"),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """Which regime applies, and what the CA must do to get there."""
    return audit_and_regime.regime_election(wants_old_regime=wants_old_regime, has_business_income=has_business_income, financial_year=financial_year,
                                            form_10iea_filed_on=form_10iea_filed_on, is_audit=is_audit,
                                            has_transfer_pricing_report=has_transfer_pricing_report, business_income_ceased=business_income_ceased,
                                            prior=prior, client_id=client_id, current_user=current_user)


@router.put("/regime-election")
def record_regime_election(req: RegimeElectionIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Record what a client did about the regime option in one year (s.115BAC(6); s.202(4) of the 2025 Act)."""
    return api_response(True, audit_and_regime.record_regime_election(req=req, current_user=current_user))


@router.delete("/regime-election")
def remove_regime_election(client_id: str, financial_year: Annotated[FYLabel, Query()],
                           current_user: dict = Depends(rbac("income_tax", "write"))):
    """Take one year off a client's record of the option."""
    return api_response(True, audit_and_regime.remove_regime_election(client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.get("/capital-gains/cii-table")
def get_cii_table(current_user: dict = Depends(rbac("income_tax", "read"))):
    """Cost Inflation Index table, Section 48 2nd proviso — the single source of truth the frontend's reference display reads, instead of keeping its own
    hardcoded copy (which would silently drift from the one domain/income_tax/capital_gains_engine.py actually computes with)."""
    return api_response(True, gains_register.get_cii_table(current_user=current_user))


@router.post("/capital-gains/compute")
def compute_capital_gains_endpoint(
    req: ComputeCapitalGainsRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Stateless capital-gains estimator — does not persist anything. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return gains_register.compute_capital_gains_endpoint(req=req, current_user=current_user)


@router.get("/capital-gains")
def list_capital_gains(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    return api_response(True, gains_register.list_capital_gains(client_id=client_id, current_user=current_user))


@router.post("/capital-gains")
def create_capital_gains(
    req: CreateCapitalGainsRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Computes AND persists a capital-gains register entry — the gain classification, indexed cost, and applicable tax rate are computed here, server-side,
    not trusted from the client. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return api_response(True, gains_register.create_capital_gains(req=req, current_user=current_user))


@router.put("/capital-gains/{record_id}/selling-cost", responses=answers(RegisteredGain))
@audited("capital_gain", "update")
def record_the_cost_of_selling(
    record_id: str,
    req: CapitalGainSellingCostIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record, or take back, what selling the asset of one entry cost (s.48(i))."""
    return api_response(True, gains_register.record_the_cost_of_selling(record_id=record_id, req=req, current_user=current_user))


@router.delete("/capital-gains/{record_id}")
def delete_capital_gains(
    record_id: str,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    return api_response(True, gains_register.delete_capital_gains(record_id=record_id, current_user=current_user))


@router.get("/capital-gains/sections")
def get_reinvestment_sections(
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The four sections and what each one reaches — served so the screen has no second copy of the vocabulary to drift from."""
    return api_response(True, gains_register.get_reinvestment_sections(current_user=current_user))


@router.get("/capital-gains/{record_id}/exemption")
def get_capital_gain_exemption(
    record_id: str,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """What s.54 / 54B / 54EC / 54F exempt on this transfer, claim by claim."""
    return gains_register.get_capital_gain_exemption(record_id=record_id, current_user=current_user)


@router.post("/capital-gains/{record_id}/reinvestments")
@audited("capital_gain_reinvestment", "create")
def add_capital_gain_reinvestment(
    record_id: str,
    req: ReinvestmentIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record a claim against one register entry."""
    return api_response(True, gains_register.add_capital_gain_reinvestment(record_id=record_id, req=req, current_user=current_user))


@router.delete("/capital-gains/{record_id}/reinvestments/{claim_id}")
@audited("capital_gain_reinvestment", "delete")
def delete_capital_gain_reinvestment(
    record_id: str,
    claim_id: str,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    return api_response(True, gains_register.delete_capital_gain_reinvestment(record_id=record_id, claim_id=claim_id, current_user=current_user))


@router.post("/advance-tax/compute")
def compute_advance_tax_interest(
    req: ComputeAdvanceTaxRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Stateless Section 234C interest estimator — does not persist anything."""
    return advance_tax_desk.compute_advance_tax_interest(req=req, current_user=current_user)


@router.get("/advance-tax/unforeseen-income")
def advance_tax_unforeseen_income(
    client_id: str = Query(...),
    *,
    fy: Annotated[FYLabel, Query()],
    total_income_paise: Annotated[Optional[int], Query(ge=0)] = None,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The capital gains register's transfers in this financial year, offered as candidates for §234C(1)'s proviso (IT-21)."""
    return advance_tax_desk.advance_tax_unforeseen_income(client_id=client_id, fy=fy, total_income_paise=total_income_paise,
                                                          current_user=current_user)


@router.post("/interest/234ab")
def compute_234ab_interest(
    req: ComputeSection234ABRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Stateless §234A and §234B interest — persists nothing. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return late_interest_desk.compute_234ab_interest(req=req, current_user=current_user)


@router.post("/presumptive/44ad")
def compute_presumptive_44ad(
    req: Compute44ADRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """§44AD — presumptive income of an eligible business."""
    return presumptive_desk.compute_presumptive_44ad(req=req, current_user=current_user)


@router.post("/presumptive/44ada")
def compute_presumptive_44ada(
    req: Compute44ADARequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """§44ADA — presumptive income of a specified profession."""
    return presumptive_desk.compute_presumptive_44ada(req=req, current_user=current_user)


@router.post("/presumptive/44ae")
def compute_presumptive_44ae(
    req: Compute44AERequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """§44AE — presumptive income from goods carriages."""
    return presumptive_desk.compute_presumptive_44ae(req=req, current_user=current_user)


# ── "This figure goes in this field" (IT-17) ─────────────────────────────────

@router.get("/advance-tax")
def list_advance_tax(
    client_id: str = Query(...),
    *,
    fy: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    return api_response(True, advance_tax_desk.list_advance_tax(client_id=client_id, fy=fy, current_user=current_user))


@router.post("/advance-tax")
def save_advance_tax(
    req: SaveAdvanceTaxRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Persists the recorded payment facts (paid amount/date/challan) for each instalment, with the CA's estimate and the tax deducted at source and relief
    it is measured net of — due_date and required_percent are always derived server-side from the FY's advance-tax schedule, never trusted from the
    client."""
    return api_response(True, advance_tax_desk.save_advance_tax(req=req, current_user=current_user))


@router.get("/self-assessment")
def list_self_assessment_challans(
    client_id: str = Query(...),
    *,
    fy: Annotated[FYLabel, Query()],
    #: The dues, if the caller has them. All three OPTIONAL and their absence
    #: is NAMED rather than defaulted: a CA records a challan before the
    #: computation is finished, and appropriating against a liability nobody
    #: has computed would invent an outstanding figure. The interest is the
    #: Advance Tax screen's §234A/B/C working — it is not re-derived here, see
    #: `self_assessment.INTEREST_IS_NOT_DERIVED_HERE`.
    tax_due_paise: Optional[int] = Query(default=None, ge=0),
    interest_due_paise: Optional[int] = Query(default=None, ge=0),
    fee_due_paise: Optional[int] = Query(default=None, ge=0),
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """Every §140A challan for one client-year, and how the total lands."""
    return own_tax_challans.list_self_assessment_challans(client_id=client_id, fy=fy, tax_due_paise=tax_due_paise,
                                                          interest_due_paise=interest_due_paise, fee_due_paise=fee_due_paise,
                                                          current_user=current_user)


@router.post("/self-assessment")
@audited("self_assessment_challan", "create")
def create_self_assessment_challan(
    req: SelfAssessmentChallanIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record a Challan 280 against a client-year."""
    return api_response(True, own_tax_challans.create_self_assessment_challan(req=req, current_user=current_user))


@router.delete("/self-assessment/{challan_id}")
@audited("self_assessment_challan", "delete")
def delete_self_assessment_challan(
    challan_id: str,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Remove a challan recorded in error."""
    return api_response(True, own_tax_challans.delete_self_assessment_challan(challan_id=challan_id, current_user=current_user))


@router.put("/section-32/blocks/row")
@audited("section_32_block", "update")
def set_section_32_block_row(
    req: Section32BlockRowIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record, or take back, the row of the return a block is declared on (migration 552, POST-A-070)."""
    return api_response(True, depreciation_desk.set_section_32_block_row(req=req, current_user=current_user))


@router.put("/section-32/blocks/remains", responses=answers(RecordedAssetBlock))
@audited("section_32_block", "update")
def set_section_32_block_remains(
    req: Section32BlockRemainsIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record, or take back, whether any asset of a block remains at the year end, where one was sold in it (s.50)."""
    return api_response(True, depreciation_desk.set_section_32_block_remains(req=req, current_user=current_user))


@router.put("/section-32/blocks/selling-cost", responses=answers(RecordedAssetBlock))
@audited("section_32_block", "update")
def set_section_32_block_selling_cost(
    req: Section32BlockSellingCostIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record, or take back, what selling the assets that left a block this year cost (s.50(1)(i))."""
    return api_response(True, depreciation_desk.set_section_32_block_selling_cost(req=req, current_user=current_user))


@router.get("/section-32/appendix-i")
def section_32_appendix_i(current_user: dict = Depends(rbac("income_tax", "read"))):
    """Appendix I's common blocks with their item and rate (POST-A-634), offered to the block register as a choice that fills a new block's name and rate,
    which the CA confirms."""
    return api_response(True, depreciation_desk.section_32_appendix_i(current_user=current_user))


@router.get("/section-32/itr-rows")
def section_32_itr_rows(
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The rows of the return's depreciation schedules a block can be declared on, and the rate each implies."""
    return api_response(True, depreciation_desk.section_32_itr_rows(current_user=current_user))


@router.get("/section-80jjaa")
def section_80jjaa_working(
    client_id: str,
    financial_year: Annotated[FYLabel, Query(description="YYYY-YY: the year whose return claims the deduction")],
    audit_section_applies: Optional[bool] = None,
    gross_total_income_includes_business_profits: Optional[bool] = None,
    formed_by_splitting_or_reconstruction: Optional[bool] = None,
    revival_saved_by_the_act: Optional[bool] = None,
    acquired_by_transfer_or_reorganisation: Optional[bool] = None,
    report_furnished_by_specified_date: Optional[bool] = None,
    apparel_footwear_leather: bool = False,
    first_year_of_new_business: bool = False,
    headcount_confirmed: bool = False,
    employees_on_preceding_year_end: Annotated[Optional[int], Query(ge=0)] = None,
    employees_on_year_end: Annotated[Optional[int], Query(ge=0)] = None,
    eps_confirmed: bool = False,
    government_pays_entire_eps: Optional[str] = None,
    payments_confirmed: bool = False,
    paid_otherwise: Optional[str] = None,
    stated_costs: Optional[str] = None,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """The deduction for additional employee cost: s.80JJAA of the 1961 Act, s.146 of the 2025 Act (POST-A-610)."""
    return other_deductions.section_80jjaa_working(client_id=client_id, financial_year=financial_year, audit_section_applies=audit_section_applies,
                                                   gross_total_income_includes_business_profits=gross_total_income_includes_business_profits,
                                                   formed_by_splitting_or_reconstruction=formed_by_splitting_or_reconstruction,
                                                   revival_saved_by_the_act=revival_saved_by_the_act,
                                                   acquired_by_transfer_or_reorganisation=acquired_by_transfer_or_reorganisation,
                                                   report_furnished_by_specified_date=report_furnished_by_specified_date,
                                                   apparel_footwear_leather=apparel_footwear_leather,
                                                   first_year_of_new_business=first_year_of_new_business, headcount_confirmed=headcount_confirmed,
                                                   employees_on_preceding_year_end=employees_on_preceding_year_end,
                                                   employees_on_year_end=employees_on_year_end, eps_confirmed=eps_confirmed,
                                                   government_pays_entire_eps=government_pays_entire_eps, payments_confirmed=payments_confirmed,
                                                   paid_otherwise=paid_otherwise, stated_costs=stated_costs, current_user=current_user)


#: The Bank Rate after the day the RBI's notices were last read here (`msmed_interest.BANK_RATE_CHECKED_ON`), which the CA looks up (POST-A-998).
BankRateSince = Annotated[Optional[int], Query(ge=0, le=5000, description=(
    "RBI Bank Rate in basis points since the day the RBI's notices were last read here. MSMED s.16 interest on a monthly rest after that "
    "day waits for it."))]


@router.get("/msme-43bh")
def msme_section_43bh(
    client_id: str,
    fy: Annotated[FYLabel, Query(description="YYYY-YY, e.g. 2025-26")],
    bank_rate_bps: Annotated[Optional[int], Query(
        ge=0, le=5000,
        description="RBI Bank Rate over the delay, in basis points (675 = 6.75%). "
                    "MSMED §16 charges THREE TIMES this. Omit it and each monthly "
                    "rest takes the rate in the RBI's own notices on its last day.",
    )] = None,
    bank_rate_since_bps: BankRateSince = None,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """What §43B(h) adds back this year, and what it releases — DERIVED (PUR-15)."""
    return other_deductions.msme_section_43bh(client_id=client_id, fy=fy, bank_rate_bps=bank_rate_bps, bank_rate_since_bps=bank_rate_since_bps,
                                              current_user=current_user)


@router.put("/msme-43bh/carried-over")
def state_earlier_disallowance(req: EarlierDisallowanceIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """State what an earlier return disallowed on a bill carried over from the client's old system (POST-B-124). s.43B(h) allows it in the year the bill is
    paid, and no row in these books can show it."""
    return api_response(True, other_deductions.state_earlier_disallowance(req=req, current_user=current_user))


@router.get("/msme-43bh/export")
def msme_section_43bh_export(
    client_id: str,
    fy: Annotated[FYLabel, Query(description="YYYY-YY, e.g. 2025-26")],
    format: Literal["pdf", "xlsx"] = Query("pdf"),
    bank_rate_bps: Annotated[Optional[int], Query(ge=0, le=5000)] = None,
    bank_rate_since_bps: BankRateSince = None,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """The section 43B(h) working as a server-made PDF or spreadsheet (POST-B-171): the same working the screen shows, computed by the same function under
    the same permission, laid out by export_builders and headed by the practice and the client."""
    return other_deductions.msme_section_43bh_export(client_id=client_id, fy=fy, format=format, bank_rate_bps=bank_rate_bps,
                                                     bank_rate_since_bps=bank_rate_since_bps, current_user=current_user)


@router.get("/section-32")
def section_32_depreciation(
    client_id: str,
    fy: Annotated[FYLabel, Query(description="YYYY-YY, e.g. 2025-26")],
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Depreciation allowable under IT Act §32 for one client and one year."""
    return depreciation_desk.section_32_depreciation(client_id=client_id, fy=fy, current_user=current_user)


@router.put("/section-32/blocks")
@audited("section_32_block", "update")
def upsert_section_32_block(
    req: Section32BlockIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record a block's opening written-down value and rate for a year."""
    return api_response(True, depreciation_desk.upsert_section_32_block(req=req, current_user=current_user))


@router.put("/section-32/business")
def set_section_32_1_iia_business(
    req: Section32BusinessIn,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Record whether the client is within §32(1)(iia) (IT-09)."""
    return api_response(True, depreciation_desk.set_section_32_1_iia_business(req=req, current_user=current_user))


@router.post("/book-to-tax-bridge")
def book_to_tax_bridge(
    req: BookToTaxBridgeRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Profit per the accounts, down to taxable income, one named adjustment at a time."""
    return tax_audit_desk.book_to_tax_bridge(req=req, current_user=current_user)


# ── Form 3CD (IT-11) — the statement of particulars annexed to a tax audit ──

@router.get("/form-3cd")
def form_3cd_register(
    client_id: str,
    fy: Annotated[FYLabel, Query(description="YYYY-YY, e.g. 2025-26")],
    nature: Optional[str] = Query(
        None, description="business | profession — needed only to resolve "
                          "clause 8 (§44AB), and never inferred from turnover"),
    bank_rate_bps: Optional[int] = Query(
        None, description="RBI Bank Rate over the delay, for clause 22's "
                          "MSMED §16 interest — omitted, the RBI's own notices "
                          "are used"),
    bank_rate_since_bps: BankRateSince = None,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The 44-clause register: every clause this product can honestly answer, computed from the books, and every other clause named with the reason — or the
    CA's own recorded answer, where one has been saved."""
    return api_response(True, tax_audit_desk.form_3cd_register(client_id=client_id, fy=fy, nature=nature, bank_rate_bps=bank_rate_bps,
                                                               bank_rate_since_bps=bank_rate_since_bps, current_user=current_user))


@router.get("/form-3cd/export")
def form_3cd_working_paper(
    client_id: str,
    fy: Annotated[FYLabel, Query(description="YYYY-YY, e.g. 2025-26")],
    format: Literal["pdf", "xlsx"] = Query("pdf"),
    nature: Optional[str] = Query(None, description="business | profession, as on the register"),
    bank_rate_bps: Optional[int] = Query(None, description="RBI Bank Rate, as on the register"),
    bank_rate_since_bps: BankRateSince = None,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """The register above as a printable working paper (PDF) or a spreadsheet: every clause with its number and heading, the answer and where it came from,
    and the basis of each."""
    return tax_audit_desk.form_3cd_working_paper(client_id=client_id, fy=fy, format=format, nature=nature, bank_rate_bps=bank_rate_bps,
                                                 bank_rate_since_bps=bank_rate_since_bps, current_user=current_user)


@router.get("/form-3cd/clause-40")
def clause_40_setup(client_id: str, current_user: dict = Depends(rbac("income_tax", "read"))):
    """What the CA has recorded for clause 40's ratios: the client's business, and which ledgers are the cost of making goods."""
    return api_response(True, tax_audit_desk.clause_40_setup(client_id=client_id, current_user=current_user))


@router.put("/form-3cd/clause-40")
def record_clause_40_concern(req: Clause40ConcernIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Record what the client's business is for clause 40 (ICAI Guidance Note on Tax Audit, paragraph 78.1)."""
    return api_response(True, tax_audit_desk.record_clause_40_concern(req=req, current_user=current_user))


@router.put("/form-3cd/clause-40/ledger")
def record_clause_40_ledger(req: Clause40LedgerIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Mark one ledger of the client's as a part of the cost of making goods (paragraph 78.6), or take the mark away."""
    return api_response(True, tax_audit_desk.record_clause_40_ledger(req=req, current_user=current_user))


@router.put("/form-3cd")
def save_form_3cd_manual_clauses(
    client_id: str,
    fy: Annotated[FYLabel, Query(description="YYYY-YY, e.g. 2025-26")],
    req: Form3cdManualClauses,
    current_user: dict = Depends(rbac("income_tax", "write")),
):
    """Record the CA's own answers for clauses this product does not derive."""
    return api_response(True, tax_audit_desk.save_form_3cd_manual_clauses(client_id=client_id, fy=fy, req=req, current_user=current_user))
