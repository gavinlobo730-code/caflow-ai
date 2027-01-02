"""
A section that charges two limbs at two rates must not price one silently.

WHAT WAS WRONG
    s.194I charges rent of PLANT, MACHINERY OR EQUIPMENT at a lower rate than
    rent of land, building, furniture or fittings. s.194J charges fees for
    TECHNICAL services at a lower rate than professional fees. The registry
    held ONE rate for each section — the higher one — so every plant rental and
    every technical engagement withheld at the professional/land rate and said
    nothing about it.

WHY THE FIRST FIX WAS A NAMED GAP AND NOT A RATE
    Two refusals stood here, and the second is the one that changed my mind
    mid-change at the time.

    1. THE CONCESSIONAL RATE WAS NOT HELD (RESOLVED 25-09-2026, see below).
       This repository contradicted itself on s.194-I(a) —
       routers/assistant.py said 2%, domain/banking/matcher.py said 5% — and
       matcher's neighbouring s.194H figure of 5% is provably a Finance Act
       behind, which is what a wrong-and-confident rate looks like. s.194J's
       technical rate was stated consistently but only as prose, never as a
       registry number carrying the `verified` flag.

    2. A SPLIT KEY WOULD PUT AN INVENTED CODE ON A STATUTORY RETURN
       (RESOLVED). The first attempt added "194I(A)" / "194J(BA)" keys. Those
       land on the 26Q deductee row as the section code the FVU reads, and the
       clause labels cannot be confirmed here either — so the fix for an
       over-deduction would have been a wrong code in a filed return. Backed
       out, then reinstated once the ITD's own ITR-6 schema in this repository
       gave the labels a primary source (TDS-22, `194I(A)`/`194I(B)`/
       `194J(A)`/`194J(B)`).

    So the withholding stayed at the higher rate, which OVER-deducts, and the
    reason was said on the bill. Over-deducting is the recoverable direction —
    the excess is the payee's to reclaim — while under-deducting disallows
    30% of the expenditure under s.40(a)(ia).

THE RATE IS NOW CONFIRMED (25-09-2026)
    The bare text of both sections, read directly from incometaxindia.gov.in
    (Income-tax Act, 1961) — a `[P]`-graded primary source, not a search-engine
    summary — states 194-I(a) at 2% and 194J's technical-services limb at 2%,
    against the parent's 10% for the other limb of each. `194I(A)` and
    `194J(A)` carry that rate now and no `rate_gap`; only the BARE sections
    (194I, 194J, no clause recorded) still warn, because they cannot tell
    which clause a payment is and default to the higher rate — the warning's
    job changed from "the rate is unknown" to "record the clause to get it".

WHAT SHIPPED FOR THE SPLIT THAT DOES NOT EXIST YET
    parent_of() and TDSSectionRule.parent_section, plus the two call sites that
    would silently break the day somebody adds a limb key: the FY-aggregate
    query in routers/purchase_bills.py and the challan match in
    services/tds_return_service.py, both of which used to compare the section
    STRING. They are no-ops today and are tested against a synthetic rule, so
    the data change that adds a limb is safe rather than a second bug.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.tds.section_rates import (TDSSectionRule, parent_of, rate_gap_for,
                                      tds_rates_for)
from domain.tds.tds_computer import TDSComputer
from tests import stores

FYS = ("2025-26", "2026-27")
TWO_LIMB_SECTIONS = ("194I", "194J")

#: Every clause key in the registry, and the section it belongs to. All four
#: are now complete — the (a) limbs carry their own confirmed 2% (TDS-22) and
#: the (b) limbs carry the rate the parent already holds — so NONE of them
#: carries a `rate_gap` any more. Only the bare parent sections do.
ORDINARY_LIMBS = {
    "194I(A)": "194I", "194I(B)": "194I",
    "194J(A)": "194J", "194J(B)": "194J",
    # §194J(1)(ba), a director's fee (POST-A-722): a clause of §194J with no threshold of its own and no rate gap.
    "194J(BA)": "194J",
}


# ── The gap is named, and only where it is true ─────────────────────────────

@pytest.mark.parametrize("fy", FYS)
def test_both_two_limb_sections_carry_a_gap(fy):
    for section in TWO_LIMB_SECTIONS:
        gap = rate_gap_for(section, fy)
        assert gap, f"{section} charges two limbs at two rates and must say so"
        assert "OVER-deducted" in gap, (
            "the CA must be told the DIRECTION — an over-deduction is "
            "recoverable and an under-deduction disallows the expenditure")
        assert "nothing is blocked" in gap, (
            "and that the bill still books, or this reads as a refusal")


@pytest.mark.parametrize("fy", FYS)
def test_no_other_section_claims_a_limb_it_does_not_have(fy):
    """A gap on a single-limb section would be noise on every bill, and noise
    is how a real warning stops being read. Only the bare parent sections
    carry one now (the CA has not said which limb) — every clause key,
    including the two concessional (a) limbs, is complete since TDS-22's rate
    question closed."""
    for section, rule in tds_rates_for(fy).sections.items():
        if section in TWO_LIMB_SECTIONS:
            continue
        assert rule.rate_gap is None, f"{section} should carry no limb gap"


def test_the_gap_now_names_the_confirmed_rate_for_each_limb():
    """The inverse of the old pin. A sentence naming '2%' and '10%' is now
    correct, because both figures are read directly from the bare Act text on
    incometaxindia.gov.in — no longer an unverified guess."""
    for section in TWO_LIMB_SECTIONS:
        gap = rate_gap_for(section)
        assert "2%" in gap and "10%" in gap, (
            f"{section}'s gap should state both confirmed rates so a CA "
            f"reads a number, not a shrug")


def test_a_bill_under_the_bare_section_is_asked_which_clause_and_nothing_is_withheld():
    """It was withheld at 10% with the registry's note beside the figure until POST-A-998."""
    from services.vendor_tds import resolve_resident_tds
    vendor = {"id": "v1", "pan": "AAACD1234E", "tds_applicable": True}
    for section in ("194J", "194I"):
        with pytest.raises(HTTPException) as asked:
            resolve_resident_tds(vendor, section, 1_00_000_00, "2025-06-10", "f1", stores.CURRENT, None)
        assert asked.value.status_code == 422 and f"{section}(a)" in asked.value.detail and f"{section}(b)" in asked.value.detail


