"""A client given to a member for a time goes back by itself, and nobody is surprised by it (POST-B-043, migration 1000).

The assignment's last day ends it: `public.assignment_is_live` and `domain/identity/assignment_term.is_live` stop counting it the day after, with
nothing to run. This job only TELLS:

  * the member, once, `NOTICE_DAYS` before the last day (or on the first night an assignment shorter than that is seen), and once when it has
    ended, with how much open work for the client is in their name (tasks, and the deadlines they prepare);
  * each Partner, once, when an ended assignment leaves open work in the member's name, because the member can no longer open it.

A CLIENT ALSO COMES THROUGH A TEAM (migration 1001), and a member may have one both ways. What is told is when the client ends FOR THE MEMBER: the latest day of
all the ways they have it (`team_rules.last_day_of_each`), so nobody is told they lose a client their team goes on having.

A notice that the access has ended names the client in its words and carries NO `client_id`: the bell leaves out a notice about a client the reader
cannot open, and that is now this one. One a member gets while they still have the client carries it.

ONCE is read off the notices already written: the same member, client, last day and stage. A last day that is moved is another day, and is told again.
An assignment that ended more than `LOOK_BACK_DAYS` ago is not told about: the nights that would have told it did not run, and a week later it is no news.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import date, timedelta
from typing import Any, Mapping, Optional

from core import db_provider
from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from domain.identity import assignment_term as term
from domain.identity import team_rules
from domain.practice.compliance_overdue import SETTLED
from repositories.notifications_repository import notifications_repo
from repositories.user_repository import user_repo

_logger = logging.getLogger("caflow.jobs.assignment_end")

LOOK_BACK_DAYS = 7


def run_for_firm(firm_id: str, *, today: Optional[date] = None) -> dict:
    """Tell whoever is due to be told tonight. Answers what was read and said."""
    out = {"with_a_last_day_near": 0, "members_told": 0, "partners_told": 0}
    db = db_provider.service_db_or_none()
    if db is None:
        return out
    day = today or ist_today()
    rows = _ending(db, firm_id, day)
    out["with_a_last_day_near"] = len(rows)
    if not rows:
        return out
    clients = {str(c["id"]): c.get("client_name") or "A client" for c in fetch_all_in(
        lambda: db.table("clients").select("id, client_name").eq("firm_id", firm_id).is_("deleted_at", "null").eq("is_internal", False),
        "id", sorted({str(r["client_id"]) for r in rows}), label="assignment_end_job.clients")}
    people = {str(p["id"]): p for p in user_repo.find_all(firm_id=firm_id) if p.get("id") and p.get("is_active") is not False}
    tasks, deadlines = _open_work(db, firm_id, sorted(clients))
    said = _already_said(db, firm_id, day)
    for row in rows:
        member, client_id = people.get(str(row["user_id"])), str(row["client_id"])
        if not member or member.get("role") == "Partner" or client_id not in clients:
            continue
        whose = (str(member["id"]), client_id)
        words = term.notice(row, clients[client_id], tasks[whose], deadlines[whose], day)
        if words is None:
            continue
        what = {"stage": words["stage"], "member_id": str(member["id"]), "of_client": client_id, "ends_on": str(row["ends_on"])[:10]}
        if _key(member["id"], what) not in said:
            out["members_told"] += _tell(db, firm_id, member["id"], words, what, client_id if words["stage"] == "ending" else None)
        if words["stage"] == "ended" and tasks[whose] + deadlines[whose]:
            left = term.left_open_notice(member.get("full_name") or member.get("email") or "A member", clients[client_id], tasks[whose], deadlines[whose],
                                         row["ends_on"])
            out["partners_told"] += _tell_partners(db, firm_id, people, left, what, said)
    return out


def _ending(db, firm_id: str, day: date) -> list[dict]:
    """The clients that end for a member about now: [{user_id, client_id, ends_on}], the last day being the member's own whichever way the client comes."""
    first, last = (day - timedelta(days=LOOK_BACK_DAYS)).isoformat(), (day + timedelta(days=term.NOTICE_DAYS)).isoformat()
    own = fetch_all(lambda: db.table("user_client_assignments").select("id, client_id, ends_on").eq("firm_id", firm_id).gte("ends_on", first).lte("ends_on", last),
                    key="id", label="assignment_end_job.own_ending")
    teams = fetch_all(lambda: db.table("staff_team_clients").select("id, client_id, ends_on").eq("firm_id", firm_id).gte("ends_on", first).lte("ends_on", last),
                      key="id", label="assignment_end_job.teams_ending")
    clients = sorted({str(r["client_id"]) for r in [*own, *teams]})
    if not clients:
        return []
    every_own = fetch_all_in(lambda: db.table("user_client_assignments").select("id, user_id, client_id, ends_on").eq("firm_id", firm_id),
                             "client_id", clients, label="assignment_end_job.own")
    every_team = fetch_all_in(lambda: db.table("staff_team_clients").select("id, team_id, client_id, ends_on").eq("firm_id", firm_id),
                              "client_id", clients, label="assignment_end_job.teams")
    in_team: dict[str, set[str]] = {}
    for m in fetch_all_in(lambda: db.table("staff_team_members").select("id, team_id, user_id").eq("firm_id", firm_id),
                          "team_id", sorted({str(t["team_id"]) for t in every_team}), label="assignment_end_job.members"):
        in_team.setdefault(str(m["team_id"]), set()).add(str(m["user_id"]))
    return [{"user_id": who, "client_id": client, "ends_on": end}
            for (who, client), end in sorted(team_rules.last_day_of_each(every_own, every_team, in_team).items()) if end is not None and first <= end <= last]


