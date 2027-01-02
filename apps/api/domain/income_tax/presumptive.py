"""
Presumptive taxation — IT Act 1961, sections 44AD, 44ADA and 44AE.

These schemes let a small business, a professional or a transporter declare a
statutory PERCENTAGE of turnover as income instead of computing profit from
books. They are not a rounding convenience: a taxpayer who opts in is relieved
of maintaining books under §44AA and of audit under §44AB, and the declared
figure IS the business income.

They matter more than their share of the statute suggests. A large part of an
Indian practice's client base — small traders, doctors, architects, lawyers,
lorry owners — files this way, so a product that cannot compute a presumptive
return cannot file for them at all.

All monetary values are integer paise. Never float. Percentages are applied as
integer arithmetic (paise * rate // 100), so a turnover ending in an odd paise
cannot introduce a fraction.

VERIFICATION STATUS
    Same contract as domain/income_tax/statutory_rates: `verified` is False for
    any FY whose figures could not be confirmed against primary legislation.
    An unverified year CARRIES FORWARD the last verified year's figures — the
    standard "no change announced" assumption — rather than guessing. A firm
    filing on an unverified year must confirm against that year's Finance Act
    first; that is a data change here, not a code change.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from domain.income_tax import partner_payments
from domain.income_tax.partner_payments import PartnerPayment
from domain.money_sentence import rupee_text

CRORE_PAISE = 1_00_00_000_00
LAKH_PAISE = 1_00_000_00


@dataclass(frozen=True)
class PresumptiveLimits:
    """The figures for one financial year."""
    fy: str
    verified: bool

    # ── §44AD — eligible business ────────────────────────────────────────────
    # 8% of turnover, or 6% of the part received through an account payee
    # cheque/draft/ECS/prescribed electronic mode by the §139(1) due date.
    s44ad_rate_percent: int
    s44ad_digital_rate_percent: int
    # The turnover ceiling, and the higher one available under the proviso to
    # §44AD(1) when cash receipts are within a small fraction of turnover.
    s44ad_turnover_limit_paise: int
    s44ad_enhanced_turnover_limit_paise: Optional[int]   # None before FY 2023-24, when the proviso began

    # ── §44ADA — specified profession under §44AA(1) ─────────────────────────
    s44ada_rate_percent: int
    s44ada_receipts_limit_paise: int
    s44ada_enhanced_receipts_limit_paise: Optional[int]

    # ── The cash test that unlocks both enhanced limits ─────────────────────
    # Expressed as a percentage of turnover / gross receipts.
    enhanced_limit_cash_receipts_percent: int

    # ── §44AE — goods carriages ─────────────────────────────────────────────
    # A heavy goods vehicle earns per TON of gross vehicle weight per month;
    # any other goods carriage earns a flat monthly amount. Either way a PART
    # of a month counts as a whole one.
    s44ae_heavy_per_ton_per_month_paise: int
    s44ae_other_per_month_paise: int
    s44ae_heavy_gvw_kg: int
    s44ae_max_goods_carriages: int


_FY_2025_26 = PresumptiveLimits(
    fy="2025-26",
    verified=True,
    s44ad_rate_percent=8,
    s44ad_digital_rate_percent=6,
    s44ad_turnover_limit_paise=2 * CRORE_PAISE,
    s44ad_enhanced_turnover_limit_paise=3 * CRORE_PAISE,
    s44ada_rate_percent=50,
    s44ada_receipts_limit_paise=50 * LAKH_PAISE,
    s44ada_enhanced_receipts_limit_paise=75 * LAKH_PAISE,
    enhanced_limit_cash_receipts_percent=5,
    # 1,000 rupees per ton per month; 7,500 rupees per month.
    s44ae_heavy_per_ton_per_month_paise=1_000_00,
    s44ae_other_per_month_paise=7_500_00,
    s44ae_heavy_gvw_kg=12_000,
    s44ae_max_goods_carriages=10,
)

# Read on 05-12-2026 against the Income-tax Act 2025, s. 58(2) Table and
# s. 58(11) (docs/compliance/sources/income-tax/income-tax-act-2025.txt): Sl. No. 1, any business, Rs 2 crore
# or Rs 3 crore where cash receipts do not exceed 5%, at 6% of receipts by
# banking or online mode and 8% of the rest; Sl. No. 2, goods carriages, Rs
# 1,000 a ton a month for a heavy goods vehicle and Rs 7,500 a month for any
# other, at most ten carriages; Sl. No. 3, a specified profession, Rs 50 lakh
# or Rs 75 lakh, 50%; s. 58(11)(e), a heavy goods vehicle exceeds 12,000 kg.
# The Finance Act 2026's s. 40 omits only s. 58(11)(a)(i), a condition of who
# is an eligible assessee, not a figure. Nothing changed from FY 2025-26.
_FY_2026_27 = PresumptiveLimits(**{**_FY_2025_26.__dict__, "fy": "2026-27",
                                   "verified": True})

# FY 2023-24 AND FY 2024-25 (read 25-12-2026, POST-A-721). The Rs 3 crore and Rs 75 lakh limits for a person whose cash receipts
# "does not exceed five per cent." are the provisos the Finance Act 2023 (ss.16 and 17) inserted in ss.44AD and 44ADA "with
# effect from the 1st day of April, 2024", so from AY 2024-25, which is FY 2023-24
# (docs/compliance/sources/income-tax/finance-act-2023.txt). Nothing else in ss.44AD, 44ADA or 44AE moved between that year and
# FY 2025-26: neither the Finance (No. 2) Act 2024 nor the Finance Act 2025, both stored whole, amends any of the three (their
# amendments nearest are ss.44B and 44BBB, and s.44BBC), so the figures are FY 2025-26's.
_FY_2023_24 = PresumptiveLimits(**{**_FY_2025_26.__dict__, "fy": "2023-24", "verified": True})
_FY_2024_25 = PresumptiveLimits(**{**_FY_2025_26.__dict__, "fy": "2024-25", "verified": True})

# FY 2021-22 AND FY 2022-23 (read 31-12-2026, POST-A-959): the same three sections before the Finance Act 2023's two provisos, so one limit each, Rs 2 crore
# and Rs 50 lakh, whatever was received in cash. The Finance Act 2022, stored whole, amends none of the three, and the Department's rules for the ITR-4 of
# both years hold to them ("receipt/income U/S 44AD is more than Rs. 2 crores"; itr-utilities-ay-2022-23-and-2023-24.txt).
_FY_2022_23 = PresumptiveLimits(**{**_FY_2023_24.__dict__, "fy": "2022-23", "s44ad_enhanced_turnover_limit_paise": None,
                                   "s44ada_enhanced_receipts_limit_paise": None})
_FY_2021_22 = PresumptiveLimits(**{**_FY_2022_23.__dict__, "fy": "2021-22"})

LIMITS_BY_FY: dict[str, PresumptiveLimits] = {
    "2021-22": _FY_2021_22,
    "2022-23": _FY_2022_23,
    "2023-24": _FY_2023_24,
    "2024-25": _FY_2024_25,
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

LATEST_VERIFIED_FY = "2026-27"


def limits_for(fy: Optional[str] = None) -> PresumptiveLimits:
    """Limits for the given FY, or the latest year's for the year that awaits its Finance Act; any other year is refused (`year_to_work_at`)."""
    from domain.income_tax.statutory_rates import year_to_work_at
    return LIMITS_BY_FY[year_to_work_at(fy, LIMITS_BY_FY, "presumptive limits")]


