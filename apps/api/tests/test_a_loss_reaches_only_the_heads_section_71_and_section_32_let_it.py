"""WHICH INCOME A LOSS REDUCES: the year's own (s.71), and the two carried forward with no limit of time (s.32(2), s.73A).

Read in the stored Income-tax Act 1961. The engine added the heads up, so a business loss cut the salary, which s.71(2A) forbids; a firm's or a
company's brought-forward loss was dropped without a word; and unabsorbed depreciation could not be recorded at all (POST-A-074, 23-12-2026).
"""
from __future__ import annotations

import pytest

from domain.income_tax.current_year_set_off import set_off_current_year
from domain.income_tax.itr_engine import ITRComputeRequest, itr_engine

FY = "2025-26"


def rs(n: int) -> int:
    return n * 100


def run(**kw):
    return itr_engine.compute(ITRComputeRequest(**{"fy": FY, "use_new_regime": False, **kw}))


def loss(kind: str, amount: int, ay: str = "2023-24") -> dict:
    return {"loss_type": kind, "amount_paise": rs(amount), "assessment_year": ay}


# ── the year's own loss ──────────────────────────────────────────────────────

def test_a_business_loss_does_not_reduce_the_salary():
    r = run(gross_salary_paise=rs(20_00_000), business_income_paise=-rs(5_00_000))
    without = run(gross_salary_paise=rs(20_00_000))
    assert r.gross_total_income_paise == without.gross_total_income_paise
    assert r.total_tax_paise == without.total_tax_paise
    assert any("71(2A)" in w for w in r.warnings), "and the CA is told where the loss went"


def test_a_business_loss_reduces_house_property_and_other_sources():
    r = run(gross_salary_paise=rs(20_00_000), business_income_paise=-rs(5_00_000), other_income_paise=rs(3_00_000),
            house_property_income_paise=rs(1_00_000))
    assert r.current_year_set_off_paise == rs(4_00_000)
    line = r.current_year_set_off[0]
    assert line["left_paise"] == rs(1_00_000)
    assert {a["head"]: a["amount_paise"] for a in line["against"]} == {"house property": rs(1_00_000), "other sources": rs(3_00_000)}


def test_a_house_property_loss_spends_the_salary_first_so_the_business_loss_keeps_what_it_can_reach():
    """The Act names no order. This one wastes nothing: taking the house loss off other sources would leave the business loss nowhere to go."""
    r = run(gross_salary_paise=rs(20_00_000), house_property_income_paise=-rs(2_00_000), business_income_paise=-rs(3_00_000),
            other_income_paise=rs(3_00_000))
    assert r.current_year_set_off_paise == rs(5_00_000)
    assert all(ln["left_paise"] == 0 for ln in r.current_year_set_off)


def test_a_house_property_loss_is_held_to_two_lakh_in_the_old_regime_and_to_nothing_in_the_new():
    old = run(gross_salary_paise=rs(20_00_000), house_property_income_paise=-rs(3_50_000))
    new = run(gross_salary_paise=rs(20_00_000), house_property_income_paise=-rs(3_50_000), use_new_regime=True)
    assert (old.current_year_set_off_paise, new.current_year_set_off_paise) == (rs(2_00_000), 0)


def test_a_loss_goes_against_a_capital_gain_only_as_far_as_the_ca_says():
    """s.71(2) says "may", and each gain has a rate of its own, so which one is spent changes the tax."""
    facts = dict(business_income_paise=-rs(5_00_000), capital_gains_stcg_paise=rs(4_00_000), capital_gains_ltcg_paise=rs(6_00_000))
    silent, said = run(**facts), run(**facts, losses_against_gains={"stcg": rs(3_00_000)})
    assert silent.current_year_set_off_paise == 0
    assert any("say how much goes against which gain" in w for w in silent.warnings)
    assert said.current_year_set_off_paise == rs(3_00_000)
    assert said.gross_total_income_paise == rs(7_00_000)


def test_a_capital_loss_reduces_nothing_but_a_gain():
    r = run(gross_salary_paise=rs(10_00_000), capital_gains_stcg_paise=-rs(4_00_000))
    assert r.gross_total_income_paise == run(gross_salary_paise=rs(10_00_000)).gross_total_income_paise