def _open_work(db, firm_id: str, client_ids: list[str]) -> tuple[Counter, Counter]:
    """How many open tasks, and how many open deadlines, are in each member's name for each of these clients: {(member, client): count}. Whose a row
    is, is read as the team's own figures read it (migration 926): the assignee or preparer, and the older column where that is empty."""
    tasks = Counter((str(t.get("assignee_id") or t.get("assigned_to")), str(t["client_id"])) for t in fetch_all_in(
        lambda: db.table("tasks").select("id, client_id, assignee_id, assigned_to").eq("firm_id", firm_id).is_("deleted_at", "null").neq("status", "completed"),
        "client_id", client_ids, label="assignment_end_job.tasks"))
    deadlines = Counter((str(r.get("preparer_id") or r.get("assigned_to")), str(r["client_id"])) for r in fetch_all_in(
        lambda: db.table("compliance_records").select("id, client_id, preparer_id, assigned_to").eq("firm_id", firm_id).is_("deleted_at", "null")
        .not_.in_("status", list(SETTLED)),
        "client_id", client_ids, label="assignment_end_job.deadlines"))
    return tasks, deadlines


def _tell_partners(db, firm_id: str, people: Mapping[str, dict], words: Mapping[str, str], what: dict, said: set) -> int:
    told = 0
    for person in people.values():
        if person.get("role") == "Partner" and _key(person["id"], {**what, "stage": "left_open"}) not in said:
            told += _tell(db, firm_id, person["id"], words, {**what, "stage": "left_open"}, what["of_client"])
    return told


def _tell(db, firm_id: str, user_id: str, words: Mapping[str, str], what: dict, client_id: Optional[str]) -> int:
    """One bell. A bell that cannot ring is logged and does not stop the others; tomorrow's run tries it again."""
    try:
        notifications_repo.create({
            "firm_id": firm_id, "user_id": user_id, "type": term.ENDING_NOTIFICATION_TYPE, "severity": "medium",
            "title": words["title"], "body": words["body"], "client_id": client_id, "action_url": "/tasks", "metadata": what,
            "is_read": False, "is_archived": False,
        }, db=db)
        return 1
    except Exception:                                                                       # noqa: BLE001 - said above
        _logger.warning("could not tell member %s of firm %s about an assignment that ends", user_id, firm_id, exc_info=True)
        return 0


def _key(user_id: Any, what: Mapping[str, Any]) -> tuple:
    return (str(user_id), what.get("stage"), what.get("member_id"), what.get("of_client"), what.get("ends_on"))


def _already_said(db, firm_id: str, day: date) -> set:
    """What has been told, to whom. A notice is never older than the look-back, the notice days and a day for the hours between two clocks."""
    since = (day - timedelta(days=LOOK_BACK_DAYS + term.NOTICE_DAYS + 1)).isoformat()
    rows = fetch_all(lambda: db.table("notifications").select("id, user_id, metadata").eq("firm_id", firm_id)
                     .eq("type", term.ENDING_NOTIFICATION_TYPE).gte("created_at", since), key="id", label="assignment_end_job.notices")
    return {_key(r.get("user_id"), r.get("metadata") or {}) for r in rows}
