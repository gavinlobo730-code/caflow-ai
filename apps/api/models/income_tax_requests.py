"""What the income-tax routes are sent."""

from __future__ import annotations

import re as _re
from datetime import date
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal, Optional
from uuid import UUID
from core.ist_clock import ist_today
from domain.income_tax.capital_gains_engine import ASSET_TYPES, REGISTER_ASSET_TYPES, ASSESSEE_TYPES, ASSESSEE_UNSPECIFIED
from domain.income_tax.assessee import AssesseeKind
from domain.income_tax import self_assessment as sa_domain
from domain.income_tax import reinvestment_exemption as rex
from domain.income_tax.loss_set_off import KNOWN_LOSS_TYPES
from models.fy import FYLabel, OptionalAYLabel, OptionalFYLabel
from models.said import fact

_ALL_ASSET_TYPES = set(ASSET_TYPES) | set(REGISTER_ASSET_TYPES)
_BSR_CODE_RE = _re.compile(r"^[0-9]{7}$")


# ── Request models (Pydantic) ─────────────────────────────────────────────────

class S80CInput(BaseModel):
    ppf_paise: int = 0
    elss_paise: int = 0
    lic_paise: int = 0
    nsc_paise: int = 0
    home_loan_principal_paise: int = 0
    tuition_fees_paise: int = 0
    fd_5yr_paise: int = 0
    sukanya_samriddhi_paise: int = 0
    ulip_paise: int = 0
    # THE WAY INTO THE §80CCE CAP FOR EVERYTHING §80C(2) LISTS AND THIS FORM
    # DOES NOT. Deductions80C has carried `other_paise` since it was written
    # (itr_engine.py) and no request model exposed it, so a CA with stamp duty
    # on a house, an §80CCD(1) contribution or a scheduled-bank term deposit
    # had nowhere to put it except `other_deductions_paise` — which is OUTSIDE
    # §80CCE and so escapes the ₹1,50,000 cap altogether. Claimed here it is
    # inside the cap, which is where §80CCE puts it.
    other_paise: int = 0


class S80DInput(BaseModel):
    self_family_premium_paise: int = 0
    self_family_is_senior: bool = fact(False)
    parents_premium_paise: int = 0
    parents_is_senior: bool = fact(False)
    #: A PREVENTIVE HEALTH CHECK-UP is allowed WITHIN the ceiling, not on top
    #: of it — ₹5,000 of the ₹25,000 or ₹50,000. It is also the one part of
    #: §80D that may be paid in cash.
    self_family_preventive_paise: int = 0
    parents_preventive_paise: int = 0
    #: MEDICAL EXPENDITURE on a senior citizen who has no policy (another
    #: person's premium on the same side does not shut it out), against the same
    #: ceiling. The route a CA needs most often — an eighty-year-old parent no
    #: insurer will cover — and there was no field for it, so the spend went
    #: into the unlabelled "other deductions" figure with no cap at all.
    self_family_medical_paise: int = 0
    parents_medical_paise: int = 0


class ChapterVIAInput(BaseModel):
    """§80E, §80EE/§80EEA, §80DD, §80DDB, §80U and §80GG (IT-32).

    Everything here used to be lumped into `other_deductions_paise` — one
    unlabelled figure with no ceiling and no section attribution, which is
    exactly the set of deductions most likely to be questioned.
    `domain/income_tax/chapter_vi_a.py` is the authority for every limit.

    The two DISABILITY facts are booleans rather than a percentage on purpose:
    the Act's test is a CERTIFIED band (40% and 80%), a typed 79 and a typed 80
    differ by ₹50,000 of deduction, and it is the Form 10-IA certificate that
    decides — not a number a form should invite somebody to guess at.
    """
    education_loan_interest_paise: int = 0
    #: Which of §80E's eight assessment years this is. Omitting it is allowed
    #: and NAMED: the deduction runs out and nothing here counts the years.
    education_loan_year: Optional[int] = Field(default=None, ge=1)
    housing_loan_extra_interest_paise: int = 0
    #: §80EE and §80EEA are shut windows keyed on the SANCTION date, which fixes
    #: the section for the life of the loan. Their limits differ by ₹1,00,000,
    #: so an absent date allows NOTHING rather than one being assumed.
    #: an unreadable date is read as not given and allows NOTHING (`_chapter_vi_a_claims`), the direction that cannot over-deduct (POST-A-380: bare on purpose)
    housing_loan_sanctioned_on: Optional[str] = None
    has_disabled_dependant: bool = fact(False)
    dependant_disability_is_severe: bool = fact(False)
    assessee_is_disabled: bool = fact(False)
    assessee_disability_is_severe: bool = fact(False)
    specified_disease_spend_paise: int = 0
    specified_disease_reimbursed_paise: int = 0
    #: The PATIENT's age band sets §80DDB's ceiling, not the assessee's.
    patient_is_senior: bool = fact(False)
    rent_paid_paise: int = 0
    #: §80GG is only for an assessee who receives NO house rent allowance.
    #: Where HRA is received, §10(13A) is the relief and is already computed.
    receives_hra: bool = fact(False)


class Donation80GInput(BaseModel):
    description: str = ""
    amount_paise: int = 0
    deduction_pct: int = fact(100, ge=50, le=100)
    # IT Act §80G's four categories are the PRODUCT of two independent facts
    # about the donee, and this model carried only one of them — so every
    # donation was deducted at its percentage with no ceiling at all.
    #
    # Default True, matching the engine: §80G(4) caps donations in the residual
    # category at 10% of adjusted gross total income, and an unlisted donee IS
    # the residual category. A donee §80G(4) does not name — the PM National
    # Relief Fund and its neighbours — has to be marked, because the direction
    # that guesses wrong here under-claims rather than over-claims.
    subject_to_qualifying_limit: bool = fact(True)
    # §80G(5D) allows a donation over ₹2,000 only where it is paid by a mode
    # other than cash. Tri-state on purpose: None is "the CA did not say", and
    # the engine deducts nothing for it and names it until they do (POST-A-998).
    paid_in_cash: Optional[bool] = None


