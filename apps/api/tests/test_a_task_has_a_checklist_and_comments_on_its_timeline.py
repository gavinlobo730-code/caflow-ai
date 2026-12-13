"""POST-A-199 (slice 1): a task has a checklist and comments with mentions, kept as events on its own timeline.

The rules held here: the checklist is the replay of its events in the order written (added, ticked, unticked, removed), so four
items with two ticked read 2 of 4; an event for an item never added or already removed changes nothing; a title or a comment is
refused in words when empty or too long; the routes ask the task's client before anything; a comment mentioning a member asks that
they are the firm's and reach the task's client, and notifies them (and not the author); a member who cannot be named is refused
and nothing is written.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain import task_checklist as tc

FIRM, MINE, THEIRS = "firm-1", "client-mine", "client-theirs"
USER = {"id": "u-me", "firm_id": FIRM, "role": "Manager", "full_name": "Asha Rao", "email": "asha@example.com"}


def ev(i, kind, value, at=None, actor="Asha Rao"):
    return {"id": f"e{i:03d}", "event_type": kind, "new_value": value, "actor_name": actor, "actor_id": "u-me",
            "created_at": at or f"2026-12-12T10:{i:02d}:00Z"}


def test_four_items_with_two_ticked_read_two_of_four():
    events = [ev(1, tc.ADDED, {"item_id": "a", "title": "Collect the bank statement"}),
              ev(2, tc.ADDED, {"item_id": "b", "title": "Match the 2B"}),
              ev(3, tc.ADDED, {"item_id": "c", "title": "Draft GSTR-3B"}),
              ev(4, tc.ADDED, {"item_id": "d", "title": "Partner review"}),
              ev(5, tc.TICKED, {"item_id": "a", "done": True}),
              ev(6, tc.TICKED, {"item_id": "c", "done": True})]
    out = tc.replay(events)
    assert (out["done"], out["total"]) == (2, 4)
    assert [i["title"] for i in out["items"]] == ["Collect the bank statement", "Match the 2B", "Draft GSTR-3B", "Partner review"]


def test_an_untick_and_a_removal_replay_in_the_order_written_whatever_order_they_are_read():
    events = [ev(4, tc.REMOVED, {"item_id": "b"}), ev(1, tc.ADDED, {"item_id": "a", "title": "One"}),
              ev(3, tc.TICKED, {"item_id": "a", "done": False}, actor="R. Shah"), ev(2, tc.TICKED, {"item_id": "a", "done": True}),
              ev(0, tc.ADDED, {"item_id": "b", "title": "Two"})]
    out = tc.replay(events)
    assert [(i["item_id"], i["done"], i["ticked_by"]) for i in out["items"]] == [("a", False, "R. Shah")]


def test_an_event_for_an_item_never_added_or_already_removed_changes_nothing():
    events = [ev(1, tc.TICKED, {"item_id": "ghost", "done": True}),
              ev(2, tc.ADDED, {"item_id": "a", "title": "One"}), ev(3, tc.REMOVED, {"item_id": "a"}),
              ev(4, tc.TICKED, {"item_id": "a", "done": True}), ev(5, tc.ADDED, {"item_id": "", "title": "no id"})]
    assert tc.replay(events) == {"items": [], "done": 0, "total": 0}


def test_comments_read_oldest_first_with_their_mentions():
    events = [ev(2, tc.COMMENT, {"body": "Second", "mentions": []}), ev(1, tc.COMMENT, {"body": "First", "mentions": ["u-2"]}),
              ev(3, tc.ADDED, {"item_id": "a", "title": "not a comment"})]
    assert [(c["body"], c["mentions"]) for c in tc.comments(events)] == [("First", ["u-2"]), ("Second", [])]


@pytest.mark.parametrize("title,problem", [("", True), ("   ", True), ("x" * 301, True), ("Collect TDS certificates", False)])
def test_a_checklist_title_is_refused_in_words_only_when_empty_or_too_long(title, problem):
    assert (tc.item_problem(title) is not None) is problem


@pytest.mark.parametrize("body,problem", [("", True), ("x" * 4001, True), ("@Ravi please check the 2B", False)])
def test_a_comment_is_refused_in_words_only_when_empty_or_too_long(body, problem):
    assert (tc.comment_problem(body) is not None) is problem


# ── The routes ────────────────────────────────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    import routers.task_extras as tx
    tasks = {"T1": {"id": "T1", "firm_id": FIRM, "client_id": MINE, "title": "File GSTR-3B"},
             "T2": {"id": "T2", "firm_id": FIRM, "client_id": THEIRS, "title": "Not yours"}}
    events: list[dict] = []

    class _Tasks:
        def find_by_id(self, tid, firm_id=None, **_k):
            t = tasks.get(tid)
            return dict(t) if t and t["firm_id"] == firm_id else None

    class _Extras:
        def log_event(self, **k):
            row = {"id": f"e{len(events):03d}", "event_type": k["event_type"], "new_value": k.get("new_value"),
                   "actor_id": k.get("actor_id"), "actor_name": k.get("actor_name"), "created_at": f"2026-12-12T10:{len(events):02d}:00Z",
                   "task_id": k["task_id"], "firm_id": k["firm_id"]}
            events.append(row)
            return row

        def get_events(self, task_id, *, firm_id, event_types):
            return [e for e in events if e["task_id"] == task_id and e["firm_id"] == firm_id and e["event_type"] in event_types]

    def _check(user, client_id, *, detail="Not found"):
        if client_id == THEIRS:
            raise HTTPException(status_code=404, detail=detail)

    notified: list[tuple] = []
    monkeypatch.setattr(tx, "task_repo", _Tasks())
    monkeypatch.setattr(tx, "task_extras_repo", _Extras())
    monkeypatch.setattr(tx, "assert_client_access", _check)
    from services import named_row_ownership as nro
    members = {"u-ravi": MINE, "u-me": MINE, "u-outside": None}

    def _member(db, firm_id, member_id):
        if member_id not in members:
            raise HTTPException(status_code=404, detail="That team member was not found.")

    def _reaches(db, firm_id, member_id, client_id):
        if members.get(member_id) != client_id:
            raise HTTPException(status_code=422, detail="That team member is not assigned to this client.")
    monkeypatch.setattr(nro, "member_is_the_firms", _member)
    monkeypatch.setattr(nro, "member_reaches_client", _reaches)
    from services.notification_service import notification_service
    monkeypatch.setattr(notification_service, "notify_mentioned",
                        lambda task, member_id, author, body: notified.append((task["id"], member_id, body)))
    return tx, events, notified


def test_the_routes_add_tick_and_remove_and_answer_the_replayed_checklist(world):
    tx, events, _ = world
    for t in ("A", "B", "C", "D"):
        out = tx.add_checklist_item("T1", tx.ChecklistItemIn(title=t), USER)
    items = out["data"]["items"]
    tx.tick_checklist_item("T1", items[0]["item_id"], tx.ChecklistTickIn(done=True), USER)
    out = tx.tick_checklist_item("T1", items[2]["item_id"], tx.ChecklistTickIn(done=True), USER)
    assert (out["data"]["done"], out["data"]["total"]) == (2, 4)
    out = tx.remove_checklist_item("T1", items[3]["item_id"], USER)
    assert (out["data"]["done"], out["data"]["total"]) == (2, 3)
    assert tx.get_checklist("T1", USER)["data"] == out["data"]
    assert all(e["actor_name"] == "Asha Rao" for e in events)


def test_an_item_that_is_not_on_the_task_and_an_empty_title_are_refused_and_nothing_is_written(world):
    tx, events, _ = world
    with pytest.raises(HTTPException) as e:
        tx.tick_checklist_item("T1", "nope", tx.ChecklistTickIn(done=True), USER)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        tx.add_checklist_item("T1", tx.ChecklistItemIn(title="  "), USER)
    assert e.value.status_code == 422
    assert events == []


def test_a_task_of_a_client_the_caller_cannot_open_is_not_found(world):
    tx, events, _ = world
    for call in (lambda: tx.get_checklist("T2", USER), lambda: tx.get_comments("T2", USER),
                 lambda: tx.add_comment("T2", tx.CommentIn(body="hello"), USER)):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404
    assert events == []


def test_a_mention_is_asked_and_notified_and_the_author_is_not_notified_of_their_own(world):
    tx, events, notified = world
    out = tx.add_comment("T1", tx.CommentIn(body="@Ravi please check the 2B", mentions=["u-ravi", "u-me", "u-ravi"]), USER)
    assert out["data"]["comment"]["mentions"] == ["u-ravi", "u-me"]
    assert notified == [("T1", "u-ravi", "@Ravi please check the 2B")]
    assert [c["body"] for c in tx.get_comments("T1", USER)["data"]["comments"]] == ["@Ravi please check the 2B"]


def test_a_member_who_cannot_be_named_is_refused_and_nothing_is_written(world):
    tx, events, notified = world
    for who, status in (("u-stranger", 404), ("u-outside", 422)):
        with pytest.raises(HTTPException) as e:
            tx.add_comment("T1", tx.CommentIn(body="see this", mentions=[who]), USER)
        assert e.value.status_code == status
    assert events == [] and notified == []
