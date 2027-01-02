"""The cities where the rent exemption counts half of the salary are the year's own rules': four to 2025-26, eight from 2026-27.

The lists are read off the two stored texts here, so neither is this file's word for it.
"""
from __future__ import annotations

import re
from pathlib import Path

from domain.income_tax import rent_cities

ROOT = Path(__file__).resolve().parents[3]
SOURCES = ROOT / "docs/compliance/sources/income-tax"
WEB = ROOT / "apps/web"
OLD_NAMES = {"Bombay": "Mumbai", "Calcutta": "Kolkata", "Madras": "Chennai"}


def _cities(text: str) -> set[str]:
    return {OLD_NAMES.get(c, c) for c in re.split(r", | and | or ", text)}


def test_the_1962_rules_name_four():
    text = (SOURCES / "income-tax-rules-1962-part-1.txt").read_text(encoding="utf-8")
    named = re.search(r"where such accommodation is situate at ([A-Z][\w, ]+?), one-half of the amount of salary", text)
    assert named and _cities(named.group(1)) == set(rent_cities.half_salary_cities("2025-26"))


def test_the_2026_rules_name_eight():
    text = (SOURCES / "income-tax-rules-2026-pages-301-400.txt").read_text(encoding="utf-8")
    row = re.search(r"\n\s+1\.\s+(Mumbai[\w, ]+)\.\s+50%\s*\n\s+2\.\s+Any other place\.\s+40%", text)
    assert row and _cities(row.group(1)) == set(rent_cities.half_salary_cities("2026-27"))
    assert len(rent_cities.half_salary_cities("2026-27")) == 8


def test_the_year_before_keeps_the_four_and_a_later_year_the_eight():
    assert "Pune" not in rent_cities.half_salary_cities("2024-25")
    assert "Pune" in rent_cities.half_salary_cities("2027-28")


def test_no_screen_writes_the_cities_itself():
    """A screen that spells them out says the same four in every year, which is what five places did."""
    written = [str(p.relative_to(WEB)) for folder in ("app", "components", "lib") for p in (WEB / folder).rglob("*.ts*")
               if ".test." not in p.name and re.search(r"Delhi, Mumbai|Mumbai, Kolkata", p.read_text(encoding="utf-8"))]
    assert written == ["lib/incomeTax/act2025Words.ts"]