class HRAInput(BaseModel):
    basic_salary_paise: int = 0
    hra_received_paise: int = 0
    rent_paid_paise: int = 0
    is_metro: bool = fact(False)


class BroughtForwardLossInput(BaseModel):
    """One row of brought_forward_losses, as the screen holds it.

    `amount_paise` is what REMAINS of the loss (remaining_amount_paise), not
    what it originally was — a loss already partly utilised in an earlier year
    can only relieve what is left of it.

    `id` is the stored row's id (POST-A-073). WITH an id the server reads the
    record and offers what the record says THIS YEAR may use, the loss less the
    uses of the OTHER years' returns, whatever `amount_paise` says; the type,
    assessment year and expiry are the record's too, so a request cannot attach
    one loss's use to another's head. WITHOUT an id the loss is a figure the CA
    typed in and is computed as it always was.
    """
    id: Optional[UUID] = None
    loss_type: str
    amount_paise: int = Field(ge=0)
    assessment_year: OptionalAYLabel = None
    expiry_assessment_year: OptionalAYLabel = None
    is_expired: bool = False   # of a loss typed in with no record; a recorded one is read from its record
    source_itr_ack: Optional[str] = None

    @field_validator("loss_type")
    @classmethod
    def a_type_with_a_rule(cls, v: str) -> str:
        t = str(v or "").strip().lower()
        if t not in KNOWN_LOSS_TYPES:
            raise ValueError(
                f"loss_type must be one of {', '.join(sorted(KNOWN_LOSS_TYPES))} "
                f"— the head decides which section reaches the loss.")
        return t


class GainsSetOffIn(BaseModel):
    """How much of a business-head loss goes against each capital gain (s.71(2) says "may", and each gain has its own rate)."""
    stcg_paise: int = Field(default=0, ge=0)
    ltcg_paise: int = Field(default=0, ge=0)
    ltcg_other_paise: int = Field(default=0, ge=0)


class GainsBeforeSplitIn(BaseModel):
    """FY 2024-25 only: how much of each capital gain arose on transfers before 23-07-2024, the day the Finance (No. 2) Act 2024
    changed the rates of ss.111A, 112 and 112A (POST-A-721). Each is part of the gain it names, never more than it."""
    stcg_paise: int = Field(default=0, ge=0)
    ltcg_paise: int = Field(default=0, ge=0)
    ltcg_other_paise: int = Field(default=0, ge=0)


class MatCreditIn(BaseModel):
    """One year's credit carried forward under §115JAA, as on 31-03-2026 (POST-A-637)."""
    amount_paise: int = Field(ge=0)
    #: The last tax year it may be set off in, as the CA's §115JAA working states it.
    last_tax_year: FYLabel


