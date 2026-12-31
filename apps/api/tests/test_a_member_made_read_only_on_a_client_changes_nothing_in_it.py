"""A member a Partner has made read-only on a client looks at that client and changes nothing in it, at the API (POST-B-345).

THE RULES UNDER TEST
    * `rbac()` marks the person when the action CHANGES something (anything but read, export, the time report and asking the
      assistant), and leaves a look unmarked; the mark is on a copy, so the cached person is never marked.
    * `assert_client_access` refuses a marked change on a client the member may only read, with a 403 in words, and lets a look, a
      change to another client and a firm-level row through. A Partner is never read-only.
    * The router guard, which runs before the handler, reads the route's own guards, so a route that changes something is refused
      on a read-only client even when the client is named only in the address or the body.
    * A Partner switches an existing assignment to read-only and back; a member who is not assigned is told to be assigned first,
      a Partner member cannot be made read-only, the change is logged, and only a Partner may make it.
    * The caller's own permissions carry the clients that are read-only for them, so a screen can say so.
"""
from __future__ import annotations

from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.testclient import TestClient

import core.authz as authz
import core.permissions as perms
from core.auth import get_current_user
from services.internal_client_service import require_client_access
from tests import stores

FIRM = "firm-ro"
CLIENT, OTHER = "00000000-0000-4000-8000-00000000c0a1", "00000000-0000-4000-8000-00000000c0a2"
ITS_CLIENTS = {FIRM: [CLIENT, OTHER]}
ITS_MEMBERS = {FIRM: ["exec-1"]}
ITS_ROWS = {"users": [{"id": "exec-1", "firm_id": FIRM, "client_id": CLIENT}]}
EXEC = {"id": "exec-1", "auth_user_id": "a-exec", "firm_id": FIRM, "role": "Executive", "email": "e@ro.in"}
PARTNER = {"id": "partner-1", "auth_user_id": "a-partner", "firm_id": FIRM, "role": "Partner", "email": "p@ro.in"}


@pytest.fixture
def read_only(monkeypatch):
    """The member is read-only on CLIENT and nothing else (the database's answer, stood in for)."""
    monkeypatch.setattr(authz, "read_only_client_ids", lambda user: set() if user.get("role") == "Partner" else {CLIENT})


# ═══ the mark ═════════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("action, marked", [("read", False), ("write", True)])
def test_rbac_marks_a_change_and_never_a_look_and_never_the_cached_person(action, marked):
    person = dict(EXEC)
    out = perms.rbac("accounting", action)(current_user=person)
    assert (perms.ACTING_TO_CHANGE in out) is marked
    assert perms.ACTING_TO_CHANGE not in person, "the person the cache holds must not be marked"
    if marked:
        assert out[perms.ACTING_TO_CHANGE] == "accounting:write"


def test_the_looking_actions_are_the_four_that_change_nothing():
    assert perms.LOOKING_ACTIONS == {"read", "export", "report", "copilot"}
    every_action = {a for actions in perms.PERMISSIONS.values() for a in actions}
    assert perms.LOOKING_ACTIONS <= every_action, "a looking action no resource carries is a spelling mistake"


# ═══ the refusal ═════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_change_to_a_read_only_client_is_refused_in_words(read_only):
    changing = {**EXEC, perms.ACTING_TO_CHANGE: "client:write"}
    with pytest.raises(HTTPException) as e:
        authz.assert_client_access(changing, CLIENT)
    assert e.value.status_code == 403 and e.value.detail == authz.READ_ONLY_REFUSAL


def test_a_look_another_client_a_firm_row_and_a_partner_are_let_through(read_only):
    authz.assert_client_access(EXEC, CLIENT)                                              # a look
    authz.assert_client_access({**EXEC, perms.ACTING_TO_CHANGE: "client:write"}, OTHER)   # another client
    authz.assert_client_access({**EXEC, perms.ACTING_TO_CHANGE: "client:write"}, None)    # a firm-level row
    authz.assert_client_access({**PARTNER, perms.ACTING_TO_CHANGE: "client:write"}, CLIENT)


def test_a_partner_is_never_read_only_and_the_database_is_not_even_asked(monkeypatch):

    def boom():
        raise AssertionError("asked the database about a Partner")
    monkeypatch.setattr(authz, "_db", boom)
    assert authz.read_only_client_ids(PARTNER) == set()


# ═══ the router guard ════════════════════════════════════════════════════════════════════════════════════════════════

_LOOK_BOOKS = perms.rbac("accounting", "read")
_CHANGE_BOOKS = perms.rbac("accounting", "write")


