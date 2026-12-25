"""The practice's own records and its fee billing are a Partner's by the role, and every reader says the same (POST-A-879).

WHAT WAS WRONG
    Who may open the practice's fee billing was answered three ways. The database's policy on `billing_schedules` asked the role. The
    sentence a refused person reads, and the door that takes access requests, said no tick opens it. The server's own resolver honoured a
    tick, and the Team screen offered one, so a Manager a Partner ticked passed the route and was then refused by the database.

WHAT IS HELD
    A tick on `practice` or `billing` opens nothing for anybody but a Partner, is refused by the write door in words, and is not offered as
    a choice. A BLOCK is still honoured, because it only narrows. One list says which resources these are, and every reader takes it.
    The schedule's writers use the server's own client, which answers to no row policy, so each names the firm and the client.
"""
import ast
from pathlib import Path

import pytest

from core.permission_words import PARTNERS_ALONE, refused_sentence
from core.permissions import PERMISSIONS, can_user, get_accessible_resources
from services import access_request_service, user_permission_service
from tests.test_a_permission_write_is_validated_before_anything_is_written import _DB

API = Path(__file__).resolve().parents[1]
PAIRS = [(r, a) for r in sorted(PARTNERS_ALONE) for a in sorted(PERMISSIONS[r])]
NOT_PARTNERS = ["Manager", "Executive", "Reviewer"]


def _user(role, overrides):
    return {"role": role, "permission_overrides": overrides}


@pytest.mark.parametrize("role", NOT_PARTNERS)
@pytest.mark.parametrize("resource,action", PAIRS)
def test_a_tick_that_reached_the_table_opens_nothing(role, resource, action):
    ticked = {f"{resource}:{action}": True}
    assert can_user(_user(role, ticked), resource, action) is False
    assert action not in get_accessible_resources(role, ticked).get(resource, []), "a screen is told what rbac() will do"


@pytest.mark.parametrize("resource,action", PAIRS)
def test_a_partner_holds_it_and_a_block_is_still_honoured(resource, action):
    assert can_user(_user("Partner", None), resource, action) is True
    assert can_user(_user("Partner", {f"{resource}:{action}": True}), resource, action) is True
    assert can_user(_user("Partner", {f"{resource}:{action}": False}), resource, action) is False


def test_every_other_permission_is_still_decided_by_the_persons_own_tick():
    for resource, actions in PERMISSIONS.items():
        for action in actions:
            if resource not in PARTNERS_ALONE:
                assert can_user(_user("Reviewer", {f"{resource}:{action}": True}), resource, action) is True, (resource, action)


@pytest.mark.parametrize("role", NOT_PARTNERS)
@pytest.mark.parametrize("resource,action", PAIRS)
def test_the_write_door_refuses_the_tick_before_it_writes_anything(role, resource, action):
    db = _DB()
    member = {"id": "u1", "role": role}
    with pytest.raises(user_permission_service.PermissionWriteRefused) as refused:
        user_permission_service.set_permissions(db, "F1", member, {"gst:read": True, f"{resource}:{action}": True}, "p1")
    assert "open to Partners only" in str(refused.value) and ":" not in str(refused.value), "a sentence, not the code's name for it"
    assert db.writes == [] and db.rows == []


def test_a_block_and_a_return_to_the_role_are_taken():
    db = _DB()
    grid = user_permission_service.set_permissions(db, "F1", {"id": "u1", "role": "Partner"}, {"billing:read": False}, "p1")
    assert grid["overrides"] == {"billing:read": False}
    assert user_permission_service.set_permissions(db, "F1", {"id": "u1", "role": "Partner"}, {"billing:read": None}, "p1")["overrides"] == {}


def test_the_screen_is_told_which_ones_cannot_be_allowed_and_one_list_says_so():
    served = {(p["resource"], p["action"]): p["partners_alone"] for p in user_permission_service.vocabulary()}
    assert {pair for pair, alone in served.items() if alone} == set(PAIRS)
    assert access_request_service.NOT_REQUESTABLE_RESOURCES is PARTNERS_ALONE
    for resource, action in PAIRS:
        assert refused_sentence(resource, action) == "The practice's own records and its fee billing are open to Partners only."


def test_the_three_writers_of_a_schedule_use_the_servers_client_and_an_edit_names_the_client():
    tree = ast.parse((API / "services" / "billing_service.py").read_text(encoding="utf-8"))
    writes = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("insert", "update", "delete", "upsert")):
            continue
        table = node.func.value
        if isinstance(table, ast.Call) and getattr(table.func, "attr", "") == "table" and ast.unparse(table.args[0]) == "'billing_schedules'":
            writes.append((node.func.attr, ast.unparse(table.func.value)))
    assert sorted(verb for verb, _ in writes) == ["insert", "update", "update"]
    assert all(handle.startswith("privileged_for(") for _, handle in writes), writes
    edits = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "execute"
             and ".table('billing_schedules').update(" in ast.unparse(n)]
    assert len(edits) == 2 and all(".eq('firm_id', firm_id).eq('client_id', " in e for e in edits), edits
    assert 'client_id=sched["client_id"]' in (API / "routers" / "billing.py").read_text(encoding="utf-8")
