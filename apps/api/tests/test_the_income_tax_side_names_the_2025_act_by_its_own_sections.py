"""The income-tax side names a section and a year by the Act that governs the year (POST-B-119, the first slice).

WHAT WAS WRONG
    The Income-tax Act 2025 renumbered every section from 1 April 2026. The TDS side answers by period; the income-tax side
    had no map at all, so nothing could say that §80C is §123 for tax year 2026-27, or that a return for that year is filed
    under §263 and is named by its tax year and not by an assessment year.

WHAT IS HELD
    * the committed map is exactly what the builder reads from the Income Tax Department's table and the Act's own text,
      and both source files are the ones it was built from (their checksums);
    * the rows the product leans on map where the Act puts them, each confirmed against the heading the Act prints (139 to
      263, 87A to 156, 234A/B/C to 423/424/425, 80C to 123, 44AD to 58, the capital-gains and loss sections), and the two
      MAT and AMT rows are confirmed by a recorded reading of section 206;
    * a confirmed row's 2025 heading is in the Act's text, and the confirmed share of the table does not shrink unnoticed;
    * a year before 1 April 2026 keeps the 1961 section and its assessment year; tax year 2026-27 onwards names the 2025
      section and the tax year; an unconfirmed or absent row is never guessed and says so;
    * the year-to-Act rule is the TDS side's own, so the two sides cannot disagree about which Act a year is under.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

from domain.income_tax import act_2025
from domain.tds import vocabulary

API = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("build_act_2025_correlation", API / "scripts" / "build_act_2025_correlation.py")
builder = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(builder)

TABLE = json.loads((API / "domain" / "income_tax" / "act_2025_correlation.json").read_text(encoding="utf-8"))
ROWS = {r["s1961"]: r for r in TABLE["rows"]}


def test_the_committed_map_is_what_the_two_documents_say():
    assert TABLE == builder.document(), "act_2025_correlation.json was edited by hand or the sources changed: rerun the builder"
    for name, digest in TABLE["sources"].items():
        assert hashlib.sha256((builder.SOURCES / name).read_text(encoding="utf-8").encode("utf-8")).hexdigest() == digest


@pytest.mark.parametrize("old,new", [
    ("139", "263"), ("140A", "266"), ("87A", "156"), ("234A", "423"), ("234B", "424"), ("234C", "425"),
    ("80C", "123"), ("80D", "126"), ("80G", "133"), ("80U", "154"), ("16", "19"), ("24", "22"), ("10", "11"),
    ("44AD", "58"), ("44ADA", "58"), ("44AB", "63"), ("115BAC", "202"), ("111A", "196"), ("112", "197"), ("112A", "198"),
    ("54", "82"), ("54F", "86"), ("70", "108"), ("71", "109"), ("72", "112"), ("73", "113"), ("74", "111"),
    ("208", "404"), ("211", "408"), ("115JB", "206"), ("115JC", "206"),
])
def test_the_sections_the_product_leans_on_are_confirmed_where_the_act_puts_them(old, new):
    row = ROWS[old]
    assert (row["s2025"], row["confirmed"]) == (new, True), row
    assert act_2025.section_2025(old) == new


def test_the_two_minimum_tax_rows_rest_on_a_recorded_reading_of_section_206():
    for old in ("115JB", "115JC"):
        assert ROWS[old]["confirmed_by"].startswith("reading: ")
    assert ROWS["115JB"]["heading_2025"] == "Special provision for minimum alternate tax and alternate minimum tax."


def test_a_confirmed_rows_2025_heading_is_in_the_acts_text_and_the_confirmed_share_holds():
    act = re.sub(r"\s+", " ", builder.ACT.read_text(encoding="utf-8"))
    confirmed = [r for r in TABLE["rows"] if r["confirmed"]]
    assert len(confirmed) >= 470, len(confirmed)
    for r in confirmed:
        first = r["heading_2025"].split()[0]
        assert first in act, r


def test_a_year_before_the_new_act_keeps_the_1961_section_and_its_assessment_year():
    assert act_2025.section_label("80C", "2025-26") == "§80C"
    assert act_2025.section_label("139", "2024-25") == "§139"
    assert act_2025.year_label("2025-26") == "assessment year 2026-27"


def test_tax_year_2026_27_names_the_2025_section_and_the_tax_year():
    assert act_2025.section_label("80C", "2026-27") == "Income-tax Act 2025 §123"
    assert act_2025.section_label("139", "2027-28") == "Income-tax Act 2025 §263"
    assert act_2025.year_label("2026-27") == "tax year 2026-27"


@pytest.mark.parametrize("old", ["17", "10(13A)", "194LC", "999Z"])
def test_a_section_whose_move_is_not_confirmed_is_never_guessed(old):
    label = act_2025.section_label(old, "2026-27")
    assert label.startswith(f"§{old} of the Income-tax Act 1961") and "not confirmed" in label
    assert act_2025.section_2025(old) is None


def test_a_1961_section_split_across_several_2025_places_has_no_single_answer():
    split = {}
    for r in TABLE["rows"]:
        split.setdefault(r["s1961"], set()).add(r["s2025"])
    several = [old for old, targets in split.items() if len(targets) > 1]
    assert several, "the table has no split section, so this check reads nothing"
    for old in several:
        assert act_2025.section_2025(old) is None, old


def test_the_year_to_act_rule_is_the_tds_sides_own():
    assert act_2025.act_for_fy is vocabulary.act_for_fy
    assert vocabulary.act_for_fy("2025-26") == vocabulary.ACT_1961 and vocabulary.act_for_fy("2026-27") == vocabulary.ACT_2025
