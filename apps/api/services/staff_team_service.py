"""The practice's teams: who is in one, which clients it has, and what a Manager who leads one may give (POST-B-043, migration 1001).

The rules are `domain/identity/team_rules.py`; this reads and writes on the server's client, with every statement naming the firm. The tables are not reachable
from a signed-in session at all, so what is asked here and at the route is the whole of it. Two kinds of person give a client through a team:

    may assign   (`assignment:write`: a Partner, or a member a Partner ticked it for) makes and changes teams, and gives any client they reach themselves.
    the lead     (a Manager named as this team's lead) gives clients of their OWN list to the team or to one member of it, for no longer than they have them,
                 and changes and takes back what they gave themselves.

Whoever may read assignments and is neither reads the teams they are in. What a reader who is not firm-wide is shown of a team's clients is the clients they
have themselves, and how many more there are is said without naming them.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional

from fastapi import HTTPException

from core import db_provider
from core.authz import effective_client_ids
from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from core.permissions import can_user, canonical_role
from domain.identity import assignment_term, team_rules
from repositories.assignment_repository import assignment_repo
from repositories.user_repository import user_repo
from services.audit_service import log_event

ENTITY = "staff_team"
NO_DATABASE = "Teams are kept in the firm's database, which cannot be reached just now."
NOT_THE_LEAD = "Clients are given to a team by its lead, or by somebody who may assign clients."


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    return db_provider.service_db_or_503(NO_DATABASE)


def _team_rows(db, firm_id: str) -> list[dict]:
    return fetch_all(lambda: db.table("staff_teams").select("*").eq("firm_id", firm_id), key="id", label="staff_team_service.teams")


def _member_rows(db, firm_id: str, team_ids: list[str]) -> list[dict]:
    return fetch_all_in(lambda: db.table("staff_team_members").select("*").eq("firm_id", firm_id), "team_id", team_ids, label="staff_team_service.members")


def _client_rows(db, firm_id: str, team_ids: list[str]) -> list[dict]:
    return fetch_all_in(lambda: db.table("staff_team_clients").select("*").eq("firm_id", firm_id), "team_id", team_ids, label="staff_team_service.clients")


def _people(firm_id: str) -> dict[str, dict]:
    return {str(p["id"]): p for p in user_repo.find_all(firm_id=firm_id) if p.get("id")}


def _called(person: Mapping[str, Any]) -> str:
    return person.get("full_name") or person.get("email") or "A member"


def _who(person: Optional[Mapping[str, Any]]) -> Optional[dict]:
    if not person:
        return None
    return {"id": str(person["id"]), "name": _called(person), "role": person.get("role"), "is_active": person.get("is_active") is not False}


def may_assign(caller: dict) -> bool:
    return can_user(caller, "assignment", "write")


def leads(caller: dict, team: Mapping[str, Any]) -> bool:
    return bool(caller.get("id")) and str(team.get("led_by")) == str(caller["id"]) and canonical_role(caller.get("role")) in team_rules.LEADS


def _team(db, firm_id: str, team_id: str) -> dict:
    found = db.table("staff_teams").select("*").eq("firm_id", firm_id).eq("id", team_id).limit(1).execute().data or []
    if not found:
        raise HTTPException(status_code=404, detail="Team not found")
    return found[0]


# ── reading ──────────────────────────────────────────────────────────────────

def teams_for(firm_id: str, caller: dict) -> dict:
    """The teams this caller may see, with who is in each and which clients it has, and what the caller may do with it."""
    db, everything = _db(), may_assign(caller)
    teams = _team_rows(db, firm_id)
    ids = [str(t["id"]) for t in teams]
    in_team: dict[str, set[str]] = {i: set() for i in ids}
    for m in _member_rows(db, firm_id, ids):
        in_team[str(m["team_id"])].add(str(m["user_id"]))
    shown = [t for t in teams if everything or leads(caller, t) or str(caller.get("id")) in in_team[str(t["id"])]]
    clients = _client_rows(db, firm_id, [str(t["id"]) for t in shown])
    to_one = _given_to_one(db, firm_id, [t for t in shown if everything or leads(caller, t)], in_team)
    names = _client_names(db, firm_id, {str(c["client_id"]) for c in clients} | {str(g["client_id"]) for rows in to_one.values() for g in rows})
    look = _Look(people=_people(firm_id), names=names, reach=effective_client_ids(caller), caller=caller, everything=everything)
    return {
        "may_make_teams": everything,
        "teams": [look.team(t, in_team[str(t["id"])], [c for c in clients if str(c["team_id"]) == str(t["id"])], to_one.get(str(t["id"]), []))
                  for t in sorted(shown, key=lambda t: str(t["name"]).casefold())],
    }


def _given_to_one(db, firm_id: str, teams: list[dict], in_team: Mapping[str, set[str]]) -> dict[str, list[dict]]:
    """What each team's lead has given to single members of it: {team id: rows}."""
    leads_of = sorted({str(t["led_by"]) for t in teams if t.get("led_by")})
    if not leads_of:
        return {}
    rows = fetch_all_in(lambda: db.table("user_client_assignments").select("id, user_id, client_id, access, ends_on, given_by").eq("firm_id", firm_id),
                        "given_by", leads_of, label="staff_team_service.given_to_one")
    return {str(t["id"]): [r for r in rows if str(r.get("given_by")) == str(t.get("led_by")) and str(r["user_id"]) in in_team[str(t["id"])]] for t in teams}


