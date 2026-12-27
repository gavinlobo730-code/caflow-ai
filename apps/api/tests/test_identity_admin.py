"""M6 — identity administration backend: role matrix, audit, session revocation."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.identity as idmod
from domain.firm.invite_token import lookup_values, stored_form
from services import staff_invite_service
import repositories.login_events_repository as le
from routers.identity import router as identity_router
from core.auth import get_current_user, get_jwt_user

PARTNER = {"id": "p", "firm_id": "F1", "role": "Partner", "email": "p@f"}
MANAGER = {"id": "m", "firm_id": "F1", "role": "Manager", "email": "m@f"}
EXEC = {"id": "e", "firm_id": "F1", "role": "Executive", "email": "e@f"}


class _FakeUserRepo:
    def __init__(self):
        self.users = {"t1": {"id": "t1", "firm_id": "F1", "role": "Executive", "email": "t@f", "is_active": True}}
    # firm_id is a required keyword on the real repository (it reads as the
    # service role, so the firm filter is the tenant boundary); the fake
    # honours it the same way — another firm's id matches nothing.
    def find_by_id(self, uid, *, firm_id):
        u = self.users.get(uid)
        return u if u and u.get("firm_id") == firm_id else None
    def update(self, uid, data, *, firm_id):
        u = self.find_by_id(uid, firm_id=firm_id)
        if u is None:
            return None
        u.update(data)
        return u
    def create(self, data):
        uid = "new1"; self.users[uid] = {"id": uid, **data}; return self.users[uid]
    def find_all(self, firm_id=None):
        return [u for u in self.users.values() if u.get("firm_id") == firm_id]
    def find_by_invite_token(self, token):
        values = lookup_values(token)
        return next((u for u in self.users.values()
                     if u.get("invite_token") in values and not u.get("auth_user_id")), None)
    def find_removed_by_email(self, email, *, firm_id):
        return next((u for u in self.users.values() if u.get("firm_id") == firm_id and u.get("deleted_at")
                     and (u.get("email") or "").lower() == email.lower()), None)
    def find_linked_member(self, auth_user_id):
        return next((u for u in self.users.values() if u.get("auth_user_id") == auth_user_id), None)
    def invite_columns(self, uid, *, firm_id):
        u = self.find_by_id(uid, firm_id=firm_id)
        return {"invite_token": u.get("invite_token"), "invite_expires_at": u.get("invite_expires_at")} if u else None


#: Every token an invitation was issued with, by its stored form: the store keeps only the hash (POST-A-445).
ISSUED: dict[str, str] = {}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    le._MOCK_EVENTS.clear()
    ISSUED.clear()

    def _issue():
        token = f"test-token-{len(ISSUED) + 1:02d}-" + "x" * 30
        ISSUED[stored_form(token)] = token
        return token
    monkeypatch.setattr(staff_invite_service, "_new_token", _issue)
    fake = _FakeUserRepo()
    monkeypatch.setattr(idmod, "user_repo", fake)
    audit = []
    monkeypatch.setattr(idmod, "log_event", lambda *a, **k: audit.append(a[3]))
    yield fake, audit
    le._MOCK_EVENTS.clear()


def _client(user):
    app = FastAPI()
    app.include_router(identity_router)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


# ── RBAC matrix ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("user,code", [(PARTNER, 200), (MANAGER, 403), (EXEC, 403)])
def test_only_partner_can_suspend(user, code):
    assert _client(user).post("/api/identity/users/t1/suspend").status_code == code


def test_manager_can_read_login_history():
    assert _client(MANAGER).get("/api/identity/login-history").status_code == 200
    assert _client(EXEC).get("/api/identity/login-history").status_code == 403


# ── Suspend kills sessions + audits ─────────────────────────────────────────────

def test_suspend_sets_inactive_and_revokes_sessions(_setup):
    fake, audit = _setup
    _client(PARTNER).post("/api/identity/users/t1/suspend")
    assert fake.users["t1"]["is_active"] is False
    assert fake.users["t1"].get("sessions_revoked_at")  # session revocation stamped
    assert "suspend" in audit
    assert any(e["event"] == "suspended" for e in le._MOCK_EVENTS)


def test_force_logout_stamps_revocation_and_audits(_setup):
    fake, audit = _setup
    _client(PARTNER).post("/api/identity/users/t1/force-logout")
    assert fake.users["t1"].get("sessions_revoked_at")
    assert "force_logout" in audit
    assert any(e["event"] == "forced_logout" for e in le._MOCK_EVENTS)


def test_force_logout_all(_setup):
    fake, _ = _setup
    r = _client(PARTNER).post("/api/identity/force-logout-all")
    assert r.status_code == 200 and r.json()["data"]["users_affected"] >= 1


def test_role_change_validates_canonical(_setup):
    assert _client(PARTNER).patch("/api/identity/users/t1/role", json={"role": "Wizard"}).status_code == 400
    assert _client(PARTNER).patch("/api/identity/users/t1/role", json={"role": "Manager"}).status_code == 200


def test_create_user_rejects_bad_role():
    assert _client(PARTNER).post("/api/identity/users",
                                 json={"full_name": "X", "email": "x@f", "role": "Nope"}).status_code == 400


def test_cross_firm_user_not_found():
    # t1 is in F1; a Partner from F2 cannot act on it.
    p2 = {"id": "p2", "firm_id": "F2", "role": "Partner", "email": "p2@f"}
    assert _client(p2).post("/api/identity/users/t1/suspend").status_code == 404


# ── F21 fix: create_user issues a token; accept-invite is the only linking path ──

def _jwt_client(jwt_user):
    app = FastAPI()
    app.include_router(idmod.invite_router)
    app.dependency_overrides[get_jwt_user] = lambda: jwt_user
    return TestClient(app, raise_server_exceptions=False)


def _token(fake, created):
    """The token the invitation's mail carried. The answer to the Partner no longer carries it and the store keeps
    only its hash (POST-A-445), so it is read back from what was issued."""
    return ISSUED[fake.users[created["id"]]["invite_token"]]


def test_create_user_issues_an_invite_token(_setup):
    fake, _ = _setup
    r = _client(PARTNER).post("/api/identity/users",
                              json={"full_name": "New Hire", "email": "new@f.test", "role": "Executive"})
    assert r.status_code == 200
    body = r.json()["data"]
    assert "invite_token" not in body, "the token reaches the invitee's mailbox and nobody else"
    stored = fake.users[body["id"]]
    assert stored["invite_token"].startswith("sha256:"), "only the token's hash is stored"
    assert len(_token(fake, body)) > 20
    assert body["status"] == "invited" and body.get("auth_user_id") is None


def test_accept_invite_links_the_verified_identity_using_the_invite_role_and_firm(_setup):
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Manager"}).json()["data"]
    token = _token(fake, created)

    r = _jwt_client({"auth_user_id": "real-auth-uid-123", "email": "new@f.test"}) \
        .post("/api/identity/accept-invite", json={"token": token})
    assert r.status_code == 200
    body = r.json()["data"]
    # Firm and role come from the SERVER-CREATED invite row — never client-supplied.
    assert body["firm_id"] == "F1" and body["role"] == "Manager"
    linked = fake.users[created["id"]]
    assert linked["auth_user_id"] == "real-auth-uid-123" and linked["status"] == "active"
    assert linked["invite_token"] is None and linked["invite_expires_at"] is None


def test_accept_invite_rejects_unknown_token(_setup):
    r = _jwt_client({"auth_user_id": "attacker-uid", "email": "attacker@evil.test"}) \
        .post("/api/identity/accept-invite", json={"token": "attacker-guessed-token"})
    assert r.status_code == 404


def test_accept_invite_rejects_email_mismatch(_setup):
    """F21 regression lock: an attacker who somehow obtains a real invite token
    cannot redeem it under a DIFFERENT verified identity/email."""
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Partner"}).json()["data"]
    r = _jwt_client({"auth_user_id": "attacker-uid", "email": "attacker@evil.test"}) \
        .post("/api/identity/accept-invite", json={"token": _token(fake, created)})
    assert r.status_code == 404


def test_accept_invite_rejects_expired_token(_setup):
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Executive"}).json()["data"]
    from datetime import datetime, timedelta, timezone
    fake.users[created["id"]]["invite_expires_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    r = _jwt_client({"auth_user_id": "real-uid", "email": "new@f.test"}) \
        .post("/api/identity/accept-invite", json={"token": _token(fake, created)})
    assert r.status_code == 404


def test_accept_invite_is_single_use(_setup):
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Executive"}).json()["data"]
    jwt = {"auth_user_id": "real-uid", "email": "new@f.test"}
    token = _token(fake, created)
    first = _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": token})
    assert first.status_code == 200
    # POST-A-481: the person who joined, repeating it, is told they have joined and nothing is linked twice.
    replay = _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": token})
    assert replay.status_code == 200
    assert replay.json()["data"]["already_joined"] is True
    assert replay.json()["data"]["role"] == "Executive" and replay.json()["data"]["firm_id"] == "F1"
    # ... but anybody else holding the spent token is refused, as before.
    stranger = _jwt_client({"auth_user_id": "someone-else", "email": "stranger@evil.test"}) \
        .post("/api/identity/accept-invite", json={"token": token})
    assert stranger.status_code == 404


def test_a_repeat_of_accept_invite_names_the_membership_and_nothing_else(_setup):
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Manager"}).json()["data"]
    jwt = {"auth_user_id": "real-uid", "email": "NEW@f.test"}
    token = _token(fake, created)
    assert _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": token}).status_code == 200
    again = _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": token})
    assert again.status_code == 200
    body = again.json()["data"]
    assert body == {"firm_id": "F1", "role": "Manager", "full_name": "New Hire", "already_joined": True}
    # even a token that never existed answers a member with their own membership (it tells them nothing about tokens)
    assert _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": "never-existed"}).status_code == 200
    # a sign-in that is not a member still gets the one refusal for an unknown token
    assert _jwt_client({"auth_user_id": "nobody", "email": "nobody@f.test"}) \
        .post("/api/identity/accept-invite", json={"token": "never-existed"}).status_code == 404


def test_a_suspended_member_repeating_accept_invite_is_not_told_they_have_joined(_setup):
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Executive"}).json()["data"]
    jwt = {"auth_user_id": "real-uid", "email": "new@f.test"}
    token = _token(fake, created)
    assert _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": token}).status_code == 200
    fake.users[created["id"]]["is_active"] = False
    assert _jwt_client(jwt).post("/api/identity/accept-invite", json={"token": token}).status_code == 404


def test_accept_invite_cannot_forge_firm_or_role_via_request_body(_setup):
    """F21 regression lock: the endpoint's body schema only accepts a token — there
    is no firm_id/role field an attacker could supply even if they tried."""
    fake, _ = _setup
    created = _client(PARTNER).post("/api/identity/users",
        json={"full_name": "New Hire", "email": "new@f.test", "role": "Executive"}).json()["data"]
    r = _jwt_client({"auth_user_id": "real-uid", "email": "new@f.test"}).post(
        "/api/identity/accept-invite",
        json={"token": _token(fake, created), "firm_id": "SOME-OTHER-FIRM", "role": "Partner"},
    )
    assert r.status_code == 200
    assert r.json()["data"]["role"] == "Executive" and r.json()["data"]["firm_id"] == "F1"