#: The first year section 58 of the Income-tax Act 2025 governs instead of sections 44AD, 44ADA and 44AE.
SECTION_58_FROM_FY = "2026-27"


def under_section_58(fy: Optional[str]) -> bool:
    from domain.income_tax.statutory_rates import current_fy
    return (fy or current_fy()) >= SECTION_58_FROM_FY


def _lower_declared(section: str, declared: int, presumptive: int, fy: Optional[str]) -> str:
    """Why an income below the scheme's figure is not taken here, and when it needs books and an audit: each section's own test."""
    said = (f"Income declared ({rupee_text(declared)}) is below the presumptive figure ({rupee_text(presumptive)}), so it is not "
            f"taken under this scheme. ")
    if under_section_58(fy):
        if section == "44AE":
            return said + ("Section 58(3) of the Income-tax Act 2025 asks for books and an audit where total income exceeds the exemption "
                           "limit, and section 58(10) keeps this business out of the audit section: a CA's reading is needed.")
        more = (" or where the scheme was used in one of the five years before (section 58(7) and (8))" if section == "44AD" else "")
        return said + (f"Section 58(3) of the Income-tax Act 2025 asks for books and an audit where total income exceeds the exemption "
                       f"limit{more}.")
    if section == "44AD":
        return said + ("§44AD(5) asks for books and an audit where the scheme was used in one of the five years before (§44AD(4)) and "
                       "total income exceeds the exemption limit; §44AB's own turnover limits apply as well.")
    if section == "44ADA":
        return said + "§44ADA(4) asks for books and an audit where total income exceeds the exemption limit."
    return said + "§44AE(7) allows a lower income to be claimed only with books of account and an audit."


