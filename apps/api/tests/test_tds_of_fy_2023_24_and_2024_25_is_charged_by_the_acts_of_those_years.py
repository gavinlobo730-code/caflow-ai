"""The TDS registry's rows for FY 2023-24 and FY 2024-25 are the 1961 Act as it stood in those years (POST-A-721, part 3).

WHAT WAS WRONG
    The registry held FY 2025-26 and FY 2026-27 only, and substitutes its latest year for one it does not hold. So a deduction of
    FY 2023-24 or FY 2024-25 was worked at FY 2026-27's figures, with a warning: s.194J's ₹50,000 where the year had ₹30,000,
    commission at 2% where the year (or its first half) had 5%, an e-commerce sale at 0.1% where it bore 1%, and a firm's
    payment to its partner charged under s.194T, which did not exist. And in every year insurance commission paid to a firm, an
    LLP, an AOP or a trust was charged the COMPANY's 10%, because the engine asks "not an individual or HUF" where "the rates in
    force" (Part II of the First Schedule) ask "a company".

HOW THE ROWS WERE READ
    The stored print of the 1961 Act is the Act after the Finance Act 2025. Each row is FY 2025-26's with the Finance (No. 2) Act
    2024's and the Finance Act 2025's changes taken back out, the earlier words read from the amending section itself, and the
    Finance Act 2023 read for what it changed from 1 April 2023. Each figure below is pinned twice: to the stored line it was read
    from, and to the constant. The texts are in docs/compliance/sources/income-tax.

WHAT IS NOT HELD, AND SAYS SO
    s.194T in either year (it begins on 1 April 2025). Rent under s.194-I joined on 27-12-2026 (POST-A-873), once two texts gave the
    limit the Finance Act 2025's s.64 replaced without repeating: Rs 2,40,000 for the year.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from domain.tds import section_rates as sr
from domain.tds.residency import deduction_section_refusal
from domain.tds.tds_computer import TDSComputer, pan_is_a_companys
from services import vendor_tds
from tests.e2e_harness import FakeDB
from tests import stores

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


FA23, FA24_INTERIM, FN24, FA25, FA26 = (_text(n) for n in (
    "finance-act-2023.txt", "finance-act-2024-interim.txt", "finance-no-2-act-2024.txt", "finance-act-2025.txt",
    "finance-act-2026-part-2.txt"))
Y23, Y24, Y25, Y26 = (sr.TDS_RATES_BY_FY[y] for y in ("2023-24", "2024-25", "2025-26", "2026-27"))
EARLIER = ("2023-24", "2024-25")
RS = 100
resolve = TDSComputer().resolve_tds


def _between(act: str, start: str, end: str) -> str:
    """One numbered section of an amending Act: from its opening words to the next section's."""
    at = act.index(start)
    return act[at:act.index(end, at + len(start))]


def _row(year, key):
    r = year.sections[key]
    return (r.single_threshold_paise, r.individual_rate_bps, r.company_rate_bps, r.aggregate_threshold_paise)


# ── Which Act's words are the law of which year ───────────────────────────────────────────────────────

def test_the_three_acts_say_when_their_amendments_begin():
    assert "sections 2 to 127 shall come into force on the 1st day of April, 2023" in FA23
    assert "sections 2 to 87 shall be deemed to have come into force on the 1st day of April, 2024" in FN24
    assert "sections 2 to 91, 104 to 120, 125 and 136 shall come into force on the 1st day of April, 2025" in FA25


def test_no_other_deduction_section_the_registry_holds_was_amended_in_the_two_years():
    """The rows not named below are FY 2025-26's unchanged. That rests on these lists: every s.19x the three Acts of the window
    amend. A stored text that gained an amendment would fail here before a row went wrong."""
    amended = lambda act: sorted(set(re.findall(r"[Ii]n section (19[0-9][-A-Z]*) of the Income-tax Act", act)))  # noqa: E731
    assert amended(FA23) == ["192A", "193", "194B", "194BB", "194LC", "194N", "194R", "196A", "197"]
    assert amended(FA24_INTERIM) == []
    assert amended(FN24) == ["192", "193", "194", "194-IA", "194-IB", "194-O", "194C", "194DA", "194G", "194H", "194M", "196B",
                             "196C", "197", "198"]
    # What the three that touch a held key without a figure do: a proviso clause, a sub-clause reference and an Explanation.
    assert "in the proviso, for clause (ix)" in _between(FA23, "84. In section 193", "85. In section 194B")
    assert "“sub-clause (e)”, the words, brackets and letter “or sub-clause (f)” shall be inserted" in _between(
        FN24, "52. In section 194 of the Income-tax Act", "53. In section 194C")
    assert "in the Explanation, in clause (iv)" in _between(FN24, "53. In section 194C", "54. In section 194DA")
    assert "Explanation 2" in _between(FA23, "In section 194R of the Income-tax Act", "In section 196A")


