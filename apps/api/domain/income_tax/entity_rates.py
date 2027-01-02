"""
Tax rates for entities that are not individuals — IT Act 1961.

domain/income_tax/statutory_rates carries the INDIVIDUAL slabs, and nothing
carried anything else. A partnership firm, an LLP and a company each pay tax on
a completely different basis from an individual and from each other, so a
practice serving any of them could not compute their liability at all.

WHAT EACH PAYS (verified against published sources for FY 2025-26 before being
written down, not recalled):

  FIRM or LLP     30% flat — no slabs, no exemption limit, from the first
                  rupee. Surcharge 12% where total income exceeds 1 crore,
                  with marginal relief. Cess 4%.

  DOMESTIC COMPANY, normal regime
                  25% where turnover or gross receipts in the reference year
                  did not exceed 400 crore, otherwise 30%. Surcharge 7% above
                  1 crore and 12% above 10 crore, with marginal relief.
                  Cess 4%.

  §115BAA         22%, for a domestic company that opts in and forgoes the
                  listed incentives. Surcharge a FLAT 10% whatever the income.
                  Cess 4%. Effective 25.168%.

  §115BAB         15%, for a new domestic manufacturing company. Surcharge a
                  flat 10%, cess 4%. Effective 17.16%.

TWO THINGS THAT ARE EASY TO GET WRONG

The 400 crore test does NOT look at the year being taxed. It looks at the
turnover of a year two back — for AY 2026-27, whose previous year is 2025-26,
the test year is 2023-24. Using the current year's turnover moves companies
across the 25%/30% boundary in the wrong direction and by a whole year.

The concessional surcharge is flat and unconditional. A normal company under 1
crore pays no surcharge at all; a §115BAA company at the same income pays 10%.
Reusing the normal brackets for a company that has opted in understates its tax
by a tenth.

  CO-OPERATIVE SOCIETY (POST-C-104)
                  10% to Rs 10,000, 20% to Rs 20,000 and 30% above it: Paragraph B
                  of the First Schedule. Surcharge 7% above 1 crore and 12% above
                  10 crore, with marginal relief. Cess 4%. At the society's option
                  22% (section 115BAD), or 15% for a new manufacturing one with
                  22% on what is not from manufacture (section 115BAE), each with
                  surcharge at a flat 10%.

  CAPITAL GAINS (POST-A-962)
                  Sections 111A, 112 and 112A charge "an assessee", and each says the tax
                  is the tax on the gain at its own rate and "the amount of income-tax
                  payable on the balance ... as if such balance amount were the total
                  income". So the entity's rate is charged on what is left without the
                  gains. Sections 115BAA, 115BAB, 115BAD and 115BAE are "subject to the
                  provisions of this Chapter", which those three sections are in, so a
                  company or society on a chosen rate pays the same on its gains.
                  THE SURCHARGE is the entity's own on both parts: the First Schedule's
                  paragraph for each names "the provisions of section 111A or section 112
                  or section 112A" beside its own rates, and the ten per cent. of a
                  chosen rate is on "the income-tax computed under this sub-section".

All monetary values are integer paise. Never float.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal, Optional

from domain.income_tax.statutory_rates import (
    SlabBracket, SurchargeBracket, apply_surcharge_with_marginal_relief, cess_paise, rates_for, resolve_surcharge_bracket, slab_tax_paise,
    surcharge_where_gains_are_capped,
)
from domain.money_sentence import rupee_text, rupee_whole_text

CRORE_PAISE = 1_00_00_000_00

EntityKind = Literal["firm", "llp", "domestic_company", "foreign_company", "cooperative_society"]
CompanyRegime = Literal["normal", "115BAA", "115BAB"]
SocietyRegime = Literal["normal", "115BAD", "115BAE"]


@dataclass(frozen=True)
class EntityTaxRates:
    fy: str
    verified: bool

    # Firms and LLPs are taxed identically; the LLP Act changes who they are,
    # not what they pay.
    firm_rate_percent: int
    firm_surcharge: tuple[SurchargeBracket, ...]

    company_rate_percent: int
    company_concessional_rate_percent: int
    company_turnover_limit_paise: int
    # How many years BEFORE the previous year the turnover test looks at.
    company_turnover_lookback_years: int
    company_surcharge: tuple[SurchargeBracket, ...]

    s115baa_rate_percent: int
    s115bab_rate_percent: int
    # Flat, and it applies from the first rupee — see the module docstring.
    concessional_surcharge_percent: int
    # THE SAME CONCESSION FOR A BUSINESS TRUST'S SPECIAL PURPOSE VEHICLE, or None where the year has no such row (POST-A-654).
    # The Taxation and Other Laws (Amendment) Act, 2026 (21 of 2026), s. 6, substitutes serial 9 of the Tables in s. 3(4)(b) and
    # s. 3(12)(b) of the Finance Act 2026: serial 9 is 10% for "Every domestic company other than a special purpose vehicle
    # referred to in Schedule V [Note 2]" and a new serial 9A is 25% for one that is (stored,
    # docs/compliance/sources/income-tax/taxation-and-other-laws-amendment-act-2026-act-21.txt). Schedule V Note 2 of the 2025
    # Act: "an Indian company in which the business trust holds controlling interest".
    spv_concessional_surcharge_percent: Optional[int] = None
    # WHAT A §115BAB COMPANY DID NOT MAKE (POST-A-962): the provisos to s. 115BAB(1), and s. 201(1) Table Sl. No. 1(b) and (c) of the 2025 Act, tax income
    # "which has neither been derived from nor is incidental to manufacturing" and has no rate of its own, and a short-term gain on an asset with no
    # depreciation, at twenty-two per cent. with no deduction of any expenditure.
    s115bab_other_income_rate_percent: int = 22
    # A COMPANY OTHER THAN A DOMESTIC COMPANY (POST-A-616), None where the year's Act was not read for it. Paragraph E II of the
    # First Schedule: 50% on royalties and fees for technical services received from the Government or an Indian concern under
    # an agreement made after 31-03-1961 (royalties) or 29-02-1964 (fees) and before 01-04-1976 and approved by the Central
    # Government, 35% on the balance; Paragraph F Table 1 Sl. No. 6: 2% above Rs 1 crore and 5% above Rs 10 crore, with the
    # marginal relief of Table 2 Sl. No. 5 at both thresholds.
    foreign_company_rate_percent: Optional[int] = None
    foreign_company_legacy_agreement_rate_percent: Optional[int] = None
    foreign_company_surcharge: tuple[SurchargeBracket, ...] = ()
    # A CO-OPERATIVE SOCIETY (POST-C-104). Paragraph B of the First Schedule, read on 28-12-2026 in the Act that charges each year and the same in the four
    # from FY 2023-24 (FY 2021-22 and FY 2022-23 are read at their own entries below):
    # the Finance (No. 2) Act 2024 Part I (FY 2023-24), the Finance Act 2025 Part I (FY 2024-25) and the Finance Act 2026 Parts I-A and I-B (FY 2025-26 and
    # 2026-27; Paragraph F Table 1 Sl. No. 3 for the surcharge). Sections 115BAD and 115BAE (203 and 204 of the 2025 Act) are twenty-two and fifteen per cent.,
    # with twenty-two on what is not from manufacture, and their surcharge is ten per cent. in each of those Acts.
    society_slabs: tuple[SlabBracket, ...] = (
        SlabBracket(upto_paise=10_000_00, rate_percent=10), SlabBracket(upto_paise=20_000_00, rate_percent=20),
        SlabBracket(upto_paise=None, rate_percent=30))
    society_surcharge: tuple[SurchargeBracket, ...] = (
        SurchargeBracket(above_paise=1 * CRORE_PAISE, rate_percent=7), SurchargeBracket(above_paise=10 * CRORE_PAISE, rate_percent=12))
    s115bad_rate_percent: int = 22
    #: None in a year section 115BAE had not begun: the Finance Act 2023 inserted it for the assessment years from 1-4-2024.
    s115bae_rate_percent: Optional[int] = 15
    s115bae_other_income_rate_percent: int = 22


_FY_2025_26 = EntityTaxRates(
    fy="2025-26",
    verified=True,
    firm_rate_percent=30,
    firm_surcharge=(SurchargeBracket(above_paise=1 * CRORE_PAISE, rate_percent=12),),
    company_rate_percent=30,
    company_concessional_rate_percent=25,
    company_turnover_limit_paise=400 * CRORE_PAISE,
    company_turnover_lookback_years=2,
    company_surcharge=(
        SurchargeBracket(above_paise=1 * CRORE_PAISE, rate_percent=7),
        SurchargeBracket(above_paise=10 * CRORE_PAISE, rate_percent=12),
    ),
    s115baa_rate_percent=22,
    s115bab_rate_percent=15,
    concessional_surcharge_percent=10,
    # Read on 8-12-2026 in the Finance Act 2026, First Schedule Part I-A (income of FY 2025-26, whose company paragraph names
    # the turnover of "the previous year 2023-24"): Paragraph E II and Paragraph F Table 1 Sl. No. 6, Table 2 Sl. No. 5.
    foreign_company_rate_percent=35,
    foreign_company_legacy_agreement_rate_percent=50,
    foreign_company_surcharge=(
        SurchargeBracket(above_paise=1 * CRORE_PAISE, rate_percent=2),
        SurchargeBracket(above_paise=10 * CRORE_PAISE, rate_percent=5),
    ),
)

# The same figures, now read against the Finance Act 2026 (see LATEST_VERIFIED_FY). The foreign company's are Part I-B's
# Paragraph E II, Table 1 Sl. No. 6 and Table 2 Sl. No. 5, the same 35%, 50%, 2% and 5% (read 8-12-2026, POST-A-616).
_FY_2026_27 = EntityTaxRates(**{**_FY_2025_26.__dict__, "fy": "2026-27",
                                "verified": True, "spv_concessional_surcharge_percent": 25})

# FY 2023-24 AND FY 2024-25, each read on 25-12-2026 in the Part I of the Finance Act that charges its assessment year
# (POST-A-721): the Finance (No. 2) Act 2024 for AY 2024-25 and the Finance Act 2025 for AY 2025-26
# (docs/compliance/sources/income-tax/finance-no-2-act-2024.txt and finance-act-2025.txt).
#   Paragraph C ... "every firm ... On the whole of the total income 30 per cent.", surcharge twelve per cent. above one crore
#                   rupees, with the marginal relief, in both Acts.
#   Paragraph E ... a domestic company 25 per cent. "where its total turnover or the gross receipt in the previous year 2021-22
#                   does not exceed four hundred crore rupees" (2022-23 in the 2025 Act: two years before the year taxed, in
#                   both) and 30 per cent. otherwise; surcharge seven and twelve per cent. above one and ten crore rupees.
#                   A company other than a domestic company: 50 per cent. on the pre-1976 royalties and fees and, "on the
#                   balance", 40 per cent. for AY 2024-25 and 35 per cent. for AY 2025-26; surcharge two and five per cent.
#   s.2(3) ........ "every domestic company whose income is chargeable to tax under section 115BAA or section 115BAB ...
#                   surcharge ... at the rate of ten per cent.", a proviso in both Acts.
#   ss.115BAA, 115BAB ... twenty-two and fifteen per cent., "for any previous year relevant to the assessment year beginning on
#                   or after the 1st day of April, 2020" (ita-1961-pages-0401-0500.txt).
_FY_2023_24 = EntityTaxRates(**{**_FY_2025_26.__dict__, "fy": "2023-24", "verified": True,
                                "foreign_company_rate_percent": 40})
_FY_2024_25 = EntityTaxRates(**{**_FY_2025_26.__dict__, "fy": "2024-25", "verified": True})

# FY 2021-22 AND FY 2022-23 (POST-A-959), read on 31-12-2026 in Part I of the Finance Act 2022 (AY 2022-23) and of the Finance Act 2023 (AY 2023-24),
# docs/compliance/sources/income-tax/finance-act-2022.txt and finance-act-2023.txt:
#   Paragraph C ... a firm 30 per cent., surcharge twelve per cent. above one crore rupees, in both.
#   Paragraph E ... a domestic company 25 per cent. where the turnover "in the previous year 2019-20" (2020-21 in the 2023 Act: two years before the year
#                   taxed, in both) does not exceed four hundred crore rupees, 30 per cent. otherwise, surcharge seven and twelve per cent.; a company other
#                   than a domestic company 50 per cent. on the pre-1976 receipts and 40 per cent. on the balance, surcharge two and five per cent.
#   Paragraph B ... a co-operative society the same 10, 20 and 30 per cent. Its surcharge is TWELVE per cent. above one crore rupees in the 2022 Act, one step,
#                   and seven and twelve per cent. above one and ten crore rupees in the 2023 Act.
#   s.2(3) ........ ten per cent. on ss.115BAA, 115BAB and 115BAD income, in both. s.115BAE did not exist: it begins with AY 2024-25 (Finance Act 2023).
_FY_2022_23 = EntityTaxRates(**{**_FY_2023_24.__dict__, "fy": "2022-23", "s115bae_rate_percent": None})
_FY_2021_22 = EntityTaxRates(**{**_FY_2022_23.__dict__, "fy": "2021-22",
                                "society_surcharge": (SurchargeBracket(above_paise=1 * CRORE_PAISE, rate_percent=12),)})

RATES_BY_FY: dict[str, EntityTaxRates] = {
    "2021-22": _FY_2021_22,
    "2022-23": _FY_2022_23,
    "2023-24": _FY_2023_24,
    "2024-25": _FY_2024_25,
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

#: FY 2026-27 read on 05-12-2026 against the Finance Act 2026, First Schedule
#: Part I-B (docs/compliance/sources/income-tax/finance-act-2026-part-2.txt): Paragraph C, a firm, 30%;
#: Paragraph E, a domestic company 25% where its turnover or gross receipts "in
#: the tax year 2024-25" did not exceed Rs 400 crore (the two-year lookback) and
#: 30% otherwise; Paragraph F Table 1, a firm 12% above Rs 1 crore and a
#: domestic company 7% and 12%; the 2025 Act's s. 200 (22%) and s. 201 (15%),
#: with Finance Act s. 3(4)(b) Table Sl. No. 9 putting the surcharge on both at
#: 10%. Nothing changed from FY 2025-26.
LATEST_VERIFIED_FY = "2026-27"


def entity_rates_for(fy: Optional[str] = None) -> EntityTaxRates:
    """The year's own rates, or what the law puts in their place until its Finance Act is in force; any other year is refused (`year_to_work_at`)."""
    from domain.income_tax.statutory_rates import year_to_work_at
    return RATES_BY_FY[year_to_work_at(fy, RATES_BY_FY, "firm and company rates")]


