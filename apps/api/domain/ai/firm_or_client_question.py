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

A CA TYPES A NAME SHORT, AND THE CHECK READS IT THAT WAY (12-12-2026, IST). "the profit of the demo fabrications" names Demo
Fabrication Works Private Limited, and the check used to miss it, so the question reached the model, which has no client's
books, and came back as a table of blanks for the wrong month. Three forms of each name are looked for: the whole name, the name
without its legal ending (Private Limited, Ltd, LLP, & Co), and that name without a trailing trade word (Works, Traders,
Industries, Enterprises and the like) where at least two words are left, so a single word ("Sharma", "Global") is never matched
on its own. Each word is read without a trailing "'s" or "s", in the question and in the name alike, so a plural or a
possessive still matches.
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


#: A legal ending a CA leaves off when typing a client's name ("Demo Fabrication Works" for "... Private Limited").
_LEGAL_ENDINGS = ("private limited", "pvt ltd", "pvt", "limited", "ltd", "llp", "opc", "and co", "& co", "co")

#: A trade word at the end of a name that a CA also leaves off ("Demo Fabrication" for "Demo Fabrication Works"). Dropped only
#: where at least two words are left, so a single word is never matched on its own.
_TRADE_WORDS = frozenset({"works", "work", "traders", "trader", "trading", "industries", "industry", "enterprises", "enterprise",
                          "associates", "services", "service", "solutions", "company", "corporation", "group", "and", "&"})


def _word(w: str) -> str:
    """A word as compared: without a possessive or plural ending, so "fabrications" and "fabrication's" read as "fabrication"."""
    w = w[:-2] if w.endswith("'s") else w
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _words(text: str) -> list[str]:
    return [_word(w) for w in re.findall(r"[a-z0-9&']+", (text or "").lower())]


def _name_forms(name: str) -> list[list[str]]:
    """The whole name, the name without its legal ending, and that without a trailing trade word (two words at least), as
    compared words; a form shorter than four letters is dropped."""
    folded = _fold(name)
    forms = [folded]
    core = folded
    changed = True
    while changed:
        changed = False
        for ending in _LEGAL_ENDINGS:
            if core.endswith(" " + ending):
                core = core[: -len(ending) - 1].strip()
                forms.append(core)
                changed = True
    words = core.split()
    while len(words) > 2 and words[-1] in _TRADE_WORDS:
        words = words[:-1]
        forms.append(" ".join(words))
    out: list[list[str]] = []
    for f in forms:
        ws = [_word(w) for w in f.split()]
        if len("".join(ws)) >= MIN_NAME_LETTERS and ws not in out:
            out.append(ws)
    return out


def _carries(question: list[str], form: list[str]) -> bool:
    n = len(form)
    return any(question[i:i + n] == form for i in range(len(question) - n + 1))


def clients_named(question: str, clients: Iterable[dict]) -> list[dict]:
    """The clients, of those given, whose name the question carries as whole words, in one of the name's forms (above):
    [{id, client_name}], longest name first."""
    asked = _words(question)
    found = []
    for c in clients:
        name = c.get("client_name") or c.get("name") or ""
        if len(_fold(name).replace(" ", "")) < MIN_NAME_LETTERS or not c.get("id"):
            continue
        if any(_carries(asked, form) for form in _name_forms(name)):
            found.append({"id": str(c["id"]), "client_name": name})
    return sorted(found, key=lambda c: -len(c["client_name"] or ""))


def ask_inside_the_client(named: list[dict]) -> str:
    """The answer to a question about one client, in words; the screen puts a button beside it that opens that client's own AI
    with the question already typed (the owner's design, 12-12-2026, IST)."""
    if len(named) == 1:
        who = named[0]["client_name"]
        return (f"This question is about {who}. Here I see only your firm's counts, not one client's books; "
                f"the AI inside {who} reads its books. Ask it there: your question goes with you.")
    return ("This question names more than one client. Here I see only your firm's counts, not one client's books; each "
            "client's own AI reads its books. Choose the client below and ask it there.")


def firm_screens(context_type: str) -> list[dict]:
    """The screens behind the figures a firm-wide answer was given, as links: [{label, href}]."""
    return [{"label": label, "href": href} for label, href, contexts in FIRM_SCREENS if context_type in contexts]