# ── The Finance Act 2025's changes, taken back out ───────────────────────────────────────────────────

def test_interest_on_securities_had_no_general_limit_before_april_2025():
    s56 = _between(FA25, "56. In section 193 of the Income-tax Act", "57. In section 194 of the Income-tax Act")
    assert ("the words “being the amount or the aggregate of amounts exceeding ten thousand rupees during the financial year,” "
            "shall be inserted") in s56
    assert "in clause (v), in sub-clause (a), for the words “five thousand rupees”, the words “ten thousand rupees”" in s56
    assert _row(Y25, "193")[0] == 10_000 * RS
    for year in (Y23, Y24):
        assert _row(year, "193") == (0, 1000, 1000, None)
        assert "no general limit" in year.sections["193"].register_note and "₹5,000" in year.sections["193"].register_note
    assert resolve("193", 1_000 * RS, fy="2024-25").tds_paise == 100 * RS
    assert resolve("193", 1_000 * RS, fy="2025-26").tds_paise == 0


@pytest.mark.parametrize("number, section, following, key, old_words, old_limit, new_limit", [
    ("57", "194", "58. In section 194A", "194", "“five thousand rupees”, the words “ten thousand rupees”", 5_000, 10_000),
    ("61", "194D", "62. In section 194G", "194D", "“fifteen thousand rupees”, the words “twenty thousand rupees”", 15_000, 20_000),
    ("62", "194G", "63. In section 194H", "194G", "“fifteen thousand rupees”, the words “twenty thousand rupees”", 15_000, 20_000),
    ("63", "194H", "64. In section 194-I", "194H", "“fifteen thousand rupees”, the words “twenty thousand rupees”", 15_000, 20_000),
    ("65", "194J", "66. In section 194K", "194J", "“thirty thousand rupees” wherever they occur, the words “fifty thousand rupees”",
     30_000, 50_000),
    ("65", "194J", "66. In section 194K", "194J(A)", "“thirty thousand rupees” wherever they occur", 30_000, 50_000),
    ("65", "194J", "66. In section 194K", "194J(B)", "“thirty thousand rupees” wherever they occur", 30_000, 50_000),
    ("66", "194K", "67. In section 194LA", "194K", "“five thousand rupees”, the words “ten thousand rupees”", 5_000, 10_000),
    ("67", "194LA", "68. In section 194LBC", "194LA", "“two lakh and fifty thousand rupees”, the words “five lakh rupees”",
     2_50_000, 5_00_000),
])
def test_a_limit_the_finance_act_2025_raised_is_the_earlier_one_in_the_two_years(number, section, following, key, old_words,
                                                                                  old_limit, new_limit):
    assert old_words in _between(FA25, f"{number}. In section {section} of the Income-tax Act", following)
    assert Y25.sections[key].single_threshold_paise == new_limit * RS
    for year in (Y23, Y24):
        row = year.sections[key]
        assert row.single_threshold_paise == old_limit * RS and row.aggregate_threshold_paise == old_limit * RS, (year.fy, key)
        assert row.parent_section == Y25.sections[key].parent_section


def test_interest_other_than_on_securities_took_forty_fifty_and_five_thousand():
    s58 = _between(FA25, "58. In section 194A of the Income-tax Act", "59. In section 194B of the Income-tax Act")
    assert "(i) for the words “forty thousand rupees”, wherever they occur, the words “fifty thousand rupees” shall be substituted" in s58
    assert "(ii) in sub-clause (d), for the words “five thousand rupees”, the words “ten thousand rupees” shall be substituted" in s58
    assert "(B) for the words “fifty thousand rupees”, the words “one lakh rupees” shall be substituted" in s58
    for year in (Y23, Y24):
        row = year.sections["194A"]
        assert (row.single_threshold_paise, row.aggregate_threshold_paise) == (5_000 * RS, 5_000 * RS)
        assert row.class_thresholds_paise == {"bank_deposit": 40_000 * RS, "bank_deposit_senior": 50_000 * RS}
        assert sr.class_thresholds_in_force(year.fy) is True
    assert Y25.sections["194A"].class_thresholds_paise == {"bank_deposit": 50_000 * RS, "bank_deposit_senior": 1_00_000 * RS}
    assert sr.class_thresholds_in_force("2019-20") is False, "a year not held still ignores a class: its figures are another year's"


