"""West Bengal's professional tax on a salary, off the State's two Schedules (POST-A-884).

THE TEXTS, in docs/compliance/sources/state-professional-tax/. Notification 1607-F.T. of 16-09-2026, Part A serial 1: nil to Rs 20,000 a
month, Rs 100 to Rs 30,000, Rs 140 to Rs 50,000, Rs 170 to Rs 1,00,000, Rs 208 above, "with effect from 01.10.2026". Before it, the Schedule
effective from 1-4-2014 as last changed from 1-8-2016: nil to Rs 10,000, then Rs 110, 130, 150 and 200.

WHAT WAS WRONG. Until 17-12-2026 the product used the older table with no text behind it; from then a run deducted nothing in West Bengal
and named the gap. Nothing here is read back off the code: each figure is the notification's own.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

import routers.payroll as P
from services.payroll import pt_schedule, run_builder, run_release
from domain.payroll import professional_tax as pt
from tests.test_salary_from_another_employer_is_taken_into_the_years_tax import CLIENT, EMP, FIRM, USER, world  # noqa: F401 (a fixture)

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-professional-tax"
SEPTEMBER, OCTOBER = date(2026, 9, 30), date(2026, 10, 31)


@pytest.mark.parametrize("salary, tax", [
    (0, 0), (20_000_00, 0), (20_000_01, 100_00), (30_000_00, 100_00), (30_000_01, 140_00), (50_000_00, 140_00), (50_000_01, 170_00),
    (1_00_000_00, 170_00), (1_00_000_01, 208_00), (9_00_000_00, 208_00)])
def test_from_october_2026_the_new_schedules_bands_with_each_limit_in_its_own_band(salary, tax):
    assert pt_schedule._compute_pt(salary, "WB", month=10, on=OCTOBER) == tax
    assert pt_schedule._compute_pt(salary, "wb", month=2, on=date(2027, 2, 28)) == tax, "and no month is dearer than another"


@pytest.mark.parametrize("salary, tax", [
    (10_000_00, 0), (10_000_01, 110_00), (15_000_00, 110_00), (15_000_01, 130_00), (25_000_00, 130_00), (25_000_01, 150_00),
    (40_000_00, 150_00), (40_000_01, 200_00)])
def test_a_wage_month_before_it_is_worked_by_the_older_schedule(salary, tax):
    assert pt_schedule._compute_pt(salary, "WB", month=9, on=SEPTEMBER) == tax


def test_the_bands_are_the_notifications_own_words():
    text = (SOURCES / "west-bengal-1607-ft-2026-09-16-new-schedule.txt")
    if not text.is_file():
        pytest.skip("the documents are not in this checkout")
    flat = re.sub(r"\s+", " ", text.read_text(encoding="utf-8"))
    for words in ("Employees earning monthly salary or a) Not exceeding Rs. 20,000 NIL", "but not exceeding Rs. 100 per month",
                  "Rs. 140 per month", "Rs. 170 per month", "Above Rs. 1,00,000 Rs. 208 per month"):
        assert words in flat, words
    assert re.search(r"will come into force with effect from 01\.10\.2026", flat)


# ── the year's figure, which section 16(iii) allows ──────────────────────────────────────────────────────────────────────────────────

def test_the_year_the_rates_changed_in_is_six_months_of_each():
    """Rs 35,000 a month in FY 2026-27: Rs 150 for April to September and Rs 140 for October to March, whichever month is run."""
    for run_month, on in ((5, date(2026, 5, 31)), (10, OCTOBER), (3, date(2027, 3, 31))):
        year = pt_schedule._annual_pt_paise(monthly_gross_paise=35_000_00, run_month_gross_paise=35_000_00, state="WB", gender=None,
                                  firm_slabs=None, on=on, run_month=run_month, months_employed_in_fy=12)
        assert year == 6 * 150_00 + 6 * 140_00, run_month
    joined_in_january = pt_schedule._annual_pt_paise(monthly_gross_paise=35_000_00, run_month_gross_paise=35_000_00, state="WB", gender=None,
                                           firm_slabs=None, on=date(2027, 1, 31), run_month=1, months_employed_in_fy=3)
    assert joined_in_january == 3 * 140_00


def test_no_months_tax_passes_the_ceiling_of_article_276():
    """Article 276(2): Rs 2,500 a person a year, in every state and every version held."""
    for state, held in pt.BUILT_IN_SCHEDULES.items():
        for band in (b for s in held for b in (*s.bands, *(s.women or ()))):
            february = band.tax_paise if band.february_paise is None else band.february_paise
            assert 11 * band.tax_paise + february <= 2_500_00, (state, band)


# ── what a run says ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _emp_in_west_bengal(db, **over):
    db.rows("payroll_employees")[0].update({"pt_applicable": True, "pt_state": "WB", "basic_paise": 35_000_00, **over})


def _run(db, month):
    y, m = month.split("-")
    db.rows("attendance")[0].update(month=int(m), year=int(y))
    out = P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=month), USER)
    assert out["success"] is True, out
    run = next(r for r in db.rows("payroll_runs") if r["id"] == out["data"]["id"])
    slip = next(s for s in db.rows("payroll_slips") if s["run_id"] == run["id"])
    return slip, [g for g in out["data"]["statutory_gaps"] if "professional tax" in g], [
        g for g in run_release._release_gaps(db, FIRM, run) if "professional tax" in g]


def test_an_october_run_deducts_the_new_rate_and_has_nothing_to_say(world):  # noqa: F811
    _emp_in_west_bengal(world)
    slip, said, at_release = _run(world, "2026-10")
    assert slip["pt_paise"] == 140_00 and said == [] and at_release == []


def test_a_september_run_deducts_the_older_rate_and_says_which_copy_it_came_from(world):  # noqa: F811
    _emp_in_west_bengal(world)
    slip, said, at_release = _run(world, "2026-09")
    assert slip["pt_paise"] == 150_00
    assert len(said) == 1 and said == at_release
    assert "older rates" in said[0] and "August 2016" in said[0] and "01 Oct 2026" in said[0]


def test_an_employee_the_ca_unticked_is_charged_nothing_and_nothing_is_said(world):  # noqa: F811
    """A person employed for 180 days or fewer, or with a disability and the certificate, is outside it on facts only the CA has."""
    _emp_in_west_bengal(world, pt_applicable=False)
    slip, said, at_release = _run(world, "2026-09")
    assert slip["pt_paise"] == 0 and said == [] and at_release == []


def test_a_perquisite_that_could_move_the_band_is_named_and_one_that_cannot_is_not():
    """Section 2(j): the salary "includes perquisites". On record is a year's value, so the month it belongs to is not known."""
    def said(cash, year):
        return pt.west_bengal_perquisite_gap(cash_paise=cash, perquisites_of_the_year_paise=year, on=OCTOBER)
    assert "perquisites" in said(29_000_00, 12_000_00)
    assert said(29_000_00, 0) == "" and said(1_50_000_00, 9_00_000_00) == "", "the top band is the top band"
    slip = {"employee_id": EMP, "gross_paise": 29_000_00, "perquisites_in_tds_estimate_paise": 12_000_00}
    emp = {"id": EMP, "name": "Asha", "pt_applicable": True, "pt_state": "WB"}
    assert [g.split(":")[0] for g in pt_schedule._built_in_pt_gaps([slip], {EMP: emp}, OCTOBER)] == ["Asha"]
    assert pt_schedule._built_in_pt_gaps([slip], {EMP: {**emp, "pt_state": "MH"}}, OCTOBER) == []


def test_a_month_before_the_held_table_is_not_computed_and_says_so():
    assert pt.monthly_tax("WB", 50_000_00, on=date(2016, 7, 31)) == 0
    assert "NOTHING has been deducted" in pt.held_rates_gap("WB", date(2016, 7, 31))
    assert pt.held_rates_gap("WB", OCTOBER) == ""
