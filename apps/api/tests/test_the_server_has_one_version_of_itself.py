"""The server has one version of itself: the one that reads and writes the database (POST-A-043).

Until 31-12-2026 about 470 places in the server asked "is there a database?" and, where there was none, answered from lists kept in the
process. The test suite ran on those lists, so it tested a second product that nobody uses: a recommendation about journals not posted read
made-up entries and could never appear for a real firm, and a lead's audit record was written before the save it described, because in the
second product nothing could fail. The tests bring their own database now (`tests/conftest.py`), and this file keeps the second product from
growing back.

WHAT IS HELD, over routers, services, domain, repositories, jobs, core and middleware
    * Nothing is named as a stand-in store or a mock switch (`MOCK_ROWS`, `_MOCK_X = {}`, `_USE_MOCK`, `is_mock_mode`).
    * No function gives an answer BECAUSE there is no database: an `if` that asks whether the database handle is absent and returns, or a
      conditional expression that falls back to a plain value where it is absent. Falling back to ANOTHER handle (`db if db is not None else
      _db()`) is a default argument and is fine.

    * A WRITE HAS ONE PATH. No module asks whether its database can run functions (`hasattr(db, "rpc")`) except the READS listed below. A
      receipt, a journal entry and a reconciled GSTR-2B each had a second, statement-by-statement path for a client with no functions, which
      only a test could reach or, for the GSTR-2B, any failure of the function; the paths are gone.

WHAT IS EXEMPT, and why
    * `domain/reporting/service.py` takes its rows from a source, and one source holds them in memory. It is the reference the SQL reports are
      held to, scenario by scenario, by the parity tests; no route builds it.

    * `READS_WITH_A_TWIN`: a report the database adds up, which adds the figures up itself from the rows where the function cannot be asked or
      fails, and says so in the log. The two halves of each are held equal by a parity test on a real Postgres.

WHAT IS NOT HELD: a stand-in under a name this file does not know. The boot refuses to serve without a database either way.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]
FOLDERS = ("routers", "services", "domain", "repositories", "jobs", "core", "middleware")
EXEMPT = ("domain/reporting/service.py",)
READS_WITH_A_TWIN = {f"services/{name}_service.py" for name in (
    "ageing_schedule", "bank_reconciliation", "bank_register", "customer_statement", "fx_reporting", "hub_worklist", "itc_time_bar",
    "party_ledger", "payroll_report", "period_lock", "report_transactions", "stock_ageing", "stock_latest_rows", "stock_position", "vendor_statement")}
STAND_IN = re.compile(r"^_?(USE_)?MOCK(_|$)|^_?is_mock|^_?mock_mode$", re.I)
HANDLES = {"db", "sb", "database", "supabase"}


def _is_handle(node: ast.AST) -> bool:
    if isinstance(node, ast.Call) and not node.args:
        return getattr(node.func, "id", getattr(node.func, "attr", "")) in {"_db", "_get_db", "service_db_or_none", "_sb"}
    return isinstance(node, ast.Name) and node.id in HANDLES


def _asks_whether_there_is_one(test: ast.AST) -> bool:
    for n in ast.walk(test):
        if isinstance(n, ast.Compare) and _is_handle(n.left) and isinstance(n.ops[0], (ast.Is, ast.IsNot)):
            return True
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and _is_handle(n.operand):
            return True
    return _is_handle(test)


def second_versions(source: str) -> list[str]:
    tree, found = ast.parse(source), []
    for n in ast.walk(tree):
        names = [n.id] if isinstance(n, ast.Name) else [n.name] if isinstance(n, (ast.FunctionDef, ast.ClassDef)) else \
            [a.asname or a.name for a in n.names] if isinstance(n, ast.ImportFrom) else []
        found += [f"line {n.lineno}: the stand-in {name}" for name in names if STAND_IN.search(name)]
        if isinstance(n, ast.If) and _asks_whether_there_is_one(n.test) and any(isinstance(r, ast.Return) for s in n.body for r in ast.walk(s)):
            found.append(f"line {n.lineno}: an answer for when there is no database (if {ast.unparse(n.test)})")
        if isinstance(n, ast.IfExp) and _asks_whether_there_is_one(n.test):
            absent = n.body if isinstance(n.test, ast.UnaryOp) or any(isinstance(c, ast.Compare) and isinstance(c.ops[0], ast.Is) for c in ast.walk(n.test)) else n.orelse
            if not isinstance(absent, ast.Call):
                found.append(f"line {n.lineno}: a plain value for when there is no database ({ast.unparse(n)[:80]})")
    return found


def test_the_server_answers_from_the_database_and_nothing_else():
    files = [p for d in FOLDERS for p in sorted((API / d).rglob("*.py")) if "__pycache__" not in p.parts]
    assert len(files) > 500, "the scan has stopped seeing the server"
    found = [f"{p.relative_to(API)} {line}" for p in files if not str(p.relative_to(API)).startswith(EXEMPT) for line in second_versions(p.read_text(encoding="utf-8"))]
    assert not found, "a second version of the server that only a test would run:\n" + "\n".join(found)


def _asks_whether_it_has_functions(source: str) -> bool:
    return any(isinstance(n, ast.Call) and getattr(n.func, "id", "") in {"hasattr", "getattr"} and len(n.args) > 1
               and isinstance(n.args[1], ast.Constant) and n.args[1].value == "rpc" for n in ast.walk(ast.parse(source)))


def test_only_a_report_with_a_twin_asks_whether_the_database_has_functions():
    asks = {str(p.relative_to(API)) for d in FOLDERS for p in (API / d).rglob("*.py") if _asks_whether_it_has_functions(p.read_text(encoding="utf-8"))}
    assert asks == READS_WITH_A_TWIN, f"new: {sorted(asks - READS_WITH_A_TWIN)}; no longer asks, take it off the list: {sorted(READS_WITH_A_TWIN - asks)}"
    assert _asks_whether_it_has_functions('x = 1\nif hasattr(db, "rpc"):\n    pass') and not _asks_whether_it_has_functions('hasattr(db, "table")')


def test_the_exemptions_are_still_needed():
    for where in EXEMPT:
        assert second_versions((API / where).read_text(encoding="utf-8")), f"{where} no longer needs its exemption"


def test_what_the_rule_catches_and_what_it_lets_through():
    caught = ["_USE_MOCK = True", "def f(db):\n    if not db:\n        return []\n    return read(db)", "MOCK_ROWS: dict = {}",
              "def f():\n    db = _db()\n    if db is None:\n        return {'n': 0}", "def f(db):\n    return read(db) if db else []",
              "def f(db):\n    return None if db is None else read(db)", "from x import MOCK_CLIENTS", "def f():\n    if _db() is None:\n        return 1"]
    fine = ["def f(db=None):\n    db = db if db is not None else _db()\n    return read(db)", "def f(db=None):\n    if db is None:\n        db = _db()\n    return read(db)",
            "def f(row):\n    if row is None:\n        return []", "def f(db):\n    if not db.table('t').select('id').execute().data:\n        return 0"]
    assert [bool(second_versions(s)) for s in caught] == [True] * len(caught)
    assert [second_versions(s) for s in fine] == [[]] * len(fine)
