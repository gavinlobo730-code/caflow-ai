"""
A RETURN OF INCOME HAS THREE KINDS, and until now this product held one.

IT Act 1961 §139(1) is the ORIGINAL return, §139(5) the REVISED return, and
§139(8A) the UPDATED return (ITR-U). `itr_filings` had no column saying which,
and migration 319's `UNIQUE (firm_id, client_id, financial_year, itr_form)`
could not hold a second return beside the original anyway — so a practice that
revises a return, which is an ordinary week's work, had nowhere to record it
and no way to keep the original's acknowledgement beside the new one. That is
IT-23's fourth limb; migration 381 carries the columns and this module the
rules over them.

WHAT IS CERTAIN AND WHAT IS NOT, stated once here rather than trusted anywhere
downstream. The three KINDS and what each requires of the document are settled
law and are enforced. The REVISED return's window from AY 2026-27 was read on
05-12-2026 from the Finance Act 2026 (`[P]`, its text is in
`docs/compliance/sources/income-tax/`). §140B's additional-tax bands and
§140B(3A) were read against the stored Act on 15-12-2026 (POST-A-719). The
rule before 1-3-2026 is read in the stored Act's footnote 55 to s.139(5), which
quotes the sub-section as it stood (Act 13 of 2021, w.e.f. 1-4-2021), and the
UPDATED return's 48 months in its footnote 56 (Act 7 of 2025, w.e.f. 1-4-2025;
read 18-12-2026, POST-A-732); the one open point (whether the
48-month window reaches AY 2022-23) was settled on 17-12-2026 by the e-filing
portal's own utilities (POST-A-726 (14)): it does. Every answer carries the caveat, and
where the reading changes the answer BOTH readings are given rather than one
picked silently — the shape `domain/gst/late_filing.interest_on_rule_37_reversal`
already uses for its two Rule 37 clocks.

THE ONE THING THIS MODULE WILL NOT DO IS GUESS A YEAR IT DOES NOT HOLD.
`rates_for()` in the sibling registries falls back to `LATEST_VERIFIED_FY`, so
a missing year is a confidently wrong number rather than an error (CLAUDE.md,
"the trap that makes this list necessary"). §140B is additional tax a client
PAYS OVER, so `additional_tax` REFUSES an assessment year the band table does
not hold and names it, exactly as `late_filing` refuses when
`SECTION_50_3_NOTIFIED_RATE_BPS` is withdrawn rather than falling back on the Act's ceiling.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the Income Tax Portal
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from core.ist_clock import ist_today, normalise_fy_label
from domain.day_text import day_text

# ── The three kinds ──────────────────────────────────────────────────────────

#: The stored vocabulary. `original` is the default on the column, so every row
#: that existed before migration 381 reads as what it is.
RETURN_TYPES: tuple[str, ...] = ("original", "revised", "updated")

#: Which section each kind is furnished under. Used in the answers a screen
#: renders, so the CA sees the section rather than an internal word.
SECTION_FOR_TYPE: dict[str, str] = {
    "original": "s. 139(1)",
    "revised": "s. 139(5)",
    "updated": "s. 139(8A)",
}

#: A revised or an updated return RE-DECLARES a year already declared, and the
#: form carries the earlier return's receipt number and date — §139(5) says
#: "if any person, having furnished a return", and the ITR utility will not
#: accept one without them. So both are required on those two kinds and
#: meaningless on an original.
NEEDS_THE_EARLIER_RECEIPT: frozenset[str] = frozenset({"revised", "updated"})


def validated_return_type(value: Optional[str]) -> str:
    """The kind as the product spells it, or a refusal naming the three.

    Tolerant on the way in and CANONICAL on the way out, for the reason
    `itr_workflow.validated_form` is: the value is stored and then filtered on,
    so two spellings of one kind read as two kinds once the table holds both.
    An empty value is an ORIGINAL — that is the column's default and what every
    row written before migration 381 is.
    """
    # `.strip()` FIRST: a whitespace-only value is a caller saying nothing,
    # which is an original, and `value or "original"` alone would not see it.
    canonical = (value or "").strip().lower() or "original"
    if canonical not in RETURN_TYPES:
        raise ValueError(
            f"{value!r} is not a kind of return. Choose one of: "
            f"{', '.join(RETURN_TYPES)} — s. 139(1), s. 139(5) and s. 139(8A).")
    return canonical


# ── The windows ──────────────────────────────────────────────────────────────
#
# The REVISED return's window was read on 05-12-2026 from the Finance Act 2026
# the owner supplied (`docs/compliance/sources/income-tax/finance-act-2026-part-1.txt`)
# and is `[P]` from AY 2026-27; the rule before it and the UPDATED return's window
# are read in the stored Act's footnotes 55 and 56 to s.139 (18-12-2026). What
# each one gets wrong, and in which direction,
# is written beside it — that is the part that decides whether the answer is
# safe to show.

#: §139(5) as substituted by the Finance Act 2021 (w.e.f. AY 2021-22), the rule
#: until 28-02-2026: a revised return may be furnished "at any time before three
#: months prior to the end of the relevant assessment year or before the
#: completion of the assessment, whichever is EARLIER". Three months before
#: 31 March is 31 December. Read 18-12-2026 in the stored Act's footnote 55 to
#: s.139(5), which quotes this text as amended by Act 13 of 2021, w.e.f. 1-4-2021.
REVISED_RETURN_MONTH, REVISED_RETURN_DAY = 12, 31

#: THE FINANCE ACT 2026 MOVED THE LAST DAY TO THE END OF THE ASSESSMENT YEAR.
#: Its section 5(b), "with effect from the 1st day of March, 2026", substitutes
#: §139(5): a person who discovers an omission or wrong statement "may, subject
#: to the provisions of section 234-I, furnish a revised return at any time
#: before the end of the relevant assessment year or before the completion of
#: the assessment, whichever is earlier." For AY 2026-27 that is 31-03-2027.
REVISED_RETURN_FA2026_FROM = date(2026, 3, 1)

#: AND THE FEE THAT CAME WITH IT IS WORDED IN A WAY THAT CANNOT BE APPLIED AS
#: WRITTEN, so it is stated and not computed. Section 16 of the same Act
#: inserts §234-I (deemed from 01-03-2026): Rs 1,000 where total income does
#: not exceed Rs 5 lakh and Rs 5,000 otherwise, on a revised return furnished
#: "beyond nine months but before twelve months from the end of the relevant
#: assessment year". Read literally that is the three months AFTER the window
#: has shut, when no revised return can be furnished. CBDT's e-Filing
#: validation rules for AY 2026-27 (read 30-11-2026) charge it on a revised
#: return "filed after 31/12/2026", i.e. nine months from the end of the
#: PREVIOUS year.
#:
#: SETTLED 7-12-2026 (POST-A-658, owner list S54) BY THE DEPARTMENT'S OWN RULES: the e-Filing validation rules for AY
#: 2026-27 charge the fee on a return filed under s. 139(5) "after 31/12/2026" (ITR-5 rules 841-842, ITR-6 rules 783-784,
#: stored at docs/compliance/sources/income-tax/efiling-validation-rules-ay2026-27-revised-return-fee.txt), and the
#: return cannot be furnished without paying what those rules compute. No corrigendum or circular was found. So the answer
#: states the fee from 1 January 2027, with the Act's literal words named beside it.
REVISED_RETURN_FEE_234I = (
    "s. 234-I (Finance Act 2026, s. 16, from 01-03-2026): a fee of Rs 1,000 "
    "where total income does not exceed Rs 5 lakh and Rs 5,000 otherwise, on a "
    "revised return furnished \"beyond nine months but before twelve months "
    "from the end of the relevant assessment year\". Read literally, that "
    "period begins after this window has closed; CBDT's e-Filing validation "
    "rules for AY 2026-27 charge the fee on a revised return filed after "
    "31/12/2026, and the portal computes it on that rule, so that is the date "
    "this product states."
)

#: §234-I amends the 1961 Act, which governs up to AY 2026-27. From tax year
#: 2026-27 (what the 1961 Act would call AY 2027-28) the Income-tax Act 2025
#: governs, and its own revised return reads plainly. The Finance Act 2026,
#: s. 66(b), substitutes §263(5) of the 2025 Act: "within twelve months from the
#: end of the relevant tax year, or before the completion of the assessment,
#: whichever is earlier", "subject to the provisions of section 428(b)"; and
#: s. 96 substitutes §428, whose clause (b) charges Rs 1,000 (total income not
#: exceeding Rs 5,00,000) or Rs 5,000 on a return under §263(5) furnished
#: "beyond nine months from the end of relevant tax year". Both from
#: 01-04-2026 (s. 1(2)(a)).
FIRST_AY_UNDER_THE_2025_ACT = "2027-28"

#: §139(8A) as amended by the Finance Act 2025: forty-eight months from the end
#: of the relevant assessment year. It was TWENTY-FOUR before that, and which
#: applies to an assessment year whose 24-month window had already closed by
#: 1 April 2025 is NOT settled here — `updated_return_window` says so instead of
#: choosing, and reports both dates.
UPDATED_RETURN_MONTHS_FA2025 = 48
UPDATED_RETURN_MONTHS_BEFORE_FA2025 = 24

#: §139(8A) itself was inserted by the Finance Act 2022 and reaches AY 2020-21
#: onwards. An earlier year has no updated return at all — a different answer
#: from "the window has closed", and said differently.
UPDATED_RETURN_FIRST_AY = "2020-21"


@dataclass(frozen=True)
class ReturnWindow:
    """Whether a kind of return may still be furnished for an assessment year.

    `closes_on` is the date this module believes the window shuts.
    `alternative_closes_on` is the OTHER reading where one exists — never
    None-by-default and never silently reconciled, because a CA who files on
    the strength of the later date and is wrong has filed nothing.
    """
    return_type: str
    assessment_year: str
    is_open: Optional[bool]
    closes_on: Optional[str]
    alternative_closes_on: Optional[str] = None
    caveats: tuple[str, ...] = field(default_factory=tuple)
    gaps: tuple[str, ...] = field(default_factory=tuple)


def _ay_end(assessment_year: str) -> date:
    """31 March of the assessment year's second half. AY '2026-27' ends
    31-03-2027."""
    label = normalise_fy_label(assessment_year, field="assessment year")
    return date(int(label[:4]) + 1, 3, 31)


def _plus_months(d: date, months: int) -> date:
    """The same day-of-month `months` later. Only ever called on 31 March here,
    and every +12n from 31 March is a 31 March, so no clamping arises — but the
    clamp is written rather than assumed, because a caller passing another date
    would otherwise get a ValueError from `date()`."""
    total = (d.year * 12 + (d.month - 1)) + months
    year, month = divmod(total, 12)
    month += 1
    day = d.day
    while True:
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1


def _assessment_year_text(label: str) -> str:
    """How the answer names the year: an assessment year under the 1961 Act,
    the tax year it stands for under the 2025 Act."""
    if label >= FIRST_AY_UNDER_THE_2025_ACT:
        first = int(label[:4]) - 1
        return f"tax year {first}-{str(first + 1)[2:]} (AY {label} under the 1961 Act's counting)"
    return f"AY {label}"


def revised_return_window(assessment_year: str, *,
                          as_at: Optional[date] = None) -> ReturnWindow:
    """§139(5), or §263(5) of the 2025 Act: the last day a revised return may be
    furnished, or the completion of the assessment, WHICHEVER IS EARLIER.

    The second limb is a fact this product does not hold (an assessment order
    is served on the client, not recorded in the books), so it is NAMED on every
    answer rather than ignored. It can only make the window shut EARLIER: an
    answer of "open" here means "open unless the assessment is complete".

    Which rule governs depends on the year:
      * AY 2027-28 onward (tax year 2026-27 onward): §263(5) of the 2025 Act,
        twelve months from the end of the tax year, with §428(b)'s fee after
        nine. Read, `[P]`.
      * AY 2026-27: §139(5) as substituted from 01-03-2026, the end of the
        assessment year, 31-03-2027. Read, `[P]`. The §234-I fee is stated from
        1 January 2027, as the e-Filing validation rules charge it (S54, settled
        7-12-2026).
      * AY 2025-26: its old window shut on 31-12-2025, BEFORE the substitution
        began on 01-03-2026, and the new words would put its end at 31-03-2026.
        Whether the substitution revived a window already shut is not settled
        here, so between 01-03-2026 and 31-03-2026 the answer is not settled
        and both dates are given. Outside that month both readings agree.
      * Earlier years: the old rule, 31 December of the assessment year (read in
        footnote 55 to s.139(5) of the stored Act).
    """
    label = normalise_fy_label(assessment_year, field="assessment year")
    today = as_at or ist_today()
    old_close = date(int(label[:4]), REVISED_RETURN_MONTH, REVISED_RETURN_DAY)
    new_close = _ay_end(label)
    year_text = _assessment_year_text(label)
    assessment_gap = (
        "The window also shuts on the COMPLETION OF THE ASSESSMENT, whichever "
        "is earlier. No assessment order is recorded against a client here, so "
        "this date is the outer limit only: check whether the assessment for "
        "this year is complete.",
    )

    if label >= FIRST_AY_UNDER_THE_2025_ACT:
        fee_from = old_close
        return ReturnWindow(
            return_type="revised", assessment_year=label,
            is_open=today <= new_close, closes_on=new_close.isoformat(),
            caveats=(
                f"Income-tax Act 2025, s. 263(5) as substituted by the Finance "
                f"Act 2026: a revised return for {year_text} may be furnished "
                f"within twelve months from the end of the tax year, that is by "
                f"{day_text(new_close)}.",
                f"s. 428(b) of the 2025 Act: a revised return furnished more "
                f"than nine months after the end of the tax year (after "
                f"{day_text(fee_from)}) pays a fee of Rs 1,000 where total "
                f"income does not exceed Rs 5,00,000 and Rs 5,000 otherwise.",
            ),
            gaps=assessment_gap + ((
                f"{day_text(fee_from)} has passed, so a revised return "
                f"furnished now pays the s. 428(b) fee.",
            ) if fee_from < today <= new_close else ()),
        )

    if old_close >= REVISED_RETURN_FA2026_FROM:
        # AY 2026-27: the whole window falls after the substitution began.
        return ReturnWindow(
            return_type="revised", assessment_year=label,
            is_open=today <= new_close, closes_on=new_close.isoformat(),
            caveats=(
                f"s. 139(5) as substituted by the Finance Act 2026 (s. 5(b), "
                f"from 01-03-2026): a revised return may be furnished before "
                f"the end of the relevant assessment year, so for {year_text} "
                f"by {day_text(new_close)}. It was 31 December before.",
                REVISED_RETURN_FEE_234I,
            ),
            gaps=assessment_gap + ((
                f"{day_text(old_close)} has passed, so a revised return "
                f"furnished now pays the s. 234-I fee: Rs 1,000 where total "
                f"income does not exceed Rs 5 lakh and Rs 5,000 otherwise, as "
                f"the e-Filing validation rules for {year_text} charge it.",
            ) if old_close < today <= new_close else ()),
        )

    old_caveat = (
        "s. 139(5) as it stood from 1-4-2021 (Finance Act 2021) until "
        "1-3-2026: \"at any time before three months prior to the end of the "
        "relevant assessment year or before the completion of the assessment, "
        "whichever is earlier\", which is 31 December.",
    )
    if new_close >= REVISED_RETURN_FA2026_FROM:
        # AY 2025-26: shut under the old rule before the new one began.
        both_open, both_shut = today <= old_close, today > new_close
        unsettled = REVISED_RETURN_FA2026_FROM <= today <= new_close
        return ReturnWindow(
            return_type="revised", assessment_year=label,
            is_open=None if unsettled else both_open and not both_shut,
            closes_on=old_close.isoformat(),
            alternative_closes_on=new_close.isoformat(),
            caveats=old_caveat + (
                f"The Finance Act 2026 substituted s. 139(5) from 01-03-2026 "
                f"(a revised return before the end of the assessment year, "
                f"which for {year_text} is {day_text(new_close)}). The old "
                f"window for {year_text} had shut on {day_text(old_close)}, "
                f"before that day, and whether the substitution revived it is "
                f"not settled here, so both dates are shown.",
            ),
            gaps=assessment_gap + ((
                f"Between 01-03-2026 and {day_text(new_close)} the two "
                f"readings disagree: confirm with a CA before filing.",
            ) if unsettled else ()),
        )

    return ReturnWindow(
        return_type="revised", assessment_year=label,
        is_open=today <= old_close, closes_on=old_close.isoformat(),
        caveats=old_caveat, gaps=assessment_gap,
    )


def updated_return_window(assessment_year: str, *,
                          as_at: Optional[date] = None) -> ReturnWindow:
    """§139(8A): forty-eight months from the end of the assessment year.

    ONE DATE, SINCE 17-12-2026 (POST-A-726 (14)). The Finance Act 2025 took the
    window from 24 months to 48 with effect from 1-4-2025, and whether that
    revived an assessment year whose 24-month window had already closed was
    not in the Act's words, so two dates were shown. The Department settled it
    by its own action: the e-filing portal released the updated-return
    utilities for AY 2021-22 and 2022-23 "as per Finance Act, 2025" on
    29-07-2025 (both closed under 24 months, on 31-03-2024 and 31-03-2025), and
    for AY 2022-23 "as per Finance Act, 2026" on 19-06-2026. The 48 months is
    therefore the window for every year the section reaches, and the source is
    named on the answer.
    """
    label = normalise_fy_label(assessment_year, field="assessment year")
    if label < UPDATED_RETURN_FIRST_AY:
        return ReturnWindow(
            return_type="updated", assessment_year=label,
            is_open=False, closes_on=None,
            caveats=(
                f"s. 139(8A) was inserted by the Finance Act 2022 and reaches "
                f"AY {UPDATED_RETURN_FIRST_AY} onwards. There is no updated "
                f"return for AY {label} — which is not the same as a window "
                f"that has closed.",
            ),
        )

    end = _ay_end(label)
    close = _plus_months(end, UPDATED_RETURN_MONTHS_FA2025)
    today = as_at or ist_today()
    return ReturnWindow(
        return_type="updated",
        assessment_year=label,
        is_open=today <= close,
        closes_on=close.isoformat(),
        caveats=(
            "s. 139(8A) as amended by the Finance Act 2025: 48 months from the "
            "end of the assessment year, including a year whose 24-month window "
            "had closed before 01-04-2025. The e-filing portal applies it so: it "
            "released the updated-return utilities for AY 2021-22 and 2022-23 "
            "\"as per Finance Act, 2025\" on 29-07-2025, and for AY 2022-23 "
            "\"as per Finance Act, 2026\" on 19-06-2026.",
        ),
    )


def window_for(return_type: str, assessment_year: str, *,
               as_at: Optional[date] = None) -> Optional[ReturnWindow]:
    """The window for a kind, or None for an ORIGINAL.

    An original return has no window of this sort — §139(1)'s own due date is
    `compliance_engine.itr_due_date` and a belated return under §139(4) is a
    different question again — so this answers None rather than inventing one.
    """
    kind = validated_return_type(return_type)
    if kind == "revised":
        return revised_return_window(assessment_year, as_at=as_at)
    if kind == "updated":
        return updated_return_window(assessment_year, as_at=as_at)
    return None


# ── §140B additional income-tax on an updated return ─────────────────────────

@dataclass(frozen=True)
class AdditionalTaxBand:
    """One band of §140B(3): a percentage of the aggregate of tax and interest,
    for a return furnished within `within_months` of the end of the AY."""
    within_months: int
    percent: int


#: READ 15-12-2026 against the stored Act (POST-A-719): §140B(3) charges
#: additional income-tax on an updated return at a percentage of "the
#: aggregate of tax and interest payable": 25% within 12 months of the end of
#: the AY and 50% within 24 (Finance Act 2022), and 60% within 36 and 70% within
#: 48, clauses (iii) and (iv) inserted by Act 7 of 2025 with effect from
#: 1-4-2025.
#:
#: Keyed by ASSESSMENT year, not financial year, because §140B is measured from
#: the end of the assessment year — the one place in this codebase where the AY
#: is the natural key, and it is spelled out so nobody "fixes" it to an FY.
ADDITIONAL_TAX_BANDS_BY_AY: dict[str, tuple[AdditionalTaxBand, ...]] = {
    ay: (
        AdditionalTaxBand(12, 25),
        AdditionalTaxBand(24, 50),
        AdditionalTaxBand(36, 60),
        AdditionalTaxBand(48, 70),
    )
    for ay in ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26",
               "2026-27", "2027-28")
}

#: The Finance Act 2022's own two bands, for an assessment year the later ones
#: cannot reach. Kept separate rather than folded in: an updated return for AY
#: 2020-21 (the first §139(8A) year) could only ever have been furnished under
#: the 24-month window, so 60% and 70% describe a band that did not exist.
ADDITIONAL_TAX_BANDS_BY_AY["2020-21"] = (
    AdditionalTaxBand(12, 25),
    AdditionalTaxBand(24, 50),
)

#: The band table was read against the stored Act on 15-12-2026 (POST-A-719);
#: AY 2027-28 is the last assessment year it holds.
LATEST_VERIFIED_AY: Optional[str] = "2027-28"


@dataclass(frozen=True)
class AdditionalTaxResult:
    """§140B's charge, or a refusal. `refusal` and `additional_tax_paise` are
    never both set."""
    assessment_year: str
    furnished_on: str
    months_from_ay_end: Optional[int]
    percent: Optional[int]
    base_paise: Optional[int]
    additional_tax_paise: Optional[int]
    refusal: Optional[str] = None
    caveats: tuple[str, ...] = field(default_factory=tuple)


def months_from_ay_end(assessment_year: str, furnished_on: date) -> int:
    """Whole months from 31 March of the assessment year to the filing date.

    §140B's bands read "within twelve months from the end of the relevant
    assessment year", so for AY 2024-25 (which ends 31-03-2025) a return
    furnished on 31-03-2026 is inside the twelve-month band and one furnished
    on 01-04-2026 is not.

    THE PLAIN MONTH DIFFERENCE IS THE ANSWER, and only because the anchor is
    always the LAST DAY OF MARCH. A part-month rule of the kind
    `advance_tax_interest_engine._months_or_part` needs — add one where the
    day of the month has been passed — cannot fire here at all: no date has a
    day greater than 31, so the adjustment would be unreachable code implying
    an arithmetic this function does not do. Written out rather than left as a
    dead branch, because the next reader would trust the branch.

    So 01-04-2026 is 13 (12 + one for April), which is outside the 12-month
    band, and 31-03-2026 is 12, which is inside it. A date on or before the
    end of the assessment year is 0.
    """
    end = _ay_end(assessment_year)
    if furnished_on <= end:
        return 0
    return (furnished_on.year - end.year) * 12 + (furnished_on.month - end.month)

#: §140B(3A) and the proviso to §139(8A) that lets an updated return answer a
#: §148 notice, both inserted by the Finance Act 2026 with effect from
#: 1-3-2026 (its ss.5 and 6, stored, read 15-12-2026, POST-A-719).
SECTION_140B_3A_FROM = date(2026, 3, 1)
SECTION_140B_3A_PERCENT = 10


def additional_tax(assessment_year: str, furnished_on: date,
                   tax_paise: int, interest_paise: int,
                   after_section_148_notice: Optional[bool] = None) -> AdditionalTaxResult:
    """§140B(3) additional income-tax, or a refusal naming what is missing.

    THE BASE IS TAX PLUS INTEREST, not tax alone — §140B(3) says "aggregate of
    tax and interest payable", and charging the percentage on the tax alone
    understates what the client pays over on every late updated return.

    REFUSES rather than falls back for an assessment year the band table does
    not hold. Every sibling registry in `domain/income_tax` substitutes
    `LATEST_VERIFIED_FY` for a missing year, which turns a gap into a
    confidently wrong figure; this is money a CA pays over on a client's
    behalf, so the answer is a sentence instead.
    """
    label = normalise_fy_label(assessment_year, field="assessment year")
    bands = ADDITIONAL_TAX_BANDS_BY_AY.get(label)
    if not bands:
        return AdditionalTaxResult(
            assessment_year=label, furnished_on=furnished_on.isoformat(),
            months_from_ay_end=None, percent=None, base_paise=None,
            additional_tax_paise=None,
            refusal=(
                f"No s. 140B band is held for AY {label}. Add the year to "
                f"ADDITIONAL_TAX_BANDS_BY_AY from that year's Finance Act "
                f"rather than relying on a neighbouring year's — the "
                f"percentages moved in 2025."),
        )

    months = months_from_ay_end(label, furnished_on)
    band = next((b for b in bands if months <= b.within_months), None)
    if band is None:
        return AdditionalTaxResult(
            assessment_year=label, furnished_on=furnished_on.isoformat(),
            months_from_ay_end=months, percent=None, base_paise=None,
            additional_tax_paise=None,
            refusal=(
                f"{months} months have passed since the end of AY {label}. The "
                f"last s. 140B band ends at {bands[-1].within_months} months, "
                f"so no updated return can be furnished — and therefore no "
                f"additional tax is computed."),
        )

    base = max(int(tax_paise), 0) + max(int(interest_paise), 0)
    # §140B(3A): an updated return filed in pursuance of a §148 notice, within
    # the period the notice specifies, pays "a further sum of ten per cent. of
    # the aggregate of tax and interest payable". Only from 1-3-2026. Whether
    # the return answers such a notice is a fact the caller states; unstated,
    # the further 10% is not charged and the question is named.
    in_force = furnished_on >= SECTION_140B_3A_FROM
    percent = band.percent + (SECTION_140B_3A_PERCENT if in_force and after_section_148_notice is True else 0)
    # ROUNDED UP. This is a sum the assessee OWES; understating it leaves a
    # residual demand with its own interest running, which is the same
    # direction ESI takes and the opposite of the GST discount.
    charge = -((-base * percent) // 100)
    caveats = [
        f"s. 140B(3): {band.percent}% of the aggregate of tax and interest, "
        f"for an updated return furnished within {band.within_months} "
        f"months of the end of AY {label} (read 15-12-2026 against the stored "
        f"Act, POST-A-719). Tax includes surcharge and cess (the Explanation "
        f"to s. 140B(3)).",
        "The base excludes any tax already paid — s. 140B(2) gives credit "
        "for advance tax, TDS, TCS and self-assessment tax, and that "
        "credit is the caller's to apply. What is computed here is the "
        "additional tax on the aggregate it is given.",
    ]
    if in_force and after_section_148_notice is True:
        caveats.append(
            "s. 140B(3A): this updated return answers a notice under s. 148, so a "
            f"further {SECTION_140B_3A_PERCENT}% of the aggregate is added.")
    elif in_force and after_section_148_notice is None:
        caveats.append(
            "s. 140B(3A): if this updated return is filed in answer to a notice "
            f"under s. 148, a further {SECTION_140B_3A_PERCENT}% of the aggregate is "
            "payable. Whether it is has not been stated, so it is not added.")
    return AdditionalTaxResult(
        assessment_year=label, furnished_on=furnished_on.isoformat(),
        months_from_ay_end=months, percent=percent,
        base_paise=base, additional_tax_paise=charge,
        caveats=tuple(caveats),
    )
