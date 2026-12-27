"""Somebody REMOVED from one practice's team joins another, or starts their own, with the sign-in they have always used (POST-A-939, 27-12-2026 IST).

One sign-in belongs to one practice, and a removed person's row keeps it, because what they did there names them (POST-A-924). So their address was
refused everywhere else. The sign-in moves now, in one database transaction (migration 941, proven in tests/test_941_*_pg.py); the row they leave keeps
their name. Somebody only switched off is still that practice's member and is refused, as before.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import repositories.assignment_repository as ar
import repositories.login_events_repository as le
import repositories.user_repository as ur
import routers.identity as idmod
from core.auth import get_current_user, get_jwt_user
from domain.firm.invite_token import stored_form
from routers.identity import invite_router
from routers.identity import router as identity_router
from routers.team import router as team_router
from services import email_service, user_permission_service

PARTNER_A = {"id": "pa", "firm_id": "A", "role": "Partner", "email": "pa@a", "auth_user_id": "auth-pa"}
TOKEN = "t" * 43


def _member(uid, firm, role="Executive", **more):
    return {"id": uid, "firm_id": firm, "role": role, "email": f"{uid}@x", "full_name": f"{uid} Name", "is_active": True, "status": "active",
            "auth_user_id": f"auth-{uid}", "deleted_at": None, **more}


@pytest.fixture()
def world(monkeypatch):
    rows = [_member("pa", "A", "Partner"),
            _member("joy", "A", email="joy@x", is_active=False, deleted_at="2026-12-01T00:00:00+00:00", sessions_revoked_at="2026-12-01T00:00:00+00:00"),
            _member("inv", "B", "Manager", email="Joy@x", auth_user_id=None, status="invited", invite_token=stored_form(TOKEN), invite_expires_at="2099-01-01T00:00:00+00:00")]
    monkeypatch.setattr(ur, "_USE_MOCK", True)
    monkeypatch.setattr(ur, "MOCK_TEAM_MEMBERS", rows, raising=False)
    monkeypatch.setattr(ur, "_mock_in_firm", lambda u, firm_id: u.get("firm_id") == firm_id)
    monkeypatch.setattr(ar, "_USE_MOCK", True)
    monkeypatch.setattr(ar, "_MOCK_ASSIGNMENTS", [])
    monkeypatch.setattr(idmod, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(user_permission_service, "clear_all", lambda *a: None)
    monkeypatch.setattr(email_service, "send_firm_invite", lambda to, **k: True)
    monkeypatch.setattr(idmod, "_user_lookup_cache", {"auth-joy": "Account disabled, a moment ago"})
    le._MOCK_EVENTS.clear()
    yield {u["id"]: u for u in rows}
    le._MOCK_EVENTS.clear()


def _app(jwt=None, member=None):
    app = FastAPI()
    for r in (invite_router, identity_router, team_router):
        app.include_router(r)
    app.dependency_overrides[get_jwt_user] = lambda: jwt or {"auth_user_id": "auth-joy", "email": "joy@x"}
    app.dependency_overrides[get_current_user] = lambda: member or PARTNER_A
    return TestClient(app, raise_server_exceptions=False)


def _accept(**jwt):
    return _app({"auth_user_id": "auth-joy", "email": "joy@x", **jwt}).post("/api/identity/accept-invite", json={"token": TOKEN})


def test_a_removed_person_joins_the_new_practice_and_the_old_one_keeps_their_name(world):
    r = _accept()
    assert r.status_code == 200 and r.json()["data"] == {"firm_id": "B", "role": "Manager", "full_name": "inv Name"}, r.text
    new, old = world["inv"], world["joy"]
    assert (new["auth_user_id"], new["status"], new["invite_token"]) == ("auth-joy", "active", None)
    assert new["sessions_revoked_at"] == old["sessions_revoked_at"], "a session from before they were removed opens nothing in the new practice"
    assert (old["auth_user_id"], old["former_auth_user_id"], old["full_name"]) == (None, "auth-joy", "joy Name") and old["deleted_at"]
    assert "auth-joy" not in idmod._user_lookup_cache, "the refusal of a moment ago would have answered their next request"


@pytest.mark.parametrize("still", [{"deleted_at": None}, {"deleted_at": None, "is_active": True}])
def test_somebody_switched_off_or_still_a_member_is_refused_and_told_what_to_do(world, still):
    world["joy"].update(still)
    r = _accept()
    assert r.status_code == 409 and "ask it to remove you from its team" in r.json()["detail"]
    assert world["joy"]["auth_user_id"] == "auth-joy" and world["inv"]["auth_user_id"] is None


def test_another_persons_address_is_refused_before_anything_moves(world):
    assert _accept(email="someone@else").status_code == 404
    assert world["joy"]["auth_user_id"] == "auth-joy"


@pytest.mark.parametrize("code, status", [("SI001", 409), ("SI002", 404)])
def test_what_the_database_refuses_is_answered_in_the_two_sentences_there_already_are(world, monkeypatch, code, status):
    def _refuses(*a, **k):
        raise ur.SignInNotMoved(code)
    monkeypatch.setattr(idmod.user_repo, "move_a_removed_members_sign_in", _refuses)
    r = _accept()
    assert (r.status_code, r.json()["detail"]) == (status, idmod.ALREADY_A_MEMBER if status == 409 else idmod._INVALID_INVITE)


def test_the_practice_they_left_still_names_them_and_is_not_told_they_went(world):
    before = _app().get("/api/team/people").json()["data"]["people"]
    assert _accept().status_code == 200
    after = _app().get("/api/team/people").json()["data"]["people"]
    assert after == before and next(p for p in after if p["id"] == "joy")["auth_user_id"] == "auth-joy"
    world["joy"]["deleted_at"] = None
    assert "former_auth_user_id" not in str(_app().get("/api/identity/users").json())


def test_the_old_practice_asks_them_back_with_an_ordinary_invitation_and_never_deletes_their_row(world):
    assert _accept().status_code == 200
    r = _app().post("/api/identity/users", json={"full_name": "Joy", "email": "joy@x", "role": "Executive"})
    assert r.status_code == 200 and r.json()["data"]["brought_back"] is False and r.json()["data"]["id"] == "joy"
    assert world["joy"]["status"] == "invited" and world["joy"]["auth_user_id"] is None
    # Not somebody who never joined: a removal marks the row, because the edit log names them by the sign-in they had.
    r = _app().delete("/api/identity/users/joy")
    assert r.status_code == 200 and r.json()["data"]["kept_on_records"] is True and world["joy"]["former_auth_user_id"] == "auth-joy"


def test_they_can_come_back_once_the_second_practice_has_removed_them_too(world):
    assert _accept().status_code == 200
    world["joy"].update({"deleted_at": None, "is_active": True, "status": "invited", "invite_token": stored_form("u" * 43), "invite_expires_at": "2099-01-01T00:00:00+00:00"})
    back = lambda: _app({"auth_user_id": "auth-joy", "email": "joy@x"}).post("/api/identity/accept-invite", json={"token": "u" * 43})  # noqa: E731
    assert back().status_code == 409, "they are a member of the second practice"
    world["inv"].update({"deleted_at": "2026-12-20T00:00:00+00:00", "is_active": False})
    assert back().status_code == 200
    assert (world["joy"]["auth_user_id"], world["joy"]["former_auth_user_id"], world["inv"]["former_auth_user_id"]) == ("auth-joy", None, "auth-joy")


class _Firms:
    """Enough of the database for POST /api/onboarding/firm: the caller's row, and what is inserted."""

    def __init__(self, mine):
        self.mine, self.inserted = mine, []

    def table(self, name):
        self._t, self._row = name, None
        return self

    def select(self, *_a): return self
    def eq(self, *_a): return self

    def insert(self, row):
        self.inserted.append((self._t, row))
        self._row = row
        return self

    def execute(self):
        data = [{**self._row, "id": "NEW"}] if self._row else (self.mine if self._t == "users" else [])
        return type("R", (), {"data": data})()