def limits_gap(fy: Optional[str] = None) -> Optional[str]:
    """The sentence saying this year's figures are not held, or None.

    `limits_for` answers the year that awaits its Finance Act with the latest
    verified year's limits and rates and refuses any other year it lacks. An
    answer built on the first must say so (POST-A-732); it is asked of the year
    REQUESTED, never of the table used.
    """
    from domain.income_tax.statutory_rates import current_fy
    key = fy or current_fy()
    entry = LIMITS_BY_FY.get(key)
    if entry is None:
        return (f"No section 44AD, 44ADA or 44AE figures are held for FY {key}. "
                f"FY {LATEST_VERIFIED_FY}'s turnover limits and rates were used. "
                f"That year's Finance Act may have changed them and is not held "
                f"here. Check them against it before relying on this answer.")
    if not entry.verified:
        return (f"The section 44AD, 44ADA and 44AE figures for FY {key} were "
                f"carried forward and have not been read against that year's "
                f"Finance Act. Check them before relying on this answer.")
    return None


@dataclass(frozen=True)
class PresumptiveResult:
    """What a scheme produces, and why."""
    section: str
    eligible: bool
    presumptive_income_paise: int
    declared_income_paise: int
    turnover_limit_paise: int
    enhanced_limit_applied: bool
    # Why the scheme is unavailable, or what the CA still has to confirm.
    reasons: tuple[str, ...]
    workings: tuple[str, ...]
    #: §44AE and a firm only: what comes off for its partners' salary and interest.
    partners_deduction_paise: int = 0

    @property
    def business_income_paise(self) -> int:
        """What goes into the return as the business income: the declared figure less the partners' deduction."""
        return max(0, self.declared_income_paise - self.partners_deduction_paise)