def _client_names(db, firm_id: str, client_ids: set[str]) -> dict[str, str]:
    rows = fetch_all_in(lambda: db.table("clients").select("id, client_name").eq("firm_id", firm_id).eq("is_internal", False).is_("deleted_at", "null"),
                        "id", sorted(client_ids), label="staff_team_service.client_names")
    return {str(r["id"]): r.get("client_name") or "A client" for r in rows}


class _Look:
    """One reader's look at the teams: what they are shown and what they may do."""

    def __init__(self, *, people: Mapping[str, dict], names: Mapping[str, str], reach: Optional[set[str]], caller: dict, everything: bool):
        self.people, self.names, self.reach, self.caller, self.everything = people, names, reach, caller, everything
        self.may_give = can_user(caller, "assignment", "delegate")
        self.today = ist_today()

    def _reaches(self, row: Mapping[str, Any]) -> bool:
        return self.reach is None or str(row["client_id"]) in self.reach

    def _line(self, row: Mapping[str, Any], giver: Any, may: bool, user_id: Any = None) -> dict:
        client_id = str(row["client_id"])
        return {
            "client_id": client_id, "client_name": self.names[client_id], "access": row.get("access") or "full",
            "ends_on": str(row["ends_on"])[:10] if row.get("ends_on") else None, "ended": not assignment_term.is_live(row.get("ends_on"), self.today),
            "to": _who(self.people.get(str(user_id))) if user_id else None, "given_by": (_who(self.people.get(str(giver))) or {}).get("name"),
            "yours_to_change": may and (self.everything or str(giver) == str(self.caller.get("id"))),
        }

    def team(self, team: Mapping[str, Any], member_ids: Iterable[str], clients: list[dict], to_one: list[dict]) -> dict:
        may = self.may_give and (self.everything or leads(self.caller, team))
        held = [c for c in clients if str(c["client_id"]) in self.names]
        seen = [c for c in held if self._reaches(c)]
        lines = [self._line(c, c.get("added_by"), may) for c in seen]
        lines += [self._line(r, r.get("given_by"), may, r["user_id"]) for r in to_one if str(r["client_id"]) in self.names and self._reaches(r)]
        members = [w for w in (_who(self.people.get(i)) for i in member_ids) if w]
        return {
            "id": str(team["id"]), "name": team["name"], "lead": _who(self.people.get(str(team.get("led_by")))) if team.get("led_by") else None,
            "members": sorted(members, key=lambda w: str(w["name"]).casefold()),
            "clients": sorted(lines, key=lambda c: (c["ended"], str(c["client_name"]).casefold(), str((c["to"] or {}).get("name") or ""))),
            "more_clients": len(held) - len(seen), "may": {"change": self.everything, "give": may},
        }


# ── making and changing a team (whoever may assign clients) ──────────────────────

