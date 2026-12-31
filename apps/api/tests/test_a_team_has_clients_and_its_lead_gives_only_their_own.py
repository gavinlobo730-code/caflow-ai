"""A team has clients, and the Manager who leads it gives only clients of their own (POST-B-043, migration 1001; the owner's decision of 1-12-2026).

THE RULE. Whoever may assign clients (a Partner, unless one ticks it for somebody) makes a team, names who leads it and who is in it, and gives it any client they
reach. The Manager who leads it gives clients of their OWN list, to the team or to one member of it, for no longer than they have them; they change and take back
what they gave and nothing somebody else decided. Anybody else in a team reads it.

WHAT THIS HOLDS
    * the rules and their words (`domain/identity/team_rules.py`);
    * the routes, through the app's own door: who may do which, what a refusal says, and that a refusal writes nothing;
    * what each reader is shown: a client outside their own list is counted and never named;
    * the audit trail names the person, what they gave and to whom;
    * a person removed from the firm is in no team and leads none.

Who HAS a client is the database's answer (`public.who_has_a_client`): tests/test_1001_a_team_has_clients_and_a_manager_gives_only_their_own_pg.py.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import core.authz as authz
import routers.staff_teams as route
import services.staff_team_service as svc
from domain.identity import team_rules as rule
from tests.e2e_harness import FakeDB

TODAY = date(2026, 12, 29)
FIRM = "f-1"
ITS_MEMBERS = {FIRM: ["m"]}
PARTNER = {"id": "p", "firm_id": FIRM, "auth_user_id": "auth-p", "email": "p@x.in", "role": "Partner"}
LEAD = {"id": "m", "firm_id": FIRM, "auth_user_id": "auth-m", "email": "m@x.in", "role": "Manager"}
OTHER_MANAGER = {"id": "m2", "firm_id": FIRM, "auth_user_id": "auth-m2", "email": "m2@x.in", "role": "Manager"}
JUNIOR = {"id": "e", "firm_id": FIRM, "auth_user_id": "auth-e", "email": "e@x.in", "role": "Executive"}
PEOPLE = [
    {**PARTNER, "full_name": "Priya Partner", "is_active": True}, {**LEAD, "full_name": "Meera Manager", "is_active": True},
    {**OTHER_MANAGER, "full_name": "Manoj Manager", "is_active": True}, {**JUNIOR, "full_name": "Esha Executive", "is_active": True},
    {"id": "r", "firm_id": FIRM, "role": "Reviewer", "full_name": "Ravi Reviewer", "is_active": True},
    {"id": "off", "firm_id": FIRM, "role": "Executive", "full_name": "Omkar Off", "is_active": False},
]


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


# ── the rules ────────────────────────────────────────────────────────────────

def test_a_team_has_a_name_of_its_own():
    assert rule.clean_name("  Audit   North ") == "Audit North"
    assert rule.name_problem("Audit", ["Tax"]) is None
    assert "2 to 80" in rule.name_problem("A", []) and "2 to 80" in rule.name_problem("A" * 81, [])
    assert rule.name_problem("AUDIT", ["Tax", "Audit"]) == "There is already a team called AUDIT."


@pytest.mark.parametrize("who, problem", [(None, None), ({"role": "Partner"}, None), ({"role": "Manager", "is_active": True}, None), ({"role": "Executive"}, "led by a Manager or a Partner"),
                                          ({"role": "Reviewer"}, "led by a Manager or a Partner"), ({"role": "Manager", "is_active": False}, "has to be an active member")])
def test_a_team_is_led_by_a_manager_or_a_partner_or_nobody(who, problem):
    said = rule.lead_problem(who)
    assert said is None if problem is None else problem in said


@pytest.mark.parametrize("own, asked, fits", [(None, None, True), (None, 30, True), (5, 5, True), (5, 3, True), (5, 6, False), (5, None, False)])
def test_a_lead_gives_a_client_for_no_longer_than_they_have_it(own, asked, fits):
    said = rule.longer_than_their_own(None if own is None else day(own), None if asked is None else day(asked), "Acme")
    assert said is None if fits else said == "You have Acme until 03 Jan 2027 yourself, so give it with a last day that is no later than that."


def test_a_client_ends_for_a_member_on_the_latest_day_of_all_the_ways_they_have_it():
    own = [{"user_id": "a", "client_id": "x", "ends_on": day(1)}, {"user_id": "b", "client_id": "x", "ends_on": day(9)}, {"user_id": "c", "client_id": "x", "ends_on": day(1)}]
    team = [{"team_id": "t", "client_id": "x", "ends_on": day(5)}, {"team_id": "u", "client_id": "x", "ends_on": None}, {"team_id": "t", "client_id": "y", "ends_on": day(2)}]
    assert rule.last_day_of_each(own, team, {"t": {"a", "b", "d"}, "u": {"c"}}) == {
        ("a", "x"): day(5), ("b", "x"): day(9), ("c", "x"): None, ("d", "x"): day(5), ("a", "y"): day(2), ("b", "y"): day(2), ("d", "y"): day(2)}


# ── the routes ───────────────────────────────────────────────────────────────

def _reach(db, user_id):
    """`public.who_has_a_client` for one member, from the rows the double holds: their own live assignment, else a live client of a team they are in."""
    live = [r for r in db.rows("user_client_assignments") if r["user_id"] == user_id and (r.get("ends_on") or "9999") >= TODAY.isoformat()]
    teams = {m["team_id"] for m in db.rows("staff_team_members") if m["user_id"] == user_id}
    out = {r["client_id"]: {"access": r.get("access") or "full", "ends_on": r.get("ends_on")} for r in live}
    for t in db.rows("staff_team_clients"):
        if t["team_id"] in teams and (t.get("ends_on") or "9999") >= TODAY.isoformat():
            out.setdefault(t["client_id"], {"access": t.get("access") or "full", "ends_on": t.get("ends_on")})
    return out


class _Db(FakeDB):
    """The in-memory database, with the view answered from its own rows."""

    def table(self, name):
        if name == "who_has_a_client":
            self._tables[name] = [{"firm_id": FIRM, "user_id": p["id"], "client_id": c, **terms} for p in PEOPLE for c, terms in _reach(self, p["id"]).items()]
        return super().table(name)


@pytest.fixture()
def firm(monkeypatch):
    db, logged = _Db(), []
    for client, name, extra in (("a", "Acme", {}), ("b", "Bharat Mills", {}), ("c", "Chetan Foods", {}), ("own", "The practice", {"is_internal": True}), ("x", "Gone", {"deleted_at": "2026-12-01"})):
        db.seed("clients", {"id": client, "firm_id": FIRM, "client_name": name, "is_internal": False, "deleted_at": None, **extra})
    for person in PEOPLE:
        db.seed("users", {**person, "deleted_at": None})
    db.seed("clients", {"id": "z", "firm_id": "f-2", "client_name": "Another firm's", "is_internal": False, "deleted_at": None})
    for table in ("staff_teams", "staff_team_members", "staff_team_clients", "user_client_assignments"):
        db._tables.setdefault(table, [])
    monkeypatch.setattr(svc.db_provider, "service_db_or_503", lambda sentence: db)
    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(svc.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(svc.user_repo, "find_all", lambda firm_id=None, **k: [p for p in PEOPLE if p["firm_id"] == firm_id])
    monkeypatch.setattr(svc, "ist_today", lambda: TODAY)
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: logged.append({"what": a[3], "by": k["actor_id"], "old": k["old_data"], "new": k["new_data"]}))
    monkeypatch.setattr(authz, "_db", lambda: db)
    monkeypatch.setattr(authz, "_client_belongs_to_firm", lambda client_id, firm_id: client_id != "z")

    def assign(user, client, ends=None, access="full", by="p"):
        db.seed("user_client_assignments", {"firm_id": FIRM, "user_id": user, "client_id": client, "ends_on": None if ends is None else day(ends), "access": access, "given_by": by})
    return SimpleNamespace(db=db, log=logged, assign=assign)


def acting(user, pair="assignment:delegate"):
    """The caller as `rbac` hands them to a route that changes something."""
    return {**user, "acting_to_change": pair}


def make(name="Audit", lead="m", members=("e",), by=PARTNER):
    return route.create_team(route.TeamBody(name=name, led_by=lead, member_ids=list(members)), current_user=acting(by, "assignment:write"))["data"]["id"]


def give(team, client, by=LEAD, **over):
    return route.give_team_a_client(team, route.GiveBody(client_id=client, **over), current_user=acting(by))["data"]


def take(team, client, by=LEAD, user_id=None):
    return route.take_a_client_back(team, client, user_id, current_user=acting(by))["data"]


def seen(by):
    return route.list_teams(current_user=by)["data"]


def refused(call, *a, **k):
    with pytest.raises(HTTPException) as e:
        call(*a, **k)
    return e.value.status_code, e.value.detail


def test_a_partner_makes_a_team_and_its_lead_is_in_it(firm):
    team = make(members=("e", "off"))
    [t] = seen(PARTNER)["teams"]
    assert (t["id"], t["name"], t["lead"]["name"], [m["name"] for m in t["members"]], t["clients"]) == (team, "Audit", "Meera Manager", ["Esha Executive", "Meera Manager"], [])
    assert t["may"] == {"change": True, "give": True} and seen(PARTNER)["may_make_teams"] is True
    assert firm.log[0]["what"] == "create" and firm.log[0]["by"] == "auth-p" and firm.log[0]["new"]["member_ids"] == ["e", "m"]


@pytest.mark.parametrize("body, status, says", [
    ({"name": " a "}, 422, "2 to 80"), ({"name": "audit"}, 422, "already a team called audit"), ({"name": "Tax", "led_by": "e"}, 422, "led by a Manager or a Partner"),
    ({"name": "Tax", "led_by": "nobody"}, 404, "User not found"), ({"name": "Tax", "member_ids": ["nobody"]}, 404, "User not found"),
    ({"name": "Tax", "member_ids": ["p"]}, 422, "Priya Partner is a Partner and has every client already")])
def test_a_team_that_cannot_be_is_refused_in_words_and_nothing_is_written(firm, body, status, says):
    make()
    before = {t: len(firm.db.rows(t)) for t in ("staff_teams", "staff_team_members")}
    got = refused(route.create_team, route.TeamBody(**body), current_user=acting(PARTNER, "assignment:write"))
    assert got[0] == status and says in got[1]
    assert before == {t: len(firm.db.rows(t)) for t in before}


def test_a_partner_may_lead_a_team_and_is_not_listed_in_it(firm):
    make(lead="p", members=("e",))
    [t] = seen(PARTNER)["teams"]
    assert t["lead"]["name"] == "Priya Partner" and [m["id"] for m in t["members"]] == ["e"]


def test_a_team_is_changed_whole_and_nobody_loses_a_client_of_their_own(firm):
    team = make()
    firm.assign("e", "a")
    route.replace_team(team, route.TeamBody(name="Audit North", led_by="m2", member_ids=["r"]), current_user=acting(PARTNER, "assignment:write"))
    [t] = seen(PARTNER)["teams"]
    assert (t["name"], t["lead"]["id"], {m["id"] for m in t["members"]}) == ("Audit North", "m2", {"r", "m2"})
    assert [r["client_id"] for r in firm.db.rows("user_client_assignments")] == ["a"]
    assert firm.log[-1]["old"]["member_ids"] == ["e", "m"] and firm.log[-1]["new"]["member_ids"] == ["m2", "r"]
    # Its own name is no clash, and a team that is not there says so.
    route.replace_team(team, route.TeamBody(name="audit north", led_by=None, member_ids=[]), current_user=acting(PARTNER, "assignment:write"))
    assert seen(PARTNER)["teams"][0]["lead"] is None and firm.db.rows("staff_team_members") == []
    assert refused(route.replace_team, "nowhere", route.TeamBody(name="Tax"), current_user=acting(PARTNER, "assignment:write"))[0] == 404


def test_a_lead_gives_the_team_a_client_of_their_own_and_every_member_has_it(firm):
    team = make()
    firm.assign("m", "a")
    assert give(team, "a", access="read_only", ends_on=day(10)) == {"team_id": team, "client_id": "a", "user_id": None, "access": "read_only", "ends_on": day(10)}
    assert _reach(firm.db, "e") == {"a": {"access": "read_only", "ends_on": day(10)}} and _reach(firm.db, "m")["a"]["access"] == "full", "their own assignment stands"
    [line] = seen(LEAD)["teams"][0]["clients"]
    assert (line["client_name"], line["access"], line["ends_on"], line["ended"], line["to"], line["given_by"], line["yours_to_change"]) == (
        "Acme", "read_only", day(10), False, None, "Meera Manager", True)
    assert firm.log[-1] == {"what": "give_client", "by": "auth-m", "old": None, "new": {"client_id": "a", "user_id": None, "access": "read_only", "ends_on": day(10)}}


@pytest.mark.parametrize("client", ["b", "z", "x", "nowhere"])
def test_a_client_that_is_not_the_leads_own_is_one_that_is_not_there(firm, client):
    """The firm's other client, another firm's, a deleted one and none at all: one answer, so a lead cannot find out which clients the firm has."""
    team = make()
    firm.assign("m", "a")
    assert refused(give, team, client) == (404, "Client not found") and firm.db.rows("staff_team_clients") == []


def test_a_lead_gives_no_client_they_may_only_look_at_and_none_for_longer_than_they_have_it(firm):
    team = make()
    firm.assign("m", "a", access="read_only")
    firm.assign("m", "b", ends=5)
    status, said = refused(give, team, "a")
    assert status == 403 and "view this client but not change" in said
    for ends_on in (None, day(6)):
        assert refused(give, team, "b", ends_on=ends_on) == (422, "You have Bharat Mills until 03 Jan 2027 yourself, so give it with a last day that is no later than that.")
    assert firm.db.rows("staff_team_clients") == [] and give(team, "b", ends_on=day(5))["ends_on"] == day(5)


def test_a_day_that_has_gone_is_refused_for_the_team_and_for_one_member(firm):
    team = make()
    firm.assign("m", "a")
    status, said = refused(give, team, "a", ends_on=day(-1))
    assert status == 422 and said.endswith("To end it now, take the client away from the team.")
    assert refused(give, team, "a", ends_on=day(-1), user_id="e")[1].endswith("take the client away from them.")


@pytest.mark.parametrize("who", [OTHER_MANAGER, {**LEAD, "role": "Executive"}])
def test_nobody_but_its_lead_and_whoever_may_assign_gives_a_client_to_a_team(firm, who):
    """Another Manager with the client on their own list, and a former Manager who still stands as the lead."""
    team = make()
    firm.assign(who["id"], "a")
    assert refused(give, team, "a", by=who) == (403, svc.NOT_THE_LEAD) and refused(take, team, "a", by=who)[0] == 403
    assert firm.db.rows("staff_team_clients") == []


def test_a_member_who_was_ticked_to_assign_gives_a_client_they_reach_to_any_team(firm):
    team = make()
    ticked = {**OTHER_MANAGER, "permission_overrides": {"assignment:write": True}}
    firm.assign("m2", "b")
    assert give(team, "b", by=ticked)["client_id"] == "b" and refused(give, team, "a", by=ticked) == (404, "Client not found")


def test_a_partner_gives_any_client_and_never_the_practice(firm):
    team = make(lead=None)
    assert give(team, "c", by=PARTNER)["client_id"] == "c"
    assert refused(give, team, "own", by=PARTNER) == (400, "The firm's internal practice client cannot be assigned to staff.")
    assert refused(give, team, "x", by=PARTNER) == (404, "Client not found")


def test_a_lead_gives_a_client_to_one_member_of_the_team_and_only_to_one_in_it(firm):
    team = make()
    firm.assign("m", "a")
    give(team, "a", user_id="e", ends_on=day(4))
    assert [(r["user_id"], r["client_id"], r["ends_on"], r["given_by"]) for r in firm.db.rows("user_client_assignments") if r["user_id"] == "e"] == [("e", "a", day(4), "m")]
    [line] = seen(LEAD)["teams"][0]["clients"]
    assert line["to"]["name"] == "Esha Executive" and line["yours_to_change"] is True
    for stranger in ("r", "off", "nobody"):
        assert refused(give, team, "a", user_id=stranger)[0] == 404


def test_a_lead_changes_what_they_gave_and_nothing_somebody_else_decided(firm):
    team = make()
    firm.assign("m", "a")
    firm.assign("m", "b")
    firm.assign("e", "a", access="read_only")                                                   # the Partner's decision about one person
    give(team, "b", by=PARTNER, access="read_only")                                             # and about the team
    status, said = refused(give, team, "a", user_id="e")
    assert status == 409 and said.startswith("Esha Executive already has Acme, and it was not you who gave it.")
    status, said = refused(give, team, "b")
    assert status == 409 and said.startswith("The team already has Bharat Mills")
    assert refused(take, team, "b") == (404, "This client was not given here.") and refused(take, team, "a", user_id="e") == (404, "This client was not given here.")
    assert [r["access"] for r in firm.db.rows("user_client_assignments") if r["user_id"] == "e"] == ["read_only"]
    # What the lead gave they give again on other terms, and what has ended is nobody's to keep.
    give(team, "a")
    assert give(team, "a", ends_on=day(2))["ends_on"] == day(2) and len(firm.db.rows("staff_team_clients")) == 2
    firm.db.rows("user_client_assignments")[-1]["ends_on"] = day(-1)
    assert give(team, "a", user_id="e")["user_id"] == "e"
    assert take(team, "a", user_id="e")["removed"] is True and take(team, "a")["removed"] is True


def test_a_partner_takes_anything_back_from_a_team_and_what_they_assigned_themselves_is_on_the_other_page(firm):
    team = make()
    firm.assign("m", "a")
    give(team, "a")
    give(team, "a", user_id="e")
    firm.assign("r", "a")
    route.replace_team(team, route.TeamBody(name="Audit", led_by="m", member_ids=["e", "r"]), current_user=acting(PARTNER, "assignment:write"))
    assert refused(take, team, "a", by=PARTNER, user_id="r") == (404, "This client was not given here.")
    assert take(team, "a", by=PARTNER, user_id="e")["removed"] and take(team, "a", by=PARTNER)["removed"]
    assert firm.log[-1]["what"] == "take_client_back" and firm.log[-1]["old"]["client_id"] == "a"
    assert {(r["user_id"], r["client_id"]) for r in firm.db.rows("user_client_assignments")} == {("m", "a"), ("r", "a")} and firm.db.rows("staff_team_clients") == []


def test_a_reader_is_shown_their_own_teams_and_only_the_clients_they_have(firm):
    audit, tax = make(), make("Tax", lead="m2", members=("r",))
    firm.assign("m", "a")
    give(audit, "a")
    give(audit, "b", by=PARTNER, ends_on=day(-0))
    firm.db.rows("staff_team_clients")[-1]["ends_on"] = day(-1)                                    # ended yesterday, so it is nobody's in the team
    give(tax, "c", by=PARTNER)
    assert [t["name"] for t in seen(PARTNER)["teams"]] == ["Audit", "Tax"] and [c["ended"] for c in seen(PARTNER)["teams"][0]["clients"]] == [False, True]
    [mine] = seen(LEAD)["teams"]
    assert (mine["name"], [c["client_name"] for c in mine["clients"]], mine["more_clients"], mine["may"]) == ("Audit", ["Acme"], 1, {"change": False, "give": True})
    [theirs] = seen(OTHER_MANAGER)["teams"]
    assert theirs["name"] == "Tax" and seen(OTHER_MANAGER)["may_make_teams"] is False
    member = {**JUNIOR, "permission_overrides": {"assignment:read": True}}
    [t] = seen(member)["teams"]
    assert t["may"] == {"change": False, "give": False} and [c["yours_to_change"] for c in t["clients"]] == [False]
    assert seen({**JUNIOR, "id": "nobody"})["teams"] == []


def test_a_lead_a_partner_has_stopped_from_giving_still_reads_the_team(firm):
    team = make()
    firm.assign("m", "a")
    give(team, "a")
    stopped = {**LEAD, "permission_overrides": {"assignment:delegate": False}}
    [t] = seen(stopped)["teams"]
    assert t["may"] == {"change": False, "give": False} and t["clients"][0]["yours_to_change"] is False


def test_a_team_that_ends_takes_back_what_it_gave_and_leaves_what_a_person_was_given(firm):
    team = make()
    firm.assign("m", "a")
    give(team, "a", user_id="e")
    route.delete_team(team, current_user=acting(PARTNER, "assignment:write"))
    assert seen(PARTNER)["teams"] == [] and {r["user_id"] for r in firm.db.rows("user_client_assignments")} == {"m", "e"}
    assert firm.log[-1]["what"] == "delete" and firm.log[-1]["old"]["name"] == "Audit"


def test_what_a_member_gave_on_is_said_when_the_client_is_taken_from_them(firm):
    team = make()
    firm.assign("m", "a")
    give(team, "a")
    give(team, "a", user_id="e", ends_on=day(3))
    assert svc.given_on(FIRM, "m", "a") == ["Esha Executive", "the team Audit"] and svc.given_on(FIRM, "m", "b") == []
    firm.db.rows("user_client_assignments")[-1]["ends_on"] = day(-1)
    assert svc.given_on(FIRM, "m", "a") == ["the team Audit"]


def test_a_person_who_is_removed_is_in_no_team_and_leads_none(firm):
    make()
    assert svc.names_of_teams_led_by(FIRM, "m") == ["Audit"]
    svc.leave_every_team(FIRM, "m")
    [t] = seen(PARTNER)["teams"]
    assert t["lead"] is None and [m["id"] for m in t["members"]] == ["e"] and svc.names_of_teams_led_by(FIRM, "m") == []


def test_who_may_do_what_is_the_permission_each_door_asks():
    from core.permissions import can
    asked = {(r.endpoint.__name__, d.call.rbac_action) for r in route.router.routes for d in r.dependant.dependencies if getattr(d.call, "rbac_resource", None) == "assignment"}
    assert asked == {("list_teams", "read"), ("create_team", "write"), ("replace_team", "write"), ("delete_team", "write"), ("give_team_a_client", "delegate"), ("take_a_client_back", "delegate")}
    assert [can(r, "assignment", "delegate") for r in ("Partner", "Manager", "Executive", "Reviewer")] == [True, True, False, False]