def test_winnings_were_tested_on_the_years_aggregate_until_april_2025():
    s85 = _between(FA23, "85. In section 194B of the Income-tax Act", "Provided further that nothing contained in this section")
    assert ('for the words "in an amount exceeding ten thousand rupees", the words "or from gambling or betting of any form or '
            'nature whatsoever, being the amount or the aggregate of amounts exceeding ten thousand rupees during the financial '
            'year" shall be substituted') in s85
    s59 = _between(FA25, "59. In section 194B of the Income-tax Act", "60. In section 194BB")
    assert "for the words “or the aggregate of amounts”, the words “in respect of a single transaction” shall be substituted" in s59
    assert "the words “during the financial year” shall be omitted" in s59
    for year in (Y23, Y24):
        assert _row(year, "194B") == (10_000 * RS, 3000, 3000, 10_000 * RS)
    assert _row(Y25, "194B") == (10_000 * RS, 3000, 3000, None)
    second = dict(taxable_paise=6_000 * RS, fy_prior_taxable_paise=6_000 * RS, fy_prior_tds_paise=0)
    assert resolve("194B", fy="2024-25", **second).tds_paise == 3_600 * RS, "two winnings of ₹6,000 are ₹12,000 in the year"
    assert resolve("194B", fy="2025-26", **second).tds_paise == 0, "from April 2025 each transaction is tested alone"


def test_the_rows_no_act_of_the_window_touched_are_fy_2025_26s():
    for key in ("192", "194C", "194J(BA)", "194Q", "194R", "194S", "206C"):
        assert Y23.sections[key] == Y25.sections[key] and Y24.sections[key] == Y25.sections[key], key
    assert sorted(Y23.sections) == sorted(Y24.sections) == sorted(set(Y25.sections) - {"194T"})


# ── "The rates in force": Part II of the First Schedule ──────────────────────────────────────────────

def _part_two(act: str) -> tuple[str, str]:
    """(a person other than a company, a company) of Part II's resident rates."""
    start = act.index("RATES FOR DEDUCTION OF TAX AT SOURCE IN CERTAIN CASES")
    other = act.index("In the case of a person other than a company", start)
    company = act.index("In the case of a company", other + 40)
    return act[other:company], act[company:company + 900]


@pytest.mark.parametrize("act, fy, commission", [(FA23, "2023-24", "5 per cent."), (FN24, "2024-25", "5 per cent."),
                                                 (FA25, "2025-26", "2 per cent."), (FA26, "2026-27", "2%")])
def test_insurance_commission_is_the_rate_in_force_and_a_companys_rate_is_a_companys_only(act, fy, commission):
    other, company = _part_two(act)
    rate = re.escape(commission)   # the rate column is printed beside the item's first line, so it can fall inside its words
    assert re.search(rf"\(v\) on income by way of insurance (commission {rate};|{rate}; commission)", other)
    assert "(v) on any other income 10" in company and "where the company is a domestic company" in company
    # Interest other than on securities and winnings, for either kind of payee: 10% and 30% (the rate column is printed beside the
    # first line of each item, so it falls inside the item's words).
    for part in (other, company):
        assert re.search(r"\(i\) on income by way of interest other than[^;]{0,40}10( per cent\.|%);", part)
        assert re.search(r"\(ii\) on income by way of winnings from[^;]{0,30}30( per cent\.|%);", part)
    row = sr.TDS_RATES_BY_FY[fy].sections["194D"]
    assert (row.individual_rate_bps, row.company_rate_bps) == (500 if commission.startswith("5") else 200, 1000)
    assert row.second_rate_is_a_companys_only is True
    assert [k for k, r in sr.TDS_RATES_BY_FY[fy].sections.items() if r.second_rate_is_a_companys_only] == ["194D"]


