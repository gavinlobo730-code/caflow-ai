"""Every event on a client's activity feed names its firm (POST-A-892).

`timeline_service.log` took the firm as an optional argument that defaulted to "". The table refuses an empty firm id, and the refusal is
swallowed by design (a failed log must never look like a failed posting), so thirteen callers, nine in fixed assets and four in payroll,
recorded an event nobody ever saw: on 25-12-2026 the live database held two assets and no asset event among 5,088.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from services import timeline_service as ts

API = Path(__file__).resolve().parents[1]
_TREES = ("routers", "services", "jobs", "domain", "repositories", "middleware", "core")


def _calls(source: str) -> list[ast.Call]:
    return [c for c in ast.walk(ast.parse(source))
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in ("log", "log_timeline_event")
            and ast.unparse(c.func.value).endswith("timeline_service")]


def _without_a_firm(source: str) -> list[int]:
    out = []
    for call in _calls(source):
        firm = next((k.value for k in call.keywords if k.arg == "firm_id"), None)
        spread = any(k.arg is None for k in call.keywords)
        if (firm is None and not spread) or (isinstance(firm, ast.Constant) and not firm.value):
            out.append(call.lineno)
    return out


def test_every_caller_names_the_firm():
    found, seen = {}, 0
    for tree in _TREES:
        for path in sorted((API / tree).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "timeline_service" not in source:
                continue
            seen += len(_calls(source))
            missing = _without_a_firm(source)
            if missing:
                found[str(path.relative_to(API))] = missing
    assert seen > 90, f"the scan saw only {seen} calls: it is not reading the tree"
    assert not found, f"these events would be refused by the table and lost: {found}"


@pytest.mark.parametrize("source, lines", [
    ('timeline_service.log(c, "work", "T", "d", "info")', [1]),
    ('timeline_service.log(c, "work", "T", "d", "info", firm_id="")', [1]),
    ('timeline_service.log(c, "work", "T", "d", "info", firm_id=firm_id)', []),
])
def test_the_scan_sees_a_call_that_leaves_the_firm_out(source, lines):
    assert _without_a_firm(source) == lines


def test_the_shorthand_cannot_be_called_without_it():
    firm = inspect.signature(ts.TimelineService.log).parameters["firm_id"]
    assert firm.default is inspect.Parameter.empty and firm.kind is inspect.Parameter.KEYWORD_ONLY
    with pytest.raises(TypeError):
        ts.timeline_service.log("c1", "work", "Employee Added")          # type: ignore[call-arg]


def test_an_asset_added_and_an_employee_added_are_on_the_clients_feed(monkeypatch):
    """The two commonest of the thirteen, through the event the table receives."""
    monkeypatch.setattr(ts, "_USE_MOCK", True)
    monkeypatch.setattr(ts, "MOCK_TIMELINE_EVENTS", [])
    from routers import fixed_assets, payroll
    for module, title in ((fixed_assets, "Asset Created"), (payroll, "Employee Added")):
        call = next(c for c in _calls(Path(module.__file__).read_text(encoding="utf-8")) if ast.literal_eval(c.args[2]) == title)
        kwargs = {k.arg: eval(compile(ast.Expression(k.value), "call", "eval"),                      # noqa: S307  the module's own source
                              {"current_user": {"firm_id": "f1", "auth_user_id": "a1"}, "firm_id": "f1"}) for k in call.keywords}
        ts.timeline_service.log("c1", ast.literal_eval(call.args[1]), title, "x", "info", **kwargs)
    assert [(e["title"], e["firm_id"], e["actor_id"]) for e in ts.MOCK_TIMELINE_EVENTS] == [
        ("Asset Created", "f1", "a1"), ("Employee Added", "f1", "a1")]