def turnover_reference_fy(fy: str, rates: Optional[EntityTaxRates] = None) -> str:
    """The financial year whose turnover decides the 25% company rate.

    For FY 2025-26 (AY 2026-27) that is FY 2023-24 — two years back, not the
    year being taxed. Returned as a label so a caller fetches the right year's
    figure rather than reaching for the one in front of them.
    """
    rates = rates or entity_rates_for(fy)
    start = int(fy.split("-")[0]) - rates.company_turnover_lookback_years
    return f"{start}-{str(start + 1)[2:]}"


def _concessional_surcharge(rates: EntityTaxRates, spv: Optional[bool], workings: list[str]) -> int:
    """The flat surcharge on a s. 200 or s. 201 company: serial 9's 10%, or serial 9A's 25% for a business trust's special
    purpose vehicle from FY 2026-27 (POST-A-654). Where nobody said which, serial 9 is applied and a working says so."""
    if rates.spv_concessional_surcharge_percent is None:
        return rates.concessional_surcharge_percent
    if spv:
        workings.append(
            f"A special purpose vehicle of a business trust (Schedule V, Note 2) is surcharged at "
            f"{rates.spv_concessional_surcharge_percent}%: Finance Act 2026 s. 3(4)(b) Table Sl. No. 9A, inserted by the "
            f"Taxation and Other Laws (Amendment) Act, 2026.")
        return rates.spv_concessional_surcharge_percent
    if spv is None:
        workings.append(
            f"Surcharge at {rates.concessional_surcharge_percent}% (Finance Act 2026 s. 3(4)(b) Table Sl. No. 9) is for a "
            f"company that is not a special purpose vehicle of a business trust (Schedule V, Note 2). Whether this one is "
            f"was not recorded; if it is, Sl. No. 9A charges {rates.spv_concessional_surcharge_percent}%.")
    return rates.concessional_surcharge_percent