def test_part_two_names_the_sections_that_deduct_at_the_rates_in_force():
    for act in (FA23, FN24, FA25):
        assert ("under the provisions of sections 193, 194A, 194B, 194BA, 194BB, 194D, 194LBA, 194LBB, 194LBC and 195 of the "
                "Income-tax Act, tax is to be deducted at the rates in force") in act
        other, _ = _part_two(act)
        assert re.search(r"\(vi\) on income by way of interest payable[^;]{0,12}10 per cent\.;", other), "interest on securities"
    for year in (Y23, Y24):
        assert (year.sections["193"].individual_rate_bps, year.sections["194A"].individual_rate_bps,
                year.sections["194B"].individual_rate_bps) == (1000, 1000, 3000)
        assert (year.sections["193"].company_rate_bps, year.sections["194A"].company_rate_bps,
                year.sections["194B"].company_rate_bps) == (1000, 1000, 3000)


@pytest.mark.parametrize("fy, firm_rate", [("2023-24", 5), ("2024-25", 5), ("2025-26", 2), ("2026-27", 2)])
def test_insurance_commission_to_a_firm_bears_the_rate_of_a_person_other_than_a_company(fy, firm_rate):
    """What was wrong in every year: `is_company_pan` is true of any PAN that is not an individual's or an HUF's, so a firm, an LLP,
    an AOP and a trust were charged the company's 10%."""
    paid = 1_00_000 * RS
    firm = resolve("194D", paid, fy=fy, is_company=True, payee_is_a_company=pan_is_a_companys("AAAFK1234F"))
    assert firm.tds_paise == paid * firm_rate // 100 and firm.is_company_rate is False
    company = resolve("194D", paid, fy=fy, is_company=True, payee_is_a_company=pan_is_a_companys("AAACK1234F"))
    assert company.tds_paise == paid * 10 // 100
    assert resolve("194D", paid, fy=fy, is_company=True).tds_paise == paid * 10 // 100, "a caller that does not say keeps the old answer"
    # Every other section's second rate reaches a firm as before: s.194C's 2% is "any person other than an individual or a HUF".
    assert resolve("194C", paid, fy=fy, is_company=True, payee_is_a_company=False).tds_paise == paid * 2 // 100


def test_a_pan_says_whether_its_holder_is_a_company():
    assert pan_is_a_companys("AAACK1234F") is True
    assert pan_is_a_companys("AAAFK1234F") is False and pan_is_a_companys("AAAPK1234F") is False
    assert pan_is_a_companys(None) is None and pan_is_a_companys("") is None


def test_the_bill_path_charges_a_firms_insurance_commission_at_the_firms_rate():
    firm = {"id": "V1", "pan": "AAAFK1234F", "tds_section": "194D"}
    assert vendor_tds.resolve_resident_tds(firm, "194D", 1_00_000 * RS, "2026-08-10", "F", stores.CURRENT).tds_paise == 2_000 * RS
    assert vendor_tds.resolve_resident_tds(firm, "194D", 1_00_000 * RS, "2024-08-10", "F", stores.CURRENT).tds_paise == 5_000 * RS
    company = {**firm, "pan": "AAACK1234F"}
    assert vendor_tds.resolve_resident_tds(company, "194D", 1_00_000 * RS, "2026-08-10", "F", stores.CURRENT).tds_paise == 10_000 * RS


# ── The Finance (No. 2) Act 2024's three rates, from 1 October 2024 ──────────────────────────────────

def test_the_three_rates_changed_on_the_first_of_october_2024():
    s56 = _between(FN24, "56. In section 194G of the Income-tax Act", "57. In section 194H of the Income-tax Act")
    s57 = _between(FN24, "57. In section 194H of the Income-tax Act", "58. In section 194-IA of the Income-tax Act")
    for section in (s56, s57):
        assert "for the words “five per cent.”, the" in section
        assert "words “two per cent.” shall be substituted with effect from the 1st day of October, 2024." in section
    s61 = _between(FN24, "61. In section 194-O of the Income-tax Act", "62. After section 194S of the Income-tax Act")
    assert "“one per cent.”, the figures and word “0.1 per cent.” shall be substituted with effect" in s61
    assert "from the 1st day of October, 2024." in s61
    assert sr.TDS_RATE_SPLIT_2024 == date(2024, 10, 1)
    assert Y24.splits[0].payments_before == date(2024, 10, 1)
    assert sorted(Y24.splits[0].sections) == ["194G", "194H", "194O"]
    assert Y23.splits == Y25.splits == Y26.splits == ()
    for key, before, after in (("194G", 500, 200), ("194H", 500, 200), ("194O", 100, 10)):
        assert Y23.sections[key].individual_rate_bps == Y23.sections[key].company_rate_bps == before
        assert Y24.splits[0].sections[key].individual_rate_bps == Y24.splits[0].sections[key].company_rate_bps == before
        assert Y24.sections[key].individual_rate_bps == Y24.sections[key].company_rate_bps == after
        assert Y25.sections[key].individual_rate_bps == after
        assert sr.split_for(key, "2024-25") == (date(2024, 10, 1), Y24.splits[0].sections[key])
        assert sr.split_for(key, "2023-24") is None and sr.split_for(key, "2025-26") is None
        assert sr.rule_on(key, "2024-25", "2024-09-30").individual_rate_bps == before
        assert sr.rule_on(key, "2024-25", date(2024, 10, 1)).individual_rate_bps == after
    assert sr.split_for("194C", "2024-25") is None
    assert "1%" in Y23.sections["194O"].register_note and "0.1%" in Y24.sections["194O"].register_note
    assert Y24.sections["194O"].no_pan_rate_bps == Y23.sections["194O"].no_pan_rate_bps == 500


