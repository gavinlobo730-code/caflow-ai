"""Income from house property — IT Act 1961 §§22 to 27 (TDS-INCOME-TAX-14).

WHAT WAS MISSING
    House property was ONE typed figure, with a leading minus for a loss
    (`ITRComputeRequest.house_property_income_paise`). There was no rent
    received, no municipal tax, no net annual value, no 30% deduction under
    §24(a), no §24(b) interest — pre-construction instalments included — no
    co-owner share, no self-occupied cap and no deemed let-out, so the head was
    worked out on paper and typed in pre-netted. Rental income is one of the
    commonest items on an individual's return.

    This module is the working. It reads nothing and writes nothing, takes the
    CA's figures for each property and returns the income or loss PER PROPERTY
    and for the head, with every limit that bit and every fact it could not
    establish. The result FEEDS the computation: the screen puts the head figure
    in the box the engine has always read, after the CA looks at it.

THE RULES, IN THE ORDER THEY ARE APPLIED
    §22/§23(1)  Annual value. A LET-OUT house's gross annual value is the
                higher of the EXPECTED rent (the higher of municipal value and
                fair rent, but not above the STANDARD rent where a rent-control
                law fixes one) and the rent actually RECEIVABLE; the proviso
                (§23(1)(c)) takes the rent actually receivable instead where
                the house stood vacant for part of the year and that was the
                reason it fell short of expected rent. UNREALISED rent comes
                off the rent receivable only where Rule 4's conditions are met.
    §23(1)      Net annual value: gross less municipal taxes the owner PAID
                during the year.
    §23(2)      A SELF-OCCUPIED house's annual value is NIL, and with no annual
                value there is no municipal-tax deduction and no 30%.
                Two houses may be so treated (§23(2) as amended w.e.f. AY
                2020-21); a third is DEEMED LET-OUT under §23(4)(b) and is
                valued at its expected rent.
    §24(a)      30% of the net annual value, on a let-out or deemed let-out
                house.
    §24(b)      Interest on borrowed capital, on the ACCRUAL basis. On a
                let-out house it is allowed in full. On a SELF-OCCUPIED house it
                is capped — ₹2,00,000 where the capital was borrowed on or after
                1-4-1999 to ACQUIRE or CONSTRUCT and the house was completed
                within five years of the end of the year it was borrowed, and
                ₹30,000 otherwise — across BOTH self-occupied houses together,
                and under §115BAC it is not allowed at all.
                Interest for the period BEFORE the year of completion is
                aggregated and allowed in FIVE EQUAL instalments from the year
                of completion (the Explanation to §24(b)), and those instalments
                sit inside the same cap on a self-occupied house.
    §22         A house the owner uses for their own business is outside the head,
                and is a use of its own here, so that it can be listed and shown
                to bring nothing.
    §23(5)      A builder's unsold house (stock-in-trade), not let at any time in
                the year: NIL for up to two years from the end of the year its
                completion certificate was obtained, and the expected rent after.
                The interest is not capped: the caps are for the houses of
                §23(2) alone.
    §25A        Arrears of rent, and rent once unrealised, are income of the year
                they are RECEIVED, whether or not the house is still owned, less
                30%. The figure is this owner's own, so it is not scaled.
    §56(2)(iii) A house let with furniture or plant where the two lettings cannot
                be separated is INCOME FROM OTHER SOURCES and not of this head. It
                is worked here because it is a house, and handed on as its own
                figure: the rent less §57's deductions.
    §26         Co-owners with definite shares are each assessed on their own
                share, so the property-level figures are scaled by the share.
                `interest_paise` is NOT scaled: it is the interest attributable
                to THIS owner, because a joint loan's interest is split by who
                pays it and not necessarily by title.

WHAT THE HEAD'S TOTAL DOES NOT DO
    A loss is reported as a loss. Whether it may be set off against other heads
    — capped at ₹2,00,000 by §71(3A) under the old regime, not at all under
    §115BAC(2) — is the ENGINE's rule (`itr_engine`, which already applies it
    to the figure it is given and says so in its warnings). Restating it here
    would be a second implementation of a rule that has one.

REFUSALS, NOT GUESSES
    * A third self-occupied house is refused: §23(4)(b) lets the ASSESSEE choose
      which two, the choice changes the tax, and nothing here knows which two
      are most valuable to this client. Mark the third (and any other) as
      deemed let-out.
    * A deemed let-out house with rent entered is refused: rent receivable means
      it is let out.
    * A self-occupied house with no loan dates is capped at ₹30,000 and the
      answer says why — the lower limit cannot under-state income.
    * Unrealised rent is NOT deducted unless Rule 4's conditions are stated as
      met, and the figure is named.
    * A builder's unsold house with rent entered is refused: the nil value is
      for one not let at any time in the year.
    * A house lived in for part of the year and let for the rest is a LET-OUT
      house for the whole of it (§23(3)(a)). Living in it is not a vacancy, so
      where both are stated the lower figure of §23(1)(c) is not given and the
      answer says why.
    * From tax year 2026-27 the new regime names "section 22(1)(b)" for a
      self-occupied house and not s.22(1)(c), the instalments of interest from
      before completion. No text read settles whether those survive, so nothing
      is deducted and the words are shown.

NOT MODELLED, AND NAMED ON EVERY ANSWER (`NOT_MODELLED`)
    A house bought, sold or passed between co-owners part way through the year,
    and income passed through by a business trust or an investment fund.

READ 28-12-2026 (POST-B-127): s.22, s.23(3) and (5), s.25A, s.56(2)(ii) and
(iii) and s.57(ii) and (iii) of the 1961 Act, and ss.20 to 23, 92(2)(f) and (g),
93(1)(c) and (e) and 202(2)(a)(v) of the 2025 Act with ss.37 and 38 of the
Finance Act 2026, which amend its s.21(5) and s.22(2).

READ 15-12-2026 against the stored Act and Rules (POST-A-719): s.22 to s.27,
Rule 4, and the 2025 Act's s.21 and s.22. Every figure and rule here matched;
the lender's certificate, the 2025 Act's dropped 1-4-1999 date and the Rule 4
sentence were the fixes. `VERIFIED` is True, and each constant is pinned
exactly by `tests/test_a_house_property_worksheet_works_the_head_out.py`.

All amounts are integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from core.ist_clock import normalise_fy_label
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

VERIFIED = True

USE_LET_OUT = "let_out"
USE_SELF_OCCUPIED = "self_occupied"
USE_DEEMED_LET_OUT = "deemed_let_out"
#: §56(2)(iii): let with furniture or plant in one letting that cannot be separated.
USE_LET_WITH_FURNITURE = "let_with_furniture"
#: §22: occupied for the owner's own business or profession.
USE_OWN_BUSINESS = "own_business"
#: §23(5): a builder's unsold house.
USE_STOCK_IN_TRADE = "stock_in_trade"
#: §25A(1): arrears are taxed "whether the assessee is the owner of the property or not in that financial year".
USE_NO_LONGER_OWNED = "no_longer_owned"
USES = (USE_LET_OUT, USE_SELF_OCCUPIED, USE_DEEMED_LET_OUT, USE_LET_WITH_FURNITURE, USE_OWN_BUSINESS, USE_STOCK_IN_TRADE,
        USE_NO_LONGER_OWNED)
#: The uses rent may be entered against.
USES_WITH_RENT = (USE_LET_OUT, USE_LET_WITH_FURNITURE)

PURPOSE_ACQUIRE_OR_CONSTRUCT = "acquire_construct"
PURPOSE_REPAIR_OR_RECONSTRUCT = "repair_renew_reconstruct"
PURPOSES = (PURPOSE_ACQUIRE_OR_CONSTRUCT, PURPOSE_REPAIR_OR_RECONSTRUCT)

#: §24(a).
STANDARD_DEDUCTION_BPS = 3_000
#: §24(b), second proviso and first proviso.
SELF_OCCUPIED_INTEREST_CAP_PAISE = 2_00_000_00
SELF_OCCUPIED_INTEREST_LOWER_CAP_PAISE = 30_000_00
#: The loan must be taken on or after this date for the higher cap. The 2025
#: Act's s.22(2)(a) has no such condition, so from tax year 2026-27 it is not
#: asked (read 15-12-2026, POST-A-719).
HIGHER_CAP_LOANS_FROM = date(1999, 4, 1)
#: The first tax year under the Income-tax Act 2025, whose s.22(2)(a) drops the
#: 1-4-1999 condition.
LOAN_DATE_CONDITION_ENDS_FY_START = 2026
#: Completion within this many years of the end of the year of borrowing.
COMPLETION_WINDOW_YEARS = 5
#: The Explanation to §24(b): five equal instalments.
PRE_CONSTRUCTION_INSTALMENTS = 5
#: §23(2)(b) as amended: the number of houses that may be treated as
#: self-occupied with a nil annual value.
MAX_SELF_OCCUPIED_HOUSES = 2
#: §23(5): nil for this many years from the end of the year the completion certificate was obtained.
STOCK_IN_TRADE_NIL_YEARS = 2

NOT_MODELLED: tuple[str, ...] = (
    "A house bought, sold or passed between co-owners part way through the year "
    "is worked for the whole year, and income passed through by a business trust "
    "or an investment fund is not in this worksheet.",
    "Whether a loss may be set off against other income is the computation's "
    "rule (§71(3A) under the old regime, nothing under §115BAC(2)(ii)(b)), not this "
    "worksheet's: the head's figure is reported as it is.",
)


class WorksheetRefused(ValueError):
    """The worksheet cannot be worked on what was entered. The message names
    the property and says what to change."""


@dataclass(frozen=True)
class Property:
    key: str
    name: str
    use: str
    #: This owner's share of the property, in basis points (§26).
    share_bps: int = 10_000
    # Annual figures for the WHOLE property; scaled by the share.
    municipal_value_paise: int = 0
    fair_rent_paise: int = 0
    standard_rent_paise: Optional[int] = None
    rent_receivable_paise: int = 0
    unrealised_rent_paise: int = 0
    #: Rule 4's conditions for unrealised rent. None is "nobody said", which is
    #: treated as not met and named.
    unrealised_rent_rule_4_met: Optional[bool] = None
    vacant_part_of_year: bool = False
    municipal_tax_paid_paise: int = 0
    # THIS owner's interest, not scaled.
    interest_paise: int = 0
    pre_construction_interest_paise: int = 0
    #: The financial year the house was acquired or completed — the first of the
    #: five instalments. "2023-24".
    completion_fy: Optional[str] = None
    loan_taken_on: Optional[date] = None
    completed_on: Optional[date] = None
    loan_purpose: Optional[str] = None
    #: Whether the assessee holds the lender's certificate of the interest
    #: payable: a condition of the ₹2,00,000 cap (the third proviso to §24(b);
    #: 2025 Act s.22(2)(a)(ii)). None is "nobody said", which is treated as not
    #: held and named.
    lender_certificate: Optional[bool] = None
    #: A let-out house the owner lived in for part of the year (§23(3)(a)).
    lived_in_part_of_year: bool = False
    #: §23(5): the day a builder's completion certificate was obtained.
    completion_certificate_on: Optional[date] = None
    # §25A, THIS owner's own receipts, not scaled.
    arrears_of_rent_paise: int = 0
    unrealised_rent_recovered_paise: int = 0
    # §57, for a house let with furniture in one letting. For the WHOLE property; scaled by the share.
    letting_repairs_insurance_paise: int = 0
    letting_depreciation_paise: int = 0
    letting_other_expenses_paise: int = 0


@dataclass
class PropertyResult:
    key: str
    name: str
    use: str
    share_bps: int
    gross_annual_value_paise: int = 0
    municipal_tax_paise: int = 0
    net_annual_value_paise: int = 0
    standard_deduction_paise: int = 0
    interest_claimed_paise: int = 0
    interest_allowed_paise: int = 0
    interest_disallowed_paise: int = 0
    pre_construction_instalment_paise: int = 0
    pre_construction_instalment_number: Optional[int] = None
    #: §25A: what was received, and the 30% off it.
    recovered_rent_paise: int = 0
    recovered_rent_deduction_paise: int = 0
    income_paise: int = 0
    #: §56(2)(iii): never part of `income_paise`.
    other_sources_income_paise: int = 0
    workings: list = field(default_factory=list)
    gaps: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "key": self.key, "name": self.name, "use": self.use,
            "share_bps": self.share_bps,
            "gross_annual_value_paise": self.gross_annual_value_paise,
            "municipal_tax_paise": self.municipal_tax_paise,
            "net_annual_value_paise": self.net_annual_value_paise,
            "standard_deduction_paise": self.standard_deduction_paise,
            "interest_claimed_paise": self.interest_claimed_paise,
            "interest_allowed_paise": self.interest_allowed_paise,
            "interest_disallowed_paise": self.interest_disallowed_paise,
            "pre_construction_instalment_paise": self.pre_construction_instalment_paise,
            "pre_construction_instalment_number": self.pre_construction_instalment_number,
            "recovered_rent_paise": self.recovered_rent_paise,
            "recovered_rent_deduction_paise": self.recovered_rent_deduction_paise,
            "income_paise": self.income_paise,
            "other_sources_income_paise": self.other_sources_income_paise,
            "workings": list(self.workings), "gaps": list(self.gaps),
        }


@dataclass
class HousePropertyResult:
    fy: str
    use_new_regime: bool
    properties: list = field(default_factory=list)
    head_income_paise: int = 0
    #: Houses let with furniture in one letting: income from other sources, for the computation's own box.
    other_sources_income_paise: int = 0
    gaps: list = field(default_factory=list)
    caveats: list = field(default_factory=list)

    @property
    def is_loss(self) -> bool:
        return self.head_income_paise < 0

    def to_dict(self) -> dict:
        return {
            "fy": self.fy, "use_new_regime": self.use_new_regime,
            "properties": [p.to_dict() for p in self.properties],
            "head_income_paise": self.head_income_paise,
            "is_loss": self.is_loss,
            "other_sources_income_paise": self.other_sources_income_paise,
            "gaps": list(self.gaps), "caveats": list(self.caveats),
            "not_modelled": list(NOT_MODELLED),
            "verified": VERIFIED,
        }


def at_share(value: int, share_bps: int) -> int:
    """A property-level figure taken at this owner's share. Floors: every
    figure scaled here is either income (so flooring cannot under-declare the
    owner's share of it) or a deduction taken against it in the same
    proportion."""
    return value * share_bps // 10_000


def _fy_start_year(fy: str) -> int:
    return int(normalise_fy_label(fy)[:4])


def _self_occupied_cap(p: Property, result: PropertyResult, fy: str) -> int:
    """§24(b)'s cap for ONE self-occupied house, and why.

    ₹2,00,000 needs four facts: borrowed to acquire or construct (not to
    repair), borrowed on or after 1-4-1999 (the 1961 Act only; the 2025 Act's
    s.22(2)(a) has no such date), completed within five years of the end of the
    financial year of borrowing, and the lender's certificate of the interest
    (the third proviso to §24(b); 2025 Act s.22(2)(a)(ii)). Where any is absent
    or unknown the LOWER cap is taken — which cannot understate income — and
    the answer names which fact was missing.
    """
    under_2025_act = _fy_start_year(fy) >= LOAN_DATE_CONDITION_ENDS_FY_START
    if p.loan_purpose == PURPOSE_REPAIR_OR_RECONSTRUCT:
        result.workings.append(
            "Capital borrowed for repair, renewal or reconstruction: the "
            "interest is capped at ₹30,000 (§24(b), first proviso).")
        return SELF_OCCUPIED_INTEREST_LOWER_CAP_PAISE
    missing = []
    if p.loan_purpose != PURPOSE_ACQUIRE_OR_CONSTRUCT:
        missing.append("what the loan was for")
    if p.loan_taken_on is None:
        missing.append("the date the loan was taken")
    if p.completed_on is None:
        missing.append("the date the house was completed")
    if p.lender_certificate is None:
        missing.append("whether the lender's certificate of the interest is held")
    if missing or p.loan_taken_on is None or p.completed_on is None:
        result.gaps.append(
            f"{p.name}: {', '.join(missing)} not recorded, so the ₹30,000 cap "
            "was taken. It is the lower of the two caps and cannot understate "
            "income; record the facts and the ₹2,00,000 cap applies where it "
            "should.")
        return SELF_OCCUPIED_INTEREST_LOWER_CAP_PAISE
    if p.lender_certificate is False:
        result.workings.append(
            "The lender's certificate of the interest payable is not held, and "
            "the ₹2,00,000 cap is allowed only on it (§24(b), third proviso; "
            "2025 Act s.22(2)(a)(ii)): the interest is capped at ₹30,000.")
        return SELF_OCCUPIED_INTEREST_LOWER_CAP_PAISE
    if p.loan_taken_on < HIGHER_CAP_LOANS_FROM and not under_2025_act:
        result.workings.append(
            "Capital borrowed before 1-4-1999: the interest is capped at "
            "₹30,000 (§24(b), first proviso).")
        return SELF_OCCUPIED_INTEREST_LOWER_CAP_PAISE
    # The end of the financial year in which the capital was borrowed.
    loan_fy_end_year = p.loan_taken_on.year + (1 if p.loan_taken_on.month >= 4 else 0)
    deadline = date(loan_fy_end_year + COMPLETION_WINDOW_YEARS, 3, 31)
    if p.completed_on > deadline:
        result.workings.append(
            f"Completed on {day_text(p.completed_on)}, after {day_text(deadline)} "
            f"— {COMPLETION_WINDOW_YEARS} years from the end of the year the "
            "capital was borrowed — so the interest is capped at ₹30,000 "
            "(§24(b), first proviso).")
        return SELF_OCCUPIED_INTEREST_LOWER_CAP_PAISE
    result.workings.append(
        ("Borrowed to acquire or construct, completed within "
         f"{COMPLETION_WINDOW_YEARS} years, and the lender's certificate held: "
         "the interest is capped at ₹2,00,000 (2025 Act s.22(2)(a)).")
        if under_2025_act else
        ("Borrowed to acquire or construct on or after 1-4-1999, completed "
         f"within {COMPLETION_WINDOW_YEARS} years, and the lender's certificate "
         "held: the interest is capped at ₹2,00,000 (§24(b), second and third "
         "provisos)."))
    return SELF_OCCUPIED_INTEREST_CAP_PAISE


def _pre_construction_instalment(p: Property, fy: str,
                                 result: PropertyResult) -> int:
    """This year's one-fifth of the interest paid BEFORE the house was
    completed, or 0 with the reason.

    Five EQUAL instalments, so the figure is a fifth; the odd paise land in the
    fifth so that the five add up to what was paid and nothing is lost to
    rounding."""
    total = p.pre_construction_interest_paise
    if total <= 0:
        return 0
    if not p.completion_fy:
        result.gaps.append(
            f"{p.name}: interest of this kind is recorded but not the year the "
            "house was acquired or completed, so no instalment is allowed. The "
            "Explanation to §24(b) starts the five instalments in that year.")
        return 0
    index = _fy_start_year(fy) - _fy_start_year(p.completion_fy) + 1
    if index < 1:
        result.gaps.append(
            f"{p.name}: the house is recorded as completed in {p.completion_fy}, "
            f"after FY {fy}, so no pre-construction instalment falls in this year.")
        return 0
    if index > PRE_CONSTRUCTION_INSTALMENTS:
        result.workings.append(
            f"All {PRE_CONSTRUCTION_INSTALMENTS} pre-construction instalments "
            f"were allowed by FY {_fy_label(_fy_start_year(p.completion_fy) + 4)}; "
            "none falls in this year.")
        return 0
    base = total // PRE_CONSTRUCTION_INSTALMENTS
    instalment = (total - base * (PRE_CONSTRUCTION_INSTALMENTS - 1)
                  if index == PRE_CONSTRUCTION_INSTALMENTS else base)
    result.pre_construction_instalment_number = index
    result.workings.append(
        f"Pre-construction interest: instalment {index} of "
        f"{PRE_CONSTRUCTION_INSTALMENTS} (the Explanation to §24(b)).")
    return instalment


def _fy_label(start_year: int) -> str:
    return f"{start_year}-{str(start_year + 1)[-2:]}"


#: Every amount of a property and its name in a refusal.
_AMOUNTS: tuple[tuple[str, str], ...] = (
    ("municipal value", "municipal_value_paise"), ("fair rent", "fair_rent_paise"), ("rent receivable", "rent_receivable_paise"),
    ("unrealised rent", "unrealised_rent_paise"), ("municipal tax paid", "municipal_tax_paid_paise"), ("interest", "interest_paise"),
    ("pre-construction interest", "pre_construction_interest_paise"), ("arrears of rent", "arrears_of_rent_paise"),
    ("unrealised rent recovered", "unrealised_rent_recovered_paise"), ("repairs and insurance", "letting_repairs_insurance_paise"),
    ("depreciation", "letting_depreciation_paise"), ("other expenses of the letting", "letting_other_expenses_paise"))

#: Why rent cannot stand against a use that has none.
_NO_RENT_WITH: dict[str, str] = {
    USE_DEEMED_LET_OUT: "rent is entered against a house marked deemed let-out. Rent receivable means it IS let out — mark it so, or remove the rent.",
    USE_STOCK_IN_TRADE: "rent is entered against a builder's unsold house. The nil value is for one not let at any time in the year (§23(5)) — mark it "
                        "let out, or remove the rent.",
    USE_OWN_BUSINESS: "rent is entered against a house used for the owner's own business — mark it let out, or remove the rent.",
    USE_NO_LONGER_OWNED: "rent for the year is entered against a house no longer owned. Rent received late goes in the arrears boxes.",
}


def _validate(properties: list[Property]) -> None:
    seen = set()
    for p in properties:
        if p.key in seen:
            raise WorksheetRefused(f"Two properties carry the key {p.key!r}.")
        seen.add(p.key)
        if p.use not in USES:
            raise WorksheetRefused(
                f"{p.name}: use must be one of {', '.join(USES)}, not {p.use!r}.")
        if not 1 <= p.share_bps <= 10_000:
            raise WorksheetRefused(
                f"{p.name}: the ownership share must be between 0.01% and 100%.")
        for label, name in _AMOUNTS:
            if getattr(p, name) < 0:
                raise WorksheetRefused(f"{p.name}: {label} cannot be negative.")
        if p.standard_rent_paise is not None and p.standard_rent_paise < 0:
            raise WorksheetRefused(f"{p.name}: standard rent cannot be negative.")
        if p.loan_purpose is not None and p.loan_purpose not in PURPOSES:
            raise WorksheetRefused(
                f"{p.name}: the loan purpose must be one of {', '.join(PURPOSES)}.")
        if p.use in _NO_RENT_WITH and p.rent_receivable_paise:
            raise WorksheetRefused(f"{p.name}: {_NO_RENT_WITH[p.use]}")
        if p.unrealised_rent_paise > p.rent_receivable_paise:
            raise WorksheetRefused(
                f"{p.name}: unrealised rent exceeds the rent receivable.")
    own_use = [p for p in properties if p.use == USE_SELF_OCCUPIED]
    if len(own_use) > MAX_SELF_OCCUPIED_HOUSES:
        raise WorksheetRefused(
            f"{len(own_use)} houses are marked self-occupied. §23(2) lets "
            f"{MAX_SELF_OCCUPIED_HOUSES} be treated so with a nil annual value "
            "and §23(4)(b) deems the others let out, at the assessee's option "
            "as to which two. That choice changes the tax and is the CA's: mark "
            "the others deemed let-out.")


def _self_occupied(p: Property, r: PropertyResult, *, fy: str, use_new_regime: bool, pool: int) -> int:
    """§23(2): nil value, and the interest within the cap. Returns what is left of the cap the two houses share."""
    claimed = r.interest_claimed_paise
    r.workings.append(
        "Self-occupied: the annual value is nil (§23(2)), so there is no "
        "municipal-tax deduction and no 30% deduction (§24(a)).")
    if use_new_regime:
        allowed = 0
        if claimed:
            r.workings.append(
                "Interest on a self-occupied house is not allowed under "
                "§115BAC(2): nothing is deducted.")
        if r.pre_construction_instalment_paise and _fy_start_year(fy) >= LOAN_DATE_CONDITION_ENDS_FY_START:
            r.gaps.append(
                f"{p.name}: {rupee_whole_text(r.pre_construction_instalment_paise)} is this year's instalment of interest from before completion. "
                'Section 202(2)(a)(v) of the Income-tax Act 2025 takes away "section 22(1)(b), in respect of properties referred to in section '
                '21(6)" under the new regime, and that instalment is section 22(1)(c), which it does not name. No text read settles whether it is '
                "allowed, so it is not deducted here.")
    else:
        cap = min(_self_occupied_cap(p, r, fy), pool)
        allowed = min(claimed, cap)
        pool -= allowed
    r.interest_allowed_paise = allowed
    r.interest_disallowed_paise = claimed - allowed
    r.income_paise = -allowed
    if r.interest_disallowed_paise and not use_new_regime:
        r.workings.append(
            f"{rupee_whole_text(r.interest_disallowed_paise)} of interest is above "
            "the cap and is not allowed.")
    return pool


def _expected_rent(p: Property, r: PropertyResult) -> int:
    """§23(1)(a): what the house might reasonably let for, never above the standard rent."""
    expected = max(at_share(p.municipal_value_paise, p.share_bps),
                   at_share(p.fair_rent_paise, p.share_bps))
    if p.standard_rent_paise is not None:
        expected = min(expected, at_share(p.standard_rent_paise, p.share_bps))
    if not p.municipal_value_paise and not p.fair_rent_paise:
        r.gaps.append(
            f"{p.name}: neither municipal value nor fair rent is "
            "recorded, so the expected rent is nil and the annual value "
            "is the rent actually receivable. §23(1)(a) takes the higher "
            "of the two.")
    return expected


def _rent_after_unrealised(p: Property, r: PropertyResult) -> int:
    """The rent receivable, less what cannot be realised where Rule 4 is stated as met."""
    receivable = at_share(p.rent_receivable_paise, p.share_bps)
    unrealised = at_share(p.unrealised_rent_paise, p.share_bps)
    if not unrealised:
        return receivable
    if p.unrealised_rent_rule_4_met is True:
        r.workings.append(
            "Unrealised rent deducted from the rent receivable "
            "(Rule 4).")
        return receivable - unrealised
    r.gaps.append(
        f"{p.name}: unrealised rent is recorded but Rule 4's "
        "conditions are not stated as met, so it was NOT "
        "deducted. Rule 4 needs a bona fide tenancy, a "
        "defaulting tenant who has vacated or whom steps "
        "have been taken to evict, that tenant not "
        "occupying any other property of the owner, and "
        "reasonable steps to recover the rent by law "
        "(or proof that proceedings would be useless).")
    return receivable


def _let_out_value(p: Property, r: PropertyResult, expected: int) -> int:
    """§23(1) for a house that is let: the higher of the two, or the rent where a vacancy brought it below."""
    receivable = _rent_after_unrealised(p, r)
    if p.lived_in_part_of_year:
        r.workings.append(
            "Lived in for part of the year and let for the rest: a house let for any part of the year is a let-out house for the whole of it "
            "(§23(3)(a)), so the expected rent of the full year stands against the rent receivable.")
    if p.vacant_part_of_year and receivable < expected:
        if p.lived_in_part_of_year:
            r.gaps.append(
                f"{p.name}: the rent fell short of the expected rent in a year the house stood vacant and was also lived in. §23(1)(c) takes the lower "
                "figure only where the shortfall is owing to the vacancy, and the months the owner lived there are not one, so the expected rent was "
                "taken.")
        else:
            r.workings.append(
                "Vacant for part of the year, and that is why the rent "
                "fell short of the expected rent: the annual value is "
                "the rent actually receivable (§23(1)(c)).")
            return receivable
    else:
        r.workings.append(
            "Annual value: the higher of the expected rent and the "
            "rent receivable (§23(1)).")
    return max(expected, receivable)


def _stock_in_trade_is_nil(p: Property, r: PropertyResult, fy: str) -> bool:
    """§23(5): whether a builder's unsold house still has a nil value in this year."""
    got = p.completion_certificate_on
    if got is None:
        r.gaps.append(
            f"{p.name}: the day the completion certificate was obtained is not recorded, so the nil value of §23(5) was not given and the expected rent "
            "was taken. The nil value runs for up to two years from the end of the year of that certificate.")
        return False
    last = date(got.year + (1 if got.month >= 4 else 0) + STOCK_IN_TRADE_NIL_YEARS, 3, 31)
    if _fy_start_year(fy) >= last.year:
        r.workings.append(
            f"Unsold stock: the nil value ended on {day_text(last)}, two years from the end of the year the completion certificate was obtained (§23(5)), "
            "so the annual value is the expected rent.")
        return False
    r.workings.append(
        f"Unsold stock, not let in the year: the annual value is nil until {day_text(last)} (§23(5)). The interest is not capped, because the caps are "
        "for a self-occupied house. If the business charges this interest to its profit or adds it to the cost of the stock, do not enter it here too.")
    return True


def _at_annual_value(p: Property, r: PropertyResult, *, fy: str) -> None:
    """A house charged on its annual value: let out, deemed let out, or a builder's unsold house."""
    if p.use == USE_STOCK_IN_TRADE and _stock_in_trade_is_nil(p, r, fy):
        gross = 0
    else:
        expected = _expected_rent(p, r)
        if p.use == USE_LET_OUT:
            gross = _let_out_value(p, r, expected)
        else:
            gross = expected
            if p.use == USE_DEEMED_LET_OUT:
                r.workings.append(
                    "Deemed let-out (§23(4)(b)): the annual value is the "
                    "expected rent.")
    tax_paid = at_share(p.municipal_tax_paid_paise, p.share_bps)
    net = max(0, gross - tax_paid)
    if tax_paid > gross:
        r.workings.append(
            "Municipal tax paid exceeds the annual value; the net "
            "annual value is taken as nil.")
    standard = net * STANDARD_DEDUCTION_BPS // 10_000
    r.gross_annual_value_paise = gross
    r.municipal_tax_paise = min(tax_paid, gross)
    r.net_annual_value_paise = net
    r.standard_deduction_paise = standard
    r.interest_allowed_paise = r.interest_claimed_paise
    r.income_paise = net - standard - r.interest_claimed_paise


def _let_with_furniture(p: Property, r: PropertyResult) -> None:
    """§56(2)(iii) with §57(ii) and (iii): one letting of a house and its furniture that cannot be separated is income from other sources."""
    rent = at_share(p.rent_receivable_paise, p.share_bps)
    spent = {label: at_share(paise, p.share_bps) for label, paise in (
        ("repairs and insurance", p.letting_repairs_insurance_paise), ("depreciation", p.letting_depreciation_paise),
        ("municipal tax", p.municipal_tax_paid_paise), ("other expenses", p.letting_other_expenses_paise))}
    spent["interest"] = p.interest_paise
    r.interest_allowed_paise = p.interest_paise
    r.interest_disallowed_paise = r.interest_claimed_paise - p.interest_paise
    r.other_sources_income_paise = rent - sum(spent.values())
    off = ", ".join(f"{label} {rupee_whole_text(paise)}" for label, paise in spent.items() if paise)
    r.workings.append(
        "Let with furniture in one letting that cannot be separated: income from other sources and not of this head (§56(2)(iii)). Rent "
        f"{rupee_whole_text(rent)}" + (f" less {off} (§57(ii) and §57(iii))." if off else ", with nothing deducted.")
        + " There is no annual value and no 30% deduction. Where the letting is run as a business it is business income instead.")
    if p.unrealised_rent_paise:
        r.gaps.append(f"{p.name}: unrealised rent was not deducted. Rule 4 is for a house whose income is under this head.")
    if r.interest_disallowed_paise:
        r.gaps.append(f"{p.name}: the instalment of interest from before completion was not deducted. The five instalments are §24(b)'s, for a house "
                      "whose income is under this head.")


def _brings_nothing(p: Property, r: PropertyResult) -> None:
    """A house used for the owner's own business (§22), or one no longer owned, has no annual value."""
    r.interest_disallowed_paise = r.interest_claimed_paise
    if p.use == USE_OWN_BUSINESS:
        r.workings.append("Used for the owner's own business or profession: its annual value is not charged under this head (§22). Its expenses, the "
                          "interest among them, belong in the business's own accounts.")
    else:
        r.workings.append("No longer owned: only rent received late is taxed (§25A).")
    if r.interest_disallowed_paise:
        r.gaps.append(f"{p.name}: {rupee_whole_text(r.interest_disallowed_paise)} of interest is entered and is not deducted under this head.")


def _recovered_rent(p: Property, r: PropertyResult) -> None:
    """§25A: arrears of rent, and rent once unrealised, in the year received, less 30%."""
    got = p.arrears_of_rent_paise + p.unrealised_rent_recovered_paise
    if not got:
        return
    r.recovered_rent_paise = got
    r.recovered_rent_deduction_paise = got * STANDARD_DEDUCTION_BPS // 10_000
    r.income_paise += got - r.recovered_rent_deduction_paise
    r.workings.append(
        f"Rent received late: {rupee_whole_text(got)}, taxed in the year it is received whether or not the house is still owned, less 30% (§25A).")
    if p.unrealised_rent_recovered_paise:
        r.workings.append("Rent once unrealised is taxed when it is realised. If it was never taken off in the earlier year it has been taxed already: "
                          "check that year's working before entering it here.")


def compute(properties: list[Property], *, fy: str,
            use_new_regime: bool) -> HousePropertyResult:
    """The head, property by property. Refuses (WorksheetRefused) rather than
    guess; names every fact it could not establish in `gaps`."""
    fy = normalise_fy_label(fy)
    _validate(properties)
    out = HousePropertyResult(fy=fy, use_new_regime=use_new_regime,
                              caveats=list(NOT_MODELLED))

    # The aggregate §24(b) cap across the self-occupied houses, shared in the
    # order the CA listed them.
    pool = SELF_OCCUPIED_INTEREST_CAP_PAISE

    for p in properties:
        r = PropertyResult(key=p.key, name=p.name, use=p.use, share_bps=p.share_bps)
        if p.share_bps != 10_000:
            r.workings.append(
                f"Co-owned: this owner's share is {p.share_bps / 100:g}%. The "
                "property's figures are taken at that share; the interest is "
                "this owner's own (§26).")
        r.pre_construction_instalment_paise = _pre_construction_instalment(p, fy, r)
        r.interest_claimed_paise = p.interest_paise + r.pre_construction_instalment_paise

        if p.use == USE_SELF_OCCUPIED:
            pool = _self_occupied(p, r, fy=fy, use_new_regime=use_new_regime, pool=pool)
        elif p.use == USE_LET_WITH_FURNITURE:
            _let_with_furniture(p, r)
        elif p.use in (USE_OWN_BUSINESS, USE_NO_LONGER_OWNED):
            _brings_nothing(p, r)
        else:
            _at_annual_value(p, r, fy=fy)
        _recovered_rent(p, r)

        out.properties.append(r)
        out.gaps.extend(r.gaps)

    out.head_income_paise = sum(r.income_paise for r in out.properties)
    out.other_sources_income_paise = sum(r.other_sources_income_paise for r in out.properties)
    return out
