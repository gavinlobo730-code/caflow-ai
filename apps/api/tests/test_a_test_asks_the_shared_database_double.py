"""A test that needs a database in memory takes the shared one, and the list of those that wrote their own only shrinks (POST-A-040).

Two hundred test files had a small class of their own that answered `.eq(...).in_(...).execute()` from a list of rows, each in its own way: one compared everything as
text, another left out `order`, another said yes to a filter it did not know. Each was right for the test it was written for and wrong for the next change of the code
under it. `tests/e2e_harness.FakeDB` is held to a real PostgREST question by question (`test_the_test_double_answers_as_postgrest_does_pg.py`), and
`FakeDB.over({"table": [rows]})` puts it over a test's own rows.

WHAT COUNTS as writing one: a class with an `execute` and an `eq` that does more than hand itself back. A class that answers the same thing whatever it is asked, or
only writes down what it was asked, is not one.
"""
from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

TESTS = Path(__file__).resolve().parent
LISTED = TESTS / "fixtures" / "own_database_doubles.txt"
#: The shared double, the one that refuses a column the schema does not have, and the clients that put a query to a real Postgres.
SHARED = {"e2e_harness.py", "_schema_checked_db.py", "_signed_in_postgrest.py"}


def _filters_rows(cls: ast.ClassDef) -> bool:
    methods = {m.name: m for m in cls.body if isinstance(m, ast.FunctionDef)}
    if "execute" not in methods or "eq" not in methods:
        return False
    said = [s for s in methods["eq"].body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    return not (len(said) == 1 and isinstance(said[0], ast.Return) and isinstance(said[0].value, ast.Name))


def own_doubles(folder: Path = TESTS) -> Counter:
    found: Counter = Counter()
    for path in sorted(folder.glob("*.py")):
        if path.name in SHARED:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef) and _filters_rows(node):
                found[f"{path.name}:{node.name}"] += 1
    return found


def test_no_test_writes_a_database_double_of_its_own():
    listed = Counter(line for line in LISTED.read_text(encoding="utf-8").splitlines() if line.strip())
    found = own_doubles()
    new, gone = found - listed, listed - found
    assert not new, f"take tests.e2e_harness.FakeDB (`FakeDB.over({{table: rows}})` over your own rows) and not a query class of your own: {sorted(new)}"
    assert not gone, f"these are gone: take their lines out of {LISTED.name}: {sorted(gone)}"


def test_the_scan_tells_one_that_filters_from_one_that_does_not(tmp_path):
    (tmp_path / "test_x.py").write_text(
        "class A:\n    def eq(self, k, v):\n        self.rows = [r for r in self.rows if r[k] == v]\n        return self\n    def execute(self): return self\n"
        "class B:\n    def eq(self, *a): return self\n    def execute(self): return self\n"
        "class C:\n    def eq(self, k, v):\n        self.f.append((k, v)); return self\n", encoding="utf-8")
    assert own_doubles(tmp_path) == {"test_x.py:A": 1}
