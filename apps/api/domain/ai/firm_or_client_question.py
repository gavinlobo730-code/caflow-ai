"""Whether a question put to the firm-level copilot is about one client, and where the firm-wide figures live (POST-A-646).

The owner's decision of the night of 6 to 7 December 2026 (IST): the firm copilot answers questions about the whole firm, with
counts and a link to the screen behind each; a question about one client is sent into that client's own assistant, with a
picker of only the clients the person may open. The firm copilot's context already carries counts and no names (ai-09), so a
question naming a client could only ever be answered from figures that are not that client's.

WHAT COUNTS AS NAMING A CLIENT. A client's name, as the person may open it, appearing in the question as whole words, case
and spacing folded. A name shorter than four letters is never matched (a client called "AB" would match half the questions
asked), and a match is looked for only among the clients the caller may open, so the answer can never name a client the
caller cannot see. A question that names no client is a firm question, which is the safe direction: the firm copilot answers
it with counts, never with a client's own figures.
"""
from __future__ import annotations

import re
from typing import Iterable

#: Shorter names are not looked for: too many ordinary words would match.
MIN_NAME_LETTERS = 4

#: Where each part of the firm copilot's context lives, for the links shown under a firm-wide answer: (the words, the screen,
#: the contexts that carry it). Each screen exists in apps/web/app (a test reads it).
FIRM_SCREENS: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("Clients", "/clients", frozenset({"global"})),
    ("Client health", "/health", frozenset({"global"})),
    ("Tasks", "/tasks", frozenset({"global", "compliance"})),
    ("Deadlines", "/deadlines", frozenset({"global", "compliance"})),
    ("Workflows", "/workflows", frozenset({"global", "workflow"})),
)


def _fold(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9&]+", (text or "").lower()))


def clients_named(question: str, clients: Iterable[dict]) -> list[dict]:
    """The clients, of those given, whose name the question carries as whole words: [{id, client_name}], longest name first."""
    folded = f" {_fold(question)} "
    found = []
    for c in clients:
        name = _fold(c.get("client_name") or c.get("name") or "")
        if len(name.replace(" ", "")) < MIN_NAME_LETTERS or not c.get("id"):
            continue
        if f" {name} " in folded:
            found.append({"id": str(c["id"]), "client_name": c.get("client_name") or c.get("name")})
    return sorted(found, key=lambda c: -len(c["client_name"] or ""))


def ask_inside_the_client(named: list[dict]) -> str:
    """The answer to a question about one client, in words; the screen offers the picker beside it."""
    who = named[0]["client_name"] if len(named) == 1 else "one client"
    return (f"That question is about {who}. The firm copilot answers questions about the whole firm, from counts; a "
            f"question about one client is asked inside that client, where the assistant reads that client's own books. "
            f"Choose the client below to ask it there.")


def firm_screens(context_type: str) -> list[dict]:
    """The screens behind the figures a firm-wide answer was given, as links: [{label, href}]."""
    return [{"label": label, "href": href} for label, href, contexts in FIRM_SCREENS if context_type in contexts]