def _checked(firm_id: str, db, name: str, led_by: Optional[str], member_ids: list[str], *, but: Optional[str] = None) -> tuple[str, set[str]]:
    """The name and the members a team may have, or a refusal in words. A Manager who leads a team is in it: what the team has, they have."""
    name, people = team_rules.clean_name(name), _people(firm_id)
    if any(i not in people for i in [*member_ids, *([led_by] if led_by else [])]):
        raise HTTPException(status_code=404, detail="User not found in firm")
    problem = (team_rules.name_problem(name, [t["name"] for t in _team_rows(db, firm_id) if str(t["id"]) != but])
               or team_rules.lead_problem(people[led_by] if led_by else None)
               or team_rules.members_problem(people[i] for i in member_ids))
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    wanted = {i for i in member_ids if people[i].get("is_active") is not False}
    if led_by and people[led_by].get("role") != "Partner":
        wanted.add(led_by)
    return name, wanted


def _put_in(db, firm_id: str, team_id: str, user_ids: Iterable[str], actor: dict) -> None:
    for user_id in sorted(user_ids):
        db.table("staff_team_members").upsert({"firm_id": firm_id, "team_id": team_id, "user_id": user_id, "added_by": actor.get("id")},
                                              on_conflict="team_id,user_id").execute()


def make_team(firm_id: str, name: str, led_by: Optional[str], member_ids: list[str], actor: dict) -> dict:
    db = _db()
    name, wanted = _checked(firm_id, db, name, led_by, member_ids)
    row = db.table("staff_teams").insert({"firm_id": firm_id, "name": name, "led_by": led_by, "created_by": actor.get("id")}).execute().data[0]
    _put_in(db, firm_id, str(row["id"]), wanted, actor)
    _log(firm_id, row["id"], "create", actor, new={"name": name, "led_by": led_by, "member_ids": sorted(wanted)})
    return {"id": str(row["id"])}


def change_team(firm_id: str, team_id: str, name: str, led_by: Optional[str], member_ids: list[str], actor: dict) -> dict:
    """The team as the screen shows it, whole: the name, the lead and who is in it. Nobody loses a client that is their own."""
    db = _db()
    team = _team(db, firm_id, team_id)
    name, wanted = _checked(firm_id, db, name, led_by, member_ids, but=str(team["id"]))
    before = {str(m["user_id"]) for m in _member_rows(db, firm_id, [str(team["id"])])}
    db.table("staff_teams").update({"name": name, "led_by": led_by, "updated_at": _now_iso()}).eq("firm_id", firm_id).eq("id", team_id).execute()
    _put_in(db, firm_id, str(team["id"]), wanted - before, actor)
    if before - wanted:
        db.table("staff_team_members").delete().eq("firm_id", firm_id).eq("team_id", team_id).in_("user_id", sorted(before - wanted)).execute()
    _log(firm_id, team_id, "update", actor, old={"name": team["name"], "led_by": team.get("led_by"), "member_ids": sorted(before)},
         new={"name": name, "led_by": led_by, "member_ids": sorted(wanted)})
    return {"id": str(team["id"])}


def remove_team(firm_id: str, team_id: str, actor: dict) -> dict:
    """The team goes, and with it every client it gave; what a person was given themselves stays theirs."""
    db = _db()
    team = _team(db, firm_id, team_id)
    members, clients = _member_rows(db, firm_id, [str(team["id"])]), _client_rows(db, firm_id, [str(team["id"])])
    db.table("staff_teams").delete().eq("firm_id", firm_id).eq("id", team_id).execute()
    _log(firm_id, team_id, "delete", actor, old={"name": team["name"], "led_by": team.get("led_by"), "member_ids": sorted(str(m["user_id"]) for m in members),
                                                "client_ids": sorted(str(c["client_id"]) for c in clients)})
    return {"id": str(team["id"]), "removed": True}


def leave_every_team(firm_id: str, user_id: str) -> None:
    """A person removed from the firm is in no team and leads none (POST-A-924)."""
    db = db_provider.service_db_or_none()
    if db is None:
        return
    db.table("staff_team_members").delete().eq("firm_id", firm_id).eq("user_id", user_id).execute()
    db.table("staff_teams").update({"led_by": None}).eq("firm_id", firm_id).eq("led_by", user_id).execute()


