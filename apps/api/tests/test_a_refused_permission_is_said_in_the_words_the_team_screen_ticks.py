"""A person refused by `core.permissions.rbac` is told what they may not do in the words a Partner ticks it by (POST-A-447).

The refusal read "You cannot perform 'write' on 'accounting' (role: Reviewer)" on whatever screen the person was standing on. The words here are the Team
screen's own, and this file holds the server's copy to the browser's (`apps/web/lib/access/permissionGroups.ts`), so the refusal and the tick say one thing.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from core.permission_words import ACTION_WORDS, PAIR_WORDS, PARTNERS_ALONE, RESOURCE_WORDS, pair_words, refused_sentence
from core.permissions import PERMISSIONS, rbac

REPO = Path(__file__).resolve().parents[3]
BROWSER = REPO / "apps/web/lib/access/permissionGroups.ts"
PAIRS = [(resource, action) for resource, actions in PERMISSIONS.items() for action in actions]


def _table(name: str) -> dict[str, str]:
    src = BROWSER.read_text(encoding="utf-8")
    body = src[src.index(f"const {name}"):]
    body = body[body.index("= {") + 3:body.index("\n};")]
    return {k: v for k, v in re.findall(r'^\s*"?([a-z_:]+?)"?: "([^"]+)",', body, re.M)}


@pytest.mark.parametrize("resource,action", PAIRS)
def test_every_permission_the_server_knows_has_words(resource, action):
    said = refused_sentence(resource, action)
    assert "_" not in said and "'" not in said.replace("practice's", "").replace("firm's", ""), said
    assert re.fullmatch(r"[A-Z].*\.", said)
    if resource not in PARTNERS_ALONE:
        assert pair_words(resource, action) in said


def test_the_browser_and_the_server_say_one_thing():
    theirs, actions = _table("RESOURCE_WORDS"), _table("ACTION_WORDS")
    assert len(theirs) > 20 and len(actions) >= 7, "the browser's table was not read: the comparison is blind"
    assert theirs == RESOURCE_WORDS
    assert actions == ACTION_WORDS
    assert _table("PAIR_WORDS") == {f"{resource}:{action}": words for (resource, action), words in PAIR_WORDS.items()}


def test_no_words_are_kept_for_a_permission_that_is_gone():
    assert set(RESOURCE_WORDS) == set(PERMISSIONS)
    assert set(PAIR_WORDS) <= set(PAIRS)


def test_a_pair_nobody_worded_is_refused_without_the_codes_names():
    assert refused_sentence("tarot", "read") == "Your access does not include this. A Partner can change what you may do, on the Team screen."


def test_the_route_answers_403_with_the_sentence_and_never_the_role():
    from core.auth import get_current_user
    app = FastAPI()
    may_write = rbac("accounting", "write")

    @app.get("/books")
    def books(_user: dict = Depends(may_write)):
        return {}

    app.dependency_overrides[get_current_user] = lambda: {"role": "Reviewer", "firm_id": "f"}
    answer = TestClient(app).get("/books")
    assert answer.status_code == 403
    assert answer.json()["detail"] == ("Your access does not include this. It needs: Add and change the books. A Partner can change what you may do, on the Team "
                                       "screen.")
    # Ticked for this one person, the same route answers.
    app.dependency_overrides[get_current_user] = lambda: {"role": "Reviewer", "firm_id": "f", "permission_overrides": {"accounting:write": True}}
    assert TestClient(app).get("/books").status_code == 200


def test_the_walk_as_a_role_looks_for_this_sentence():
    walk = (REPO / "apps/web/scripts/walkStack.mjs").read_text(encoding="utf-8")
    assert "Your access does not include this\\." in walk
    assert "Your access does not include this." in refused_sentence("accounting", "write")
