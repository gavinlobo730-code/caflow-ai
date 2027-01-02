"""Two holding periods the capital gains engine had wrong, each settled by an Act read on 25-12-2026 (POST-A-732).

1. Section 50AA(b), s.21 of the Finance (No. 2) Act 2024 (s.76(2)(b) of the 2025 Act): the gain on "an unlisted bond or an unlisted
   debenture which is transferred or redeemed or matures on or after the 23rd day of July, 2024" is short-term "Notwithstanding
   anything contained in clause (42A) of section 2". The engine charged it 12.5% after twenty-four months.
2. The third proviso to s.2(42A), s.3(e) of the Finance Act 2016: twenty-four months for "a share of a company (not being a share
   listed in a recognised stock exchange in India)" from AY 2017-18, until the Finance (No. 2) Act 2024 omitted the proviso. The
   engine asked thirty-six.

And s.50AA's own fund: a debt fund the section reaches is SHORT-TERM, where the entry used to be labelled long-term beside a slab rate.
"""
from __future__ import annotations

from datetime import date
from functools import partial
from pathlib import Path

import pytest

from domain.income_tax import capital_gains_engine as cg
from domain.income_tax.capital_gains_engine import compute_capital_gains, is_long_term, long_term_threshold_months

#: Nothing was spent on selling, and it is said (POST-A-998): what these tests are about is the other facts.
compute_capital_gains = partial(compute_capital_gains, transfer_expense_paise=0)

L = 100_000 * 100
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


# ── the texts ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, words", [
    ("finance-no-2-act-2024.txt", "(b) is an unlisted bond or an unlisted debenture which is transferred or redeemed or matures on or "
                                  "after the 23rd day of July, 2024,"),
    ("ita-1961-pages-0201-0300.txt", "(b) is an unlisted bond or an unlisted debenture which is transferred or redeemed or matures on "
                                     "or after the 23rd day of July, 2024,"),
    ("income-tax-act-2025.txt", "(b) an unlisted bond or an unlisted debenture which is transferred or redeemed or matures on or after "
                                "the 23rd July, 2024."),
    ("finance-act-2016-s3-section-2-42A.txt", "in the case of a share of a company (not being a share listed in a recognised stock "
                                              "exchange in India), the provisions of this clause shall have effect as if for the words "
                                              "“thirty-six months”, the words “twenty-four months” had been substituted."),
    ("finance-act-2017-s3-section-2-42A.txt", "“or an immovable property, being land or building or both,” shall be inserted with effect "
                                              "from the 1st day of April, 2018"),
    ("finance-no-2-act-2024.txt", "(iv) the third proviso shall be omitted and shall be deemed to have been omitted."),
])
def test_the_acts_say_so(name, words):
    text = _flat(name)
    if name.startswith("finance-act-2017"):
        # The Gazette's diagonal stamp is extracted between the lines: compare without its loose letters.
        text = " ".join(w for w in text.split() if w not in {"e", "od", "aC", "di", "In"})
    assert words in text


# ── 1. an unlisted bond from 23-07-2024 ──────────────────────────────────────

def test_an_unlisted_bond_is_short_term_however_long_it_was_held():
    """Bought in 2015 for Rs 10 lakh, sold in 2025 for Rs 30 lakh. The engine said Rs 2.5 lakh (12.5%); it is taxed at the slab rate."""
    r = compute_capital_gains("bonds", date(2015, 6, 1), date(2025, 6, 2), 10 * L, 30 * L, is_listed_security=False)
    assert r.is_long_term is False
    assert r.section_ref.startswith("Section 50AA")
    assert r.is_at_slab_rate is True
    assert r.tax_liability_paise is None, "Rs 6 lakh was shown, at a 30% nobody had said was theirs"
    assert "however long it was held" in r.note
    assert r.gaps == ()


def test_the_section_starts_on_its_own_day():
    kw = dict(is_listed_security=False, is_zero_coupon_bond=False)
    before = compute_capital_gains("bonds", date(2015, 6, 1), date(2024, 7, 22), 10 * L, 30 * L, **kw)
    on = compute_capital_gains("bonds", date(2015, 6, 1), date(2024, 7, 23), 10 * L, 30 * L, **kw)
    assert before.is_long_term is True and before.section_ref == "Section 112 (no indexation)"
    assert on.is_long_term is False and on.section_ref.startswith("Section 50AA")


def test_a_listed_bond_keeps_twelve_months_and_is_told_about_a_market_linked_debenture():
    r = compute_capital_gains("bonds", date(2023, 6, 1), date(2025, 6, 2), 10 * L, 12 * L, is_listed_security=True)
    assert r.is_long_term is True and r.tax_rate_percent == 12.5
    assert "market linked debenture" in r.note