def names_of_teams_led_by(firm_id: str, user_id: str) -> list[str]:
    """The names of the teams this member leads."""
    db = db_provider.service_db_or_none()
    if db is None:
        return []
    rows = db.table("staff_teams").select("name").eq("firm_id", firm_id).eq("led_by", user_id).order("name").execute().data or []
    return [r["name"] for r in rows]


# ── giving a client ────────────────────────────────────────────────────────────

def _the_client(db, firm_id: str, client_id: str) -> dict:
    found = (db.table("clients").select("id, client_name, is_internal").eq("firm_id", firm_id).eq("id", client_id).is_("deleted_at", "null").limit(1).execute().data) or []
    if not found:
        raise HTTPException(status_code=404, detail="Client not found")
    if found[0].get("is_internal"):
        raise HTTPException(status_code=400, detail="The firm's internal practice client cannot be assigned to staff.")
    return found[0]


def _gives_anything(team: Mapping[str, Any], caller: dict) -> bool:
    """True for whoever may assign clients, False for this team's lead, and a refusal for anybody else."""
    if may_assign(caller):
        return True
    if leads(caller, team):
        return False
    raise HTTPException(status_code=403, detail=NOT_THE_LEAD)


def _their_own_end(db, firm_id: str, caller: dict, client_id: str) -> Any:
    """Until when the lead has this client today. One they do not have is answered as one that is not there."""
    found = (db.table("who_has_a_client").select("ends_on").eq("firm_id", firm_id).eq("user_id", str(caller["id"])).eq("client_id", client_id).limit(1).execute().data) or []
    if not found:
        raise HTTPException(status_code=404, detail="Client not found")
    return found[0].get("ends_on")


def give_client(firm_id: str, team_id: str, client_id: str, access: str, ends_on: Optional[str], to_member: Optional[str], caller: dict) -> dict:
    """Give the team, or one member of it, a client: until a day or for good, to work on or to look at. The route has asked whether the caller reaches the
    client and may change it."""
    db = _db()
    team = _team(db, firm_id, team_id)
    anything = _gives_anything(team, caller)
    own_end = None if anything else _their_own_end(db, firm_id, caller, client_id)
    client = _the_client(db, firm_id, client_id)
    problem = (assignment_term.problem_with(ends_on, ist_today(), whose="it", them="them" if to_member else "the team")
               or team_rules.longer_than_their_own(own_end, ends_on, client["client_name"]))
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if to_member:
        _give_one(db, firm_id, str(team["id"]), client, access, ends_on, to_member, caller, anything)
    else:
        _give_team(db, firm_id, str(team["id"]), client, access, ends_on, caller, anything)
    _log(firm_id, team_id, "give_client", caller, new={"client_id": client_id, "user_id": to_member, "access": access, "ends_on": ends_on})
    return {"team_id": str(team["id"]), "client_id": client_id, "user_id": to_member, "access": access, "ends_on": ends_on}


def _refuse_somebody_elses(rows: list[dict], giver: str, caller: dict, client_name: str, whose: str) -> None:
    """A lead writes over what they gave themselves and over what has ended, and not over what somebody else gave and still counts."""
    if rows and str(rows[0].get(giver)) != str(caller.get("id")) and assignment_term.is_live(rows[0].get("ends_on"), ist_today()):
        raise HTTPException(status_code=409, detail=team_rules.somebody_elses(client_name, whose))


def _give_team(db, firm_id: str, team_id: str, client: dict, access: str, ends_on: Optional[str], caller: dict, anything: bool) -> None:
    client_id = str(client["id"])
    if not anything:
        there = db.table("staff_team_clients").select("added_by, ends_on").eq("firm_id", firm_id).eq("team_id", team_id).eq("client_id", client_id).limit(1).execute().data or []
        _refuse_somebody_elses(there, "added_by", caller, client["client_name"], "The team")
    db.table("staff_team_clients").upsert({"firm_id": firm_id, "team_id": team_id, "client_id": client_id, "access": access, "ends_on": ends_on,
                                           "added_by": caller.get("id")}, on_conflict="team_id,client_id").execute()


