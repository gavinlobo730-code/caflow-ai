"""What a team may be, and what a Manager who leads one may give (POST-B-043, migration 1001; the owner's decision of 1-12-2026). Pure: no database.

A LEAD GIVES CLIENTS OF THEIR OWN LIST, to the team they lead or to one member of it, for NO LONGER than they have them. "Their own list" is what
`public.who_has_a_client` says they have today. A client that is not on it is answered as one that is not there, because which clients the firm has is what the
lead's own assignments keep from them; and one they may only look at they give to nobody, in the words every other change to it is refused in
(`core.authz.READ_ONLY_REFUSAL`). A lead changes and takes back what they gave themselves and nothing somebody else decided: a Partner who made one person
view-only on a client did so whatever the lead gives the team.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from domain.day_text import day_text
from domain.identity.assignment_term import last_day

NAME_MIN, NAME_MAX = 2, 80
#: Who may lead a team. A Partner may, and gives as a Partner does.
LEADS = ("Partner", "Manager")
NOT_IN_THE_TEAM = "This person is not in the team."


def clean_name(name: Any) -> str:
    return " ".join(str(name or "").split())


def name_problem(name: str, others: Iterable[str]) -> Optional[str]:
    """What is wrong with a team's name, in words, or None. `others` are the names of the firm's other teams."""
    if not NAME_MIN <= len(name) <= NAME_MAX:
        return f"Give the team a name of {NAME_MIN} to {NAME_MAX} characters."
    if name.casefold() in {o.casefold() for o in others}:
        return f"There is already a team called {name}."
    return None


def lead_problem(lead: Optional[Mapping[str, Any]]) -> Optional[str]:
    """Why this person may not lead a team, in words, or None. A team may be without a lead."""
    if lead is None:
        return None
    if lead.get("is_active") is False:
        return "The person who leads the team has to be an active member of the firm."
    if lead.get("role") not in LEADS:
        return "A team is led by a Manager or a Partner. Choose one of them, or leave the team without a lead."
    return None


def members_problem(people: Iterable[Mapping[str, Any]]) -> Optional[str]:
    """A Partner has every client, so a team could give them nothing, and a screen that listed them in one would say otherwise."""
    for person in people:
        if person.get("role") == "Partner":
            return f"{person.get('full_name') or person.get('email')} is a Partner and has every client already, so there is nothing a team could give them."
    return None


def longer_than_their_own(own_end: Any, asked: Any, client_name: str) -> Optional[str]:
    """Why a lead who has this client until `own_end` may not give it until `asked`, in words, or None."""
    end, wanted = last_day(own_end), last_day(asked)
    if end is None or (wanted is not None and wanted <= end):
        return None
    return f"You have {client_name} until {day_text(end)} yourself, so give it with a last day that is no later than that."


def somebody_elses(client_name: str, whose: str) -> str:
    """Said to a lead who would change what they did not give."""
    return f"{whose} already has {client_name}, and it was not you who gave it. Somebody who may change client assignments can change it on the Team pages."


def last_day_of_each(own: Iterable[Mapping[str, Any]], team_clients: Iterable[Mapping[str, Any]], members: Mapping[str, Iterable[str]]) -> dict[tuple[str, str], Optional[str]]:
    """Until when each member has each client, whichever way it comes: {(member, client): the last day, or None for no end}. An assignment of their own
    decides while it lasts and their team's after it, so what ends the client for them is the LATEST day of all of them."""
    routes = [(str(r["user_id"]), str(r["client_id"]), r.get("ends_on")) for r in own]
    routes += [(str(who), str(r["client_id"]), r.get("ends_on")) for r in team_clients for who in members.get(str(r["team_id"]), ())]
    out: dict[tuple[str, str], Optional[str]] = {}
    for member, client, ends_on in routes:
        day = str(ends_on)[:10] if ends_on else None
        key = (member, client)
        out[key] = day if key not in out else (None if day is None or out[key] is None else max(day, str(out[key])))
    return out