class ComputeITRRequest(BaseModel):
    # WHO IS BEING ASSESSED.
    #
    # `entity_type` is the RAW value off the client record — 'Private Limited',
    # 'LLP', 'Proprietorship'. The screen passes what it read and this endpoint
    # maps it, because the mapping is statutory knowledge and CLAUDE.md keeps
    # that in apps/api: a PROPRIETORSHIP is an individual (the proprietor is
    # assessed, on the slabs, with §87A), and a TRUST or a co-operative SOCIETY
    # is refused because §§11-13/§164 and §80P are not modelled here.
    #
    # `assessee_kind` is the explicit override, for a caller that already knows.
    # When both are absent the assessee is an individual, which is the whole of
    # the previous behaviour — this endpoint computed individual slabs for
    # every client, including the four Private Limited companies on the live
    # book, which owe 22%/25%/30% from the first rupee with no §87A rebate.
    entity_type: Optional[str] = None
    assessee_kind: Optional[str] = None

    # AOP and BOI only — §167B (TDS-INCOME-TAX-16). Whether the members' shares
    # are determinate and known, and, where they are, whether any member's own
    # total income is above the maximum amount not chargeable to tax. Neither is
    # held against a client record (there is no member register and a member's
    # income is on somebody else's return), so they are the CA's answers to THIS
    # computation, and a null is refused for an AOP or a BOI rather than
    # assumed: the two guesses charge the association on the slabs or at the top
    # rate from the first rupee. Ignored for every other assessee.
    aop_shares_determinate: Optional[bool] = None
    aop_any_member_over_exemption: Optional[bool] = None

    # WHAT A SOCIETY AND A TRUST ARE ASKED (POST-C-104), the same way: no client record holds any of it, so each is the CA's answer to THIS
    # computation and an unanswered one is refused with the question. `society_kind` says which of two a society is (a client recorded as
    # "Society" may be either); the trust's four are `trust_basis.resolve`'s; the amounts are the two worksheets' own figures.
    society_kind: Optional[Literal["cooperative", "charitable"]] = None
    trust_nature: Optional[Literal["charitable", "private"]] = None
    trust_in_writing: Optional[bool] = None
    trust_shares_known: Optional[bool] = None
    trust_exception: Optional[Literal["none", "no_other_income", "by_will", "before_1970", "employee_fund", "will_for_dependent"]] = None
    trust_income_paise: int = Field(default=0, ge=0)
    specified_income_115bbi_paise: int = Field(default=0, ge=0)
    anonymous_donations_115bbc_paise: int = Field(default=0, ge=0)
    # A co-operative society's rates: its own three, or the 22% or 15% it chose, with what of its income the 15% does not reach.
    society_regime: Optional[Literal["normal", "115BAD", "115BAE"]] = None   # None: not said, and a society is then refused with the question
    society_other_income_paise: Optional[int] = Field(default=None, ge=0)
    deduction_80p_paise: int = Field(default=0, ge=0)
    # A §115BAB company's income that is not from manufacture (22%, POST-A-962), and whether a company is registered as a charity (POST-A-961).
    company_other_income_paise: Optional[int] = Field(default=None, ge=0)
    company_is_registered_charity: bool = False

    # WAS THIS ASSESSEE RESIDENT IN INDIA THIS YEAR (§6)?
    #
    # Every screen says it (POST-A-998): §87A reaches only "an individual, being a resident", and a NON-resident individual does not get the
    # basic-exemption absorption in the provisos to §111A(1), §112(1)(a)(ii)
    # and §112A(2), and is charged on the whole capital gain.
    #
    # Not read off the client record on purpose — `clients` has no residential
    # status column, and §6 turns on days present in India, which no ledger
    # holds. This is the CA's answer, not a derived one.
    is_resident: bool = fact(True)

    # Company only — §115BAA (22%) and §115BAB (15%) are elections, and their
    # surcharge is a FLAT 10% whatever the income.
    company_regime: Optional[Literal["normal", "115BAA", "115BAB"]] = None   # None: not said, and a company is then refused with the question
    # A §115BAA/§115BAB company that is a business trust's special purpose vehicle (Schedule V Note 2) is surcharged at 25%
    # from FY 2026-27, Sl. No. 9A (POST-A-654). None: not said, and the computation says so.
    special_purpose_vehicle: Optional[bool] = None
    # The 25%/30% test looks at the turnover of a year TWO BACK, never the year
    # being taxed. Absent, the higher rate is used: the concession has to be
    # established rather than assumed.
    turnover_in_reference_year_paise: Optional[int] = None
    # §115JB book profit (a company) or §115JC's adjusted total income (a firm
    # or LLP). Book profit is the Companies Act profit as adjusted by
    # Explanation 1 to §115JB(2) — NOT taxable income, which is why it cannot
    # be derived and has to be supplied.
    book_profit_paise: Optional[int] = None
    # §115JC applies only where a §10AA, §35AD or Chapter VI-A Part C deduction
    # has been CLAIMED — a taxpayer who claimed none is outside Chapter XII-BA
    # entirely, not merely below a threshold.
    claimed_specified_deduction: bool = False
    # For the fifteen-year expiry of the MAT/AMT credit (§115JAA, §115JD).
    assessment_year_end: Optional[int] = None
    # Credit carried forward under §115JAA as on 31-03-2026, each with the last tax year it may be set off in, as the
    # CA's working states it (POST-A-637). Set off from tax year 2026-27 by s. 206(3) or (4) of the 2025 Act.
    mat_credit_brought_forward: list[MatCreditIn] = []

    # THE CLIENT BEING COMPUTED, needed only to name a brought-forward loss by its record (POST-A-073): a record is accepted only if it is
    # THIS client's, so a stale tab or a hand-made request cannot take another client's relief into this computation. Everything else on
    # this request is stateless and ignores it.
    client_id: Optional[str] = None

    # Financial year the statutory rates should be resolved for, e.g.
    # "2025-26". Omit to default to today's FY. See domain/income_tax/
    # statutory_rates.py — the response's rates_verified flag tells the
    # caller whether this FY's numbers are confirmed against a Finance Act
    # or carried forward pending verification.
    fy: OptionalFYLabel = None

    # Income heads (all paise)
    gross_salary_paise: int = 0
    other_income_paise: int = 0
    #: The dividend inside other income (POST-A-860). Leave it out where it is not known; nil is an answer.
    dividend_income_paise: Optional[int] = Field(default=None, ge=0)
    house_property_income_paise: int = 0
    business_income_paise: int = 0
    # Add-backs accepted in the computation workspace (§40A(3), §43B, ...).
    # A disallowance increases taxable business income.
    disallowances_paise: int = 0
    capital_gains_stcg_paise: int = 0
    capital_gains_ltcg_paise: int = 0
    capital_gains_ltcg_other_paise: int = 0
    # The part of each gain above that arose on transfers before the year's capital-gains split day. Asked only of a year that
    # has one (GET /financial-years names it); None is "not stated", and a gain of such a year is then refused.
    capital_gains_before_split: Optional[GainsBeforeSplitIn] = None
    exempt_income_paise: int = 0

    # Regime
    use_new_regime: bool = fact(True)
    is_senior_citizen: bool = fact(False)
    is_very_senior_citizen: bool = fact(False)

    # Deductions
    s80c: S80CInput = Field(default_factory=S80CInput)
    nps_80ccd1b_paise: int = 0
    # Section 80CCD(2) — employer NPS contribution, available under both
    # regimes (see itr_engine.py's LIMIT_80CCD2_* constants for the
    # government/other cap split and its verification status).
    employer_nps_80ccd2_paise: int = 0
    is_government_employee: bool = fact(False)
    salary_for_80ccd2_paise: Optional[int] = None
    s80d: S80DInput = Field(default_factory=S80DInput)
    chapter_vi_a: ChapterVIAInput = Field(default_factory=ChapterVIAInput)
    donations_80g: list[Donation80GInput] = Field(default_factory=list)
    savings_interest_80tta_paise: int = 0
    hra: HRAInput = Field(default_factory=HRAInput)
    home_loan_interest_24b_paise: int = 0
    other_deductions_paise: int = 0

    # Already paid
    tds_deducted_paise: int = 0
    advance_tax_paid_paise: int = 0
    #: Credit for tax paid abroad: with a country that has a treaty (s.90, s.90A) and with one that has none (s.91). POST-C-103.
    relief_90_90a_paise: int = Field(default=0, ge=0)
    relief_91_paise: int = Field(default=0, ge=0)
    #: Shares an eligible start-up allotted its employee: the part of `gross_salary_paise` they are, the tax on them put off, and an earlier year's now due.
    startup_esop_perquisite_paise: int = Field(default=0, ge=0)
    startup_esop_tax_deferred_paise: int = Field(default=0, ge=0)
    startup_esop_tax_due_now_paise: int = Field(default=0, ge=0)

    # IT-10. Losses carried forward from earlier years, as brought_forward_losses
    # holds them. Passed straight through to the engine, which sets each off only
    # against the head its own section reaches (§72 business, §73 speculation,
    # §71B house property, §74 capital) — see domain/income_tax/loss_set_off.py.
    #
    # The presumptive figure is here for the same reason: the engine has honoured
    # it since IT-01, and no request model carried it, so the §44AD/§44ADA/§44AE
    # branch was unreachable from this endpoint (IT-16).
    brought_forward_losses: list[BroughtForwardLossInput] = Field(default_factory=list)
    losses_against_gains: Optional[GainsSetOffIn] = None
    presumptive_income_paise: Optional[int] = Field(default=None, ge=0)