#: Who §44AD and §44ADA reach, in this codebase's assessee vocabulary
#: (`domain/income_tax/assessee.AssesseeKind`).
#:
#: §44AD, Explanation (a): an "eligible assessee" is an individual, a Hindu
#: undivided family or a partnership firm who is a RESIDENT, but NOT a limited
#: liability partnership as defined in §2(1)(n) of the LLP Act 2008.
#: §44ADA(1): "an assessee, being an individual or a partnership firm other
#: than a limited liability partnership ... who is a resident in India".
#: They DIFFER by one assessee, and a company is outside both: §44AD names a
#: Hindu undivided family and §44ADA(1) does not, because a family does not
#: practise a profession.
#:
#: THE TWO USED TO SHARE ONE SET, and it did not matter while `clients.
#: entity_type` had no value for a HUF — "a HUF is eligible in law and is absent
#: here". Migration 453 added one (TDS-INCOME-TAX-16), so the split is a fact the
#: engine has to hold: completing the shared set from §44AD alone would have
#: offered §44ADA to a family. An AOP and a BOI are in neither.
#:
#: Each set is still the intersection of the section and the kinds this
#: product can hold, not a reading of the section alone.
#:
#: §44AE IS DELIBERATELY NOT GATED. It reaches "an assessee who owns not more
#: than ten goods carriages" — any person, a company included — so testing the
#: kind there would refuse a transporter the section charges.
ELIGIBLE_PRESUMPTIVE_ASSESSEES = frozenset({"individual", "huf", "firm"})   # §44AD
ELIGIBLE_44ADA_ASSESSEES = frozenset({"individual", "firm"})                # §44ADA(1)


def _assessee_bars(section: str, assessee_kind: Optional[str],
                   is_resident: bool) -> Optional[str]:
    """Why this assessee cannot use §44AD/§44ADA, or None.

    Answered rather than left as a caveat wherever the caller states the facts.
    The engine used to append "available only to a resident individual, HUF or
    partnership firm (not an LLP) — confirm before opting in" to every result
    and decide nothing, which asks a CA to re-check something the client master
    already records. What stays a caveat is what no record holds: whether the
    business is a profession under §44AA(1), a commission or brokerage, or an
    agency.
    """
    kind = (assessee_kind or "").strip().lower()
    is_44ada = section == "§44ADA"
    eligible = ELIGIBLE_44ADA_ASSESSEES if is_44ada else ELIGIBLE_PRESUMPTIVE_ASSESSEES
    if kind and kind not in eligible:
        who = ("a resident individual or partnership firm" if is_44ada else
               "a resident individual, Hindu undivided family or partnership firm")
        return (
            f"{section} reaches {who}. This client is recorded as {kind!r}, which "
            f"the section excludes — an LLP by name (§2(1)(n) of the LLP Act 2008 "
            f"in §44AD's Explanation (a) and in §44ADA(1)), a company or an "
            f"association because it is not among the persons "
            + ("either section names"
               if not is_44ada else
               "the section names, and a Hindu undivided family because §44ADA(1) "
               "names an individual or a partnership firm and not a family")
            + "."
        )
    if not is_resident:
        return (f"{section} reaches a RESIDENT assessee only, and this one is "
                f"recorded as non-resident.")
    return None


def _cash_within_threshold(cash_receipts_paise: int, total_paise: int,
                           percent: int) -> bool:
    """Whether cash receipts are within `percent` of total receipts.

    Compared by CROSS-MULTIPLICATION rather than by computing a percentage,
    so no division rounds a taxpayer across the boundary: a turnover of
    3,00,00,000 with cash of exactly 15,00,000 is 5.000%, and must qualify.
    """
    if total_paise <= 0:
        return True
    return cash_receipts_paise * 100 <= total_paise * percent


