"""A return's year in the words of the Act it is under (POST-A-870).

The Income-tax Act 2025 defines a tax year (s. 3(1)) and nowhere uses "assessment year", so income of FY 2026-27 is returned for
tax year 2026-27. The stored `assessment_year` label stays the year after the income for every year; only the words change.
"""
import ast
import json
import re
from pathlib import Path

import pytest

from domain.income_tax.act_2025 import return_year
from domain.tds.vocabulary import ACT_2025, act_for_fy

API = Path(__file__).resolve().parents[1]
ROOT = API.parents[1]
VECTORS = json.loads((ROOT / "shared" / "return-year-vectors.json").read_text(encoding="utf-8"))["vectors"]


def test_the_stored_act_has_a_tax_year_and_no_assessment_year():
    text = (ROOT / "docs/compliance/sources/income-tax/income-tax-act-2025.txt").read_text(encoding="utf-8")
    assert re.search(r"“tax year” means the twelve months period\s+(?:“tax year”\.\s+)?of the financial year commencing on the 1st April", text)


@pytest.mark.parametrize("stored, words", VECTORS)
def test_the_words_of_each_stored_label(stored, words):
    assert return_year(stored) == words


def test_the_fork_is_the_acts_own_commencement():
    for start in range(2018, 2035):
        income_year, stored = f"{start}-{str(start + 1)[-2:]}", f"{start + 1}-{str(start + 2)[-2:]}"
        assert return_year(stored) == (f"tax year {income_year}" if act_for_fy(income_year) == ACT_2025 else f"AY {stored}")


def test_a_label_that_is_not_a_year_is_left_as_it_is():
    assert return_year("unknown") == "AY unknown" and return_year(None) == "AY"


#: Sentences whose year is fixed and is a 1961 Act year, or that hold both names on purpose.
_NAMES_A_1961_ACT_YEAR = {
    "domain/income_tax/return_type.py": "s. 139(8A) reaches AY 2020-21 onwards, a year of the 1961 Act",
    "domain/ai/statutory_brief.py": "the brief says both names, by Act",
}


def _year_prefixes(path: Path) -> list[int]:
    """Lines where an f-string writes "AY " or "assessment year " and then a value."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.JoinedStr):
            continue
        for before, after in zip(node.values, node.values[1:], strict=False):
            if (isinstance(before, ast.Constant) and isinstance(after, ast.FormattedValue)
                    and re.search(r"(\bAY|[Aa]ssessment year) $", str(before.value))):
                out.append(node.lineno)
    return out


def test_no_sentence_on_the_server_writes_ay_before_a_year_it_was_handed():
    found = {}
    for folder in ("routers", "services", "domain", "jobs"):
        for path in (API / folder).rglob("*.py"):
            rel = path.relative_to(API).as_posix()
            if rel == "domain/income_tax/act_2025.py":      # the one function
                continue
            lines = _year_prefixes(path)
            if lines:
                found[rel] = lines
    assert set(found) == set(_NAMES_A_1961_ACT_YEAR), found


def test_the_scan_sees_the_spelling_it_forbids(tmp_path):
    p = tmp_path / "x.py"
    p.write_text('def f(ay):\n    return f"filed for AY {ay} today"\n', encoding="utf-8")
    assert _year_prefixes(p) == [2]
