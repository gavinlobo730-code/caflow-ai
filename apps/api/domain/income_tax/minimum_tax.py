"""
Minimum taxes — MAT under §115JB and AMT under §115JC to §115JF.

Both exist for the same reason: a taxpayer whose ordinary liability has been
reduced to little or nothing by incentives still pays a floor. Neither existed
in this codebase, so a company with large book profits and small taxable income
— the exact case MAT was written for — was computed as owing almost nothing.

They are NOT one rule with two names, and the differences are the whole
substance:

    MAT (§115JB)   COMPANIES. 15% of BOOK PROFIT — the profit in the profit and
                   loss account prepared under the Companies Act, adjusted by
                   Explanation 1 — not of taxable income. It does NOT apply to
                   a company that has opted into §115BAA or §115BAB: those
                   regimes trade the incentives away for a lower rate, so there
                   is nothing left for a floor to catch.

    AMT (§115JC)   EVERYONE ELSE — individual, HUF, firm, LLP, AOP, BOI. 18.5%
                   of ADJUSTED TOTAL INCOME, which is total income with the
                   §10AA, §35AD and Chapter VI-A Part C deductions added back.
                   It applies ONLY where such a deduction has been claimed; a
                   taxpayer who claimed none is outside the charge entirely.

THE THRESHOLD ASYMMETRY, WHICH IS EASY TO MISS AND EXPENSIVE

§115JEE exempts a taxpayer whose adjusted total income is within 20 lakh — but
only an individual, HUF, AOP, BOI or artificial juridical person. A FIRM or LLP
gets no such cushion: once it has claimed a triggering deduction, AMT applies at
any income. Extending the threshold to firms is the natural-looking mistake, and
it silently zeroes the liability of every small LLP that claims §35AD.

THE CREDIT IS THE POINT, NOT A FOOTNOTE

Paying a minimum tax is not a penalty; the excess over the ordinary liability
becomes a CREDIT — §115JAA for MAT, §115JD for AMT — carried forward up to
fifteen assessment years and set off in a year when ordinary tax exceeds the
minimum. Computing the floor without recording the credit turns a timing
difference into a permanent cost, which is a real loss to the client and
invisible in the year it happens.

All monetary values are integer paise. Never float.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass, replace
from typing import Literal, Optional

from domain.income_tax.entity_rates import (
    CompanyRegime, entity_rates_for,
)
from domain.income_tax.statutory_rates import (
    apply_surcharge_with_marginal_relief, cess_paise, rates_for,
)
from domain.money_sentence import rupee_text

LAKH_PAISE = 1_00_000_00

#: Which regime the assessee is taxed under. "old" is the default parameter
#: value throughout this module and NOT a claim about which regime is more
#: common — since AY 2024-25 §115BAC is the default — but because AMT can only
#: arise on the old one for the assessees §115BAC reaches, so a caller that has
#: not thought about the regime is asking the question that has an answer.
Regime = Literal["old", "new"]

#: The assessees §115BAC(1A) reaches: "an individual or Hindu undivided family
#: or association of persons (other than a co-operative society), or body of
#: individuals, whether incorporated or not, or an artificial juridical
#: person". A FIRM OR LLP IS NOT AMONG THEM — they are taxed at a flat 30% with
#: no regime to choose, which is why the regime question is latent for the only
#: caller `compute_amt` has today.
_SECTION_115BAC_ASSESSEES = frozenset({
    "individual", "huf", "aop", "boi", "artificial_juridical_person"})


def _amt_is_disapplied_by_the_new_regime(
    assessee: MinimumTaxAssessee, regime: Regime,
) -> bool:
    """§115JC does not apply to a person taxed under §115BAC(1A): §115JC(5)(ii).

    READ on 12-12-2026 (IST) in docs/compliance/sources/income-tax/ita-1961-s115JC.txt (POST-A-628): "(5) The
    provisions of this section shall not apply to a person, where— (i) such person has exercised the option referred
    to in sub-section (5) of section 115BAC [or 115BAD(5) or 115BAE(5)]; or (ii) income-tax payable in respect of the
    total income of such person is computed under sub-section (1A) of section 115BAC." So the disapplying provision is
    §115JC's own sub-section (5), not a sub-section of §115BAC (which the stored text of §115BAC never mentions) and
    not §115JEE, as this docstring used to guess. An assessee on the new regime pays no alternate minimum tax and earns
    no §115JD credit for that year. It is why the regime choice for a professional claiming §10AA, §35AD or a Chapter
    VI-A Part C deduction is not simply a slab comparison.

    A firm or LLP is outside §115BAC entirely, so `regime` cannot disapply AMT
    for them however it is set — the safe direction, since it charges the tax
    rather than waiving it on a section that does not reach them.
    """
    return regime == "new" and assessee in _SECTION_115BAC_ASSESSEES


# Assessees §115JEE gives the adjusted-total-income cushion to. A firm or LLP
# is deliberately absent — see the module docstring.
_THRESHOLD_ELIGIBLE = frozenset({"individual", "huf", "aop", "boi",
                                 "artificial_juridical_person"})

MinimumTaxAssessee = Literal[
    "individual", "huf", "aop", "boi", "artificial_juridical_person",
    "firm", "llp", "domestic_company", "cooperative_society",
]


@dataclass(frozen=True)
class MinimumTaxRates:
    fy: str
    verified: bool
    mat_rate_percent: int              # §115JB — 15% of book profit
    amt_rate_percent_x10: int          # §115JC — 18.5%, held x10 to stay integer
    amt_threshold_paise: int           # §115JEE — 20 lakh
    credit_carry_forward_years: int    # §115JAA / §115JD — 15
    # Whether tax paid as MAT in this year earns a credit. From tax year 2026-27
    # it does not: see _FY_2026_27.
    mat_credit_arises: bool = True
    # The provisions as a person cites them for this year.
    mat_cite: str = "§115JB"
    mat_credit_cite: str = "§115JAA"
    amt_cite: str = "§115JC"
    amt_credit_cite: str = "§115JD"
    # The alternate minimum tax's own clauses, cited by the Act that governs the year (POST-A-629): the deductions whose
    # claim brings it in and that are added back (§115JC(2); s. 206(2)(b)(i) and (c) of the 2025 Act, where Chapter VIII-C
    # is Chapter VI-A Part C, s. 149 is §80P and s. 46 is §35AD by the Department's navigator), the Rs 20 lakh limit
    # (§115JEE(2); s. 206(2)(d)(iii)), the 9% for a unit in an International Financial Services Centre (§115JC(4)(i);
    # s. 206(2)(b)(ii)(I)) and the disapplication for a person taxed under the new regime (§115JC(5)(ii) with
    # §115BAC(1A); s. 206(2)(d)(ii) with s. 202(1)).
    amt_added_back: str = "§10AA, §35AD and Chapter VI-A Part C (other than §80P)"
    amt_threshold_cite: str = "§115JEE(2)"
    amt_ifsc_cite: str = "§115JC(4)(i)"
    amt_new_regime_cite: str = "§115JC(5)(ii)"
    new_regime_cite: str = "§115BAC(1A)"
    # A co-operative society's rate (POST-C-104): §115JC(4)(ii) and §115JF(b)(ia); s. 206(2)(b)(ii)(II) of the 2025 Act. Its own two
    # rates of ordinary tax take it out of the charge: §115JC(5)(i); s. 206(2)(d)(i).
    amt_society_rate_percent_x10: int = 150
    amt_society_cite: str = "§115JC(4)(ii)"
    amt_society_option_cite: str = "§115JC(5)(i)"
    # Whether the new regime was chosen rather than the default (FY 2021-22 and FY 2022-23).
    new_regime_is_an_option: bool = False


_FY_2025_26 = MinimumTaxRates(
    fy="2025-26",
    verified=True,
    mat_rate_percent=15,
    # 18.5% cannot be an integer percent. Held as tenths of a percent so the
    # arithmetic stays in integers — paise * 185 // 1000 — rather than
    # introducing a float into a tax computation.
    amt_rate_percent_x10=185,
    amt_threshold_paise=20 * LAKH_PAISE,
    credit_carry_forward_years=15,
)

# TAX YEAR 2026-27 IS THE INCOME-TAX ACT 2025, AND THE FINANCE ACT 2026 CHANGED
# MAT IN TWO WAYS. Read on 05-12-2026 (docs/compliance/sources/income-tax/finance-act-2026-part-1.txt, s. 59,
# in force from 01-04-2026 by s. 1(2)(a)):
#   * s. 59(a)(i): in s. 206(1)(b)(ii) of the 2025 Act, "15%" becomes "14%", so
#     MAT on a company other than an IFSC unit is 14% of book profit;
#   * s. 59(a)(iv): clauses (m), (n), (o) and (p) of s. 206(1) are omitted, and
#     they were the whole of the credit for MAT paid (clause (m) allowed it,
#     clause (o) carried it forward fifteen years). So MAT paid from tax year
#     2026-27 creates no credit. Credit already carried forward under the 1961
#     Act's §115JAA is dealt with by the new s. 206(3) and (4) (set off up to 25%
#     of the tax for a company that opts for s. 200 or 201; a foreign company's
#     in a year its tax exceeds MAT); that set-off is not computed here.
# The alternate minimum tax is unchanged: it is s. 206(2) of the 2025 Act, 18.5%
# (clause (b)(ii)(III)) with the Rs 20 lakh limit in clause (d), and the Finance
# Act amends only s. 206(1) and (3), so its credit (clauses (e) to (h), fifteen
# tax years) continues.
_FY_2026_27 = MinimumTaxRates(
    fy="2026-27",
    verified=True,
    mat_rate_percent=14,
    amt_rate_percent_x10=185,
    amt_threshold_paise=20 * LAKH_PAISE,
    credit_carry_forward_years=15,
    mat_credit_arises=False,
    mat_cite="s. 206(1) of the Income-tax Act 2025",
    mat_credit_cite="s. 206(1) of the Income-tax Act 2025",
    amt_cite="s. 206(2) of the Income-tax Act 2025",
    amt_credit_cite="s. 206(2)(e) of the Income-tax Act 2025",
    amt_added_back="Chapter VIII-C (other than s. 149) and s. 46 of the Income-tax Act 2025",
    amt_threshold_cite="s. 206(2)(d)(iii) of the Income-tax Act 2025",
    amt_ifsc_cite="s. 206(2)(b)(ii)(I) of the Income-tax Act 2025",
    amt_new_regime_cite="s. 206(2)(d)(ii) of the Income-tax Act 2025",
    new_regime_cite="s. 202(1)",
    amt_society_cite="s. 206(2)(b)(ii)(II) of the Income-tax Act 2025",
    amt_society_option_cite="s. 206(2)(d)(i) of the Income-tax Act 2025",
)

# FY 2023-24 AND FY 2024-25 (read 25-12-2026, POST-A-721) are the 1961 Act's figures FY 2025-26 holds: s.115JB(1)'s proviso,
# fifteen per cent. "for the previous year relevant to the assessment year commencing on or after the 1st day of April, 2020"
# (ita-1961-s115JB.txt); s.115JC(1), eighteen and one-half per cent. (ita-1961-s115JC.txt); s.115JEE(2)'s twenty lakh rupees and
# the fifteenth assessment year of ss.115JAA and 115JD (ita-1961-pages-0401-0500.txt). Neither the Finance (No. 2) Act 2024 nor
# the Finance Act 2025, both stored whole, amends any of the five sections. s.115JC(5)(ii), which takes a person taxed under
# s.115BAC(1A) out of the alternate minimum tax, speaks of a sub-section that begins with AY 2024-25, so it reaches both years.
_FY_2023_24 = replace(_FY_2025_26, fy="2023-24")
_FY_2024_25 = replace(_FY_2025_26, fy="2024-25")

# FY 2021-22 AND FY 2022-23 (read 31-12-2026, POST-A-959). The same fifteen, eighteen and one-half, twenty lakh rupees and fifteen assessment years. A
# co-operative society's fifteen per cent. begins with AY 2023-24: the Finance Act 2022 (ss.29 and 30, "with effect from the 1st day of April, 2023") put it into
# ss.115JC(4) and 115JF(b), so in FY 2021-22 a society bears the section's own eighteen and one-half. s.115JC(5) took out a person who had "exercised the option
# referred to in sub-section (5) of section 115BAC", the limb the Finance Act 2023 s.57 kept as clause (i).
_FY_2022_23 = replace(_FY_2023_24, fy="2022-23", amt_new_regime_cite="§115JC(5)(i)", new_regime_cite="§115BAC(1)", new_regime_is_an_option=True)
_FY_2021_22 = replace(_FY_2022_23, fy="2021-22", amt_society_rate_percent_x10=185, amt_society_cite="§115JC(1)")

RATES_BY_FY: dict[str, MinimumTaxRates] = {
    "2021-22": _FY_2021_22,
    "2022-23": _FY_2022_23,
    "2023-24": _FY_2023_24,
    "2024-25": _FY_2024_25,
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

LATEST_VERIFIED_FY = "2026-27"


def minimum_tax_rates_for(fy: Optional[str] = None) -> MinimumTaxRates:
    """The year's own figures, or the latest year's for the year that awaits its Finance Act; any other year is refused (`year_to_work_at`)."""
    from domain.income_tax.statutory_rates import year_to_work_at
    return RATES_BY_FY[year_to_work_at(fy, RATES_BY_FY, "minimum-tax rates")]


def year_not_held(fy: Optional[str] = None) -> Optional[str]:
    """The sentence a minimum-tax answer carries when it was asked for a year this module holds no figures for, or None.

    An earlier year's book profit was once charged at FY 2026-27's 14 per cent with no credit, which is not that year's law, and the answer
    said nothing (POST-A-732, code.md P2-3); then it said so beside the figure. Since POST-A-998 `minimum_tax_rates_for` refuses such a
    year, and this is left for the one that awaits its Finance Act, whose rate and credit are not stated here."""
    from domain.income_tax.statutory_rates import current_fy
    asked = fy or current_fy()
    if asked in RATES_BY_FY:
        return None
    used = RATES_BY_FY[LATEST_VERIFIED_FY]
    return (f"No minimum-tax figures are held for FY {asked}, so FY {used.fy}'s are used: {used.mat_rate_percent}% under "
            f"{used.mat_cite}. FY {asked}'s rate and its credit rules are set by that year's Finance Act, which is not held "
            f"here, so check this figure against it.")


def _says_when_the_year_is_not_held(fn):
    """Puts `year_not_held`'s sentence first among an answer's reasons, so every return path of the decorated function carries it."""
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        out = fn(*args, **kwargs)
        note = year_not_held(kwargs.get("fy"))
        # Once only: the outcome carries the minimum's own reasons, so a note the minimum already has is not added again.
        return replace(out, reasons=(note, *out.reasons)) if note and note not in out.reasons else out
    return wrapped


@dataclass(frozen=True)
class MinimumTaxResult:
    section: str                  # "115JB", "115JC", or "" where neither applies
    applies: bool
    base_paise: int               # book profit, or adjusted total income
    rate_description: str
    minimum_tax_before_surcharge_paise: int
    surcharge_paise: int
    cess_paise: int
    minimum_tax_paise: int
    reasons: tuple[str, ...]


def _not_applicable(section: str, reason: str, base: int) -> MinimumTaxResult:
    return MinimumTaxResult(
        section=section, applies=False, base_paise=base, rate_description="",
        minimum_tax_before_surcharge_paise=0, surcharge_paise=0, cess_paise=0,
        minimum_tax_paise=0, reasons=(reason,),
    )


#: s.115JB(2A) and (2C), read in full in docs/compliance/sources/income-tax/ita-1961-s115JB.txt. The figure is the CA's, so what it must
#: already hold is said beside it (POST-B-342).
IND_AS_ADJUSTMENTS = ("Where the company follows Ind AS, the book profit entered must also hold the adjustments of sub-sections (2A) and (2C): the "
                      "items of other comprehensive income that will not be reclassified, other than revaluation surplus and equity "
                      "instruments at fair value, and one-fifth of the transition amount in the year of convergence and in each of the four after it.")


@_says_when_the_year_is_not_held
def compute_mat(
    *,
    book_profit_paise: int,
    company_regime: CompanyRegime = "normal",
    fy: Optional[str] = None,
) -> MinimumTaxResult:
    """§115JB — 15% of BOOK PROFIT, for a domestic company.

    Book profit is the profit shown in the profit and loss account prepared
    under the Companies Act and then adjusted by Explanation 1 to §115JB(2).
    It is NOT taxable income, and the difference between them is the whole
    reason the section exists — a company with large accounting profits and
    small taxable income is what MAT was written to catch.

    This computes the CHARGE on a book profit supplied to it; deriving book
    profit itself from the Schedule III statements is a separate piece of work
    (Explanation 1 has some twenty adjustments, and Form 29B is a report an
    accountant signs).
    """
    rates = minimum_tax_rates_for(fy)
    entity = entity_rates_for(rates.fy)
    base = max(0, book_profit_paise)

    if company_regime in ("115BAA", "115BAB"):
        return _not_applicable(
            "115JB",
            f"§115JB does not apply to a company taxed under §{company_regime}: "
            f"that regime trades the incentives away for a lower rate, so there "
            f"is nothing left for a minimum tax to catch.",
            base,
        )

    tax = base * rates.mat_rate_percent // 100
    surcharge = apply_surcharge_with_marginal_relief(
        base, tax, entity.company_surcharge, None,
        lambda inc: inc * rates.mat_rate_percent // 100)
    cess = cess_paise(tax + surcharge, rates_for(rates.fy))
    return MinimumTaxResult(
        section="115JB", applies=True, base_paise=base,
        rate_description=f"{rates.mat_rate_percent}% of book profit",
        minimum_tax_before_surcharge_paise=tax, surcharge_paise=surcharge,
        cess_paise=cess, minimum_tax_paise=tax + surcharge + cess,
        reasons=(f"{rates.mat_cite} charges {rates.mat_rate_percent}% of book "
                 f"profit, which is the profit under the Companies Act as "
                 f"adjusted for the purpose — not taxable income.", IND_AS_ADJUSTMENTS),
    )


@_says_when_the_year_is_not_held
def compute_amt(
    *,
    adjusted_total_income_paise: int,
    assessee: MinimumTaxAssessee,
    claimed_specified_deduction: bool,
    fy: Optional[str] = None,
    regime: Regime = "old",
    society_regime: str = "normal",
) -> MinimumTaxResult:
    """§115JC — 18.5% of ADJUSTED TOTAL INCOME, for a non-corporate assessee.

    Adjusted total income is total income with the deductions under §10AA,
    §35AD and Chapter VI-A Part C (other than §80P) added back. The charge is
    conditioned on one of those having been CLAIMED: a taxpayer who claimed
    none is outside Chapter XII-BA entirely, not merely below its threshold.

    §115JEE's 20 lakh cushion is available only to an individual, HUF, AOP, BOI
    or artificial juridical person. A firm or LLP has none.

    `regime` — IT-21. §115JC(5)(ii) disapplies the alternate minimum tax for a
    person taxed under §115BAC(1A), and this had no way to say so. See
    `_amt_is_disapplied_by_the_new_regime` for the reasoning and its grade;
    the default is "old" because that is the only regime in which AMT can
    arise at all for those assessees, and because a firm or LLP — the only
    caller today — has no §115BAC to exercise.
    """
    rates = minimum_tax_rates_for(fy)
    entity = entity_rates_for(rates.fy)
    base = max(0, adjusted_total_income_paise)

    if assessee == "domestic_company":
        return _not_applicable(
            "115JC",
            "§115JC applies to non-corporate assessees. A company is charged "
            "the minimum tax under §115JB instead.",
            base,
        )

    if _amt_is_disapplied_by_the_new_regime(assessee, regime):
        return _not_applicable(
            "115JC",
            f"{rates.amt_new_regime_cite[0].upper()}{rates.amt_new_regime_cite[1:]} disapplies the alternate minimum tax for an "
            f"assessee taxed under {rates.new_regime_cite}: such an assessee pays no alternate minimum tax, and carries forward no "
            f"{rates.amt_credit_cite} credit for the year either. "
            + ("That regime was the person's own option in this year. " if rates.new_regime_is_an_option else
               "Since AY 2024-25 that regime is the DEFAULT, so this is the ordinary case and the old regime is what has to be elected. ")
            + f"A firm or LLP is unaffected — {rates.new_regime_cite} "
            f"does not reach them, and AMT applies to one that claims a deduction under {rates.amt_added_back}.",
            base,
        )

    if assessee == "cooperative_society" and society_regime != "normal":
        return _not_applicable(
            "115JC",
            f"{rates.amt_society_option_cite} disapplies the alternate minimum tax for a co-operative society that has chosen to be taxed at 22% or 15%.",
            base,
        )

    if not claimed_specified_deduction:
        return _not_applicable(
            "115JC",
            f"No deduction under {rates.amt_added_back} has been claimed, so "
            f"{rates.amt_cite} does not apply at all — this is not a case of "
            "falling below the threshold.",
            base,
        )

    if assessee in _THRESHOLD_ELIGIBLE and base <= rates.amt_threshold_paise:
        return _not_applicable(
            "115JC",
            f"{rates.amt_threshold_cite} exempts an assessee of this kind whose adjusted total "
            f"income is within {rupee_text(rates.amt_threshold_paise)}. Note that a "
            f"firm or LLP gets no such cushion.",
            base,
        )

    is_society = assessee == "cooperative_society"
    rate_x10 = rates.amt_society_rate_percent_x10 if is_society else rates.amt_rate_percent_x10
    tax = base * rate_x10 // 1000
    # THE LADDER IS THE ASSESSEE'S OWN (IT-07). This passed
    # `entity.firm_surcharge` — the single 12%-above-₹1-crore bracket — for
    # every non-corporate assessee, so an individual, HUF, AOP, BOI or
    # artificial juridical person in AMT was surcharged at a firm's rate. The
    # individual ladder is 10 / 15 / 25 / 37 by income, and at ₹6 crore of
    # adjusted total income the difference is 25 percentage points of the tax.
    #
    # NO NEW-REGIME CAP, and that falls out of the branch above rather than
    # being a second decision: §115JC(5) disapplies the minimum tax for exactly
    # the assessees the cap is about, so an individual who reaches this line
    # is on the OLD regime by construction and the full ladder is theirs.
    surcharge_brackets = (
        entity.firm_surcharge if assessee in ("firm", "llp")
        else entity.society_surcharge if is_society
        else rates_for(rates.fy).surcharge_brackets)
    surcharge = apply_surcharge_with_marginal_relief(
        base, tax, surcharge_brackets, None,
        lambda inc: inc * rate_x10 // 1000)
    cess = cess_paise(tax + surcharge, rates_for(rates.fy))
    pct = f"{rate_x10 / 10:g}"
    reasons = [f"{rates.amt_cite} charges {pct}% of adjusted total income — total income "
               f"with the deductions under {rates.amt_added_back} added back."]
    if is_society and rate_x10 == rates.amt_rate_percent_x10:
        reasons.append(f"A co-operative society had no lower rate in FY {rates.fy}, and the limit under {rates.amt_threshold_cite} is not for one.")
    elif is_society:
        reasons.append(f"{pct}% is a co-operative society's own rate ({rates.amt_society_cite}), and the limit under {rates.amt_threshold_cite} is not for one.")
    if assessee in ("firm", "llp"):
        reasons.append(
            f"A firm or LLP has no threshold under {rates.amt_threshold_cite}: once a triggering "
            "deduction is claimed, AMT applies at any income."
        )
        # POST-A-629: the 9% is a fact about the unit that no record here holds, so it is named and not assumed either way.
        reasons.append(
            "A unit in an International Financial Services Centre that derives its income solely in convertible foreign "
            f"exchange is charged 9% instead ({rates.amt_ifsc_cite}). Whether this firm or LLP is one is not recorded "
            f"here, so {pct}% is shown; check it before relying on the figure."
        )
    return MinimumTaxResult(
        section="115JC", applies=True, base_paise=base,
        rate_description=f"{pct}% of adjusted total income",
        minimum_tax_before_surcharge_paise=tax, surcharge_paise=surcharge,
        cess_paise=cess, minimum_tax_paise=tax + surcharge + cess,
        reasons=tuple(reasons),
    )


@dataclass(frozen=True)
class MinimumTaxOutcome:
    tax_payable_paise: int
    minimum_tax_applied: bool
    credit_generated_paise: int
    credit_expires_after_ay: Optional[int]
    reasons: tuple[str, ...]


@_says_when_the_year_is_not_held
def apply_minimum_tax(
    *,
    regular_tax_paise: int,
    minimum: MinimumTaxResult,
    assessment_year_end: Optional[int] = None,
    fy: Optional[str] = None,
) -> MinimumTaxOutcome:
    """The higher of the two is payable, and the excess becomes a credit.

    §115JAA (MAT) and §115JD (AMT) both carry the excess forward for fifteen
    assessment years, to be set off in a year when the ordinary liability
    exceeds the minimum. Charging the floor WITHOUT recording the credit turns
    a timing difference into a permanent cost — a real loss to the client, and
    invisible in the year it is incurred because the return still balances.
    """
    rates = minimum_tax_rates_for(fy)
    regular = max(0, regular_tax_paise)
    reasons: list[str] = []

    if not minimum.applies or minimum.minimum_tax_paise <= regular:
        if minimum.applies:
            reasons.append(
                f"Ordinary tax of {rupee_text(regular)} is at least the minimum "
                f"under {rates.mat_cite if minimum.section == '115JB' else rates.amt_cite}, "
                f"{rupee_text(minimum.minimum_tax_paise)}, "
                f"so the ordinary liability stands and no credit arises."
            )
        return MinimumTaxOutcome(
            tax_payable_paise=regular, minimum_tax_applied=False,
            credit_generated_paise=0, credit_expires_after_ay=None,
            reasons=tuple(reasons + list(minimum.reasons)),
        )

    credit = minimum.minimum_tax_paise - regular
    if minimum.section == "115JB" and not rates.mat_credit_arises:
        reasons.append(
            f"The minimum under {rates.mat_cite}, "
            f"{rupee_text(minimum.minimum_tax_paise)}, exceeds ordinary tax of "
            f"{rupee_text(regular)}, so the minimum is payable. From tax year "
            f"2026-27 the Finance Act 2026 omitted the clauses of s. 206(1) that "
            f"gave a credit for it, so the excess of {rupee_text(credit)} creates "
            f"no credit."
        )
        return MinimumTaxOutcome(
            tax_payable_paise=minimum.minimum_tax_paise, minimum_tax_applied=True,
            credit_generated_paise=0, credit_expires_after_ay=None,
            reasons=tuple(reasons + list(minimum.reasons)),
        )
    expiry = (assessment_year_end + rates.credit_carry_forward_years
              if assessment_year_end is not None else None)
    reasons.append(
        f"The minimum under "
        f"{rates.mat_cite if minimum.section == '115JB' else rates.amt_cite}, "
        f"{rupee_text(minimum.minimum_tax_paise)}, "
        f"exceeds ordinary tax of {rupee_text(regular)}, so the minimum is payable "
        f"and the excess of {rupee_text(credit)} becomes a credit under "
        f"{rates.mat_credit_cite if minimum.section == '115JB' else rates.amt_credit_cite}, "
        f"available for {rates.credit_carry_forward_years} assessment years."
    )
    return MinimumTaxOutcome(
        tax_payable_paise=minimum.minimum_tax_paise, minimum_tax_applied=True,
        credit_generated_paise=credit, credit_expires_after_ay=expiry,
        reasons=tuple(reasons + list(minimum.reasons)),
    )


# ── Credit carried forward under the 1961 Act's §115JAA, from tax year 2026-27 (POST-A-637) ─────────────────────────────
#
# READ on 12-12-2026 (IST), docs/compliance/sources/income-tax/finance-act-2026-part-1.txt, s. 59(b), which substitutes
# s. 206(3), (4) and (5) of the Income-tax Act 2025 from 01-04-2026. Credit "allowed to be carried forward ... under the
# provisions of section 115JAA of the Income-tax Act, 1961, as on 31st March, 2026":
#   * s. 206(3), a DOMESTIC company that has exercised the option under s. 200(5) or s. 201(2) (the 1961 Act's §115BAA and
#     §115BAB, by the Department's navigator) for a tax year beginning on or after 01-04-2026: set off in any tax year "to
#     the extent of 25% of the tax payable on the total income computed as per the other provisions of this Act", the rest
#     carried forward, and not "beyond the fifteenth tax year immediately succeeding the tax year in which the tax credit
#     first became allowable under section 115JAA";
#   * s. 206(4), a FOREIGN company: set off in a tax year "when tax payable on the total income ... exceeds the minimum
#     alternate tax computed as per provisions of sub-section (1)", to the extent of the difference, with the same limit;
#   * s. 206(3)(d) and (4)(d): a private or unlisted public company converted into an LLP under the LLP Act 2008 carries
#     neither clause to the successor LLP.
#
# WHAT THIS DOES NOT DECIDE, AND SAYS SO (both on the owner's list):
#   * the fifteenth year. The credit first became allowable under §115JAA in an ASSESSMENT year; s. 206 counts TAX years,
#     and which tax year an assessment year becomes is not settled by the text read. So the CA states the last tax year
#     each credit may be set off in (their §115JAA working names it), and a credit whose last year has passed has lapsed;
#   * a domestic company that has NOT exercised either option. s. 206(3) is "applicable only to" one that has, and
#     clauses (m) to (p) of s. 206(1), which held the old set-off, are omitted. Nothing is set off for it, and the
#     computation says why in words rather than guessing a rule.
# The base of the 25% is the tax on total income as this engine computes it, the same figure `apply_minimum_tax`
# compares the minimum with. The credits are used in the order the CA lists them: the section names no order.

MAT_CREDIT_SET_OFF_FROM_FY = "2026-27"
MAT_CREDIT_SET_OFF_SHARE_PERCENT = 25


@dataclass(frozen=True)
class MatCreditBroughtForward:
    """One year's credit carried forward under §115JAA as on 31-03-2026, as the CA's working states it."""
    amount_paise: int
    #: The last tax year it may be set off in (a financial-year label such as "2035-36"), stated by the CA.
    last_tax_year: str


@dataclass(frozen=True)
class MatCreditSetOff:
    set_off_paise: int
    carried_forward_paise: int
    lapsed_paise: int
    #: "s. 206(3)", "s. 206(4)" or "" where nothing could be set off.
    limb: str
    reasons: tuple[str, ...]
    #: What could not be decided here, in words, for the computation's own list of gaps.
    gaps: tuple[str, ...]


_NOTHING = MatCreditSetOff(0, 0, 0, "", (), ())


def set_off_brought_forward_mat_credit(
    *,
    fy: str,
    assessee_kind: str,
    company_regime: str,
    tax_on_total_income_paise: int,
    minimum_alternate_tax_paise: Optional[int],
    credits,
) -> MatCreditSetOff:
    """How much §115JAA credit carried forward is set off this tax year, by s. 206(3) or (4) of the 2025 Act as the
    Finance Act 2026 substituted them, and what is carried forward or has lapsed. Every figure is integer paise."""
    listed = [c for c in (credits or []) if int(c.amount_paise) > 0]
    total = sum(int(c.amount_paise) for c in listed)
    if total == 0:
        return _NOTHING
    if fy < MAT_CREDIT_SET_OFF_FROM_FY:
        return MatCreditSetOff(0, total, 0, "", (), (
            f"Credit of {rupee_text(total)} brought forward under §115JAA is not set off for a year before tax year "
            f"{MAT_CREDIT_SET_OFF_FROM_FY}: the 1961 Act's set-off is not computed here, so enter what the return claims "
            "by hand.",))
    if assessee_kind == "llp":
        return MatCreditSetOff(0, 0, 0, "", (
            f"Credit of {rupee_text(total)} carried forward by the company before it became this LLP is not available to "
            "the LLP: s. 206(3)(d) and (4)(d) of the Income-tax Act 2025 do not carry it to a successor LLP.",), ())
    if assessee_kind not in ("domestic_company", "foreign_company"):
        return MatCreditSetOff(0, 0, 0, "", (
            "Credit under §115JAA is a company's; nothing is set off for this assessee.",), ())
    if assessee_kind == "domestic_company" and company_regime not in ("115BAA", "115BAB"):
        return MatCreditSetOff(0, total, 0, "", (), (
            f"Credit of {rupee_text(total)} brought forward under §115JAA is not set off: s. 206(3) of the Income-tax Act "
            "2025 applies only to a domestic company that has exercised the option under s. 200(5) or s. 201(2), and "
            "the text read does not say what becomes of the credit of one that has not. A CA's reading is needed.",))
    if assessee_kind == "foreign_company" and minimum_alternate_tax_paise is None:
        return MatCreditSetOff(0, total, 0, "", (), (
            f"Credit of {rupee_text(total)} brought forward under §115JAA is not set off: s. 206(4) allows it only to the "
            "extent the tax on total income exceeds the minimum alternate tax under s. 206(1), and that minimum is not "
            "computed here for a foreign company.",))

    tax = max(0, int(tax_on_total_income_paise))
    if assessee_kind == "domestic_company":
        limb = "s. 206(3)"
        room = tax * MAT_CREDIT_SET_OFF_SHARE_PERCENT // 100
        room_words = (f"{MAT_CREDIT_SET_OFF_SHARE_PERCENT}% of the tax on total income of {rupee_text(tax)}, "
                      f"{rupee_text(room)}")
    else:
        limb = "s. 206(4)"
        mat = max(0, int(minimum_alternate_tax_paise or 0))
        room = max(0, tax - mat)
        room_words = (f"the excess of the tax on total income, {rupee_text(tax)}, over the minimum alternate tax, "
                      f"{rupee_text(mat)}, which is {rupee_text(room)}")

    set_off = carried = lapsed = 0
    reasons: list[str] = []
    for c in listed:
        amount = int(c.amount_paise)
        if c.last_tax_year < fy:
            lapsed += amount
            reasons.append(f"Credit of {rupee_text(amount)} whose last year was tax year {c.last_tax_year} has lapsed "
                           f"and is not set off ({limb}(b)(iii)).")
            continue
        used = min(amount, room - set_off)
        set_off += used
        carried += amount - used
    reasons.insert(0, f"Under {limb} of the Income-tax Act 2025 the credit brought forward may be set off up to "
                      f"{room_words}; {rupee_text(set_off)} is set off this year, in the order the credits were listed, "
                      f"and {rupee_text(carried)} is carried forward.")
    return MatCreditSetOff(set_off, carried, lapsed, limb, tuple(reasons), ())
