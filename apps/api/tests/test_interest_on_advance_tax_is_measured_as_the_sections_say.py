"""Interest under sections 234A, 234B and 234C is measured against what each section names (POST-A-732, 25-12-2026).

WHAT WAS WRONG, each read in the stored Act and Rules and pinned to their words below
    * Section 234C measures every instalment against "the tax due on the returned income", which its Explanation 1 makes the tax
      "as reduced by" the tax deductible or collectible at source and the reliefs. The engine took the estimated tax as typed
      and had no way to take the tax deducted at source off it, while the same screen sent the same figure to sections 234A and
      234B as the tax BEFORE that credit. A client with Rs 10,00,000 of tax and Rs 5,00,000 deducted at source was asked for
      15% of Rs 10,00,000 by 15 June.
    * Section 234B asks whether the advance tax paid "is less than ninety per cent of the assessed tax", and its Explanation 1
      makes the assessed tax the tax less the same credits. The engine added the tax deducted at source to the advance tax and
      compared the sum with 90% of the tax before credits: Rs 10,00,000 of tax, Rs 5,00,000 deducted and Rs 4,20,000 of advance
      tax came out as paid up (92%), where it is 84% of the assessed tax and the section charges Rs 80,000. The relief was not
      taken off at all.
    * Both sections reach only an assessee "liable to pay advance tax under section 208", which is one whose advance tax comes
      to "ten thousand rupees or more". Nothing asked.
    * Rule 119A(c) (rule 269(c) of the 2026 Rules) rounds the sum interest is charged on down to a multiple of Rs 100. The TDS
      interest did; these three did not.
    * A return due on 30 November and furnished on 31 December is one month late, and was charged two.
    * The four instalments were cited to section 208 and the presumptive assessee's one to "the proviso to section 211(1)". They
      are clauses (a) and (b) of section 211(1); the proviso is about an amount paid by 31 March.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.income_tax import advance_tax_interest_engine as engine
from domain.income_tax.advance_tax_interest_engine import (
    ADVANCE_TAX_LIABILITY_FLOOR_PAISE, InstallmentPayment, SENIOR_WITHOUT_BUSINESS_INCOME, _months_or_part,
    compute_234a_interest, compute_234b_interest, compute_234c_interest,
)

ROOT = Path(__file__).resolve().parents[3]
SOURCES = ROOT / "docs" / "compliance" / "sources" / "income-tax"
L = 1_00_000_00                    # one lakh, in paise
R = 100                            # one rupee, in paise
FY = "2025-26"
APRIL, NOVEMBER = date(2026, 4, 1), date(2026, 11, 15)


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


ACT_1961 = _flat("ita-1961-pages-0701-0800.txt")
S234B, S234C = _flat("ita-1961-s234B.txt"), _flat("ita-1961-s234C.txt")
ACT_2025 = _flat("income-tax-act-2025.txt")


# ── the texts ─────────────────────────────────────────────────────────────────────────────────────

def test_the_stored_act_says_what_each_section_is_measured_against():
    assert ('"tax due on the returned income" means the tax chargeable on the total income declared in the return of income'
            in S234C)
    assert "as reduced by the amount of,— (i) any tax deductible or collectible at source" in S234C
    assert "is less than ninety per cent of the assessed tax" in S234B
    assert "on the amount by which the advance tax paid as aforesaid falls short of the assessed tax" in S234B
    explanation = S234B[S234B.index('"assessed tax"'):][:900]
    assert "as reduced by the amount of,— (i) any tax deducted or collected at source" in explanation
    assert "(ia) any relief of tax allowed under section 89" in explanation
    for text in (S234B, S234C):
        assert "who is liable to pay advance tax under section 208" in text


def test_the_stored_act_says_who_is_liable_and_in_how_many_instalments():
    assert ("208. Advance tax shall be payable during a financial year in every case where the amount of such tax payable by "
            "the assessee during that year, as computed in accordance with the provisions of this Chapter, is ten thousand "
            "rupees or more.") in ACT_1961
    assert ("shall, in each case, be reduced by the amount of income-tax which would be deductible or collectible at source"
            in ACT_1961)                                                                       # s.209(1)(d)
    assert "is of the age of sixty years or more at any time during the previous year" in ACT_1961   # s.207(2)(b)
    s211 = ACT_1961[ACT_1961.index("211. (1) Advance tax on the current income"):][:1500]
    assert "(a) all the assessees, other than the assessee referred to in clause (b)" in s211
    assert "in four instalments during each financial year" in s211
    assert ("(b) an assessee who declares profits and gains in accordance with the provisions of sub-section (1) of section "
            "44AD or sub-section (1) of section 44ADA, as the case may be, to the extent of the whole amount of such advance "
            "tax during each financial year on or before the 15th March") in s211
    proviso = s211[s211.index("Provided that"):]
    assert "on or before the 31st day of March shall also be treated as advance tax paid" in proviso
    assert "44AD" not in proviso


def test_the_2025_act_keeps_the_same_three_measures():
    assert "is ₹10000 or more" in ACT_2025                                                       # s.404
    assert "is less than 90% of the assessed tax" in ACT_2025                                    # s.424
    assert "“assessed tax” means the tax on the total income as declared in the return as reduced by the amount of" in ACT_2025
    assert "“tax due on the returned income” means the tax chargeable on the total income declared in the return" in ACT_2025


def test_both_sets_of_rules_round_the_sum_down_to_a_hundred_rupees():
    assert ("shall be rounded off to the nearest multiple of one hundred rupees and for this purpose any fraction of one "
            "hundred rupees shall be ignored") in _flat("income-tax-rules-1962-part-6.txt")    # rule 119A(c)
    assert ("shall be rounded off to the nearest multiple of Rs. 100 and for this purpose any fraction of Rs. 100"
            in _flat("income-tax-rules-2026-pages-301-400.txt"))                               # rule 269(c)


# ── section 234C ──────────────────────────────────────────────────────────────────────────────────

def test_an_instalment_is_a_percentage_of_the_tax_left_after_what_was_deducted_at_source():
    out = compute_234c_interest(FY, 10 * L, [], tds_tcs_paise=5 * L)
    assert out.tax_due_paise == 5 * L
    assert [i.required_cumulative_paise for i in out.installments] == [75_000 * R, 2_25_000 * R, 3_75_000 * R, 5 * L]
    # 1% a month for three months on each of the first three shortfalls, one month on the last.
    assert out.total_interest_paise == (75_000 * 3 + 2_25_000 * 3 + 3_75_000 * 3 + 5_00_000) * R // 100
    assert "less ₹5,00,000.00 of tax deducted or collected at source, which is ₹5,00,000.00" in out.measured_against
    assert "Explanation 1 to §234C" in out.measured_against


def test_a_relief_comes_off_it_too():
    out = compute_234c_interest(FY, 10 * L, [], tds_tcs_paise=4 * L, relief_paise=1 * L)
    assert out.tax_due_paise == 5 * L
    assert "₹1,00,000.00 of relief or tax credit" in out.measured_against


def test_with_nothing_taken_off_no_figure_moves_and_the_answer_says_nothing_was_taken_off():
    """A caller that sends neither gets the figures this engine always gave, and is told what it was measured against."""
    out = compute_234c_interest(FY, 10 * L, [])
    assert out.tax_due_paise == 10 * L
    assert out.installments[0].required_cumulative_paise == 1_50_000 * R
    assert "with nothing taken off it" in out.measured_against
    assert "§89, §90, §90A and §91" in out.measured_against and "§115JAA or §115JD" in out.measured_against


def test_a_payment_that_meets_the_instalment_on_the_tax_due_is_not_short():
    """15% of the Rs 5,00,000 left is Rs 75,000. Against the tax before credits it would have been short of Rs 1,50,000."""
    paid = [InstallmentPayment(1, 75_000 * R, date(2025, 6, 15))]
    after = compute_234c_interest(FY, 10 * L, paid, tds_tcs_paise=5 * L)
    assert after.installments[0].is_short is False and after.installments[0].interest_paise == 0
    before = compute_234c_interest(FY, 10 * L, paid)
    assert before.installments[0].is_short is True


def test_tax_due_under_ten_thousand_rupees_owes_no_instalment():
    under = compute_234c_interest(FY, 10 * L, [], tds_tcs_paise=10 * L - 9_999 * R)
    assert under.liable is False and under.total_interest_paise == 0
    assert all(not i.is_short and i.interest_paise == 0 for i in under.installments)
    assert "no advance tax was payable (IT Act §208" in under.measured_against
    # What each instalment would have been is still stated: a payment can be recorded against one all the same.
    assert under.installments[-1].required_cumulative_paise == 9_999 * R
    at = compute_234c_interest(FY, 10 * L, [], tds_tcs_paise=10 * L - 10_000 * R)
    assert at.liable is True and at.total_interest_paise > 0                 # "ten thousand rupees or more"
    assert ADVANCE_TAX_LIABILITY_FLOOR_PAISE == 10_000 * R


def test_the_shortfall_is_rounded_down_to_a_hundred_rupees_before_the_one_per_cent():
    """15% of Rs 24,333 is Rs 3,649.95: charged as Rs 3,600 for three months."""
    out = compute_234c_interest(FY, 24_333 * R, [])
    first = out.installments[0]
    assert first.shortfall_paise == 3_649_95
    assert first.interest_base_paise == 3_600 * R
    assert first.interest_paise == 3_600 * R * 3 // 100


@pytest.mark.parametrize("name", ["tds_tcs_paise", "relief_paise"])
def test_a_negative_credit_is_refused(name):
    with pytest.raises(ValueError, match="not negative"):
        compute_234c_interest(FY, 10 * L, [], **{name: -1})


def test_the_two_schedules_are_cited_to_their_clauses():
    assert "§211(1)(a)" in compute_234c_interest(FY, L, []).basis
    one = compute_234c_interest(FY, L, [], is_presumptive_44ad_44ada=True).basis
    assert "§211(1)(b)" in one and "proviso" not in one


# ── section 234B ──────────────────────────────────────────────────────────────────────────────────

def test_ninety_per_cent_is_of_the_tax_left_after_what_was_deducted_at_source():
    r = compute_234b_interest(tax_on_total_income_paise=10 * L, tds_tcs_paise=5 * L, advance_tax_paid_paise=4_20_000 * R,
                              assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert r.applies is True
    assert r.base_paise == 80_000 * R                      # the assessed tax of 5 lakh less the 4.2 lakh paid
    assert r.interest_paise == 80_000 * R * 8 // 100
    assert "Explanation 1 to §234B" in r.reasons[0]
    fine = compute_234b_interest(tax_on_total_income_paise=10 * L, tds_tcs_paise=5 * L, advance_tax_paid_paise=4_50_000 * R,
                                 assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert fine.applies is False                           # exactly 90% of the 5 lakh


def test_a_relief_reduces_the_assessed_tax():
    with_relief = compute_234b_interest(tax_on_total_income_paise=10 * L, relief_paise=2 * L, advance_tax_paid_paise=5 * L,
                                        assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert with_relief.base_paise == 3 * L
    without = compute_234b_interest(tax_on_total_income_paise=10 * L, advance_tax_paid_paise=5 * L,
                                    assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert without.base_paise == 5 * L


def test_assessed_tax_under_ten_thousand_rupees_owes_no_234b():
    under = compute_234b_interest(tax_on_total_income_paise=10 * L, tds_tcs_paise=10 * L - 9_999 * R,
                                  assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert under.applies is False and "IT Act §208" in under.reasons[0]
    at = compute_234b_interest(tax_on_total_income_paise=10 * L, tds_tcs_paise=10 * L - 10_000 * R,
                               assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert at.applies is True and at.base_paise == 10_000 * R


def test_234a_and_234b_charge_on_the_sum_rounded_down_to_a_hundred_rupees():
    b = compute_234b_interest(tax_on_total_income_paise=23_650 * R, assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert b.base_paise == 23_650 * R and b.rounded_base_paise == 23_600 * R
    assert b.interest_paise == 23_600 * R * 8 // 100
    assert "rounded down to a multiple of ₹100.00 (Rule 119A(c) of the 1962 Rules; rule 269(c) of the 2026 Rules)" in b.reasons[0]
    a = compute_234a_interest(tax_on_total_income_paise=23_650 * R, due_date=date(2026, 7, 31),
                              return_furnished_on=date(2026, 9, 10))
    assert a.rounded_base_paise == 23_600 * R and a.interest_paise == 23_600 * R * 2 // 100
    assert "Rule 119A(c)" in a.reasons[0]
    whole = compute_234a_interest(tax_on_total_income_paise=5 * L, due_date=date(2026, 7, 31),
                                  return_furnished_on=date(2026, 9, 10))
    assert whole.rounded_base_paise == 5 * L and "Rule 119A" not in whole.reasons[0]


def test_a_period_ending_on_the_first_of_a_month_says_what_was_counted():
    r = compute_234b_interest(tax_on_total_income_paise=10 * L, advance_tax_paid_paise=5 * L,
                              assessment_year_start=APRIL, assessment_date=date(2026, 11, 1))
    assert r.months == 7
    assert any("not settled by the words of §234B" in x for x in r.reasons)
    other = compute_234b_interest(tax_on_total_income_paise=10 * L, advance_tax_paid_paise=5 * L,
                                  assessment_year_start=APRIL, assessment_date=NOVEMBER)
    assert not any("not settled" in x for x in other.reasons)


# ── the months ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("due,furnished,months", [
    (date(2026, 11, 30), date(2026, 12, 31), 1),           # 1 to 31 December: it was charged two
    (date(2026, 11, 30), date(2027, 1, 31), 2),
    (date(2027, 2, 28), date(2027, 3, 31), 1),
    (date(2026, 11, 30), date(2027, 1, 1), 2),
    (date(2026, 7, 31), date(2026, 8, 31), 1),
    (date(2026, 7, 31), date(2026, 9, 1), 2),
    (date(2026, 9, 15), date(2026, 10, 15), 1),
    (date(2026, 9, 15), date(2026, 10, 16), 2),
    (date(2026, 6, 15), date(2026, 8, 20), 3),
    (date(2026, 7, 31), date(2026, 7, 31), 0),
])
def test_a_month_is_reckoned_from_the_day_the_period_commences(due, furnished, months):
    assert _months_or_part(due, furnished) == months


# ── the endpoints ─────────────────────────────────────────────────────────────────────────────────

def _compute(**body):
    from models import income_tax_requests
    from services.income_tax import advance_tax_desk
    req = income_tax_requests.ComputeAdvanceTaxRequest(fy=FY, estimated_tax_paise=10 * L, installments=[], **body)
    return advance_tax_desk._at_response(req.estimated_tax_paise, req.installments, req.fy,
                           is_presumptive_44ad_44ada=req.is_presumptive_44ad_44ada,
                           tds_tcs_paise=req.tds_tcs_paise, relief_paise=req.relief_paise, entity_type=req.entity_type)


def test_the_compute_door_takes_the_credits_and_serves_what_was_measured():
    out = _compute(tds_tcs_paise=5 * L, entity_type="Private Limited")
    assert out["tax_due_paise"] == 5 * L and out["tds_tcs_paise"] == 5 * L and out["liable"] is True
    assert out["installments"][0]["required_cumulative_paise"] == 75_000 * R
    assert out["installments"][0]["interest_base_paise"] == 75_000 * R
    assert out["notes"] == [compute_234c_interest(FY, 10 * L, [], tds_tcs_paise=5 * L).measured_against]


@pytest.mark.parametrize("entity_type,said", [("Individual", True), (None, True), ("Private Limited", False),
                                              ("Proprietorship", False), ("LLP", False)])
def test_an_individual_is_told_who_pays_no_advance_tax(entity_type, said):
    """Section 207(2) frees a resident individual of sixty or more with no business income. Nothing here records either fact, so
    an individual's answer says it; a company's, a firm's and a proprietor's (who has business income) do not."""
    assert (SENIOR_WITHOUT_BUSINESS_INCOME in _compute(entity_type=entity_type)["notes"]) is said
    assert "IT Act §207(2)" in SENIOR_WITHOUT_BUSINESS_INCOME


def test_the_door_refuses_a_negative_credit():
    from models import income_tax_requests
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        income_tax_requests.ComputeAdvanceTaxRequest(fy=FY, estimated_tax_paise=L, tds_tcs_paise=-1)


def test_the_234ab_door_takes_the_relief_off_the_assessed_tax(monkeypatch):
    import routers.income_tax as it
    from models import income_tax_requests
    req = income_tax_requests.ComputeSection234ABRequest(fy=FY, tax_on_total_income_paise=10 * L, relief_paise=2 * L,
                                        advance_tax_paid_paise=5 * L, return_furnished_on="2026-07-15",
                                        assessment_date="2026-11-15", entity_type="Individual")
    out = it.compute_234ab_interest(req, current_user={"firm_id": "f", "id": "u", "role": "Partner"})["data"]
    b = out["section_234b"]
    assert b["applies"] is True and b["base_paise"] == 3 * L and b["rounded_base_paise"] == 3 * L
    assert SENIOR_WITHOUT_BUSINESS_INCOME in b["reasons"]
    assert SENIOR_WITHOUT_BUSINESS_INCOME not in out["section_234a"]["reasons"]


def test_saving_the_register_judges_each_instalment_against_the_tax_due():
    """The closing of a calendar obligation asks the same engine with the same credits (the register does not keep them)."""
    import inspect
    from services import advance_tax_closes_obligation as closes
    src = inspect.getsource(closes.close_for_saved_register)
    assert "tds_tcs_paise=tds_tcs_paise, relief_paise=relief_paise" in src
    from services.income_tax import advance_tax_desk
    assert "tds_tcs_paise=req.tds_tcs_paise, relief_paise=req.relief_paise" in inspect.getsource(
        advance_tax_desk._close_the_instalment_obligations)


def test_no_sentence_calls_the_presumptive_instalment_a_proviso():
    for rel in ("apps/api/domain/income_tax/advance_tax_interest_engine.py", "apps/api/routers/income_tax.py",
                "apps/api/services/advance_tax_closes_obligation.py", "apps/api/services/compliance_record_service.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "§211(1) proviso" not in text and "proviso to §211(1)" not in text, rel
    assert engine._GENERAL_BASIS.startswith("IT Act §211(1)(a)")
