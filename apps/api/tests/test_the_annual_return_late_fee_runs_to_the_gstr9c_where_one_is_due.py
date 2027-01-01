"""The annual-return late fee runs to the day the return is complete, GSTR-9 with GSTR-9C where one is due (POST-A-600).

WHAT WAS WRONG
    `domain/gst/late_filing._annual_late_fee` counted the s.47(2) fee to the GSTR-9's date and stopped. CBIC Circular
    246/03/2025-GST (30-01-2025), para 3.3, read from its official copy on 8-12-2026 and stored in
    docs/compliance/sources/gst-notifications: the fee is for the delay in furnishing the "complete annual return", "both FORM
    GSTR-9 and FORM GSTR-9C (where FORM GSTR-9C is also required to be furnished)", and runs to "the date of furnishing of FORM
    GSTR-9C, if FORM GSTR-9C is furnished subsequent to furnishing of FORM GSTR-9". Notification 08/2025-Central Tax
    (23-01-2025), stored beside it, waives for FY 2017-18 to 2022-23 the fee in excess of the fee to the GSTR-9's date where the
    9C was furnished "on or before the 31st March, 2025".

WHAT THIS HOLDS
    * a 9C furnished after the GSTR-9 moves the fee's end to the 9C's date, and the answer says so;
    * a 9C furnished with the GSTR-9, or not due, leaves the GSTR-9's date, with nothing added;
    * a 9C that is due and not furnished, or a year where nobody said whether one is due, has no fee worked out and says what it waits
      for (POST-A-998; the fee to the GSTR-9's date was shown as the least it can be until then);
    * the waiver reaches the six years it names and only a 9C furnished by 31 March 2025;
    * a refused year keeps its refusal and carries the note.
"""
from __future__ import annotations

from datetime import date

from domain.gst import late_filing as lf
from domain.gst.late_filing import annual_return_complete_on, late_fee

DUE_2025_26 = date(2026, 12, 31)
GSTR9_ON = date(2027, 1, 15)          # 15 days late


def _fee(fy="2025-26", due=DUE_2025_26, gstr9=GSTR9_ON, **kw):
    return late_fee(return_type="gstr9", financial_year=fy, due_date=due, filed_on=gstr9,
                    aggregate_turnover_paise=2 * lf._CRORE, state_turnover_paise=100 * lf._CRORE, **kw)


def test_a_9c_furnished_after_the_gstr9_moves_the_end_to_its_date():
    out = _fee(gstr9c_required=True, gstr9c_filed_on=date(2027, 2, 14))
    assert out.days == 45 and out.fee_paise == 45 * 50_00
    assert any("complete on 14 Feb 2027" in c and "Circular 246/03/2025-GST" in c for c in out.caveats)


def test_a_9c_with_the_return_or_not_due_leaves_the_gstr9_date_and_adds_nothing():
    plain = _fee(gstr9c_required=False)
    together = _fee(gstr9c_required=True, gstr9c_filed_on=GSTR9_ON)
    for out in (plain, together):
        assert out.days == 15 and out.fee_paise == 15 * 50_00
        assert not any("9C" in c for c in out.caveats), out.caveats


def test_a_due_9c_not_furnished_and_an_unstated_year_wait_for_the_answer():
    missing = _fee(gstr9c_required=True)
    assert missing["refused"] is True and missing["days"] == 15 and "fee_paise" not in missing
    assert "not recorded as furnished" in missing["reason"] and "keeps running" in missing["reason"]
    unstated = _fee()
    assert unstated["refused"] is True and "is not stated" in unstated["reason"]


def test_the_waiver_reaches_its_six_years_when_the_9c_came_by_31_march_2025():
    kw = dict(fy="2022-23", due=date(2023, 12, 31), gstr9=date(2024, 1, 15), gstr9c_required=True)
    waived = _fee(gstr9c_filed_on=date(2025, 3, 31), **kw)
    assert waived.days == 15
    assert any("08/2025-Central Tax" in c and "no fee already paid" in c for c in waived.caveats)
    late = _fee(gstr9c_filed_on=date(2025, 4, 1), **kw)
    assert late.days == (date(2025, 4, 1) - date(2023, 12, 31)).days, "a day after 31 March 2025 and the waiver is gone"


def test_the_waiver_does_not_reach_a_later_year():
    complete, notes = annual_return_complete_on(financial_year="2023-24", gstr9_filed_on=date(2025, 1, 10),
                                                gstr9c_required=True, gstr9c_filed_on=date(2025, 3, 1))
    assert complete == date(2025, 3, 1) and not any("08/2025" in n for n in notes)
    assert set(lf.GSTR9C_WAIVER_YEARS) == {"2017-18", "2018-19", "2019-20", "2020-21", "2021-22", "2022-23"}


def test_a_refused_year_keeps_its_refusal_and_carries_the_note():
    out = late_fee(return_type="gstr9", financial_year="2021-22", due_date=date(2022, 12, 31), filed_on=date(2024, 1, 15),
                   gstr9c_required=True)
    assert out["refused"] is True and "fee_paise" not in out
    assert any("not recorded as furnished" in n for n in out["notes"])


def test_the_rule_is_the_stored_texts_own_words():
    from pathlib import Path
    sources = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"
    circular = " ".join((sources / "circular-246-03-2025-gst.txt").read_text(encoding="utf-8").split())
    waiver = " ".join((sources / "08-2025-central-tax.txt").read_text(encoding="utf-8").split())
    assert "complete annual return under section 44 of the CGST Act, i.e. both FORM GSTR-9 and FORM GSTR-9C" in circular
    assert "the date of furnishing of FORM GSTR-9C, if FORM GSTR-9C is furnished subsequent to furnishing of FORM GSTR-9" in circular
    assert "2017-18 or 2018-19 or 2019-20 or 2020- 21 or 2021-22 or 2022-23" in waiver
    assert "upto the date of furnishing of FORM GSTR-9 for the said financial year" in waiver
    assert "on or before the 31st March, 2025" in waiver
