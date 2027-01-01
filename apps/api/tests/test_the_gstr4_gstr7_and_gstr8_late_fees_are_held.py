"""POST-A-603 — the late fees for GSTR-4, GSTR-7 and GSTR-8, read off their notifications on 6-12-2026.

    GSTR-4  73/2017-CT (Rs 25 a day central tax, Rs 10 where the central tax payable is nil) with 21/2021-CT (from FY
            2021-22 the total is capped at Rs 1,000, Rs 250 where nil). Earlier years are not held.
    GSTR-7  23/2024-CT (months from June 2021): Rs 25 a day capped at Rs 1,000; nothing for a month with nil deducted.
            April and May 2021 are not held.
    GSTR-8  CGST Act s.47(1): Rs 100 a day capped at Rs 5,000 under each Act.

Every figure here is combined (central and State), the module's own convention. The texts are in
docs/compliance/sources/gst-notifications/ and each figure is looked up in them.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.gst import late_filing as lf

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"


def _fee(rt, fy="2025-26", days=10, nil=False, period=None):
    due = date(2026, 1, 10)
    return lf.late_fee(return_type=rt, financial_year=fy, due_date=due,
                       filed_on=date.fromordinal(due.toordinal() + days), is_nil_return=nil, tax_period_start=period)


def _text(name):
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


@pytest.mark.parametrize("days, nil, expected", [
    (10, False, 500_00), (100, False, 2_000_00),      # Rs 50 a day combined, capped at Rs 2,000
    (10, True, 200_00), (100, True, 500_00),          # Rs 20 a day combined where nil, capped at Rs 500
])
def test_gstr4(days, nil, expected):
    out = _fee("gstr4", days=days, nil=nil)
    assert out.fee_paise == expected
    assert "73/2017" in out.source and "21/2021" in out.source


def test_gstr4_before_fy_2021_22_is_not_held():
    out = _fee("gstr4", fy="2020-21")
    assert isinstance(out, dict) and out["code"] == lf.GAP_LATE_FEE_RATES_NOT_HELD


@pytest.mark.parametrize("days, nil, expected", [(10, False, 500_00), (100, False, 2_000_00), (100, True, 0)])
def test_gstr7(days, nil, expected):
    assert _fee("gstr7", days=days, nil=nil).fee_paise == expected


def test_gstr7_april_and_may_2021_are_not_held_and_an_unstated_month_is_asked_for():
    before = _fee("gstr7", fy="2021-22", period=date(2021, 5, 1))
    assert isinstance(before, dict) and before["code"] == lf.GAP_LATE_FEE_RATES_NOT_HELD
    from_june = _fee("gstr7", fy="2021-22", period=date(2021, 6, 1))
    assert from_june.fee_paise == 500_00
    unstated = _fee("gstr7", fy="2021-22")
    assert unstated["refused"] is True and "Give the tax period" in unstated["reason"]


@pytest.mark.parametrize("days, expected", [(10, 2_000_00), (100, 10_000_00)])
def test_gstr8_is_section_47_1(days, expected):
    out = _fee("gstr8", days=days)
    assert out.fee_paise == expected and "s.47(1)" in out.source
    assert _fee("gstr8", days=days, nil=True).fee_paise == expected, "s.47(1) has no nil relief"


def test_the_figures_are_the_notifications_own_words():
    n73 = _text("73-2017-central-tax.txt")
    assert "twenty five rupees for every day" in n73 and "ten rupees for every day" in n73
    n21 = _text("21-2021-central-tax.txt")
    assert "financial year 2021-22 onwards" in n21 and "two hundred and fifty rupees" in n21 and "one thousand rupees" in n21
    n23 = _text("23-2024-central-tax.txt")
    assert "June, 2021 onwards" in n23 and "twenty-five rupees for every day" in n23 and "one thousand rupees" in n23
    assert "deducted at source in the said month is nil, shall stand waived" in n23


def _gstr8(due, fy, days=10):
    return lf.late_fee(return_type="gstr8", financial_year=fy, due_date=due, filed_on=date.fromordinal(due.toordinal() + days))


def test_gstr8_due_before_section_47_named_section_52_is_charged_nothing():
    """POST-A-732. s.47(1) named the s.52 statement only from 1 October 2022 (Finance Act 2022 s.108(c)), so a GSTR-8 due
    before that day is refused in words and never priced at Rs 200 a day, which is what the table did from FY 2018-19."""
    for due, fy in ((date(2018, 11, 10), "2018-19"), (date(2022, 4, 10), "2021-22"), (date(2022, 9, 10), "2022-23")):
        out = _gstr8(due, fy)
        assert isinstance(out, dict) and out["refused"] and out["code"] == lf.GAP_SECTION_47_DID_NOT_NAME_SECTION_52, (due, out)
        assert "1 October 2022" in out["reason"] and "none is assumed" in out["reason"]
    first = _gstr8(date(2022, 10, 10), "2022-23")  # September 2022's statement, due under s.52(4) after the change
    assert first.fee_paise == 2_000_00 and "1 October 2022" in first.source


def test_the_day_section_47_named_section_52_is_the_acts_own():
    gazette = _text("finance-act-2022-gazette.txt")
    assert "108. In section 47 of the Central Goods and Services Tax Act, in sub-section (1)" in gazette
    assert "“or section 52” shall be inserted" in gazette
    act = " ".join((SOURCES.parent / "gst-acts" / "cgst-act-2017-consolidated-to-2022-09-28.txt").read_text(encoding="utf-8").split())
    assert "returns required under section 39 or section 45 2 [or section 52 ] by the due date" in act
    assert "2. Inserted (w.e.f. 1st October, 2022 vide Notification No. 18/2022 - CT dated 28.09.2022 ) by s. 108" in act
    assert lf.SECTION_47_NAMES_SECTION_52_FROM == date(2022, 10, 1)