@dataclass(frozen=True)
class TaxedApart:
    """The part of the total income that has a rate of its own, and the tax on it: the gains of §§111A, 112 and 112A, which `gains_by_rate` worked, and the
    30% of §§115BBI and 115BBC on a company registered as a charity."""
    income_paise: int = 0
    tax_paise: int = 0


NOTHING_APART = TaxedApart()


def _surcharge(income: int, ordinary_tax: int, apart: TaxedApart, brackets: tuple[SurchargeBracket, ...],
               tax_on: Callable[[int], int], top_rate_percent: int) -> tuple[int, int, int]:
    """(surcharge, the step it is limited at, how much lower it may be): the entity's own steps, on the tax on its gains too.

    With nothing taxed apart the tax at the step is a known figure and the relief is applied in full. Otherwise the Act does not say which of the income makes up the
    step's amount, so `surcharge_where_gains_are_capped` applies what every reading gives and names the rest."""
    if not apart.income_paise:
        return apply_surcharge_with_marginal_relief(income, ordinary_tax, brackets, None, tax_on), 0, 0
    _, step = resolve_surcharge_bracket(income, brackets, None)
    surcharge, may_be_less = surcharge_where_gains_are_capped(
        income, 0, ordinary_tax + apart.tax_paise, 0, brackets, None, 0, top_rate_percent, part_at_a_fixed_rate=True)
    return surcharge, step, may_be_less


