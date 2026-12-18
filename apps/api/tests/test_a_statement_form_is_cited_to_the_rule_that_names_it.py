"""A TDS statement's form is cited to the rule that names it (POST-A-732 step 4, read 18-12-2026 IST).

The 1962 Rules' rule 31A(1) names the forms: (a) Form 24Q for salary, (b)(i) Form 27Q for a non-resident deductee (not a company),
a foreign company or a resident but not ordinarily resident, (b)(ii) Form 26Q for every other deductee. The 2026 Rules' rule
219(1) does the same in its Table for tax year 2026-27 onwards (138, 144, 140, 143). Rule 31A(4), which the product cited for
the split until 18-12-2026, is what a deductor records when preparing a statement.
"""
from __future__ import annotations

import pathlib
import re

from domain.tds import vocabulary as v

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_rule_31a_1_names_the_three_forms_and_31a_4_is_the_particulars():
    text = _flat("income-tax-rules-1962-part-4.txt")
    assert "(a) Statement of deduction of tax under section 192" in text and "in Form No. 24Q" in text
    assert ("(i) Form No. 27Q in respect of the deductee who is a non-resident not being a company or a foreign company or resident "
            "but not ordinarily resident; and (ii) Form No. 26Q in respect of all other deductees") in text
    assert "(4) The deductor at the time of preparing statements of tax deducted shall,—" in text


def test_rule_219_1_names_the_2026_forms():
    text = _flat("income-tax-rules-2026-pages-201-300.txt")
    assert ("Sections 392(7), 393(2) and 393(3), in respect of the deductee who is a non-resident, not being a company or a foreign "
            "company or a resident 144 but not ordinarily resident.") in text
    assert "in respect of the deductee other than the deductee referred to in Sl. No. 2. 140" in text


def test_each_year_cites_its_own_rule():
    assert v.statement_rule(v.NON_RESIDENT, fy_label="2025-26") == "Rule 31A(1)(b)(i)"
    assert v.statement_rule(v.RESIDENT_NON_SALARY, fy_label="2025-26") == "Rule 31A(1)(b)(ii)"
    assert v.statement_rule(v.SALARY, fy_label="2025-26") == "Rule 31A(1)(a)"
    assert v.statement_rule(v.NON_RESIDENT, fy_label="2026-27") == "rule 219(1), Table Sl. No. 2"
    assert v.statement_rule(v.RESIDENT_NON_SALARY, fy_label="2026-27") == "rule 219(1), Table Sl. No. 3"


def test_no_module_cites_rule_31a_4_for_the_split():
    root = pathlib.Path(__file__).resolve().parents[1]
    offenders = []
    for f in list(root.glob("domain/**/*.py")) + list(root.glob("services/**/*.py")) + list(root.glob("routers/**/*.py")):
        t = f.read_text(encoding="utf-8")
        for m in re.finditer(r"Rule 31A\(4\)", t):
            line = t[t.rfind("\n", 0, m.start()) + 1:t.find("\n", m.end())]
            if "Until 18-12-2026" not in line:
                offenders.append(f"{f.relative_to(root)}: {line.strip()[:90]}")
    assert offenders == [], offenders
