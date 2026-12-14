"""The person's own open tasks, as the general AI is given them, and the one change to a task the AI may propose (POST-A-677).

The owner's design of 7-12-2026 (IST): the general AI, outside the clients, reads no client's data; it answers about the person's
own work ("my tasks today") and proposes a task update that a Confirm button applies. The server builds the task list and
matches a client's name itself, so no name goes to the AI provider.

WHAT THE MODEL IS GIVEN. Each of the person's open tasks as one line with a reference (T1, T2 ...), its due day, status, priority
and title. A task's client is never named: each client on the list is a token (client C1, client C2 ...) given in order of first
appearance, and a client's name written in a title, a question or an earlier turn is replaced by its token, or by "a client"
where that client has no task on the list. The reply is read back through the same map, so the person reads the names; the
model never saw one. A name is looked for whole and without its legal ending ("Private Limited", "LLP" and the like), because a
CA typing a title leaves the ending off. Names shorter than four letters are not looked for, the rule the question matcher uses
(`firm_or_client_question.MIN_NAME_LETTERS`), because too many ordinary words would match.

WHAT THE MODEL MAY PROPOSE, AND WHAT IT CANNOT DO. One change to one task on the list: its status, by a move the task screen
allows (`services.task_service.VALID_TRANSITIONS`), or its due date. It ends its reply with one line in a fixed shape, which is
cut from the reply before anyone reads it and returned as a proposal; the change happens only when the person presses Confirm,
through the task screen's own update, which asks every rule again. A proposal that names a task not on the list, a status that
does not exist, a move the task cannot make or a day that is not a calendar day is dropped, and the reply says so in words.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

import re
from datetime import date
from typing import Iterable, Optional

from domain.ai.firm_or_client_question import MIN_NAME_LETTERS

#: How many open tasks the model is given. A person with more is told how many were left out.
MAX_TASKS = 20

#: The task statuses, in the words the Tasks screen uses.
STATUS_WORDS: dict[str, str] = {
    "todo": "To do",
    "in_progress": "In progress",
    "waiting_client": "Waiting on client",
    "review_required": "Review required",
    "completed": "Completed",
}

_PRIORITY_ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}

#: The one line a proposal is written as: `PROPOSE T3 status=completed` or `PROPOSE T3 due=2026-12-20`.
_PROPOSAL_LINE = re.compile(r"^\s*\**\s*PROPOSE\s+T(\d+)\s+(status|due)\s*=\s*([A-Za-z_0-9-]+)\s*\**\s*$", re.IGNORECASE)
_ANY_PROPOSAL_LINE = re.compile(r"^\s*\**\s*PROPOSE\b.*$", re.IGNORECASE | re.MULTILINE)
_TOKEN = re.compile(r"\[?\bclient C(\d+)\b\]?")
#: Words that make a question about the person's tasks, so a client named in it is matched to the list and not sent elsewhere.
_TASK_WORDS = re.compile(r"\b(task|tasks|to-do|todo)\b|\bT\d+\b", re.IGNORECASE)


#: A legal ending a CA often leaves off when typing a client's name in a title: "Demo Fabrication Works" for "... Private Limited".
_LEGAL_ENDING = re.compile(r"[\s,]+(private\s+limited|pvt\.?\s*ltd\.?|limited|ltd\.?|llp|opc|and\s+co\.?|&\s*co\.?|co\.)\s*$",
                           re.IGNORECASE)


def _name(client: dict) -> str:
    return (client.get("client_name") or client.get("name") or "").strip()


def _forms(name: str) -> list[str]:
    """The name, and the name without its legal ending, longest first; a form shorter than four letters is not looked for."""
    forms = [name]
    core = name
    while True:
        shorter = _LEGAL_ENDING.sub("", core).strip()
        if shorter == core:
            break
        core = shorter
        forms.append(core)
    return [f for f in forms if len(re.sub(r"[^A-Za-z0-9&]", "", f)) >= MIN_NAME_LETTERS]


def open_tasks(tasks: Iterable[dict]) -> list[dict]:
    """The tasks that are not completed, the earliest due first (no due day last), then by priority, then by id."""
    def key(t: dict):
        due = t.get("due_date") or ""
        return (due == "", str(due)[:10], _PRIORITY_ORDER.get(str(t.get("priority") or "").lower(), 9), str(t.get("id")))
    return sorted((t for t in tasks if t.get("status") != "completed" and not t.get("deleted_at")), key=key)


def _due_words(due: Optional[str], today: date) -> str:
    if not due:
        return "no due day"
    try:
        d = date.fromisoformat(str(due)[:10])
    except ValueError:
        # A stored due day that is not a calendar day is told to the model as no due day, never guessed into one.
        return "no due day"
    days = (d - today).days
    when = "today" if days == 0 else "tomorrow" if days == 1 else (
        f"{-days} day{'s' if days != -1 else ''} overdue" if days < 0 else f"in {days} days")
    return f"due {d.strftime('%d %b %Y')} ({when})"


class TaskBrief:
    """The list the model is given, the same list with names for the screen, and the map between client tokens and names."""

    def __init__(self, tasks: list[dict], clients: list[dict], today: date):
        by_id = {str(c.get("id")): c for c in clients if c.get("id")}
        mine = open_tasks(tasks)
        self.left_out = max(0, len(mine) - MAX_TASKS)
        mine = mine[:MAX_TASKS]
        self.tokens: dict[str, str] = {}           # client id -> "client C1"
        self.names: dict[str, str] = {}            # "1" -> name, for reading a reply back
        self._clients = [c for c in clients if len(re.sub(r"\s", "", _name(c))) >= MIN_NAME_LETTERS and c.get("id")]
        for t in mine:
            cid = str(t.get("client_id") or "")
            if cid and cid in by_id and cid not in self.tokens:
                n = len(self.tokens) + 1
                self.tokens[cid] = f"client C{n}"
                self.names[str(n)] = _name(by_id[cid]) or "a client"
        self.refs: list[dict] = []
        lines: list[str] = []
        for i, t in enumerate(mine, start=1):
            cid = str(t.get("client_id") or "")
            ref = f"T{i}"
            status = str(t.get("status") or "todo")
            self.refs.append({
                "ref": ref, "id": str(t.get("id")), "title": t.get("title") or "", "client_id": cid or None,
                "client_name": _name(by_id[cid]) if cid in by_id else None, "due_date": (t.get("due_date") or None),
                "status": status, "status_words": STATUS_WORDS.get(status, status), "priority": t.get("priority") or None,
            })
            who = self.tokens.get(cid, "a client") if cid else "no client"
            lines.append(f"{ref} · {who} · {_due_words(t.get('due_date'), today)} · {STATUS_WORDS.get(status, status)}"
                         f" · priority {t.get('priority') or 'not set'} · {self.tokenise(t.get('title') or '')}")
        self.lines = lines

    def tokenise(self, text: str) -> str:
        """Every client's name in the text replaced by its token, or by "a client" where it has no task on the list."""
        out = text or ""
        forms = sorted(((form, self.tokens.get(str(c["id"]), "a client")) for c in self._clients for form in _forms(_name(c))),
                       key=lambda pair: -len(pair[0]))
        for form, token in forms:
            words = [re.escape(w) for w in re.findall(r"[A-Za-z0-9&]+", form)]
            if not words:
                continue
            pattern = re.compile(r"(?<![A-Za-z0-9&])" + r"[^A-Za-z0-9&]+".join(words) + r"(?![A-Za-z0-9&])", re.IGNORECASE)
            out = pattern.sub(token, out)
        return out

    def read_back(self, reply: str) -> str:
        """The model's reply with each client token it used replaced by the client's name."""
        return _TOKEN.sub(lambda m: self.names.get(m.group(1), m.group(0)), reply or "")

    def block(self) -> str:
        """The part of the system prompt that carries the list and the rule for proposing a change."""
        if not self.refs:
            head = "YOUR TASKS: the person has no open task assigned to them."
        else:
            head = (f"YOUR TASKS (the person's own open tasks, built by {PRODUCT_NAME}. A client is never named: 'client C1' "
                    "stands for one client, and the same token means the same client throughout):\n" + "\n".join(self.lines))
            if self.left_out:
                head += f"\n({self.left_out} more open task{'s' if self.left_out != 1 else ''} not listed here.)"
        return head + (
            "\n\nIf the person asks you to change one of these tasks, never say it has been changed: you cannot change "
            "anything. Say what you propose, then end your reply with exactly one line on its own, either\n"
            "PROPOSE T<n> status=<todo|in_progress|waiting_client|review_required|completed>\nor\n"
            "PROPOSE T<n> due=<YYYY-MM-DD>\n"
            "The person applies it with a Confirm button. Propose at most one change, and only one they asked for. "
            "Refer to a task by its T number and its title, and to a client by its token exactly as written.")


