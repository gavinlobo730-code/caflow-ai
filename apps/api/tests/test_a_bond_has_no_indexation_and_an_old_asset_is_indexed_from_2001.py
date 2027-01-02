"""What s.48 indexes, from when, and the gain the reinvestment sections exempt (POST-A-732, read 25-12-2026).

1. A bond or debenture is not indexed. A proviso to s.48 says the second proviso, the one that indexes, shall not apply to "a bond
   or debenture other than" capital indexed bonds of the Government and Sovereign Gold Bonds. The engine took 20% of an INDEXED
   gain on an unlisted one, which under-stated the tax: Rs 10 lakh in 2015 to Rs 30 lakh in 2023 is Rs 4 lakh.
2. An asset held from before 1 April 2001 is indexed from 2001-02: Explanation (iii) divides by the index "for the first year in
   which the asset was held by the assessee or for the year beginning on the 1st day of April, 2001, whichever is later". The
   engine divided by the newest index, which gave no indexation, so the tax was over-stated.
3. Its fair market value on that day may be taken as its cost (s.55(2)(b)(i)); nobody here holds one, so it is asked for.
4. An improvement is indexed from its own year (Explanation (iv)). No entry records that year, so it is named.
5. The gain s.54, 54B, 54EC and 54F exempt is s.48's. The working subtracted the two costs as typed.
"""
from __future__ import annotations

from datetime import date
from functools import cache, partial
from pathlib import Path

import pytest

from services.income_tax import gains_register
import services.capital_gain_exemption_service as cgx
from domain.income_tax import capital_gains_engine as cg
from domain.income_tax.capital_gains_engine import CII_BY_FY, compute_capital_gains

#: Nothing was spent on selling, and it is said (POST-A-998): what these tests are about is the other facts.
compute_capital_gains = partial(compute_capital_gains, transfer_expense_paise=0)

L = 100_000 * 100   # Rs 1 lakh in paise
_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


@cache
def _flat(name: str) -> str:
    return " ".join((_SOURCES / name).read_text(encoding="utf-8", errors="ignore").split())


@pytest.mark.parametrize("words", [
    "nothing contained in the second proviso shall apply to the long-term capital gain arising from the transfer of a long-term "
    "capital asset, being a bond or debenture other than— (a) capital indexed bonds issued by the Government; or (b) Sovereign Gold "
    "Bond issued by the Reserve Bank of India under the Sovereign Gold Bond Scheme, 2015",
    "bears to the Cost Inflation Index for the first year in which the asset was held by the assessee or for the year beginning on "
    "the 1st day of April, 2001, whichever is later",
    "bears to the Cost Inflation Index for the year in which the improvement to the asset took place",
    "where the capital asset became the property of the assessee before the 1st day of April, 2001, means the cost of acquisition "
    "of the asset to the assessee or the fair market value of the asset on the 1st day of April, 2001, at the option of the assessee",
    "shall not exceed the stamp duty value, wherever available, of such asset as on the 1st day of April, 2001",
])
def test_the_act_says_so(words):
    assert words in _flat("ita-1961-pages-0201-0300.txt")


# ── 1. a bond ────────────────────────────────────────────────────────────────

def test_an_unlisted_bond_sold_before_the_fork_pays_twenty_per_cent_of_the_gain_as_it_stands():
    """Rs 10 lakh to Rs 30 lakh, 2015 to 2023. On the indexed gain it came to Rs 3,25,984."""
    r = compute_capital_gains("bonds", date(2015, 6, 1), date(2023, 6, 2), 10 * L, 30 * L,
                              is_listed_security=False, is_zero_coupon_bond=False)
    assert r.is_long_term and r.tax_rate_percent == 20.0
    assert r.tax_liability_paise == 4 * L and r.tax_with_indexation_paise is None
    assert "without indexation" in r.note and "Sovereign Gold Bond" in r.note
    assert r.gaps == ()


