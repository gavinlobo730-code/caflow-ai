"""A state's professional-tax rates are data with the day each began, and a month is worked at the rates of its own last day (POST-C-124).

WHAT WAS WRONG. Maharashtra's rates were constants with no date: the exemption of a woman paid up to Rs 25,000 a month, which began on
01-04-2023, was given to every earlier month too, where the Schedule stopped it at Rs 10,000. Karnataka's Rs 25,000 limit, of the same day,
was read into months before it. And a change of rates needed code instead of one more dated row.

THE TEXTS, in docs/compliance/sources/state-professional-tax/: Maharashtra's list of rate schedules ("1/4/2015 to 31/3/2023", "1/4/2023
onwards") and Karnataka's Act of 1976 as amended (Act 14 of 2023 from 01-04-2023, Act 33 of 2025 from 01-04-2025).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from services.payroll import pt_schedule
from domain.payroll import professional_tax as pt

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-professional-tax"


def test_a_woman_in_maharashtra_is_exempt_to_the_limit_of_the_months_own_schedule():
    def tax(salary, on):
        return pt_schedule._compute_pt(salary, "MH", month=on.month, on=on, gender="female")
    march, april = date(2023, 3, 31), date(2023, 4, 30)
    assert tax(10_000_00, march) == 0 and tax(10_000_01, march) == 200_00 and tax(20_000_00, march) == 200_00
    assert tax(20_000_00, april) == 0 and tax(25_000_00, april) == 0 and tax(25_000_01, april) == 200_00
    assert tax(20_000_00, date(2023, 2, 28)) == 300_00, "February's instalment, by the older schedule"


def test_a_man_in_maharashtra_pays_the_same_under_both_schedules():
    for on in (date(2022, 6, 30), date(2026, 6, 30)):
        assert [pt_schedule._compute_pt(s, "MH", month=6, on=on, gender="male") for s in (7_500_00, 7_500_01, 10_000_00, 10_000_01)] == [
            0, 175_00, 175_00, 200_00]


@pytest.mark.parametrize("state, last_day_before", [("MH", date(2015, 3, 31)), ("KA", date(2023, 3, 31)), ("WB", date(2016, 7, 31))])
def test_a_month_before_the_rates_held_deducts_nothing_and_says_so(state, last_day_before):
    assert pt_schedule._compute_pt(90_000_00, state, month=last_day_before.month, on=last_day_before) == 0
    said = pt.held_rates_gap(state, last_day_before)
    assert "NOTHING has been deducted" in said and pt.LEVYING_STATES[state] in said
    first = last_day_before + timedelta(days=1)
    assert pt_schedule._compute_pt(90_000_00, state, month=first.month, on=first) > 0
    emp = {"id": "e1", "name": "Asha", "pt_applicable": True, "pt_state": state.lower()}
    slips = [{"employee_id": "e1", "gross_paise": 90_000_00}, {"employee_id": "e1", "gross_paise": 90_000_00}]
    assert pt_schedule._built_in_pt_gaps(slips, {"e1": emp}, last_day_before) == [said], "once for the state, not once for each employee"
    assert pt_schedule._built_in_pt_gaps(slips, {"e1": {**emp, "pt_applicable": False}}, last_day_before) == []


def test_each_built_in_table_covers_every_salary_and_is_in_date_order():
    for state, held in pt.BUILT_IN_SCHEDULES.items():
        assert [s.since for s in held] == sorted({s.since for s in held}), state
        for bands in (b for s in held for b in (s.bands, s.women) if b is not None):
            limits = [b.up_to_paise for b in bands]
            assert limits[-1] is None and limits[:-1] == sorted(set(limits[:-1])) and bands[0].tax_paise == 0, (state, limits)


#: The States whose own copy of the Act prints the rates and not the day they began: what dates the copy, and the first April after it.
COPY_OF = {"AP": ("as amended to Act 42 of 2020", date(2021, 4, 1)), "TG": ("file dated 19-2-2019", date(2019, 4, 1))}


def test_each_built_in_table_names_a_text_that_is_held_and_says_its_first_day():
    if not SOURCES.is_dir():
        pytest.skip("the documents are not in this checkout")
    for state, held in pt.BUILT_IN_SCHEDULES.items():
        for s in held:
            flat = re.sub(r"\s+", " ", (SOURCES / s.text).read_text(encoding="utf-8"))
            if state in COPY_OF:                                # the copy prints no first day: it is used from the April after the change it is known to hold
                assert COPY_OF[state][0] in flat and s.since == COPY_OF[state][1], state
                continue
            d = s.since
            spellings = (f"{d.day}/{d.month}/{d.year}", f"{d.day:02d}.{d.month:02d}.{d.year}", f"{d.day:02d}/{d.month:02d}/{d.year}",
                         f"{d.day}.{d.month}.{d.year}", f"{d.day}-{d.month}-{d.year}")
            assert any(x in flat for x in spellings), (state, d)


def test_a_new_entry_restates_no_month_before_it(monkeypatch):
    """A change is one more row: September's figure stays what it was, October's is the new one."""
    before = pt_schedule._compute_pt(30_000_00, "KA", month=9, on=date(2026, 9, 30))
    dearer = pt.PTSchedule(date(2026, 10, 1), (pt.PTBand(None, 111_00),), text="none")
    monkeypatch.setitem(pt.BUILT_IN_SCHEDULES, "KA", (*pt.BUILT_IN_SCHEDULES["KA"], dearer))
    assert pt_schedule._compute_pt(30_000_00, "KA", month=9, on=date(2026, 9, 30)) == before == 200_00
    assert pt_schedule._compute_pt(30_000_00, "KA", month=10, on=date(2026, 10, 31)) == 111_00
