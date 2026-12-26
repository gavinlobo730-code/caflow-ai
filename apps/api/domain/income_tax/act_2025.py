"""Which Act the income-tax side names a section and a year by, for a given financial year (POST-B-119).

WHY THIS EXISTS
    The Income-tax Act 2025 (Act 30 of 2025) took effect on 1 April 2026 and renumbered every section. The TDS side already
    answers by period (`domain/tds/vocabulary.py`); the income-tax computation and the return still spoke the 1961 Act's
    numbers and its "assessment year" for every year, so a figure computed for tax year 2026-27 cited sections that no
    longer govern it. A return for FY 2025-26 or earlier is under the 1961 Act for as long as anyone can file it (a belated,
    revised or updated return), so BOTH vocabularies are permanent and nothing here replaces anything.

WHICH ACT A YEAR IS UNDER
    `domain.tds.vocabulary.act_for_fy`, the one rule: commencement falls on 1 April 2026, a financial-year boundary, so a
    whole year is on one side. Under the 1961 Act the income of a previous year is assessed in the following assessment
    year; under the 2025 Act there is one "tax year" (s. 3, "Definition of 'tax year'"), so FY 2026-27 is tax year 2026-27.

WHERE A SECTION MOVED
    `act_2025_correlation.json`, built by `scripts/build_act_2025_correlation.py` from the Income Tax Department's own table
    of old to new sections and checked row by row against the heading the 2025 Act prints for the new section. The table
    calls its column a "draft", so a row is used only when it is CONFIRMED: the two headings agree, or the section was read
    and the reason is recorded. An unconfirmed or absent row is never guessed: the label says the section's place in the
    2025 Act is not confirmed here, and names the 1961 section it came from.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from domain.tds.vocabulary import ACT_1961, ACT_2025, act_for_fy

_TABLE = Path(__file__).resolve().parent / "act_2025_correlation.json"

#: How a 2025-Act section is named in a sentence, matching what the due-date code already writes ("Income-tax Act 2025 §263").
ACT_2025_NAME = "Income-tax Act 2025"


@lru_cache(maxsize=1)
def _rows() -> dict[str, dict]:
    """The confirmed rows by their 1961 section. Where the table maps one 1961 section to several 2025 places (a section the
    new Act split), the section has no single answer and is left out, so it is reported as not confirmed."""
    by_old: dict[str, list[dict]] = {}
    for row in json.loads(_TABLE.read_text(encoding="utf-8"))["rows"]:
        by_old.setdefault(row["s1961"], []).append(row)
    out: dict[str, dict] = {}
    for old, rows in by_old.items():
        targets = {r["s2025"] for r in rows}
        if len(targets) == 1 and all(r["confirmed"] for r in rows):
            out[old] = rows[0]
    return out


def section_2025(section_1961: str) -> str | None:
    """The 2025 Act's section for a 1961 section, where that is confirmed; None where it is not."""
    row = _rows().get(str(section_1961).strip())
    return row["s2025"] if row else None


def section_label(section_1961: str, financial_year: str) -> str:
    """The section as a sentence about this year should name it.

    FY 2025-26 and earlier: the 1961 section, as the product has always written it ("§80C"). Tax year 2026-27 onwards: the
    2025 Act's section ("Income-tax Act 2025 §123"), or, where the move is not confirmed, the 1961 section with that said."""
    old = str(section_1961).strip()
    if act_for_fy(financial_year) == ACT_1961:
        return f"§{old}"
    new = section_2025(old)
    if new:
        return f"{ACT_2025_NAME} §{new}"
    return (f"§{old} of the Income-tax Act 1961 (its section in the {ACT_2025_NAME} is not confirmed here, so the 1961 "
            f"number is given)")


def year_label(financial_year: str) -> str:
    """The year a return for this financial year is named by: the assessment year that follows it under the 1961 Act, and
    the tax year, which is the financial year itself, under the 2025 Act."""
    start = int(str(financial_year).split("-")[0])
    if act_for_fy(financial_year) == ACT_2025:
        return f"tax year {start}-{str(start + 1)[-2:]}"
    return f"assessment year {start + 1}-{str(start + 2)[-2:]}"


def return_year(assessment_year: str | None) -> str:
    """A stored `assessment_year` label in words: "AY 2026-27", and "tax year 2026-27" for the stored "2027-28".

    The stored key is the year AFTER the income, for every year, and it stays so. The 2025 Act has no assessment year (s. 3(1)
    defines one tax year), so what a person reads for income of FY 2026-27 onwards is the tax year. The browser's twin is
    `apps/web/lib/income-tax/assessmentYear.returnYearText`; `shared/return-year-vectors.json` holds the two to one answer."""
    label = str(assessment_year or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", label):
        first = int(label[:4]) - 1
        income_year = f"{first}-{str(first + 1)[-2:]}"
        if act_for_fy(income_year) == ACT_2025:
            return f"tax year {income_year}"
    return f"AY {label}".strip()