def test_whether_a_long_held_bond_is_listed_decides_the_rate_and_is_asked():
    """Held eight years it is long-term either way, and 10% and 20% are not one figure. The 20% was given until POST-A-998."""
    with pytest.raises(cg.GainNotKnown) as asked:
        compute_capital_gains("bonds", date(2015, 6, 1), date(2023, 6, 2), 10 * L, 30 * L)
    listing, zero_coupon = asked.value.questions
    assert "its tax stops at 10%" in listing and "pays 20%" in listing and "notified zero coupon bond" in zero_coupon


def test_a_zero_coupon_bond_recorded_as_another_asset_is_still_a_bond():
    r = compute_capital_gains("other", date(2015, 6, 1), date(2023, 6, 2), 10 * L, 30 * L, is_listed_security=False,
                              is_zero_coupon_bond=True)
    assert r.tax_liability_paise == 2 * L and r.tax_with_indexation_paise is None


def test_the_zero_coupon_answer_means_nothing_on_an_asset_that_cannot_be_one():
    kw = dict(asset_type="property", purchase_date=date(2015, 6, 1), sale_date=date(2023, 6, 2),
              purchase_cost_paise=10 * L, sale_value_paise=30 * L)
    assert (compute_capital_gains(**kw, is_zero_coupon_bond=True).tax_liability_paise
            == compute_capital_gains(**kw).tax_liability_paise)


# ── 2 and 3. held from before 1 April 2001 ───────────────────────────────────

def test_an_asset_bought_before_2001_is_indexed_from_the_base_year():
    """Land bought in 1995 for Rs 1 lakh, sold in June 2023 for Rs 50 lakh: the cost is Rs 1 lakh x 348 / 100."""
    r = compute_capital_gains("property", date(1995, 6, 1), date(2023, 6, 1), 1 * L, 50 * L)
    assert (r.cii_purchase, r.cii_sale) == (100, 348) == (CII_BY_FY["2001-02"], CII_BY_FY["2023-24"])
    assert r.indexed_cost_paise == int(3.48 * L)
    assert r.tax_liability_paise == round((50 * L - int(3.48 * L)) * 20 / 100)
    assert r.indexed_cost_is_known is True, "the base year's index is a notified one"
    assert len(r.gaps) == 1 and "fair market value on that day" in r.gaps[0] and "stamp duty value" in r.gaps[0]


def test_the_year_is_the_later_of_the_two():
    assert cg.cii_year("1995-96") == cg.cii_year("2001-02") == "2001-02" and cg.cii_year("2005-06") == "2005-06"
    assert cg.cii_for("1981-82") == 100 and cg.cii_is_notified("1981-82")
    assert not cg.cii_is_notified("2099-00")


@pytest.mark.parametrize("asset_type,bought,asked", [
    ("property", date(2001, 3, 31), True), ("property", date(2001, 4, 1), False),
    ("gold", date(1999, 1, 1), True), ("equity", date(1999, 1, 1), False)])
def test_the_2001_value_is_asked_for_only_where_the_section_gives_it(asset_type, bought, asked):
    """A s.112A share has a rule of its own, s.55(2)(ac), with a day of its own."""
    r = compute_capital_gains(asset_type, bought, date(2025, 6, 2), 1 * L, 50 * L, assessee_type="other", fmv_31_01_2018_paise=30 * L)
    assert any("1 April 2001" in g for g in r.gaps) is asked


# ── 4. an improvement ────────────────────────────────────────────────────────

def _improved(sold, *improvements, asset="property", price=60 * L, **who):
    return compute_capital_gains(asset, date(2010, 6, 1), sold, 10 * L, price, improvements=improvements, **who)


def test_an_improvement_is_indexed_from_the_year_it_was_made():
    """Rs 2 lakh in 2015-16 and Rs 3 lakh in 2020-21, sold in June 2023. Each went in at its bare cost until POST-A-998."""
    r = _improved(date(2023, 6, 1), cg.Improvement(2 * L, "2015-16"), cg.Improvement(3 * L, "2020-21"))
    acquired, first, second = (round(c * 348 / CII_BY_FY[fy]) for c, fy in ((10 * L, "2010-11"), (2 * L, "2015-16"), (3 * L, "2020-21")))
    assert r.indexed_cost_paise == acquired + first + second and r.indexed_improvement_paise == first + second
    assert r.tax_liability_paise == round((60 * L - r.indexed_cost_paise) * 20 / 100)
    assert r.gain_paise == 45 * L, "the plain gain takes the bare costs"


