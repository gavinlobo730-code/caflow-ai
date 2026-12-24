"""Sentences about income tax that were read against the stored Acts and corrected (POST-A-732, the income-tax pass).

Each test names the text and then the sentence, so a later edit that brings the old wording back fails beside the words that settle it.
"""
import re
from datetime import date
from pathlib import Path

import pytest

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def text(pattern: str) -> str:
    return re.sub(r"\s+", " ", " ".join(p.read_text(encoding="utf-8") for p in sorted(SOURCES.glob(pattern))))


@pytest.fixture(scope="module")
def act_61() -> str:
    return text("ita-1961-pages-0*.txt")


@pytest.fixture(scope="module")
def rules_62() -> str:
    return text("income-tax-rules-1962-part-*.txt")


@pytest.fixture(scope="module")
def rules_26() -> str:
    return text("income-tax-rules-2026-pages-*.txt")


# ── Chapter VI-A ─────────────────────────────────────────────────────────────

def _line(section, **claims):
    from domain.income_tax import chapter_vi_a as c
    return next(l for l in c.compute(c.ChapterVIAClaims(**claims)).lines if l.section == section)


def test_the_eight_years_of_80e_run_from_the_first_interest_and_not_the_first_repayment(act_61):
    assert "in which the assessee starts paying the interest on the loan" in act_61
    basis = _line("80E", education_loan_interest_paise=60_000_00, education_loan_year=2).basis
    assert "interest was first paid" in basis and "repayment began" not in basis


@pytest.mark.parametrize("section,sanctioned,must_say,quote", [
    ("80EE", date(2016, 8, 1), ["₹35 lakh", "₹50 lakh", "owned no"], "the value of residential house property does not exceed fifty lakh rupees"),
    ("80EEA", date(2020, 8, 1), ["stamp duty value", "₹45 lakh", "owned no"], "the stamp duty value of residential house property does not exceed forty-five lakh rupees"),
])
def test_the_housing_loan_answer_names_the_conditions_no_record_holds(act_61, section, sanctioned, must_say, quote):
    assert quote in act_61
    said = " ".join(_line(section, housing_loan_extra_interest_paise=40_000_00, housing_loan_sanctioned_on=sanctioned).caveats)
    for w in must_say:
        assert w in said


def test_form_10ia_is_for_three_disabilities_and_both_years_forms_are_named(rules_62, rules_26):
    assert "in Form No. 10-IA, where the person with disability or severe disability is suffering from autism, cerebral palsy or multiple disability" in rules_62
    assert "such as autism, cerebral palsy, or multiple disability, in Form No. 30" in rules_26
    assert "the assessee shall file declaration in Form No. 31" in rules_26
    from domain.income_tax import chapter_vi_a as c
    assert "Form 10-IA (Form 30 from tax year 2026-27) for autism, cerebral palsy or multiple disability" in c.FORM_10IA
    assert "Form 10BA declaration (Form 31 from tax year 2026-27)" in c.FORM_10BA


def test_rent_paid_names_the_second_house_that_shuts_it_out(act_61):
    assert "owned by the assessee at any other place, being accommodation in the occupation of the assessee" in act_61
    from domain.income_tax import chapter_vi_a as c
    assert "owns one elsewhere that is taxed as self-occupied" in c.FORM_10BA


def test_the_donation_limit_is_on_the_donees_80g_4_names(act_61):
    """s.80G(1)(i) lists (2)(a)(vii) and (2)(c) too, and s.80G(4) limits both, so "listed in s.80G(1)(i)" was the wrong test."""
    assert "in sub-clause (vii) of clause (a) or in clause (c) or in clause (d) thereof" in act_61
    assert "sub-clauses (iv), (v), (vi), (via) and (vii) of clause (a) and in clauses (b) and (c) of sub-section (2) exceeds ten per cent" in act_61
    from domain.income_tax.itr_engine import Donation80G, compute_80g_deduction
    _, warnings = compute_80g_deduction([Donation80G(description="x", amount_paise=5_00_000_00, deduction_pct=50, paid_in_cash=False)], 10_00_000_00)
    said = " ".join(warnings)
    assert "only for the donees Section 80G(4) names" in said and "80G(1)(i)" not in said


# ── Who is charged, and how ──────────────────────────────────────────────────

def test_the_minimum_tax_reaches_a_firm_only_where_it_claimed_a_deduction(act_61):
    assert "The provisions of this Chapter shall apply to a person who has claimed any deduction under" in act_61
    from domain.income_tax.minimum_tax import compute_amt
    r = compute_amt(assessee="individual", adjusted_total_income_paise=50_00_000_00, claimed_specified_deduction=True,
                              fy="2025-26", regime="new")
    said = " ".join(r.reasons)
    assert "whatever they do" not in said and "AMT applies to one that claims a deduction under §10AA" in said


def test_a_charitable_trusts_taxed_income_is_an_associations_and_not_always_at_the_maximum_rate(act_61):
    assert "as if the relevant income not so exempt were the income of an association of persons" in act_61
    assert "by virtue of the provisions contained in clause (c) or clause (d) of sub-section (1) of section 13" in act_61
    from domain.income_tax.assessee import assessee_kind_for_entity_type
    _, said = assessee_kind_for_entity_type("Trust")
    assert "as an association of persons, or at the maximum marginal rate where §13(1)(c) or (d)" in said


@pytest.mark.parametrize("fy,words", [("2025-26", "§139(4)"), ("2026-27", "s.263(1)")])
def test_a_salaried_client_is_told_the_old_regime_goes_with_a_return_in_time(act_61, fy, words):
    assert "along with the return of income to be furnished under sub-section (1) of section 139 for such assessment year" in act_61
    from domain.income_tax.regime_election import evaluate_election
    r = evaluate_election(financial_year_end=int(fy[:4]) + 1, wants_old_regime=True, has_business_income=False)
    said = " ".join(r.reasons)
    assert "furnished by its due date" in said and words in said


# ── the services and the routes (area 5, 25-12-2026) ────────────────────────────

def test_the_loss_carried_to_the_following_year_is_cited_to_all_four_sections_of_the_2025_act():
    """The 1961 Act's four (71B, 72, 73 and 74: house property, business, speculation, capital gains) are the 2025 Act's 110 to 113;
    the sentence stopped at 112 and so left the speculation loss, section 113, without its place."""
    act_25 = text("income-tax-act-2025.txt")
    for section, head in (("110", "Income from"), ("112", "Profits and"), ("113", "Any loss, computed in respect of a speculation business")):
        assert re.search(rf"\b{section}\. ?\(1\) (Where for any tax year, loss computed under the head “{head}|{head})", act_25), section
    assert "111.(1)(a) Where for any tax year, loss computed under the head “Capital" in act_25
    assert act_25.count("shall be carried forward to the following tax year") >= 4
    from domain.income_tax.loss_utilisation import OutsideTheRecordsYears
    from services.bf_loss_service import _outside_sentence
    said = _outside_sentence("2026-27", OutsideTheRecordsYears("2027-28", None, True, own_year=True))
    assert "sections 71B, 72, 73 and 74; sections 110 to 113 of the 2025 Act" in said
