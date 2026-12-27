"""A member who never signed in is deleted when they are removed; one who did, or whom a record names, keeps their row (POST-A-705, POST-A-924).

The owner's phone check of 11-12-2026 (IST): an invitation that was sent and then withdrawn stayed on Team for good, as an
Inactive row, because nothing removed a member. `DELETE /api/identity/users/{id}` removes a member who never signed in (a
withdrawn or unanswered invitation: nothing they did names them) and refuses, in words, one who signed in between the read
and the delete. A Partner's act alone (`team` `write`), in the caller's firm alone, and in the audit log with the person's
name and role. Since POST-A-924 (27-12-2026 IST) one who did sign in, and one a record still names, are marked removed with
their row kept; what that does is `test_a_person_who_has_signed_in_is_removed_from_the_team_and_stays_on_what_they_did.py`.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.identity as idmod
from core.auth import get_current_user
from routers.identity import router as identity_router

PARTNER = {"id": "p", "firm_id": "F1", "role": "Partner", "email": "p@f", "auth_user_id": "auth-p"}
MANAGER = {"id": "m", "firm_id": "F1", "role": "Manager", "email": "m@f", "auth_user_id": "auth-m"}


class _StillNamed(Exception):
    """What supabase-py raises for a row another table's key still points at."""
    code = "23503"


class _FakeUsers:
    def __init__(self):
        self.users = {
            "never": {"id": "never", "firm_id": "F1", "role": "Executive", "email": "n@f", "full_name": "Neha Rao",
                      "is_active": False, "auth_user_id": None},
            "joined": {"id": "joined", "firm_id": "F1", "role": "Executive", "email": "j@f", "full_name": "Joy Das",
                       "is_active": False, "auth_user_id": "auth-j"},
            "other": {"id": "other", "firm_id": "F2", "role": "Executive", "email": "o@f", "full_name": "Om",
                      "is_active": False, "auth_user_id": None},
        }
        self.named: set[str] = set()
        self.joins_meanwhile: set[str] = set()

    def find_by_id(self, uid, *, firm_id):
        u = self.users.get(uid)
        return dict(u) if u and u.get("firm_id") == firm_id else None

    def delete_never_joined(self, uid, *, firm_id):
        if uid in self.named:
            raise _StillNamed()
        u = self.users.get(uid)
        if not u or u["firm_id"] != firm_id or u.get("auth_user_id") or uid in self.joins_meanwhile:
            return None
        return self.users.pop(uid)


@pytest.fixture()
def store(monkeypatch):
    fake = _FakeUsers()
    audit: list[tuple] = []
    monkeypatch.setattr(idmod, "user_repo", fake)
    monkeypatch.setattr(idmod, "log_event", lambda *a, **k: audit.append((a, k)))
    marked: list[str] = []
    monkeypatch.setattr(idmod.team_removal_service, "remove", lambda firm_id, member: marked.append(member["id"]) or True)
    fake.marked = marked
    return fake, audit


def _client(user):
    app = FastAPI()
    app.include_router(identity_router)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


def test_a_member_who_never_signed_in_is_removed_and_the_removal_is_in_the_audit_log(store):
    fake, audit = store
    r = _client(PARTNER).delete("/api/identity/users/never")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"id": "never", "removed": True, "kept_on_records": False}
    assert "never" not in fake.users and fake.marked == []
    (args, kwargs), = audit
    assert args[:4] == ("F1", "user", "never", "remove_never_joined")
    assert kwargs["actor_id"] == "auth-p", "the audit log names the auth id, as every other row of it does"
    assert kwargs["old_data"] == {"full_name": "Neha Rao", "role": "Executive"}, "the email is not kept"


@pytest.mark.parametrize("who", ["joined", "never"])
def test_a_member_who_signed_in_or_whom_a_record_names_is_marked_removed_and_never_deleted(store, who):
    fake, audit = store
    fake.named.add("never")
    r = _client(PARTNER).delete(f"/api/identity/users/{who}")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"id": who, "removed": True, "kept_on_records": True}
    assert who in fake.users and fake.marked == [who], "the row the edit log names is gone"
    assert [a[0][3] for a in audit] == ["remove_from_team"]


def test_one_who_signed_in_between_the_read_and_the_delete_is_not_removed(store):
    fake, audit = store
    fake.joins_meanwhile.add("never")
    r = _client(PARTNER).delete("/api/identity/users/never")
    assert r.status_code == 409 and audit == []


def test_another_firms_member_is_not_found_and_only_a_partner_may_remove(store):
    fake, audit = store
    assert _client(PARTNER).delete("/api/identity/users/other").status_code == 404
    assert _client(MANAGER).delete("/api/identity/users/never").status_code == 403
    assert "other" in fake.users and "never" in fake.users and audit == []


def test_the_real_store_deletes_only_a_never_joined_row_of_the_firm(monkeypatch):
    # Mock mode: the repository's own condition, not the fake's.
    import repositories.user_repository as ur
    monkeypatch.setattr(ur, "_USE_MOCK", True)
    rows = [
        {"id": "a", "firm_id": "F1", "auth_user_id": None},
        {"id": "b", "firm_id": "F1", "auth_user_id": "auth-b"},
        {"id": "c", "firm_id": "F2", "auth_user_id": None},
    ]
    monkeypatch.setattr(ur, "MOCK_TEAM_MEMBERS", rows, raising=False)
    repo = ur.UserRepository()
    monkeypatch.setattr(ur.UserRepository, "_mock_row", staticmethod(
        lambda uid, firm_id: next((u for u in rows if u["id"] == uid and u["firm_id"] == firm_id), None)))
    assert repo.delete_never_joined("b", firm_id="F1") is None, "a member who signed in"
    assert repo.delete_never_joined("c", firm_id="F1") is None, "another firm's"
    assert repo.delete_never_joined("a", firm_id="F1")["id"] == "a"
    assert [u["id"] for u in rows] == ["b", "c"]
