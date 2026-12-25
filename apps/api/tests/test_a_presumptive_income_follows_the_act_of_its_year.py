"""Presumptive income, read against sections 44AD, 44ADA and 44AE and against section 58 of the 2025 Act (POST-A-732).

Three figures or answers were wrong and these tests hold them:

* the computation screen said a higher declared income "will be taken" and sent the lower deemed figure (the web half of this is
  `apps/web/scripts/the-computation-screen-sends-what-the-engine-accepts.test.ts`);
* from tax year 2026-27 no loss is allowed against a presumptive income (section 58(4)), and the engine set one off;
* a transporter who replaced a lorry, and so listed eleven, was refused although section 44AE asks what was owned at one time.
"""
import re
from pathlib import Path

import pytest

from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.income_tax.presumptive import GoodsCarriage, compute_44ad, compute_44ada, compute_44ae

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
LAKH = 1_00_000 * 100
OLD, NEW = "2025-26", "2026-27"


def text(pattern: str) -> str:
    return re.sub(r"\s+", " ", " ".join(p.read_text(encoding="utf-8") for p in sorted(SOURCES.glob(pattern))))


def compute(fy, **k):
    return ITREngine().compute(ITRComputeRequest(fy=fy, **k))


def test_the_stored_acts_say_what_the_sentences_rest_on():
    act_61 = text("ita-1961-pages-0*.txt")
    assert "an eligible assessee to whom the provisions of sub-section (4) are applicable and whose total income exceeds" in act_61
    assert "who owns not more than ten goods carriages at any time during the previous year" in act_61
    assert "an assessee may claim lower profits and gains than the profits and gains specified in sub-sections (1) and (2), if he keeps" in act_61
    act_25 = text("income-tax-act-2025.txt")
    assert ("(4) Any loss, allowance or deduction allowable under the provisions of this Act, shall not be allowed against the income "
            "computed in the manner specified in sub-section (2)") in act_25
    assert "the salary and interest paid to its partners shall be deducted from the income computed under sub-section (1)" in act_25


# ── A lower income ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("fy,section,words,absent", [
    (OLD, "44AD", ["§44AD(5)", "one of the five years before", "exceeds the exemption limit"], ["section 58"]),
    (NEW, "44AD", ["Section 58(3)", "section 58(7) and (8)"], ["§44AD(5)"]),
    (OLD, "44ADA", ["§44ADA(4)", "where total income exceeds the exemption limit"], ["section 58"]),
    (NEW, "44ADA", ["Section 58(3)", "where total income exceeds the exemption limit"], ["§44ADA(4)", "58(7)"]),
    (OLD, "44AE", ["§44AE(7)", "only with books of account and an audit"], ["exemption limit"]),
    (NEW, "44AE", ["Section 58(3)", "section 58(10)", "a CA's reading is needed"], ["§44AE(7)"]),
])
def test_a_lower_income_names_the_test_of_its_own_section_and_year(fy, section, words, absent):
    r = {"44AD": lambda: compute_44ad(turnover_paise=50 * LAKH, declared_income_paise=LAKH, fy=fy),
         "44ADA": lambda: compute_44ada(gross_receipts_paise=40 * LAKH, declared_income_paise=LAKH, fy=fy),
         "44AE": lambda: compute_44ae(vehicles=[GoodsCarriage(9_000, 12)], declared_income_paise=1000, fy=fy)}[section]()
    assert r.eligible is False and r.declared_income_paise == 0
    said = next(x for x in r.reasons if "below the presumptive figure" in x)
    for w in words:
        assert w in said
    for a in absent:
        assert a.lower() not in said.lower()


def test_the_ceiling_is_not_put_on_the_proviso_that_is_the_six_percent():
    r = compute_44ad(turnover_paise=250 * LAKH, digital_turnover_paise=250 * LAKH, fy=OLD)
    assert r.turnover_limit_paise == 300 * LAKH
    assert not any("proviso to §44AD(1)" in w for w in r.workings)