def test_every_rupee_of_a_loss_is_placed_or_left():
    out = set_off_current_year(salary_paise=rs(1), house_property_paise=-rs(7), business_paise=-rs(11), other_sources_paise=rs(5),
                               house_property_cap_paise=rs(6), stcg_paise=rs(3), allowed_against_gains={"stcg": rs(2)})
    for ln in out.lines:
        assert ln.loss_paise == sum(n for _, n in ln.against) + ln.left_paise
    assert all(v >= 0 for v in out.heads.values())


# ── unabsorbed depreciation ──────────────────────────────────────────────────

def test_unabsorbed_depreciation_comes_after_the_business_loss_and_reaches_the_other_heads_but_not_salary():
    r = run(gross_salary_paise=rs(9_00_000), business_income_paise=rs(4_00_000), other_income_paise=rs(2_00_000),
            brought_forward_losses=[loss("unabsorbed_depreciation", 8_00_000, "2010-11"), loss("business", 3_00_000)])
    by = {ln["loss_type"]: ln for ln in r.brought_forward_set_off}
    assert by["business"]["set_off_paise"] == rs(3_00_000), "section 72(2): the business loss first"
    assert by["unabsorbed_depreciation"]["set_off_paise"] == rs(1_00_000 + 2_00_000)
    assert by["unabsorbed_depreciation"]["carried_forward_paise"] == rs(5_00_000)


def test_depreciation_of_any_age_is_still_there():
    r = run(business_income_paise=rs(4_00_000), brought_forward_losses=[loss("unabsorbed_depreciation", 1_00_000, "1999-00")])
    assert r.brought_forward_set_off_paise == rs(1_00_000)


def test_a_presumptive_income_has_taken_its_depreciation_already():
    r = run(business_income_paise=rs(4_00_000), presumptive_income_paise=rs(4_00_000),
            brought_forward_losses=[loss("unabsorbed_depreciation", 1_00_000)])
    assert r.brought_forward_set_off_paise == 0
    assert any("44AD" in reason for ln in r.brought_forward_set_off for reason in ln["reasons"])


def test_a_specified_business_loss_waits_for_a_specified_business():
    r = run(business_income_paise=rs(4_00_000), brought_forward_losses=[loss("specified_business", 1_00_000)])
    assert r.brought_forward_set_off_paise == 0
    assert r.brought_forward_set_off[0]["carried_forward_paise"] == rs(1_00_000)


@pytest.mark.parametrize("regime,section", [({"use_new_regime": True}, "115BAC(2)(ii)(a)"),
                                            ({"assessee_kind": "domestic_company", "company_regime": "115BAA"}, "115BAA(2)(ii)")])
def test_a_concessional_regime_says_it_bars_part_of_a_loss(regime, section):
    r = run(business_income_paise=rs(9_00_000), brought_forward_losses=[loss("business", 1_00_000)], **regime)
    assert r.brought_forward_set_off_paise == rs(1_00_000)
    assert any(section in w for w in r.warnings)


def test_section_115bab_bars_only_a_loss_taken_over_in_an_amalgamation():
    r = run(business_income_paise=rs(9_00_000), brought_forward_losses=[loss("business", 1_00_000)],
            assessee_kind="domestic_company", company_regime="115BAB")
    assert not any("does not set off" in w for w in r.warnings)


# ── a firm and a company ─────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["firm", "domestic_company"])
def test_a_firm_and_a_company_use_their_brought_forward_loss(kind):
    plain = run(business_income_paise=rs(50_00_000), assessee_kind=kind)
    r = run(business_income_paise=rs(50_00_000), assessee_kind=kind, brought_forward_losses=[loss("business", 20_00_000)])
    assert r.brought_forward_set_off_paise == rs(20_00_000)
    assert r.total_tax_paise < plain.total_tax_paise
    assert any(("Section 78" if kind == "firm" else "Section 79") in w for w in r.warnings)


def test_what_the_keying_sheet_prints_adds_up_to_gross_total_income():
    r = run(gross_salary_paise=rs(9_00_000), house_property_income_paise=-rs(1_00_000), business_income_paise=rs(5_00_000),
            other_income_paise=rs(50_000), brought_forward_losses=[loss("business", 2_00_000)])
    h = r.income_heads_paise
    heads = h["salary"] + h["house_property"] + h["business_income"] + h["capital_gains_total"] + h["other_sources"]
    assert h["house_property"] == 0, "the form asks for nil where a head is a loss"
    assert heads - h["current_year_set_off"] - h["brought_forward_set_off"] == r.gross_total_income_paise
