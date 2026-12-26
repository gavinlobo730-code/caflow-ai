"""From 4-12-2026 a treaty claim on a gain from an investment made before 1-4-2017 is made in Form No. 41A (POST-A-902).

Rule 75 of the Income-tax Rules, 2026 was substituted by the Eleventh Amendment (Notification 161/2026, stored). When the investment
was made is recorded nowhere, so the sentence names both forms and the day that divides them.
"""
from __future__ import annotations

import pathlib
from datetime import date

import pytest

from domain.tds import section_195 as s195

_RULE = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax" / "rules-2026-amendments"
         / "amendment-11-notification-161-2026.txt")


def test_the_substituted_rule_says_which_form():
    said = " ".join(_RULE.read_text(encoding="utf-8").split())
    assert "New Delhi, the 4th December, 2026" in said and "on the date of their publication in the Official Gazette" in said
    assert "such investment was made prior to the 1st April, 2017" in said and "in Form No. 41A" in said
    assert s195.FORM_41A_FROM == date(2026, 12, 4)


@pytest.mark.parametrize("nature", [s195.NATURE_LTCG_112, s195.NATURE_LTCG_112A, s195.NATURE_STCG_111A])
def test_a_gain_names_both_forms_from_the_day_and_one_before_it(nature):
    assert s195.other_information_form("2026-27", nature, date(2026, 12, 3)) == "Form No. 41"
    named = s195.other_information_form("2026-27", nature, date(2026, 12, 4))
    assert "Form No. 41A (an investment made before 1 April 2017)" in named and "Form No. 41 (one made on or after that day)" in named


def test_every_other_income_and_every_earlier_year_keep_their_form():
    assert s195.other_information_form("2026-27", "royalty", date(2027, 1, 1)) == "Form No. 41"
    assert s195.other_information_form("2026-27", s195.NATURE_LTCG_112, None) == "Form No. 41"
    assert s195.other_information_form("2025-26", s195.NATURE_LTCG_112, date(2026, 3, 31)) == "Form 10F"


def test_the_bill_sentence_carries_it():
    asked = dict(amount_paise=10_00_000_00, nature=s195.NATURE_LTCG_112, payee_class=s195.PAYEE_INDIVIDUAL_HUF, trc_on_file=True,
                 treaty_rate_bps=1000, fy="2026-27")
    assert "Form No. 41A" in s195.resolve_section_195(**asked, on_date=date(2026, 12, 10)).citation
    assert "Form No. 41A" not in s195.resolve_section_195(**asked, on_date=date(2026, 11, 10)).citation
