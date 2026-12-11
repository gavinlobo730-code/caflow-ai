"""A sentence about statutory bonus names the Code on Wages, and names the repealed 1965 Act only for the time before it (POST-A-655).

The Code on Wages 2019 repealed the Payment of Bonus Act 1965 (s. 69(1)), in force from 21-11-2025 (S.O. 5322(E)); both texts are
stored under docs/compliance/sources/labour-codes/. The bonus register's heading, its notes and gaps, the bonus engine's reasons, the
settlement's statute line and the disqualification refusal named the 1965 Act as the law in force. This holds the rule over every
string a person can be shown from those modules: one that names the 1965 Act also says "before 21-11-2025", and one that cites a
bonus section by the 1965 Act's bare "§" number is gone.
"""
from __future__ import annotations

import ast
import pathlib
import re

API = pathlib.Path(__file__).resolve().parents[1]
WEB = API.parent / "web"
SOURCES = API.parents[1] / "docs" / "compliance" / "sources" / "labour-codes"

MODULES = ["domain/payroll/bonus.py", "domain/payroll/bonus_register.py", "domain/payroll/settlement.py"]
OLD_ACT = re.compile(r"Payment of Bonus Act|1965 Act|Bonus Rules")
BARE_SECTION = re.compile(r"§(?:2\(13\)|2\(21\)|8|9|10|11|12|19)(?![0-9(A-Z])")


def _strings(path: pathlib.Path) -> list[tuple[int, str]]:
    """Every string a module can hand out: its literals and f-strings, not its docstrings or comments."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                  and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    inside_f = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
            out.append((node.lineno, text))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings | inside_f:
            out.append((node.lineno, node.value))
    return out


def test_every_bonus_sentence_names_the_code_and_the_1965_act_only_for_before_it():
    found = []
    for rel in MODULES:
        for line, text in _strings(API / rel):
            if OLD_ACT.search(text) and "before 21-11-2025" not in text:
                found.append(f"{rel}:{line} names the repealed Act as current: {text[:90]!r}")
            if BARE_SECTION.search(text):
                found.append(f"{rel}:{line} cites a 1965 Act section bare: {text[:90]!r}")
    assert not found, "\n".join(found)


def test_the_bonus_screen_names_the_code():
    src = (WEB / "components" / "payroll" / "BonusRegister.tsx").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/|//[^\n]*", "", src, flags=re.S)
    assert "Code on Wages 2019, section 26" in body
    assert all("before" in m.group(0) for m in re.finditer(r"Payment of Bonus Act 1965[^·]*", body))


def test_the_words_the_sentences_rest_on_are_in_the_stored_texts():
    code = re.sub(r"\s+", " ", (SOURCES / "code-on-wages-2019-bonus-sections.txt").read_text(encoding="utf-8"))
    assert "the Payment of Bonus Act, 1965 (21 of 1965) and the Equal Remuneration Act, 1976 (25 of 1976) are hereby repealed" in code
    assert "an annual minimum bonus calculated at the rate of eight and one-third per cent." in code
    assert "subject to a maximum of twenty per cent. of such wages" in code
    assert "within a period of eight months from the close of the accounting year" in code
    commencement = re.sub(r"\s+", " ", (SOURCES / "commencement-code-on-wages-so-5322e-2025-11-21.txt").read_text(encoding="utf-8"))
    assert "appoints the 21st day of November, 2025" in commencement and "section 69, except" in commencement


def test_the_rule_sees_the_shape_it_is_about(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text('A = "Payment of Bonus Act 1965 applies"\nB = f"under §9 of it"\n'
                     'C = "section 29 of the Code (section 9 of the 1965 Act before 21-11-2025)"\n')
    texts = [t for _, t in _strings(probe)]
    assert [bool(OLD_ACT.search(t)) and "before 21-11-2025" not in t for t in texts] == [True, False, False]
    assert [bool(BARE_SECTION.search(t)) for t in texts] == [False, True, False]


def test_the_two_bonus_figures_are_the_notified_ones_under_section_26():
    """POST-A-633: S.O. 4711(E) owes bonus to an employee drawing up to Rs 21,000 a month, and S.O. 4710(E) calculates it as if
    a wage above Rs 7,000 (or the minimum wage, whichever is higher) were that figure, both under s. 26 of the Code on Wages.
    The constants are held to the stored notifications, and the reasons a person reads cite both."""
    from domain.payroll import bonus
    ceiling = " ".join((SOURCES / "bonus-eligibility-so-4711e-2026-08-25.txt").read_text(encoding="utf-8").split())
    floor = " ".join((SOURCES / "bonus-calculation-ceiling-so-4710e-2026-08-25.txt").read_text(encoding="utf-8").split())
    assert "twenty-one thousand rupees" in ceiling and bonus.ELIGIBILITY_CEILING_PAISE == 21_000 * 100
    assert "seven thousand rupees" in floor and bonus.CALCULATION_FLOOR_PAISE == 7_000 * 100
    src = (API / "domain" / "payroll" / "bonus.py").read_text(encoding="utf-8")
    assert "S.O. 4711(E)" in src and "S.O. 4710(E)" in src and "section 26" in src
