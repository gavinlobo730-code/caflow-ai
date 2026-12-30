"""A refused request answers an error status carrying its sentence, and no route answers one as a success that failed (POST-A-033).

THE RULE, decided 29-11-2026
    A route that refuses (the row is not there, the caller may not, the input is wrong, the period is closed, our side failed)
    answers an HTTP error status, 4xx for the caller's side and 5xx for ours, with `detail` worded for a person. It does NOT
    answer `api_response(False, None, sentence)` with HTTP 200. The browser's shared client (`lib/api.request`) throws on an
    error status with the server's sentence, so a screen that forgets to look still cannot show a refused request as done;
    a 200 with `success: false` was shown as done by every caller that did not read `success`, which is how a GST return
    showed "Filed" for a request the server had declined, and how the Team screen showed an assignment removed that was not.
    `api_response(True, ...)` stays the shape of every SUCCESS (`models/common.api_response`).

NOTHING IS LEFT ON A LIST
    343 refusals were the old shape, in 49 router files, when the rule was written, and the last of them was converted on
    30-12-2026. So the rule needs no list: the first argument of `api_response` is the literal True, in every router and every
    service. Written as "not the literal True" and not as "the literal False", because the last three were the ones a scan for
    False never saw: `api_response(bool(delivery["success"]), ...)` twice and `{"success": success, ...}` once.

A HALF-DONE ANSWER IS A SUCCESS THAT SAYS WHAT DID NOT HAPPEN
    A new address saved whose email did not go, or a new signing link whose email did not go, answers True with `delivery` saying
    so (`routers/engagement_letters.py`). Refusing it would tell a person that nothing was saved, and would keep from them the one
    showing of a link that had already replaced the earlier one.

A REFUSAL'S DETAIL HOLDS A SENTENCE
    `detail` is the sentence itself, or a dict that has it under `message` with whatever a screen acts on beside it (`problems`, a marker, a link).
    Eight carried a list alone until 30-12-2026 (a registration number no return can be built for, a declaration or a settlement with
    problems), and a screen that found no sentence printed the answer's own text: "API error 422: {"detail":{"problems":[...".

WHO IS NOT ASKED
    `main.py` (a health check answers 503 with the payload a monitor reads) and `middleware/` (the limiter's own 429) build an
    error status with the envelope inside it, which is an error status all the same. `routers/demo_request.py` does it by name,
    in `_refused`: the public site's form reads `error` and is published apart from this server.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

API = Path(__file__).resolve().parents[1]

#: The one function of a router that builds the envelope itself, and why it is a refusal all the same: it takes the status as its first argument.
BUILDS_ITS_OWN = {("routers/demo_request.py", "_refused")}


def not_a_plain_success(source: str) -> list[tuple[int, str]]:
    """Every answer that is not `api_response(True, ...)`: a call whose first argument is anything else, and a dict shaped like the
    envelope (`success` beside `data` or `error`) whose `success` is anything else, with the function each stands in."""
    out: list[tuple[int, str]] = []
    tree = ast.parse(source)

    def walk(node: ast.AST, inside: str) -> None:
        for child in ast.iter_child_nodes(node):
            here = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else inside
            if isinstance(child, ast.Call) and getattr(child.func, "id", getattr(child.func, "attr", None)) == "api_response":
                first = child.args[0] if child.args else next((k.value for k in child.keywords if k.arg == "success"), None)
                if not (isinstance(first, ast.Constant) and first.value is True):
                    out.append((child.lineno, here))
            if isinstance(child, ast.Dict):
                keys = {k.value: v for k, v in zip(child.keys, child.values, strict=True) if isinstance(k, ast.Constant)}
                said = keys.get("success")
                if said is not None and "data" in keys and not (isinstance(said, ast.Constant) and said.value is True):
                    out.append((child.lineno, here))
            walk(child, here)

    walk(tree, "<module>")
    return out


def _files() -> list[Path]:
    return sorted([*(API / "routers").rglob("*.py"), *(API / "services").rglob("*.py")])


def test_every_answer_a_route_gives_is_a_plain_success_or_an_error_status():
    found = []
    for path in _files():
        name = str(path.relative_to(API))
        found += [f"{name}:{line} (in {inside})" for line, inside in not_a_plain_success(path.read_text(encoding="utf-8"))
                  if (name, inside) not in BUILDS_ITS_OWN]
    assert not found, ("answered as HTTP 200 without having succeeded: raise HTTPException with a status and a sentence instead (the rule is in "
                       "this file's docstring):\n  " + "\n  ".join(found))


def test_the_scan_sees_each_shape_and_the_answers_it_scans():
    assert len(not_a_plain_success("def f():\n    return api_response(False, None, 'no')\n")) == 1
    assert len(not_a_plain_success("def f():\n    return api_response(\n        False, None,\n        'no')\n")) == 1
    assert len(not_a_plain_success("def f():\n    return models.api_response(False, None, 'no')\n")) == 1
    assert len(not_a_plain_success("def f():\n    return api_response(bool(sent), None, 'no')\n")) == 1
    assert len(not_a_plain_success("def f():\n    return api_response(success=ok, data=None)\n")) == 1
    assert len(not_a_plain_success("def f():\n    return {'success': ok, 'data': row, 'error': None}\n")) == 1
    assert not_a_plain_success("def f():\n    return api_response(True, {}, None)\n") == []
    assert not_a_plain_success("def f():\n    return {'success': sent, 'to': who}\n") == [], "a delivery's own note is not an answer"
    plain = sum(p.read_text(encoding="utf-8").count("api_response(True") for p in _files())
    assert plain > 1500, f"only {plain} plain successes were read: the scan has gone blind"


def test_the_one_function_that_builds_its_own_answer_is_still_there():
    for name, function in BUILDS_ITS_OWN:
        assert (function in {inside for _line, inside in not_a_plain_success((API / name).read_text(encoding="utf-8"))}), f"{name} {function}"


def refusals_with_no_sentence(source: str) -> list[int]:
    """Every `HTTPException` whose detail is missing, a list, or a dict without `message`: written there, or given its value in the same function."""
    out: list[int] = []

    def no_sentence(value: ast.AST | None, given: dict[str, ast.AST]) -> bool:
        if isinstance(value, ast.Name):
            value = given.get(value.id, value)
        if isinstance(value, ast.Dict):
            return "message" not in {k.value for k in value.keys if isinstance(k, ast.Constant)}
        return value is None or isinstance(value, (ast.List, ast.ListComp, ast.Set, ast.Tuple))

    for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        given = {t.id: a.value for a in ast.walk(fn) if isinstance(a, ast.Assign) for t in a.targets if isinstance(t, ast.Name)}
        for call in (c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "id", getattr(c.func, "attr", None)) == "HTTPException"):
            detail = next((k.value for k in call.keywords if k.arg == "detail"), call.args[1] if len(call.args) > 1 else None)
            if no_sentence(detail, given):
                out.append(call.lineno)
    return sorted(set(out))


def test_every_refusal_carries_a_sentence():
    found = [f"{path.relative_to(API)}:{line}" for path in [*_files(), *sorted((API / "core").rglob("*.py")), *sorted((API / "models").rglob("*.py"))]
             for line in refusals_with_no_sentence(path.read_text(encoding="utf-8"))]
    assert not found, "a refusal with no sentence for a screen to show: put one under `message`\n  " + "\n  ".join(found)


def test_the_scan_for_a_sentence_sees_each_shape():
    assert refusals_with_no_sentence("def f():\n    raise HTTPException(status_code=422, detail={'problems': p})\n") == [2]
    assert refusals_with_no_sentence("def f():\n    raise HTTPException(422, [e for e in errors])\n") == [2]
    assert refusals_with_no_sentence("def f():\n    raise HTTPException(status_code=404)\n") == [2]
    assert refusals_with_no_sentence("def f():\n    said = {'rows': 1}\n    raise HTTPException(status_code=409, detail=said)\n") == [3]
    assert refusals_with_no_sentence("def f():\n    raise HTTPException(status_code=422, detail={'message': 'No.', 'problems': p})\n") == []
    assert refusals_with_no_sentence("def f():\n    raise HTTPException(status_code=422, detail='No.')\n") == []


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


def test_a_registration_number_no_return_can_be_built_for_is_said_in_words():
    import routers.gst as mod
    r = _client(mod.router).post("/api/gst/gstr3b/compute", json={"gstin": "27AAAAA0000A1Z9", "period": "062025", "sales": [], "purchases": []})
    detail = r.json()["detail"]
    assert r.status_code == 422 and [e["field"] for e in detail["validation_errors"]] == ["gstin"]
    assert detail["message"].startswith("Invalid GSTIN 27AAAAA0000A1Z9: ") and detail["message"].endswith(".")


def test_an_automation_rule_that_is_not_there_is_a_not_found(monkeypatch):
    import routers.automation as mod
    monkeypatch.setattr(mod.automation_repo, "toggle_rule", lambda *_a, **_k: None)
    r = _client(mod.router).patch("/api/automation/rules/no-such-rule/toggle?enabled=false")
    assert r.status_code == 404 and r.json()["detail"] == "Rule not found"
