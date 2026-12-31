"""A person who has signed in is taken off the team, reaches nothing, is on no list a person is picked from, and is still named on what they
did (POST-A-924, the owner, 27-12-2026 IST).

Until then a Partner could only switch such a person off, and they stayed on the Team list as Inactive for good. `DELETE
/api/identity/users/{id}` now marks them removed (`users.deleted_at`): the row stays, because the edit log the proviso to Rule 3(1) of the
Companies (Accounts) Rules 2014 requires keeps who made each change. Inviting their address again opens the SAME row, because one sign-in
belongs to one practice and a second row could never be joined.

Found on the way and fixed with it: the browser read `users` itself for who a task may be given to, and row security shows a signed-in
person only their own row, so a colleague's task read as "Unassigned". `GET /api/team/people` is that list now.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import repositories.user_repository as ur
import routers.identity as idmod
from core.auth import get_current_user
from domain.firm import team_removal as rule
from routers.identity import router as identity_router
from routers.team import router as team_router
from services import email_service, team_removal_service, user_permission_service
from tests import stores

PARTNER = {"id": "p", "firm_id": "F1", "role": "Partner", "email": "p@f", "auth_user_id": "auth-p", "full_name": "Priya Shah"}
MANAGER = {"id": "m", "firm_id": "F1", "role": "Manager", "email": "m@f", "auth_user_id": "auth-m"}
EXECUTIVE = {"id": "j", "firm_id": "F1", "role": "Executive", "email": "Joy@f", "auth_user_id": "auth-j"}


def _member(uid, role="Executive", auth=True, firm="F1", **more):
    return {"id": uid, "firm_id": firm, "role": role, "email": f"{uid}@f", "full_name": f"{uid.upper()} Name", "is_active": True,
            "status": "active", "auth_user_id": f"auth-{uid}" if auth else None, "deleted_at": None, **more}


@pytest.fixture()
def team(monkeypatch):
    rows = [_member("p", "Partner"), _member("m", "Manager"), _member("j", email="Joy@f"), _member("other", firm="F2"),
            _member("asked", auth=False, status="invited", invite_token="h", invite_expires_at="2099-01-01T00:00:00+00:00")]
    stores.USERS.hold(rows)
    stores.USER_CLIENT_ASSIGNMENTS.hold([{"firm_id": "F1", "user_id": "j", "client_id": c} for c in ("c1", "c2")]
                        + [{"firm_id": "F1", "user_id": "m", "client_id": "c1"}])
    audit: list[tuple] = []
    monkeypatch.setattr(idmod, "log_event", lambda *a, **k: audit.append((a[3], k)))
    cleared: list[str] = []
    monkeypatch.setattr(user_permission_service, "clear_all", lambda db, firm_id, member: cleared.append(member["id"]))
    mails: list[tuple] = []
    monkeypatch.setattr(email_service, "send_back_on_the_team", lambda to, **k: mails.append((to, k)) or True)
    monkeypatch.setattr(email_service, "send_firm_invite", lambda to, **k: mails.append((to, k)) or True)
    stores.LOGIN_EVENTS.clear()
    yield {"rows": rows, "audit": audit, "cleared": cleared, "mails": mails}
    stores.LOGIN_EVENTS.clear()


def _client(user):
    app = FastAPI()
    app.include_router(identity_router)
    app.include_router(team_router)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


def _row(team, uid):
    return next(u for u in team["rows"] if u["id"] == uid)


def test_a_person_who_signed_in_is_taken_off_the_team_and_their_row_stays(team):
    r = _client(PARTNER).delete("/api/identity/users/j")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"id": "j", "removed": True, "kept_on_records": True}
    row = _row(team, "j")
    assert row["deleted_at"] and row["is_active"] is False and row["sessions_revoked_at"], "access or a session of theirs is left"
    assert row["full_name"] == "J Name" and row["auth_user_id"] == "auth-j", "what names them on the records was taken away"
    assert [(r["firm_id"], r["user_id"], r["client_id"]) for r in stores.USER_CLIENT_ASSIGNMENTS] == [("F1", "m", "c1")], "their clients stay with them, or somebody else lost one"
    assert team["cleared"] == ["j"], "their permission ticks stay"
    (action, kept), = team["audit"]
    assert action == "remove_from_team" and kept["actor_id"] == "auth-p"
    assert kept["old_data"] == {"full_name": "J Name", "role": "Executive"}
    listed = [u["id"] for u in _client(PARTNER).get("/api/identity/users").json()["data"]["users"]]
    assert "j" not in listed and "m" in listed


def test_they_are_found_by_no_id_and_offered_nowhere_but_their_name_is_still_served(team):
    _client(PARTNER).delete("/api/identity/users/j")
    assert ur.user_repo.find_by_id("j", firm_id="F1") is None
    assert "j" not in [u["id"] for u in ur.user_repo.find_all(firm_id="F1")]
    people = {p["id"]: p for p in _client(EXECUTIVE).get("/api/team/people").json()["data"]["people"]}
    assert people["j"] == {"id": "j", "auth_user_id": "auth-j", "full_name": "J Name", "role": "Executive", "is_active": False,
                           "removed": True, "can_be_given_work": False}
    assert people["m"]["can_be_given_work"] is True and people["m"]["removed"] is False
    assert "other" not in people, "another firm's person is in the list"
    for act in ("reactivate", "suspend", "force-logout"):
        assert _client(PARTNER).post(f"/api/identity/users/j/{act}").status_code == 404, act


def test_every_member_of_staff_reads_the_names_and_no_address_goes_with_them(team):
    answer = _client(EXECUTIVE).get("/api/team/people")
    assert answer.status_code == 200, "an Executive gives tasks to colleagues and cannot read who they are"
    assert _client(EXECUTIVE).get("/api/identity/users").status_code == 403, "the Team list is a Manager's"
    assert not any("email" in p or "invite_token" in p for p in answer.json()["data"]["people"])


def test_who_may_not_be_removed_is_said_before_and_refused_after(team):
    c = _client(PARTNER)
    assert c.delete("/api/identity/users/p").json()["detail"] == rule.OWN_REMOVAL
    assert c.get("/api/identity/users/p/removal").json()["data"]["refused"] == rule.OWN_REMOVAL
    other_partner = {**PARTNER, "id": "x", "auth_user_id": "auth-x"}          # asks, and is not on the list, so P is the only one there
    r = _client(other_partner).delete("/api/identity/users/p")
    assert r.status_code == 409 and "only Partner who can sign in" in r.json()["detail"]
    assert _row(team, "p")["deleted_at"] is None and team["audit"] == []
    assert _client(MANAGER).delete("/api/identity/users/j").status_code == 403
    assert _client(MANAGER).get("/api/identity/users/j/removal").status_code == 403
    assert c.delete("/api/identity/users/other").status_code == 404


@pytest.mark.parametrize("act", ["suspend", "role"])
def test_the_only_partner_is_not_switched_off_or_given_another_role_either(team, act):
    c = _client(PARTNER)
    do = (lambda uid: c.post(f"/api/identity/users/{uid}/suspend")) if act == "suspend" else (
        lambda uid: c.patch(f"/api/identity/users/{uid}/role", json={"role": "Manager"}))
    assert do("p").status_code == 409
    assert _row(team, "p")["is_active"] is True and _row(team, "p")["role"] == "Partner"
    team["rows"].append(_member("second", "Partner", auth=False, status="invited"))
    assert do("p").status_code == 409, "a Partner who has not joined yet cannot sign in, so they do not count"
    _row(team, "second")["auth_user_id"] = "auth-second"
    assert do("p").status_code == 200


def test_inviting_them_again_opens_the_same_row_under_the_role_now_given(team):
    c = _client(PARTNER)
    c.delete("/api/identity/users/j")
    stores.USER_CLIENT_ASSIGNMENTS.append({"firm_id": "F1", "user_id": "j", "client_id": "c9"})        # one a failed clean-up left behind
    before = len(team["rows"])
    r = c.post("/api/identity/users", json={"full_name": "Joy Das", "email": " joy@F ", "role": "Reviewer"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["id"] == "j" and data["brought_back"] is True and data["member_state"] == "active"
    assert len(team["rows"]) == before, "a second row for one sign-in could never be joined"
    row = _row(team, "j")
    assert row["deleted_at"] is None and row["is_active"] is True and row["role"] == "Reviewer" and row["full_name"] == "Joy Das"
    assert row["sessions_revoked_at"], "a session ended at the removal came back"
    assert not any(a["user_id"] == "j" for a in stores.USER_CLIENT_ASSIGNMENTS), "an old client came back with them"
    (to, words), = team["mails"]
    assert to == "Joy@f" and words["sign_in_link"].endswith("/login") and "invite_link" not in words
    assert team["audit"][-1][0] == "back_on_the_team"


def test_one_who_never_joined_and_is_named_on_a_record_is_marked_removed_and_invited_afresh(team, monkeypatch):
    class _StillNamed(Exception):
        code = "23503"

    def _refused(self, uid, *, firm_id):
        raise _StillNamed()
    monkeypatch.setattr(ur.UserRepository, "delete_never_joined", _refused)
    c = _client(PARTNER)
    assert c.delete("/api/identity/users/asked").json()["data"]["kept_on_records"] is True
    row = _row(team, "asked")
    assert row["deleted_at"] and row["invite_token"] is None, "the link in their mail still works"
    data = c.post("/api/identity/users", json={"full_name": "Asha", "email": "asked@f", "role": "Executive"}).json()["data"]
    assert data["id"] == "asked" and data["brought_back"] is False and data["member_state"] == "invited"
    assert team["mails"][-1][1]["invite_link"]


# ── what is still with them ─────────────────────────────────────────────────────────────────

def test_the_work_that_names_them_is_worded_and_nothing_is_said_of_what_there_is_none_of():
    assert rule.work_words({"tasks": 3, "obligations": 1, "engagements": 0, "leads": None}) == [
        "3 open tasks", "1 compliance obligation not yet filed"]
    assert rule.work_words({}) == []


class _Counted:
    """A query that keeps what it was asked and answers a count."""
    def __init__(self, log, table):
        self.log, self.asked = log, [table]
        log.append(self.asked)

    @property
    def not_(self):
        self.asked.append("not")
        return self

    def __getattr__(self, name):
        def call(*args, **_k):
            self.asked.append((name, *args))
            return self
        return call

    def execute(self):
        return type("R", (), {"count": 2, "data": []})()


def test_the_work_is_counted_in_their_own_firm_by_the_id_each_column_holds(team, monkeypatch):
    log: list[list] = []
    monkeypatch.setattr(team_removal_service.db_provider, "service_db_or_none",
                        lambda: type("Db", (), {"table": lambda _s, name: _Counted(log, name)})())
    monkeypatch.setattr(team_removal_service.db_provider, "service_db",
                        lambda: type("Db", (), {"table": lambda _s, name: _Counted(log, name)})())
    data = _client(PARTNER).get("/api/identity/users/j/removal").json()["data"]
    assert data["has_signed_in"] is True and data["refused"] is None and data["clients"] == 2
    assert data["work"][0] == "2 open tasks" and len(data["work"]) == len(rule.WORK_KINDS)
    asked = {q[0]: q[1:] for q in log}
    # And the teams they lead, by name, so that somebody else is made the lead (POST-B-043).
    assert set(asked) == {"tasks", "compliance_records", "fee_engagements", "task_recurring_configs", "leads", "workflow_approvals", "staff_teams"}
    for table, steps in asked.items():
        assert ("eq", "firm_id", "F1") in steps, table
        assert any("auth-j" in str(s) for s in steps) == (table == "leads"), f"{table} is asked with the wrong kind of id"


def test_a_team_they_lead_is_named_beside_the_work(team, monkeypatch):
    monkeypatch.setattr(team_removal_service.db_provider, "service_db_or_none", lambda: type("Db", (), {"table": lambda _s, name: _Counted([], name)})())
    monkeypatch.setattr(team_removal_service.db_provider, "service_db", lambda: type("Db", (), {"table": lambda _s, name: _Counted([], name)})())
    monkeypatch.setattr(team_removal_service.staff_team_service, "names_of_teams_led_by", lambda firm_id, user_id: ["Audit"] if (firm_id, user_id) == ("F1", "j") else [])
    assert _client(PARTNER).get("/api/identity/users/j/removal").json()["data"]["work"][-1] == "the lead of the team Audit"


def test_a_count_that_cannot_be_read_is_an_error_and_never_nothing(team, monkeypatch):
    def _down(_self, _name):
        raise RuntimeError("the database did not answer")
    monkeypatch.setattr(team_removal_service.db_provider, "service_db_or_none", lambda: type("Db", (), {"table": _down})())
    monkeypatch.setattr(team_removal_service.db_provider, "service_db", lambda: type("Db", (), {"table": _down})())
    assert _client(PARTNER).get("/api/identity/users/j/removal").status_code == 500


def test_hours_a_filing_and_a_time_export_keep_the_name_of_somebody_who_has_left():
    """The four readers that put a name on work done ask for everybody; every other reader of the list leaves a removed person out."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    asks = sorted(str(p.relative_to(root)) for d in ("routers", "services", "jobs", "domain") for p in (root / d).rglob("*.py")
                  if "include_removed=True" in p.read_text(encoding="utf-8"))
    assert asks == ["routers/analytics.py", "routers/team.py", "services/compliance_obligation_service.py", "services/time_export_service.py",
                    "services/timesheet_service.py"]