def test_a_single_limb_section_says_nothing_extra():
    from services.vendor_tds import resolve_resident_tds
    vendor = {"id": "v1", "pan": "AAACD1234E", "tds_applicable": True}
    why = resolve_resident_tds(
        vendor, "194C", 5_00_000_00, "2025-06-10", "f1", stores.CURRENT, None).why
    assert "OVER-deducted" not in why


# ── The machinery for a split that has not happened yet ─────────────────────

def test_parent_of_is_the_identity_for_everything_except_the_known_limbs():
    """This test used to read "no limb key exists yet, so parent_of must change
    nothing", and it fired when the four went in — which is what it was for.
    Rewritten rather than deleted: the claim is now that these and ONLY these
    are clauses, so one added without reading the Act is still a visible act
    (the director's fee, §194J(1)(ba), was the fifth, POST-A-722)."""
    for fy in FYS:
        for section in tds_rates_for(fy).sections:
            expected = ORDINARY_LIMBS.get(section, section)
            assert parent_of(section, fy) == expected, section


def test_parent_of_answers_the_parent_for_a_limb_key(monkeypatch):
    """The mechanism, proved against a SYNTHETIC rule rather than a real one.

    The day somebody reads s.194-I(a) off the Finance Act and adds the key,
    two things must already work or the fix is a second bug: the FY aggregate
    must stay the SECTION's, and a challan the CA typed as "194I" must still
    match. Both ask parent_of. Testing that here means the data change is a
    data change.
    """
    import dataclasses
    from domain.tds import section_rates as sr

    real = tds_rates_for("2025-26")
    with_limb = dataclasses.replace(real, sections={
        **real.sections,
        "194I(A)": TDSSectionRule(50_000_00, 200, 200, parent_section="194I"),
    })
    monkeypatch.setattr(sr, "tds_rates_for", lambda fy=None: with_limb)

    assert sr.parent_of("194I(A)", "2025-26") == "194I"
    assert sr.parent_of("194I", "2025-26") == "194I"
    assert sr.parent_of("194C", "2025-26") == "194C"


def test_an_unknown_section_is_its_own_parent():
    """parent_of must never raise: it is called on whatever string a challan or
    a legacy row carries, and refusing an unknown section is
    deduction_section_refusal's job, not this one's."""
    assert parent_of("194ZZ") == "194ZZ"
    assert parent_of("") == ""
    assert parent_of("  194c  ") == "194C"


def test_a_limb_key_would_be_reachable_through_the_engines_normalisation():
    """THE MECHANICAL TRAP, pinned. resolve_tds upper-cases the section before
    looking it up, so a key written "194I(a)" is unreachable and every bill for
    that limb raises "Unknown TDS section". Whoever adds the limb must write
    the key in the case the engine normalises to.
    """
    computer = TDSComputer()
    for section in tds_rates_for("2025-26").sections:
        assert section == section.upper(), (
            f"{section!r} is not upper case, so resolve_tds cannot find it")
        # And it really does resolve, which is the property the case rule serves.
        computer.resolve_tds(section=section.lower(), taxable_paise=1_00_000_00,
                             fy="2025-26")
