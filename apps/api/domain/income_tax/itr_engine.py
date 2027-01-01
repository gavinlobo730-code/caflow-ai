"""
Income Tax Return computation engine.
IT Act 1961 — Section 80C, 80CCD, 80D, 80G (with its Section 80G(4)
qualifying limit and Section 80G(5D) cash bar), 80TTA, 80TTB, 10(13A),
24(b), 87A, and the Section 71(3)/74 refusal to set a capital loss off
against any other head.

Slab/rebate/surcharge rates come from domain.income_tax.statutory_rates — the
single, FY-versioned source of truth (Tier 2 R2.3). See that module's
docstring for which financial years are verified against a confirmed Finance
Act versus carried forward pending confirmation.

All monetary values in integer paise. Never float.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
"""
from __future__ import annotations
import dataclasses
from dataclasses import dataclass, field
from typing import Optional

from core.ist_clock import assessment_year_for
from domain.income_tax.statutory_rates import (
    FYTaxRates, apply_surcharge_with_marginal_relief,
    cess_paise, current_fy, fy_rate_gap, rates_for, resolve_surcharge_bracket, slab_tax_paise, surcharge_printed_otherwise,
    surcharge_where_dividend_is_capped, surcharge_where_gains_are_capped,
)
from domain.income_tax import aop_boi, trust_basis
from domain.income_tax.aop_boi import is_aop_or_boi
from domain.income_tax.relief_reach import reaches, why_not
from domain.income_tax.entity_rates import TaxedApart, compute_entity_tax
from domain.income_tax import gains_by_rate, startup_esop
from domain.income_tax.presumptive import under_section_58
from domain.income_tax.current_year_set_off import HEAD_WORDS, set_off_current_year
from domain.income_tax.loss_set_off import (
    apply_brought_forward_losses, BroughtForwardLoss,
)
from domain.income_tax.minimum_tax import (
    MatCreditBroughtForward, apply_minimum_tax, compute_amt, compute_mat, set_off_brought_forward_mat_credit)
from domain.income_tax.chapter_vi_a import (
    ChapterVIAClaims, add_section_80gg, compute as compute_chapter_vi_a)
from domain.income_tax.rounding import nearest_ten_rupees
from domain.money_sentence import rupee_text, rupee_whole_text


# ── Constants (all paise) ─────────────────────────────────────────────────────
# Chapter VI-A deduction limits, kept here rather than FY-versioned because the
# years the rate registry holds give the same figures. Each was read on
# 17-12-2026 (POST-A-732) off the 1961 Act as amended
# (docs/compliance/sources/income-tax/ita-1961-pages-*, ita-1961-s80CCD.txt)
# for FY 2025-26 and off the Income-tax Act 2025 for FY 2026-27:
#   §80C ₹1,50,000 (2025 Act s.123); §80CCD(1B) ₹50,000 (s.124(3));
#   §80D ₹25,000 / ₹50,000 senior, check-up ₹5,000 within (s.126);
#   §80TTA ₹10,000 and §80TTB ₹50,000 (the interest deductions under s.153);
#   §24(b) ₹2,00,000 (s.22(2)(a)); §71(3A) ₹2,00,000 (s.109(1)(b)).
# FY 2023-24 AND FY 2024-25 (POST-A-721, read 25-12-2026): the three Acts that
# amended the 1961 Act between the law of FY 2023-24 and the law of FY 2025-26
# are the Finance Act 2024, the Finance (No. 2) Act 2024 and the Finance Act
# 2025, all stored whole, and none amends §80C, §80D, §80TTA, §80TTB, §24 or
# §71. §80CCD is amended twice and neither moves the ₹50,000: the 14% proviso
# to sub-section (2) from 01-04-2025 (year-aware below) and, from 01-04-2026, a
# minor's account under sub-section (1B) within the same "fifty thousand
# rupees". So the figures are these for all four years, and a test holds the
# three amendment lists. An earlier year is not held; a limit found to change
# gets its own year table.

# IT Act Section 80C — aggregate limit
LIMIT_80C_PAISE: int = 150_000 * 100

# IT Act Section 80CCD(1B) — additional NPS
LIMIT_80CCD1B_PAISE: int = 50_000 * 100

# IT Act Section 80CCD(2) — employer's NPS contribution, capped at a % of
# "salary" (basic + DA). Deductible under BOTH regimes (Section 115BAC(2)(i)
# specifically carves this out of the new regime's blanket Chapter VI-A
# disallowance) — unlike every other limit in this file, which applies to
# old-regime filers only.
#
# The cap is 14% where the government employs and 10% where anyone else does
# (§80CCD(2)(a) and (b)). For an assessee taxed under §115BAC(1A) the proviso
# substitutes fourteen for ten, so a private employer's contribution is also
# capped at 14% under the new regime. The proviso was inserted by Act 15 of 2024
# (the Finance (No. 2) Act 2024) with effect from 1-4-2025, i.e. from AY 2025-26
# and FY 2024-25 (docs/compliance/sources/income-tax/ita-1961-s80CCD.txt, the
# proviso and its footnote 89, read 17-12-2026). The Income-tax Act 2025 carries
# it as s.124(2), for income chargeable under s.202(1) (income-tax-act-2025.txt,
# s.124). Before FY 2024-25 the new regime's private-employer cap is 10%.
LIMIT_80CCD2_GOVT_PERCENT: int = 14
LIMIT_80CCD2_OTHER_PERCENT: int = 10
LIMIT_80CCD2_NEW_REGIME_OTHER_PERCENT: int = 14
#: The end year of the first financial year the proviso reaches (FY 2024-25).
LIMIT_80CCD2_NEW_REGIME_FROM_FY_END: int = 2025


def section_80ccd2_cap_percent(*, is_government_employee: bool, use_new_regime: bool,
                               fy: Optional[str]) -> int:
    """§80CCD(2)'s cap, as a percentage of salary, for this employee and year.

    `fy` is the year computed ("2025-26"); None means the current financial
    year. The year is the one ASKED, never a substitute the rate registry chose,
    because the proviso's commencement is a fact about the year itself.
    """
    if is_government_employee:
        return LIMIT_80CCD2_GOVT_PERCENT
    if use_new_regime:
        label = fy or current_fy()
        if int(label[:4]) + 1 >= LIMIT_80CCD2_NEW_REGIME_FROM_FY_END:
            return LIMIT_80CCD2_NEW_REGIME_OTHER_PERCENT
    return LIMIT_80CCD2_OTHER_PERCENT

# IT Act Section 80D limits
LIMIT_80D_SELF_PAISE: int = 25_000 * 100
LIMIT_80D_SELF_SENIOR_PAISE: int = 50_000 * 100
LIMIT_80D_PARENTS_PAISE: int = 25_000 * 100
LIMIT_80D_PARENTS_SENIOR_PAISE: int = 50_000 * 100

# §80D's PREVENTIVE HEALTH CHECK-UP sub-limit (IT-32). ₹5,000 in the AGGREGATE of
# the assessee's side and the parents' side (§80D(2A); 2025 Act s.126(3)), and it
# is a SUB-limit rather than an addition: the check-up is allowed WITHIN the
# ₹25,000 or ₹50,000 above, not on top of it.
#
# It is deliberately NOT a separate DeductionLine: it does not change the
# section's ceiling, only what may be counted towards it, so a reader looking
# for "what did §80D allow" must see one figure.
LIMIT_80D_PREVENTIVE_PAISE: int = 5_000 * 100

# IT Act Section 80TTA (savings interest for non-senior)
LIMIT_80TTA_PAISE: int = 10_000 * 100

# IT Act Section 80TTB (all interest for senior citizen)
LIMIT_80TTB_PAISE: int = 50_000 * 100

# IT Act Section 24(b) — home loan interest self-occupied
LIMIT_24B_PAISE: int = 200_000 * 100

# IT Act Section 71(3A) — the most house-property LOSS that may be set off
# against income under any other head in a year, under the OLD regime. It is
# ₹2,00,000 like §24(b) above and is a different rule about a different thing:
# §24(b) caps a DEDUCTION for interest, §71(3A) caps a SET-OFF of the
# resulting loss. Keeping one constant for both invited the next reader to
# "simplify" two independent limits into one. Under the NEW regime §115BAC(2)
# allows no such set-off at all, so this limit does not apply there.
LIMIT_SET_OFF_71_3A_PAISE: int = 200_000 * 100


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class Deductions80C:
    """IT Act Section 80C eligible investments."""
    ppf_paise: int = 0
    elss_paise: int = 0
    lic_paise: int = 0
    nsc_paise: int = 0
    home_loan_principal_paise: int = 0
    tuition_fees_paise: int = 0
    fd_5yr_paise: int = 0
    sukanya_samriddhi_paise: int = 0
    ulip_paise: int = 0
    # Anything eligible under §80C that is not one of the named buckets above —
    # a term deposit with a scheduled bank, NPS under §80CCD(1), stamp duty on
    # a house, and so on. §80C(2) runs to twenty-odd clauses and enumerating
    # them all as fields would still miss one; the aggregate limit in §80CCE
    # applies to the total either way, which is what total_paise feeds.
    other_paise: int = 0

    def total_paise(self) -> int:
        return (self.ppf_paise + self.elss_paise + self.lic_paise
                + self.nsc_paise + self.home_loan_principal_paise
                + self.tuition_fees_paise + self.fd_5yr_paise
                + self.sukanya_samriddhi_paise + self.ulip_paise
                + self.other_paise)


@dataclass
class Deductions80D:
    """IT Act Section 80D — health insurance, and TWO ROUTES THAT ARE NOT IT.

    Every figure here was read off §80D and the 2025 Act's s.126 on
    17-12-2026; each is pinned exactly by
    `tests/test_a_chapter_vi_a_deduction_has_its_own_section.py`.

    THE PREVENTIVE HEALTH CHECK-UP IS INSIDE THE CEILING, NOT ON TOP OF IT.
    ₹5,000 may be spent on check-ups, for the assessee's side and the parents'
    side TOGETHER (§80D(2A)), and it is the one part of §80D that may be paid
    in cash. It counts within each side's ceiling, never above it.

    AND A SENIOR CITIZEN WITH NO POLICY MAY CLAIM THE MEDICAL EXPENDITURE
    ITSELF (IT-32). Where no insurance is in force on a senior citizen, actual
    medical expenditure on them counts against the SAME ₹50,000 ceiling. That
    is the route a CA needs most often — an eighty-year-old parent no insurer
    will cover — and there was no field for it, so the spend went into the
    unlabelled "other deductions" figure with no cap at all.

    The two are mutually limited, not cumulative: expenditure and premium share
    one ceiling per person, which is why `eligible_paise` sums them BEFORE
    capping rather than capping each.
    """
    self_family_premium_paise: int = 0
    self_family_is_senior: bool = False
    parents_premium_paise: int = 0
    parents_is_senior: bool = False
    #: Preventive health check-up, WITHIN the ceiling. Split self/parents
    #: because each side has its own ceiling to be counted against.
    self_family_preventive_paise: int = 0
    parents_preventive_paise: int = 0
    #: Medical expenditure on a senior citizen who has NO policy. The proviso
    #: asks that of "such person", so a premium paid for the OTHER parent does
    #: not shut it out: the two are added and share the ₹50,000 (the second
    #: proviso; s.126(4) and (7) of the 2025 Act). Ignored where that side is
    #: not a senior citizen.
    self_family_medical_paise: int = 0
    parents_medical_paise: int = 0

    @staticmethod
    def _side_without_checkup(premium: int, medical: int, is_senior: bool,
                              limit: int) -> int:
        # Medical expenditure only on a SENIOR with no policy, which is what the
        # field means. Until 25-12-2026 a premium anywhere on the side dropped it,
        # so one insured parent cost the claim for the other.
        counted = premium + (medical if is_senior else 0)
        return min(counted, limit)

    def eligible_paise(self) -> int:
        self_limit = LIMIT_80D_SELF_SENIOR_PAISE if self.self_family_is_senior else LIMIT_80D_SELF_PAISE
        parents_limit = LIMIT_80D_PARENTS_SENIOR_PAISE if self.parents_is_senior else LIMIT_80D_PARENTS_PAISE
        self_side = self._side_without_checkup(
            self.self_family_premium_paise, self.self_family_medical_paise,
            self.self_family_is_senior, self_limit)
        parents_side = self._side_without_checkup(
            self.parents_premium_paise, self.parents_medical_paise,
            self.parents_is_senior, parents_limit)
        # THE CHECK-UP IS ₹5,000 FOR BOTH SIDES TOGETHER. §80D(2A): where the
        # amounts in clauses (a) and (b) of sub-section (2) are paid on account
        # of preventive health check-up, the deduction "shall be allowed to the
        # extent it does not exceed in the aggregate five thousand rupees"; the
        # 2025 Act's s.126(3) says "up to ₹ 5000 in aggregate" of (2)(a) or
        # (2)(b) (both read 17-12-2026, and found by the readings of 15-12-2026).
        # It was capped at ₹5,000 on EACH side, which over-claimed up to ₹5,000.
        # Each side's check-up still counts only within that side's own ceiling,
        # and the ₹5,000 is the most the two together may add: the text sets
        # the aggregate and leaves no order between the sides, so the larger
        # total the caps permit is the one allowed.
        checkup = min(
            LIMIT_80D_PREVENTIVE_PAISE,
            min(self.self_family_preventive_paise, self_limit - self_side)
            + min(self.parents_preventive_paise, parents_limit - parents_side))
        return self_side + parents_side + checkup


# IT Act Section 80G(4) — the qualifying limit. Donations in the "subject to
# qualifying limit" category qualify only up to ten per cent of adjusted
# gross total income; the excess "shall be ignored".
LIMIT_80G_QUALIFYING_PERCENT: int = 10

# IT Act Section 80G(5D) — no deduction at all for a donation of any sum
# EXCEEDING ₹2,000 unless it was paid by a mode other than cash. Exactly
# ₹2,000 in cash is still allowed; ₹2,001 is not.
LIMIT_80G_CASH_PAISE: int = 2_000 * 100


@dataclass
class Donation80G:
    """One donation claimed under IT Act Section 80G.

    `deduction_pct` (100 or 50) and `subject_to_qualifying_limit` are two
    INDEPENDENT facts about the donee, and the section's four categories are
    their product: 100% without limit (the PM National Relief Fund, the National
    Defence Fund and the rest of Section 80G(1)(i)'s list but the two next), 50%
    without limit, 100% subject to the limit (Section 80G(2)(a)(vii) and (c),
    which that list also names), and 50% subject to the limit
    (the residual case — an approved fund or institution under
    Section 80G(2)(a)(iv)). Only `deduction_pct` existed before, which could
    not express the difference at all, so every donation was deducted at its
    percentage with no ceiling: ₹9,00,000 at 50% gave a ₹4,50,000 deduction
    against a ₹10,00,000 salary.

    The default is True — subject to the limit — because that is the
    residual category the section itself puts an unlisted donee in, and
    because it is the direction that cannot over-claim. A donation to a donee
    Section 80G(4) does not name has to be marked.

    `paid_in_cash` is deliberately tri-state, and None means "not stated".
    Section 80G(5D) allows a donation over ₹2,000 only where "such sum is paid
    by any mode other than cash", so the mode is a condition of the deduction:
    until somebody states it, nothing is deducted for that donation and the
    answer names it (POST-A-998). It was deducted with a warning until then.
    """
    description: str
    amount_paise: int
    deduction_pct: int  # 100 or 50
    subject_to_qualifying_limit: bool = True
    paid_in_cash: Optional[bool] = None

    def disallowed_by_80g_5d(self) -> bool:
        """Section 80G(5D): a cash donation over ₹2,000 gets no deduction."""
        return bool(self.paid_in_cash) and self.amount_paise > LIMIT_80G_CASH_PAISE

    def mode_of_payment_unstated(self) -> bool:
        """Over ₹2,000 and nobody said how it was paid — the one case where
        Section 80G(5D) could change the answer and the input cannot say."""
        return self.paid_in_cash is None and self.amount_paise > LIMIT_80G_CASH_PAISE

    def is_deductible(self) -> bool:
        """Whether Section 80G(5D) lets the donation in: ₹2,000 or less, or stated to be paid by a mode other than cash."""
        return not self.disallowed_by_80g_5d() and not self.mode_of_payment_unstated()

    def deduction_before_qualifying_limit_paise(self) -> int:
        """Amount × percentage, i.e. the deduction BEFORE Section 80G(4)'s
        ceiling is applied to the aggregate. Never the final figure for a
        donation subject to the qualifying limit — deliberately not called
        `eligible_paise`, because a method with that name returning a
        pre-ceiling number is exactly how the ceiling got skipped."""
        if not self.is_deductible():
            return 0
        return self.amount_paise * self.deduction_pct // 100