def _split_by_manufacture(income: int, other_income_paise: Optional[int], rate: int, other_rate: int) -> tuple[int, int]:
    """(tax, the part at the other rate): 15% on what a new manufacturing company or society made and 22% on what it did not."""
    other = min(max(0, other_income_paise or 0), income)
    return other * other_rate // 100 + (income - other) * rate // 100, other


def _society_tax(total_income_paise: int, fy: Optional[str], regime: SocietyRegime, other_income_paise: Optional[int],
                 apart: TaxedApart = NOTHING_APART) -> "EntityTaxResult":
    """Paragraph B of the First Schedule, or the rate a co-operative society resident in India chose under §115BAD or §115BAE."""
    if fy is not None and fy not in RATES_BY_FY:
        raise ValueError(f"The rates for a co-operative society are not held for FY {fy}: only {', '.join(sorted(RATES_BY_FY))} have been read "
                         "against their Finance Act.")
    rates = entity_rates_for(fy)
    whole = max(0, total_income_paise)
    income = max(0, whole - apart.income_paise)
    flat = rates.concessional_surcharge_percent
    step = may_be_less = 0
    if regime == "normal":
        slabs = rates.society_slabs
        tax = slab_tax_paise(income, slabs)
        surcharge, step, may_be_less = _surcharge(whole, tax, apart, rates.society_surcharge, lambda inc: slab_tax_paise(inc, slabs), slabs[-1].rate_percent)
        rate = 0
        steps = " and ".join(f"{b.rate_percent}% above {rupee_whole_text(b.above_paise)}" for b in rates.society_surcharge)
        workings = ["A co-operative society is taxed at 10% up to ₹10,000, 20% up to ₹20,000 and 30% above it (First Schedule, Paragraph B), with surcharge of "
                    f"{steps}, and marginal relief at each step."]
    elif regime == "115BAD":
        rate = rates.s115bad_rate_percent
        tax = income * rate // 100
        surcharge = (tax + apart.tax_paise) * flat // 100
        workings = [f"§115BAD: {rate}%, with surcharge at a flat {flat}% whatever the income. The option, once used, applies to every later year."]
    else:
        if rates.s115bae_rate_percent is None:
            raise ValueError(f"Section 115BAE did not exist in FY {rates.fy}")          # the engine refuses it in words before it comes here
        rate, other_rate = rates.s115bae_rate_percent, rates.s115bae_other_income_rate_percent
        tax, other = _split_by_manufacture(income, other_income_paise, rate, other_rate)
        surcharge = (tax + apart.tax_paise) * flat // 100
        workings = [f"§115BAE: {rate}% for a new manufacturing society, with {other_rate}% on {rupee_text(other)} that is not from manufacture or is a short-term gain on an "
                    f"asset with no depreciation, and surcharge at a flat {flat}%."]
        if other_income_paise is None:
            workings.append("No income was stated that is not from manufacture. Such income is taxed at 22% with no expense deducted from it, so state it if there is any.")
    tax += apart.tax_paise
    cess = cess_paise(tax + surcharge, rates_for(rates.fy))
    return EntityTaxResult(
        surcharge_step_paise=step, surcharge_may_be_less_by_paise=may_be_less, entity="cooperative_society", regime=regime, fy=rates.fy, rate_percent=rate, tax_before_surcharge_paise=tax, surcharge_paise=surcharge, cess_paise=cess,
        total_tax_paise=tax + surcharge + cess, turnover_reference_fy=None, workings=tuple(workings))


