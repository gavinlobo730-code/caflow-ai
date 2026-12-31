"""
P0 security hotfix regression — platform_purge_firm authorization (audit C7), on the route that now carries out a purge.

Defense has three layers; this suite covers the two that run without a database
(the application layer). The SQL-grant layer and the in-body SECURITY DEFINER
guard are verified against the live database (see the hotfix deliverable) and by
migrations/141_hotfix_platform_purge_firm_authz.sql.

Since 3-12-2026 a firm is purged only by POST /api/platform/purge-requests/{id}/confirm, after a request has waited 24 hours
(POST-B-350; the immediate DELETE /api/platform/firms/{id}/permanent is gone). Layer under test here, on that route:
  * anonymous / non-platform-admin  → 404 (surface not even discoverable)
  * platform admin WITHOUT MFA      → 403 (aal2 required)
  * platform admin WITH MFA, confirming a request past its wait with the firm's name → the delete's steps are set going
    (`platform_purge_firm_step`, POST-A-700), here run in place and answering done at the first call
An unauthorized caller can therefore never reach the purge RPC at all.
"""
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

import middleware.platform_auth as pa
import routers.platform as plat
from core.auth import get_jwt_user


_REQUEST = {"id": "REQ-1", "target_firm_id": "FIRM-1", "firm_name": "Acme & Co", "requested_by_auth_id": "someone-else",
            "requested_by_email": "other@y.z", "requested_at": "2026-12-01T10:00:00+00:00", "wipe_after": "2026-12-02T10:00:00+00:00",
            "status": "waiting"}


class _FakeQuery:
    def __init__(self, db, table):
        self.db, self.table = db, table
    def select(self, *a, **k): return self
    def eq(self, *a, **k): return self
    def neq(self, *a, **k): return self
    def in_(self, *a, **k): return self
    def order(self, *a, **k): return self
    def limit(self, *a, **k): return self
    def lte(self, *a, **k): return self
    def maybe_single(self): return self
    def insert(self, *a, **k): return self
    def upsert(self, *a, **k): return self
    def update(self, *a, **k): self._update = True; return self      # the request is marked carried out after the purge
    def execute(self):
        data = {"firms": self.db.firm, "platform_purge_requests": [dict(self.db.request)] if self.db.request else [],
                "platform_admins": [{"auth_user_id": "u1"}], "users": []}.get(self.table)
        class R:
            pass
        R.data = data
        return R()


class _FakeDB:
    """Minimal service-role client double: the firm, one waiting request past its wait, one administrator, and an rpc recorder."""
    def __init__(self, firm, request=_REQUEST):
        self.firm, self.request = firm, request
        self.rpc_calls = []
    def table(self, name):
        return _FakeQuery(self, name)
    def rpc(self, fn, params):
        self.rpc_calls.append((fn, params))
        class _R:
            def execute(self_inner):
                class R: data = {"done": True, "firm_id": "FIRM-1", "clients_deleted": 0, "users_deleted": 0}
                return R()
        return _R()


def _client(monkeypatch, *, is_admin: bool, aal: str = "aal2", fake_db: "_FakeDB | None" = None):
    from services import platform_notice
    monkeypatch.setattr(pa, "_is_platform_admin", lambda uid: is_admin)
    monkeypatch.setattr(pa, "_firm_standing", lambda uid: pa.Standing(belongs_to=(), firmless_admin_on_list=True))
    monkeypatch.setattr(platform_notice, "note_visit", lambda *a, **k: None)
    monkeypatch.setattr(platform_notice, "note_action", lambda *a, **k: None)
    monkeypatch.setattr(platform_notice, "later", lambda *a, **k: None)
    monkeypatch.setattr(plat, "_spawn", lambda fn: fn())     # the background half, run in place so its calls can be read
    if fake_db is not None:
        monkeypatch.setattr(plat, "get_service_supabase", lambda: fake_db)
        monkeypatch.setattr(plat, "log_event", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(plat.router)
    app.dependency_overrides[get_jwt_user] = lambda: {"auth_user_id": "u1", "email": "x@y.z", "aal": aal, "last_authenticator_code_at": time.time()}
    return TestClient(app, raise_server_exceptions=False)


_CONFIRM = "/api/platform/purge-requests/REQ-1/confirm"
_NAME = {"firm_name": "Acme & Co"}


def test_anonymous_or_non_admin_cannot_reach_purge(monkeypatch):
    c = _client(monkeypatch, is_admin=False)
    assert c.post(_CONFIRM, json=_NAME).status_code == 404       # cannot even discover the endpoint


def test_platform_admin_without_mfa_cannot_purge(monkeypatch):
    c = _client(monkeypatch, is_admin=True, aal="aal1")
    r = c.post(_CONFIRM, json=_NAME)
    assert r.status_code == 403
    assert r.json()["detail"] == pa.SECOND_FACTOR_SENTENCE


def test_platform_admin_with_mfa_schedules_a_waiting_request_and_reaches_no_rpc(monkeypatch):
    """A first confirmation after the 24 hours schedules the delete thirty minutes on (POST-A-701) and deletes nothing."""
    db = _FakeDB(firm={"id": "FIRM-1", "name": "Acme & Co"})
    c = _client(monkeypatch, is_admin=True, aal="aal2", fake_db=db)
    r = c.post(_CONFIRM, json=_NAME)
    assert r.status_code == 200 and r.json()["success"] is True, r.text
    assert r.json()["data"]["status"] == "scheduled" and r.json()["data"]["scheduled"] is True
    assert db.rpc_calls == [], "nothing is deleted inside the thirty minutes"


def test_platform_admin_with_mfa_reaches_purge_rpc_once(monkeypatch):
    """A confirmed delete whose thirty minutes have passed with nothing begun (a restart) is begun by the confirmation."""
    due = {**_REQUEST, "status": "scheduled", "confirmed_by_auth_id": "u1", "confirmed_at": "2026-12-02T11:00:00+00:00",
           "erase_after": "2026-12-02T11:30:00+00:00"}
    db = _FakeDB(firm={"id": "FIRM-1", "name": "Acme & Co"}, request=due)
    c = _client(monkeypatch, is_admin=True, aal="aal2", fake_db=db)
    r = c.post(_CONFIRM, json=_NAME)
    assert r.status_code == 200 and r.json()["success"] is True, r.text
    # The delete is delegated to the guarded step function, naming the request; this double answers done at once.
    assert db.rpc_calls == [("platform_purge_firm_step", {"p_request_id": "REQ-1"})]
    assert r.json()["data"]["status"] == "running" and r.json()["data"]["started"] is True


def test_a_request_that_does_not_exist_is_404_and_never_reaches_the_rpc(monkeypatch):
    db = _FakeDB(firm={"id": "FIRM-1", "name": "Acme & Co"}, request=None)
    c = _client(monkeypatch, is_admin=True, aal="aal2", fake_db=db)
    assert c.post(_CONFIRM, json=_NAME).status_code == 404
    assert db.rpc_calls == []                          # never reaches the purge RPC