def compute_80g_deduction(
    donations: list[Donation80G], adjusted_gti_paise: int,
) -> tuple[int, list[str]]:
    """Section 80G deduction for a year's donations, and the warnings that
    explain any amount the section refused.

    Section 80G(4): where the aggregate of the donations in the categories
    that carry a qualifying limit exceeds ten per cent of adjusted gross
    total income, "the amount in excess ... shall be ignored". The ceiling
    applies to the AGGREGATE of those donations, and Section 80G(1) then
    applies 100% or 50% to what qualifies.

    FLAGGED, not guessed: where the ceiling bites AND the limited donations
    carry different percentages, the section does not say which of them the
    qualifying amount is made up of. Long-standing practice adjusts the
    ceiling against the 100% donations first, as more beneficial to the
    assessee; this function apportions the qualifying amount pro rata by
    donation instead, which can never exceed the most-beneficial figure, and
    where the choice changed the answer it says so with the other figure, so
    the CA sees both. Adopting the most-beneficial ordering is a one-line
    change here once somebody confirms it against the section rather than
    against a textbook."""
    warnings: list[str] = []
    allowed = [d for d in donations if d.is_deductible()]

    refused = [d for d in donations if d.disallowed_by_80g_5d()]
    if refused:
        total_refused = sum(d.amount_paise for d in refused)
        warnings.append(
            f"Section 80G(5D): {rupee_whole_text(total_refused)} of donations was paid in cash in "
            f"sums exceeding ₹2,000. No deduction is allowed for those donations."
        )

    unstated = sum(d.amount_paise for d in donations if d.mode_of_payment_unstated())
    if unstated:
        warnings.append(
            f"Section 80G(5D): how {rupee_whole_text(unstated)} of donations of more than ₹2,000 each was paid is "
            f"not stated, so nothing is deducted for it yet. The section allows such a donation only where it is "
            f"paid by a mode other than cash. Say how each was paid and the deduction is worked out."
        )

    # Category A/B — deductible without any qualifying limit.
    deduction = sum(d.deduction_before_qualifying_limit_paise()
                    for d in allowed if not d.subject_to_qualifying_limit)

    limited = [d for d in allowed if d.subject_to_qualifying_limit]
    gross_limited = sum(d.amount_paise for d in limited)
    if not gross_limited:
        return deduction, warnings

    ceiling = max(0, adjusted_gti_paise) * LIMIT_80G_QUALIFYING_PERCENT // 100
    qualifying = min(gross_limited, ceiling)

    if qualifying >= gross_limited:
        deduction += sum(d.deduction_before_qualifying_limit_paise() for d in limited)
        return deduction, warnings

    # The ceiling bites. Apportion it pro rata; integer division floors, so
    # the sum of the parts never exceeds the qualifying amount.
    unlimited_part = deduction
    for d in limited:
        share = d.amount_paise * qualifying // gross_limited
        deduction += share * d.deduction_pct // 100
    warnings.append(
        f"Section 80G(4): donations subject to the qualifying limit total "
        f"{rupee_whole_text(gross_limited)}, of which only {rupee_whole_text(qualifying)} qualifies — "
        f"10% of adjusted gross total income ({rupee_whole_text(max(0, adjusted_gti_paise))}). "
        f"The limit is only for the donees Section 80G(4) names, so a donation to any other, such as "
        f"the PM National Relief Fund, should be marked as not subject to it."
    )
    if len({d.deduction_pct for d in limited}) > 1:
        in_full = min(qualifying, sum(d.amount_paise for d in limited if d.deduction_pct == 100))
        other = unlimited_part + in_full + (qualifying - in_full) * 50 // 100
        warnings.append(
            "Section 80G(4) caps the aggregate of the limited donations but does not say "
            "how the qualifying amount is split between the 100% and 50% categories. It has "
            f"been apportioned pro rata here, which gives a deduction of {rupee_whole_text(deduction)}. Taken "
            f"against the 100% donations first, as practice commonly does, it would be {rupee_whole_text(other)}. "
            "CA review required."
        )
    return deduction, warnings


