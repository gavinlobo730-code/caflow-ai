"""A firm's, an LLP's, a company's and a co-operative society's capital gains are charged at their own rates (POST-A-962), and a company registered as a
charity on what its exemption leaves (POST-A-961).

WHAT WAS WRONG
    `ITREngine._compute_entity` refused a capital gain in words, so a CA with a firm that sold its shares or its building worked the tax outside. Sections
    111A, 112 and 112A charge "an assessee", any assessee. The same branch kept no heads, so the ITR-5 and ITR-6 boxes for them, which are mapped, showed
    nothing. A company on section 115BAB was charged 15% on everything, though its provisos tax what it did not manufacture at 22%. And a company registered
    under section 12AB was computed as an ordinary one, with nowhere to put what sections 11 and 12 leave.

WHAT IS ASSERTED
    Every figure is worked by hand in rupees from the stored texts, and the words each rule turns on are held to them at the end.

NEGATIVE CONTROL
    Against the previous code every gain here is refused and the two new request fields do not exist.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from domain.income_tax.itr_engine import Donation80G, ITRComputeRequest, itr_engine
from domain.income_tax.itr_json import build_itr_payload, itr_field_placements

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"
L = 1_00_000_00
#: 10 lakh on shares (20%), 5 lakh on shares held long (12.5% above Rs 1.25 lakh) and 20 lakh on a building (12.5%): 2,00,000 + 46,875 + 2,50,000.
GAINS = {"capital_gains_stcg_paise": 10 * L, "capital_gains_ltcg_paise": 5 * L, "capital_gains_ltcg_other_paise": 20 * L}
ON_GAINS = 4_96_875_00


def tax(**over):
    got = itr_engine.compute(ITRComputeRequest(**{"fy": "2025-26", **over}))
    assert not got.validation_errors, got.validation_errors
    return got


@pytest.mark.parametrize("who, ordinary, surcharge_percent", [
    ({"assessee_kind": "firm"}, 15_00_000, 0),
    ({"assessee_kind": "llp"}, 15_00_000, 0),
    ({"assessee_kind": "domestic_company"}, 15_00_000, 0),
    ({"assessee_kind": "domestic_company", "turnover_in_reference_year_paise": 1}, 12_50_000, 0),
    ({"assessee_kind": "domestic_company", "company_regime": "115BAA"}, 11_00_000, 10),
    ({"assessee_kind": "domestic_company", "company_regime": "115BAB"}, 7_50_000, 10),
    ({"assessee_kind": "cooperative_society"}, 14_97_000, 0),
    ({"assessee_kind": "cooperative_society", "society_regime": "115BAD"}, 11_00_000, 10),
    ({"assessee_kind": "cooperative_society", "society_regime": "115BAE"}, 7_50_000, 10),
])
@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
def test_the_entitys_rate_is_on_the_balance_and_each_gain_bears_its_own(who, ordinary, surcharge_percent, fy):
    """Rs 50 lakh of business income beside the three gains, Rs 85 lakh in all."""
    got = tax(business_income_paise=50 * L, fy=fy, **who, **GAINS)
    assert got.taxable_income_paise == 85 * L and got.capital_gains_tax_paise == ON_GAINS
    assert got.tax_before_cess_paise == ordinary * 100 + ON_GAINS
    assert got.surcharge_paise == got.tax_before_cess_paise * surcharge_percent // 100
    assert got.total_tax_paise == (got.tax_before_cess_paise + got.surcharge_paise) * 104 // 100


def test_the_surcharge_steps_are_the_entitys_own_and_are_measured_on_the_whole():
    """Rs 2 crore, half of it a building's gain: 30 lakh + 12.5 lakh, and a firm's 12%."""
    got = tax(assessee_kind="firm", business_income_paise=100 * L, capital_gains_ltcg_other_paise=100 * L)
    assert got.surcharge_paise == 42_50_000_00 * 12 // 100


def test_just_above_the_step_what_every_reading_gives_is_applied_and_the_rest_is_said():
    """Rs 1.02 crore, 50 lakh of it a gain at 20%: tax 25.60 lakh, 12% of it Rs 3,07,200, limited to the Rs 2 lakh above the crore. If that Rs 2 lakh is the
    income at 30%, the tax at the crore is Rs 60,000 lower, and so is the limit."""
    got = tax(assessee_kind="firm", business_income_paise=52 * L, capital_gains_stcg_paise=50 * L)
    assert got.tax_before_cess_paise == 25_60_000_00 and got.surcharge_paise == 2 * L
    assert any("₹60,000" in w and "capital gains" in w for w in got.warnings)


def test_without_a_gain_nothing_changed():
    got = tax(assessee_kind="firm", business_income_paise=102 * L)
    assert got.surcharge_paise == 1_40_000_00 and got.capital_gains_tax_paise == 0 and not any("does not say which" in w for w in got.warnings)


def test_a_year_with_two_rates_asks_on_which_side_of_the_day_a_gain_arose():
    refused = itr_engine.compute(ITRComputeRequest(fy="2024-25", assessee_kind="firm", capital_gains_stcg_paise=10 * L))
    assert "23 July 2024" in refused.validation_errors[0] and refused.total_tax_paise == 0
    got = tax(fy="2024-25", assessee_kind="firm", capital_gains_stcg_paise=10 * L, capital_gains_before_split={"stcg": 4 * L, "ltcg": 0, "ltcg_other": 0})
    assert got.tax_before_cess_paise == 4 * L * 15 // 100 + 6 * L * 20 // 100


def test_no_exemption_limit_is_set_against_a_societys_gain_and_no_deduction_comes_off_one():
    given = Donation80G(description="A fund", amount_paise=2 * L, deduction_pct=100, subject_to_qualifying_limit=False, paid_in_cash=False)
    got = tax(assessee_kind="cooperative_society", capital_gains_stcg_paise=10 * L, donations_80g=[given], deduction_80p_paise=3 * L)
    assert got.taxable_income_paise == 10 * L and got.deductions_not_used_paise == got.total_deductions_paise and got.basic_exemption_absorbed_paise == 0


def test_losses_reach_a_gain_as_they_do_on_a_persons_return():
    old = {"loss_type": "capital_long_term", "assessment_year": "2024-25", "amount_paise": 8 * L}
    got = tax(assessee_kind="domestic_company", capital_gains_ltcg_other_paise=20 * L, brought_forward_losses=[old])
    assert got.tax_before_cess_paise == 12 * L * 125 // 1000 and got.income_heads_paise["capital_gains_long_term"] == 20 * L
    assert any("Section 79" in w for w in got.warnings)
    lost = tax(assessee_kind="firm", business_income_paise=10 * L, capital_gains_stcg_paise=-2 * L)
    assert lost.taxable_income_paise == 10 * L and any("Short-term capital loss" in w for w in lost.warnings)


def test_the_minimum_tax_is_compared_with_the_tax_on_the_gains_too():
    """15% of Rs 60 lakh is 9,00,000; the ordinary tax is 30% of 10 lakh and 20% of 35 lakh, 10,00,000."""
    got = tax(assessee_kind="domestic_company", business_income_paise=10 * L, capital_gains_stcg_paise=35 * L, book_profit_paise=60 * L)
    assert got.tax_before_cess_paise == 10 * L and not got.minimum_tax_applied


def test_what_a_new_manufacturing_company_did_not_make_is_at_twenty_two_per_cent():
    facts = dict(assessee_kind="domestic_company", company_regime="115BAB", business_income_paise=40 * L, other_income_paise=10 * L)
    told, silent = tax(**facts, company_other_income_paise=10 * L), tax(**facts)
    assert told.tax_before_cess_paise == 6 * L + 2_20_000_00 and silent.tax_before_cess_paise == 7_50_000_00
    assert any("22%" in w for w in silent.entity_workings)


@pytest.mark.parametrize("form", ["ITR-5", "ITR-6", "ITR-7"])
def test_the_heads_reach_the_entitys_return(form):
    got = tax(assessee_kind="firm", business_income_paise=50 * L, **GAINS)
    rows = {r["key"]: r for r in itr_field_placements(build_itr_payload(form=form, assessment_year="2026-27", income_heads_paise=got.income_heads_paise))}
    assert rows["capital_gains_total"]["amount_rupees"] == 35_00_000 and rows["business_income"]["amount_rupees"] == 50_00_000


# ── A company registered as a charity ────────────────────────────────────────

CHARITY = dict(assessee_kind="domestic_company", company_is_registered_charity=True, trust_income_paise=10 * L, specified_income_115bbi_paise=4 * L,
               anonymous_donations_115bbc_paise=1 * L, turnover_in_reference_year_paise=1)


def test_what_the_exemption_leaves_is_at_the_companys_rate_and_the_rest_at_thirty_per_cent():
    """25% of 10 lakh and 30% of 5 lakh. As an association of persons the 10 lakh would bear Rs 40,000 in the new regime: 1,90,000 with the 30%, 1,97,600."""
    got = tax(**CHARITY)
    assert got.taxable_income_paise == 15 * L and got.tax_before_cess_paise == 4_00_000_00 and got.tax_at_30_paise == 1_50_000_00
    assert any("₹1,97,600" in w and "Section 164(2)" in w for w in got.warnings)


def test_the_2025_act_says_whose_rate_it_is_so_nothing_is_left_open():
    assert not any("164(2)" in w for w in tax(fy="2026-27", **CHARITY).warnings)


def test_its_chosen_rate_and_its_flat_surcharge_are_on_all_of_it():
    got = tax(**{**CHARITY, "company_regime": "115BAA"})
    assert got.tax_before_cess_paise == 2_20_000_00 + 1_50_000_00 and got.surcharge_paise == 37_000_00


@pytest.mark.parametrize("who", [{"company_is_registered_charity": False}, {"assessee_kind": "firm"}])
def test_nobody_else_is_charged_on_a_charitys_figures(who):
    assert tax(**{**CHARITY, **who}).total_tax_paise == 0


def test_the_door_takes_both():
    import main
    from core.auth import get_current_user
    main.app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "is_active": True}
    try:
        def ask(**body):
            return TestClient(main.app).post("/api/income-tax/compute", json={"fy": "2025-26", "entity_type": "Private Limited", **body}).json()["data"]
        new = ask(company_regime="115BAB", business_income_paise=40 * L, other_income_paise=10 * L, company_other_income_paise=10 * L, **GAINS)
        charity = ask(company_regime="normal", **{k: v for k, v in CHARITY.items() if k != "assessee_kind"})
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
    assert new["tax"]["tax_before_cess_paise"] == 8_20_000_00 + ON_GAINS and new["capital_gains"]["tax_paise"] == ON_GAINS
    assert charity["trust"]["tax_at_30_paise"] == 1_50_000_00 and charity["tax"]["tax_before_cess_paise"] == 4_00_000_00


@pytest.mark.parametrize("file, words", [
    ("ita-1961", "(ii) the amount of income-tax payable on the balance amount of the total income as if such balance amount were the total income of the assessee"),
    ("ita-1961", "(b) in the case of a domestic company,—"),
    ("ita-1961", "the deduction under Chapter VI-A shall be allowed from the gross total income as reduced by such capital gains"),
    ("ita-1961", "Notwithstanding anything contained in this Act but subject to the provisions of this Chapter, other than those mentioned under section 115BA and section 115BAB"),
    ("ita-1961", "such income shall be taxed at the rate of twenty-two per cent and no deduction or allowance in respect of any expenditure or allowance shall be allowed"),
    ("ita-1961", "being short term capital gains derived from transfer of a capital asset on which no depreciation is allowable under the Act shall be computed at the rate of twenty-two per cent"),
    ("finance-act-2025", "or the provisions of section 111A or section 112 or section 112A of the Income-tax Act, shall, in the case of every firm, having a total income exceeding one crore rupees"),
    ("finance-act-2025", "section 115BAA or section 115BAB of the Income-tax Act, the income-tax computed under this sub-section shall be increased by a surcharge"),
    ("income-tax-act-2025", "(b) at the rate applicable on taxable regular income and any residual income for such tax year under other provisions of this Act"),
    ("itr-3-ay2026-27", "Total (12a + 12b)[limited upto (10-11)]"),
    ("income-tax-act-2025", "(c) a company registered under section 8 of the Companies Act, 2013"),
])
def test_the_stored_text_says_it(file, words):
    text = " ".join(p.read_text(encoding="utf-8") for p in sorted(SOURCES.glob(f"{file}*.txt")))
    assert words in re.sub(r"\s+", " ", text)
