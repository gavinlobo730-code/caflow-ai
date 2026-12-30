"""A route says what it answers, and the ones that do not say yet are a count per router file that only goes down (POST-A-033).

`responses=answers(Model)` on a route puts its answer in the OpenAPI document, writes it out for `apps/web`, and has every test that reaches the route hold the
answer it really gave to the model (`models/answers.py`). Some eighteen hundred routes were written before there was a way to say it. They are counted per router
file in `tests/fixtures/answers_not_written_down.txt`, exact both ways: a new route in any file has to say what it answers (or that it answers a file, with
`a_file`), and one that starts saying comes off the count in the same change.
"""
from __future__ import annotations

import importlib
import pkgutil
from collections import Counter
from pathlib import Path

from fastapi.routing import APIRoute

from models.answers import Answered, Part, StoredRow, a_file, answers

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "answers_not_written_down.txt"


def _says(route: APIRoute) -> bool:
    given = (route.responses or {}).get(200, {})
    return "content" in given or isinstance(given.get("model"), type) and issubclass(given["model"], Answered)


def _routes():
    """(router module name, route) of every route a router module holds itself."""
    import routers
    for found in pkgutil.iter_modules(routers.__path__):
        module = importlib.import_module(f"routers.{found.name}")
        for route in getattr(getattr(module, "router", None), "routes", []):
            if isinstance(route, APIRoute) and route.endpoint.__module__ == module.__name__:
                yield found.name, route


def _silent() -> tuple[Counter, int]:
    """How many routes of each router module do not say what they answer, and how many do."""
    silent, saying = Counter(), 0
    for name, route in _routes():
        if _says(route):
            saying += 1
        else:
            silent[name] += 1
    return silent, saying


def test_no_new_route_leaves_its_answer_unsaid():
    kept = {name: int(count) for name, count in (line.split() for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip())}
    silent, saying = _silent()
    assert sum(silent.values()) + saying > 1000, "hardly any route was found: the scan has gone blind"
    more = {name: f"{n} now, {kept.get(name, 0)} on the list" for name, n in silent.items() if n > kept.get(name, 0)}
    fewer = {name: f"{silent.get(name, 0)} now, {n} on the list" for name, n in kept.items() if silent.get(name, 0) < n}
    assert not more, f"A route does not say what it answers. Give it `responses=answers(Model)` from models/answers.py, or `a_file(…)`: {more}"
    assert not fewer, f"These have come down. Lower their lines in {FIXTURE.name} in the same change: {fewer}"


def _takes_an_answer(route: APIRoute) -> list[str]:
    return [p.name for p in route.dependant.body_params if isinstance(p.field_info.annotation, type) and issubclass(p.field_info.annotation, (Part, StoredRow))]


def test_no_route_takes_an_answers_model_as_its_body():
    """An answer's model is checked by the tests and never by the server, so the rules a request's model is held to (a date is a date, a quantity has three decimals) do
    not read it. A route that took one would be a door none of them watches."""
    asked = [f"{name}: {route.path} ({', '.join(took)})" for name, route in _routes() if (took := _takes_an_answer(route))]
    assert not asked, f"A request has a model of its own: {asked}"


def test_a_body_typed_by_an_answers_model_is_seen():
    from fastapi import APIRouter

    class Told(Part):
        on: str

    def handler(told: Told):
        return told
    handler.__annotations__["told"] = Told
    router = APIRouter()
    router.post("/x")(handler)
    assert _takes_an_answer(router.routes[0]) == ["told"]


def test_a_route_says_it_with_a_model_or_a_file():
    from fastapi import APIRouter
    router = APIRouter()
    router.get("/told", responses=answers(dict))(lambda: None)
    router.get("/file", responses=a_file("application/pdf"))(lambda: None)
    router.get("/silent")(lambda: None)
    router.get("/other", responses={404: {"description": "Not found"}})(lambda: None)
    assert [_says(r) for r in router.routes] == [True, True, False, False]
