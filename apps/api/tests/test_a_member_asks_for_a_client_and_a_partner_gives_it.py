"""A member of staff asks for a client they cannot see, and a Partner gives it or declines (POST-B-043, the owner's decision of 1-12-2026).

THE RULES
    * anybody of the staff who is not a Partner may ask, a Reviewer included, by the client's name in their own words; nothing in any answer says whether the
      firm has such a client;
    * a Partner decides: which client, until when, and whether they may change things in it. What they choose is what is given, whatever was asked;
    * it is the one approval engine: claimed once, put back when the act fails, and everybody told;
    * a request that names a client is the Partners' and its asker's: a Manager reading the approvals list does not learn the name.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import HTTPException

import repositories.assignment_repository as assignments
import routers.approvals as route
import services.approval_service as engine
import services.client_access_request_service as svc
from tests import stores

TODAY = date(2026, 12, 29)
FIRM = "f-1"
ITS_CLIENTS = {FIRM: ["c-acme", "c-x", "c-own"]}
ITS_MEMBERS = {FIRM: ["ravi", "meera"]}
RAVI = {"id": "ravi", "firm_id": FIRM, "auth_user_id": "a-ravi", "email": "ravi@x.in", "full_name": "Ravi", "role": "Executive", "is_active": True}
REENA = {**RAVI, "id": "reena", "auth_user_id": "a-reena", "email": "reena@x.in", "full_name": "Reena", "role": "Reviewer"}
MEERA = {**RAVI, "id": "meera", "auth_user_id": "a-meera", "email": "meera@x.in", "full_name": "Meera", "role": "Manager"}
PARTNER = {**RAVI, "id": "p", "auth_user_id": "a-p", "email": "p@x.in", "full_name": "Asha", "role": "Partner"}
CLIENTS = {"c-acme": {"id": "c-acme", "firm_id": FIRM, "client_name": "Acme Traders"}, "c-own": {"id": "c-own", "firm_id": FIRM, "client_name": "Us", "is_internal": True}}


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


@pytest.fixture()
def world(monkeypatch):
    people = {p["id"]: dict(p) for p in (RAVI, REENA, MEERA, PARTNER)}
    bells, logged, rows = [], [], []
    stores.APPROVAL_REQUESTS.hold([])
    stores.USER_CLIENT_ASSIGNMENTS.hold(rows)
    for module in (svc, assignments):
        monkeypatch.setattr(module, "ist_today", lambda: TODAY)
    monkeypatch.setattr(svc.user_repo, "find_all", lambda **k: list(people.values()))
    monkeypatch.setattr(svc.user_repo, "find_by_id", lambda i, *, firm_id: people.get(i))
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda i, firm_id=None: CLIENTS.get(i))
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: logged.append((a, k)))
    monkeypatch.setattr(engine, "log_event", lambda *a, **k: None)
    from repositories.notifications_repository import notifications_repo
    monkeypatch.setattr(notifications_repo, "create", lambda row, **k: bells.append(row) or row)

    class World:
        pass
    w = World()
    w.people, w.bells, w.logged, w.rows = people, bells, logged, rows
    w.ask = lambda who=RAVI, **over: route.request_client(route.ClientAccessBody(**{"client_name": "Acme Traders", **over}), current_user=who)["data"]
    w.give = lambda request_id, who=PARTNER, **over: route.approve_request(
        request_id, route.ApproveBody(**{"client_id": "c-acme", "access": "full", **over}), current_user=who, _mfa=who)["data"]
    w.mine = lambda who=RAVI: route.my_client_requests(current_user=who)["data"]["requests"]
    return w


def refused(call) -> HTTPException:
    with pytest.raises(HTTPException) as e:
        call()
    return e.value


# ── asking ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who", [RAVI, REENA, MEERA])
def test_any_member_of_staff_asks_and_each_partner_is_told(world, who):
    asked = world.ask(who, note="the  stock\ncount", until=day(20), access="read_only")
    assert set(asked) == {"id", "status", "asked_at"} and asked["status"] == "pending"
    assert [b["user_id"] for b in world.bells] == ["p"]
    said = world.bells[0]["body"]
    assert "Acme Traders" in said and "to look at it only" in said and "18 Jan 2027" in said and "the stock count" in said


def test_the_answer_is_the_same_for_a_client_the_firm_has_and_one_it_does_not(world):
    has, has_not = world.ask(), world.ask(client_name="Nobody At All")
    assert {k: v for k, v in has.items() if k not in ("id", "asked_at")} == {k: v for k, v in has_not.items() if k not in ("id", "asked_at")}
    assert {r["status"] for r in world.mine()} == {"pending"} and all(r["given"] is None for r in world.mine())


@pytest.mark.parametrize("who, over, status, words", [
    (PARTNER, {}, 409, "every client"), (RAVI, {"client_name": " a "}, 422, "client's name"), (RAVI, {"until": day(-1)}, 422, "before today")])
def test_what_is_refused(world, who, over, status, words):
    e = refused(lambda: world.ask(who, **over))
    assert e.status_code == status and words in e.detail and world.bells == []


def test_one_name_is_asked_for_once_at_a_time_and_again_after_it_is_decided(world):
    first = world.ask()
    assert refused(lambda: world.ask(client_name="  acme   TRADERS ")).status_code == 409
    world.ask(REENA)
    route.reject_request(first["id"], route.RejectBody(reason="Ask Meera first"), current_user=PARTNER, _mfa=PARTNER)
    world.ask()


def test_a_client_they_already_have_is_said_and_only_their_own_are_looked_at(world, monkeypatch):
    from types import SimpleNamespace
    seen = {}

    class Db:
        def table(self, name):
            seen["table"] = name
            return self

        def __getattr__(self, name):
            def call(*a, **k):
                if name == "in_":
                    seen["ids"] = list(a[1])
                return SimpleNamespace(data=[{"id": "c-acme", "client_name": "ACME traders"}] if "c-acme" in seen.get("ids", []) else []) if name == "execute" else self
            return call
    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: Db())
    monkeypatch.setattr(svc.db_provider, "service_db", lambda: Db())
    monkeypatch.setattr(svc, "effective_client_ids", lambda user: {"c-acme", "c-x"})
    view_only = set()
    monkeypatch.setattr(svc, "read_only_client_ids", lambda user: view_only)
    e = refused(lambda: world.ask())
    assert e.status_code == 409 and "already one of your clients" in e.detail and sorted(seen["ids"]) == ["c-acme", "c-x"]
    view_only.add("c-acme")
    assert refused(lambda: world.ask(access="read_only")).status_code == 409
    world.ask()          # they may look at it and ask to work on it


def test_nobody_active_to_decide_is_said(world):
    world.people["p"]["is_active"] = False
    assert "no active Partner" in refused(lambda: world.ask()).detail


# ── deciding ────────────────────────────────────────────────────────────────

def test_what_the_partner_chooses_is_what_is_given(world):
    request = world.ask(until=day(60), access="full")
    world.give(request["id"], ends_on=day(10), access="read_only")
    assert [{k: r.get(k) for k in ("user_id", "client_id", "ends_on", "access")} for r in world.rows] == [
        {"user_id": "ravi", "client_id": "c-acme", "ends_on": day(10), "access": "read_only"}]
    mine = world.mine()[0]
    assert mine["status"] == "approved" and mine["until"] == day(60) and mine["given"] == {
        "client_id": "c-acme", "client_name": "Acme Traders", "ends_on": day(10), "access": "read_only"}
    told = world.bells[-1]
    assert told["user_id"] == "ravi" and told["client_id"] == "c-acme" and "Asha gave you Acme Traders until 08 Jan 2027" in told["body"] and "not change" in told["body"]
    (args, kwargs), = world.logged
    assert args[1:4] == ("user_client_assignment", "c-acme", "create") and kwargs["new_data"]["by_client_request"] == request["id"] and kwargs["actor_id"] == "a-p"


def test_a_client_they_have_is_given_on_the_new_terms(world):
    world.rows.append({"id": "1", "firm_id": FIRM, "user_id": "ravi", "client_id": "c-acme", "ends_on": day(2), "access": "read_only"})
    world.give(world.ask()["id"])
    assert len(world.rows) == 1 and world.rows[0]["ends_on"] is None and world.rows[0]["access"] == "full"


@pytest.mark.parametrize("over, status", [({"client_id": None}, 422), ({"client_id": "nobodys"}, 404), ({"client_id": "c-own"}, 400), ({"ends_on": day(-1)}, 422),
                                          ({"access": None}, 422)])
def test_a_choice_that_cannot_be_given_leaves_the_request_waiting(world, over, status):
    request = world.ask()
    assert refused(lambda: world.give(request["id"], **over)).status_code == status
    assert world.mine()[0]["status"] == "pending" and world.rows == []


def test_it_cannot_be_approved_without_choosing(world):
    request = world.ask()
    e = refused(lambda: route.approve_request(request["id"], None, current_user=PARTNER, _mfa=PARTNER))
    assert e.status_code == 422 and "Choose the client" in e.detail and world.mine()[0]["status"] == "pending"


def test_only_a_partner_decides_whoever_may_approve(world):
    request = world.ask()
    held = {"id": "a-m", "firm_id": FIRM, "user_id": "meera", "client_id": "c-acme", "access": "full"}     # she has the client herself
    stores.CURRENT.seed("user_client_assignments", held)
    assert refused(lambda: world.give(request["id"], who=MEERA)).status_code == 403
    assert [r["user_id"] for r in stores.CURRENT.rows("user_client_assignments")] == ["meera"], "nobody was given anything"


@pytest.mark.parametrize("change", [{"is_active": False}, {"role": "Partner"}])
def test_somebody_who_left_or_became_a_partner_is_given_nothing_and_the_request_waits(world, change):
    request = world.ask()
    world.people["ravi"].update(change)
    assert refused(lambda: world.give(request["id"])).status_code == 409 and world.rows == [] and world.mine()[0]["status"] == "pending"


def test_it_is_given_once(world):
    request = world.ask()
    world.give(request["id"])
    assert refused(lambda: world.give(request["id"])).status_code == 409 and len(world.rows) == 1


def test_a_declined_request_tells_the_asker_why_and_gives_nothing(world):
    request = world.ask()
    route.reject_request(request["id"], route.RejectBody(reason="Ask Meera first"), current_user=PARTNER, _mfa=PARTNER)
    assert world.mine()[0]["reason"] == "Ask Meera first" and world.rows == []
    assert world.bells[-1]["user_id"] == "ravi" and "Ask Meera first" in world.bells[-1]["body"] and world.bells[-1]["client_id"] is None


# ── who reads it ────────────────────────────────────────────────────────────

def test_the_list_keeps_a_clients_name_from_a_manager_who_did_not_ask(world):
    world.ask()
    own = world.ask(MEERA, client_name="Beta")["id"]
    listed = {who["id"]: [r["id"] for r in route.list_approvals(status=None, current_user=who)["data"]["requests"]] for who in (PARTNER, MEERA)}
    assert len(listed["p"]) == 2 and listed["meera"] == [own]
    assert world.mine(REENA) == []


def test_the_other_kinds_of_request_are_listed_as_before():
    rows = [{"id": "1", "request_type": "mfa_reset", "requested_by": "x"}, {"id": "2", "request_type": svc.REQUEST_TYPE, "requested_by": "x"}]
    assert [r["id"] for r in svc.shown_to(rows, MEERA)] == ["1"] and svc.shown_to(rows, PARTNER) == rows


def test_another_kind_of_request_is_given_no_choice():
    """Only a kind whose spec names `choose` looks at what the approver sent."""
    assert [t for t, spec in engine._SPECS.items() if spec.get("choose")] == [svc.REQUEST_TYPE]