def is_about_tasks(question: str) -> bool:
    return bool(_TASK_WORDS.search(question or ""))


def parse_proposal(reply: str, brief: TaskBrief, allowed_moves: dict[str, list[str]]) -> tuple[str, Optional[dict], Optional[str]]:
    """(the reply with every PROPOSE line cut out, the proposal or None, a sentence saying why a proposal was dropped)."""
    lines = (reply or "").splitlines()
    found = [m for m in (_PROPOSAL_LINE.match(line) for line in lines) if m]
    text = _ANY_PROPOSAL_LINE.sub("", reply or "").rstrip()
    if not found:
        return text, None, (f"The reply proposed a change in a shape {PRODUCT_NAME} could not read, so nothing is offered to confirm."
                            if _ANY_PROPOSAL_LINE.search(reply or "") else None)
    m = found[-1]
    n, field, value = int(m.group(1)), m.group(2).lower(), m.group(3)
    if not 1 <= n <= len(brief.refs):
        return text, None, f"The reply proposed a change to T{n}, which is not on your list, so nothing is offered to confirm."
    task = brief.refs[n - 1]
    label = f"{task['ref']} · {task['title']}" + (f" · {task['client_name']}" if task.get("client_name") else "")
    if field == "status":
        to = value.lower()
        if to not in STATUS_WORDS:
            return text, None, f"The reply proposed a status that does not exist for {label}, so nothing is offered to confirm."
        if to == task["status"]:
            return text, None, f"{label} is already {STATUS_WORDS[to]}, so there is nothing to confirm."
        if to not in allowed_moves.get(task["status"], []):
            return text, None, (f"{label} cannot move from {STATUS_WORDS.get(task['status'], task['status'])} straight to "
                                f"{STATUS_WORDS[to]} on the Tasks screen, so nothing is offered to confirm.")
        return text, {"task_id": task["id"], "ref": task["ref"], "label": label, "field": "status", "from": task["status"],
                      "to": to, "sentence": f"Mark {label} as {STATUS_WORDS[to]} (it is {task['status_words']} now)."}, None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return text, None, f"The reply proposed a due day that is not a calendar day for {label}, so nothing is offered to confirm."
    was = task.get("due_date")
    if was and str(was)[:10] == day.isoformat():
        return text, None, f"{label} is already due on {day.strftime('%d %b %Y')}, so there is nothing to confirm."
    try:
        was_words = date.fromisoformat(str(was)[:10]).strftime("%d %b %Y") if was else "no due day"
    except ValueError:
        # The task's stored day cannot be read; the sentence says so rather than inventing one.
        was_words = "no readable due day"
    return text, {"task_id": task["id"], "ref": task["ref"], "label": label, "field": "due_date", "from": was,
                  "to": day.isoformat(), "sentence": f"Move {label} to be due on {day.strftime('%d %b %Y')} (it is {was_words} now)."}, None