def _app(user: dict) -> TestClient:
    router = APIRouter(prefix="/x")

    @router.get("/{client_id}")
    def look(client_id: str, current_user: dict = Depends(_LOOK_BOOKS)):
        return {"ok": True}

    @router.post("/{client_id}")
    def change(client_id: str, current_user: dict = Depends(_CHANGE_BOOKS)):
        return {"ok": True}

    @router.post("")
    def change_by_body(body: dict, client_id: Annotated[str | None, Query()] = None,
                       current_user: dict = Depends(_CHANGE_BOOKS)):
        return {"ok": True}

    app = FastAPI()
    app.include_router(router, dependencies=[Depends(require_client_access)])
    app.dependency_overrides[get_current_user] = lambda: dict(user)
    return TestClient(app)


def test_the_router_guard_refuses_a_route_that_changes_a_read_only_client_and_lets_a_look_through(read_only):
    c = _app(EXEC)
    assert c.get(f"/x/{CLIENT}").status_code == 200
    refused = c.post(f"/x/{CLIENT}")
    assert refused.status_code == 403 and refused.json()["detail"] == authz.READ_ONLY_REFUSAL
    assert c.post(f"/x/{OTHER}").status_code == 200
    by_body = c.post("/x", json={"client_id": CLIENT})
    assert by_body.status_code == 403, "a client named only in the body is the same client"
    assert _app(PARTNER).post(f"/x/{CLIENT}").status_code == 200


_COMPUTE = perms.rbac("gst", "compute")
_LOOK = perms.rbac("gst", "read")


def test_route_change_actions_reads_a_routes_own_guards():
    app = FastAPI()

    @app.post("/a")
    def a(current_user: dict = Depends(_COMPUTE)):
        return {}

    @app.get("/b")
    def b(current_user: dict = Depends(_LOOK)):
        return {}

    routes = {r.path: r for r in app.routes if getattr(r, "path", "") in ("/a", "/b")}
    assert perms.route_change_actions(routes["/a"]) == ["gst:compute"]
    assert perms.route_change_actions(routes["/b"]) == []
    assert perms.route_change_actions(None) == []


# ═══ the Partner's switch ════════════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def switch(monkeypatch):
    import repositories.assignment_repository as repo_mod
    import routers.assignments as A
    stores.USER_CLIENT_ASSIGNMENTS.hold([{"id": "asg-1", "firm_id": FIRM, "user_id": "exec-1", "client_id": CLIENT}])
    events = []
    monkeypatch.setattr(A, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(A.client_repo, "find_by_id", lambda cid, firm_id=None: {"id": cid, "firm_id": firm_id, "is_internal": False})
    return A, repo_mod, events


def test_a_partner_makes_an_assignment_read_only_and_full_again_and_it_is_logged(switch):
    A, repo_mod, events = switch
    out = A.set_assignment_access(A.AccessBody(user_id="exec-1", client_id=CLIENT, access="read_only"), current_user=PARTNER)
    assert out["data"]["access"] == "read_only" and stores.USER_CLIENT_ASSIGNMENTS[0]["access"] == "read_only"
    listed = A.list_user_assignments("exec-1", current_user=PARTNER)["data"]
    assert listed["client_ids"] == [CLIENT] and listed["read_only_client_ids"] == [CLIENT]
    A.set_assignment_access(A.AccessBody(user_id="exec-1", client_id=CLIENT, access="full"), current_user=PARTNER)
    assert A.list_user_assignments("exec-1", current_user=PARTNER)["data"]["read_only_client_ids"] == []
    [(first, kw), _second] = events
    assert first[3] == "access" and kw["old_data"]["access"] == "full" and kw["new_data"]["access"] == "read_only"


def test_a_member_not_assigned_to_the_client_is_told_to_be_assigned_first(switch):
    A, _repo, events = switch
    with pytest.raises(HTTPException) as e:
        A.set_assignment_access(A.AccessBody(user_id="exec-1", client_id=OTHER, access="read_only"), current_user=PARTNER)
    assert e.value.status_code == 404 and "Assign the client to them first" in e.value.detail and events == []


def test_a_partner_member_cannot_be_made_read_only(switch, monkeypatch):
    A, _repo, _events = switch
    monkeypatch.setattr(A.user_repo, "find_by_id", lambda uid, firm_id=None: {"id": uid, "firm_id": firm_id, "role": "Partner"})
    with pytest.raises(HTTPException) as e:
        A.set_assignment_access(A.AccessBody(user_id="exec-1", client_id=CLIENT, access="read_only"), current_user=PARTNER)
    assert e.value.status_code == 422 and "cannot be made read-only" in e.value.detail


def test_only_a_partner_may_make_the_switch():
    assert perms.can_user(PARTNER, "assignment", "write") and not perms.can_user(EXEC, "assignment", "write")
    assert not perms.can_user({**EXEC, "role": "Manager"}, "assignment", "write")


def test_the_callers_permissions_carry_the_clients_that_are_read_only_for_them(read_only, monkeypatch):
    import routers.identity as I
    monkeypatch.setattr(I, "read_only_client_ids", authz.read_only_client_ids)
    assert I.my_permissions(current_user=EXEC)["data"]["read_only_clients"] == [CLIENT]
    assert I.my_permissions(current_user=PARTNER)["data"]["read_only_clients"] == []
