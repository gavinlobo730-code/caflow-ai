"""TDS on residents for FY 2020-21, FY 2021-22 and FY 2022-23, each at the figures of its own Acts (POST-C-110).

Until 28-12-2026 a bill of these years was worked at FY 2026-27's figures. The Finance Act 2025 had raised most limits since, so a
professional fee of Rs 40,000 came back with nothing withheld against Rs 4,000 due.
"""
import re
from datetime import date
from pathlib import Path

import pytest

from domain.tds import section_rates as sr
from domain.tds.tds_computer import TDSComputer

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"
RS = 100
Y20, Y21, Y22, Y23 = (sr.TDS_RATES_BY_FY[fy] for fy in ("2020-21", "2021-22", "2022-23", "2023-24"))


def _words(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def _resolve(section, rupees, fy, on=None, **kw):
    kw.setdefault("is_company", True)
    return TDSComputer().resolve_tds(section, rupees * RS, fy=fy, on=on, **kw)


# ── what each Act changed, read off its text ────────────────────────────────

def test_the_three_years_are_held_and_the_latest_year_did_not_move():
    assert all(y.verified for y in (Y20, Y21, Y22)) and sr.LATEST_VERIFIED_TDS_FY == "2026-27"
    assert [sr.fy_rate_gap(fy) for fy in ("2020-21", "2021-22", "2022-23")] == [None] * 3
    assert "not held" in sr.fy_rate_gap("2019-20")


def test_fy_2022_23_differs_from_the_next_year_only_where_the_finance_act_2023_says():
    changed = {k for k in Y22.sections if Y22.sections[k] != Y23.sections[k]}
    assert changed == {"193", "194B"} and set(Y22.sections) == set(Y23.sections)
    act = _words("finance-act-2023.txt")
    assert 'for the words "in an amount exceeding ten thousand rupees", the words "or from gambling or betting' in act
    assert Y22.sections["194B"].aggregate_threshold_paise is None and Y23.sections["194B"].aggregate_threshold_paise == 10_000 * RS
    memo = _words("finance-bill-2023-memorandum-section-193.txt")
    assert "in dematerialized form and is listed" in memo and "will take effect from 1st April, 2023" in memo
    assert "clause (ix)" in Y22.sections["193"].register_note and "clause (ix)" not in Y23.sections["193"].register_note


def test_the_sections_that_began_inside_a_year_began_on_the_day_their_act_gives():
    for name in ("finance-act-2022-s59-section-194R.txt", "finance-act-2022-s60-section-194S.txt"):
        assert "effect from the 1st day of July, 2022" in _words(name), name
    act_2021 = _words("finance-act-2021-ss50-58-tds-tcs.txt")
    inserted = act_2021[act_2021.index("Insertion of new 54. After section 194P"):]
    assert "inserted with effect from the 1st day of July, 2021" in inserted[:220]
    assert "with effect from the 1st day of October, 2020" in _words("finance-act-2020-ss73-95-tds-tcs.txt")
    assert [(s.payments_before, sorted(s.sections)) for s in Y22.splits] == [(date(2022, 7, 1), ["194R", "194S"])]
    assert [(s.payments_before, sorted(s.sections)) for s in Y21.splits] == [(date(2021, 7, 1), ["194Q"])]
    assert Y20.splits[1].payments_before == date(2020, 10, 1) and list(Y20.splits[1].sections) == ["194O"]
    assert "194R" not in Y21.sections and "194Q" not in Y20.sections


def test_the_cut_of_2020_reaches_the_sections_section_197b_names_and_no_other():
    act = _words("taxation-and-other-laws-act-38-of-2020.txt")
    law = act[act.index('"197B. In case'):]
    law = law[:law.index('these sections.";')]
    assert "14th day of May, 2020" in law and "31st day of March, 2021" in law and "three-fourth of the rate" in law
    named = {m.replace("-", "") for m in re.findall(r"19[34][A-Z-]*", law)}
    held = {sr.parent_of(k, "2020-21") for k in Y20.splits[0].sections} | {"194O"}
    assert held <= named, held - named
    assert {k for k in Y20.sections if sr.parent_of(k, "2020-21") not in held} == {"192", "194B", "206C"}
    for key, full in Y20.splits[0].sections.items():
        now = Y20.sections[key]
        assert (now.individual_rate_bps * 4, now.company_rate_bps * 4) == (full.individual_rate_bps * 3, full.company_rate_bps * 3), key
        assert (now.single_threshold_paise, now.aggregate_threshold_paise) == (full.single_threshold_paise, full.aggregate_threshold_paise), key


def test_the_rates_in_force_of_each_year_are_its_own_part_ii():
    for name in ("finance-act-2020-first-schedule.txt", "finance-act-2021-first-schedule.txt", "finance-act-2022-first-schedule.txt"):
        text = _words(name)
        part = text[text.index("RATES FOR DEDUCTION OF TAX AT SOURCE"):]
        part = part[:part.index("(b) where the person is not resident")]
        assert re.search(r"insurance commission 5 per ?cent", part), name
        assert re.search(r"on any other income 10 per ?cent", part), name
        assert re.search(r"lotteries.{0,70}30 per ?cent", part), name


def test_no_key_is_in_two_splits_of_one_year():
    for fy, year in sr.TDS_RATES_BY_FY.items():
        keys = [k for s in year.splits for k in s.sections]
        assert len(keys) == len(set(keys)), fy
        assert all(k in year.sections for k in keys), fy


# ── what a bill of each year bears ──────────────────────────────────────────

@pytest.mark.parametrize("section, rupees, fy, on, tax", [
    ("194J", 40_000, "2022-23", None, 4_000),          # Rs 30,000 then; Rs 50,000 now, which is how it came back nil
    ("194J", 40_000, "2021-22", None, 4_000),
    ("194H", 16_000, "2022-23", None, 800),            # 5% above Rs 15,000
    ("194C", 40_000, "2020-21", "2020-04-20", 800),    # 2% before the cut
    ("194C", 40_000, "2020-21", "2020-05-13", 800),
    ("194C", 40_000, "2020-21", "2020-05-14", 600),    # 1.5% from it
    ("194J", 40_000, "2020-21", "2021-03-31", 3_000),  # 7.5%
    ("194J(A)", 40_000, "2020-21", "2020-12-01", 600),   # 1.5%
    ("194B", 20_000, "2020-21", "2020-12-01", 6_000),    # 30%: s.197B does not name lottery winnings
])
def test_the_tax_on_one_payment(section, rupees, fy, on, tax):
    assert _resolve(section, rupees, fy, on).tds_paise == tax * RS


def test_a_payee_with_no_pan_kept_the_twenty_per_cent_during_the_cut():
    assert _resolve("194J", 40_000, "2020-21", "2020-12-01", has_pan=False).tds_paise == 8_000 * RS


def test_a_day_is_asked_for_where_the_day_decides():
    with pytest.raises(ValueError, match="14 May 2020.*State the day"):
        _resolve("194C", 40_000, "2020-21")


def test_a_year_that_crosses_the_cut_charges_each_part_at_the_rate_of_its_own_day():
    # Rs 80,000 in April with nothing due, Rs 40,000 in August: the year passes Rs 1,00,000, each part at its own rate.
    out = TDSComputer().resolve_tds("194C", 40_000 * RS, fy_prior_taxable_paise=80_000 * RS, is_company=True, fy="2020-21", on="2020-08-01",
                                    fy_prior_taxable_before_split_paise=80_000 * RS)
    assert out.tds_paise == (80_000 * 2 // 100 + 40_000 * 15 // 1000) * RS


def test_the_interest_limits_of_a_bank_and_a_senior_citizen_hold_across_the_cut():
    bank = _resolve("194A", 45_000, "2020-21", "2020-08-01", threshold_class="bank_deposit")
    senior = _resolve("194A", 45_000, "2020-21", "2020-08-01", threshold_class="bank_deposit_senior")
    assert (bank.applies, bank.tds_paise, bank.threshold_class) == (True, 3_375 * RS, "bank_deposit")   # above Rs 40,000, at 7.5%
    assert (senior.applies, senior.tds_paise) == (False, 0)                                            # within Rs 50,000
    with pytest.raises(ValueError, match="no threshold class"):
        _resolve("194C", 45_000, "2020-21", "2020-08-01", threshold_class="bank_deposit")


def test_two_clauses_in_the_year_of_the_cut_are_worked_by_hand():
    with pytest.raises(ValueError, match="another clause.*by hand"):
        TDSComputer().resolve_tds("194J(B)", 40_000 * RS, fy_prior_taxable_paise=20_000 * RS, is_company=True, fy="2020-21", on="2020-08-01",
                                  fy_prior_taxable_before_split_paise=0, fy_prior_by_key={"194J(A)": 20_000 * RS})
    same = TDSComputer().resolve_tds("194J(B)", 40_000 * RS, fy_prior_taxable_paise=20_000 * RS, is_company=True, fy="2020-21", on="2020-08-01",
                                     fy_prior_taxable_before_split_paise=0, fy_prior_by_key={"194J(B)": 20_000 * RS})
    assert same.tds_paise == 60_000 * 75 // 1000 * RS


# ── a section that began on a day inside the year ───────────────────────────

def test_a_purchase_before_section_194q_began_bears_nothing_even_without_a_pan():
    for has_pan in (True, False):
        out = _resolve("194Q", 60_00_000, "2021-22", "2021-06-30", has_pan=has_pan)
        assert (out.applies, out.tds_paise, out.rate_bps, out.reason) == (False, 0, 0, "not_in_force")


@pytest.mark.parametrize("before, after, charged", [
    (40_00_000, 30_00_000, 20_00_000),    # Rs 70 lakh in the year: the Rs 20 lakh above fifty, all of it from July
    (60_00_000, 30_00_000, 30_00_000),    # the limit was passed in June: every rupee from July and none of June's
    (10_00_000, 30_00_000, 0),            # the year is within the limit
])
def test_what_was_bought_before_july_2021_counts_toward_the_limit_and_is_not_charged(before, after, charged):
    out = TDSComputer().resolve_tds("194Q", after * RS, fy_prior_taxable_paise=before * RS, is_company=True, fy="2021-22", on="2021-08-10",
                                    fy_prior_taxable_before_split_paise=before * RS)
    assert out.tds_paise == charged * RS // 1000


def test_a_benefit_before_july_2022_counts_and_is_not_charged():
    out = TDSComputer().resolve_tds("194R", 5_000 * RS, fy_prior_taxable_paise=18_000 * RS, is_company=True, fy="2022-23", on="2022-09-01",
                                    fy_prior_taxable_before_split_paise=18_000 * RS)
    assert out.tds_paise == 500 * RS, "10% of September's Rs 5,000; the year passed Rs 20,000"


def test_an_operator_deducted_nothing_before_october_2020_and_three_quarters_of_one_per_cent_after():
    assert _resolve("194O", 1_00_000, "2020-21", "2020-09-30").tds_paise == 0
    assert _resolve("194O", 1_00_000, "2020-21", "2020-10-01").tds_paise == 750 * RS
    assert _resolve("194O", 1_00_000, "2021-22").tds_paise == 1_000 * RS


def test_a_section_the_year_had_not_met_says_when_it_begins():
    for section, fy, words in (("194Q", "2020-21", "1 July 2021"), ("194R", "2021-22", "1 July 2022"), ("194S", "2020-21", "1 July 2022"), ("194T", "2022-23", "1 April 2025")):
        with pytest.raises(ValueError, match=words):
            _resolve(section, 60_00_000, fy)


# ── the sentence on the document ────────────────────────────────────────────

def test_the_sentence_names_the_day_and_the_act_that_made_it():
    began = sr.split_note("194Q", "2021-22")
    assert "begins on 1 July 2021 (Finance Act 2021)" in began and "still counts toward the year's limit" in began and "%" not in began
    cut = sr.split_note("194C", "2020-21")
    assert "1% or 2% on a sum credited or paid before 14 May 2020" in cut and "0.75% or 1.5% from that day (section 197B" in cut
    assert "Finance (No. 2) Act 2024" in sr.split_note("194H", "2024-25") and sr.split_note("194C", "2021-22") is None


def test_a_bare_section_does_not_quote_the_uncut_rates_in_the_year_of_the_cut():
    for section in ("194I", "194J"):
        said = sr.rate_gap_for(section, "2020-21")
        assert "%" not in said and f"{section}(a)" in said
    assert "2%" in sr.rate_gap_for("194J", "2021-22")


# ── through the bill's own door ─────────────────────────────────────────────

def test_a_bill_of_the_year_of_the_cut_is_withheld_on_through_the_supplier(monkeypatch):
    from services import vendor_tds
    from tests.e2e_harness import FakeDB
    vendor = {"id": "v1", "client_id": "c1", "name": "Acme Contractors LLP", "pan": "AAAFA1234A", "tds_applicable": True, "tds_section": "194C",
              "is_resident": True}
    monkeypatch.setattr(vendor_tds, "aggregate_so_far", lambda *a, **k: vendor_tds.Aggregate(0, 0, 0))
    out = vendor_tds.resolve_resident_tds(vendor, "194C", 40_000 * RS, "2020-08-10", "f1", FakeDB(), client_id="c1")
    assert out.tds_paise == 600 * RS and "14 May 2020" in out.why
