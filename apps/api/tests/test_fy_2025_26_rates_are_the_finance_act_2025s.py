"""The FY 2025-26 slab entry is the Finance Act 2025's own figures (the no-assumption sweep, POST-A-732, code.md P3-17).

The module's docstring said FY 2025-26 was verified against a "training-confirmed" Finance Act. The Act is stored; this holds
the entry to its words: the new-regime table s.115BAC(1A)(iii) takes from it, s.87A as its s.20 amended it, and Paragraph A of
Part III of its First Schedule (the old-regime slabs for the three age bands, and the surcharge ladder).
"""
from __future__ import annotations

from pathlib import Path

from domain.income_tax import statutory_rates as sr

FA25 = " ".join((Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax" /
                 "finance-act-2025.txt").read_text(encoding="utf-8").split())
R = sr.RATES_BY_FY["2025-26"]
LAKH = 1_00_000 * 100


def _limits(slabs):
    return [(b.upto_paise, b.rate_percent) for b in slabs]


def test_the_new_regime_table():
    for line in ("Upto Rs. 4,00,000 Nil", "From Rs. 4,00,001 to Rs. 8,00,000 5 per cent.", "From Rs. 8,00,001 to Rs. 12,00,000 10 per cent.",
                 "From Rs. 12,00,001 to Rs. 16,00,000 15 per cent.", "From Rs. 16,00,001 to Rs. 20,00,000 20 per cent.",
                 "From Rs. 20,00,001 to Rs. 24,00,000 25 per cent.", "Above Rs. 24,00,000 30 per cent."):
        assert line in FA25, line
    assert _limits(R.new_regime_slabs) == [(4 * LAKH, 0), (8 * LAKH, 5), (12 * LAKH, 10), (16 * LAKH, 15), (20 * LAKH, 20),
                                           (24 * LAKH, 25), (None, 30)]


def test_the_87a_rebate():
    assert "the words “twelve hundred thousand rupees” shall be substituted" in FA25
    assert "the words “sixty thousand rupees” shall be substituted" in FA25
    assert R.new_regime_rebate.threshold_paise == 12 * LAKH and R.new_regime_rebate.max_rebate_paise == 60_000 * 100


def test_the_old_regime_slabs_and_the_surcharge_of_part_iii():
    part3 = FA25[FA25.rindex("PART III"):][:9000]
    assert "Rs. 2,50,000 but does not exceed Rs. 5,00,000" in part3
    assert "Rs. 3,00,000 but does not exceed Rs. 5,00,000" in part3
    assert "Rs. 5,00,000 but does not exceed Rs. 10,00,000 total income exceeds Rs. 5,00,000" in part3
    assert _limits(R.old_regime_slabs_general) == [(int(2.5 * LAKH), 0), (5 * LAKH, 5), (10 * LAKH, 20), (None, 30)]
    assert _limits(R.old_regime_slabs_senior) == [(3 * LAKH, 0), (5 * LAKH, 5), (10 * LAKH, 20), (None, 30)]
    assert _limits(R.old_regime_slabs_very_senior) == [(5 * LAKH, 0), (10 * LAKH, 20), (None, 30)]
    for words in ("exceeding fifty lakh rupees but not exceeding one crore rupees, at the rate of ten per cent.",
                  "exceeding one crore rupees but not exceeding two crore rupees, at the rate of fifteen per cent.",
                  "exceeding two crore rupees but not exceeding five crore rupees, at the rate of twenty-five per cent.",
                  "exceeding five crore rupees, at the rate of thirty-seven per cent."):
        assert words in part3, words
    assert [(b.above_paise, b.rate_percent) for b in R.surcharge_brackets] == [
        (50 * LAKH, 10), (100 * LAKH, 15), (200 * LAKH, 25), (500 * LAKH, 37)]


def test_the_docstring_no_longer_rests_on_training():
    assert "training-confirmed" not in (sr.__doc__ or "")
