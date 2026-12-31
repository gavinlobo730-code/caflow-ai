"""A narrowing of the caller's clients is used, not only computed (POST-A-011).

A name bound from `effective_client_ids(...)`, `filter_by_client(...)` or `_scoped_client_ids(...)` must be READ later in the function, in
the routers and the services: a variable that is assigned the caller's clients and never read is the narrowing "stripped but still present
by name", which is what a name-based scan like `test_router_client_scope.py` cannot see.

WHAT IS NOT HELD: that a name which is READ is read into the right place (a value passed to a call that ignores it satisfies the rule). That
would need data flow into the callee; the runtime scope tests per router (`test_*_client_scope.py`) hold the behaviour.

This file also held a rule about a scope check placed below a "no database" early return, which let the in-memory run read data the check
would have refused. There is no such branch any more, so the rule is now that there is none:
`tests/test_the_server_has_one_version_of_itself.py` (POST-A-043).
"""
from __future__ import annotations

import ast
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]
NARROWERS = frozenset({"effective_client_ids", "filter_by_client", "_scoped_client_ids"})


def _call_name(node: ast.Call):
    return getattr(node.func, "id", None) or getattr(node.func, "attr", None)


def narrowings(source: str):
    """`(function, line, name, is it read)` for every name bound from a narrowing call."""
    out = []
    for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        for st in ast.walk(fn):
            if isinstance(st, ast.Assign) and isinstance(st.value, ast.Call) and _call_name(st.value) in NARROWERS:
                for target in (t for t in st.targets if isinstance(t, ast.Name)):
                    read = any(isinstance(n, ast.Name) and n.id == target.id and isinstance(n.ctx, ast.Load) for n in ast.walk(fn))
                    out.append((fn.name, st.lineno, target.id, read))
    return out


def test_a_narrowing_of_the_callers_clients_is_read_after_it_is_bound():
    found = [(f"{path.parent.name}/{path.name}", *n) for d in ("routers", "services") for path in sorted((API_ROOT / d).glob("*.py"))
             for n in narrowings(path.read_text(encoding="utf-8"))]
    assert len(found) >= 50, f"only {len(found)} narrowing assignments found: the scan has stopped seeing them"
    unused = [f"{where}:{line} {function} binds {name} and never reads it" for where, function, line, name, read in found if not read]
    assert not unused, f"a narrowing of the caller's clients is computed and then dropped: {unused}"


def test_a_narrowing_that_is_dropped_is_flagged_and_one_that_is_read_is_not():
    dropped = "def f(u):\n    allowed = effective_client_ids(u)\n    return read()\n"
    used = "def f(u):\n    allowed = effective_client_ids(u)\n    return read(allowed)\n"
    assert narrowings(dropped) == [("f", 2, "allowed", False)]
    assert narrowings(used) == [("f", 2, "allowed", True)]