class RegimeElectionIn(BaseModel):
    """One year of a client's option, as its CA records it. Never written from an employee's intimation to an employer."""
    client_id: str
    financial_year: FYLabel
    action: Literal["opted_out", "withdrew", "none_before"]
    form_10iea_filed_on: Optional[date] = None
    form_10iea_acknowledgement: Optional[str] = Field(default=None, max_length=60)

    @field_validator("form_10iea_acknowledgement")
    @classmethod
    def _trimmed(cls, v: Optional[str]) -> Optional[str]:
        return (v or "").strip() or None


class ImprovementIn(BaseModel):
    """One improvement: §48 indexes it from the year it was made (Explanation (iv)). A year nobody has said is asked for only where the answer turns on it."""
    cost_paise: int = Field(ge=0)
    financial_year: OptionalFYLabel = None


class ComputeCapitalGainsRequest(BaseModel):
    """A fact left out comes back as a question wherever the tax turns on it, and the answer then holds no figure (POST-A-998).

    The asset types that §§111A and 112A charge (`equity`, `equity_shares`, `mutual_funds`) say that securities transaction tax was paid; a listed
    share sold without it is `other` with `is_listed_security` true."""
    asset_type: str
    purchase_date: date
    sale_date: date
    purchase_cost_paise: int = Field(ge=0)
    sale_value_paise: int = Field(ge=0)
    # §48(i): what was spent wholly and exclusively on the sale. None means nobody has said, and 0 that nothing was spent.
    transfer_expense_paise: Optional[int] = Field(default=None, ge=0)
    improvement_cost_paise: int = Field(default=0, ge=0)
    # Each improvement with its year. Given, their sum IS the improvement cost.
    improvements: list[ImprovementIn] = Field(default_factory=list, max_length=50)
    # IT-28. The proviso to §2(42A) gives a security LISTED in a recognised
    # stock exchange in India a 12-month holding period against 24 for
    # everything else (an unlisted bond is short-term from 23-07-2024, §50AA),
    # and `asset_type` cannot carry it. A TRI-STATE: None
    # means nobody recorded it.
    is_listed_security: Optional[bool] = None
    # IT-19. §55(2)(ac) deems the cost of a §112A asset acquired before
    # 01-02-2018 to be the higher of the actual cost and the lower of this and
    # the sale value. The WHOLE holding's figure, not a per-share price. None
    # means nobody recorded it.
    fmv_31_01_2018_paise: Optional[int] = Field(default=None, ge=0)
    # POST-A-719. Whether a bond is a NOTIFIED ZERO COUPON BOND (§2(48)): the
    # proviso to §2(42A) gives it twelve months whether or not it is listed,
    # and the proviso to §112(1) caps the tax on a transfer before 23-07-2024
    # at 10% without indexation. A TRI-STATE; None means nobody recorded it.
    is_zero_coupon_bond: Optional[bool] = None
    # The second proviso to §112(1)(a) lets a RESIDENT INDIVIDUAL OR HUF pay the
    # lower of 12.5% without indexation and 20% with it, on immovable property
    # acquired before 23-07-2024. A company, an LLP or a non-resident never
    # gets it. "unspecified" means nobody recorded it.
    assessee_type: str = ASSESSEE_UNSPECIFIED

    @field_validator("assessee_type")
    @classmethod
    def valid_assessee_type(cls, v: str) -> str:
        if v not in ASSESSEE_TYPES:
            raise ValueError(f"assessee_type must be one of {sorted(ASSESSEE_TYPES)}")
        return v

    @field_validator("asset_type")
    @classmethod
    def valid_asset_type(cls, v: str) -> str:
        if v not in _ALL_ASSET_TYPES:
            raise ValueError(f"asset_type must be one of {sorted(_ALL_ASSET_TYPES)}")
        return v

    @field_validator("sale_date")
    @classmethod
    def sale_not_before_purchase(cls, v: date, info) -> date:
        purchase = info.data.get("purchase_date")
        if purchase and v < purchase:
            raise ValueError("sale_date cannot be before purchase_date")
        return v

    @model_validator(mode="after")
    def the_improvements_add_up(self) -> "ComputeCapitalGainsRequest":
        if self.improvements:
            total = sum(i.cost_paise for i in self.improvements)
            if self.improvement_cost_paise and self.improvement_cost_paise != total:
                raise ValueError("The improvements do not add up to the improvement cost.")
            self.improvement_cost_paise = total
        return self


class CapitalGainSellingCostIn(BaseModel):
    """What selling the asset of one recorded entry cost, and nothing else about it (POST-A-998)."""
    #: 0 is nothing spent; null takes the answer back.
    transfer_expense_paise: Optional[int] = Field(ge=0)


