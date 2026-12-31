"""Sentences about income tax that were read against the stored Acts and corrected (POST-A-732, the income-tax pass).

Each test names the text and then the sentence, so a later edit that brings the old wording back fails beside the words that settle it.
"""
import re
from datetime import date
from pathlib import Path

import pytest
from tests._split_screens import read_screen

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
    from domain.income_tax import trust_basis
    basis, _ = trust_basis.resolve(nature="charitable", in_writing=None, shares_known=None, exception=None, has_business=False, fy="2025-26")
    assert basis.basis == "slab" and basis.section == "§164(2)" and "at the rates of an association of persons" in basis.reason
    # What clause (c) or (d) of s.13(1) catches is s.115BBI's thirty per cent., "notwithstanding anything contained in any other provision of this Act".
    specified = act_61[act_61.index("115BBI. (1)"):][:3000]
    assert "notwithstanding anything contained in any other provision of this Act" in specified
    assert "calculated at the rate of thirty per cent on the aggregate of such specified income" in specified
    assert "under clause (c) of sub-section (1) of section 13" in specified and "under the provisions of clause (d) of sub-section (1) of section 13" in specified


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


# ── the income-tax screens (area 6, 25-12-2026) ────────────────────────────────

_WEB = Path(__file__).resolve().parents[3] / "apps" / "web"


def _screen(path: str) -> str:
    return re.sub(r"\s+", " ", read_screen(path))


def test_the_hra_hint_counts_dearness_allowance_only_where_the_terms_of_employment_do(act_61, rules_62):
    """Rule 2A takes its 'salary' from rule 2(h) of Part A of the Fourth Schedule, which counts dearness allowance "if the terms of
    employment so provide"; the hint said basic plus dearness allowance with no condition."""
    assert "shall have the meaning assigned to it in clause (h) of rule 2 of Part A of the Fourth Schedule" in rules_62
    assert "includes dearness allowance, if the terms of employment so provide, but excludes all other allowances and perquisites" in act_61
    page = _screen("app/clients/[id]/tax/computation/page.tsx")
    assert "Rule 2A reads 'salary' as basic pay, with dearness allowance where the terms of employment count it" in page
    assert "as basic plus dearness allowance" not in page


def test_the_unused_exemption_against_a_gain_is_a_resident_individuals_or_hufs(act_61):
    """The provisos to sections 111A(1), 112(1)(a) and 112A(2) each open "in the case of an individual or a Hindu undivided family,
    being a resident"; the screen named the individual alone, on a box a HUF's computation shows too."""
    assert act_61.count("in the case of an individual or a Hindu undivided family, being a resident, where the total income as reduced by such") >= 2
    page = _screen("app/clients/[id]/tax/computation/page.tsx")
    assert "only for a RESIDENT individual or HUF" in page


def test_the_new_regime_leaves_three_chapter_vi_a_deductions_and_the_screen_names_them(act_61):
    """Section 115BAC(2) withdraws Chapter VI-A "other than the provisions of sub-section (2) of section 80CCD or sub-section (2) of
    section 80CCH or section 80JJAA"; the screen said it leaves section 80CCD(2) and withdraws the rest."""
    assert "other than the provisions of sub-section (2) of section 80CCD or sub-section (2) of section 80CCH or section 80JJAA" in act_61
    page = _screen("app/clients/[id]/tax/computation/page.tsx")
    assert "§115BAC(2) leaves this, §80CCH(2) and §80JJAA, and withdraws the rest of Chapter VI-A" in page
    assert "withdraws the rest of Chapter VI-A and leaves this" not in page


def test_a_company_at_exactly_four_hundred_crore_has_the_lower_rate_and_the_screen_says_up_to():
    """Paragraph E of Part I of the First Schedule: the turnover "does not exceed four hundred crore rupees". The engine has always
    compared with <=; the hint said "under"."""
    assert "does not exceed four hundred crore rupees" in text("finance-act-2025.txt")
    from domain.income_tax.entity_rates import CRORE_PAISE, compute_entity_tax
    at_the_limit = compute_entity_tax(total_income_paise=10_00_000_00, entity="domestic_company", fy="2025-26",
                                      turnover_in_reference_year_paise=400 * CRORE_PAISE)
    assert at_the_limit.rate_percent == 25
    page = _screen("app/clients/[id]/tax/computation/page.tsx")
    assert "Up to ₹400 crore gives 25%" in page and "Under ₹400 crore" not in page


def test_the_reinvestment_panel_states_the_limits_the_act_gives_and_no_longer_disowns_them(act_61):
    """Sections 54, 54B, 54EC and 54F were read on 24-12-2026 (area 2); the panel still said every figure on it was written from
    knowledge. Each limit it now states is held to the Act here."""
    for words in ("within a period of one year before or two years after the date on which the transfer took place purchased",
                  "within a period of six months after the date of such transfer",
                  "are transferred and in the subsequent financial year does not exceed fifty lakh rupees",
                  "where the cost of new asset exceeds ten crore rupees, the amount exceeding ten crore rupees shall not be taken into account",
                  "within a period of two years after that date, purchased any other land"):
        assert words in act_61, words
    assert re.search(r"has within a period of three years after that date construct ?ed", act_61)
    panel = _screen("components/tax/CapitalGains.tsx")
    assert "written from knowledge" not in panel
    for said in ("₹50 lakh of bonds under s. 54EC within six months, across the year of the transfer and the next",
                 "within one year before or two years after the transfer, or built within three years",
                 "land bought within two years under s. 54B",
                 "₹10 crore as the most of a new house&apos;s cost that ss. 54 and 54F count"):
        assert said in panel, said


def test_itr_4_is_named_for_all_three_presumptive_sections(rules_62):
    """Rule 12(1)(ca): income "computed in accordance with special provisions referred to in section 44AD, section 44ADA and section
    44AE"; the card named the first two."""
    assert "special provisions referred to in section 44AD, section 44ADA and section 44AE" in rules_62
    assert 'desc: "Presumptive taxation — IT Act Sections 44AD / 44ADA / 44AE"' in _screen("app/income-tax/page.tsx")


def test_the_234c_proviso_is_said_with_all_four_incomes_it_names():
    """Clause (c) of the first proviso to section 234C(1) is business or profession income arising under that head for the first
    time. The engine has always taken it; the screen's sentence and the route's refusal named the other three."""
    s234c = re.sub(r"\s+", " ", (SOURCES / "ita-1961-s234C.txt").read_text(encoding="utf-8"))
    assert re.search(r"\(c\) income under the head .Profits and gains of business or profession. in cases where the income accrues "
                     r"or arises under the said head for the first time", s234c)
    from domain.income_tax.advance_tax_interest_engine import UNFORESEEN_KINDS
    assert "first_business_income" in UNFORESEEN_KINDS
    assert "a capital gain, winnings, a dividend or business income arising for the first time" in _screen("components/tax/UnforeseenIncomePanel.tsx")
    from pydantic import ValidationError
    from models.income_tax_requests import UnforeseenIncomeInput
    with pytest.raises(ValidationError) as refused:
        UnforeseenIncomeInput(kind="casual", arose_on="2026-01-10", tax_paise=1)
    assert "business or profession income arising under that head for the first time" in str(refused.value)
