"""The robot CA asks each route for what it takes (POST-A-648).

The robot works against the live API every night, so a query it sends under the wrong name is found only when that night's run
stops on a 422. On 7 December 2026 it stopped after 33 requests: it asked for the self-assessment challans with `financial_year`
where the route takes `fy`. This reads every `self.api.get("<path>", {...})` in `scripts/robot_ca/` and holds, against the app's own
route table: the route exists, every name the robot sends is one the route declares, and every query the route requires is sent.
"""
from __future__ import annotations

import pathlib
import re

from fastapi.routing import APIRoute

import main

ROBOT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "robot_ca"
CALL = re.compile(r'self\.api\.get\("([^"]+)",\s*\{([^}]*)\}')


def _calls() -> set[tuple[str, tuple[str, ...]]]:
    out = set()
    for path in ROBOT.glob("*.py"):
        for m in CALL.finditer(path.read_text()):
            out.add((m.group(1), tuple(re.findall(r'"(\w+)"\s*:', m.group(2)))))
    return out


def _route(path: str):
    for candidate in (path, path.rstrip("/"), path.rstrip("/") + "/"):
        for r in main.app.routes:
            if isinstance(r, APIRoute) and "GET" in r.methods and r.path_regex.match(candidate):
                return r
    return None


def test_every_read_the_robot_makes_sends_what_its_route_takes():
    calls = _calls()
    assert len(calls) >= 20, f"only {len(calls)} reads were found in the robot: the rule is reading nothing"
    wrong = []
    for path, sent in sorted(calls):
        route = _route(path)
        if route is None:
            wrong.append(f"{path}: no GET route")
            continue
        takes = {(q.alias or q.name): q.field_info.is_required() for q in route.dependant.query_params}
        unknown = [k for k in sent if k not in takes]
        missing = [k for k, required in takes.items() if required and k not in sent]
        if unknown or missing:
            wrong.append(f"{path}: sends {list(sent)}, the route does not take {unknown}, and requires {missing}")
    assert wrong == [], "\n".join(wrong)