def test_the_year_of_an_improvement_is_asked_only_where_an_indexed_tax_is_part_of_the_answer():
    unsaid = cg.Improvement(2 * L)
    with pytest.raises(cg.GainNotKnown) as asked:
        _improved(date(2023, 6, 1), unsaid)
    assert "In which financial year was each improvement made?" in asked.value.questions[0]
    with pytest.raises(cg.GainNotKnown):
        _improved(date(2025, 6, 2), unsaid, price=30 * L, assessee_type="resident_individual_huf")
    for r in (_improved(date(2023, 6, 1)), _improved(date(2025, 6, 2), unsaid, asset="gold"), _improved(date(2025, 6, 2), unsaid, assessee_type="other")):
        assert r.tax_liability_paise > 0


@pytest.mark.parametrize("year", ["2000-01", "2009-10", "2024-25"])
def test_an_improvement_falls_between_the_purchase_and_the_sale_and_not_before_2001(year):
    with pytest.raises(ValueError, match="An improvement is dated") as refused:
        _improved(date(2023, 6, 1), cg.Improvement(2 * L, year))
    assert not isinstance(refused.value, cg.GainNotKnown)


# ── 5. the gain the reinvestment sections exempt ─────────────────────────────

def _entry(**kw):
    return {"asset_type": "equity_shares", "purchase_date": "2015-06-01", "sale_date": "2025-06-02",
            "purchase_cost_paise": 10 * L, "sale_value_paise": 50 * L, "improvement_cost_paise": 0, "transfer_expense_paise": 0,
            "fmv_31_01_2018_paise": 30 * L, "gain_type": "LTCG"} | kw


def test_a_share_bought_before_february_2018_is_exempted_on_its_deemed_cost():
    """Bought for Rs 10 lakh, worth Rs 30 lakh on 31-01-2018, sold for Rs 50 lakh. The gain is Rs 20 lakh and not Rs 40 lakh."""
    r = cgx.exemption_for_entry(_entry(), [], client_id="C1")
    assert r.gain_paise == 20 * L and r.taxable_gain_paise == 20 * L


def test_a_transfer_the_act_indexed_is_exempted_on_the_indexed_gain_and_a_later_one_is_not():
    house = dict(asset_type="property", purchase_date="2005-06-01", fmv_31_01_2018_paise=None)
    before = cgx.exemption_for_entry(_entry(**house, sale_date="2023-06-01"), [], client_id="C1")
    assert before.gain_paise == 50 * L - (10 * L * 348 * 2 + 117) // (117 * 2)
    after = cgx.exemption_for_entry(_entry(**house), [], client_id="C1")
    assert after.gain_paise == 40 * L, "from 23-07-2024 the indexed option only compares two taxes"


def test_the_register_list_serves_the_same_gain():
    assert gains_register._entry_gain(_entry()) == {"gain_paise": 20 * L, "questions": []}
    assert gains_register._entry_gain({"asset_type": "equity_shares"}) == {"gain_paise": None, "questions": []}
    waits = gains_register._entry_gain(_entry(fmv_31_01_2018_paise=None))
    assert waits["gain_paise"] is None and "worth on 31 Jan 2018" in waits["questions"][0]


def test_a_row_with_no_word_on_who_sold_still_has_its_gain():
    """The second proviso to s.112(1)(a) compares two taxes, so who sold moves the tax and not the gain."""
    land = _entry(asset_type="property", purchase_date="2005-06-01", fmv_31_01_2018_paise=None)
    assert gains_register._entry_gain(land)["gain_paise"] == 40 * L
    with pytest.raises(cg.GainNotKnown):
        cg.compute_register_entry(land)


def test_the_screen_subtracts_nothing_and_looks_up_no_index():
    src = (Path(__file__).resolve().parents[2] / "web" / "components" / "tax" / "CapitalGains.tsx").read_text(encoding="utf-8")
    assert "r.sale_value_paise - r.purchase_cost_paise" not in src
    assert "result.cii_purchase" in src and "result.cii_sale" in src
