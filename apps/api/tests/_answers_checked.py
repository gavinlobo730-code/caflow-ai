"""Every answer a route gives in any test is read against what the route says it answers (POST-A-033).

`models.answers.answers(Model)` on a route documents its answer and changes nothing about it, so a declaration could go on saying what was true the day it was written.
This is what keeps it true: `tests/conftest.py` puts `checked` in place of `models.common.api_response` before any router is imported, each answer of a route that
declares one is validated against the model, strictly and as the JSON the browser would receive, and the test it happened in fails with the path that differs. A
key the model does not name fails too, and so does a stored row's key that is no column of its table. A route that declares nothing is not looked at.
"""
from __future__ import annotations

import ast
import inspect
import re
import sys
from types import CodeType, FrameType
from typing import Any, Iterator, Optional

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ValidationError

from models import common
from models.answers import StoredRow

# What the answers given since the last look got wrong, and how many were read at all. A route that catches everything would swallow an exception raised here.
PROBLEMS: list[str] = []
READ: dict[str, int] = {}

_plain = common.api_response
_DECLARED: dict[CodeType, Optional[type[BaseModel]]] = {}


def _declared_by(module: dict[str, Any]) -> dict[CodeType, type[BaseModel]]:
    """The answer each handler of a router module says it gives, by the handler's own code (a decorator that `wraps` it is looked through)."""
    routes = getattr(module.get("router"), "routes", [])
    return {inspect.unwrap(r.endpoint).__code__: r.responses[200]["model"] for r in routes if "model" in (getattr(r, "responses", None) or {}).get(200, {})}


def _model_for(frame: Optional[FrameType]) -> Optional[tuple[str, type[BaseModel]]]:
    """The model of the handler this answer is made in: the frame that asked, or one above it in the same module (a handler's own helper)."""
    home = frame.f_globals if frame else {}
    while frame is not None and frame.f_globals is home:
        code = frame.f_code
        if code not in _DECLARED:
            _DECLARED[code] = _declared_by(home).get(code)
        if _DECLARED[code] is not None:
            return f"{home.get('__name__')}.{code.co_name}", _DECLARED[code]
        frame = frame.f_back
    return None


def _rows(value: Any) -> Iterator[StoredRow]:
    if isinstance(value, StoredRow):
        yield value
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _rows(getattr(value, name))
    elif isinstance(value, dict):
        for part in value.values():
            yield from _rows(part)
    elif isinstance(value, list):
        for part in value:
            yield from _rows(part)


def problems_with(model: type[BaseModel], data: Any) -> list[str]:
    """What a declared answer gets wrong about a real one, in words; empty where they agree."""
    from tests.production_types import ADDED_AFTER_THE_SNAPSHOT, _SCHEMA
    try:
        read = model.model_validate({"success": True, "data": jsonable_encoder(data), "error": None}, strict=True)
    except ValidationError as e:
        return [f"{'.'.join(str(p) for p in x['loc'][1:]) or 'data'}: {x['msg']} (given {str(x['input'])[:80]!r})" for x in e.errors()[:12]]
    return sorted({f"{type(row).__name__}.{key}: {row.TABLE} has no such column and the answer does not say the route adds it" for row in _rows(read)
                   for key in row.model_extra or {} if key not in _SCHEMA.get(row.TABLE, {}) and (row.TABLE, key) not in ADDED_AFTER_THE_SNAPSHOT})


def checked(success: bool, data: Any = None, error: Optional[str] = None) -> dict:
    if success is True:
        found = _model_for(sys._getframe(1))
        if found is not None:
            READ[found[0]] = READ.get(found[0], 0) + 1
            PROBLEMS.extend(f"{found[0]} answered something other than it says. {p}" for p in problems_with(found[1], data))
    return _plain(success, data, error)


def forgive() -> None:
    """Let go of what this test made a route answer on purpose, where the point of the test is what the product does with an answer that cannot be."""
    PROBLEMS.clear()


def answer_classes(tree: ast.Module) -> set[str]:
    """Names of the classes in a module that say what a route answers: a `Part` or a `StoredRow` of `models/answers`, a class of another `..._answers` module, or a subclass
    of one here. The rules a REQUEST's model is held to do not read these: the server sends them and never takes one (`test_a_new_route_says_what_it_answers.py`)."""
    found = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and re.search(r"(^|[._])answers$", n.module or "") for a in n.names}
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    before = -1
    while before != len(found):
        before = len(found)
        found |= {c.name for c in classes if {getattr(b, "attr", getattr(b, "id", "")) for b in c.bases} & found}
    return found


def install() -> None:
    common.api_response = checked