@pytest.mark.parametrize("section, paid, before, after", [("194H", 50_000, 2_500, 1_000), ("194G", 50_000, 2_500, 1_000),
                                                           ("194O", 1_00_000, 1_000, 100)])
def test_a_sum_bears_the_rate_of_the_day_it_was_credited_or_paid(section, paid, before, after):
    assert resolve(section, paid * RS, fy="2024-25", on="2024-09-30").tds_paise == before * RS
    assert resolve(section, paid * RS, fy="2024-25", on=date(2024, 10, 1)).tds_paise == after * RS
    assert resolve(section, paid * RS, fy="2023-24").tds_paise == before * RS, "FY 2023-24 has one rate and needs no day"
    assert resolve(section, paid * RS, fy="2025-26").tds_paise == after * RS


def test_a_year_with_two_rates_is_refused_without_the_day_and_says_both_rates():
    with pytest.raises(ValueError) as refused:
        resolve("194H", 50_000 * RS, fy="2024-25")
    said = str(refused.value)
    assert said.startswith(sr.split_note("194H", "2024-25")) and said.endswith("State the day this sum was credited or paid.")
    assert sr.split_note("194H", "2024-25") == (
        "FY 2024-25 has two rates for section 194H: 5% on a sum credited or paid before 1 October 2024 and 2% from that day "
        "(Finance (No. 2) Act 2024). Each sum bears the rate of its own day.")
    assert "1% on a sum" in sr.split_note("194O", "2024-25") and "0.1% from that day" in sr.split_note("194O", "2024-25")
    assert sr.split_note("194H", "2025-26") is None and sr.split_note("194C", "2024-25") is None


def test_the_years_tax_is_each_part_at_the_rate_of_its_own_day():
    """₹1,00,000 of commission before October (₹5,000 withheld at 5%) and ₹50,000 after it: the year owes 5,000 + 1,000. Priced
    whole at the later 2% the year would owe ₹3,000, less than was already withheld, and the October sum would bear nothing."""
    later = resolve("194H", 50_000 * RS, fy="2024-25", on="2024-10-15", fy_prior_taxable_paise=1_00_000 * RS,
                    fy_prior_tds_paise=5_000 * RS, fy_prior_taxable_before_split_paise=1_00_000 * RS)
    assert later.tds_paise == 1_000 * RS and later.rate_bps == 200
    # The earlier sums a later one brings over the limit bear the rate of THEIR days: ₹10,000 in June (under ₹15,000, nothing
    # withheld) and ₹10,000 in November.
    crossing = resolve("194H", 10_000 * RS, fy="2024-25", on="2024-11-05", fy_prior_taxable_paise=10_000 * RS,
                       fy_prior_tds_paise=0, fy_prior_taxable_before_split_paise=10_000 * RS)
    assert crossing.tds_paise == (500 + 200) * RS
    under = resolve("194H", 10_000 * RS, fy="2024-25", on="2024-11-05", fy_prior_taxable_paise=4_000 * RS,
                    fy_prior_taxable_before_split_paise=4_000 * RS)
    assert under.applies is False and under.tds_paise == 0, "₹14,000 in the year is not over ₹15,000"
    both_after = resolve("194H", 20_000 * RS, fy="2024-25", on="2024-12-01", fy_prior_taxable_paise=20_000 * RS,
                         fy_prior_tds_paise=400 * RS, fy_prior_taxable_before_split_paise=0)
    assert both_after.tds_paise == 400 * RS