class CreateCapitalGainsRequest(ComputeCapitalGainsRequest):
    client_id: str
    asset_description: str = Field(min_length=1)
    # IT-19 — optional, because it decides no figure the create path computes.
    # A gain recorded without it is a complete register entry; only the
    # exemption working refuses, and it says what to record.
    transferred_asset_nature: Optional[str] = None

    @field_validator("transferred_asset_nature")
    @classmethod
    def known_nature(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in rex.ASSET_NATURES:
            raise ValueError(
                f"transferred_asset_nature must be one of {sorted(rex.ASSET_NATURES)}")
        return v

    @field_validator("asset_type")
    @classmethod
    def register_asset_type(cls, v: str) -> str:
        # The table's CHECK takes the register's own list: its older words and, since migration 900, the calculator's
        # "debt_mf", "unlisted", "vda" and "gold". The calculator's "equity" is the register's "equity_shares".
        if v not in REGISTER_ASSET_TYPES:
            raise ValueError(f"asset_type must be one of {sorted(REGISTER_ASSET_TYPES)} for a register entry")
        return v


# ── s.54 / 54B / 54EC / 54F reinvestment exemption (IT-19) ──────────────────
# The engine is domain/income_tax/reinvestment_exemption.py and it computes
# nothing here: this file reads the register entry and its claims and hands
# them over. Every refusal comes back as a sentence, because a screen showing
# a CA their register needs to say what to go and record.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
class ReinvestmentIn(BaseModel):
    section: str
    new_asset_description: str = Field(min_length=1)
    acquisition_kind: Optional[str] = None
    acquisition_date: Optional[date] = None
    cost_paise: int = Field(default=0, ge=0)
    cgas_deposit_paise: int = Field(default=0, ge=0)
    cgas_deposit_date: Optional[date] = None
    # The two facts no ledger holds. Optional so a claim can be recorded
    # before the CA has asked the client; the working then names the gap.
    other_residential_houses_owned: Optional[int] = Field(default=None, ge=0)
    agricultural_use_two_years: Optional[bool] = None
    new_asset_transferred_on: Optional[date] = None
    notes: Optional[str] = None

    @field_validator("cgas_deposit_date")
    @classmethod
    def _the_deposit_has_been_made(cls, v: Optional[date]) -> Optional[date]:
        """A deposit in the Capital Gains Accounts Scheme is recorded after the bank has taken it: a day after today (in India) has not happened (PRE-A-015, sixteenth slice)."""
        if v and v > ist_today():
            raise ValueError("The deposit date cannot be after today's date in India.")
        return v

    @field_validator("section")
    @classmethod
    def known_section(cls, v: str) -> str:
        if v not in rex.SECTIONS:
            raise ValueError(f"section must be one of {sorted(rex.SECTIONS)}")
        return v

    @field_validator("acquisition_kind")
    @classmethod
    def known_kind(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if v not in rex.ACQUISITION_KINDS:
            raise ValueError(
                f"acquisition_kind must be one of {sorted(rex.ACQUISITION_KINDS)}")
        return v


# ── Advance tax interest (R3.13a) ───────────────────────────────────────────
# Section 207/208 (instalment schedule) / 234C (interest for deferment) —
# see domain/income_tax/advance_tax_interest_engine.py for the full
# computation and its verification-status note. Replaces apps/web/app/
# income-tax/advance-tax/page.tsx's compute234CInterest(), which used the
# wrong (234B-shaped, actual-delay) formula with no trigger tolerance.
class AdvanceTaxInstallmentInput(BaseModel):
    installment_number: int = Field(ge=1, le=4)
    paid_amount_paise: int = Field(default=0, ge=0)
    paid_date: Optional[date] = None
    challan_number: Optional[str] = None

    @field_validator("paid_date")
    @classmethod
    def paid_date_not_in_future(cls, v: Optional[date]) -> Optional[date]:
        if v and v > ist_today():
            raise ValueError("paid_date cannot be in the future")
        return v


class UnforeseenIncomeInput(BaseModel):
    """One income §234C(1)'s proviso may excuse (IT-21), as the screen holds it.

    `tax_paise` is the tax the income ADDS to the year's tax due on the returned
    income. It is supplied and never derived from an amount here, because it
    depends on the rest of the return — the §112A exemption is annual, the basic
    exemption absorbs into special-rate gains and the surcharge turns on the
    total. `GET /advance-tax/unforeseen-income` offers the capital gains
    register's rows as a starting point and says what that figure leaves out.
    """
    kind: str
    arose_on: date
    tax_paise: int = Field(ge=0)
    description: Optional[str] = Field(default=None, max_length=200)

    @field_validator("kind")
    @classmethod
    def a_kind_the_proviso_names(cls, v: str) -> str:
        from domain.income_tax.advance_tax_interest_engine import UNFORESEEN_KINDS
        k = str(v or "").strip().lower()
        if k not in UNFORESEEN_KINDS:
            raise ValueError(
                f"kind must be one of {', '.join(UNFORESEEN_KINDS)} — §234C(1)'s proviso "
                f"names capital gains, winnings under §2(24)(ix), business or profession income "
                f"arising under that head for the first time and dividend income, "
                f"and 'casual income' in the loose sense is none of them.")
        return k


class ComputeAdvanceTaxRequest(BaseModel):
    fy: FYLabel
    estimated_tax_paise: int = Field(ge=0)
    installments: list[AdvanceTaxInstallmentInput] = Field(default_factory=list)
    #: §234C(1)'s proviso for income that arose after an instalment fell due
    #: (IT-21). Empty is the engine's behaviour before it was applied, so a
    #: caller that sends nothing gets exactly the figures it always got.
    unforeseen_income: list[UnforeseenIncomeInput] = Field(default_factory=list, max_length=50)
    #: §211(1)(b) — a §44AD/§44ADA assessee pays the whole advance tax by
    #: 15 March, so there is ONE instalment and §234C(1)(b) is the charging
    #: limb. Supplied rather than inferred: whether §44AD or §44ADA is opted
    #: into is the CA's determination, and no figure this endpoint receives
    #: decides it (IT-06).
    is_presumptive_44ad_44ada: bool = fact(False)
    #: What Explanation 1 to §234C takes off the tax to reach "the tax due on the
    #: returned income", which every instalment is a percentage of: the tax
    #: deducted or collected at source, and the reliefs under §89, §90, §90A and
    #: §91 with any credit under §115JAA or §115JD. Nil is what this endpoint
    #: always measured against, and the answer says in words which was done.
    tds_tcs_paise: int = Field(default=0, ge=0)
    relief_paise: int = Field(default=0, ge=0)
    #: Decides one sentence and no figure: §207(2) frees a resident individual of
    #: sixty or more with no business income, which nothing here records.
    entity_type: Optional[str] = None

    @field_validator("installments")
    @classmethod
    def one_entry_per_installment_number(cls, v: list[AdvanceTaxInstallmentInput]) -> list[AdvanceTaxInstallmentInput]:
        numbers = [i.installment_number for i in v]
        if len(numbers) != len(set(numbers)):
            raise ValueError("installments must not repeat an installment_number")
        return v


# ── §234A and §234B — the two the CA could not reach (IT-13) ─────────────────
#
# advance_tax_interest_engine has carried compute_234a_interest and
# compute_234b_interest, complete and tested, while this router imported only
# compute_234c_interest. So a CA saw the instalment-shortfall interest and
# neither of the other two, and the three are not alternatives: §234C charges
# fixed notional periods per instalment, §234B charges the actual months from
# 1 April of the assessment year where the advance tax fell below 90% of the
# assessed tax (the tax less TDS/TCS and reliefs, Explanation 1 to §234B), and
# §234A charges the delay in FURNISHING the return. A return
# filed late on fully-paid tax owes 234A and nothing else; a return filed on
# time on half-paid tax owes 234B and nothing else.
class ComputeSection234ABRequest(BaseModel):
    """Everything both sections need, plus the three facts that decide the
    §139(1) due date — because §234A's whole charge hangs on that date and
    guessing it is not available.

    The due date is NOT accepted from the caller. It is derived by
    compliance_obligation_service.itr_due_date_for_client, which is the one
    authority for it, and its `decided` / `basis` / `statutory_gaps` come back
    in the response. Where the statute does not settle it on facts the app
    holds, that service returns the EARLIER of the two dates and says so —
    early costs nothing and late costs exactly this interest.
    """
    fy: FYLabel
    tax_on_total_income_paise: int = Field(ge=0)
    #: The tax on the total income AS ASSESSED, before the credits, where an
    #: assessment has changed it. §234B's "assessed tax" is this less TDS/TCS and
    #: the reliefs (its Explanation 1), which the engine takes off. It is normally
    #: the same figure as the tax on total income; it is a separate field because
    #: the two diverge after an assessment, and silently reusing one for the other
    #: would charge the wrong base on the section whose base is the whole argument.
    assessed_tax_paise: Optional[int] = Field(default=None, ge=0)
    tds_tcs_paise: int = Field(default=0, ge=0)
    advance_tax_paid_paise: int = Field(default=0, ge=0)
    relief_paise: int = Field(default=0, ge=0)
    #: None means NOT YET FURNISHED, which is not the same as nil interest —
    #: the engine runs the period to the assessment date and says it is still
    #: running. Reporting zero for an unfiled return would tell a CA the
    #: cheapest moment to file is never.
    return_furnished_on: Optional[str] = None
    assessment_date: Optional[str] = None
    entity_type: Optional[str] = None
    has_tax_audit_engagement: bool = fact(False)
    has_transfer_pricing_report: bool = fact(False)

    @field_validator("return_furnished_on", "assessment_date")
    @classmethod
    def a_real_date_or_nothing(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        try:
            date.fromisoformat(v[:10])
        except ValueError as _cause:
            raise ValueError("dates must be ISO YYYY-MM-DD") from _cause
        return v[:10]


# ── §44AD, §44ADA and §44AE — reachable from nothing (IT-16) ─────────────────
#
# The engines are complete and covered by tests/test_presumptive_taxation.py,
# and ITRComputeRequest already honours their output at
# itr_engine.py:presumptive_income_paise — but no request model carried the
# inputs, so the branch was unreachable from outside the test suite. These
# three endpoints are the missing half.
class Compute44ADRequest(BaseModel):
    fy: OptionalFYLabel = None
    #: REQUIRED. §44AD's Explanation (a) names who it reaches, and this product
    #: records the entity type on every client — so the engine decides it
    #: rather than appending "confirm before opting in" to a result that reads
    #: as eligible. Optional here would put the hole back: a Private Limited
    #: company would be told a scheme it cannot use is available to it.
    assessee_kind: AssesseeKind
    #: §44AD reaches a RESIDENT assessee only. Defaults true, matching
    #: ComputeITRRequest, and the screen sends what the CA answered there.
    is_resident: bool = fact(True)
    turnover_paise: int = Field(ge=0)
    #: The split matters: the 3 crore ceiling and the 6% rate both turn on how
    #: much of the turnover came through a bank. Sending only the total gets
    #: the 8% rate on everything and the lower limit.
    digital_turnover_paise: int = Field(default=0, ge=0)
    cash_receipts_paise: int = Field(default=0, ge=0)
    declared_income_paise: Optional[int] = Field(default=None, ge=0)


class Compute44ADARequest(BaseModel):
    fy: OptionalFYLabel = None
    #: REQUIRED, for the same reason as §44AD's — see Compute44ADRequest.
    assessee_kind: AssesseeKind
    is_resident: bool = fact(True)
    gross_receipts_paise: int = Field(ge=0)
    cash_receipts_paise: int = Field(default=0, ge=0)
    declared_income_paise: Optional[int] = Field(default=None, ge=0)


class GoodsCarriageInput(BaseModel):
    gross_vehicle_weight_kg: int = Field(gt=0)
    #: Every month or PART of a month owned — a vehicle bought on 28 March is
    #: owned for a part of March and that month is charged in full.
    months_owned: int = Field(ge=0, le=12)


class PartnerPaymentInput(BaseModel):
    """One partner's salary and interest for the year (§40(b))."""
    remuneration_paise: int = Field(default=0, ge=0)
    is_working_partner: bool = fact(True)
    interest_paise: int = Field(default=0, ge=0)
    interest_rate_bps: Optional[int] = Field(default=None, gt=0)


class Compute44AERequest(BaseModel):
    #: NO assessee_kind here, deliberately. §44AE reaches "an assessee who owns
    #: not more than ten goods carriages" — any person, a company included — so
    #: a kind test would refuse a transporter the section charges. See
    #: domain/income_tax/presumptive.ELIGIBLE_PRESUMPTIVE_ASSESSEES.
    fy: OptionalFYLabel = None
    vehicles: list[GoodsCarriageInput] = Field(default_factory=list)
    declared_income_paise: Optional[int] = Field(default=None, ge=0)
    #: The most goods carriages owned at any one time, asked for where more than ten are listed because some were replaced.
    most_owned_at_once: Optional[int] = Field(default=None, ge=1)
    #: A firm's partners (the proviso to §44AE(3), POST-A-863). Sent only for a firm; empty takes nothing off.
    partners: list[PartnerPaymentInput] = Field(default_factory=list)
    #: The book profit §40(b)(v) limits their remuneration on. A loss is negative; None = not stated, and no remuneration is deducted.
    book_profit_paise: Optional[int] = None


class SaveAdvanceTaxRequest(ComputeAdvanceTaxRequest):
    client_id: str


class SelfAssessmentChallanIn(BaseModel):
    """One Challan 280, as the bank receipt states it.

    EVERY FIGURE IS RECORDED, NONE IS DERIVED. `total_paise` is what left the
    account and is the figure Schedule IT declares; the five-way split is what
    the challan says it was paid towards. The two are not reconciled here — see
    `self_assessment.SPLIT_DOES_NOT_FOOT` — because both came off the same
    document and replacing one with the other would hide a keying error.
    """
    client_id: str
    financial_year: FYLabel
    #: Seven numeric digits, the same shape migration 112 gave
    #: `tds_challans.bsr_code`, enforced here as well as in the CHECK so the
    #: screen gets a sentence rather than a database error.
    bsr_code: str
    deposit_date: date
    challan_serial_no: str = Field(min_length=1, max_length=40)
    tax_paise: int = Field(default=0, ge=0)
    surcharge_paise: int = Field(default=0, ge=0)
    cess_paise: int = Field(default=0, ge=0)
    interest_paise: int = Field(default=0, ge=0)
    fee_paise: int = Field(default=0, ge=0)
    #: What Schedule IT's Amount column takes and what §140A(1) appropriates.
    total_paise: int = Field(ge=0)
    #: Both as the counterfoil prints them.
    major_head: str = fact(sa_domain.MAJOR_HEAD_OTHER)
    minor_head: str = fact(sa_domain.MINOR_HEAD_SELF_ASSESSMENT)
    bank_name: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("deposit_date")
    @classmethod
    def _the_tax_has_been_deposited(cls, v: date) -> date:
        """The counterfoil of a challan the bank has taken: a day after today (in India) is not a deposit (PRE-A-015, sixteenth slice). The date was only a real day before."""
        if v > ist_today():
            raise ValueError("The deposit date cannot be after today's date in India.")
        return v

    @field_validator("bsr_code")
    @classmethod
    def seven_digits(cls, v: str) -> str:
        value = (v or "").strip()
        if not _BSR_CODE_RE.match(value):
            raise ValueError(
                "bsr_code is the seven-digit code of the bank branch that "
                "collected the challan, as printed on the counterfoil")
        return value

    @field_validator("challan_serial_no")
    @classmethod
    def serial_present(cls, v: str) -> str:
        value = (v or "").strip()
        if not value:
            raise ValueError("challan_serial_no is required — it is one of "
                             "Schedule IT's three identifying particulars")
        return value

    @field_validator("major_head")
    @classmethod
    def known_major_head(cls, v: str) -> str:
        if v not in sa_domain.MAJOR_HEADS:
            raise ValueError(
                f"major_head must be one of {list(sa_domain.MAJOR_HEADS)} "
                f"(0020 = company, 0021 = any other assessee)")
        return v

    @field_validator("minor_head")
    @classmethod
    def known_minor_head(cls, v: str) -> str:
        if v not in sa_domain.MINOR_HEADS:
            raise ValueError(
                f"minor_head must be one of {list(sa_domain.MINOR_HEADS)} "
                f"(300 = self-assessment tax, 100 = advance tax, "
                f"400 = tax on regular assessment)")
        return v


# ── IT Act §32 and the book-to-tax bridge (IT-09 ≡ FA-06) ────────────────────
#
# Two engines that existed and could not be reached. `book_to_tax_bridge` was
# imported by no router at all — its own docstring said the §32 line was the
# largest single adjustment in the bridge and that nothing in this codebase
# computed it, and both halves of that were true. `domain/income_tax/section_32`
# is the missing half; these two endpoints are what let a CA see either.
class Section32BlockIn(BaseModel):
    """One block's opening position, as only a CA can state it.

    Everything else about a block — its additions, its deletions — is derived
    from the fixed-asset register. These four are not derivable: see
    migration 357, which says why for each.
    """
    client_id: str
    financial_year: FYLabel
    block_key: str = Field(min_length=1, max_length=120)
    #: A block IS a rate under §2(11). Appendix I is a statutory table this
    #: product does not hold, so the rate comes in with the block.
    rate_percent: int = Field(ge=0, le=100)
    #: Off last year's return. No default: a zero is a claim that the block is
    #: empty, and it would allow no depreciation at all.
    opening_wdv_paise: int = Field(ge=0)
    #: §50's second limb. None = nobody has said, and a block something left this year waits for the answer.
    assets_remain: Optional[bool] = None
    #: §50(1)(i): what selling the assets that left the block this year cost. Left OUT of a request it leaves a recorded answer as it is.
    transfer_expense_paise: Optional[int] = Field(default=None, ge=0)
    notes: Optional[str] = None
    #: Which row of Schedule DPM / DOA the block is declared on (migration 552): the nature half of §2(11)'s "nature and rate", which
    #: the register's name and rate do not say. Left OUT of a request it leaves a recorded row as it is (the upsert below writes it
    #: only when it was sent), so a screen that predates the field cannot clear it. A key that is not a row of the return, or a row
    #: whose rate disagrees with `rate_percent`, is refused here, in a sentence.
    itr_schedule_row: Optional[str] = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _the_row_is_a_row_of_the_return_and_its_rate_is_the_blocks(self):
        if self.itr_schedule_row is None:
            return self
        from domain.income_tax import itr_depreciation_rows as _rows
        row = _rows.row_by_key("ITR-3", self.itr_schedule_row)
        if row is None:
            raise ValueError(
                f"{self.itr_schedule_row!r} is not a row of the depreciation schedules of the return. "
                f"Choose one of: {', '.join(_rows.keys_for('ITR-3'))}.")
        clash = _rows.disagreement(row, self.rate_percent)
        if clash:
            raise ValueError(clash)
        return self


class Section32BlockRemainsIn(BaseModel):
    """Whether any asset of one recorded block remains at the year end, and nothing else about it (POST-A-998)."""
    client_id: str
    financial_year: FYLabel
    block_key: str = Field(min_length=1, max_length=120)
    #: Null takes the answer back.
    assets_remain: Optional[bool]


class Section32BlockSellingCostIn(BaseModel):
    """What selling the assets that left one recorded block this year cost, and nothing else about it (POST-A-998)."""
    client_id: str
    financial_year: FYLabel
    block_key: str = Field(min_length=1, max_length=120)
    #: 0 is nothing spent; null takes the answer back.
    transfer_expense_paise: Optional[int] = Field(ge=0)


class Section32BlockRowIn(BaseModel):
    """Which row of the return one recorded block is declared on, and nothing else about it."""
    client_id: str
    financial_year: FYLabel
    block_key: str = Field(min_length=1, max_length=120)
    #: A row of Schedule DPM / DOA, or null to take the recorded row back.
    itr_schedule_row: Optional[str] = Field(default=None, max_length=60)


class EarlierDisallowanceIn(BaseModel):
    client_id: str
    bill_id: str
    #: The deduction the earlier return disallowed under s.43B(h) and had not allowed yet. 0 is none of it; null takes the statement back.
    disallowed_paise: Optional[int] = Field(default=None, ge=0)


class Section32BusinessIn(BaseModel):
    """Whether §32(1)(iia) reaches this assessee at all (IT-09).

    A BARE BOOLEAN AND NOT A TRI-STATE ON THE WIRE. The column is nullable and
    NULL means nobody has said, but that state is what the client ARRIVES in —
    there is nothing to send to reach it, and offering a "don't know" on a
    screen would invite somebody to answer the question with a shrug and make
    the gap look settled.
    """
    client_id: str
    #: §32(1)(iia)'s own opening words: engaged in the business of manufacture
    #: or production of any article or thing, or in the generation,
    #: transmission or distribution of power.
    section_32_1_iia_business: bool


# NO SECOND DOOR FOR THE ASSET HALF, AND THAT IS A DECISION (IT-09).
#
# A dedicated `PUT /section-32/asset-eligibility` was written and deleted. The
# ordinary asset PATCH already carries `additional_depreciation_eligible` —
# Tier A on `routers/fixed_assets`, so it runs the same rbac(), the same tier
# rules and the same period checks as every other classification on the row —
# and a second endpoint writing one column of `fixed_assets` is a second write
# path for one fact. That is the `public.suppliers` shape: one screen writing a
# column no other path reads, found months later when a CA's answer had been
# going nowhere.
#
# It costs a CA a navigation from the §32 screen to the asset register, and the
# panel there says so. Saving that click by building a rival door is the trade
# this repository has recorded as wrong more than once.
class BookToTaxBridgeRequest(BaseModel):
    """The bridge's inputs, and THREE OF THEM ARE NOW OPTIONAL.

    §32 was already fetched rather than supplied. Book profit, the depreciation
    charged in the accounts and the §43B(h) disallowance are figures these books
    ALSO hold, so leaving one out derives it and says where it came from —
    `services/book_to_tax_service.py` records why a re-keyed figure drifts from
    the ledger the moment anything is corrected.

    A value that IS supplied wins, and is marked `derived: false` on its own
    line. That is not a fallback: a CA may be bridging a client whose accounts
    were prepared elsewhere, and refusing their figure would make the screen
    useless for exactly the clients whose bridge is hardest.

    `brought_forward_loss_set_off_paise` stays REQUIRED-OR-ZERO and is never
    derived. §72, §73(4), §74 and §71B each let a loss reach only certain HEADS
    of income and the bridge holds one figure for the whole computation, so a
    set-off derived from it would assert a head-wise answer nothing here can
    see. The refusal is named in the response.
    """
    client_id: str
    fy: FYLabel
    book_profit_paise: Optional[int] = None
    disallowances_paise: Optional[int] = None
    depreciation_per_books_paise: Optional[int] = None
    brought_forward_loss_set_off_paise: int = 0


class Clause40ConcernIn(BaseModel):
    client_id: str
    #: What the client's business is, for which ratios are asked. Null takes back what was recorded.
    concern: Optional[Literal["manufacturing", "trading", "services"]] = None


class Clause40LedgerIn(BaseModel):
    client_id: str
    account_id: str
    #: Which part of the cost of goods made the ledger is. Null takes the mark away.
    part: Optional[Literal["raw_materials", "stores", "wages", "other_expenses", "in_process"]] = None


class Form3cdManualClauses(BaseModel):
    clauses: dict = Field(
        default_factory=dict,
        description="clause code -> the CA's own value/note, for a clause "
                    "this product does not derive")
    status: Optional[str] = Field(
        None, description="draft | review | finalised; omit to leave the checklist's status as it is "
                          "(a new checklist starts as draft)")

    @field_validator("status")
    @classmethod
    def _known_status(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        allowed = {"draft", "review", "finalised"}
        if v not in allowed:
            raise ValueError(f"status must be one of {sorted(allowed)}")
        return v
