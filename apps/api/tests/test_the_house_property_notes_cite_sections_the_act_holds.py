"""The house-property worksheet's notes cite sections the stored Acts hold (POST-A-732 step 4, code.md Part 4 row 11).

Read on 18-12-2026 (IST): the stored 1961 Act runs from s.25A ("A sum equal to thirty per cent of the arrears of rent or
the unrealised rent referred to in sub-section (1) shall be allowed as deduction") straight to s.26, so s.25B, which the
note cited, is not in it; the 2025 Act's s.23 says the same with "30%". The new regime's bar on setting a house-property
loss off against another head is s.115BAC(2)(ii)(b); s.71(3A) caps it at two lakh rupees under the old regime.
"""
from __future__ import annotations

import pathlib
import re

from domain.income_tax import house_property

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_section_25a_gives_thirty_per_cent_and_no_25b_follows_it():
    text = _flat("ita-1961-pages-0001-0100.txt")
    start = text.index("25A. (1) The amount of arrears of rent")
    after = text[start:start + 1500]
    assert "(2) A sum equal to thirty per cent of the arrears of rent or the unrealised rent" in after
    assert "26. Where property consisting of buildings" in after
    assert "25B." not in after


def test_the_2025_act_says_the_same_in_section_23():
    text = _flat("income-tax-act-2025.txt")
    assert "(3) A sum equal to 30% of the arrears of rent or the unrealised rent referred to in sub-section (1) shall be allowed as deduction" in text


def test_the_set_off_bar_and_cap_are_the_sections_the_note_names():
    assert '(b) under the head "Income from house property" with any other head of income;' in _flat("ita-1961-s115BAC.txt")
    assert "to the extent the amount of the loss exceeds two lakh rupees, against income under the other head" in _flat("ita-1961-pages-0201-0300.txt")


def test_the_working_cites_25a_and_not_25b():
    notes = " ".join(house_property.NOT_MODELLED)
    late = house_property.compute([house_property.Property(key="p", name="Shop", use="no_longer_owned", arrears_of_rent_paise=100_00)], fy="2025-26",
                                  use_new_regime=False).to_dict()["properties"][0]["workings"]
    assert "§25A" in " ".join(late) and "§25B" not in notes + " ".join(late)
    assert "§115BAC(2)(ii)(b)" in notes
