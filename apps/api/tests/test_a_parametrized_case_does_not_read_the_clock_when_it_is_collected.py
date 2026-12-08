"""A test case never reads the clock when the test file is collected, only when the test runs.

WHAT WAS WRONG
    Three tests built a "tomorrow" inside `@pytest.mark.parametrize(...)`, which Python evaluates when the file is COLLECTED, while
    the code under test asks the Indian day when the test RUNS. A CI run collected at 23:5x IST on 8-12-2026 and run after midnight
    offered the new day as "tomorrow", the server rightly accepted it, and the test that expected a refusal failed on an unrelated
    pull request (POST-B-337's migration 819). The three now pass a function the test calls, so both readings are one day.

WHAT THIS HOLDS
    No `parametrize` decorator in tests/ calls the clock: `ist_today()`, `ist_now()`, `date.today()`, `datetime.now()` or
    `datetime.utcnow()`. A case that needs today passes a function of it instead (`lambda: ist_today() + timedelta(days=1)`), which
    the test resolves when it runs.
"""
from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
CLOCK = ("ist_today", "ist_now", "today", "now", "utcnow")


def _reads_the_clock(node: ast.AST) -> bool:
    """A call to the clock that is evaluated where it stands, not one inside a lambda or a function body."""
    if isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if isinstance(node, ast.Call):
        f = node.func
        name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
        if name in ("ist_today", "ist_now") or (name in ("today", "now", "utcnow") and isinstance(f, ast.Attribute)):
            return True
    return any(_reads_the_clock(child) for child in ast.iter_child_nodes(node))


def offenders(root: Path = TESTS) -> list[str]:
    found = []
    for path in sorted(root.glob("test_*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and ast.unparse(dec.func).endswith("parametrize") and _reads_the_clock(dec):
                    found.append(f"{path.name}:{node.lineno} {node.name}")
    return found


def test_no_parametrized_case_reads_the_clock_when_it_is_collected():
    assert offenders() == [], (
        "these parametrize lists read the clock when the file is collected; pass a function the test calls when it runs "
        f"(lambda: ist_today() + ...): {offenders()}")


def test_the_detector_sees_the_shape_it_is_for(tmp_path):
    (tmp_path / "test_x.py").write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('d', [ist_today() + timedelta(days=1)])\n"
        "def test_a(d): pass\n"
        "@pytest.mark.parametrize('d', [lambda: ist_today() + timedelta(days=1)])\n"
        "def test_b(d): pass\n"
        "@pytest.mark.parametrize('d', [date.today()])\n"
        "def test_c(d): pass\n", encoding="utf-8")
    assert offenders(tmp_path) == ["test_x.py:3 test_a", "test_x.py:7 test_c"]