def test_what_a_year_with_two_rates_cannot_work_out_is_refused_in_words():
    with pytest.raises(ValueError, match="how much of it was credited or paid before that day has to be stated"):
        resolve("194H", 50_000 * RS, fy="2024-25", on="2024-10-15", fy_prior_taxable_paise=1_00_000 * RS)
    with pytest.raises(ValueError, match="has no threshold class"):
        resolve("194H", 50_000 * RS, fy="2024-25", on="2024-10-15", threshold_class="bank_deposit")


def test_a_certificate_in_a_year_with_two_rates_lowers_the_rate_up_to_its_amount():
    """POST-A-873: ₹1,00,000 of commission before the day (5%) and ₹1,00,000 after it (2%)."""
    ask = dict(taxable_paise=1_00_000 * RS, fy="2024-25", on="2024-11-15", fy_prior_taxable_paise=1_00_000 * RS,
               fy_prior_taxable_before_split_paise=1_00_000 * RS, certificate_rate_bps=100)
    whole = resolve("194H", certified_base_paise=2_00_000 * RS, **ask)
    assert whole.tds_paise == 2_000 * RS and whole.certificate_rate_bps == 100 and not whole.uncertified_part_is_a_ceiling
    # it reached half: the other half is taken at 5% first, which cannot be too low, and the answer says it may be too high
    half = resolve("194H", certified_base_paise=1_00_000 * RS, **ask)
    assert half.tds_paise == (1_000 + 5_000) * RS and half.uncertified_part_is_a_ceiling is True
    cert = SimpleNamespace(certificate_no="CERT1", rate_bps=100, ceiling_paise=1_00_000 * RS)
    said = vendor_tds._certificate_sentence(half, cert, 2_00_000 * RS, "2024-25")
    assert "rate changed during the year" in said and "may over-deduct" in said
    assert "over-deduct" not in vendor_tds._certificate_sentence(whole, cert, 2_00_000 * RS, "2024-25")
    # a year whose sums are all on one side of the day holds one rate, so the figure is exact
    one_side = resolve("194H", 1_00_000 * RS, fy="2024-25", on="2024-11-15", certified_base_paise=40_000 * RS, certificate_rate_bps=100)
    assert one_side.tds_paise == (400 + 1_200) * RS and one_side.uncertified_part_is_a_ceiling is False
    early = resolve("194H", 1_00_000 * RS, fy="2024-25", on="2024-06-15", certified_base_paise=40_000 * RS, certificate_rate_bps=100)
    assert early.tds_paise == (400 + 3_000) * RS and early.uncertified_part_is_a_ceiling is False


def test_without_a_pan_the_floor_is_taken_on_each_side_of_the_day():
    assert resolve("194H", 50_000 * RS, fy="2024-25", on="2024-10-15", has_pan=False).tds_paise == 10_000 * RS
    assert resolve("194O", 1_00_000 * RS, fy="2024-25", on="2024-06-01", has_pan=False).tds_paise == 5_000 * RS
    assert resolve("194O", 1_00_000 * RS, fy="2024-25", on="2024-12-01", has_pan=False).tds_paise == 5_000 * RS


# ── What neither year holds ──────────────────────────────────────────────────────────────────────────

def test_section_194t_begins_in_april_2025_and_is_refused_with_that_reason_before_it():
    s62 = _between(FN24, "62. After section 194S of the Income-tax Act", "63. In section 196B")
    assert "inserted with effect from the 1st day of April, 2025, namely" in s62
    assert "deduct income-tax thereon at the rate of ten per cent." in s62
    assert "does not exceed twenty thousand rupees during the financial year" in s62
    assert sr.SECTION_194T_FIRST_FY == "2025-26" and "194T" in Y25.sections
    for fy in EARLIER:
        assert "194T" not in sr.TDS_RATES_BY_FY[fy].sections
        reason = sr.not_held_reason("194t", fy)
        assert reason.startswith("Section 194T begins on 1 April 2025") and fy in reason
        assert deduction_section_refusal("194T", fy) == reason
        with pytest.raises(ValueError) as refused:
            resolve("194T", 50_000 * RS, fy=fy)
        assert str(refused.value) == reason
    assert sr.not_held_reason("194T", "2025-26") is None and sr.not_held_reason("194C", "2024-25") is None


