"""
FY-versioned individual income-tax statutory rates — single source of truth.

IT Act 1961: Section 115BAC (new regime slabs), Section 16(ia) (standard
deduction), Section 87A (rebate), Section 2(29C) read with the Finance Act's
Part I First Schedule (surcharge), Section 111A/112A/112 (capital gains
rates, exemption, and surcharge cap).

Before this module, the same slab/rebate/surcharge numbers were hand-copied
into five independent places (domain/income_tax/itr_engine.py,
routers/payroll.py, and three frontend TypeScript files) and had already
drifted out of sync with each other (some FY 2024-25, some FY 2025-26,
one — apps/web/app/income-tax/deductions/page.tsx — with a 10x paise/rupee
scaling bug, audit finding F18). Every backend consumer now reads from
RATES_BY_FY below; frontend consumers should call a backend endpoint rather
than re-implement slabs (CLAUDE.md: zero business logic in the frontend).

All monetary values in integer paise. Never float.

VERIFICATION STATUS — read before relying on this for a real filing or a real
payroll run. FY 2021-22 to FY 2026-27 are each read off the stored primary texts. FY 2021-22 and FY 2022-23 (added 31-12-2026,
POST-A-959, for an updated return): the Finance Acts 2022 and 2023, as each entry's own comment lists and
`tests/test_the_rates_of_fy_2021_22_and_2022_23_are_their_finance_acts.py` holds. FY 2023-24 and FY 2024-25 (added 25-12-2026,
POST-A-721): the Finance Act 2023, the Finance (No. 2) Act 2024 and the Finance Act 2025, as each entry's own comment lists and
`tests/test_the_rates_of_fy_2023_24_and_2024_25_are_their_finance_acts.py` holds; FY 2024-25 carries the capital-gains rates
of both sides of 23-07-2024 (`capital_gains_before_split`). FY 2025-26: the new-regime table
s.115BAC(1A)(iii) takes from the Finance Act 2025, s.87A as that Act's s.20 amended it, and Paragraph A of Part III of its
First Schedule for the old-regime slabs and the surcharge (`docs/compliance/sources/income-tax/finance-act-2025.txt`, read
again on 17-12-2026 for the no-assumption sweep, POST-A-732, and held by
`tests/test_fy_2025_26_rates_are_the_finance_act_2025s.py`). FY 2026-27: the Income-tax Act 2025 and the Finance Act 2026, as
the entry's own comment lists. A year the registry does not hold is answered with the latest held year's figures and the
answer says so (`fy_rate_gap`); `RATES_BY_FY[fy].verified` is False for an entry carried forward rather than read. A CA
firm relying on such an entry MUST confirm it against that year's Finance Act before filing or withholding on it; updating it
is a pure data change.
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date

from core.ist_clock import ist_fy_label
from domain.money_sentence import rupee_whole_text


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SlabBracket:
    """A progressive tax bracket. upto_paise=None means "and above" (top rate)."""
    upto_paise: int | None
    rate_percent: int


@dataclass(frozen=True)
class RebateRule:
    """Section 87A: full rebate (tax reduced to nil) up to threshold_paise total
    income, capped at max_rebate_paise.

    marginal_relief applies ONLY where the statute grants it: the proviso added
    by Finance Act 2023 (and re-based by Finance Act 2025) is expressly
    conditioned on income chargeable under Section 115BAC(1A) — the NEW regime.
    The old-regime rebate has no such proviso and is a hard cliff: total income
    of ₹5,00,001 loses the entire ₹12,500 rebate and pays full slab tax."""
    threshold_paise: int
    max_rebate_paise: int
    marginal_relief: bool
    # The SECOND proviso to s.87A: "the deduction under the first proviso, shall not exceed the amount of income-tax payable as per
    # the rates provided in sub-section (1A) of section 115BAC". The Finance Act 2025 inserted it with effect from 1-4-2026
    # (ita-1961-s87A.txt, footnote 5), so it reaches the new regime from FY 2025-26 (the 2025 Act's s.156(3) from 2026-27) and no
    # earlier year, and never the old regime, whose rebate has no proviso at all.
    #
    # The new regime of FY 2023-24 and FY 2024-25 has the same limit by the DEPARTMENT'S OWN FORM, not by the proviso: the ITR-2
    # workbooks of both years take the rebate off the tax at the slab rates alone, and the later one says so in a message
    # (itr2-utilities-rebate-87a-ay-2024-25-and-2025-26.txt, POST-A-871). `slab_tax_cap_is_the_departments` says which it is, so
    # the engine can name the other reading.
    capped_at_slab_tax: bool = False
    slab_tax_cap_is_the_departments: bool = False


@dataclass(frozen=True)
class CapitalGainsBeforeSplit:
    """The rates on a transfer made BEFORE `transfers_before`, in a year whose Finance Act changed them part-way.

    Only FY 2024-25 has one: the Finance (No. 2) Act 2024 (ss.29 to 31) substituted the charging words of ss.111A, 112 and 112A
    "with effect from the 23rd day of July, 2024", each as two limbs, "(a) ... for any transfer which takes place before the 23rd
    day of July, 2024; and (b) ... on or after". The entry's own three rates are limb (b)'s; these are limb (a)'s. The s.112A
    exemption is one figure for the whole year ("the limit ... shall apply on aggregate of the long-term capital gains under
    sub-clauses (a) and (b)"), so it stays on the entry."""
    transfers_before: date
    stcg_111a_rate_bps: int
    ltcg_112a_rate_bps: int
    ltcg_112_other_rate_bps: int


@dataclass(frozen=True)
class SurchargeBracket:
    """Surcharge applies once total income STRICTLY EXCEEDS above_paise.

    `leaves_out_capped_income`: the step is tested on the total income "excluding the income by way of dividend or income under
    the provisions of sections 111A, 112 and 112A" (Finance Act 2025, First Schedule Part I Paragraph A clauses (c) and (d);
    Finance Act 2026, Part I-A Paragraph F Table 1 Sl. No. 1 (iii) and (iv)). It is true of the individual ladder's 25% and 37%
    steps and of no other; an income those steps leave out is charged 15% instead (clause (e); (v))."""
    above_paise: int
    rate_percent: int
    leaves_out_capped_income: bool = False


@dataclass(frozen=True)
class FYTaxRates:
    fy: str  # "2025-26"
    verified: bool  # False = carried forward pending confirmation, see module docstring

    new_regime_slabs: tuple[SlabBracket, ...]
    old_regime_slabs_general: tuple[SlabBracket, ...]        # non-senior, < 60
    old_regime_slabs_senior: tuple[SlabBracket, ...]         # 60–79
    old_regime_slabs_very_senior: tuple[SlabBracket, ...]    # 80+

    new_regime_standard_deduction_paise: int   # Section 16(ia)
    old_regime_standard_deduction_paise: int

    new_regime_rebate: RebateRule
    old_regime_rebate: RebateRule

    surcharge_brackets: tuple[SurchargeBracket, ...]  # ordinary-income surcharge, both regimes
    new_regime_surcharge_cap_percent: int  # new regime never exceeds this (Finance Act 2023 dropped its 37% slab)

    # Surcharge on tax attributable to capital gains under Sections 111A
    # (STCG, listed equity), 112A (LTCG, listed equity) and — since Finance
    # Act 2022 — 112 (LTCG, ANY asset) is capped at this rate, even when the
    # assessee's overall income surcharge bracket is higher.
    capital_gains_surcharge_cap_percent: int

    # Capital gains tax rates (rates in basis points — 1250 = 12.50% — since
    # 112A/112 are not whole-percent rates). R3.1: migrated out of
    # itr_engine.py, where they lived as inline constants outside this
    # registry.
    stcg_111a_rate_bps: int          # Section 111A: STCG, listed equity (Budget 2024: 20%)
    ltcg_112a_rate_bps: int          # Section 112A: LTCG, listed equity (Budget 2024: 12.5%)
    ltcg_112a_exemption_paise: int   # Section 112A exemption threshold (₹1,25,000)
    ltcg_112_other_rate_bps: int     # Section 112: LTCG, any other asset (post-Budget 2024: 12.5%)

    cess_percent: int  # Health and Education Cess, on (tax + surcharge)

    # A year whose capital-gains rates changed on a day inside it carries the rates BEFORE that day here; None for every other
    # year. A reader of the three rates above must ask this first: in such a year they are the rates from that day on.
    capital_gains_before_split: CapitalGainsBeforeSplit | None = None

    # FACTS OF THE YEARS BEFORE FY 2023-24 (POST-A-959), each at the value every later year has.
    # The new regime was a person's own OPTION and the old one applied without it: s.115BAC(1), "a person, being an individual or a
    # Hindu undivided family ... at the option of such person", for the assessment years beginning 1-4-2021 to 1-4-2023.
    new_regime_is_an_option: bool = False
    # Whether the gains of s.112 are among those whose surcharge stops at 15% and which the 25% and 37% steps leave out. The Finance
    # Act 2022's Part I (AY 2022-23) names dividend, s.111A and s.112A alone; the Finance Act 2023's (AY 2023-24) added s.112.
    s112_gains_are_capped: bool = True
    # Whether an association of persons with only companies as its members stops at 15% on the whole of its tax: in every First Schedule
    # from the Finance Act 2023's (AY 2023-24), and not in the Finance Act 2022's Part I.
    aop_of_companies_is_capped: bool = True
    # The surcharge ladder as the Act PRINTS it, where that is not the one charged here (FY 2021-22, `surcharge_printed_otherwise`).
    surcharge_brackets_as_printed: tuple[SurchargeBracket, ...] | None = None


# ── The old-regime slabs, unchanged across the six years held ─────────────────
# Read in each year's own Finance Act, First Schedule, Part I, Paragraph A, items (I), (II) and (III): the Finance Act 2022 for AY
# 2022-23 (finance-act-2022.txt), the Finance Act 2023 for AY 2023-24 (finance-act-2023.txt), the Finance (No. 2) Act
# 2024 for AY 2024-25 (finance-no-2-act-2024.txt), the Finance Act 2025 for AY 2025-26 and its Part III for FY 2025-26
# (finance-act-2025.txt), and the Finance Act 2026's Part I-B for 2026-27. One tuple each, so the six entries cannot drift.
_OLD_SLABS_GENERAL = (
    SlabBracket(250_000_00, 0),
    SlabBracket(500_000_00, 5),
    SlabBracket(1_000_000_00, 20),
    SlabBracket(None, 30),
)
_OLD_SLABS_SENIOR = (
    SlabBracket(300_000_00, 0),
    SlabBracket(500_000_00, 5),
    SlabBracket(1_000_000_00, 20),
    SlabBracket(None, 30),
)
_OLD_SLABS_VERY_SENIOR = (
    SlabBracket(500_000_00, 0),
    SlabBracket(1_000_000_00, 20),
    SlabBracket(None, 30),
)
# The surcharge ladder of Paragraph A, the same words in each of the Acts from the Finance Act 2023 on: 10% above Rs 50 lakh, 15% above Rs 1 crore, and
# 25% above Rs 2 crore and 37% above Rs 5 crore on a total income "excluding the income by way of dividend or income under the
# provisions of section 111A, section 112 and section 112A".
_SURCHARGE_PARAGRAPH_A = (
    SurchargeBracket(5_000_000_00, 10),
    SurchargeBracket(10_000_000_00, 15),
    SurchargeBracket(20_000_000_00, 25, leaves_out_capped_income=True),
    SurchargeBracket(50_000_000_00, 37, leaves_out_capped_income=True),
)
# s.115BAC(1), the Table: from FY 2020-21 until sub-section (1A) took its place from FY 2023-24 (ita-1961-s115BAC.txt).
_NEW_SLABS_115BAC_1 = (
    SlabBracket(250_000_00, 0), SlabBracket(500_000_00, 5), SlabBracket(750_000_00, 10), SlabBracket(1_000_000_00, 15),
    SlabBracket(1_250_000_00, 20), SlabBracket(1_500_000_00, 25), SlabBracket(None, 30))
# s.87A's main limb: Rs 5 lakh, Rs 12,500, no proviso (ita-1961-s87A.txt). It is the old regime's from FY 2023-24 and both regimes'
# before, because the proviso for the new one was inserted only with effect from 1-4-2024.
_OLD_REBATE = RebateRule(threshold_paise=500_000_00, max_rebate_paise=12_500_00, marginal_relief=False)
# The first proviso as the Finance Act 2023 (s.44) inserted it with effect from 1-4-2024: Rs 7 lakh, Rs 25,000, and clause (b)'s
# marginal relief. It stood so for AY 2024-25 and AY 2025-26; the Finance Act 2025 put "twelve" and "sixty" in its place, and
# added the second proviso, only with effect from 1-4-2026 (ita-1961-s87A.txt, footnotes 2 to 5). The limit to the slab tax in
# these two years is the Department's return form's (see `RebateRule.capped_at_slab_tax`).
_NEW_REBATE_FA_2023 = RebateRule(threshold_paise=700_000_00, max_rebate_paise=25_000_00, marginal_relief=True,
                                 capped_at_slab_tax=True, slab_tax_cap_is_the_departments=True)


# ── FY 2021-22 (AY 2022-23) and FY 2022-23 (AY 2023-24) — VERIFIED 31-12-2026 (POST-A-959) ──
# Held for an UPDATED RETURN: s.139(8A) allows one for forty-eight months from the end of the assessment year, so of FY 2021-22 to
# 31-03-2027 and of FY 2022-23 to 31-03-2028. Each figure in the provision that charges it (docs/compliance/sources/income-tax/):
#   old-regime slabs ........ Finance Act 2022 s.2(1) ("for the assessment year commencing on the 1st day of April, 2022") and Finance
#                             Act 2023 s.2(1) ("... 2023"), each with First Schedule Part I Paragraph A
#   new-regime slabs ........ s.115BAC(1), the Table, "beginning on or after the 1st day of April, 2021 but before the 1st day of April,
#                             2024", at the person's option (ita-1961-s115BAC.txt)
#   standard deduction ...... Rs 50,000 in the old regime (s.16(ia)). NIL in the new: until sub-section (2) was rewritten from
#                             1-4-2024 (Finance Act 2023 s.52(C)) it gave up the whole of section 16, and the Department's own rules
#                             for the ITR-3 and ITR-4 of both years say so ("If opted for tax regime u/s 115BAC, following allowances
#                             cannot be claimed: (I) Standard allowance u/s 16(ia)";
#                             itr-utilities-ay-2022-23-and-2023-24.txt)
#   rebate .................. s.87A's main limb in both regimes; its proviso begins on 1-4-2024 (Finance Act 2023 s.44)
#   surcharge ............... Paragraph A, for income under s.115BAC too (a proviso to s.2(3) of each Act: "as provided in Paragraph A"),
#                             so the new regime had no 25% top. AY 2023-24 is the ladder of the later years. AY 2022-23 differs twice:
#                             it limits the surcharge on dividend and on s.111A and s.112A gains, NOT s.112's; and see below.
#   capital gains ........... s.111A 15%, s.112A 10% above Rs 1 lakh, s.112 20%: the limbs for a transfer before 23-07-2024
#   cess .................... 4% (s.2(11) of each Act)
# THE 37% OF FY 2021-22. Part I of the Finance Act 2022 prints "exceeding five crore rupees, at the rate of thirty-five per cent."
# (the Gazette copy, the Department's and the Bill's alike). The same Act's s.2(3) gives thirty-seven for the same persons' income
# taxed at special rates, Part III of the Finance Act 2021 gives thirty-seven for the tax deducted and paid in advance in that very
# year, and the Department's ITR-2 workbook for AY 2022-23 (V1.13, June 2026) charges 0.37 (itr-utilities-ay-2022-23-and-2023-24.txt).
# The rate the Department charges is used, and the answer says what the printed one would take off (`surcharge_printed_otherwise`).

_FY_2022_23 = FYTaxRates(
    fy="2022-23",
    verified=True,
    new_regime_slabs=_NEW_SLABS_115BAC_1,
    old_regime_slabs_general=_OLD_SLABS_GENERAL,
    old_regime_slabs_senior=_OLD_SLABS_SENIOR,
    old_regime_slabs_very_senior=_OLD_SLABS_VERY_SENIOR,
    new_regime_standard_deduction_paise=0,
    old_regime_standard_deduction_paise=50_000_00,
    new_regime_rebate=_OLD_REBATE,
    old_regime_rebate=_OLD_REBATE,
    surcharge_brackets=_SURCHARGE_PARAGRAPH_A,
    new_regime_surcharge_cap_percent=37,
    capital_gains_surcharge_cap_percent=15,
    stcg_111a_rate_bps=1500,
    ltcg_112a_rate_bps=1000,
    ltcg_112a_exemption_paise=100_000_00,
    ltcg_112_other_rate_bps=2000,
    cess_percent=4,
    new_regime_is_an_option=True,
)
_FY_2021_22 = replace(
    _FY_2022_23, fy="2021-22", s112_gains_are_capped=False, aop_of_companies_is_capped=False,
    surcharge_brackets_as_printed=(*_SURCHARGE_PARAGRAPH_A[:-1],
                                   SurchargeBracket(50_000_000_00, 35, leaves_out_capped_income=True)))


# ── FY 2023-24 (AY 2024-25) — VERIFIED 25-12-2026 ───────────────────────────────
# Read off the stored texts (docs/compliance/sources/income-tax/), each figure in the provision that charges it:
#   new-regime slabs ........ s.115BAC(1A)(i), "for any previous year relevant to the assessment year beginning on the 1st day
#                             of April, 2024" (ita-1961-s115BAC.txt)
#   old-regime slabs ........ Finance (No. 2) Act 2024, s.2(1) ("for the assessment year commencing on the 1st day of April,
#                             2024") and First Schedule Part I Paragraph A
#   standard deduction ...... Rs 50,000 in both: s.16(ia)'s "fifty thousand rupees", and s.115BAC(2)(i) as the Finance Act 2023
#                             (s.52(C), with effect from 1-4-2024) wrote it for sub-section (1A) leaves out of s.16 only
#                             "clause (ii) or clause (iii)" (finance-act-2023.txt)
#   rebate .................. s.87A (Rs 5 lakh / Rs 12,500) and the proviso the Finance Act 2023's s.44 inserted with effect
#                             from 1-4-2024 (Rs 7 lakh / Rs 25,000, marginal relief); no second proviso yet
#   surcharge ............... Paragraph A (10/15/25/37%, 15% on dividend and ss.111A/112/112A income); for income chargeable
#                             under s.115BAC(1A), the proviso to s.2(3) of the Finance (No. 2) Act 2024, whose top step is
#                             "exceeding two crore rupees, at the rate of twenty-five per cent."
#   capital gains ........... s.111A 15% and s.112 20% (the limbs "for any transfer which takes place before the 23rd day of
#                             July, 2024"); s.112A 10% on gains "exceeding one lakh rupees" (the Finance Act 2018's s.33, which
#                             inserted the section, finance-act-2018-s33-section-112A.txt; the Finance Act 2023's Part II
#                             states the same figure for the year, "long-term capital gains referred to in section 112A
#                             exceeding one lakh rupees")
#   cess .................... Finance (No. 2) Act 2024 s.2(11): 4%
# NOT IN THIS ENTRY, because one rate per section cannot hold it: the proviso to s.112(1) that limits the tax on listed
# securities and zero coupon bonds to 10% of the gain before indexation, and s.112(1)(c)(iii)'s 10% for a non-resident's
# unlisted securities. `itr_engine` charges s.112's 20% and says so.

_FY_2023_24 = FYTaxRates(
    fy="2023-24",
    verified=True,
    new_regime_slabs=(
        SlabBracket(300_000_00, 0),
        SlabBracket(600_000_00, 5),
        SlabBracket(900_000_00, 10),
        SlabBracket(1_200_000_00, 15),
        SlabBracket(1_500_000_00, 20),
        SlabBracket(None, 30),
    ),
    old_regime_slabs_general=_OLD_SLABS_GENERAL,
    old_regime_slabs_senior=_OLD_SLABS_SENIOR,
    old_regime_slabs_very_senior=_OLD_SLABS_VERY_SENIOR,
    new_regime_standard_deduction_paise=50_000_00,
    old_regime_standard_deduction_paise=50_000_00,
    new_regime_rebate=_NEW_REBATE_FA_2023,
    old_regime_rebate=_OLD_REBATE,
    surcharge_brackets=_SURCHARGE_PARAGRAPH_A,
    new_regime_surcharge_cap_percent=25,
    capital_gains_surcharge_cap_percent=15,
    stcg_111a_rate_bps=1500,
    ltcg_112a_rate_bps=1000,
    ltcg_112a_exemption_paise=100_000_00,
    ltcg_112_other_rate_bps=2000,
    cess_percent=4,
)


# ── FY 2024-25 (AY 2025-26) — VERIFIED 25-12-2026 ───────────────────────────────
#   new-regime slabs ........ s.115BAC(1A)(ii), "the assessment year beginning on the 1st day of April, 2025"
#   old-regime slabs ........ Finance Act 2025, s.2(1) ("for the assessment year commencing on the 1st April, 2025") and First
#                             Schedule Part I Paragraph A (finance-act-2025.txt)
#   standard deduction ...... Rs 75,000 under the new regime: the proviso the Finance (No. 2) Act 2024 (s.10, with effect from
#                             1-4-2025) put into s.16(ia), for income-tax "computed under clause (ii) of sub-section (1A) of
#                             section 115BAC"; Rs 50,000 otherwise
#   rebate .................. as FY 2023-24: "seven" and "twenty-five" stood until 1-4-2026
#   surcharge ............... Paragraph A as above; for s.115BAC(1A) income the proviso to s.2(3) of the Finance Act 2025, top
#                             step 25%
#   capital gains ........... TWO RATES, by the day of transfer (Finance (No. 2) Act 2024 ss.29 to 31, with effect from
#                             23-07-2024): s.111A 15% before and 20% from that day, s.112A 10% and 12.5%, s.112 20% and 12.5%.
#                             s.112A's exemption is Rs 1,25,000 on the aggregate of both limbs.
#   cess .................... Finance Act 2025 s.2(11): 4%
# The s.112(1) proviso's 10% and s.112(1)(c)(iii)'s 10% reach a transfer before 23-07-2024 and are not held, as for FY 2023-24.

_FY_2024_25 = FYTaxRates(
    fy="2024-25",
    verified=True,
    new_regime_slabs=(
        SlabBracket(300_000_00, 0),
        SlabBracket(700_000_00, 5),
        SlabBracket(1_000_000_00, 10),
        SlabBracket(1_200_000_00, 15),
        SlabBracket(1_500_000_00, 20),
        SlabBracket(None, 30),
    ),
    old_regime_slabs_general=_OLD_SLABS_GENERAL,
    old_regime_slabs_senior=_OLD_SLABS_SENIOR,
    old_regime_slabs_very_senior=_OLD_SLABS_VERY_SENIOR,
    new_regime_standard_deduction_paise=75_000_00,
    old_regime_standard_deduction_paise=50_000_00,
    new_regime_rebate=_NEW_REBATE_FA_2023,
    old_regime_rebate=_OLD_REBATE,
    surcharge_brackets=_SURCHARGE_PARAGRAPH_A,
    new_regime_surcharge_cap_percent=25,
    capital_gains_surcharge_cap_percent=15,
    stcg_111a_rate_bps=2000,
    ltcg_112a_rate_bps=1250,
    ltcg_112a_exemption_paise=125_000_00,
    ltcg_112_other_rate_bps=1250,
    cess_percent=4,
    capital_gains_before_split=CapitalGainsBeforeSplit(
        transfers_before=date(2024, 7, 23),
        stcg_111a_rate_bps=1500,
        ltcg_112a_rate_bps=1000,
        ltcg_112_other_rate_bps=2000,
    ),
)


# ── FY 2025-26 (Finance Act 2025 / Budget 2025, Feb 2025) — VERIFIED ─────────

_FY_2025_26 = FYTaxRates(
    fy="2025-26",
    verified=True,
    new_regime_slabs=(
        SlabBracket(400_000_00, 0),
        SlabBracket(800_000_00, 5),
        SlabBracket(1_200_000_00, 10),
        SlabBracket(1_600_000_00, 15),
        SlabBracket(2_000_000_00, 20),
        SlabBracket(2_400_000_00, 25),
        SlabBracket(None, 30),
    ),
    old_regime_slabs_general=_OLD_SLABS_GENERAL,
    old_regime_slabs_senior=_OLD_SLABS_SENIOR,
    old_regime_slabs_very_senior=_OLD_SLABS_VERY_SENIOR,
    new_regime_standard_deduction_paise=75_000_00,
    old_regime_standard_deduction_paise=50_000_00,
    new_regime_rebate=RebateRule(threshold_paise=1_200_000_00, max_rebate_paise=60_000_00,
                                 marginal_relief=True,    # 115BAC(1A) proviso, FA 2025
                                 capped_at_slab_tax=True),  # the second proviso, from this year
    old_regime_rebate=_OLD_REBATE,  # statutory hard cliff — no proviso
    surcharge_brackets=_SURCHARGE_PARAGRAPH_A,
    new_regime_surcharge_cap_percent=25,
    capital_gains_surcharge_cap_percent=15,
    stcg_111a_rate_bps=2000,
    ltcg_112a_rate_bps=1250,
    ltcg_112a_exemption_paise=125_000_00,
    ltcg_112_other_rate_bps=1250,
    cess_percent=4,
)


# ── FY 2026-27 (tax year 2026-27, the Income-tax Act 2025) — VERIFIED 05-12-2026 ─
# Read against the Finance Act 2026 and the Income-tax Act 2025 the owner
# supplied (docs/compliance/sources/income-tax/). Every figure is the same as FY 2025-26, and each was
# found in the text rather than assumed:
#   new-regime slabs ........ 2025 Act s. 202(1) Table (the Finance Act's s. 56
#                             amends only s. 202(2)(a), omitting sub-clause (iii))
#   old-regime slabs ........ Finance Act 2026, First Schedule Part I-B Paragraph A
#                             (and Part III Paragraph A for salary TDS and advance tax)
#   standard deduction ...... 2025 Act s. 19(1) Table Sl. No. 2: Rs 75,000 under
#                             s. 202(1), Rs 50,000 otherwise
#   rebate .................. 2025 Act s. 156(1) (Rs 5 lakh / Rs 12,500, no relief)
#                             and s. 156(2) (Rs 12 lakh / Rs 60,000, marginal relief)
#   surcharge ............... Part I-B Paragraph F Table 1 Sl. No. 1 (10/15/25/37%,
#                             capital gains and dividend capped at 15%); for income
#                             under s. 202, Finance Act s. 3(4)(b) Table Sl. No. 10,
#                             whose top rate is 25%
#   capital gains ........... 2025 Act s. 196 (20%), s. 197 (12.5%), s. 198 (12.5%
#                             above Rs 1,25,000); none amended by the Finance Act
#   cess .................... Finance Act 2026 s. 3(15) and (16): 4%

_FY_2026_27 = FYTaxRates(
    fy="2026-27",
    verified=True,
    new_regime_slabs=_FY_2025_26.new_regime_slabs,
    old_regime_slabs_general=_FY_2025_26.old_regime_slabs_general,
    old_regime_slabs_senior=_FY_2025_26.old_regime_slabs_senior,
    old_regime_slabs_very_senior=_FY_2025_26.old_regime_slabs_very_senior,
    new_regime_standard_deduction_paise=_FY_2025_26.new_regime_standard_deduction_paise,
    old_regime_standard_deduction_paise=_FY_2025_26.old_regime_standard_deduction_paise,
    new_regime_rebate=_FY_2025_26.new_regime_rebate,
    old_regime_rebate=_FY_2025_26.old_regime_rebate,
    surcharge_brackets=_FY_2025_26.surcharge_brackets,
    new_regime_surcharge_cap_percent=_FY_2025_26.new_regime_surcharge_cap_percent,
    capital_gains_surcharge_cap_percent=_FY_2025_26.capital_gains_surcharge_cap_percent,
    stcg_111a_rate_bps=_FY_2025_26.stcg_111a_rate_bps,
    ltcg_112a_rate_bps=_FY_2025_26.ltcg_112a_rate_bps,
    ltcg_112a_exemption_paise=_FY_2025_26.ltcg_112a_exemption_paise,
    ltcg_112_other_rate_bps=_FY_2025_26.ltcg_112_other_rate_bps,
    cess_percent=_FY_2025_26.cess_percent,
)

RATES_BY_FY: dict[str, FYTaxRates] = {
    "2021-22": _FY_2021_22,
    "2022-23": _FY_2022_23,
    "2023-24": _FY_2023_24,
    "2024-25": _FY_2024_25,
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

LATEST_VERIFIED_FY = "2026-27"


def current_fy(today: date | None = None) -> str:
    """Indian FY runs April 1 – March 31."""
    return ist_fy_label(today)


class YearNotHeld(ValueError):
    """A year whose own rates are not held, and for which no provision says whose to take instead. Its words are for a person."""


def awaits_its_finance_act(fy: str) -> bool:
    """Whether this is the year straight after the last one held, the one year for which the law itself says what stands in for its rates:
    s.294 of the 1961 Act and s.530 of the 2025 Act (read 2-1-2027, POST-A-998)."""
    return fy == ist_fy_label(date(int(max(RATES_BY_FY)[:4]) + 1, 4, 1))


def rates_for(fy: str | None = None) -> FYTaxRates:
    """Rates for the given FY string ("2025-26"), defaulting to the current FY.

    A year not held is answered with another year's rates ONLY where the law does so: the year straight after the last one held, until its Finance
    Act is in force (`awaits_its_finance_act`; the returned object reports its own fy and `fy_rate_gap` says what was done). Any other year
    is refused: a return of FY 2018-19 worked at FY 2026-27's slabs is nobody's tax, and a warning beside the figure did not make it one."""
    return RATES_BY_FY[year_to_work_at(fy, RATES_BY_FY, "income-tax rates")]


def year_to_work_at(fy: str | None, held: Collection[str], what: str) -> str:
    """The held year whose figures a request for `fy` is worked at: its own; the latest one, for the year that awaits its Finance Act; or a refusal.
    The firm and company rates, the presumptive limits, the minimum tax and the audit limits are all charged by year as the slabs are, and ask this too."""
    asked = fy or current_fy()
    if asked in held:
        return asked
    if awaits_its_finance_act(asked) and (before := max(RATES_BY_FY)) in held:
        return before
    raise YearNotHeld(not_held_sentence(asked, what, held))


def not_held_sentence(fy: str, what: str, held: Collection[str]) -> str:
    return f"No {what} are held for FY {fy}, so nothing is worked out for it. The years held are FY {min(held)} to FY {max(held)}."


def fy_rate_gap(fy: str | None = None) -> str | None:
    """The sentence naming what could not be confirmed for this year's income-tax
    rates, or None. The TDS registry's `section_rates.fy_rate_gap`, for slabs.

    THREE SENTENCES, because they are three problems. The year straight after
    the last one held is charged by the Act's own rule until its Finance Act is
    in force: the preceding year's rates or the Bill's, whichever favours the
    assessee (s.294; s.530 of the 2025 Act). Any other year not held has no
    figure at all (`rates_for` refuses it). A year held but
    unverified (FY 2026-27 until 05-12-2026) is a year's own table, carried forward on
    the assumption that the Finance Act changed nothing and not yet read against
    it. Both used to live inline in `itr_engine._stamp_rate_provenance`, and only
    the first was ever said in words: the second returned `rates_verified:
    False` with an empty `warnings`, and payroll — which withholds §192 tax at
    these very rates and never read the flag — said nothing at all (PAYROLL-09).
    """
    key = (fy or "").strip() or current_fy()
    entry = RATES_BY_FY.get(key)
    if entry is None:
        if awaits_its_finance_act(key):
            return (
                f"The Finance Act for FY {key} is not held here, so this is worked at FY {max(RATES_BY_FY)}'s rates and is not final. Until the "
                f"year's own Act is in force, section 530 of the Income-tax Act 2025 charges the preceding year's rates or those in the Bill before "
                f"Parliament, whichever is more favourable to the assessee. The Bill has not been read here.")
        return not_held_sentence(key, "income-tax rates", RATES_BY_FY)
    if not entry.verified:
        return (
            f"FY {key} rates were carried forward from FY "
            f"{LATEST_VERIFIED_FY} on the assumption that the Finance Act changed "
            f"nothing, and have not been read against that year's Finance Act. "
            f"Slabs, surcharge, rebate and the entity and minimum-tax rates all "
            f"move by Finance Act, so treat every figure as indicative until FY "
            f"{key} is verified.")
    return None


def new_regime_is_the_default(fy: str | None = None) -> bool:
    """Whether a person who chose nothing is on the new regime in this year: true from FY 2023-24 (s.115BAC(1A)), false in the two
    earlier years held, whose new regime was an option (s.115BAC(1); Circular 24/2022 para 3.1 on an employer told nothing)."""
    return not rates_for(fy).new_regime_is_an_option


def surcharge_printed_otherwise(fy: str | None, total_income_paise: int, capped_income_paise: int = 0) -> str | None:
    """The sentence for an income whose surcharge rate the year's Act prints differently from the one charged here, or None."""
    rates = RATES_BY_FY.get(fy or current_fy())      # a year this module does not hold has no two prints here to compare (an arrear's earlier years are `arrears`' own)
    if rates is None or rates.surcharge_brackets_as_printed is None:
        return None
    charged, step = resolve_surcharge_bracket(total_income_paise, rates.surcharge_brackets, None, capped_income_paise=capped_income_paise)
    printed, _ = resolve_surcharge_bracket(total_income_paise, rates.surcharge_brackets_as_printed, None, capped_income_paise=capped_income_paise)
    if charged == printed:
        return None
    return (f"FY {rates.fy}: the surcharge on an income above {rupee_whole_text(step)} is charged at {charged}%, the rate the Income Tax "
            f"Department's own return for the year charges. Part I of the First Schedule to the Finance Act 2022 prints "
            f"{printed}% for it. Check which one the return is to take before filing.")


# ── Pure computation helpers (paise in, paise out; never float) ─────────────

def slab_tax_paise(taxable_income_paise: int, slabs: tuple[SlabBracket, ...]) -> int:
    """Progressive slab tax. Integer paise throughout; each bracket's tax is
    floor-divided individually (never round the whole result), matching how
    the IT department's own utilities compute per-slab tax."""
    if taxable_income_paise <= 0:
        return 0
    tax = 0
    lower = 0
    for bracket in slabs:
        upper = bracket.upto_paise if bracket.upto_paise is not None else taxable_income_paise
        if taxable_income_paise <= lower:
            break
        slice_paise = min(taxable_income_paise, upper) - lower
        if slice_paise > 0:
            tax += slice_paise * bracket.rate_percent // 100
        lower = upper
        if bracket.upto_paise is None:
            break
    return tax


def apply_rebate_87a(taxable_income_paise: int, tax_paise: int, rebate: RebateRule) -> int:
    """Section 87A. Returns the tax payable AFTER the rebate.

    At/below the threshold: rebate wipes out tax_paise entirely, capped at
    max_rebate_paise (some assessees' slab tax is already below the cap).
    Above the threshold, only when the rule grants marginal relief (new
    regime, 115BAC(1A) proviso): the extra tax payable never exceeds the
    extra income over the threshold — this is what stops a taxpayer earning
    ₹1 more than the threshold from owing tax on the entire slab structure
    instead of ~₹1 more tax. Where the statute grants no relief (old
    regime), crossing the threshold forfeits the rebate entirely — full
    slab tax is payable (the well-known ₹5,00,001 cliff).
    """
    if taxable_income_paise <= rebate.threshold_paise:
        return max(0, tax_paise - min(tax_paise, rebate.max_rebate_paise))
    if not rebate.marginal_relief:
        return tax_paise
    excess_income_paise = taxable_income_paise - rebate.threshold_paise
    return min(tax_paise, excess_income_paise)


def resolve_surcharge_bracket(total_income_paise: int, brackets: tuple[SurchargeBracket, ...],
                              cap_percent: int | None, *,
                              capped_income_paise: int = 0) -> tuple[int, int]:
    """Returns (rate_percent, bracket_threshold_paise) for the highest bracket
    total_income_paise falls into, or (0, 0) if below every bracket. Exposed
    (not just used internally) so a caller that needs to apply the SAME
    resolved bracket to more than one tax component (e.g. ordinary tax and a
    separately-capped capital-gains tax) only resolves it once.

    `capped_income_paise` is the dividend and the s.111A, 112 and 112A gains inside the total income, which the steps marked
    `leaves_out_capped_income` do not count."""
    rate = 0
    threshold = 0
    for b in sorted(brackets, key=lambda x: x.above_paise):
        counted = total_income_paise - (capped_income_paise if b.leaves_out_capped_income else 0)
        if counted > b.above_paise:
            rate = b.rate_percent
            threshold = b.above_paise
    if cap_percent is not None:
        rate = min(rate, cap_percent)
    return rate, threshold


def apply_surcharge_with_marginal_relief(
    total_income_paise: int,
    tax_before_surcharge_paise: int,
    brackets: tuple[SurchargeBracket, ...],
    cap_percent: int | None,
    tax_at_income_fn,
) -> int:
    """Surcharge on tax_before_surcharge_paise, with marginal relief: the
    combined increase in (tax + surcharge) versus the amount payable at
    exactly the surcharge threshold can never exceed the increase in income
    over that threshold — otherwise crossing a surcharge threshold by ₹1
    could cost far more than ₹1 in extra tax.

    THE AMOUNT PAYABLE AT THE THRESHOLD INCLUDES THE SURCHARGE ALREADY DUE THERE: "the total amount payable as income-tax and
    surcharge, if applicable, on an amount as specified in column C" (Finance Act 2026, First Schedule Part I-A Paragraph F;
    the Finance Act 2025's provisos say "income-tax and surcharge on a total income of one crore rupees"). At the first step
    there is none. Taking the tax alone at a later step forgave the lower step's surcharge: a company with Rs 10.10 crore was
    charged Rs 21 lakh less than the Act charges, and less than one with Rs 10 crore (POST-A-732).

    tax_at_income_fn(income_paise) -> int must return the SAME kind of tax
    (before surcharge) that tax_before_surcharge_paise is, evaluated at an
    arbitrary income level — the caller supplies it because the right "kind"
    of tax depends on context (plain slab tax for ordinary income).
    """
    rate, threshold = resolve_surcharge_bracket(total_income_paise, brackets, cap_percent)
    if rate == 0:
        return 0
    surcharge = tax_before_surcharge_paise * rate // 100
    tax_at_threshold = tax_at_income_fn(threshold)
    # An income of exactly the threshold does not exceed it, so this resolves to the step below and ends at the first one.
    payable_at_threshold = tax_at_threshold + apply_surcharge_with_marginal_relief(
        threshold, tax_at_threshold, brackets, cap_percent, tax_at_income_fn)
    most_payable = payable_at_threshold + (total_income_paise - threshold)
    return max(0, min(surcharge, most_payable - tax_before_surcharge_paise))


def surcharge_where_gains_are_capped(
    total_income_paise: int,
    capped_income_paise: int,
    ordinary_tax_paise: int,
    capped_tax_paise: int,
    brackets: tuple[SurchargeBracket, ...],
    cap_percent: int | None,
    capped_rate_percent: int,
    top_rate_percent: int,
    part_at_a_fixed_rate: bool = False,
) -> tuple[int, int]:
    """(surcharge, how much lower it may be) where the total income includes gains whose surcharge is capped.

    The Finance Act limits the total payable to "income-tax and surcharge" on the step's amount plus the income above it, and does
    not say WHICH of the income makes up the step's amount where part of it is taxed at special rates. No stored text says it
    either. So only what every reading gives is applied: the tax on the smaller income is never more than the tax on the whole,
    which bounds the total payable at the whole tax with the lower step's surcharge plus the income above the step. What the
    choice of income could still take off is the second figure (the income above the step at the top slab rate, with the lower
    step's surcharge on it), for the caller to name and not to apply.

    `part_at_a_fixed_rate`: some of the income bears a rate of its own with no cap on its surcharge (a trust's 30%, POST-C-104), so the same
    question is open though nothing is capped.
    """
    rate, threshold = resolve_surcharge_bracket(total_income_paise, brackets, cap_percent,
                                                capped_income_paise=capped_income_paise)
    if rate == 0:
        return 0, 0
    lower, _ = resolve_surcharge_bracket(threshold, brackets, cap_percent)

    def at(percent: int) -> int:
        return ordinary_tax_paise * percent // 100 + capped_tax_paise * min(percent, capped_rate_percent) // 100

    surcharge = at(rate)
    if capped_income_paise <= 0 and not part_at_a_fixed_rate:
        return surcharge, 0
    above = total_income_paise - threshold
    certain = min(surcharge, at(lower) + above)
    could_come_off = above * top_rate_percent * (100 + lower) // 10_000
    least = at(lower) + above - could_come_off
    return certain, max(0, certain - least)


def surcharge_where_dividend_is_capped(
    total_income_paise: int,
    dividend_paise: int,
    tax_paise: int,
    dividend_tax_paise: int,
    brackets: tuple[SurchargeBracket, ...],
    cap_percent: int | None,
    capped_rate_percent: int,
    tax_at_income_fn,
) -> tuple[int, int]:
    """(surcharge, how much lower it may be) where the total income includes dividend and no gain taxed at a special rate.

    All of the income is on the slabs here, so the tax at the step is a known figure and the limit just above a step is applied in
    full (`surcharge_where_gains_are_capped` can only bound it). What the Act leaves open is the surcharge AT the step where the
    rate below it is itself above the dividend's limit (Rs 5 crore, 25% below it): it does not say how much of the Rs 5 crore is
    the dividend. The step is charged with none of it, and the second figure is what counting all of it would take off.
    """
    rate, threshold = resolve_surcharge_bracket(total_income_paise, brackets, cap_percent, capped_income_paise=dividend_paise)
    if rate == 0:
        return 0, 0
    lower, _ = resolve_surcharge_bracket(threshold, brackets, cap_percent)
    surcharge = ((tax_paise - dividend_tax_paise) * rate // 100
                 + dividend_tax_paise * min(rate, capped_rate_percent) // 100)
    tax_at_step = tax_at_income_fn(threshold)
    most_payable = (tax_at_step + total_income_paise - threshold
                    + apply_surcharge_with_marginal_relief(threshold, tax_at_step, brackets, cap_percent, tax_at_income_fn))
    charged = max(0, min(surcharge, most_payable - tax_paise))
    dividend_at_step = tax_at_step * min(dividend_paise, threshold) // threshold
    could_come_off = dividend_at_step * max(0, lower - capped_rate_percent) // 100
    least = max(0, min(surcharge, most_payable - could_come_off - tax_paise))
    return charged, charged - least


def cess_paise(tax_plus_surcharge_paise: int, rates: FYTaxRates) -> int:
    return max(0, tax_plus_surcharge_paise) * rates.cess_percent // 100
