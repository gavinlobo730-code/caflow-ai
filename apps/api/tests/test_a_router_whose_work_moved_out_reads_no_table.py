"""A router whose work moved into a package of services reads no table, and no other router starts reading more than it does (POST-A-039).

The routers were the real service layer: payroll's held 11,031 lines and every read of payroll, so another router imported its private functions and a rule
about a handler had to know which file it was in. Six were moved, and the GST engine's with them. What was moved comes back one convenient query at a time
unless something says no, so both halves are counted:

  * a router in `seams.PACKAGES` makes no call to the database at all, and every route of it ends by handing the request to its package;
  * every other router's calls are on `tests/fixtures/router_table_calls.txt`, one line each, and the number only goes down. A router that needs one more
    read wants a function in a service; the way to lower a number is to move one there.

WHAT IT DOES NOT SEE. A call made through a variable (`q = db.table; q("x")`), or in a function the router imports from anywhere else, which is the point."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests import seams

API = Path(__file__).resolve().parents[1]
LIST = API / "tests" / "fixtures" / "router_table_calls.txt"
CALLS = ("table", "rpc")


def database_calls(source: str) -> int:
    return sum(1 for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CALLS)


def found() -> dict[str, int]:
    counts = {p.stem: database_calls(p.read_text(encoding="utf-8")) for p in sorted((API / "routers").glob("*.py"))}
    return {name: n for name, n in counts.items() if n}


def listed() -> dict[str, int]:
    rows = [line.split("|") for line in LIST.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return {name.strip(): int(n) for name, n in rows}


@pytest.mark.parametrize("router", sorted(seams.PACKAGES))
def test_a_router_whose_work_moved_out_reads_no_table_and_hands_every_request_on(router):
    source = (API / "routers" / f"{router}.py").read_text(encoding="utf-8")
    assert database_calls(source) == 0, f"routers/{router}.py reads a table again: put the read in {seams.PACKAGES[router].replace('.', '/')}/"
    work = {p.stem for p in seams.files(API / "routers" / f"{router}.py")[1:]}
    routes = [n for n in ast.parse(source).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(ast.unparse(d).startswith("router.") for d in n.decorator_list)]
    assert routes, router
    for fn in routes:
        called = {c.func.value.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name)}
        assert called & work or fn.name in ANSWERS_BY_ITSELF.get(router, {}), f"routers/{router}.py::{fn.name} calls nothing in its package"


#: A route that has nothing to hand on, and why. Delete the entry when it changes.
ANSWERS_BY_ITSELF: dict[str, dict[str, str]] = {}


def test_no_other_router_reads_more_tables_than_it_did():
    now, allowed = found(), listed()
    more = {r: (allowed.get(r, 0), n) for r, n in now.items() if n > allowed.get(r, 0)}
    fewer = {r: (n, now.get(r, 0)) for r, n in allowed.items() if now.get(r, 0) < n}
    assert not more, f"a router reads the database itself more than it did (listed, now): {more}. Put the read in a service and call it"
    assert not fewer, f"a router reads the database less than its line says (listed, now): {fewer}. Lower the number in {LIST.name}, or take the line off at nought"


def test_the_list_is_sorted_and_names_routers_that_exist():
    names = [line.split("|")[0].strip() for line in LIST.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    assert names == sorted(set(names)) and all((API / "routers" / f"{n}.py").exists() for n in names)
    assert not set(names) & set(seams.PACKAGES), "a router whose work moved out has no line"


def test_the_count_sees_what_it_is_for():
    assert database_calls("def f(db):\n    return db.table('x').select('*').execute()\n") == 1
    assert database_calls("def f(db):\n    return db.rpc('y', {}).execute()\n") == 1
    assert database_calls("def f(work):\n    return work.table_of('x')\n") == 0
