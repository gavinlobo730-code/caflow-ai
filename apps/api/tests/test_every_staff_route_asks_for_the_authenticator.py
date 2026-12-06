"""Every staff route that can reach a client's data asks for the authenticator, and so does every staff role (POST-B-013).

WHAT WAS WRONG
    `mfa_guard` sat on seven routers: payroll and the salary certificates, and firm administration (firms, assignments,
    identity, practice, billing, the data export), plus approving and rejecting a request. The books, the bank, GST,
    TDS, income tax, the documents and the client records answered a password-only (aal1) session, and
    MFA_REQUIRED_ROLES defaulted to Partner and Manager, so an Executive or a Reviewer, who read those every day, was
    never asked for a second factor at all. Of 1,256 staff routes, 1,092 did not ask.

WHAT THE OWNER DECIDED (29-11-2026, built on 4-12-2026's go-ahead)
    All staff who can see client data use the authenticator code, on every screen that shows client data, entered
    once per sign-in. DPDP Rule 6 names multi-factor authentication among the safeguards.

WHAT IS HELD
    * every route whose caller is a member of staff (its dependencies reach `get_current_user`) also reaches
      `mfa_guard`, except the routes named in EXEMPT, each with the reason it must answer before a person has an
      authenticator; the list is compared EXACTLY, so a new staff router mounted without the guard fails here, and an
      exemption that has been guarded since (or no longer exists) has to be taken off;
    * the default roles are every staff role, and include everyone who can read a client;
    * through the real app, with the guard on, an Executive and a Reviewer at aal1 are refused on a client-data route
      with the guard's own sentence, at aal2 they are not refused by it, and the policy route still answers them at aal1.

    The routes are read off the app itself, so the check holds however a router is mounted: by `_STAFF`, by
    `_MFA_GUARD`, or route by route.
"""
from __future__ import annotations

import pytest
from fastapi.dependencies.utils import get_dependant, get_parameterless_sub_dependant
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from core import auth
from core.permissions import PERMISSIONS, Role
from core.security_config import mfa_required_roles

MFA_SENTENCE = "Multi-factor authentication required for this action."

#: The staff routes that answer an aal1 session, and why each must. Shrinks; grows only with a reason a person would accept.
EXEMPT: dict[tuple[str, str], str] = {
    ("GET", "/api/security/mfa-policy"):
        "tells a person at aal1 that they must set up an authenticator, and what it will open; behind the guard it would "
        "answer only the people who no longer need it",
    ("POST", "/api/approvals"):
        "a person whose authenticator is lost is at aal1, and asking a Partner to reset it is the only thing they can do "
        "(POST-A-006); approving and rejecting stay behind the guard",
    ("POST", "/api/approvals/{request_id}/cancel"):
        "withdrawing that reset request, from the same aal1 session",
    ("POST", "/api/onboarding/seed-coa"):
        "the new firm's chart of accounts, seeded by the new-firm wizard before its last step sends the owner to set up "
        "an authenticator; it holds no client's data",
    ("POST", "/api/firm-hsn-library/"):
        "adding a code to the firm's own HSN list, which the new-firm wizard does before that last step; it holds no "
        "client's data, and every other route of the list asks for the authenticator",
}


def _calls(route) -> set:
    """Every dependency the route runs, its mount's included."""
    dep = get_dependant(path=route.path_format, call=route.endpoint)
    for d in route.dependencies:
        dep.dependencies.insert(0, get_parameterless_sub_dependant(depends=d, path=route.path_format))
    out, stack = set(), [dep]
    while stack:
        d = stack.pop()
        if d.call is not None:
            out.add(d.call)
        stack.extend(d.dependencies)
    return out


def _staff_routes():
    import main
    for route in main.app.routes:  # flattened by conftest
        # A plain Starlette route (the API docs page, where they are switched on) has no dependencies and no caller.
        if not isinstance(route, APIRoute):
            continue
        calls = _calls(route)
        if auth.get_current_user in calls:
            for method in route.methods:
                yield (method, route.path), auth.mfa_guard in calls


def test_every_staff_route_asks_for_the_authenticator_but_the_named_few():
    routes = dict(_staff_routes())
    assert len(routes) >= 1000, len(routes)  # the reader sees the app, not a corner of it
    open_ = {key for key, guarded in routes.items() if not guarded}
    assert open_ == set(EXEMPT), (
        f"staff routes that answer without the authenticator and are not named: {sorted(open_ - set(EXEMPT))}; "
        f"named but guarded or gone: {sorted(set(EXEMPT) - open_)}")
    for key, reason in EXEMPT.items():
        assert len(reason) > 40, key


def test_the_default_roles_are_every_staff_role_and_every_reader_of_a_client(monkeypatch):
    monkeypatch.delenv("MFA_REQUIRED_ROLES", raising=False)
    staff = {r.value for r in Role} - {Role.CLIENT.value}
    assert mfa_required_roles() == staff == {"Partner", "Manager", "Executive", "Reviewer"}
    assert {r.value for r in PERMISSIONS["client"]["read"]} <= mfa_required_roles()


@pytest.fixture()
def app_as(monkeypatch):
    import main
    monkeypatch.setenv("REQUIRE_MFA", "true")
    monkeypatch.delenv("MFA_REQUIRED_ROLES", raising=False)

    def make(role: str, aal: str) -> TestClient:
        main.app.dependency_overrides[auth.get_current_user] = lambda: {
            "id": "u-1", "firm_id": "F-1", "role": role, "aal": aal, "email": "x@example.com"}
        return TestClient(main.app, raise_server_exceptions=False)

    yield make
    main.app.dependency_overrides.pop(auth.get_current_user, None)


@pytest.mark.parametrize("role", ["Executive", "Reviewer", "Manager", "Partner"])
@pytest.mark.parametrize("path", ["/api/clients", "/api/tasks"])
def test_a_password_only_session_is_refused_on_client_data_and_a_second_factor_is_not(app_as, role, path):
    refused = app_as(role, "aal1").get(path)
    assert refused.status_code == 403 and refused.json().get("detail") == MFA_SENTENCE, (role, path, refused.text[:200])
    passed = app_as(role, "aal2").get(path)
    assert not (passed.status_code == 403 and MFA_SENTENCE in passed.text), (role, path)


@pytest.mark.parametrize("role", ["Executive", "Reviewer"])
def test_the_policy_still_answers_at_aal1_and_says_the_guard_covers_them(app_as, role):
    body = app_as(role, "aal1").get("/api/security/mfa-policy").json()
    assert body["success"] is True and body["data"]["applies_to_caller"] is True
    assert body["data"]["locked_sentence"].startswith("Every client's books, bank, returns and documents")