def test_an_unrecorded_listing_is_asked_at_any_length():
    with pytest.raises(cg.GainNotKnown) as asked:
        compute_capital_gains("bonds", date(2015, 6, 1), date(2025, 6, 2), 10 * L, 30 * L)
    assert len(asked.value.questions) == 1 and "s.50AA" in asked.value.questions[0]
    # Held under a year it is short-term either way, so nothing is asked.
    short = compute_capital_gains("bonds", date(2025, 1, 1), date(2025, 6, 2), 10 * L, 12 * L)
    assert short.gaps == ()


def test_an_asset_recorded_as_a_zero_coupon_bond_is_a_bond_whatever_its_type():
    """s.2(48): "zero coupon bond" means a bond. Recorded on "Other", unlisted, it is s.50AA's as well."""
    r = compute_capital_gains("other", date(2015, 6, 1), date(2025, 6, 2), 10 * L, 30 * L,
                              is_listed_security=False, is_zero_coupon_bond=True)
    assert r.is_long_term is False and r.section_ref.startswith("Section 50AA")
    plain = compute_capital_gains("other", date(2015, 6, 1), date(2025, 6, 2), 10 * L, 30 * L, is_listed_security=False)
    assert plain.is_long_term is True and plain.gaps == ()


def test_the_section_reaches_the_reinvestment_test_too():
    """s.54F asks for a LONG-TERM capital asset, so a gain s.50AA deems short-term cannot be exempted under it."""
    assert is_long_term("bonds", date(2015, 6, 1), date(2025, 6, 2), False) is False
    assert is_long_term("bonds", date(2015, 6, 1), date(2025, 6, 2), True) is True


# ── the fund ─────────────────────────────────────────────────────────────────

def test_a_debt_fund_the_section_reaches_is_labelled_short_term():
    r = compute_capital_gains("debt_mf", date(2023, 4, 1), date(2025, 9, 1), 1 * L, 2 * L)
    assert r.is_long_term is False, "s.50AA: \"shall be deemed to be the capital gains arising from the transfer of a short-term\""
    assert "on or after 1 Apr 2023" in r.note


def test_the_note_names_the_fund_the_section_means_in_the_year_of_sale():
    """s.21(b) of the Finance (No. 2) Act 2024 changed the definition "with effect from the 1st day of April, 2026": AY 2026-27."""
    earlier = compute_capital_gains("debt_mf", date(2023, 4, 1), date(2025, 3, 31), 1 * L, 2 * L).note
    later = compute_capital_gains("debt_mf", date(2023, 4, 1), date(2025, 4, 1), 1 * L, 2 * L).note
    assert "not more than 35% in shares of domestic companies" in earlier
    assert "more than 65% in debt and money market instruments" in later


# ── 2. an unlisted share before 23-07-2024 ───────────────────────────────────

def test_an_unlisted_share_was_long_term_after_twenty_four_months_before_the_fork():
    """Bought 01-06-2021, sold 02-06-2023: long-term, 20% with indexation. The engine called it short-term at the slab rate."""
    r = compute_capital_gains("unlisted", date(2021, 6, 1), date(2023, 6, 2), 10 * L, 20 * L)
    assert r.is_long_term is True and r.section_ref == "Section 112" and r.tax_rate_percent == 20.0
    exactly = compute_capital_gains("unlisted", date(2021, 6, 1), date(2023, 6, 1), 10 * L, 20 * L)
    assert exactly.is_long_term is False
    for t in ("gold", "other", "bonds"):
        assert long_term_threshold_months(t, date(2023, 6, 2)) == 36, t
    assert long_term_threshold_months("unlisted", date(2025, 6, 2)) == 24
    assert cg._LONG_TERM_MONTHS_UNLISTED_SHARE_BEFORE_23_JUL_2024 == 24


# ── a virtual digital asset ──────────────────────────────────────────────────

def test_only_the_cost_of_acquisition_comes_off_a_virtual_digital_asset():
    """s.115BBH(2)(a): "no deduction in respect of any expenditure (other than cost of acquisition, if any)". An improvement cost
    typed against a crypto sale used to reduce the gain."""
    assert "no deduction in respect of any expenditure (other than cost of acquisition, if any)" in _flat("ita-1961-pages-0401-0500.txt")
    r = compute_capital_gains("vda", date(2024, 6, 1), date(2025, 6, 2), 10 * L, 30 * L, improvement_cost_paise=5 * L)
    assert r.gain_paise == 20 * L and r.tax_liability_paise == 6 * L
    assert "the improvement cost was not taken off" in r.note
    without = compute_capital_gains("vda", date(2024, 6, 1), date(2025, 6, 2), 10 * L, 30 * L)
    assert without.tax_liability_paise == 6 * L and "improvement" not in without.note
    house = compute_capital_gains("property", date(2015, 6, 1), date(2025, 6, 2), 10 * L, 30 * L, improvement_cost_paise=5 * L, assessee_type="other")
    assert house.gain_paise == 15 * L
