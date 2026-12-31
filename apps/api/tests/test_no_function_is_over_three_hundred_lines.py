"""No function of the server is over 300 lines, and none may grow past it (POST-A-031).

Fourteen were when it was first counted: the return builders, the invoice and the bill, the statements of the year end, the income-tax engine, the posting kernel.
A function that long is read from the top by everybody who changes a line of it, and nobody holds it. Each is an entry point now that reads its steps in
order, and a step says in one line what it is for.

HOW THEY WERE SPLIT WITHOUT CHANGING AN ANSWER. Whole runs of statements were moved, word for word, into a function that takes by keyword what they read
and hands back under the same names what they bound. The result was then PROVED rather than sampled: putting every step's body back where its call stands
gives the old function's syntax tree, node for node. A step that would have needed anything else (a `return` in the middle, a name that may not be bound,
a closure over a name bound later) was refused by the tool and cut elsewhere.

300 is a ceiling, not a target: the complexity ratchet (scripts/ci/ruff_ratchet.py) is what brings the rest down, one function at a time.
"""
from __future__ import annotations

import ast
from pathlib import Path

API = Path(__file__).resolve().parents[1]
CEILING = 300
SKIP = {"tests", "migrations"}


def _long(source: str, over: int) -> list[tuple[str, int]]:
    return [(n.name, n.end_lineno - n.lineno + 1) for n in ast.walk(ast.parse(source))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and (n.end_lineno or 0) - n.lineno + 1 > over]


def test_no_function_is_over_three_hundred_lines():
    read, found = 0, []
    for path in sorted(API.rglob("*.py")):
        rel = path.relative_to(API)
        if rel.parts[0] in SKIP or any(p.startswith(".") for p in rel.parts):
            continue
        read += 1
        found += [f"{rel}: {name} is {lines} lines" for name, lines in _long(path.read_text(encoding="utf-8"), CEILING)]
    assert read > 1000, "far fewer files than the server has"
    assert not found, "split it into named steps, moving whole runs of statements word for word:\n" + "\n".join(found)


def test_the_rule_sees_a_long_function():
    body = "\n".join(f"    x{i} = {i}" for i in range(CEILING))
    assert _long(f"async def long():\n{body}\n", CEILING) == [("long", CEILING + 1)] and not _long(f"def short():\n{body}\n", CEILING + 1)
