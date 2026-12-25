"""§32(1)(iia) additional depreciation — who it reaches, and what it reaches.

WHAT WAS WRONG (IT-09)

    `domain/income_tax/section_32.py` has implemented the charge since it was
    written: 20% of the actual cost of new plant and machinery, halved by the
    second proviso where the asset was put to use for less than 180 days, and
    (since POST-A-114) the third proviso's balance carried to the next year. `Addition` carries
    `additional_depreciation_eligible` and `compute_block` branches on it.

    `services/section_32_service.py` passed `False`. Hardcoded, for every
    addition, for every client. So the §32 screen rendered a headline row
    labelled "Additional u/s 32(1)(iia)" that was structurally ₹0 — a nil
    meaning "we cannot see it" presented as a nil meaning "there was none", on
    a deduction worth a fifth of the cost of every new machine a manufacturer
    buys.

TWO FACTS, AND THEY ARE ABOUT DIFFERENT THINGS

    The section reaches "any new machinery or plant ... acquired and installed
    after the 31st day of March, 2005, BY AN ASSESSEE ENGAGED IN the business of
    manufacture or production of any article or thing or in the business of
    generation, transmission or distribution of power".

      WHO   a fact about the client's business, true of every asset they own or
            of none — `clients.section_32_1_iia_business`.
      WHAT  a fact about one row — new machinery or plant (other than ships
            and aircraft), not excluded by the second proviso to clause (iia)
            — `fixed_assets.additional_depreciation_eligible`.

    One column asserting both would give a trading company's new forklift the
    same answer as a factory's, when the section reaches neither the company
    nor the forklift for two different reasons a reader has to tell apart.

    So there are FOUR answers, not two, and this module is the one place that
    decides between them.

NULL IS A THIRD STATE ON EACH, AND THE DIRECTIONS ARE NOT SYMMETRIC

    Assuming NOT eligible reproduces exactly the defect this closes: a silent
    nil on a real deduction, invisible because the row renders ₹0 either way.
    Assuming ELIGIBLE claims a fifth of cost the assessee may not be entitled
    to, which is a disallowance with §270A behind it. Neither is safe, so an
    unrecorded fact is NAMED and the deduction is withheld — the safe direction
    when the CA is looking at the sentence.

THE FIRST PROVISO'S FOUR EXCLUSIONS ARE ASSERTED BY THE TICK, AND SAID

    (A) plant used by any other person before its installation — second-hand;
    (B) plant installed in office premises, residential accommodation or a
        guest house;
    (C) office appliances and road transport vehicles;
    (D) plant whose whole actual cost is allowed as a deduction in one year.

    Four more columns would be four more things to fill in for one answer, so
    the asset-level tick asserts all four and every allowed answer says so —
    the Form 10-IA discipline `domain/income_tax/chapter_vi_a.py` takes with
    §80DD.

WHAT IS REFUSED RATHER THAN GUESSED

  * **Nothing infers the business.** `clients.industry` is free text and
    `business_type` is the legal form; neither answers whether an assessee is
    engaged in manufacture or production, and a keyword match on "Manufacturing"
    would claim a deduction off a label somebody typed.
  * **The THIRD proviso's balance is carried, from the register** (POST-A-114): where the asset was put to use for less than 180
    days the other half is allowed in the FOLLOWING previous year. `section_32` carries it out of the year and takes it in from
    last year's own working, which `services/section_32_service` builds from last year's additions on the register, with this
    year's record of the business. For tax year 2026-27, the first under the 2025 Act, a balance from FY 2025-26 rests on that
    Act's s.536 savings, which do not name the deduction, so it is shown with both readings and neither is chosen.
  * **The 01-04-2005 commencement is not tested**, because an asset acquired
    before it is outside every block this product holds an opening
    written-down value for in any year it could matter, and a date test on a
    `purchase_date` that may be an import artefact would refuse live claims.
    Named on the answer instead.

READ ON 17-12-2026 (POST-A-732), after the readings of 15-12-2026 confirmed it:
§32(1)(iia) of the 1961 Act as amended
(docs/compliance/sources/income-tax/ita-1961-pages-0101-0200.txt) gives
"twenty per cent of the actual cost" of new machinery or plant "(other than
ships and aircraft)"; its FIRST proviso is the thirty-five per cent rate for a
notified backward area of Andhra Pradesh, Bihar, Telangana or West Bengal on
plant bought from 1-4-2015 to before 1-4-2020 (outside every year this product
computes, so not modelled), and the "Provided further" (the SECOND proviso)
holds the four exclusions (A) to (D) the tick asserts. The second and third
provisos to §32(1) give half where the plant was put to use for under 180
days and the other half in the next year. The 2025 Act carries the same in
s.33(8) and (9) for FY 2026-27 onwards. The rate is pinned exactly by
`tests/test_additional_depreciation_needs_two_facts.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

#: Read off §32(1)(iia) and the 2025 Act's s.33(8)-(9) on 17-12-2026.
VERIFIED = True

#: §32(1)(iia). Twenty per cent of the ACTUAL COST — not of the written-down
#: value, and not of the block. `section_32.compute_block` applies it.
ADDITIONAL_DEPRECIATION_PERCENT = 20

THE_TICK_ASSERTS_THE_PROVISO = (
    "Marking an addition eligible asserts that it is new machinery or plant "
    "other than a ship or an aircraft, and the whole of the second proviso to "
    "§32(1)(iia): the plant was not used by any other person before the "
    "assessee installed it, it is not installed in office premises, "
    "residential accommodation or a guest house, it is not an office appliance "
    "or a road transport vehicle, and its whole actual cost is not allowed as "
    "a deduction in one year."
)

BUSINESS_NOT_RECORDED = (
    "Nobody has recorded whether this client is engaged in the business of "
    "manufacture or production of any article or thing, or in the generation, "
    "transmission or distribution of power. §32(1)(iia) reaches only such an "
    "assessee, so no additional depreciation is claimed — record it on the "
    "client to settle this. It is NOT derived from the industry or the entity "
    "type, neither of which answers the question."
)

BUSINESS_OUTSIDE_THE_SECTION = (
    "This client is recorded as not engaged in manufacture, production or "
    "power, so §32(1)(iia) does not reach any of its assets. The additional "
    "depreciation line is nil because the section does not apply, not because "
    "nothing was bought."
)

NO_ASSET_IS_MARKED = (
    "This client is within §32(1)(iia), and no addition this year is marked as "
    "new plant or machinery the second proviso does not exclude. Mark the "
    "eligible additions on the asset register; until then the additional "
    "depreciation is nil because nobody has said, not because there is none."
)

NONE_IS_CLAIMED = (
    "Every addition this year is recorded as claiming no additional "
    "depreciation under §32(1)(iia), so the line is nil because that is the "
    "answer recorded, not because nobody has said."
)

#: READ 25-12-2026 (POST-A-891) in the stored Acts. The 1961 Act: §115BA(2)(c)(i), §115BAA(2)(i), §115BAB(2)(c)(i), §115BAC(2)(i),
#: §115BAD(2)(i) and §115BAE(2)(c)(i) each compute total income "without any deduction under the provisions of ... clause (iia) of
#: sub-section (1) of section 32". The 2025 Act: s.205(1)(a) for the company and co-operative rates, and s.202(2)(a)(vi), name s.33(8).
THE_CONCESSIONAL_RATES_BAR_IT = (
    "A client taxed at a concessional rate cannot claim it: §115BA, §115BAA, "
    "§115BAB, §115BAC (the new regime), §115BAD and §115BAE each compute "
    "income without §32(1)(iia). Mark the additions as not eligible for a "
    "year taxed under one of them. This working does not know the client's rate."
)

SOME_ASSETS_UNMARKED = (
    "addition(s) acquired this year have no §32(1)(iia) answer recorded, so "
    "they claim no additional depreciation. An unanswered asset is not a "
    "refused one."
)

COMMENCEMENT_NOT_TESTED = (
    "§32(1)(iia) reaches plant acquired and installed after 31 March 2005. "
    "That date is not tested here — every block this product holds is later, "
    "and a test on a purchase date that may be a migration artefact would "
    "refuse live claims."
)

THIRD_PROVISO_CARRIED = (
    "Where an eligible asset was put to use for less than 180 days, the third "
    "proviso allows the OTHER half of the additional depreciation in the "
    "FOLLOWING previous year. The working carries it: each block says what it "
    "carries to next year, and takes what last year's additions carried in."
)


@dataclass(frozen=True)
class Eligibility:
    """Whether §32(1)(iia) reaches this client, and what it is silent about."""
    #: True only where the client is within the section AND at least the
    #: possibility of an eligible asset exists. False means no addition claims.
    reaches_the_assessee: bool
    #: One sentence per thing nobody has recorded, in the order a CA acts on
    #: them: the business first, because it settles every asset at once.
    gaps: tuple = ()
    caveats: tuple = ()

    def to_dict(self) -> dict:
        return {
            "reaches_the_assessee": self.reaches_the_assessee,
            "gaps": list(self.gaps),
            "caveats": list(self.caveats),
            "verified": VERIFIED,
        }


def assessee_is_within_the_section(
    section_32_1_iia_business: Optional[bool],
) -> Eligibility:
    """The WHO half, answered from the client's own recorded fact.

    THREE STATES. `None` is not `False`: one means nobody has said and is a
    question for the CA, the other means the section does not reach this
    client and the nil on the screen is an answer. A reader must be able to
    tell them apart, which is exactly what a hardcoded `False` destroyed.
    """
    if section_32_1_iia_business is None:
        return Eligibility(reaches_the_assessee=False,
                           gaps=(BUSINESS_NOT_RECORDED,))
    if not section_32_1_iia_business:
        # A CAVEAT, NOT A GAP (POST-A-891): it says why the line is nil, and there is nothing left for anybody to record. As a gap it
        # kept `is_complete` false for ever, so a trader who bought one computer could never have a complete section 32 working.
        return Eligibility(reaches_the_assessee=False,
                           caveats=(BUSINESS_OUTSIDE_THE_SECTION,))
    return Eligibility(reaches_the_assessee=True,
                       caveats=(THE_TICK_ASSERTS_THE_PROVISO,
                                THE_CONCESSIONAL_RATES_BAR_IT,
                                COMMENCEMENT_NOT_TESTED))


def addition_is_eligible(
    *,
    assessee_within_section: bool,
    asset_flag: Optional[bool],
) -> bool:
    """The WHAT half, ANDed with the WHO half.

    Both must be true. An asset ticked eligible at a client the section does
    not reach claims nothing, and that is not a contradiction to resolve: a CA
    may well mark their machines before recording the business, and the answer
    is simply nil until both are in.
    """
    return bool(assessee_within_section) and asset_flag is True


def report(
    *,
    section_32_1_iia_business: Optional[bool],
    #: One entry per addition acquired in the year: (label, the asset's own
    #: recorded answer). Order is the caller's and is preserved in the gap.
    additions: list,
) -> Eligibility:
    """The whole answer for one client-year, gaps and caveats included.

    The gaps are ORDERED by what settles the most: the business first, because
    recording it answers every asset at once, then the assets. A CA works down
    the list.
    """
    # NO ADDITION, NO QUESTION. §32(1)(iia) is 20% of the ACTUAL COST of an
    # addition, so a year with none claims nothing whatever the business is and
    # naming the unrecorded fact would be a permanent false alarm on every
    # client who bought no plant — which is how a real gap comes to be ignored.
    #
    # The same rule `section_32_service` applies to an unclassified asset
    # ("only worth naming if it would have MATTERED this year"), and the reason
    # this is a gate rather than a shorter sentence.
    if not additions:
        return Eligibility(reaches_the_assessee=False)

    # EVERY ADDITION ANSWERED "NO", NO QUESTION EITHER (POST-A-891): whatever the business is, none of them claims. An answer that was
    # reported as a gap could never be given, so a manufacturer taxed under §115BAA had no way to complete the year.
    if all(flag is False for _, flag in additions):
        return Eligibility(reaches_the_assessee=bool(section_32_1_iia_business), caveats=(NONE_IS_CLAIMED,))

    who = assessee_is_within_the_section(section_32_1_iia_business)
    if not who.reaches_the_assessee:
        return who

    gaps: list = []
    unmarked = [label for label, flag in additions if flag is None]
    marked = [label for label, flag in additions if flag is True]
    if additions and not marked:
        gaps.append(NO_ASSET_IS_MARKED)
    elif unmarked:
        gaps.append(f"{len(unmarked)} " + SOME_ASSETS_UNMARKED
                    + " " + ", ".join(sorted(unmarked)[:10])
                    + ("…" if len(unmarked) > 10 else ""))
    return Eligibility(reaches_the_assessee=True, gaps=tuple(gaps),
                       caveats=who.caveats)