@dataclass(frozen=True)
class EntityTaxResult:
    entity: str
    regime: str
    fy: str
    rate_percent: int
    tax_before_surcharge_paise: int
    surcharge_paise: int
    cess_paise: int
    total_tax_paise: int
    turnover_reference_fy: Optional[str]
    workings: tuple[str, ...]
    # Just above a step with a gain in the income (POST-A-962): the step, and what another reading of the Act's limit would take off.
    surcharge_step_paise: int = 0
    surcharge_may_be_less_by_paise: int = 0


@dataclass(frozen=True)
class _Charge:
    """How one entity's own rate is charged: the tax on an income, the surcharge steps or the flat surcharge, and the words for it."""
    rate: int
    tax_on: Callable[[int], int]
    brackets: tuple[SurchargeBracket, ...]
    workings: tuple[str, ...]
    flat_surcharge: Optional[int] = None
    reference_fy: Optional[str] = None


def _firm_charge(entity: EntityKind, rates: EntityTaxRates) -> _Charge:
    rate = rates.firm_rate_percent
    return _Charge(rate, lambda inc: inc * rate // 100, rates.firm_surcharge, (
        f"A {'partnership firm' if entity == 'firm' else 'limited liability partnership'} "
        f"is taxed at a flat {rate}% from the first rupee — no slabs and no "
        f"exemption limit.",))