def test_rent_of_the_two_years_has_one_limit_for_the_year_and_no_month():
    s64 = _between(FA25, "64. In section 194-I of the Income-tax Act", "65. In section 194J of the Income-tax Act")
    assert "for the first proviso, the following" in s64 and "does not exceed fifty thousand rupees" in s64 and "lakh" not in s64
    bill = " ".join((SOURCES / "finance-bill-2019-interim.txt").read_text(encoding="utf-8").split())
    assert "the words “two hundred and forty thousand rupees” shall be substituted" in bill
    speech = " ".join((SOURCES / "budget-speech-2025-26-tds-on-rent.txt").read_text(encoding="utf-8").split())
    assert "annual limit of ` 2.40 lakh for TDS on rent is being increased" in speech and "2,40,000/- during the 50,000/- per month or part 194-I Rent financial year" in speech
    for fy, year in (("2023-24", Y23), ("2024-25", Y24)):
        for key, bps in (("194I", 1000), ("194I(A)", 200), ("194I(B)", 1000)):
            assert _row(year, key) == (2_40_000 * RS, bps, bps, 2_40_000 * RS)
            assert not sr.is_monthly(key, fy) and sr.is_monthly(key, "2025-26") and sr.not_held_reason(key, fy) is None
            # The bare key says nothing of which rent it is, so it is asked and never withheld on (POST-A-998).
            assert (deduction_section_refusal(key, fy) is None) == (key != "194I")
        # ₹60,000 a month: over the later month's limit from the first, and nothing in either year until the fifth month passes ₹2,40,000
        assert resolve("194I(B)", 60_000 * RS, fy=fy, fy_prior_taxable_paise=1_80_000 * RS).tds_paise == 0
        assert resolve("194I(B)", 60_000 * RS, fy=fy, fy_prior_taxable_paise=2_40_000 * RS).tds_paise == 30_000 * RS, "the whole year's rent at 10%"
        assert resolve("194I(A)", 3_00_000 * RS, fy=fy).tds_paise == 6_000 * RS


# ── The years are held, read and say so ──────────────────────────────────────────────────────────────

def test_both_years_are_held_and_verified_and_the_latest_verified_year_did_not_move():
    for fy in EARLIER:
        assert sr.tds_rates_for(fy) is sr.TDS_RATES_BY_FY[fy] and sr.tds_rates_for(fy).fy == fy
        assert sr.rates_are_verified(fy) is True and sr.fy_rate_gap(fy) is None
    assert sr.LATEST_VERIFIED_TDS_FY == "2026-27"
    assert sr.rates_are_verified("2019-20") is False and "2019-20" in sr.fy_rate_gap("2019-20")


def test_a_professional_fee_of_forty_thousand_is_charged_in_the_years_that_had_thirty():
    for fy in EARLIER:
        assert resolve("194J", 40_000 * RS, fy=fy).tds_paise == 4_000 * RS
        assert resolve("194J", 30_000 * RS, fy=fy).tds_paise == 0, "not over ₹30,000"
        assert "₹30,000" in sr.aggregate_note("194J(B)", fy)
    assert resolve("194J", 40_000 * RS, fy="2025-26").tds_paise == 0
    assert "₹50,000" in sr.aggregate_note("194J(B)", "2025-26")


# ── Through the bill path and the typed register ─────────────────────────────────────────────────────

FIRM, CLIENT, VENDOR = "F1", "C1", "00000000-0000-4000-8000-0000000000ab"


def _agent_with_an_earlier_bill(day: str, taxable_rs: int, withheld_rs: int):
    db = FakeDB()
    vendor = db.seed("vendors", {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Mehta Agencies", "pan": "AAKPM1234F",
                                 "tds_section": "194H", "tds_applicable": True, "is_active": True,
                                 "residential_status": "resident"})
    db.seed("purchase_bills", {"id": "b1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "bill_date": day,
                               "taxable_amount_paise": taxable_rs * RS, "total_paise": taxable_rs * RS, "tds_paise": withheld_rs * RS,
                               "tds_section": "194H", "tds_advance_adjusted_paise": 0, "status": "received", "deleted_at": None})
    return db, vendor


def test_a_bill_after_the_day_keeps_the_earlier_bills_at_the_earlier_rate():
    db, vendor = _agent_with_an_earlier_bill("2024-06-10", 1_00_000, 5_000)
    got = vendor_tds.resolve_resident_tds(vendor, "194H", 50_000 * RS, "2024-10-15", FIRM, db, None, client_id=CLIENT)
    assert got.tds_paise == 1_000 * RS and got.rate_bps == 200
    assert "₹1,00,000 credited or paid before 1 October 2024 and ₹50,000 from that day, each at the rate of its own day" in got.why
    assert sr.split_note("194H", "2024-25") in got.why
    alone = vendor_tds.resolve_resident_tds(vendor, "194H", 50_000 * RS, "2024-06-20", FIRM, FakeDB(), None, client_id=CLIENT)
    assert alone.tds_paise == 2_500 * RS and alone.rate_bps == 500 and sr.split_note("194H", "2024-25") in alone.why