# ── Goods carriages ──────────────────────────────────────────────────────────

def test_eleven_listed_and_ten_at_one_time_is_inside_the_scheme():
    fleet = [GoodsCarriage(9_000, 12) for _ in range(9)] + [GoodsCarriage(9_000, 5), GoodsCarriage(9_000, 7)]
    asked = compute_44ae(vehicles=fleet, fy=OLD)
    assert asked.eligible is False
    assert any("at any one time" in x and "replaced" in x for x in asked.reasons)
    told = compute_44ae(vehicles=fleet, fy=OLD, most_owned_at_once=10)
    assert told.eligible is True
    assert told.declared_income_paise == 7_500 * 100 * (9 * 12 + 12)
    assert compute_44ae(vehicles=fleet, fy=OLD, most_owned_at_once=11).eligible is False


@pytest.mark.parametrize("fy,cite", [(OLD, "§40(b)"), (NEW, "section 35(e)")])
def test_a_firms_partners_salary_and_interest_is_named_when_none_was_entered(fy, cite):
    r = compute_44ae(vehicles=[GoodsCarriage(9_000, 12)], fy=fy)
    assert any("partners" in x and cite in x and "None was entered" in x for x in r.reasons)


# ── Losses against a presumptive income ──────────────────────────────────────

BUSINESS_LOSS = [{"loss_type": "business", "assessment_year": "2025-26", "amount_paise": 3 * LAKH}]


def test_a_business_loss_brought_forward_meets_a_presumptive_income_only_under_the_1961_act():
    old = compute(OLD, presumptive_income_paise=8 * LAKH, brought_forward_losses=BUSINESS_LOSS)
    assert old.gross_total_income_paise == 5 * LAKH
    new = compute(NEW, presumptive_income_paise=8 * LAKH, brought_forward_losses=BUSINESS_LOSS)
    assert new.gross_total_income_paise == 8 * LAKH
    assert new.brought_forward_set_off_paise == 0
    assert any("Section 58(4)" in w and "₹8,00,000" in w for w in new.warnings)


def test_a_house_property_loss_of_the_year_does_not_meet_it_either_and_still_meets_the_other_heads():
    k = dict(use_new_regime=False, presumptive_income_paise=8 * LAKH, house_property_income_paise=-2 * LAKH)
    assert compute(OLD, **k).gross_total_income_paise == 6 * LAKH
    assert compute(NEW, **k).gross_total_income_paise == 8 * LAKH
    with_interest = compute(NEW, other_income_paise=5 * LAKH, **k)
    assert with_interest.gross_total_income_paise == (8 + 5 - 2) * LAKH


def test_a_firm_on_the_flat_rate_is_treated_the_same():
    k = dict(assessee_kind="firm", presumptive_income_paise=8 * LAKH, brought_forward_losses=BUSINESS_LOSS)
    assert compute(OLD, **k).taxable_income_paise == 5 * LAKH
    assert compute(NEW, **k).taxable_income_paise == 8 * LAKH


def test_an_ordinary_business_income_still_takes_its_loss_in_both_years():
    for fy in (OLD, NEW):
        r = compute(fy, business_income_paise=8 * LAKH, brought_forward_losses=BUSINESS_LOSS)
        assert r.gross_total_income_paise == 5 * LAKH
        assert not any("58(4)" in w for w in r.warnings)


def test_whether_58_4_reaches_the_deductions_is_named_and_not_decided():
    from domain.income_tax.itr_engine import Deductions80C
    k = dict(use_new_regime=False, presumptive_income_paise=8 * LAKH, s80c=Deductions80C(ppf_paise=LAKH))
    new = compute(NEW, **k)
    assert new.total_deductions_paise == LAKH
    assert any("not settled by any text read" in w and "₹1,00,000" in w for w in new.warnings)
    assert not any("58(4)" in w for w in compute(OLD, **k).warnings)