def _company_charge(rates: EntityTaxRates, company_regime: CompanyRegime, turnover_in_reference_year_paise: Optional[int],
                    special_purpose_vehicle: Optional[bool], income: int, company_other_income_paise: Optional[int]) -> _Charge:
    workings: list[str] = []
    tax_on: Optional[Callable[[int], int]] = None
    ref_fy = turnover_reference_fy(rates.fy, rates)
    if company_regime == "115BAA":
        rate = rates.s115baa_rate_percent
        brackets: tuple[SurchargeBracket, ...] = ()
        spv_notes: list[str] = []
        flat_surcharge = _concessional_surcharge(rates, special_purpose_vehicle, spv_notes)
        workings.append(
            f"§115BAA: {rate}%, with surcharge at a flat "
            f"{flat_surcharge}% whatever the income."
        )
        workings.extend(spv_notes)
    elif company_regime == "115BAB":
        rate = rates.s115bab_rate_percent
        brackets = ()
        spv_notes = []
        flat_surcharge = _concessional_surcharge(rates, special_purpose_vehicle, spv_notes)
        workings.append(
            f"§115BAB: {rate}% for a new domestic manufacturing company, "
            f"with surcharge at a flat {flat_surcharge}%."
        )
        workings.extend(spv_notes)
        other_rate = rates.s115bab_other_income_rate_percent
        _, other = _split_by_manufacture(income, company_other_income_paise, rate, other_rate)
        if company_other_income_paise is None:
            workings.append("No income was stated that is not from manufacture. Such income, and a short-term gain on an asset with no depreciation, is taxed "
                            f"at {other_rate}% with no expense deducted from it, so state it if there is any.")
        elif other:
            workings.append(f"{rupee_text(other)} of it is not from manufacture, or is a short-term gain on an asset with no depreciation, and is taxed at "
                            f"{other_rate}%.")

        def _made_and_not(inc: int) -> int:
            return _split_by_manufacture(inc, company_other_income_paise, rates.s115bab_rate_percent, rates.s115bab_other_income_rate_percent)[0]
        tax_on = _made_and_not
    else:
        flat_surcharge = None
        brackets = rates.company_surcharge
        if turnover_in_reference_year_paise is None:
            rate = rates.company_rate_percent
            workings.append(
                f"Turnover for {ref_fy} was not supplied, so the "
                f"{rate}% rate applies. The "
                f"{rates.company_concessional_rate_percent}% rate has to be "
                f"established, not assumed."
            )
        elif turnover_in_reference_year_paise <= rates.company_turnover_limit_paise:
            rate = rates.company_concessional_rate_percent
            workings.append(
                f"Turnover for {ref_fy} of "
                f"{rupee_text(turnover_in_reference_year_paise)} is within the "
                f"{rupee_text(rates.company_turnover_limit_paise)} limit, so "
                f"{rate}% applies."
            )
        else:
            rate = rates.company_rate_percent
            workings.append(
                f"Turnover for {ref_fy} exceeds the "
                f"{rupee_text(rates.company_turnover_limit_paise)} limit, so "
                f"{rate}% applies."
            )
    return _Charge(rate, tax_on or (lambda inc: inc * rate // 100), brackets, tuple(workings), flat_surcharge, ref_fy)


def _foreign_company_charge(rates: EntityTaxRates, income: int, pre_1976_agreement_income_paise: Optional[int]) -> _Charge:
    workings: list[str] = []
    if rates.foreign_company_rate_percent is None or rates.foreign_company_legacy_agreement_rate_percent is None:
        raise ValueError(f"The rates for a company other than a domestic company are not held for FY {rates.fy}.")
    rate = rates.foreign_company_rate_percent
    legacy_rate = rates.foreign_company_legacy_agreement_rate_percent
    brackets = rates.foreign_company_surcharge
    legacy = min(max(0, pre_1976_agreement_income_paise or 0), income)

    def _split(inc: int) -> int:
        part = min(legacy, inc)
        return part * legacy_rate // 100 + (inc - part) * rate // 100
    workings.append(
        f"A company other than a domestic company is taxed at {rate}% of its total income (First Schedule, Paragraph E II),"
        f" with surcharge of {brackets[0].rate_percent}% above {rupee_text(brackets[0].above_paise)} and"
        f" {brackets[1].rate_percent}% above {rupee_text(brackets[1].above_paise)}, and marginal relief at both.")
    if pre_1976_agreement_income_paise is None:
        workings.append(
            f"No income was stated from royalties or fees for technical services under an agreement with the Government or"
            f" an Indian concern made before 1 April 1976 and approved by the Central Government; such income is taxed at"
            f" {legacy_rate}%, so state it if there is any.")
    elif legacy:
        workings.append(f"{rupee_text(legacy)} of royalties or fees under an approved agreement made before 1 April 1976 is"
                        f" taxed at {legacy_rate}% and the balance at {rate}%.")
    return _Charge(rate, _split, brackets, tuple(workings))


def compute_entity_tax(
    *,
    total_income_paise: int,
    entity: EntityKind,
    fy: Optional[str] = None,
    company_regime: CompanyRegime = "normal",
    turnover_in_reference_year_paise: Optional[int] = None,
    special_purpose_vehicle: Optional[bool] = None,
    pre_1976_agreement_income_paise: Optional[int] = None,
    society_regime: SocietyRegime = "normal",
    society_other_income_paise: Optional[int] = None,
    company_other_income_paise: Optional[int] = None,
    apart: TaxedApart = NOTHING_APART,
) -> EntityTaxResult:
    """Tax for a firm, an LLP, a company or a co-operative society.

    `turnover_in_reference_year_paise` is the turnover of the year
    turnover_reference_fy names — NOT of the year being taxed. When it is not
    supplied for a normal-regime company the higher 30% rate is used, because
    the concession has to be established rather than assumed: guessing the
    lower rate understates a liability, which is the direction that produces a
    demand notice.

    `total_income_paise` is the whole, the gains included: the surcharge steps are measured on it, and the entity's own rate is charged on what is left
    without them. `company_other_income_paise` is what a §115BAB company did not make, for its 22%.

    `special_purpose_vehicle` says whether a s. 200 or s. 201 company is a special purpose vehicle of a business trust
    (Schedule V Note 2): from FY 2026-27 one is surcharged at 25% and every other at 10% (POST-A-654). None means nobody said;
    the 10% row is applied and the working says so in words, with what it would be otherwise.
    """
    if entity == "cooperative_society":
        return _society_tax(total_income_paise, fy, society_regime, society_other_income_paise, apart)
    if entity == "foreign_company" and fy is not None and fy not in RATES_BY_FY:
        # Never the latest year's rates for a year nobody read: the fallback below would apply them silently.
        raise ValueError(f"The rates for a company other than a domestic company are not held for FY {fy}: only "
                         f"{', '.join(sorted(RATES_BY_FY))} have been read against their Finance Act.")
    if entity == "foreign_company" and apart.income_paise:
        raise ValueError("The capital gains of a company other than a domestic company are not worked here: section 112 has rates of its own for them.")
    rates = entity_rates_for(fy)
    whole = max(0, total_income_paise)
    income = max(0, whole - apart.income_paise)
    if entity in ("firm", "llp"):
        charge = _firm_charge(entity, rates)
    elif entity == "domestic_company":
        charge = _company_charge(rates, company_regime, turnover_in_reference_year_paise, special_purpose_vehicle, income, company_other_income_paise)
    elif entity == "foreign_company":
        charge = _foreign_company_charge(rates, income, pre_1976_agreement_income_paise)
    else:
        raise ValueError(f"{entity!r} is not an entity this module rates")

    tax = charge.tax_on(income)
    step = may_be_less = 0
    if charge.flat_surcharge is not None:
        # Flat and unconditional, so no marginal relief: there is no threshold
        # to be pushed over.
        surcharge = (tax + apart.tax_paise) * charge.flat_surcharge // 100
    else:
        surcharge, step, may_be_less = _surcharge(whole, tax, apart, charge.brackets, charge.tax_on, charge.rate)
    tax += apart.tax_paise

    cess = cess_paise(tax + surcharge, rates_for(rates.fy))
    return EntityTaxResult(
        entity=entity,
        regime=company_regime if entity == "domestic_company" else "flat",
        fy=rates.fy,
        rate_percent=charge.rate,
        tax_before_surcharge_paise=tax,
        surcharge_paise=surcharge,
        cess_paise=cess,
        total_tax_paise=tax + surcharge + cess,
        turnover_reference_fy=charge.reference_fy,
        workings=charge.workings,
        surcharge_step_paise=step,
        surcharge_may_be_less_by_paise=may_be_less,
    )
