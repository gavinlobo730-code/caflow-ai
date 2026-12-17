"""The two dates of the 2018 grandfathering are the Acts' own words (the no-assumption sweep, POST-A-732, code.md P3-3).

s.55(2)(ac) of the 1961 Act deems the cost of a listed equity share, an equity fund unit or a business trust unit "acquired
before the 1st day of February, 2018" to be the higher of its cost and the lower of its fair market value "as on the 31st day of
January, 2018" and the sale value; the Income-tax Act 2025 carries the same two dates. They were graded as written from
knowledge; this holds them to both stored texts.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from domain.income_tax import capital_gains_engine as cg

SRC = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _text(name: str) -> str:
    return " ".join((SRC / name).read_text(encoding="utf-8").split())


def test_the_1961_act_gives_both_dates():
    act = _text("ita-1961-pages-0201-0300.txt")
    ac = act[act.index("(ac) subject to the provisions of sub-clauses (i) and (ii) of clause (b)"):][:2000]
    assert "acquired before the 1st day of February, 2018" in ac
    assert "listed on any recognised stock exchange as on the 31st day of January, 2018" in ac


def test_the_2025_act_gives_the_same_two():
    act = _text("income-tax-act-2025.txt")
    assert "acquired before the 1st February, 2018, shall be higher of" in act
    assert "stock exchange as on the 31st January, 2018" in act


def test_the_constants_are_those_dates():
    assert cg.SECTION_55_2_AC_ACQUIRED_BEFORE == date(2018, 2, 1)
    assert cg.SECTION_55_2_AC_FMV_DATE == date(2018, 1, 31)
