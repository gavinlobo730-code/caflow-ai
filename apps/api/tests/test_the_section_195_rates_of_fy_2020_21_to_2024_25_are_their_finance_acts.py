"""The s.195 rates of FY 2020-21 to FY 2024-25 are the words of Part II of each year's own Finance Act (POST-A-959).

A payer who did not deduct can be held in default for a payment until six years from the end of its year (s.201(3)), and until these entries a bill of
any of the five years was worked at FY 2026-27's rates: a royalty of FY 2021-22 at 20% where the Act's rate was 10%.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.tds import section_195 as s195
from domain.tds import section_195_rates as r195
from domain.tds.section_195 import resolve_section_195

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
LAKH = 1_00_000_00
CRORE = 100 * LAKH
ACTS = {"2020-21": "finance-act-2020-first-schedule.txt", "2021-22": "finance-act-2021-first-schedule.txt", "2022-23": "finance-act-2022.txt",
        "2023-24": "finance-act-2023.txt", "2024-25": "finance-no-2-act-2024.txt"}
YEARS = sorted(ACTS)


def _text(name: str) -> str:
    raw = (SOURCES / name).read_text(encoding="utf-8")
    return " ".join(re.sub(r"(?m)^.*THE GAZETTE OF INDIA EXTRAORDINARY.*$", "", raw).split())


def _part_two(fy: str) -> str:
    text = _text(ACTS[fy])
    start = text.index("PART II RATES FOR DEDUCTION OF TAX AT SOURCE IN CERTAIN CASES")
    return text[start:text.index("PART III", start)]


def _items(fy: str, company: bool) -> dict[str, list[float]]:
    """{the item's own number: the per cents it prints}, for item 1(b)(ii) (any other person) or 2(b) (a company not domestic)."""
    part = _part_two(fy)
    if company:
        block = part[part.index("(b) where the company is not a domestic company"):part.rindex("Surcharge on income-tax")]
        labels = r"(?:x{0,1}(?:ix|iv|v?i{1,3}|v)|x)"
    else:
        start = part.index("(ii) in the case of any other person")
        block = part[start:part.index("2. In the case of a company", start)]
        labels = r"[A-Z]"
    block = re.sub(r"o n i n c o m e b y w a y o f i n t e r e s t p a y a b l e b y", "on income by way of interest payable by", block)      # one item is letter-spaced in the print
    found = {}
    for piece in re.split(rf"(?= \({labels}\) on )", block)[1:]:
        found[re.match(r" \((\w+)\)", piece).group(1)] = [float(x) for x in re.findall(r"([\d.]+) ?per ?cent", piece)]
    return found


@pytest.mark.parametrize("fy", YEARS)
@pytest.mark.parametrize("company", [False, True])
def test_every_flat_rate_is_the_one_at_the_item_the_citation_names(fy, company):
    items, year = _items(fy, company), r195.RATES_BY_FY[fy]
    assert len(items) >= 12, sorted(items)
    for nature, rule in year.natures.items():
        if nature in (r195.NATURE_BUSINESS_PROFITS_NO_PE, r195.NATURE_INTEREST_194LC):
            continue
        ref = re.search(r"2\(b\)\(([ivx]+)\)(?:-\(([ivx]+)\))?" if company else r"1\(b\)\(ii\)\(([A-Z])\)(?:-\(([A-Z])\))?", rule.citation)
        held = rule.company_rate_bps if company and rule.company_rate_bps else rule.rate_bps
        for label in filter(None, ref.groups()):
            assert items[label][-1] * 100 == held, (nature, label, items[label], held)
        assert set(items[ref.group(1)]) <= {held / 100, 50.0}, "the only other rate is the 50% of an agreement made before 1-4-1976"


@pytest.mark.parametrize("fy", YEARS)
def test_a_gain_the_year_charges_at_two_rates_is_named_and_not_worked_out(fy):
    items, year = _items(fy, False), r195.RATES_BY_FY[fy]
    gains = {k: v for k, v in items.items() if len(set(v)) > 1}
    if fy == "2024-25":
        assert list(gains.values()) == [[15.0, 20.0], [10.0, 12.5], [10.0, 12.5], [20.0, 12.5]], "each split at the 23rd day of July, 2024"
        assert "before the 23rd day of July, 2024" in _part_two(fy)
        assert set(year.two_rates) == {"ltcg_112", "ltcg_112a", "stcg_111a"}
    else:
        assert not gains and set(year.two_rates) == {"ltcg_112"}
        assert re.search(r"other long-? ?term capital", _part_two(fy)) and "sub-clause (iii) of clause (c) of sub-section (1) of section 112" in _part_two(fy)
    for nature, words in year.two_rates.items():
        out = resolve_section_195(amount_paise=10 * LAKH, nature=nature, payee_class="foreign_company", fy=fy)
        assert (out.applies, out.tds_paise, out.refusal, out.refusal_detail) == (False, 0, s195.REFUSED_NATURE_HAS_TWO_RATES, words)
        assert "outside this bill" in words and fy in words
    assert set(year.natures) | set(year.two_rates) == set(r195.ALL_NATURES)


def _surcharge(fy: str) -> str:
    part = _part_two(fy)
    return part[part.rindex("Surcharge on income-tax"):]


@pytest.mark.parametrize("fy", YEARS)
def test_each_ladder_is_the_years_own_surcharge_paragraph(fy):
    text, held = _surcharge(fy), {k: [(b.above_paise // LAKH, b.rate_percent) for b in v] for k, v in r195.RATES_BY_FY[fy].surcharge_by_class.items()}
    whole = [(50, 10), (100, 15), (200, 25), (500, 37)]
    for words in ("ten per cent", "fifteen per cent", "twenty-five per cent", "thirty-seven per cent", "exceeds fifty lakh rupees", "exceeds five crore rupees",
                  "at the rate of two per cent", "at the rate of five per cent"):
        assert words in text, words
    assert held["individual_huf"] == held["aop_boi"] == whole
    # The 25% limit of s.115BAC(1A), and the row for an association of companies, only where the paragraph prints them.
    limited = "chargeable to tax under sub-section (1A) of section 115BAC of the Income-tax Act, the rate of surcharge shall not exceed twenty-five per cent" in text
    assert limited == (fy >= "2023-24") and held["individual_huf_s202"] == held["aop_boi_s202"] == (whole[:3] if limited else whole)
    companies = "consisting of only companies as its members" in text
    assert companies == (fy == "2024-25") and held["aop_of_companies"] == (whole[:2] if companies else whole)
    together = "every co-operative society or firm, being a non-resident, calculated at the rate of twelve per cent" in text
    assert together == (fy <= "2021-22") and held["co_operative"] == ([(100, 12)] if together else [(100, 7), (1000, 12)])
    assert held["firm_llp"] == [(100, 12)] and held["foreign_company"] == [(100, 2), (1000, 5)]


@pytest.mark.parametrize("fy", YEARS)
def test_dividend_and_gains_stop_at_fifteen_per_cent_in_every_year(fy):
    text = _surcharge(fy)
    assert re.search(r"including (?:the )?income by way of dividend or income under the provisions of sections? 111A.{0,140}exceeds two crore rupees, but is not covered under", text)
    out = resolve_section_195(amount_paise=6 * CRORE, nature="dividend", payee_class="individual_huf", fy=fy)
    assert (out.base_tax_paise, out.surcharge_paise) == (120 * LAKH, 18 * LAKH)


def test_the_cess_is_four_per_cent_and_leaves_out_only_a_resident():
    old = _text("finance-acts-2020-and-2021-s2-12-cess.txt")
    for act in (old, _text("finance-act-2022.txt"), _text("finance-act-2023.txt"), _text("finance-no-2-act-2024.txt")):
        assert re.search(r"Health and Education Cess on income-tax.{0,3}, calculated at the rate of four per cent\. of such income-tax and surcharge", act)
        assert "is paid to a domestic company and any other person who is resident in India" in act
    assert old.count("four per cent.") == 2 and all(r195.RATES_BY_FY[fy].cess_percent == 4 for fy in YEARS)


@pytest.mark.parametrize("fy, nature, payee, amount, tax", [
    # Worked by hand: base, surcharge, then 4% on both.
    ("2021-22", "royalty", "foreign_company", 10 * LAKH, 1_04_000_00),                      # 10%, no surcharge up to Rs 1 crore
    ("2022-23", "fees_for_technical_services", "individual_huf", 3 * CRORE, 39_00_000_00),  # 30 lakh, 25%, 4%
    ("2023-24", "royalty", "foreign_company", 10 * LAKH, 2_08_000_00),                      # 20% from the Finance Act 2023
    ("2023-24", "other_sums", "foreign_company", 2 * CRORE, 84_86_400_00),                  # 40%: 80 lakh, 2%, 4%
    ("2024-25", "other_sums", "foreign_company", 2 * CRORE, 74_25_600_00),                  # 35%: 70 lakh, 2%, 4%
    ("2021-22", "ltcg_112a", "firm_llp", 2 * CRORE, 23_29_600_00),                          # 10%: 20 lakh, 12%, 4%
])
def test_figures_worked_by_hand(fy, nature, payee, amount, tax):
    out = resolve_section_195(amount_paise=amount, nature=nature, payee_class=payee, fy=fy)
    assert (out.tds_paise, out.fy, out.rates_verified) == (tax, fy, True)


def test_the_time_a_payer_can_still_be_held_in_default_is_the_section_201_words():
    assert "the words “any person, at any time after the expiry of six years” shall be substituted" in _text("finance-no-2-act-2024.txt")
    assert r195.rates_are_verified("2020-21") and not r195.rates_are_verified("2019-20")