def compute_44ad(
    *,
    turnover_paise: int,
    digital_turnover_paise: int = 0,
    cash_receipts_paise: int = 0,
    declared_income_paise: Optional[int] = None,
    fy: Optional[str] = None,
    assessee_kind: Optional[str] = None,
    is_resident: bool = True,
) -> PresumptiveResult:
    """§44AD — presumptive income of an eligible business.

    Income is 8% of turnover, except the part received by account payee
    cheque, draft, ECS or a prescribed electronic mode by the §139(1) due date,
    which is 6%. Both are computed and added, because a business is usually
    part digital and part cash and the section applies each rate to its own
    slice rather than picking one.

    The ceiling is 2 crore, raised to 3 crore where cash receipts do not exceed
    5% of turnover (the first proviso to clause (b)(ii) of the section's own
    Explanation; the proviso to sub-section (1) is the 6% rate).

    §44AD(1) permits declaring MORE than the presumptive figure ("or a sum
    higher than the aforesaid sum claimed to have been earned"), so
    declared_income_paise above the computed figure is honoured. Below it is
    NOT an income under the scheme, so it is refused here rather than quietly
    reduced, and `_lower_declared` says when it needs books and an audit.
    """
    lim = limits_for(fy)
    reasons: list[str] = []
    workings: list[str] = []

    digital = max(0, min(digital_turnover_paise, turnover_paise))
    other = turnover_paise - digital

    higher = lim.s44ad_enhanced_turnover_limit_paise
    enhanced = higher is not None and _cash_within_threshold(
        cash_receipts_paise, turnover_paise, lim.enhanced_limit_cash_receipts_percent)
    ceiling = higher if higher is not None and enhanced else lim.s44ad_turnover_limit_paise
    if enhanced:
        workings.append(
            f"Cash receipts are within {lim.enhanced_limit_cash_receipts_percent}% "
            f"of turnover, so the ceiling is {rupee_text(ceiling)}."
        )

    eligible = turnover_paise <= ceiling
    if not eligible:
        reasons.append(
            f"Turnover of {rupee_text(turnover_paise)} exceeds the §44AD ceiling of "
            f"{rupee_text(ceiling)}, so the scheme is not available."
        )

    presumptive = (digital * lim.s44ad_digital_rate_percent // 100
                   + other * lim.s44ad_rate_percent // 100)
    if digital:
        workings.append(
            f"{rupee_text(digital)} received through prescribed banking modes at "
            f"{lim.s44ad_digital_rate_percent}%."
        )
    if other:
        workings.append(
            f"{rupee_text(other)} of remaining turnover at {lim.s44ad_rate_percent}%."
        )

    declared = presumptive
    if declared_income_paise is not None:
        if declared_income_paise < presumptive:
            eligible = False
            reasons.append(
                _lower_declared("44AD", declared_income_paise, presumptive, fy))
        else:
            declared = declared_income_paise
            if declared > presumptive:
                workings.append(
                    f"A higher income of {rupee_text(declared)} is declared, which "
                    f"§44AD(1) permits."
                )

    # Who the assessee is, where the caller said. Decided rather than left to
    # the CA to re-confirm: the client master records the entity type.
    bar = _assessee_bars("§44AD", assessee_kind, is_resident)
    if bar:
        eligible = False
        reasons.append(bar)

    # What no record holds, and so stays a caveat.
    reasons.append(
        "§44AD does not reach a profession under §44AA(1), a commission or "
        "brokerage earner, or an agency business, nor anyone who claims a deduction under "
        + ("Chapter VIII-C of the Income-tax Act 2025" if under_section_58(fy) else "§10AA or Part C of Chapter VI-A for the year")
        + " — confirm before opting in."
        + ("" if assessee_kind else
           " It is also available only to a resident individual, HUF or "
           "partnership firm (not an LLP), which was not stated here.")
    )
    return PresumptiveResult(
        section="44AD",
        eligible=eligible,
        presumptive_income_paise=presumptive,
        declared_income_paise=declared if eligible else 0,
        turnover_limit_paise=ceiling,
        enhanced_limit_applied=enhanced,
        reasons=tuple(reasons),
        workings=tuple(workings),
    )


def compute_44ada(
    *,
    gross_receipts_paise: int,
    cash_receipts_paise: int = 0,
    declared_income_paise: Optional[int] = None,
    fy: Optional[str] = None,
    assessee_kind: Optional[str] = None,
    is_resident: bool = True,
) -> PresumptiveResult:
    """§44ADA — presumptive income of a specified profession.

    50% of gross receipts, for a profession referred to in §44AA(1): legal,
    medical, engineering, architectural, accountancy, technical consultancy,
    interior decoration, and the professions notified under that sub-section.

    The ceiling is 50 lakh, raised to 75 lakh where cash receipts do not exceed
    5% of gross receipts.

    As with §44AD, declaring MORE is permitted and declaring LESS is not: under
    §44ADA(4) a professional declaring below the presumptive figure, whose
    income exceeds the maximum amount not chargeable to tax, must keep books
    and be audited.
    """
    lim = limits_for(fy)
    reasons: list[str] = []
    workings: list[str] = []

    higher = lim.s44ada_enhanced_receipts_limit_paise
    enhanced = higher is not None and _cash_within_threshold(
        cash_receipts_paise, gross_receipts_paise,
        lim.enhanced_limit_cash_receipts_percent)
    ceiling = higher if higher is not None and enhanced else lim.s44ada_receipts_limit_paise
    if enhanced:
        workings.append(
            f"Cash receipts are within {lim.enhanced_limit_cash_receipts_percent}% "
            f"of gross receipts, so the ceiling is {rupee_text(ceiling)}."
        )

    eligible = gross_receipts_paise <= ceiling
    if not eligible:
        reasons.append(
            f"Gross receipts of {rupee_text(gross_receipts_paise)} exceed the §44ADA "
            f"ceiling of {rupee_text(ceiling)}, so the scheme is not available."
        )

    presumptive = gross_receipts_paise * lim.s44ada_rate_percent // 100
    workings.append(
        f"{rupee_text(gross_receipts_paise)} of gross receipts at "
        f"{lim.s44ada_rate_percent}%."
    )

    declared = presumptive
    if declared_income_paise is not None:
        if declared_income_paise < presumptive:
            eligible = False
            reasons.append(
                _lower_declared("44ADA", declared_income_paise, presumptive, fy))
        else:
            declared = declared_income_paise

    bar = _assessee_bars("§44ADA", assessee_kind, is_resident)
    if bar:
        eligible = False
        reasons.append(bar)

    reasons.append(
        "§44ADA applies only to a profession referred to in §44AA(1) — confirm "
        "the client's profession qualifies before opting in."
        + ("" if assessee_kind else
           " It also reaches only a resident individual or partnership firm "
           "(not an LLP), which was not stated here.")
    )
    return PresumptiveResult(
        section="44ADA",
        eligible=eligible,
        presumptive_income_paise=presumptive,
        declared_income_paise=declared if eligible else 0,
        turnover_limit_paise=ceiling,
        enhanced_limit_applied=enhanced,
        reasons=tuple(reasons),
        workings=tuple(workings),
    )


@dataclass(frozen=True)
class GoodsCarriage:
    """One vehicle, for §44AE.

    months_owned counts every month or PART of a month the carriage was owned,
    which is what the section charges on — a vehicle bought on 28 March is
    owned for a part of March and that month is charged in full.
    """
    gross_vehicle_weight_kg: int
    months_owned: int


def compute_44ae(
    *,
    vehicles: list[GoodsCarriage],
    declared_income_paise: Optional[int] = None,
    fy: Optional[str] = None,
    most_owned_at_once: Optional[int] = None,
    partners: Sequence[PartnerPayment] = (),
    book_profit_paise: Optional[int] = None,
) -> PresumptiveResult:
    """§44AE — presumptive income from plying, hiring or leasing goods carriages.

    A HEAVY goods vehicle — gross vehicle weight over 12,000 kg — earns 1,000
    rupees per ton of that weight for every month or part of a month it is
    owned. Any other goods carriage earns 7,500 rupees a month on the same
    part-month basis.

    Note that 1,000 rupees per TON is exactly 1 rupee per kilogram, so a
    16,500 kg vehicle earns 16,500 rupees a month. The arithmetic is done in
    kilograms for that reason: converting to tons first would either truncate
    the half-ton or need a float.

    The scheme is unavailable to anyone owning more than 10 goods carriages at
    any time during the year — a ceiling on VEHICLES, not on turnover, which is
    what makes §44AE shaped differently from the other two. The test is what was
    owned AT ANY ONE TIME, so a transporter who replaced a vehicle may list
    eleven and still be inside it: `most_owned_at_once` is that fact, and where
    more than ten are listed without it the answer asks (POST-A-732).

    A FIRM'S PARTNERS. The proviso to §44AE(3) (section 58(5) of the 2025 Act) takes the salary and interest paid to its partners off
    this income, within §40(b)'s conditions and limits (section 35(e)). `partners` is that; an empty list takes nothing off and says so.
    §44AD and §44ADA have no such proviso.
    """
    from domain.income_tax.statutory_rates import current_fy
    lim = limits_for(fy)
    reasons: list[str] = []
    workings: list[str] = []

    owned = most_owned_at_once if most_owned_at_once is not None else len(vehicles)
    eligible = owned <= lim.s44ae_max_goods_carriages
    if not eligible and most_owned_at_once is None:
        reasons.append(
            f"{len(vehicles)} goods carriages are listed, and §44AE is only for someone who owned no more than "
            f"{lim.s44ae_max_goods_carriages} at any one time in the year. If some were replaced during the year, say the most "
            f"that were owned at one time.")
    elif not eligible:
        reasons.append(
            f"{owned} goods carriages at one time is more than the {lim.s44ae_max_goods_carriages} §44AE allows at any time in the year.")
    if not partners:
        reasons.append(
            "Where the client is a firm, the salary and interest paid to its partners come off this income within the limits of "
            + ("section 35(e) of the Income-tax Act 2025 (section 58(5))" if under_section_58(fy) else "§40(b) (the proviso to §44AE(3))")
            + ". None was entered, so nothing is taken off.")

    presumptive = 0
    for i, v in enumerate(vehicles, start=1):
        months = max(0, v.months_owned)
        if v.gross_vehicle_weight_kg > lim.s44ae_heavy_gvw_kg:
            # 1,000 rupees per ton == 1 rupee per kg, so per-month income in
            # paise is the weight in kg times one rupee in paise, per ton.
            per_month = (v.gross_vehicle_weight_kg
                         * lim.s44ae_heavy_per_ton_per_month_paise // 1000)
            workings.append(
                f"Vehicle {i}: heavy goods vehicle, "
                f"{v.gross_vehicle_weight_kg} kg, {months} month(s) at "
                f"{rupee_text(per_month)}."
            )
        else:
            per_month = lim.s44ae_other_per_month_paise
            workings.append(
                f"Vehicle {i}: goods carriage, {months} month(s) at "
                f"{rupee_text(per_month)}."
            )
        presumptive += per_month * months

    declared = presumptive
    if declared_income_paise is not None:
        if declared_income_paise < presumptive:
            eligible = False
            reasons.append(
                _lower_declared("44AE", declared_income_paise, presumptive, fy))
        else:
            declared = declared_income_paise

    off = 0
    if partners and eligible:
        deduction = partner_payments.deductible(partners, book_profit_paise=book_profit_paise, fy=fy or current_fy())
        off = deduction.total_paise
        workings.extend(deduction.workings)
        reasons.extend(deduction.notes)
        if off > declared:
            reasons.append(f"The partners' salary and interest ({rupee_text(off)}) come to more than the income itself "
                           f"({rupee_text(declared)}). It is shown as nil: whether the rest is a loss is a CA's reading.")

    return PresumptiveResult(
        section="44AE",
        eligible=eligible,
        presumptive_income_paise=presumptive,
        declared_income_paise=declared if eligible else 0,
        turnover_limit_paise=0,     # §44AE caps vehicles, not turnover
        enhanced_limit_applied=False,
        reasons=tuple(reasons),
        workings=tuple(workings),
        partners_deduction_paise=off,
    )
