"""A refused request answers an error status carrying its sentence, and the old 200 refusals are a list that only shrinks (POST-A-033).

THE RULE, decided 29-11-2026
    A route that refuses (the row is not there, the caller may not, the input is wrong, the period is closed, our side failed)
    answers an HTTP error status, 4xx for the caller's side and 5xx for ours, with `detail` worded for a person. It does NOT
    answer `api_response(False, None, sentence)` with HTTP 200. The browser's shared client (`lib/api.request`) throws on an
    error status with the server's sentence, so a screen that forgets to look still cannot show a refused request as done;
    a 200 with `success: false` is shown as done by every caller that does not read `success`, which is how a GST return
    showed "Filed" for a request the server had declined, and how the Team screen showed an assignment removed that was not.
    `api_response(True, ...)` stays the shape of every SUCCESS (`models/common.api_response`).

WHY A LIST AND NOT A SWEEP
    1,161 refusals already raise; 343 were the old shape, in 49 router files, when the rule was written. Converting one is a
    change to what its screen receives, so each needs its screen read first (a caller that reads `res.error` after a 200 must
    be shown to read a thrown error instead). So the old ones are held here, per file and exactly: a NEW one fails, and a
    converted one must come off `tests/fixtures/soft_refusals.txt` in the same commit.

WHAT IS COUNTED
    A call `api_response(False, ...)` whose first argument is the literal False, anywhere in a module under `routers/`. A
    refusal built some other way (a helper that returns the dict, `JSONResponse(status_code=200, ...)`) is not seen; the
    count is exact per file both ways, so a change that made the scan see nothing fails rather than passes.
"""
from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

API = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "soft_refusals.txt"


def soft_refusals(source: str) -> int:
    n = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "api_response" \
                and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value is False:
            n += 1
    return n


def counted() -> Counter:
    out: Counter = Counter()
    for path in sorted((API / "routers").rglob("*.py")):
        n = soft_refusals(path.read_text(encoding="utf-8"))
        if n:
            out[str(path.relative_to(API))] = n
    return out


def listed() -> Counter:
    out: Counter = Counter()
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, count = (part.strip() for part in line.split("|"))
            out[name] = int(count)
    return out


def test_no_router_adds_a_refusal_that_answers_200_and_a_converted_one_leaves_the_list():
    have, want = counted(), listed()
    new = {f: have[f] - want.get(f, 0) for f in have if have[f] > want.get(f, 0)}
    gone = {f: want[f] - have.get(f, 0) for f in want if want[f] > have.get(f, 0)}
    assert not new, (f"a refusal answered as HTTP 200 with success false was added: {new}. Raise HTTPException with a status "
                     "and a sentence instead (the rule is in this file's docstring).")
    assert not gone, f"these refusals were converted or removed: take them off {FIXTURE.name}: {gone}"


def test_the_count_cannot_go_blind():
    """339 when the list was written, and it only shrinks, so a fixed floor would have to follow it down. A scan that stopped finding
    them would read every listed file as converted, which the exact comparison above fails; what is left to hold is the scan itself,
    on a sample of each shape it must see and must not, and that it still sees every file the list names."""
    assert set(counted()) == set(listed()), "the scan and the list name different files"
    assert soft_refusals("def f():\n    return api_response(False, None, 'no')\n") == 1
    assert soft_refusals("def f():\n    return api_response(\n        False, None,\n        'no')\n") == 1
    assert soft_refusals("def f():\n    return models.api_response(False, None, 'no')\n") == 1
    assert soft_refusals("def f():\n    return api_response(True, {}, None)\n") == 0


def test_the_list_is_sorted_and_names_files_that_exist():
    names = list(listed())
    assert names == sorted(names)
    assert all((API / n).is_file() for n in names)


# ── the first routes converted, driven for real ─────────────────────────────────────────────────────────

PARTNER = {"id": "p", "firm_id": "F1", "role": "Partner", "email": "p@firm.com", "auth_user_id": "p-auth"}


def _client(router) -> TestClient:
    from core.auth import get_current_user
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    return TestClient(app)


@pytest.mark.parametrize("action", ["read", "archive"])
def test_a_notification_that_is_not_there_is_a_not_found(monkeypatch, action):
    import routers.notifications as mod
    monkeypatch.setattr(mod.notifications_repo, "mark_read", lambda *_a, **_k: None)
    monkeypatch.setattr(mod.notifications_repo, "archive", lambda *_a, **_k: None)
    r = _client(mod.router).patch(f"/api/notifications/no-such-id/{action}")
    assert r.status_code == 404 and r.json()["detail"] == "Notification not found"


def test_an_automation_rule_that_is_not_there_is_a_not_found(monkeypatch):
    import routers.automation as mod
    monkeypatch.setattr(mod.automation_repo, "toggle_rule", lambda *_a, **_k: None)
    r = _client(mod.router).patch("/api/automation/rules/no-such-rule/toggle?enabled=false")
    assert r.status_code == 404 and r.json()["detail"] == "Rule not found"