@pytest.mark.parametrize("removed", [True, False])
def test_a_removed_person_may_start_their_own_practice_and_a_member_may_not(world, monkeypatch, removed):
    import routers.onboarding as ob
    from middleware import public_rate_limit
    db = _Firms([{"id": "joy", "firm_id": "A", "deleted_at": "2026-12-01T00:00:00+00:00" if removed else None}])
    monkeypatch.setattr(ob, "get_service_supabase", lambda: db)
    monkeypatch.setattr(public_rate_limit, "enforce", lambda *a, **k: None, raising=False)
    app = FastAPI()
    app.include_router(ob.router)
    app.dependency_overrides[get_jwt_user] = lambda: {"auth_user_id": "auth-joy", "email": "joy@x"}
    r = TestClient(app, raise_server_exceptions=False).post("/api/onboarding/firm", json={"firm_name": "Joy & Co", "firm_email": "joy@x.in", "partner_name": "Joy"})
    if not removed:
        assert r.status_code == 409 and not db.inserted and world["joy"]["auth_user_id"] == "auth-joy"
        return
    assert r.status_code == 200, r.text
    row = next(row for table, row in db.inserted if table == "users")
    assert (row["auth_user_id"], row["role"], row["sessions_revoked_at"]) == ("auth-joy", "Partner", world["joy"]["sessions_revoked_at"])
    assert world["joy"]["auth_user_id"] is None and world["joy"]["former_auth_user_id"] == "auth-joy"
