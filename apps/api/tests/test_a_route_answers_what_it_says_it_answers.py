"""The check that reads every declared answer in every test is itself checked (POST-A-033; `tests/_answers_checked.py`)."""
from __future__ import annotations

import ast
import importlib
import re
from datetime import date
from functools import wraps
from pathlib import Path
from types import ModuleType
from typing import ClassVar, Optional

import pytest
from fastapi import APIRouter

from models.answers import Answered, Part, StoredRow, answers
from tests import _answers_checked as checked

API = Path(__file__).resolve().parent.parent


class _Bill(StoredRow):
    TABLE: ClassVar[str] = "purchase_bills"
    vendor_name: Optional[str] = None


class _Said(Part):
    count: int
    as_at: str
    bills: list[_Bill]


def _module(answer) -> ModuleType:
    """A router module with one route that declares its answer, one that does not, and one whose helper makes the answer."""
    made = ModuleType("routers.made_up")
    source = """
from models.common import api_response
def told(): return api_response(True, answer())
def untold(): return api_response(True, answer())
def helped(): return _helper()
def _helper(): return api_response(True, answer())
"""
    exec(source, made.__dict__)   # noqa: S102 — a module's own globals are what the check goes by

    def audited(fn):
        @wraps(fn)
        def inner(*args, **kwargs):
            return fn(*args, **kwargs)
        return inner
    made.answer = answer
    made.router = APIRouter()
    made.router.get("/told", responses=answers(_Said))(audited(made.told))
    made.router.get("/untold")(made.untold)
    made.router.get("/helped", responses=answers(_Said))(made.helped)
    return made


def _problems(answer, route="told") -> list[str]:
    getattr(_module(lambda: answer), route)()
    found, checked.PROBLEMS[:] = list(checked.PROBLEMS), []
    return found


RIGHT = {"count": 1, "as_at": date(2026, 4, 1), "bills": [{"id": "b1", "total_paise": 100, "vendor_name": "Acme"}]}


@pytest.mark.parametrize("route", ["told", "helped"])
def test_an_answer_that_is_what_the_route_says_passes_and_is_counted(route):
    before = checked.READ.get(f"routers.made_up.{route}", 0)
    assert _problems(RIGHT, route) == []
    assert checked.READ[f"routers.made_up.{route}"] == before + 1


@pytest.mark.parametrize("answer, says", [
    ({**RIGHT, "total": 5}, "total: Extra inputs are not permitted"),
    ({"count": 1, "bills": []}, "as_at: Field required"),
    ({**RIGHT, "count": "1"}, "count: Input should be a valid integer"),
    ({**RIGHT, "bills": [{"vendor": "Acme"}]}, "_Bill.vendor: purchase_bills has no such column"),
])
def test_an_answer_that_differs_is_named_with_where_it_differs(answer, says):
    problems = _problems(answer)
    assert len(problems) == 1 and "routers.made_up.told answered something other than it says" in problems[0] and says in problems[0], problems


def test_a_route_that_declares_nothing_is_left_alone():
    assert _problems({"anything": 1}, "untold") == []


def test_every_router_takes_the_checked_envelope():
    """A router imported before the check was put in would answer unread; and a declared route is named here so a scan gone blind is noticed."""
    import sys
    import main  # noqa: F401 — every router is imported by it
    from models import common
    assert common.api_response is checked.checked
    unread = [name for name, module in list(sys.modules.items()) if name.startswith("routers.") and getattr(module, "api_response", checked.checked) is not checked.checked]
    assert unread == []


def test_the_envelope_is_the_one_every_route_answers_with():
    from models.common import api_response
    assert set(Answered.model_fields) == set(api_response(True, {}))


# ── a row that is part of a table's columns is the columns a select names ──────────────────────

def _parts(text: str) -> list[str]:
    """A select list cut at the commas outside its brackets."""
    out, depth, start = [], 0, 0
    for at, ch in enumerate(text):
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            out.append(text[start:at])
            start = at + 1
    return [part.strip() for part in [*out, text[start:]] if part.strip()]


def _columns_named(table: str, text: str) -> list[tuple[str, frozenset[str]]]:
    """What a select reads: (table, its columns), for the table itself and for each one embedded in it (`customers(id, name)`, `made_by:users!fk(name)`)."""
    own, inside = set(), []
    for part in _parts(text):
        embed = re.match(r"(?:\w+\s*:\s*)?(\w+)(?:!\w+)*\s*\((.*)\)$", part, re.S)
        if embed:
            inside += _columns_named(embed[1], embed[2])
        else:
            own.add(part)
    return [(table, frozenset(own)), *inside]


def _selects() -> set[tuple[str, frozenset[str]]]:
    """Every `.table("t")….select("…")` of the product with both written out."""
    found = set()
    for folder in ("routers", "services", "repositories"):
        for path in (API / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "select" and node.args and isinstance(node.args[0], ast.Constant)):
                    continue
                on = node.func.value
                if isinstance(on, ast.Call) and getattr(on.func, "attr", "") == "table" and on.args and isinstance(on.args[0], ast.Constant):
                    found.update(_columns_named(on.args[0].value, str(node.args[0].value)))
    return found


def _rows_that_name_their_columns() -> list[type[StoredRow]]:
    for module in sorted(p.stem for p in (API / "models").glob("*_answers.py")):
        importlib.import_module(f"models.{module}")
    waiting, found = [StoredRow], []
    while waiting:
        for kind in waiting.pop().__subclasses__():
            waiting.append(kind)
            if "ONLY" in vars(kind) and kind.__module__.startswith("models."):
                found.append(kind)
    return found


def test_a_row_that_holds_some_of_a_tables_columns_holds_the_ones_a_select_reads():
    """A test's own row holds what the test needed, so an answer that has lost a column passes the check above: the row is thin, not wrong. The list is held here
    instead: `ONLY` is the column list of a select in the product, name for name, so one dropped from the select (or added to it) is dropped from what is said too."""
    selects = _selects()
    assert len(selects) > 400, f"only {len(selects)} selects were read: the finder has gone blind"
    rows = _rows_that_name_their_columns()
    assert len(rows) >= 4, rows
    odd = [f"{kind.__name__}: no select of {kind.TABLE} reads exactly {', '.join(kind.ONLY)}" for kind in rows if (kind.TABLE, frozenset(kind.ONLY)) not in selects]
    assert not odd, odd


def test_the_columns_of_a_select_and_of_what_is_embedded_in_it_are_read():
    assert _columns_named("invoices", "id, total, customers(id,name), made_by:users!created_by(full_name, firms(name))") == [
        ("invoices", frozenset({"id", "total"})), ("customers", frozenset({"id", "name"})), ("users", frozenset({"full_name"})), ("firms", frozenset({"name"}))]