def test_two_bills_after_the_day_are_one_rate():
    db, vendor = _agent_with_an_earlier_bill("2024-11-10", 1_00_000, 2_000)
    got = vendor_tds.resolve_resident_tds(vendor, "194H", 50_000 * RS, "2024-12-15", FIRM, db, None, client_id=CLIENT)
    assert got.tds_paise == 1_000 * RS


def test_the_same_bills_in_a_year_with_one_rate_are_unchanged():
    db, vendor = _agent_with_an_earlier_bill("2025-06-10", 1_00_000, 2_000)
    got = vendor_tds.resolve_resident_tds(vendor, "194H", 50_000 * RS, "2025-10-15", FIRM, db, None, client_id=CLIENT)
    assert got.tds_paise == 1_000 * RS and "at 2% on the year's aggregate of ₹1,50,000" in got.why
    assert "two rates" not in got.why


def test_the_typed_register_divides_a_payees_year_at_the_day():
    from domain.tds import manual_register
    db = FakeDB()
    pan = "AAKPM1234F"
    for rid, day, paid, tax in (("d1", "2024-06-10", 1_00_000, 5_000), ("d2", "2024-10-20", 40_000, 800)):
        db.seed("tds_deductions", {"id": rid, "firm_id": FIRM, "client_id": CLIENT, "deductee_pan": pan, "section": "194H",
                                   "transaction_date": day, "payment_amount_paise": paid * RS, "tds_paise": tax * RS,
                                   "purchase_bill_id": None, "purchase_payment_id": None, "vendor_id": None})
    on = date(2024, 12, 1)
    assert manual_register.prior_manual_aggregate(db, firm_id=FIRM, client_id=CLIENT, section="194H", deductee_pan=pan, on=on) == (
        1_40_000 * RS, 5_800 * RS)
    assert manual_register.prior_manual_before(db, firm_id=FIRM, client_id=CLIENT, section="194H", deductee_pan=pan, on=on,
                                               before=sr.TDS_RATE_SPLIT_2024) == 1_00_000 * RS
    import routers.tds_workspace as mod
    body = {"client_id": CLIENT, "deductee_name": "Mehta Agencies", "deductee_pan": pan, "section": "194H",
            "payment_amount_paise": 50_000 * RS, "transaction_date": "2024-12-01"}
    resolved = mod._resolve_manual_deduction(db, FIRM, CLIENT, body)
    assert resolved["explain"]["tds_paise"] == 1_000 * RS, "5,000 + 800 + 1,000 on 1,00,000 at 5% and 90,000 at 2%"
    assert sr.split_note("194H", "2024-25") in resolved["explain"]["gaps"] + resolved["explain"].get("gap_messages", [])


def test_the_calculator_takes_the_day_and_refuses_such_a_year_without_it():
    from fastapi import HTTPException
    from routers.tds import TDSAmountRequest, compute_tds_amount, list_tds_sections
    user = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner"}
    with pytest.raises(HTTPException) as refused:
        compute_tds_amount(TDSAmountRequest(section="194H", payment_amount_paise=50_000 * RS, pan="ABCPE1234F", fy="2024-25"), user)
    assert refused.value.status_code == 400 and refused.value.detail.endswith("State the day this sum was credited or paid.")
    said = compute_tds_amount(TDSAmountRequest(section="194H", payment_amount_paise=50_000 * RS, pan="ABCPE1234F", fy="2024-25",
                                               payment_date="2024-06-01"), user)["data"]
    assert said["tds_paise"] == 2_500 * RS and said["two_rates_note"] == sr.split_note("194H", "2024-25")
    assert said["rates_verified"] is True and said["rate_gap"] is None
    with pytest.raises(HTTPException) as unknown:
        compute_tds_amount(TDSAmountRequest(section="999Z", payment_amount_paise=50_000 * RS, pan="ABCPE1234F"), user)
    assert unknown.value.detail == "Unknown TDS section: 999Z"
    listed = {s["section"]: s for s in list_tds_sections(fy="2024-25", user=user)["data"]["sections"]}
    assert listed["194H"]["two_rates_note"] == sr.split_note("194H", "2024-25") and listed["194C"]["two_rates_note"] is None
    assert "194T" not in listed and "194I" in listed
