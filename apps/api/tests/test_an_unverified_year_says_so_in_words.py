"""TDS-INCOME-TAX-19 — an unverified year is loud in every computation response.

`_stamp_rate_provenance` wrote a sentence only when the requested FY differed
from the year whose rates were used. FY 2026-27 is held in the registry as an
unverified copy of FY 2025-26, so the engine answered `rates_verified: False`
with `warnings: []` — and a CA reading the words rather than the flag saw
nothing. The same gap is asserted closed on the TDS side (`fy_rate_gap`).

FY 2026-27 was verified on 05-12-2026 (POST-A-626), so the income-tax cases
here put it back as an unverified copy of FY 2025-26 (`tests/_an_unverified_year`)
rather than wait for next April to find out whether the warning still works.
"""

import pytest

from domain.income_tax import statutory_rates as sr
from domain.income_tax.itr_engine import ITREngine, ITRComputeRequest
from domain.tds import section_rates as tds
from tests._an_unverified_year import an_unverified_2026_27


@pytest.fixture(autouse=True)
def _premise(monkeypatch):
    an_unverified_2026_27(monkeypatch)


def _compute(fy, **over):
    return ITREngine().compute(ITRComputeRequest(
        fy=fy, gross_salary_paise=15_00_000_00, **over))


# ── the premise: the registry really does hold an unverified year ────────────

def test_the_registry_holds_a_year_that_is_unverified():
    """Guard. If no such year existed the cases below would be vacuous."""
    unverified = [fy for fy, r in sr.RATES_BY_FY.items() if not r.verified]
    assert unverified, "no unverified year in the registry — these tests prove nothing"
    assert sr.LATEST_VERIFIED_FY not in unverified


# ── the income-tax engine ────────────────────────────────────────────────────

def test_a_held_but_unverified_year_carries_a_warning_naming_it():
    for fy in [fy for fy, r in sr.RATES_BY_FY.items() if not r.verified]:
        r = _compute(fy)
        assert r.rates_verified is False
        assert r.warnings, f"FY {fy}: rates_verified is False and warnings is empty"
        joined = " ".join(r.warnings)
        assert f"FY {fy}" in joined
        assert sr.LATEST_VERIFIED_FY in joined, "it must say which year the figures came from"


def test_the_verified_year_carries_no_provenance_warning():
    r = _compute(sr.LATEST_VERIFIED_FY)
    assert r.rates_verified is True
    assert not [w for w in r.warnings if "carried forward" in w or "No rates are held" in w]


def test_a_year_the_registry_does_not_hold_still_gets_its_own_sentence():
    """A DIFFERENT sentence: a year worked at the year before's rates until its Act is in force and a carry-forward are different problems."""
    r = _compute("2027-28")
    assert r.rates_verified is False
    assert any("The Finance Act for FY 2027-28 is not held here" in w for w in r.warnings)
    assert not any("carried forward" in w for w in r.warnings)


def test_the_two_unverified_sentences_are_not_interchangeable():
    held = " ".join(_compute("2026-27").warnings)
    missing = " ".join(_compute("2027-28").warnings)
    assert held != missing
    assert "carried forward" in held
    assert "is not final" in missing


def test_an_entity_computation_says_it_too():
    """The firm / LLP / company branch stamps through the same function."""
    r = ITREngine().compute(ITRComputeRequest(
        fy="2026-27", assessee_kind="firm", business_income_paise=50_00_000_00))
    assert r.rates_verified is False
    assert any("FY 2026-27" in w for w in r.warnings)


# ── the TDS registry already has the sentence; hold it ───────────────────────

def test_tds_names_an_unverified_year_and_is_silent_on_the_verified_one(monkeypatch):
    from tests._an_unverified_year import an_unverified_tds_2026_27
    an_unverified_tds_2026_27(monkeypatch)
    assert tds.fy_rate_gap("2026-27") is not None
    assert "FY 2026-27" in tds.fy_rate_gap("2026-27")
    assert tds.fy_rate_gap(tds.LATEST_VERIFIED_TDS_FY) is None


def test_tds_tells_a_substituted_year_apart_from_a_carried_forward_one(monkeypatch):
    from tests._an_unverified_year import an_unverified_tds_2026_27
    an_unverified_tds_2026_27(monkeypatch)
    assert tds.fy_rate_gap("2019-20") != tds.fy_rate_gap("2026-27")