def _give_one(db, firm_id: str, team_id: str, client: dict, access: str, ends_on: Optional[str], to_member: str, caller: dict, anything: bool) -> None:
    client_id, member = str(client["id"]), _people(firm_id).get(to_member)
    in_it = db.table("staff_team_members").select("id").eq("firm_id", firm_id).eq("team_id", team_id).eq("user_id", to_member).limit(1).execute().data or []
    if not in_it or member is None or member.get("is_active") is False:
        raise HTTPException(status_code=404, detail=team_rules.NOT_IN_THE_TEAM)
    if not anything:
        there = db.table("user_client_assignments").select("given_by, ends_on").eq("firm_id", firm_id).eq("user_id", to_member).eq("client_id", client_id).limit(1).execute().data or []
        _refuse_somebody_elses(there, "given_by", caller, client["client_name"], _called(member))
    assignment_repo.give(firm_id, to_member, client_id, access, ends_on, caller.get("id"), db=db)


def take_client_back(firm_id: str, team_id: str, client_id: str, of_member: Optional[str], caller: dict) -> dict:
    """Take a client back from the team, or what its lead gave to one member of it from that member. What a Partner assigned to a person is on the Client
    Assignments page, and is not taken from them here."""
    db = _db()
    team = _team(db, firm_id, team_id)
    anything = _gives_anything(team, caller)
    if of_member:
        there = db.table("user_client_assignments").select("given_by, access, ends_on").eq("firm_id", firm_id).eq("user_id", of_member).eq("client_id", client_id).limit(1).execute().data or []
        mine = bool(there) and str(there[0].get("given_by")) == str(team.get("led_by"))
    else:
        there = db.table("staff_team_clients").select("added_by, access, ends_on").eq("firm_id", firm_id).eq("team_id", team_id).eq("client_id", client_id).limit(1).execute().data or []
        mine = bool(there) and (anything or str(there[0].get("added_by")) == str(caller.get("id")))
    if not mine:
        raise HTTPException(status_code=404, detail="This client was not given here.")
    if of_member:
        db.table("user_client_assignments").delete().eq("firm_id", firm_id).eq("user_id", of_member).eq("client_id", client_id).execute()
    else:
        db.table("staff_team_clients").delete().eq("firm_id", firm_id).eq("team_id", team_id).eq("client_id", client_id).execute()
    _log(firm_id, team_id, "take_client_back", caller, old={"client_id": client_id, "user_id": of_member, "access": there[0].get("access"), "ends_on": there[0].get("ends_on")})
    return {"team_id": str(team["id"]), "client_id": client_id, "user_id": of_member, "removed": True}


def given_on(firm_id: str, giver_id: str, client_id: str) -> list[str]:
    """Who has this client today because this member, leading a team, gave it to them: people and teams, by name. They keep it when the member's own
    assignment is taken away or shortened, so whoever does that is told."""
    db = db_provider.service_db_or_none()
    if db is None:
        return []
    today, people = ist_today(), _people(firm_id)
    rows = db.table("user_client_assignments").select("user_id, ends_on").eq("firm_id", firm_id).eq("client_id", client_id).eq("given_by", giver_id).neq("user_id", giver_id).execute().data or []
    out = [_called(people[str(r["user_id"])]) for r in assignment_term.live_rows(rows, today) if str(r["user_id"]) in people]
    teams = db.table("staff_team_clients").select("team_id, ends_on").eq("firm_id", firm_id).eq("client_id", client_id).eq("added_by", giver_id).execute().data or []
    ids = {str(t["team_id"]) for t in assignment_term.live_rows(teams, today)}
    return sorted(out, key=str.casefold) + [f"the team {t['name']}" for t in _team_rows(db, firm_id) if str(t["id"]) in ids]


def _log(firm_id: str, team_id: Any, action: str, actor: dict, *, old: Optional[dict] = None, new: Optional[dict] = None) -> None:
    log_event(firm_id, ENTITY, str(team_id), action, actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"), old_data=old, new_data=new)
