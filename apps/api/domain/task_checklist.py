"""A task's checklist and comments, kept as events on the task's own timeline (POST-A-199).

`task_timeline_events` is the task's append-only activity log (a signed-in session may only read it; the API writes it, migration
513). A checklist item and a comment are written there as events rather than into tables of their own, for three reasons: the
log already carries the firm, the task, who did it and when; a tick that is later undone stays in the history, which is what a
reviewer asks ("who ticked this, and when"); and no new table needs its own row security, grants and audit trigger.

The current checklist is therefore the REPLAY of the task's checklist events in the order they were written. That is what this
module does, and nothing else: it decides no permission and reads no database.

Events, by `event_type`, each carrying `new_value`:
- `checklist_item_added`   {"item_id", "title"}
- `checklist_item_ticked`  {"item_id", "done": bool}
- `checklist_item_removed` {"item_id"}
- `comment`                {"body", "mentions": [internal user ids]}
"""
from __future__ import annotations

from typing import Iterable

ADDED = "checklist_item_added"
TICKED = "checklist_item_ticked"
REMOVED = "checklist_item_removed"
COMMENT = "comment"
CHECKLIST_EVENTS = (ADDED, TICKED, REMOVED)

#: The longest checklist item and comment the server takes, in characters.
MAX_ITEM_CHARS = 300
MAX_COMMENT_CHARS = 4000
#: The most lines a task template's own checklist holds (migration 922's CHECK).
MAX_TEMPLATE_LINES = 50


def _ordered(events: Iterable[dict]) -> list[dict]:
    # The log's own order: when written, then the row id, so two events of one instant replay the same way every time.
    return sorted(events, key=lambda e: (str(e.get("created_at") or ""), str(e.get("id") or "")))


def replay(events: Iterable[dict]) -> dict:
    """The checklist as it stands: the items in the order they were added, each with whether it is done, who last ticked or
    unticked it and when, and the count done of the total. An event for an item that was never added, or after it was removed,
    is ignored (it cannot have been written through the API, which refuses both)."""
    items: dict[str, dict] = {}
    order: list[str] = []
    for e in _ordered(events):
        kind = e.get("event_type")
        v = e.get("new_value") or {}
        item_id = str(v.get("item_id") or "")
        if not item_id:
            continue
        if kind == ADDED and item_id not in items:
            items[item_id] = {"item_id": item_id, "title": str(v.get("title") or ""), "done": False,
                              "added_by": e.get("actor_name"), "added_at": e.get("created_at"),
                              "ticked_by": None, "ticked_at": None}
            order.append(item_id)
        elif kind == TICKED and item_id in items:
            items[item_id].update(done=bool(v.get("done")), ticked_by=e.get("actor_name"), ticked_at=e.get("created_at"))
        elif kind == REMOVED and item_id in items:
            del items[item_id]
            order.remove(item_id)
    rows = [items[i] for i in order]
    return {"items": rows, "done": sum(1 for r in rows if r["done"]), "total": len(rows)}


def comments(events: Iterable[dict]) -> list[dict]:
    """The task's comments, oldest first, each with its author's name as recorded and the ids it mentions."""
    out = []
    for e in _ordered(events):
        if e.get("event_type") != COMMENT:
            continue
        v = e.get("new_value") or {}
        out.append({"id": e.get("id"), "body": str(v.get("body") or ""), "mentions": list(v.get("mentions") or []),
                    "author_id": e.get("actor_id"), "author_name": e.get("actor_name"), "created_at": e.get("created_at")})
    return out


def template_lines(lines: Iterable[str]) -> list[str]:
    """The checklist a task template keeps, each line judged as a line typed on a task is. An empty line is dropped, because a box left empty between two
    steps is not a step; a line said twice is refused, because the second could never be told from the first. Raises ValueError in words."""
    out = [str(line).strip() for line in lines if str(line).strip()]
    if len(out) > MAX_TEMPLATE_LINES:
        raise ValueError(f"A template's checklist can hold at most {MAX_TEMPLATE_LINES} steps.")
    for i, line in enumerate(out, 1):
        problem = item_problem(line)
        if problem:
            raise ValueError(f"Step {i}: {problem}")
        if line.lower() in (earlier.lower() for earlier in out[:i - 1]):
            raise ValueError(f'The step "{line}" is there twice.')
    return out


def item_problem(title: str) -> str | None:
    """Why a checklist item's title cannot be taken, in words, or None."""
    t = (title or "").strip()
    if not t:
        return "Write what the checklist item is."
    if len(t) > MAX_ITEM_CHARS:
        return f"A checklist item is at most {MAX_ITEM_CHARS} characters."
    return None


def comment_problem(body: str) -> str | None:
    """Why a comment cannot be taken, in words, or None."""
    b = (body or "").strip()
    if not b:
        return "Write the comment."
    if len(b) > MAX_COMMENT_CHARS:
        return f"A comment is at most {MAX_COMMENT_CHARS} characters."
    return None