@dataclass
class HRADetails:
    """IT Act Section 10(13A) — House Rent Allowance."""
    basic_salary_paise: int = 0
    hra_received_paise: int = 0
    rent_paid_paise: int = 0
    is_metro: bool = False

    def exemption_paise(self) -> int:
        """Min of: actual HRA, 50%/40% of basic, rent paid minus 10% of basic."""
        if self.rent_paid_paise == 0:
            return 0
        pct_basic = 5000 if self.is_metro else 4000  # basis points
        half_basic = self.basic_salary_paise * pct_basic // 10000
        rent_minus_ten = max(0, self.rent_paid_paise - self.basic_salary_paise * 1000 // 10000)
        return min(self.hra_received_paise, min(half_basic, rent_minus_ten))


#: The rate of §115BBC(1)(i) and §115BBI(1)(i), and of s.334(1)(a) of the 2025 Act, on a trust's anonymous donations and specified income.
SPECIFIED_INCOME_RATE_PERCENT = 30

#: Said when an employer NPS contribution is entered with no salary to cap it against (POST-A-719).
SECTION_80CCD2_SALARY_GAP = (
    "§80CCD(2) was not allowed: its limit is a percentage of the employee's salary, which the Act defines as basic pay plus "
    "dearness allowance where the terms of employment count it, and excluding every other allowance and perquisite. Enter that "
    "salary figure to allow the employer's NPS contribution; the gross salary is not used, because it includes the allowances "
    "the Act leaves out.")

#: §87A opens "An assessee, being an individual resident in India" (stored text, read 15-12-2026, POST-A-719).
NON_RESIDENT_NO_87A = ("No §87A rebate: §87A reaches \"an assessee, being an individual resident in India\", and this client is "
                       "recorded as not resident in India for the year.")
#: The Finance Act's higher exemption at sixty and eighty is for "every individual, being a resident in India" (Finance Act 2025,
#: s.2 provisos and Part I Paragraph A items (II) and (III), read 15-12-2026, POST-A-719).
NON_RESIDENT_SENIOR_SLAB = ("The higher exemption at sixty and at eighty is for \"every individual, being a resident in India\", "
                            "and this client is recorded as not resident, so the general slabs were used.")


def _deduction_80ccd2(req, result) -> int:
    """§80CCD(2): the employer's NPS contribution up to the year's and regime's percentage of salary. With no salary figure nothing
    is allowed and the gap is named, never the gross (POST-A-719)."""
    cap_percent = section_80ccd2_cap_percent(
        is_government_employee=req.is_government_employee, use_new_regime=req.use_new_regime, fy=req.fy)
    if req.salary_for_80ccd2_paise is None:
        if req.employer_nps_80ccd2_paise > 0:
            result.warnings.append(SECTION_80CCD2_SALARY_GAP)
        return 0
    return min(req.employer_nps_80ccd2_paise, req.salary_for_80ccd2_paise * cap_percent // 100)


def rebate_87a_paise(total_income_paise: int, *, slab_tax: int, other_tax: int, rule, cap_at_slab_tax: bool) -> int:
    """The s.87A deduction, from the income-tax on total income less the s.112A tax.

    `slab_tax` is the tax at the slab rates; `other_tax` the tax on s.111A and s.112 gains (s.112A(6) takes the s.112A tax out, so
    it is never passed). At or under the threshold the deduction is the lower of that tax and the cap; above it, only where the rule
    grants marginal relief, it is the amount by which that tax exceeds the income above the threshold (the first proviso's clause
    (b)). `cap_at_slab_tax` is the new regime's limit (the second proviso; for FY 2023-24 and 2024-25 the Department's own return
    form, POST-A-871): the deduction never exceeds the slab tax. With no special-rate
    tax this is exactly `statutory_rates.apply_rebate_87a`, which a test asserts.
    """
    tax_on_total = slab_tax + other_tax
    if total_income_paise <= rule.threshold_paise:
        deduction = min(tax_on_total, rule.max_rebate_paise)
    elif rule.marginal_relief:
        deduction = max(0, tax_on_total - (total_income_paise - rule.threshold_paise))
    else:
        deduction = 0
    return min(deduction, slab_tax) if cap_at_slab_tax else deduction


def _assessment_year_for(fy: str | None) -> str | None:
    """The assessment year an FY is assessed in — FY 2025-26 -> AY 2026-27.

    Used here only to test whether a brought-forward loss has run out of years;
    a label this cannot parse gives None, and loss_set_off then falls back to
    the row's own is_expired flag rather than guessing the loss is still alive.

    The rule itself (IT Act s.2(9) with s.3, AY = FY + 1) now lives in
    `core.ist_clock.assessment_year_for`, because the request models that carry
    both labels ask it too. This name is kept as a delegate — tests import it —
    rather than as a second implementation.
    """
    return assessment_year_for(fy)


@dataclass
class ITRComputeRequest:
    """Full income + deduction inputs for ITR computation."""
    # Income heads (all paise)
    gross_salary_paise: int = 0
    other_income_paise: int = 0        # interest, dividend etc
    # How much of `other_income_paise` is dividend. None is "not said", which the surcharge names; 0 is an answer (POST-A-860).
    dividend_income_paise: Optional[int] = None
    house_property_income_paise: int = 0   # negative = loss
    business_income_paise: int = 0
    # Add-backs to business income accepted by the CA in the computation
    # workspace: §40A(3) cash payments, §43B liabilities unpaid by the §139(1)
    # due date, and anything else disallowed. A disallowance INCREASES taxable
    # business income — before this field existed the workspace recorded them,
    # displayed them, and changed the computed tax by exactly nothing.
    disallowances_paise: int = 0
    # Presumptive business income under §44AD / §44ADA / §44AE, computed by
    # domain.income_tax.presumptive and supplied here as the already-determined
    # figure. When set, it REPLACES business_income_paise rather than adding to
    # it: under a presumptive scheme the statutory percentage IS the business
    # income, and §44AD(2) / §44ADA(2) / §44AE(3) deem every deduction under
    # §30 to §38 already allowed. Adding book profit on top would tax the same
    # business twice.
    presumptive_income_paise: Optional[int] = None
    # IT-10. Brought-forward losses from earlier years, as
    # brought_forward_losses holds them. Each is set off ONLY against the head
    # its own section reaches — §72 business, §73 speculation, §71B house
    # property, §74 capital — by domain.income_tax.loss_set_off, which is where
    # the rules and their reasons live. Before this field existed the workspace
    # recorded them, the screen displayed them, and the computed tax moved by
    # exactly nothing.
    brought_forward_losses: list = field(default_factory=list)
    # How much of a business-head loss (the year's own, or depreciation brought
    # forward under §32(2)) the CA sets against each capital gain, as
    # {"stcg": paise, "ltcg": paise, "ltcg_other": paise}. §71(2) says "may",
    # and the gains bear rates of their own, so nothing is set against one
    # unless it is said here.
    losses_against_gains: dict = field(default_factory=dict)
    # FY 2024-25 only (POST-A-721): how much of each gain below arose on transfers BEFORE 23-07-2024, as
    # {"stcg": paise, "ltcg": paise, "ltcg_other": paise}. The Finance (No. 2) Act 2024 charges the two sides of that day at
    # different rates, so in that year a gain with no such statement is refused (`gains_by_rate.rows_for`); None is "not stated".
    capital_gains_before_split: Optional[dict] = None
    capital_gains_stcg_paise: int = 0
    capital_gains_ltcg_paise: int = 0      # equity, 12.5% (Section 112A)
    capital_gains_ltcg_other_paise: int = 0  # property, debt MF etc, 12.5%/20%
    exempt_income_paise: int = 0

    # WHO IS BEING ASSESSED. "individual" takes the slab path below; "firm",
    # "llp" and "domestic_company" take the flat entity rate in
    # domain.income_tax.entity_rates and then the §115JB/§115JC minimum.
    #
    # Defaulted to "individual" so every existing caller is unchanged — but
    # `entity_type` is the field the API actually resolves this from, because
    # the mapping (a PROPRIETORSHIP is an individual; a trust is refused) is
    # statutory knowledge and belongs in apps/api, not on a screen.
    assessee_kind: str = "individual"

    # AOP and BOI only (§167B). Whether the members' shares are determinate and
    # known, and — where they are — whether any member's own total income
    # exceeds the maximum amount not chargeable to tax. NEITHER is held against
    # a client record, so each is the CA's answer to this computation, and an
    # unstated one is REFUSED (domain/income_tax/aop_boi.UNSTATED_REFUSAL)
    # rather than assumed: the two guesses charge the association on the slabs
    # or at the top rate from the first rupee, and the Act decides which.
    aop_shares_determinate: Optional[bool] = None
    aop_any_member_over_exemption: Optional[bool] = None

    # A TRUST only (POST-C-104). What the deed says, which no record holds: `trust_basis` asks it and refuses an unanswered question. The three
    # amounts are `trust_income`'s: what is taxed at ordinary rates, and the two taxed at 30% (§115BBI and §115BBC; s.337 of the 2025 Act).
    trust_nature: Optional[str] = None
    trust_in_writing: Optional[bool] = None
    trust_shares_known: Optional[bool] = None
    trust_exception: Optional[str] = None
    trust_income_paise: int = 0
    specified_income_115bbi_paise: int = 0
    anonymous_donations_115bbc_paise: int = 0

    # A CO-OPERATIVE SOCIETY only (POST-C-104): its rates ("normal", "115BAD" or "115BAE"), what of its income §115BAE taxes at 22%, and the
    # deduction `section_80p` worked out.
    society_regime: str = "normal"
    society_other_income_paise: Optional[int] = None
    # What a §115BAB company did not make: 22% and no expense against it (POST-A-962). None is "not stated".
    company_other_income_paise: Optional[int] = None
    # A company registered as a charity, §12AB (§332 of the 2025 Act): the three trust figures above are then its own (POST-A-961).
    company_is_registered_charity: bool = False
    deduction_80p_paise: int = 0

    # Company only. §115BAA (22%) and §115BAB (15%) are ELECTIONS, and their
    # surcharge is a flat 10% whatever the income — reusing the normal
    # brackets for a company that has opted in understates its tax by a tenth.
    company_regime: str = "normal"
    # Whether a §115BAA/§115BAB (2025 Act s. 200/201) company is a business trust's special purpose vehicle (Schedule V
    # Note 2): from FY 2026-27 its surcharge is 25%, not 10% (POST-A-654). None: not said, and the working says so.
    special_purpose_vehicle: Optional[bool] = None
    # The 25%/30% test looks at the turnover of a year TWO BACK, not the year
    # being taxed — entity_rates.turnover_reference_fy names it. Absent, the
    # higher rate is used: the concession has to be established rather than
    # assumed.
    turnover_in_reference_year_paise: Optional[int] = None
    # §115JB book profit (a company) and §115JC's trigger (a firm or LLP).
    # Book profit is NOT taxable income — the gap between them is the whole
    # reason §115JB exists — so it cannot be derived here and is supplied.
    book_profit_paise: Optional[int] = None
    claimed_specified_deduction: bool = False
    # The AY the MAT/AMT credit is measured from, for its fifteen-year expiry.
    assessment_year_end: Optional[int] = None
    # Credit carried forward under the 1961 Act's §115JAA as on 31-03-2026, each as the CA's working states it: its amount
    # and the last tax year it may be set off in (POST-A-637). Set off from tax year 2026-27 by s. 206(3) or (4) of the
    # 2025 Act; the order is the CA's.
    mat_credit_brought_forward: list = field(default_factory=list)

    # Regime
    use_new_regime: bool = True
    is_senior_citizen: bool = False       # 60-80 years
    is_very_senior_citizen: bool = False  # > 80 years

    # WAS THIS ASSESSEE RESIDENT IN INDIA THIS YEAR (IT Act §6)?
    #
    # Defaulted True because this engine was ALREADY assuming it, silently, in
    # two places: §87A reaches "an individual, being a resident" and is granted
    # here unconditionally, and §80G's adjusted-GTI base deliberately omits the
    # §§115A/115AB/115AC/115AD income a non-resident can have (see that
    # comment). Making the assumption a field states it rather than changing
    # it — and gives the basic-exemption absorption below the test its own
    # provisos require, without inventing residence for callers that never
    # said. A caller that knows better can now say so.
    #
    # NOT derived from the client record: `clients` has no residential status
    # column, and §6 turns on days present in India, which no ledger holds.
    is_resident: bool = True

    # Financial year (e.g. "2025-26"); defaults to the current FY. See
    # domain.income_tax.statutory_rates for which years are verified.
    fy: Optional[str] = None

    # Deductions (only applicable under old regime except standard deduction
    # and 80CCD(2))
    s80c: Deductions80C = field(default_factory=Deductions80C)
    nps_80ccd1b_paise: int = 0
    # Section 80CCD(2) — employer's NPS contribution. Available under both
    # regimes. `salary_for_80ccd2_paise` is the "salary" the cap is a
    # percentage of: Explanation (ii) to s.80CCD (2025 Act s.124(13)(b)) counts
    # dearness allowance "if the terms of employment so provide, but excludes
    # all other allowances and perquisites". Not supplied, nothing is allowed
    # and the gap is named: gross salary carries exactly the allowances the
    # Explanation excludes, so it would over-allow (POST-A-719).
    employer_nps_80ccd2_paise: int = 0
    is_government_employee: bool = False
    salary_for_80ccd2_paise: Optional[int] = None
    s80d: Deductions80D = field(default_factory=Deductions80D)
    donations_80g: list[Donation80G] = field(default_factory=list)
    savings_interest_80tta_paise: int = 0
    hra: HRADetails = field(default_factory=HRADetails)
    home_loan_interest_24b_paise: int = 0
    #: §80E, §80EE/§80EEA, §80DD, §80DDB, §80U and §80GG, EACH WITH ITS OWN
    #: LIMIT (IT-32). Everything in here used to go through
    #: `other_deductions_paise` — one unlabelled figure with no ceiling and no
    #: section — which is exactly the set of deductions most likely to be
    #: questioned. domain/income_tax/chapter_vi_a.py is the authority.
    chapter_vi_a: "ChapterVIAClaims" = field(default_factory=lambda: ChapterVIAClaims())
    other_deductions_paise: int = 0

    # TDS already deducted (for net payable computation)
    tds_deducted_paise: int = 0
    advance_tax_paid_paise: int = 0
    #: Credit for tax paid abroad (POST-C-103), as the CA claims it: with a country that has a treaty (s.90, s.90A) and with one that has none (s.91). Two figures,
    #: because the return has a box for each. `domain/income_tax/foreign_tax_credit` is the working.
    relief_90_90a_paise: int = 0
    relief_91_paise: int = 0
    #: Shares an eligible start-up allotted its employee (POST-B-127): the part of the salary they are, the tax on them the CA puts off, and what an earlier
    #: year's make payable now. `domain/income_tax/startup_esop` is the rule.
    startup_esop_perquisite_paise: int = 0
    startup_esop_tax_deferred_paise: int = 0
    startup_esop_tax_due_now_paise: int = 0


@dataclass
class ITRComputeResult:
    """Computed ITR result — all amounts in paise."""
    # Income summary
    #: What the brought-forward losses actually relieved, and the per-loss
    #: working behind it — which section reached which head, and what is
    #: carried forward still.
    brought_forward_set_off_paise: int = 0
    brought_forward_set_off: list = field(default_factory=list)
    #: The same for a loss of the year itself (§71; ITR-3 Schedule CYLA).
    current_year_set_off_paise: int = 0
    current_year_set_off: list = field(default_factory=list)
    gross_total_income_paise: int = 0
    total_deductions_paise: int = 0
    # What of them there was no income to take them from: a deduction comes off the income without the gains (§§111A(2), 112(2), 112A(5)) and never below
    # nil (§80A(2)). Stated since 28-12-2026 (POST-A-962): without it a year of gains and little else did not add up, and its sheet was not printed.
    deductions_not_used_paise: int = 0
    #: The TOTAL INCOME, to the nearest ten rupees (s.288A; s.516 of the 2025 Act; `domain/income_tax/rounding`), and what the rounding added or took away.
    taxable_income_paise: int = 0
    total_income_rounding_paise: int = 0

    # Deduction breakdown
    deduction_80c_paise: int = 0
    deduction_80ccd_paise: int = 0
    deduction_80ccd2_paise: int = 0
    deduction_80d_paise: int = 0
    deduction_80g_paise: int = 0
    deduction_80tta_paise: int = 0
    deduction_80p_paise: int = 0
    #: One line per section claimed, with what limited it — the audit trail
    #: `other_deductions_paise` could never carry.
    chapter_vi_a_lines: list = field(default_factory=list)
    chapter_vi_a_paise: int = 0
    #: What each head of income came to, keyed by `itr_json.INCOME_HEAD_KEYS`
    #: (IT-17). Empty for the entity branch, which has no heads — a firm or a
    #: company is taxed on one figure and `assessee` reports how.
    income_heads_paise: dict = field(default_factory=dict)
    deduction_hra_paise: int = 0
    deduction_24b_paise: int = 0
    standard_deduction_paise: int = 0

    # Tax computation
    tax_before_cess_paise: int = 0
    surcharge_paise: int = 0
    #: How the dividend's share of the slab tax was taken, where the dividend changed the surcharge (POST-A-860).
    surcharge_basis: str = ""
    cess_paise: int = 0
    total_tax_paise: int = 0
    rebate_87a_paise: int = 0

    #: How much of the basic exemption the slab income did not use and the
    #: special-rate capital gains absorbed — the proviso to §111A(1), the
    #: proviso to §112(1)(a)(ii) and the second proviso to §112A(2). Zero for
    #: an assessee the provisos do not reach, and zero where the slab income
    #: already used the whole exemption.
    basic_exemption_absorbed_paise: int = 0
    #: Per-section working behind that figure, so a CA can see WHICH gain the
    #: exemption was set against — the statute gives no order and this engine
    #: takes the highest rate first, which is a choice a reader is entitled to
    #: check. One string per bucket that absorbed anything.
    basic_exemption_absorption: list = field(default_factory=list)

    #: THE CAPITAL-GAINS WORKING, ROW BY ROW — and the reason it is here is
    #: that until now it was not anywhere. The two fields above were computed,
    #: documented as existing "so a CA can see WHICH gain the exemption was set
    #: against", and then read by nothing: `grep -rn basic_exemption
    #: apps/api/routers apps/web` returned nothing at all. So a CA saw ₹20,800
    #: of tax on a ₹5,00,000 STCG with no account of the ₹4,00,000 that
    #: vanished, and could not check the highest-rate-first allocation the
    #: engine made on their behalf. CLAUDE.md: a figure the computer gets right
    #: and no screen shows is not a fixed bug.
    #:
    #: One row per special-rate section, always all three, so a zero row is
    #: visibly zero rather than absent. Keys: section, gross_paise,
    #: exempt_paise (§112A's annual exemption, nil on the other two),
    #: absorbed_paise, charged_paise, rate_percent, tax_paise.
    capital_gains_lines: list = field(default_factory=list)
    #: §§111A + 112A + 112 together, before surcharge and cess — the figure
    #: that is added to the slab tax AFTER the §87A rebate, never inside it.
    capital_gains_tax_paise: int = 0
    #: A trust's three figures, and the 30% on the last two (POST-C-104).
    trust_income_paise: int = 0
    specified_income_115bbi_paise: int = 0
    anonymous_donations_115bbc_paise: int = 0
    tax_at_30_paise: int = 0

    #: What the caller sent as §10 exempt income, echoed back.
    #:
    #: The engine does not use it and must not: §10 income does not enter total
    #: income, so the TAX is right without it. But `ITRComputeRequest` has
    #: declared the field since the beginning, the client Tax Computation tab
    #: renders an "Exempt Income (₹)" input, the router accepts it and passes
    #: it in — and `compute()` never read it, so a CA typed a figure into a
    #: live field, it changed nothing, and nothing said so. Echoing it is the
    #: honest half of the fix: the figure IS reportable (Schedule EI), it is
    #: simply not taxable, and a screen can now say which.
    exempt_income_reported_paise: int = 0

    # Payable
    #: What was allowed of the credit for tax paid abroad: it comes off the tax, before what was paid.
    relief_90_90a_paise: int = 0
    relief_91_paise: int = 0
    startup_esop_tax_deferred_paise: int = 0
    startup_esop_tax_due_now_paise: int = 0
    tds_and_advance_paise: int = 0
    net_payable_paise: int = 0  # negative = refund; to the nearest ten rupees (s.288B; s.516 of the 2025 Act)
    net_payable_rounding_paise: int = 0

    # Entity assessees (firm / LLP / domestic company). Empty or zero on the
    # individual path, which is why they are separate fields rather than
    # overloading regime/rate: a reader must be able to tell which charge ran.
    assessee_kind: str = "individual"
    entity_rate_percent: int = 0
    turnover_reference_fy: Optional[str] = None
    entity_workings: list[str] = field(default_factory=list)
    #: Whether the §87A rebate was available to this assessee at all. False for
    #: a HUF, an AOP, a BOI and every entity: a screen reading `rebate_87a_paise
    #: == 0` as "the rebate gave nothing" would show a relief line to somebody
    #: the section never reached. True is the individual's, and the default.
    rebate_87a_applies: bool = True
    #: How §167B charged an AOP or a BOI: "maximum_marginal_rate" or "slab".
    #: Empty for everyone else.
    assessee_basis: str = ""
    #: What the basis leaves out, named (domain/income_tax/aop_boi.CAVEATS).
    assessee_caveats: list[str] = field(default_factory=list)

    # §115JB (company) / §115JC (firm, LLP). The credit is the point: §115JAA
    # and §115JD carry the excess forward for fifteen assessment years, and
    # charging the floor WITHOUT recording the credit turns a timing difference
    # into a permanent cost that is invisible in the year it is incurred.
    minimum_tax_section: str = ""
    minimum_tax_applies: bool = False
    minimum_tax_paise: int = 0
    minimum_tax_applied: bool = False
    minimum_tax_credit_paise: int = 0
    minimum_tax_credit_expires_after_ay: Optional[int] = None
    minimum_tax_reasons: list[str] = field(default_factory=list)
    # §115JAA credit brought forward and set off this year (POST-A-637): what was set off, carried forward and lapsed,
    # the limb of s. 206 that applied ("" where none could), and why.
    mat_credit_set_off_paise: int = 0
    mat_credit_carried_forward_paise: int = 0
    mat_credit_lapsed_paise: int = 0
    mat_credit_limb: str = ""
    mat_credit_reasons: list[str] = field(default_factory=list)

    # Meta
    regime: str = "new"
    fy: str = ""
    rates_verified: bool = True  # False -> see domain.income_tax.statutory_rates
    warnings: list[str] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)


def _state_deductions(req: "ITRComputeRequest", result: "ITRComputeResult", deductions: int) -> None:
    """Put the deductions on the result, and say where they stand beside a presumptive income that no text read settles whether
    section 58(4) of the 2025 Act shuts them out too."""
    result.total_deductions_paise = deductions
    if req.presumptive_income_paise and result.total_deductions_paise > 0 and under_section_58(req.fy):
        result.warnings.append(
            f"Section 58(4) of the Income-tax Act 2025 says no deduction allowable under the Act is allowed against a presumptive income. "
            f"{rupee_whole_text(result.total_deductions_paise)} of deductions is taken here from the gross total income, as before. "
            "Whether section 58(4) reaches those deductions is not settled by any text read: decide it before filing.")


def _state_total_income(result: "ITRComputeResult", computed_paise: int) -> int:
    """The total income to the nearest ten rupees (s.288A of the 1961 Act; s.516 of the 2025 Act), stated on the result and returned."""
    result.deductions_not_used_paise = max(0, computed_paise - (result.gross_total_income_paise - result.total_deductions_paise))
    result.taxable_income_paise = nearest_ten_rupees(computed_paise)
    result.total_income_rounding_paise = result.taxable_income_paise - computed_paise
    return result.taxable_income_paise


def _state_net_payable(result: "ITRComputeResult", computed_paise: int) -> None:
    """What is left to pay, or the refund, to the nearest ten rupees (s.288B of the 1961 Act; s.516 of the 2025 Act)."""
    result.net_payable_paise = nearest_ten_rupees(computed_paise)
    result.net_payable_rounding_paise = result.net_payable_paise - computed_paise


def _state_foreign_tax_relief(req: "ITRComputeRequest", result: "ITRComputeResult", tax_paise: int) -> int:
    """The credit for tax paid abroad, taken off `tax_paise` (s.90, s.90A and s.91; ss.159 and 160 of the 2025 Act; rule 128, now rule 76).

    A resident's alone, and never more than the tax: it is "the lower of" the two taxes on each income, so it cannot make a refund by itself."""
    asked = [max(0, int(req.relief_90_90a_paise)), max(0, int(req.relief_91_paise))]
    if not sum(asked):
        return 0
    if not req.is_resident:
        result.warnings.append("The credit for tax paid abroad is a resident's, and this client is recorded as not resident in India for the year, so none is taken off.")
        return 0
    result.relief_90_90a_paise = min(asked[0], tax_paise)
    result.relief_91_paise = min(asked[1], tax_paise - result.relief_90_90a_paise)
    allowed = result.relief_90_90a_paise + result.relief_91_paise
    if allowed < sum(asked):
        result.warnings.append(f"The credit for tax paid abroad entered ({rupee_text(sum(asked))}) is more than the tax it comes off ({rupee_text(tax_paise)}), so it is limited to that tax.")
    return allowed


def _stamp_rate_provenance(result, requested_fy: Optional[str], rates) -> None:
    """Record whether the rates used are the rates for the year that was ASKED.

    `rates_for()` FALLS BACK: a year the registry does not hold silently returns
    `LATEST_VERIFIED_FY`'s figures, still flagged `verified=True` — because that
    flag describes the entry it came from, not the request. Copying it straight
    onto the result made the response assert that a Finance Act had been checked
    for a year nobody had entered.

    So `rates_verified` now means what a reader assumes it means: the rates are
    the verified rates FOR `requested_fy`. A substituted year is false, and says
    so in `warnings` with both years named, because "your 2024-25 computation was
    run at 2025-26 rates" is the sentence a CA needs — a bare false flag is not.

    This is not a refusal. The fallback is deliberate (CLAUDE.md, "the trap that
    makes this list necessary") and several callers depend on getting a number.
    What was wrong was claiming it had been checked.
    """
    # No year named is the present one. From 1 April until its Finance Act is entered the registry does not hold it, and this said last year's rates
    # were checked and gave no warning (POST-A-986).
    requested = (requested_fy or "").strip() or current_fy()
    result.fy = rates.fy
    # The sentences live in `statutory_rates.fy_rate_gap` so payroll, which
    # withholds §192 tax at these same rates, says the same thing in the same
    # words. A year that was held but unverified (FY 2026-27 today) used to set
    # `rates_verified = False` and write NOTHING to `warnings`: a CA reading the
    # words rather than the flag saw no sign of it.
    gap = fy_rate_gap(requested)
    if requested != rates.fy:
        result.rates_verified = False
    else:
        result.rates_verified = rates.verified
    if gap:
        result.warnings.append(gap)


# ── Engine ────────────────────────────────────────────────────────────────────

def _slab_path_result(req: "ITRComputeRequest") -> "ITRComputeResult":
    """A fresh result for the slab path, saying so where a §115JAA credit was entered for an assessee it cannot reach."""
    result = ITRComputeResult()
    if any(int(_credit_of(c).amount_paise) > 0 for c in req.mat_credit_brought_forward):
        result.warnings.append("Credit under §115JAA is a company's, so the credit entered is not set off for this assessee.")
    return result


def _set_off_brought_forward_credit(req: "ITRComputeRequest", result: "ITRComputeResult", fy: str,
                                    tax_on_total_income_paise: int) -> None:
    """s. 206(3) or (4) of the 2025 Act on the credit the request brings forward (POST-A-637), written onto the result."""
    if not req.mat_credit_brought_forward:
        return
    so = set_off_brought_forward_mat_credit(
        fy=fy, assessee_kind=req.assessee_kind, company_regime=req.company_regime,
        tax_on_total_income_paise=tax_on_total_income_paise,
        minimum_alternate_tax_paise=result.minimum_tax_paise if result.minimum_tax_section == "115JB" else None,
        credits=[_credit_of(c) for c in req.mat_credit_brought_forward])
    result.mat_credit_set_off_paise = so.set_off_paise
    result.mat_credit_carried_forward_paise = so.carried_forward_paise
    result.mat_credit_lapsed_paise = so.lapsed_paise
    result.mat_credit_limb = so.limb
    result.mat_credit_reasons = list(so.reasons)
    result.warnings.extend(so.gaps)


def _credit_of(c) -> MatCreditBroughtForward:
    """One brought-forward §115JAA credit, from the dataclass or the request's own dict."""
    if isinstance(c, MatCreditBroughtForward):
        return c
    return MatCreditBroughtForward(amount_paise=int(c.get("amount_paise") or 0), last_tax_year=str(c.get("last_tax_year") or ""))


#: The assessees taxed by `_compute_entity`; everybody else is on the slabs.
_ENTITY_PATH = ("firm", "llp", "domestic_company", "cooperative_society")


class ITREngine:
    """
    Compute ITR tax liability from income and deduction inputs.
    IT Act 1961 — all computation in integer paise.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """

    def _old_regime_deductions(
            self, *, req: ITRComputeRequest, deductions: int, head_reliefs: int, ordinary_income: int, result: ITRComputeResult) -> tuple[int, int]:
        """Chapter VI-A and the two reliefs a head gives, as the old regime allows them: the deductions, and what comes off a head before the total."""
        # 80C
        s80c_total = req.s80c.total_paise()
        s80c_eligible = min(s80c_total, LIMIT_80C_PAISE)
        result.deduction_80c_paise = s80c_eligible
        deductions += s80c_eligible

        # 80CCD(1B) — additional NPS (both regimes allow employer NPS but not employee 80CCD)
        nps_eligible = min(req.nps_80ccd1b_paise, LIMIT_80CCD1B_PAISE)
        result.deduction_80ccd_paise = nps_eligible
        deductions += nps_eligible

        # 80D
        d80d = req.s80d.eligible_paise()
        result.deduction_80d_paise = d80d
        deductions += d80d

        # 80TTA / 80TTB
        if req.is_senior_citizen or req.is_very_senior_citizen:
            tta_ttb = min(req.savings_interest_80tta_paise, LIMIT_80TTB_PAISE)
        else:
            tta_ttb = min(req.savings_interest_80tta_paise, LIMIT_80TTA_PAISE)
        result.deduction_80tta_paise = tta_ttb
        deductions += tta_ttb

        # HRA exemption (Section 10(13A)). NOT Chapter VI-A: §10 exempts
        # the allowance from total income altogether, so it never enters
        # salary in the first place. It reduces the income — see
        # `head_reliefs` above.
        hra_exempt = req.hra.exemption_paise()
        result.deduction_hra_paise = hra_exempt
        head_reliefs += hra_exempt

        # Section 24(b) — home loan interest. NOT Chapter VI-A either:
        # §24 is inside the head "Income from house property" (§§22-27),
        # which is why the return puts it in Schedule HP and not in
        # Schedule VI-A.
        d24b = min(req.home_loan_interest_24b_paise, LIMIT_24B_PAISE)
        result.deduction_24b_paise = d24b
        head_reliefs += d24b

        # ── Chapter VI-A BY SECTION, each with its own limit (IT-32) ──
        #
        # §80E, §80EE/§80EEA, §80DD, §80DDB and §80U. Every one of these
        # used to go through `other_deductions_paise` below — one
        # unlabelled figure, uncapped and unattributed — which is exactly
        # the set a CA is most often asked to substantiate.
        #
        # §80GG is NOT here: its ceiling is a percentage of income after
        # every other Chapter VI-A deduction, so it is added below beside
        # §80G, which takes its base the same way and for the same reason.
        chvia = compute_chapter_vi_a(req.chapter_vi_a)

        # ANYTHING ELSE THE CA CLAIMS, WITH NO SECTION ATTACHED.
        #
        # This IS Chapter VI-A — it is the catch-all for the heads this
        # engine does not model — so it belongs in `deductions`. But
        # nothing here can check it, and that is worth saying out loud
        # rather than leaving as an uncapped addition: §80CCE caps §80C,
        # §80CCC and §80CCD(1) at ₹1,50,000 BETWEEN THEM, and §80E, §80DD,
        # §80DDB, §80U and §80GG each carry a limit of their own. An §80C
        # item routed through here escapes the §80CCE cap entirely, which
        # is the failure worth naming because `Deductions80C` has no field
        # for several §80C(2) clauses and a CA has nowhere else to put
        # them — except `s80c.other_paise`, which exists and IS inside the
        # cap.
        if req.other_deductions_paise > 0:
            deductions += req.other_deductions_paise
            result.warnings.append(
                f"{rupee_whole_text(req.other_deductions_paise)} is claimed as "
                f"'other deductions' with no section stated, so no ceiling "
                f"could be applied to it. §80CCE caps §80C, §80CCC and "
                f"§80CCD(1) at ₹1,50,000 between them, and §80E, §80DD, "
                f"§80DDB, §80U and §80GG each carry their own limit. If any "
                f"part of this is an §80C item, claim it under §80C instead "
                f"— that total is inside the cap.")

        # 80G — computed LAST, because its own ceiling is a percentage
        # of what is left after every other deduction.
        #
        # IT Act Section 80G(4) caps the qualifying amount at 10% of
        # gross total income "as reduced by any portion thereof on which
        # income-tax is not payable under any provision of this Act and
        # by any amount in respect of which the assessee is entitled to
        # a deduction under any other provision of this Chapter" — what
        # is conventionally called adjusted gross total income. Read
        # with Section 112(2) and Section 111A(2), which require the
        # capital gains charged at those special rates to be taken out
        # of gross total income before any Chapter VI-A deduction is
        # computed at all, the base is:
        #
        #     gross total income
        #   − the long-term capital gains in it        (Section 112(2))
        #   − the short-term gains charged u/s 111A    (Section 111A(2))
        #   − every other Chapter VI-A deduction allowed  (Section 80G(4))
        #
        # `ordinary_income` is already gross total income less all three
        # capital-gains buckets, so the base is it less the deductions
        # accumulated above. HRA under Section 10(13A) and the interest
        # under Section 24(b) are in that running total although neither
        # is a Chapter VI-A deduction; both are exemptions/deductions
        # that reduce the head income and so are already outside gross
        # total income properly computed. Subtracting them here puts
        # them where they belong rather than double-counting them.
        #
        # NOT subtracted, and deliberately: income of a non-resident
        # chargeable under Sections 115A/115AB/115AC/115AD, and a share
        # of AOP/BOI profit on which no tax is payable under Section 86,
        # are excluded from the base by their own sections. This engine
        # models a resident assessee and has no input for either, and
        # inventing a figure nobody supplied would move the ceiling in
        # the direction that over-claims. If either is ever added as an
        # input it belongs in this subtraction.
        adjusted_gti = max(0, ordinary_income - head_reliefs - deductions)

        # §80GG BEFORE §80G, and the order is the Act's rather than a
        # preference. §80GG's own limbs are 25% of "total income" and rent
        # over 10% of it, where that figure is gross total income reduced
        # by every OTHER Chapter VI-A deduction — and §80G(4)'s ceiling is
        # in turn reduced by "any amount in respect of which the assessee
        # is entitled to a deduction under any other provision of this
        # Chapter", which §80GG now is. Computing §80G first would leave
        # §80GG out of its base and over-state the donation ceiling.
        add_section_80gg(chvia, req.chapter_vi_a, adjusted_gti)
        result.chapter_vi_a_lines = [l.to_dict() for l in chvia.lines]
        result.chapter_vi_a_paise = chvia.total_allowed_paise
        deductions += chvia.total_allowed_paise
        result.warnings.extend(chvia.gaps)
        # The caveats travel too: the certificates a claim rests on and
        # what the module refuses to compute are the CA's to see.
        result.warnings.extend(chvia.caveats)

        adjusted_gti = max(0, ordinary_income - head_reliefs - deductions)
        d80g, warnings_80g = compute_80g_deduction(req.donations_80g, adjusted_gti)
        result.deduction_80g_paise = d80g
        deductions += d80g
        result.warnings.extend(warnings_80g)
        return deductions, head_reliefs

    def _say_what_the_regime_set_aside(self, *, req: ITRComputeRequest, result: ITRComputeResult) -> None:
        """What was entered and the year's rules did not let through, in words, so that nothing is left out in silence."""
        # 10. Warnings
        if req.use_new_regime and (req.s80c.total_paise() > 0 or req.nps_80ccd1b_paise > 0):
            result.warnings.append(
                "Section 80C/80CCD(1B) deductions are not available under the new regime "
                "(Section 80CCD(2), employer NPS, is — see the deductions breakdown)"
            )
        if req.use_new_regime and req.donations_80g:
            # Same silence as the 80C case above: donations were entered,
            # nothing was deducted, and nothing said why.
            total_donated = sum(d.amount_paise for d in req.donations_80g)
            result.warnings.append(
                f"{rupee_whole_text(total_donated)} of Section 80G donations gives no deduction under "
                f"the new regime — Section 115BAC(2) allows no Chapter VI-A deduction except "
                f"Section 80CCD(2)/80CCH(2)/80JJAA."
            )
        if req.house_property_income_paise < 0:
            loss = -req.house_property_income_paise
            if req.use_new_regime:
                result.warnings.append(
                    f"House property loss of {rupee_whole_text(loss)} is NOT set off against "
                    f"other income under the new regime (Section 115BAC(2)(ii)(b)), and is "
                    f"not carried forward either: Section 115BAC(3) treats it as already used."
                )
            elif loss > LIMIT_SET_OFF_71_3A_PAISE:
                result.warnings.append(
                    f"House property loss capped at ₹2,00,000 (Section 71(3A)). Excess "
                    f"loss {rupee_whole_text((loss - LIMIT_SET_OFF_71_3A_PAISE))} carried forward."
                )
        if req.disallowances_paise > 0:
            result.warnings.append(
                f"{rupee_whole_text(req.disallowances_paise)} of disallowed expenditure has "
                f"been added back to business income."
            )

    def compute(self, req: ITRComputeRequest) -> ITRComputeResult:
        # A firm, an LLP and a company are each taxed on a completely different
        # basis from an individual and from each other. Running them through the
        # slabs below charged nil to ₹4 lakh with a ₹60,000 §87A rebate on a
        # company that owes 22%/25%/30% from the first rupee.
        if req.assessee_kind in _ENTITY_PATH:
            return self._compute_entity(req)

        rates = rates_for(req.fy)
        result = _slab_path_result(req)
        result.regime = "new" if req.use_new_regime else "old"
        _stamp_rate_provenance(result, req.fy, rates)
        result.assessee_kind = req.assessee_kind

        # WHO IS ON THE SLAB PATH, AND WHAT THEY MAY CLAIM (TDS-INCOME-TAX-16).
        # This path used to be the individual's and nobody else's, so a
        # reliefs-by-kind question never arose. A HUF, an AOP and a BOI take it
        # now, and each relief below asks `relief_reach` rather than assuming
        # the assessee is a person: §87A, §16(ia) and the higher exemption at 60
        # and 80 are an individual's alone. For an individual every answer is
        # True, so no individual's figure moves.
        gets_87a = reaches("rebate_87a", req.assessee_kind)
        gets_standard_deduction = reaches("standard_deduction_16ia", req.assessee_kind)
        aop_basis: Optional[aop_boi.Basis] = None
        if req.assessee_kind != "individual":
            refusals, aop_basis = self._screen_non_individual(req)
            if refusals:
                result.validation_errors.extend(refusals)
                return result
            # The senior-citizen flags are an INDIVIDUAL's. Ignoring them gives
            # the general slabs, which is the higher tax — the direction that
            # cannot under-charge — and the answer says so rather than
            # silently differing from what the form was told.
            if ((req.is_senior_citizen or req.is_very_senior_citizen)
                    and not reaches("senior_citizen_slab", req.assessee_kind)):
                result.warnings.append(
                    why_not("senior_citizen_slab", req.assessee_kind)
                    + " The general slabs were used.")
                req = dataclasses.replace(req, is_senior_citizen=False,
                                          is_very_senior_citizen=False)
        req = self._apply_residence(req, result, gets_87a)
        # A year with two capital-gains rates refuses a gain not split by the day of transfer, before anything is worked out.
        self._refuse_what_the_year_cannot_charge(req, rates, result)
        if result.validation_errors:
            return result
        gets_87a = result.rebate_87a_applies

        # 1. Standard deduction on salary (IT Act Section 16(ia)). F17 fix:
        # this used to apply the NEW regime's ₹75,000 to both regimes — the
        # old regime's standard deduction has been ₹50,000 since Finance Act
        # 2019 and was never revised alongside the new-regime increases.
        std_ded_limit = (rates.new_regime_standard_deduction_paise if req.use_new_regime
                         else rates.old_regime_standard_deduction_paise)
        std_ded = (min(std_ded_limit, req.gross_salary_paise)
                   if gets_standard_deduction else 0)
        result.standard_deduction_paise = std_ded

        # 2. Gross Total Income
        # House property: capped at -2,00,000 if self-occupied (Section 71)
        # House property loss, and whether it may be set off at all.
        #
        # OLD regime: §71(3A) caps the set-off against other heads at
        # ₹2,00,000 for the year.
        # NEW regime: §115BAC(2) does not allow the set-off against any other
        # head AT ALL. A loss under this head simply gives no relief this year.
        #
        # The distinction is worth up to ₹2,00,000 of income, and the new
        # regime has been the DEFAULT since AY 2024-25 — so applying the old
        # regime's cap to a new-regime filer understated the tax on the return
        # most people now file.
        house_property_cap = 0 if req.use_new_regime else LIMIT_SET_OFF_71_3A_PAISE
        salary_after_std_ded = max(0, req.gross_salary_paise - std_ded)

        # Disallowed expenditure is added back to business income: the expense
        # was taken in the books but is not deductible, so taxable business
        # income is higher by that amount (§40A(3), §43B and the rest).
        #
        # A presumptive figure REPLACES both. §44AD(2), §44ADA(2) and §44AE(3)
        # deem every deduction under §30 to §38 to have been allowed in
        # computing the presumptive income, so there is nothing left to
        # disallow — adding back a §40A(3) cash payment to a presumptive
        # return would charge tax on an expense the section has already
        # accounted for, and would do it invisibly because both numbers look
        # reasonable on their own.
        if req.presumptive_income_paise is not None:
            business_income = max(0, req.presumptive_income_paise)
        else:
            business_income = req.business_income_paise + max(0, req.disallowances_paise)

        # Capital gains are computed separately (special rates).
        #
        # IT Act Section 71(3): where the net result under the head "Capital
        # gains" is a loss, the assessee is NOT entitled to set it off
        # against income under any other head — Section 74 carries it
        # forward for eight assessment years instead. Each head is therefore
        # floored at zero here, for gross total income and for the
        # special-rate tax alike. A negative figure used to flow straight
        # into both: a ₹5,00,000 short-term capital loss entered against a
        # ₹20,00,000 salary cut the year's tax from ₹1,92,400 to ₹88,400,
        # relief the section expressly denies, and it also produced NEGATIVE
        # tax on the capital-gains line, which reduced the tax on the salary
        # a second time.
        stcg = max(0, req.capital_gains_stcg_paise)
        ltcg = max(0, req.capital_gains_ltcg_paise)
        ltcg_other = max(0, req.capital_gains_ltcg_other_paise)
        gross_gains = {"stcg": stcg, "ltcg": ltcg, "ltcg_other": ltcg_other}
        # THE HEADS AS THE RETURN PRINTS THEM (IT-17), before any loss is set
        # off: Part B-TI asks each head's own income ("enter nil if loss"),
        # then the year's losses at item 7 and the earlier years' at item 9
        # (the ITR-3 notified for AY 2026-27, items 1 to 10). These figures
        # used to be taken AFTER the brought-forward loss, beside that loss's
        # own line, so a CA keying the sheet took the same loss off twice.
        result.income_heads_paise = {
            "salary": salary_after_std_ded,
            "house_property": max(0, req.house_property_income_paise),
            "business_income": max(0, business_income),
            "capital_gains_short_term": stcg,
            # Both §112A equity and §112 other long-term gains: the form's
            # long-term TOTAL is one figure and the split by rate lives in
            # Schedule CG, which this payload does not carry.
            "capital_gains_long_term": ltcg + ltcg_other,
            "capital_gains_total": stcg + ltcg + ltcg_other,
            "other_sources": max(0, req.other_income_paise),
        }
        # A loss of the YEAR first, then the losses brought forward: ITR-3
        # fills Schedule CYLA before Schedule BFLA.
        heads = self._set_off_losses(
            req, result, salary_paise=salary_after_std_ded, business_paise=business_income,
            house_property_cap_paise=house_property_cap, stcg_paise=stcg, ltcg_paise=ltcg, ltcg_other_paise=ltcg_other,
            regime_section="115BAC" if req.use_new_regime else None)
        result.income_heads_paise.update(current_year_set_off=result.current_year_set_off_paise,
                                         brought_forward_set_off=result.brought_forward_set_off_paise)
        stcg, ltcg, ltcg_other = heads["stcg"], heads["ltcg"], heads["ltcg_other"]
        # A trust's own income is worked apart from the heads and no loss reaches it (ITR-7 Part B-TI item 12 sets a loss "against 10v", the heads).
        at_30 = self._state_trust_income(req, result)
        ordinary_income = (heads["salary"] + heads["house_property"] + heads["business"] + heads["other_sources"]
                           + result.trust_income_paise)
        gti = ordinary_income + stcg + ltcg + ltcg_other + at_30

        # 3. Chapter VI-A deductions (only for old regime for most)
        #
        # TWO ACCUMULATORS, NOT ONE, AND THE SPLIT IS THE POINT. §10(13A) HRA
        # is an EXEMPTION that never enters salary, and §24(b) interest is a
        # deduction in computing income under the head "house property"
        # (§22-27). Neither is in Chapter VI-A. Both used to be added to the
        # same running total as §80C and the rest, which left the arithmetic
        # right and two REPORTED figures wrong: gross total income was
        # overstated by their sum, and so was the total this engine labels
        # "Deductions under Chapter VI-A" — the figure itr_json.py writes into
        # SCHEDULE VI-A of the return (itr_json.py:337). An inflated
        # Schedule VI-A with no section behind it is what a §143(1)(a)
        # adjustment is for.
        #
        # `head_reliefs` reduces the income; `deductions` is Chapter VI-A. The
        # sum of the two is what taxable income is computed on, so no tax
        # figure moves — this splits a presentation, it does not change a
        # charge.
        deductions = 0
        head_reliefs = 0

        # 80CCD(2) — employer NPS, deductible under BOTH regimes; the cap is
        # section_80ccd2_cap_percent's (the government/other split and the
        # §115BAC(1A) proviso, with the year it began).
        d80ccd2 = _deduction_80ccd2(req, result)
        result.deduction_80ccd2_paise = d80ccd2
        deductions += d80ccd2

        if not req.use_new_regime:
            deductions, head_reliefs = self._old_regime_deductions(
                req=req, deductions=deductions, head_reliefs=head_reliefs, ordinary_income=ordinary_income, result=result)

        # Gross total income is §14's figure: the heads AFTER each head's own
        # computation, and before Chapter VI-A. So the §10(13A) exemption and
        # the §24(b) interest come off it, and only Chapter VI-A is reported as
        # a deduction — which is what Schedule VI-A carries.
        result.gross_total_income_paise = gti - head_reliefs
        _state_deductions(req, result, deductions)

        # 4. Taxable income
        # Capital gains are excluded from deductions (Section 112A/111A)
        # `head_reliefs + deductions` is what the single accumulator used to
        # hold, so this line computes exactly what it computed before.
        ordinary_taxable = max(0, ordinary_income - head_reliefs - deductions)
        # The TOTAL is rounded (s.288A) and is the total income for every test below; the gains keep their own figures, so the
        # rounding falls on "the total income as reduced by such capital gains", which is what the slabs are applied to.
        taxable_income = _state_total_income(result, ordinary_taxable + stcg + ltcg + ltcg_other + at_30)
        ordinary_taxable = max(0, taxable_income - stcg - ltcg - ltcg_other - at_30)

        # 5. Tax computation (ordinary/slab income only)
        slabs = self._slabs_for(rates, req.use_new_regime, req.is_senior_citizen, req.is_very_senior_citizen)
        # §167B: an AOP or a BOI whose shares are indeterminate, or one of whose
        # members is above the exemption limit, is charged on its WHOLE total
        # income at the maximum marginal rate (§2(29C)) — the top slab from the
        # first rupee, with no basic exemption. The rate is read off the slab
        # table in force, so a Finance Act that moves the top slab moves it.
        at_mmr = (aop_basis is not None
                  and aop_basis.basis == aop_boi.BASIS_MAXIMUM_MARGINAL_RATE)
        if aop_basis is not None:
            result.assessee_basis = aop_basis.basis
            result.assessee_caveats = trust_basis.caveats(req.trust_nature, req.fy) if req.assessee_kind == "trust" else list(aop_boi.CAVEATS)
            result.entity_workings.append(f"{aop_basis.section}: {aop_basis.reason}")
        if at_mmr:
            mmr_percent = aop_boi.maximum_marginal_rate_percent(slabs)
            result.entity_rate_percent = mmr_percent
            tax_on = lambda income: income * mmr_percent // 100  # noqa: E731
        else:
            tax_on = lambda income: slab_tax_paise(income, slabs)  # noqa: E731
        tax = tax_on(ordinary_taxable)

        # Special rate capital gains (add on top of slab tax; never eligible
        # for Chapter VI-A deductions or §87A rebate/marginal relief below —
        # see the F17 fix note ahead of the rebate step). Rates are FY-versioned
        # in statutory_rates.py (R3.1) rather than inline here.
        # IT Act Section 112A: LTCG on equity, less the exemption. The
        # exemption is annual, applied once to the year's aggregate 112A
        # gain — see capital_gains_engine.compute_capital_gains, which is
        # per-transfer and says so. Taken BEFORE the basic-exemption
        # absorption below, and the order does not matter: absorbing first
        # and exempting second gives the same charged base, because both
        # steps floor at zero.
        #
        # WHICH RATE EACH GAIN BEARS is `gains_by_rate.rows_for`: three rows in a year with one rate a section, six in FY 2024-25,
        # whose rates turn on whether the transfer was before 23-07-2024 (and a gain not split by that day is refused there).
        stcg_tax, ltcg_tax, ltcg_other_tax = self._tax_the_gains(
            req, rates, result, ordinary_taxable, gross_gains, {"stcg": stcg, "ltcg": ltcg, "ltcg_other": ltcg_other})
        result.exempt_income_reported_paise = max(0, req.exempt_income_paise)

        # 6. Rebate u/s 87A, from the income-tax ON TOTAL INCOME (POST-A-719,
        # read 15-12-2026 from the stored s.87A and s.112A(6)):
        #   * s.87A gives the deduction "from the amount of income-tax ... on
        #     his total income", which includes the tax on s.111A and s.112
        #     gains; only s.112A(6) carves its own gains out ("from the
        #     income-tax on the total income as reduced by tax payable on such
        #     capital gains"). So under the OLD regime the ₹12,500 may reduce
        #     s.111A and s.112 tax. This engine used to reduce slab tax only,
        #     which over-taxed: ₹3 lakh of slab income and ₹1.5 lakh of s.111A
        #     gain owe ₹32,500 before the rebate, and the rebate is ₹12,500,
        #     not ₹2,500.
        #   * Under the NEW regime the first proviso's clause (b) compares
        #     "the income-tax payable on such total income" with the income
        #     above ₹12 lakh, and the second proviso (from AY 2026-27; 2025
        #     Act s.156(3)) caps the deduction at "the amount of income-tax
        #     payable as per the rates provided in sub-section (1A) of section
        #     115BAC", the slab tax. So the cap keeps the rebate off the
        #     special-rate tax, and the comparison counts it.
        # The old regime's rebate is a hard cliff (crossing ₹5,00,000 by ₹1
        # forfeits it); the new regime's has marginal relief. Both are data on
        # the RebateRule, not a code branch. A HUF, an AOP, a BOI and a
        # non-resident never get it (see `gets_87a`).
        rebate_rule = rates.new_regime_rebate if req.use_new_regime else rates.old_regime_rebate
        rebate = (rebate_87a_paise(taxable_income, slab_tax=tax,
                                   other_tax=stcg_tax + ltcg_other_tax,
                                   rule=rebate_rule,
                                   cap_at_slab_tax=rebate_rule.capped_at_slab_tax)
                  if gets_87a else 0)
        result.rebate_87a_paise = rebate
        # The rebate comes off the slab tax first and only the rest off the
        # s.111A and s.112 tax (the old regime; the new regime's cap keeps it
        # within the slab tax in every year held).
        rebate_on_gains = max(0, rebate - tax)
        self._note_the_other_readings_of_the_rebate(
            result, rebate_rule, rebate, applies=gets_87a and req.use_new_regime, slab_tax=tax, other_tax=stcg_tax + ltcg_other_tax,
            total_income=taxable_income, special_rate_income=stcg + ltcg + ltcg_other)
        ordinary_tax_after_rebate = tax - (rebate - rebate_on_gains)
        capital_gains_tax = stcg_tax + ltcg_tax + ltcg_other_tax  # Sections 111A + 112A + 112
        result.capital_gains_tax_paise = capital_gains_tax
        result.tax_before_cess_paise = ordinary_tax_after_rebate + result.tax_at_30_paise + capital_gains_tax - rebate_on_gains

        # 7. Surcharge (the Finance Act's rate schedule: FA 2025 First Schedule Part I Paragraph A for the old regime and s.2(3)'s
        #    provisos for s.115BAC(1A); FA 2026 Part I-A Paragraph F and s.3(4)(b) Table Sl. No. 10).
        #  (a) Just above a step the total payable is limited to the income-tax AND SURCHARGE payable at the step plus the income
        #      above it (`apply_surcharge_with_marginal_relief`). The baseline is the same charge as the tax itself: the slab
        #      ladder, or the flat top rate under §167B, where there is no nil band to fall back on.
        #  (b) The surcharge on the tax on s.111A, 112A and 112 gains is capped at 15%, and those gains do not count towards the
        #      25% and 37% steps.
        #      Dividend is limited the same way and is on the slabs, so its share of the slab tax is taken in proportion: the slab
        #      tax times the dividend over the income on the slabs, never more dividend than the head kept after losses.
        #      In FY 2021-22 the limit did not name s.112, so that section's gains and their tax are left out of the capped part.
        surcharge = self._surcharge(req, rates, result, slabs[-1].rate_percent, tax_on, taxable_income, stcg + ltcg + ltcg_other,
                                    ordinary_tax_after_rebate, capital_gains_tax - rebate_on_gains, heads["other_sources"], ordinary_taxable,
                                    result.tax_at_30_paise, (0, 0) if rates.s112_gains_are_capped else (ltcg_other, ltcg_other_tax))
        result.surcharge_paise = surcharge

        # 8. Health and Education Cess @ 4% on (tax + surcharge)
        result.cess_paise = cess_paise(result.tax_before_cess_paise + surcharge, rates)
        result.total_tax_paise = result.tax_before_cess_paise + surcharge + result.cess_paise

        # 9. Net payable / refund
        result.tds_and_advance_paise = req.tds_deducted_paise + req.advance_tax_paid_paise
        _state_net_payable(result, max(0, result.total_tax_paise - startup_esop.put_off(req, result)
                                       - _state_foreign_tax_relief(req, result, result.total_tax_paise)) - result.tds_and_advance_paise)

        self._say_what_the_regime_set_aside(req=req, result=result)

        self._say_what_became_of_a_capital_loss(req, result, bool(stcg or ltcg or ltcg_other))
        return result

    @staticmethod
    def _say_what_became_of_a_capital_loss(req: ITRComputeRequest, result: "ITRComputeResult", any_gain: bool) -> None:
        """Names each capital loss that was entered, for an individual and for an entity alike: §§70, 71(3) and 74 say "the assessee"."""
        # A capital loss dropped silently is its own trap — the figure the
        # CA entered simply vanishes from the computation. Name each one,
        # the section that refuses it, and the amount that goes forward.
        capital_loss_heads = (
            ("Short-term capital loss", req.capital_gains_stcg_paise),
            ("Long-term capital loss on listed equity/equity MF (Section 112A)",
             req.capital_gains_ltcg_paise),
            ("Long-term capital loss on other assets (Section 112)",
             req.capital_gains_ltcg_other_paise),
        )
        any_loss = False
        for label, amount in capital_loss_heads:
            if amount < 0:
                any_loss = True
                result.warnings.append(
                    f"{label} of {rupee_whole_text(-amount)} is not set off against income under any "
                    f"other head (Section 71(3)). It is carried forward for eight assessment "
                    f"years (Section 74) — this computation does not maintain that carry-forward."
                )
        if any_loss and any_gain:
            # Section 70(2) lets a short-term loss be set off against ANY
            # capital gain and Section 70(3) lets a long-term loss be set
            # off against a long-term gain, both WITHIN the head. This
            # engine does not do it: the three buckets carry different
            # rates and a different exemption, so which gain a loss is set
            # against changes the tax, and the section does not choose.
            # Flooring each bucket independently can therefore tax a gain a
            # loss in another bucket should have absorbed — never the
            # reverse. The CA enters the net figure per head.
            result.warnings.append(
                "Sections 70(2)/70(3) allow a capital loss to be set off against capital gains "
                "of the right kind WITHIN the head. This computation does not apply that "
                "set-off — each head was taken at its own figure, floored at zero. Enter the "
                "already-net figure per head where an intra-head set-off applies."
            )

    @staticmethod
    def _surcharge(req: ITRComputeRequest, rates: FYTaxRates, result: "ITRComputeResult", top_rate_percent: int, tax_on,
                   taxable_income: int, gains: int, ordinary_tax: int, gains_tax: int, other_sources: int, on_the_slabs: int,
                   tax_at_30: int = 0, uncapped_gains: tuple[int, int] = (0, 0)) -> int:
        """The surcharge on the slab path, naming on the result what it could not settle (POST-A-732). `uncapped_gains` is the gain among
        `gains` whose surcharge the year does not limit (s.112's in FY 2021-22), and its tax: like a trust's 30%, a rate of its own with no
        limit on its surcharge."""
        gains, gains_tax, tax_at_its_own_rate = gains - uncapped_gains[0], gains_tax - uncapped_gains[1], tax_at_30 + uncapped_gains[1]
        own_rate_words = "capital gains" if uncapped_gains[0] else "income taxed at 30%"
        dividend = min(max(0, req.dividend_income_paise or 0), other_sources, on_the_slabs)
        dividend_tax = ordinary_tax * dividend // on_the_slabs if dividend > 0 else 0
        new_cap = rates.new_regime_surcharge_cap_percent if req.use_new_regime else None
        rate, step = resolve_surcharge_bracket(taxable_income, rates.surcharge_brackets, new_cap, capped_income_paise=gains + dividend)
        capped = rates.capital_gains_surcharge_cap_percent
        printed = surcharge_printed_otherwise(rates.fy, taxable_income, gains + dividend)
        if printed:
            result.warnings.append(printed)
        if rate > capped and req.assessee_kind == "aop" and rates.aop_of_companies_is_capped:
            result.warnings.append(
                f"If every member of this association is a company, the Finance Act stops the surcharge at {capped}%. Who the members are is not "
                f"asked here, so {rate}% is charged and may be too high.")
        if rate > capped and req.other_income_paise > 0 and req.dividend_income_paise is None:
            result.warnings.append(
                f"If any of the other income is dividend, the surcharge on the tax on it is limited to {capped}%, and dividend does "
                "not count towards the ₹2 crore above which the rate is higher. How much of it is dividend has not been entered, "
                "so the surcharge shown may be too high.")
        if dividend_tax and resolve_surcharge_bracket(taxable_income, rates.surcharge_brackets, new_cap)[0] > capped:
            result.surcharge_basis = (
                f"{rupee_whole_text(dividend_tax)} of the slab tax is on the dividend of {rupee_whole_text(dividend)}, in proportion to "
                f"the income taxed on the slabs. The surcharge on it stops at {capped}%, and the dividend is left out when the "
                "income is measured against the ₹2 crore and ₹5 crore steps.")
        if not gains and not dividend and not tax_at_its_own_rate:
            return apply_surcharge_with_marginal_relief(taxable_income, ordinary_tax, rates.surcharge_brackets, new_cap, tax_on)
        if not gains and not tax_at_its_own_rate:
            surcharge, may_be_less_by = surcharge_where_dividend_is_capped(
                taxable_income, dividend, ordinary_tax, dividend_tax, rates.surcharge_brackets, new_cap, capped, tax_on)
        else:
            surcharge, may_be_less_by = surcharge_where_gains_are_capped(
                taxable_income, gains + dividend, ordinary_tax - dividend_tax + tax_at_its_own_rate, gains_tax + dividend_tax, rates.surcharge_brackets,
                new_cap, capped, max(top_rate_percent, SPECIFIED_INCOME_RATE_PERCENT), part_at_a_fixed_rate=bool(tax_at_its_own_rate))
        if may_be_less_by:
            result.warnings.append(ITREngine._what_the_step_leaves_open(
                step, "capital gains" if gains else own_rate_words if tax_at_its_own_rate else "dividend", may_be_less_by))
        return surcharge

    def _refuse_what_the_year_cannot_charge(self, req: ITRComputeRequest, rates: FYTaxRates, result: "ITRComputeResult") -> None:
        self._refuse_gains_that_cannot_be_charged(req, rates, result)
        self._ask_what_the_year_had(req, rates, result)

    @staticmethod
    def _ask_what_the_year_had(req: ITRComputeRequest, rates: FYTaxRates, result: "ITRComputeResult") -> None:
        """What a year before FY 2023-24 did not have, refused in words, and the one thing its new regime rested on, said (POST-A-959).

        Asked of the year the rates are FOR: a year the registry does not hold is answered with the latest one's rates, and the sentence
        about that (`_stamp_rate_provenance`) is the one that matters there."""
        if not rates.new_regime_is_an_option:
            return
        year = f"FY {rates.fy}"
        if req.assessee_kind == "cooperative_society" and req.society_regime == "115BAE":
            result.validation_errors.append(
                f"Section 115BAE did not exist in {year}: the Finance Act 2023 inserted it for assessment years beginning on or after 1 April 2024. "
                "Choose the society's ordinary rates or section 115BAD.")
        if req.assessee_kind == "trust" and req.trust_nature == "charitable":
            result.validation_errors.append(
                f"The rules held here for a charitable or religious trust's income are those of FY 2023-24 and later, and the Finance Acts 2022 and "
                f"2023 changed them, so nothing is worked out for {year}.")
        if req.assessee_kind in _ENTITY_PATH or not req.use_new_regime:
            return
        if req.assessee_kind not in ("individual", "huf"):
            result.validation_errors.append(
                f"In {year} the new regime was open to an individual or a Hindu undivided family and to nobody else (section 115BAC(1)). Work this "
                "client out in the old regime.")
            return
        result.warnings.append(
            f"In {year} the new regime was the taxpayer's own choice, made in Form 10-IE, and the old regime applied without it. It had to be "
            "made by the due date of the return under section 139(1) where there was income from business or profession, and otherwise with the "
            "return given under that section (section 115BAC(5)). Check that it was, before using this figure: on those words a later return "
            "cannot make it for the first time.")

    @staticmethod
    def _what_the_step_leaves_open(step: int, what: str, may_be_less_by: int) -> str:
        return (f"Total income is just above {rupee_whole_text(step)}, where the Finance Act limits the surcharge, and it includes {what}. The Act does "
                f"not say which of the income makes up the {rupee_whole_text(step)}, so the surcharge shown may be too high by up to "
                f"{rupee_whole_text(may_be_less_by)}. Check it before filing.")

    # ── A HUF, an AOP or a BOI on the slab path (TDS-INCOME-TAX-16) ────────────

    def _apply_residence(self, req: ITRComputeRequest, result: "ITRComputeResult", gets_87a: bool) -> ITRComputeRequest:
        """What a non-resident does not get (POST-A-719): the claims for residents only are refused into `validation_errors`, the
        senior slabs fall back to the general ones with a warning, and the s.87A rebate is withheld with its reason. Returns the
        request the rest of the computation runs on, and sets `result.rebate_87a_applies`."""
        if not req.is_resident:
            refusals = self._screen_non_resident(req)
            if refusals:
                result.validation_errors.extend(refusals)
                return req
            if req.is_senior_citizen or req.is_very_senior_citizen:
                result.warnings.append(NON_RESIDENT_SENIOR_SLAB)
                req = dataclasses.replace(req, is_senior_citizen=False, is_very_senior_citizen=False)
        result.rebate_87a_applies = gets_87a and req.is_resident
        if not gets_87a:
            result.entity_workings.append(why_not("rebate_87a", req.assessee_kind))
        elif not req.is_resident:
            result.entity_workings.append(NON_RESIDENT_NO_87A)
        return req

    def _screen_non_resident(self, req: ITRComputeRequest) -> list[str]:
        """Refusals for a claim that reaches a RESIDENT only, when the client is recorded as not resident in India this year.

        §80DD(1) opens "an assessee, being an individual or a Hindu undivided family, who is a resident in India", §80DDB "an assessee
        who is resident in India" and §80U(1) "an individual, being a resident" (read 15-12-2026, POST-A-719). Refused rather than
        dropped, as the kind screen above refuses: a screen that sends the claim and gets a tax back has been told it was allowed.
        """
        cv = req.chapter_vi_a
        claimed = (
            ("§80DD", bool(cv.has_disabled_dependant),
             "\"an assessee, being an individual or a Hindu undivided family, who is a resident in India\""),
            ("§80DDB", cv.specified_disease_spend_paise > 0, "\"an assessee who is resident in India\""),
            ("§80U", bool(cv.assessee_is_disabled), "\"an individual, being a resident\""),
        )
        return [f"{section} reaches {words}, and this client is recorded as not resident in India for the year. Remove the claim, "
                "or correct the residence."
                for section, present, words in claimed if present]

    def _screen_non_individual(self, req: ITRComputeRequest):
        """(refusals, aop_basis) for an assessee that is not an individual but
        is taxed on the slab path.

        Every input that reaches only an individual is REFUSED when supplied,
        the way `_compute_entity` refuses an individual's input on a firm: a
        screen that sends an ₹80E figure and gets a tax back has been told the
        deduction was allowed. The refusal quotes the section's own words, from
        `relief_reach`, so a CA can check the claim against the Act rather than
        take the software's word that it is not theirs.

        A refusal here is a `validation_error` and NOTHING is computed, so a
        HUF with an ₹80E claim gets no number at all and not a number that
        quietly dropped the deduction.
        """
        kind = req.assessee_kind
        cv = req.chapter_vi_a
        s80d = req.s80d
        claimed = (
            ("salary_head", int(req.gross_salary_paise or 0) != 0),
            ("hra_10_13a", bool(req.hra.hra_received_paise or req.hra.rent_paid_paise)),
            ("s80ccd_1b", int(req.nps_80ccd1b_paise or 0) != 0),
            ("s80ccd_2", int(req.employer_nps_80ccd2_paise or 0) != 0),
            ("s80c", req.s80c.total_paise() > 0),
            ("s80d", any((s80d.self_family_premium_paise, s80d.parents_premium_paise,
                          s80d.self_family_preventive_paise, s80d.parents_preventive_paise,
                          s80d.self_family_medical_paise, s80d.parents_medical_paise))),
            ("s80tta", int(req.savings_interest_80tta_paise or 0) != 0),
            ("s80e", cv.education_loan_interest_paise > 0),
            ("s80ee", cv.housing_loan_extra_interest_paise > 0),
            ("s80dd", bool(cv.has_disabled_dependant)),
            ("s80ddb", cv.specified_disease_spend_paise > 0),
            ("s80u", bool(cv.assessee_is_disabled)),
            ("s80gg", cv.rent_paid_paise > 0),
        )
        refusals = [why_not(relief, kind) + " Remove the claim."
                    for relief, present in claimed
                    if present and not reaches(relief, kind)]

        basis = None
        if kind == "trust":
            basis, refusal = trust_basis.resolve(
                nature=req.trust_nature, in_writing=req.trust_in_writing, shares_known=req.trust_shares_known, exception=req.trust_exception,
                has_business=bool(req.business_income_paise or req.presumptive_income_paise), fy=req.fy)
            refusals += self._screen_trust(req, basis, refusal)
        elif is_aop_or_boi(kind):
            basis, refusal = aop_boi.resolve_basis(
                shares_determinate=req.aop_shares_determinate,
                any_member_over_exemption=req.aop_any_member_over_exemption,
            )
            if refusal:
                refusals.append(refusal)
            elif basis is not None and basis.basis == aop_boi.BASIS_MAXIMUM_MARGINAL_RATE and any((
                    req.capital_gains_stcg_paise, req.capital_gains_ltcg_paise,
                    req.capital_gains_ltcg_other_paise)):
                # §111A, §112A and §112 charge their gains at their own rates and
                # override a flat charge on the rest. Whether §167B's maximum
                # marginal rate leaves them alone or absorbs them is not
                # something this engine can show a source for, and the two
                # readings differ by more than the whole tax on a listed-equity
                # gain — so nothing is computed rather than choosing.
                refusals.append(
                    "Capital gains are charged at their own rates under §111A, "
                    "§112A and §112, and whether §167B's maximum marginal rate "
                    "displaces those rates for an association is not modelled "
                    "here. Nothing is computed rather than choosing between "
                    "the two readings.")
        return refusals, basis

    @staticmethod
    def _screen_trust(req: ITRComputeRequest, basis: Optional[aop_boi.Basis], refusal: Optional[str]) -> list[str]:
        """What a trust's computation cannot answer: a question about the deed, a charitable trust's figures on a private one, and gains at the top rate."""
        if refusal or basis is None:
            return [refusal or trust_basis.UNSTATED_NATURE]
        out = []
        if req.trust_nature != "charitable" and (req.trust_income_paise or req.specified_income_115bbi_paise or req.anonymous_donations_115bbc_paise):
            out.append("The figures of the trust worksheet are a charitable or religious trust's. Clear them, or say this trust is one.")
        if req.trust_nature == "charitable" and (req.donations_80g or req.other_deductions_paise > 0):
            out.append("The return of a charitable trust, ITR-7, has no place for a deduction under Chapter VI-A. A donation to another registered trust counts in the trust "
                       "worksheet, as income applied. Remove the deduction.")
        if basis.basis == aop_boi.BASIS_MAXIMUM_MARGINAL_RATE and any((
                req.capital_gains_stcg_paise, req.capital_gains_ltcg_paise, req.capital_gains_ltcg_other_paise)):
            out.append("Capital gains are charged at their own rates under §111A, §112A and §112, and whether the maximum marginal rate displaces those rates for a "
                       "private trust is not settled by any text read. Nothing is computed rather than choosing between the two readings.")
        return out

    @staticmethod
    def _state_trust_income(req: ITRComputeRequest, result: ITRComputeResult) -> int:
        """A trust's figures on the result; what is taxed at 30% is returned. Nil for anybody else."""
        if req.assessee_kind != "trust" and not (req.assessee_kind == "domestic_company" and req.company_is_registered_charity):
            return 0
        result.trust_income_paise = max(0, req.trust_income_paise)
        result.specified_income_115bbi_paise = max(0, req.specified_income_115bbi_paise)
        result.anonymous_donations_115bbc_paise = max(0, req.anonymous_donations_115bbc_paise)
        at_30 = result.specified_income_115bbi_paise + result.anonymous_donations_115bbc_paise
        result.tax_at_30_paise = at_30 * SPECIFIED_INCOME_RATE_PERCENT // 100
        return at_30

    # ── The entity charge (firm, LLP, domestic company) ───────────────────────

    #: Inputs that exist only for an individual. Supplied non-zero on an entity
    #: request they are REFUSED rather than ignored: a screen that sends an
    #: ₹80C figure and gets a tax back has been told the deduction was allowed.
    _INDIVIDUAL_ONLY = (
        ("gross_salary_paise", "Income under the head Salaries does not arise "
                               "for a {what}"),
        ("nps_80ccd1b_paise", "§80CCD(1B) is not available to a {what}"),
        ("employer_nps_80ccd2_paise", "§80CCD(2) is not available to a {what}"),
        ("savings_interest_80tta_paise", "§80TTA is not available to a {what}"),
        ("home_loan_interest_24b_paise", "§24(b) interest against salary does "
                                         "not arise for a {what}"),
    )

    #: What this product cannot see and the Act makes the loss depend on. Neither reaches depreciation: both speak of a loss.
    _PARTNER_LEFT = (
        "Section 78 does not let a firm set off the share of a loss that belonged to a partner who has "
        "retired or died, beyond that partner's share of the year's profit. Nothing here records a change of partners, so "
        "check it for each loss set off.")
    _LOSS_AFTER_A_CHANGE = {
        "firm": _PARTNER_LEFT, "llp": _PARTNER_LEFT,
        "domestic_company": "Section 79 limits a loss brought forward by a company in which the public are not substantially interested, where "
                            "its shareholding has changed. Nothing here records the shareholding, so check it for each loss set off.",
    }

    def _set_off_losses(self, req: ITRComputeRequest, result: ITRComputeResult, *, salary_paise: int, business_paise: int,
                        house_property_cap_paise: int, stcg_paise: int, ltcg_paise: int, ltcg_other_paise: int,
                        regime_section: Optional[str]) -> dict[str, int]:
        """Every head after the year's own losses (§71) and then the brought-forward ones, each by its own section. The working of both
        goes on the result; the heads come back at nil or more.

        From tax year 2026-27 section 58(4) of the 2025 Act says "Any loss, allowance or deduction allowable under the provisions of
        this Act, shall not be allowed against the income computed in the manner specified in sub-section (2)", so a presumptive
        income stands outside both set-offs. §44AD(2) of the 1961 Act said that of the deductions under §30 to §38 alone."""
        outside = max(0, business_paise) if req.presumptive_income_paise is not None and under_section_58(req.fy) else 0
        if outside and (req.brought_forward_losses or req.house_property_income_paise < 0 or req.other_income_paise < 0):
            result.warnings.append(
                f"Section 58(4) of the Income-tax Act 2025 allows no loss or allowance against a presumptive income, so nothing was "
                f"set off against the {rupee_whole_text(outside)}.")
        year = set_off_current_year(
            salary_paise=salary_paise, house_property_paise=req.house_property_income_paise, business_paise=business_paise - outside,
            other_sources_paise=req.other_income_paise, house_property_cap_paise=house_property_cap_paise,
            stcg_paise=stcg_paise, ltcg_paise=ltcg_paise, ltcg_other_paise=ltcg_other_paise,
            allowed_against_gains=req.losses_against_gains)
        result.current_year_set_off_paise = year.total_set_off_paise
        result.current_year_set_off = [
            {"head": HEAD_WORDS[ln.head], "section": ln.section, "loss_paise": ln.loss_paise, "left_paise": ln.left_paise,
             "against": [{"head": HEAD_WORDS[h], "amount_paise": n} for h, n in ln.against]}
            for ln in year.lines]
        result.warnings.extend(year.warnings)
        heads = year.heads
        if not req.brought_forward_losses:
            return {**heads, "business": heads["business"] + outside}
        so = apply_brought_forward_losses(
            losses=[l if isinstance(l, BroughtForwardLoss) else BroughtForwardLoss(**l) for l in req.brought_forward_losses],
            business_income_paise=heads["business"], house_property_income_paise=heads["house_property"],
            other_sources_income_paise=heads["other_sources"], stcg_paise=heads["stcg"], ltcg_paise=heads["ltcg"],
            ltcg_other_paise=heads["ltcg_other"], assessment_year=_assessment_year_for(req.fy),
            allowed_against_gains=year.gains_allowance, regime_section=regime_section,
            income_is_presumptive=req.presumptive_income_paise is not None)
        result.brought_forward_set_off_paise = so.total_set_off_paise
        result.brought_forward_set_off = [
            {
                "loss_type": ln.loss_type, "section": ln.section,
                "offered_paise": ln.offered_paise,
                "set_off_paise": ln.set_off_paise,
                "carried_forward_paise": ln.carried_forward_paise,
                "against": list(ln.against), "reasons": list(ln.reasons),
                "loss_id": ln.loss_id,
            }
            for ln in so.lines
        ]
        result.warnings.extend(so.warnings)
        return {**heads, "business": so.business_income_paise + outside, "house_property": so.house_property_income_paise,
                "other_sources": so.other_sources_income_paise, "stcg": so.stcg_paise, "ltcg": so.ltcg_paise,
                "ltcg_other": so.ltcg_other_paise}

    def _compute_entity(self, req: ITRComputeRequest) -> ITRComputeResult:
        """A firm, an LLP or a domestic company.

        WHAT IS DIFFERENT FROM THE SLAB PATH, and every one of these is a
        number rather than a nicety:

          * a FLAT rate from the first rupee — no slabs and no exemption limit
            (30% for a firm or LLP; 22%/25%/30%/15% for a company by regime and
            by the turnover of a year TWO BACK);
          * no §16(ia) standard deduction — there is no salary;
          * no §87A rebate — §87A reaches "an individual, being a resident";
          * no §80C/§80D/§80TTA/§10(13A), which are individual reliefs;
          * a §115JB or §115JC MINIMUM, and the credit the excess creates.

        WHAT IS THE SAME: §80G, which §80G(1) gives to "any assessee"; the
        §80G(4) ceiling of 10% of adjusted gross total income; and §71(3A)'s
        ₹2,00,000 cap on setting a house-property loss against other heads,
        which binds every assessee (the NEW-REGIME denial does not — §115BAC
        reaches only an individual or HUF).

        CAPITAL GAINS ARE CHARGED BESIDE THE ENTITY'S RATE (POST-A-962). §111A (20%),
        §112A (12.5% over ₹1,25,000) and §112 (12.5%) charge "an assessee", any
        assessee, and the entity's rate is on "the balance" of its income. They
        were refused here until 28-12-2026, because folding a company's 12.5%
        gain into its 25% or 30% would have over-taxed it by more than double.
        `entity_rates` holds the text and the surcharge. What an entity does NOT
        get is the unused exemption limit against a gain: the three provisos are
        "an individual or a Hindu undivided family, being a resident".
        """
        rates = rates_for(req.fy)
        result = ITRComputeResult()
        _stamp_rate_provenance(result, req.fy, rates)
        result.assessee_kind = req.assessee_kind
        # A COMPANY has a regime (§115BAA, §115BAB, or the normal rates). A
        # firm or LLP has none — there is one rate and no election — so this is
        # blank rather than "new" or "old", which are §115BAC's values and mean
        # nothing here.
        # A society on its ordinary rates has chosen nothing, as a firm has not.
        society_choice = "" if req.society_regime == "normal" else req.society_regime
        chosen = {"domestic_company": req.company_regime, "cooperative_society": society_choice}.get(req.assessee_kind, "")
        result.regime = chosen

        self._screen_entity(req, result)
        self._refuse_what_the_year_cannot_charge(req, rates, result)
        if result.validation_errors:
            return result

        # ── Gross total income. No salary, no standard deduction. ──────────
        heads, entered = self._entity_heads(req, result, chosen)
        kept = {key: heads[key] for key in entered}
        gains = sum(kept.values())
        self._say_what_became_of_a_capital_loss(req, result, bool(gains))
        # A company registered as a charity brings what its exemption leaves, and some of it is at 30% (POST-A-961).
        at_30 = self._state_trust_income(req, result)
        apart = gains + at_30
        # A deduction comes off the income without these gains: §§111A(2), 112(2) and 112A(5) (§§196(4), 197(5) and 198(6) of the 2025 Act).
        ordinary = heads["house_property"] + heads["business"] + heads["other_sources"] + result.trust_income_paise
        result.gross_total_income_paise = ordinary + apart

        # ── Deductions: §80G and whatever Chapter VI-A Part C the CA entered ──
        deductions = max(0, req.other_deductions_paise) + self._society_80p(req, result, max(0, ordinary - max(0, req.other_deductions_paise)))
        if req.donations_80g:
            adjusted_gti = max(0, ordinary - deductions)
            d80g, warnings_80g = compute_80g_deduction(req.donations_80g, adjusted_gti)
            result.deduction_80g_paise = d80g
            deductions += d80g
            result.warnings.extend(warnings_80g)
        _state_deductions(req, result, deductions)

        total_income = _state_total_income(result, max(0, ordinary - deductions) + apart)

        # ── The charge ─────────────────────────────────────────────────────
        result.capital_gains_tax_paise = sum(self._tax_the_gains(req, rates, result, max(0, total_income - apart), entered, kept))
        entity = compute_entity_tax(
            total_income_paise=total_income,
            entity=req.assessee_kind,          # type: ignore[arg-type]
            fy=rates.fy,
            company_regime=req.company_regime,  # type: ignore[arg-type]
            turnover_in_reference_year_paise=req.turnover_in_reference_year_paise,
            special_purpose_vehicle=req.special_purpose_vehicle,
            society_regime=req.society_regime,  # type: ignore[arg-type]
            society_other_income_paise=req.society_other_income_paise,
            company_other_income_paise=req.company_other_income_paise,
            apart=TaxedApart(income_paise=apart, tax_paise=result.capital_gains_tax_paise + result.tax_at_30_paise),
        )
        if entity.surcharge_may_be_less_by_paise:
            result.warnings.append(self._what_the_step_leaves_open(
                entity.surcharge_step_paise, "capital gains" if gains else "income taxed at 30%", entity.surcharge_may_be_less_by_paise))
        self._say_which_rates_a_charity_pays(req, result, entity.total_tax_paise)
        result.entity_rate_percent = entity.rate_percent
        result.turnover_reference_fy = entity.turnover_reference_fy
        result.entity_workings = list(entity.workings)
        result.tax_before_cess_paise = entity.tax_before_surcharge_paise
        result.surcharge_paise = entity.surcharge_paise
        result.cess_paise = entity.cess_paise
        result.total_tax_paise = entity.total_tax_paise

        # ── The minimum, and the credit it creates ─────────────────────────
        if req.assessee_kind == "domestic_company":
            if req.book_profit_paise is None:
                result.warnings.append(
                    "§115JB was not tested: book profit under Explanation 1 to "
                    "§115JB(2) has not been supplied. It is the profit in the "
                    "Companies Act accounts as adjusted, not taxable income, so "
                    "it cannot be derived from the figures above — and a company "
                    "with large book profits and small taxable income is exactly "
                    "what the section was written to catch.")
                minimum = None
            else:
                minimum = compute_mat(
                    book_profit_paise=req.book_profit_paise,
                    company_regime=req.company_regime,
                    fy=req.fy,  # the year ASKED, so an unheld one is named in the reasons (POST-A-732)
                )
        else:
            minimum = compute_amt(
                adjusted_total_income_paise=(
                    req.book_profit_paise
                    if req.book_profit_paise is not None else total_income),
                assessee=req.assessee_kind,
                claimed_specified_deduction=req.claimed_specified_deduction,
                fy=req.fy,  # the year ASKED, so an unheld one is named in the reasons (POST-A-732)
                # IT-21. §115JC(5) disapplies the minimum tax for the assessees it
                # reaches, and this request has always known which regime is in
                # force. A firm or LLP — the only assessee that reaches this
                # branch today — is outside §115BAC, so the value changes
                # nothing for them; it is passed so that the day an individual
                # or HUF does reach it, the answer is right rather than
                # silently charging a tax the section waives.
                regime="new" if req.use_new_regime else "old",
                society_regime=req.society_regime,
            )

        if minimum is not None:
            result.minimum_tax_section = minimum.section
            result.minimum_tax_applies = minimum.applies
            result.minimum_tax_paise = minimum.minimum_tax_paise
            outcome = apply_minimum_tax(
                regular_tax_paise=entity.total_tax_paise,
                minimum=minimum,
                assessment_year_end=req.assessment_year_end,
                fy=req.fy,  # the year ASKED, so an unheld one is named in the reasons (POST-A-732)
            )
            result.minimum_tax_applied = outcome.minimum_tax_applied
            result.minimum_tax_credit_paise = outcome.credit_generated_paise
            result.minimum_tax_credit_expires_after_ay = outcome.credit_expires_after_ay
            result.minimum_tax_reasons = list(outcome.reasons)
            result.total_tax_paise = outcome.tax_payable_paise
            if outcome.minimum_tax_applied:
                # The charge is the minimum, not the ordinary computation. The
                # component fields describe the MINIMUM so that the three add
                # up to the total the CA is asked to pay.
                result.tax_before_cess_paise = minimum.minimum_tax_before_surcharge_paise
                result.surcharge_paise = minimum.surcharge_paise
                result.cess_paise = minimum.cess_paise

        # ── Credit brought forward under §115JAA, set off by s. 206(3) (POST-A-637) ──
        # The tax on total income is this year's charge as computed above; the set-off reduces what is left to pay and
        # not the charge, so the components still add up to the total.
        _set_off_brought_forward_credit(req, result, rates.fy, entity.total_tax_paise)

        # ── Paid, and left to pay ──────────────────────────────────────────
        result.tds_and_advance_paise = req.tds_deducted_paise + req.advance_tax_paid_paise
        left = result.total_tax_paise - result.mat_credit_set_off_paise
        _state_net_payable(result, left - _state_foreign_tax_relief(req, result, left) - result.tds_and_advance_paise)
        return result

    def _entity_heads(self, req: ITRComputeRequest, result: ITRComputeResult, chosen: str) -> tuple[dict[str, int], dict[str, int]]:
        """(every head after its losses, each gain as entered), with the heads kept on the result as the return prints them."""
        if req.presumptive_income_paise is not None:
            business_income = max(0, req.presumptive_income_paise)
        else:
            business_income = req.business_income_paise + max(0, req.disallowances_paise)
        # §71(3A) caps the set-off of a house-property loss against other heads
        # at ₹2,00,000 for EVERY assessee. §115BAC's outright denial is an
        # individual/HUF rule and deliberately does not run here.
        #
        # A BROUGHT-FORWARD LOSS WAS DROPPED HERE WITHOUT A WORD until
        # 23-12-2026: the screen offered it, this branch never read it, and a
        # company's tax was computed as if it had none (found by POST-A-074).
        entered = {"stcg": max(0, req.capital_gains_stcg_paise), "ltcg": max(0, req.capital_gains_ltcg_paise),
                   "ltcg_other": max(0, req.capital_gains_ltcg_other_paise)}
        # The heads as ITR-5, ITR-6 and ITR-7 print them, before any loss, as the slab path keeps them (IT-17).
        result.income_heads_paise = {
            "house_property": max(0, req.house_property_income_paise), "business_income": max(0, business_income),
            "capital_gains_short_term": entered["stcg"], "capital_gains_long_term": entered["ltcg"] + entered["ltcg_other"],
            "capital_gains_total": sum(entered.values()), "other_sources": max(0, req.other_income_paise)}
        heads = self._set_off_losses(
            req, result, salary_paise=0, business_paise=business_income, house_property_cap_paise=LIMIT_SET_OFF_71_3A_PAISE,
            stcg_paise=entered["stcg"], ltcg_paise=entered["ltcg"], ltcg_other_paise=entered["ltcg_other"],
            regime_section=chosen or None)
        result.income_heads_paise.update(current_year_set_off=result.current_year_set_off_paise,
                                         brought_forward_set_off=result.brought_forward_set_off_paise)
        after_a_change = self._LOSS_AFTER_A_CHANGE.get(req.assessee_kind)
        if after_a_change and any(ln["set_off_paise"] and ln["loss_type"] != "unabsorbed_depreciation" for ln in result.brought_forward_set_off):
            result.warnings.append(after_a_change)
        return heads, entered

    def _screen_entity(self, req: ITRComputeRequest, result: ITRComputeResult) -> None:
        """What only an individual or a HUF has, refused in words into `validation_errors`."""
        word = self._entity_word(req.assessee_kind)
        for field_name, template in self._INDIVIDUAL_ONLY:
            if int(getattr(req, field_name, 0) or 0) != 0:
                result.validation_errors.append(
                    template.format(what=word)
                    + ". Remove it, or compute this client as an individual.")
        if req.s80c.total_paise() > 0:
            result.validation_errors.append(
                f"§80C is a deduction for an individual or HUF (§80C(1)) and is "
                f"not available to a {word}.")
        if req.s80d.self_family_premium_paise or req.s80d.parents_premium_paise:
            result.validation_errors.append(
                f"§80D is a deduction for an individual or HUF and is not "
                f"available to a {word}.")
        if req.hra.hra_received_paise or req.hra.rent_paid_paise:
            result.validation_errors.append(
                "§10(13A) house rent allowance is a salary exemption and does "
                "not arise here.")

    @staticmethod
    def _entity_word(kind: str) -> str:
        return {"firm": "partnership firm", "llp": "limited liability partnership",
                "domestic_company": "company", "cooperative_society": "co-operative society"}.get(kind, kind)

    def _say_which_rates_a_charity_pays(self, req: ITRComputeRequest, result: ITRComputeResult, tax_paise: int) -> None:
        """§334(1)(b) of the 2025 Act charges a registered organisation "at the rate applicable ... under other provisions of this Act", which for a company
        is a company's. The 1961 Act has no such words for one: §164(2) speaks of income "derived from property held under trust" and charges it as an
        association of persons', and a company holds its property itself. So the company's rate is used, and the other reading's figure is said."""
        if req.assessee_kind != "domestic_company" or not req.company_is_registered_charity or not result.trust_income_paise or under_section_58(req.fy):
            return
        other = self.compute(dataclasses.replace(
            req, assessee_kind="trust", trust_nature="charitable", company_is_registered_charity=False, use_new_regime=True, book_profit_paise=None,
            mat_credit_brought_forward=[]))
        if other.validation_errors or other.total_tax_paise == tax_paise:
            return
        result.warnings.append(
            "A company registered as a charity is charged here at a company's own rates on what the exemption leaves. Section 164(2) charges income \"derived "
            "from property held under trust\" as that of an association of persons, and does not say whether a company that holds its property itself is "
            f"within it. On that reading the tax for the year, in the new regime, would be {rupee_whole_text(other.total_tax_paise)} and not "
            f"{rupee_whole_text(tax_paise)}. Decide which one the return takes before filing.")

    @staticmethod
    def _society_80p(req: ITRComputeRequest, result: ITRComputeResult, room_paise: int) -> int:
        """The §80P deduction the society's worksheet worked out, never more than the income it comes off (§80A(2)). One that chose 22% or 15% gave it
        up, but for the dividend from another society that s.203(7) and s.204(5) of the 2025 Act let it keep from tax year 2026-27."""
        asked = max(0, req.deduction_80p_paise)
        if req.assessee_kind != "cooperative_society" or not asked:
            return 0
        if req.society_regime != "normal":
            if not under_section_58(req.fy):
                result.warnings.append(f"A society taxed under §{req.society_regime} gets no §80P deduction, so the {rupee_whole_text(asked)} entered was not taken off.")
                return 0
            result.warnings.append("A society taxed at 22% or 15% keeps only the dividend from another society that it passed on to its own members in time (s.203(7) and "
                                   "s.204(5) of the Income-tax Act 2025). The deduction entered is taken as that.")
        result.deduction_80p_paise = min(asked, room_paise)
        if result.deduction_80p_paise < asked:
            result.warnings.append(f"The §80P deduction entered ({rupee_whole_text(asked)}) is more than the income it comes off, so it stops at "
                                   f"{rupee_whole_text(result.deduction_80p_paise)}.")
        return result.deduction_80p_paise

    # ── Slab selection ────────────────────────────────────────────────────────

    @staticmethod
    def _basic_exemption_paise(slabs) -> int:
        """The "maximum amount which is not chargeable to income-tax".

        Read off the SLABS rather than stated as a constant, because that is
        what the phrase means and it is the only reading that stays right by
        itself: it moves with the regime (₹4,00,000 under §115BAC(1A) against
        ₹2,50,000 under the old one), with age under the old regime
        (₹3,00,000 at 60, ₹5,00,000 at 80), and with every Finance Act that
        widens the nil band. A constant here would be a second copy of a
        number statutory_rates.py already holds, and would go stale in April
        without anything failing.

        Walks the leading nil-rate brackets rather than taking the first,
        so a future table that splits the nil band in two is still read
        whole.
        """
        limit = 0
        for bracket in slabs:
            if bracket.rate_percent != 0:
                break
            if bracket.upto_paise is None:      # a wholly nil table
                return limit
            limit = bracket.upto_paise
        return limit

    @staticmethod
    def _refuse_gains_that_cannot_be_charged(req: ITRComputeRequest, rates: FYTaxRates, result: ITRComputeResult) -> None:
        """Adds to `validation_errors` why the gains cannot be charged as entered: a year with two capital-gains rates and a
        gain not split by the day of transfer, or a part said to be larger than its gain."""
        gross = {"stcg": max(0, req.capital_gains_stcg_paise), "ltcg": max(0, req.capital_gains_ltcg_paise),
                 "ltcg_other": max(0, req.capital_gains_ltcg_other_paise)}
        _, refusals, _ = gains_by_rate.rows_for(rates, gross=gross, net=gross, before_split=req.capital_gains_before_split)
        result.validation_errors.extend(refusals)

    def _tax_the_gains(self, req: ITRComputeRequest, rates: FYTaxRates, result: ITRComputeResult, ordinary_taxable: int,
                       gross_gains: dict[str, int], net: dict[str, int]) -> tuple[int, int, int]:
        """The tax on the s.111A, s.112A and s.112 gains, in that order, with the working kept on `capital_gains_lines`.

        `net` is each gain after the year's and earlier years' losses; `gross_gains` is each as entered."""
        gain_rows, _, gain_notes = gains_by_rate.rows_for(
            rates, gross=gross_gains, net=net, before_split=req.capital_gains_before_split)
        result.warnings.extend(gain_notes)

        # THE BASIC EXEMPTION THE SLAB INCOME DID NOT USE ABSORBS INTO THESE
        # GAINS. IT Act proviso to §111A(1), proviso to §112(1)(a)(ii) and
        # second proviso to §112A(2) — three provisos in identical words:
        # where "the total income as reduced by such capital gains is below
        # the maximum amount which is not chargeable to income-tax", the
        # gains "shall be reduced by the amount by which the total income as
        # so reduced falls short of" it, and the tax is computed on the
        # balance.
        #
        # Omitting this was not a rounding difference. ₹5,00,000 of §111A
        # STCG and no other income was charged ₹1,04,000 — 20% on the whole
        # gain plus cess — where the Act charges ₹20,800, because the first
        # ₹4,00,000 is the exemption nothing else had used. It reached a
        # screen when 714c1c84 wired capital gains into the client
        # computation tab.
        charged = self._absorb_basic_exemption(
            req, rates, ordinary_taxable, result,
            [(row.label, row.base_paise, row.rate_bps) for row in gain_rows],
        )
        row_tax = [charged[i] * row.rate_bps // 10000 for i, row in enumerate(gain_rows)]

        # THE WORKING, KEPT RATHER THAN DISCARDED. Every figure below already
        # existed as a local; nothing here recomputes anything, which is the
        # point — a second derivation for display is how the display and the
        # tax come to disagree. `gross - exempt - absorbed == charged` on every
        # row by construction, and a test asserts it.
        result.capital_gains_lines = [
            {"section": row.label,
             "gross_paise": row.gross_paise, "exempt_paise": row.exempt_paise,
             "absorbed_paise": row.base_paise - charged[i], "charged_paise": charged[i],
             "rate_percent": row.rate_bps / 100, "tax_paise": row_tax[i]}
            for i, row in enumerate(gain_rows)
        ]
        # IT Act Section 111A (STCG on equity), Section 112A (LTCG on equity) and Section 112 (LTCG on any other asset).
        by_key = {key: 0 for key in gains_by_rate.KEYS}
        for i, row in enumerate(gain_rows):
            by_key[row.key] += row_tax[i]
        return by_key["stcg"], by_key["ltcg"], by_key["ltcg_other"]

    @staticmethod
    def _note_the_other_readings_of_the_rebate(result: ITRComputeResult, rule, rebate: int, *, applies: bool, slab_tax: int,
                                               other_tax: int, total_income: int, special_rate_income: int) -> None:
        """FY 2023-24 and FY 2024-25, new regime, with gains (POST-A-721, POST-A-871). The rebate is limited to the tax at the slab
        rates, as the Department's ITR-2 workbooks of both years limit it, and the Rs 7 lakh is tested on total income, as the
        section words it. Each of the two other figures a CA can meet is said where it is a different one, never chosen: the section
        read without the limit, and the workbook's own, which tests the Rs 7 lakh on the income without the gains."""
        if not (applies and rule.slab_tax_cap_is_the_departments):
            return
        without_limit = rebate_87a_paise(total_income, slab_tax=slab_tax, other_tax=other_tax, rule=rule, cap_at_slab_tax=False)
        if without_limit > rebate:
            result.warnings.append(
                f"The section 87A rebate was limited to the tax at the slab rates ({rupee_whole_text(rebate)}), which is how the "
                "Income Tax Department's ITR-2 workbook for this year works it. The section's own words for this year set it against "
                f"the tax on section 111A and section 112 gains too, which would lower the tax by "
                f"{rupee_whole_text(without_limit - rebate)} before cess: the proviso that limits it applies only from assessment "
                "year 2026-27. The workbook lets a different rebate be typed where total income is Rs 17,50,000 or less.")
        workbooks = rebate_87a_paise(total_income - special_rate_income, slab_tax=slab_tax, other_tax=0, rule=rule, cap_at_slab_tax=True)
        if workbooks > rebate:
            result.warnings.append(
                f"The Income Tax Department's ITR-2 workbook for this year fills in a section 87A rebate of {rupee_whole_text(workbooks)} "
                f"here, and this figure uses {rupee_whole_text(rebate)}: the workbook compares the {rupee_whole_text(rule.threshold_paise)} "
                "limit with the income without the gains, and section 87A compares it with total income. Check which one the return "
                "is to claim before filing.")

    def _absorb_basic_exemption(self, req: ITRComputeRequest, rates: FYTaxRates,
                                ordinary_taxable: int, result: ITRComputeResult,
                                buckets: list) -> list[int]:
        """Set the unused basic exemption against the special-rate gains.

        `buckets` is [(label, base_paise, rate_bps), ...]; returns the charged
        base for each, in the SAME order, so the caller keeps its own names for
        them.

        APPLIED ONCE, NOT THREE TIMES. Each of the three provisos reads "the
        total income as reduced by SUCH capital gains", so taking all three at
        face value in isolation would set the same exemption against each
        bucket and relieve up to three times what the Act gives. The exemption
        is one amount; ordinary income has first call on it (it is the income
        the slabs are charged on) and what survives is what the gains may
        absorb. That is also how the department's own utility computes it.

        WHO IT REACHES. All three provisos say "in the case of an individual
        or a Hindu undivided family, being a RESIDENT". A firm, an LLP and a
        company never arrive here — they take the entity-rate path long before
        this — so the test that remains is `relief_reach`'s row for it (an
        individual or a HUF) and `is_resident`. An AOP or a BOI is neither and
        gets no absorption, which is what the provisos' own words do. A
        non-resident individual with Indian capital gains is charged on the
        whole gain, for the same reason.

        ALLOCATED HIGHEST RATE FIRST. The statute fixes no order between the
        three, so the allocation is the assessee's to choose and the engine
        takes the one most beneficial to them. Ordered by the RESOLVED rate
        rather than by section number: §111A is 20% and §112/§112A are 12.5%
        today, but that is a Finance Act's arrangement and not a fact about
        the sections — reading the rate keeps this right if a later Act
        reverses them. Ties keep the caller's order, which is stable.
        """
        charged = [max(0, int(base)) for _, base, _ in buckets]
        if not any(charged):
            return charged
        # The three provisos reach "an individual or a Hindu undivided family,
        # being a resident" — the HUF is theirs too, and an AOP or a BOI is not.
        if not reaches("basic_exemption_absorption", req.assessee_kind) or not req.is_resident:
            return charged

        slabs = self._slabs_for(rates, req.use_new_regime,
                                req.is_senior_citizen, req.is_very_senior_citizen)
        # "the total income as reduced by such capital gains" — the slab
        # income, which is total income less every special-rate bucket.
        unused = self._basic_exemption_paise(slabs) - max(0, ordinary_taxable)
        if unused <= 0:
            return charged

        order = sorted(range(len(buckets)), key=lambda i: (-buckets[i][2], i))
        for i in order:
            if unused <= 0:
                break
            take = min(unused, charged[i])
            if take <= 0:
                continue
            charged[i] -= take
            unused -= take
            result.basic_exemption_absorbed_paise += take
            result.basic_exemption_absorption.append(
                f"{buckets[i][0]}: {rupee_whole_text(take)} of the unused basic exemption "
                f"set against this gain, and tax charged on the balance.")
        return charged

    @staticmethod
    def _slabs_for(rates: FYTaxRates, use_new_regime: bool, senior: bool, very_senior: bool):
        """Which of the FY's slab tables applies. Old regime distinguishes
        senior (60-79, wider nil band) and very-senior (80+, wider still)
        citizens; the new regime does not (Finance Act 2023 onwards)."""
        if use_new_regime:
            return rates.new_regime_slabs
        if very_senior:
            return rates.old_regime_slabs_very_senior
        if senior:
            return rates.old_regime_slabs_senior
        return rates.old_regime_slabs_general


itr_engine = ITREngine()
