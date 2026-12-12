"""A permanent delete runs in steps in the background, and the request says in words how it ended (POST-A-700).

WHAT WAS WRONG
    On 9-12-2026 at 00:33 (IST) one of two confirmed deletes met the database's 8-second limit on a single request and was undone in
    full, and the platform page said only "Internal server error". The delete is now a series of short calls to
    `platform_purge_firm_step` (migration 822), run after the confirmation has answered, and how it ended is recorded on the request.

WHAT IS HELD (the background half, `routers/platform._carry_out`, against a recorded double)
    * the steps are called until the database says done, then the request records `wiped` with what was removed (no file keys);
    * a step that fails before anything was deleted gives the request back (`waiting`, confirmation cleared), takes the people's
      markers back and says nothing was removed;
    * a step that fails after something was deleted leaves the request `failed` with how far it got, keeps the markers, and says to
      carry on; carrying on starts from the steps without marking anyone again;
    * a delete that ran out of calls is called stopped, never finished.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import routers.platform as plat
from services import platform_purge_request_service as X
from tests._schema_checked_db import SchemaCheckedDB

NOW = datetime(2026, 12, 12, 6, 0, tzinfo=timezone.utc)
ADMIN = {"auth_user_id": "adm-1", "email": "owner@platform.in"}
ROW = {"id": "req-1", "target_firm_id": "FIRM-1", "firm_name": "Acme & Co", "requested_by_auth_id": "adm-1",
       "requested_by_email": "owner@platform.in", "requested_at": (NOW - timedelta(days=2)).isoformat(),
       "wipe_after": (NOW - timedelta(days=1)).isoformat(), "status": "running", "confirmed_by_auth_id": "adm-1",
       "confirmed_by_email": "owner@platform.in", "confirmed_at": NOW.isoformat(), "progress": {}, "outcome": {}}


class _Steps:
    """`platform_purge_firm_step`, answering a scripted series: a dict is an answer, an exception is raised."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, fn, params):
        self.calls.append((fn, params))
        nxt = self.answers.pop(0) if self.answers else {"done": False, "deleted_any": True}

        class _R:
            def execute(_s):
                if isinstance(nxt, Exception):
                    raise nxt
                return type("R", (), {"data": nxt})()
        return _R()


@pytest.fixture()
def world(monkeypatch):
    db = SchemaCheckedDB({"platform_purge_requests": [dict(ROW)], "platform_admins": [{"auth_user_id": "adm-1"}],
                          "platform_audit": []})
    unmarked = []
    monkeypatch.setattr(plat, "get_service_supabase", lambda: db)
    monkeypatch.setattr(plat, "_unmark_closed_accounts", lambda _db, marked: unmarked.append(list(marked)))
    monkeypatch.setattr(plat, "_remove_stored_files", lambda firm_id, files: (len(files), 0))
    monkeypatch.setattr(plat.platform_notice, "later", lambda *a, **k: None)
    return db, unmarked


def _request(db) -> dict:
    return db.rows["platform_purge_requests"][0]


DONE = {"done": True, "steps_done": 5, "steps_total": 5, "rows_deleted": 40, "deleted_any": True, "firm_id": "FIRM-1",
        "clients_deleted": 2, "users_deleted": 3, "dependent_rows_deleted": 7,
        "files": [{"bucket": "Documents", "name": "FIRM-1/c/a.pdf"}]}


def test_the_steps_are_called_until_done_and_the_request_records_what_was_removed(world, monkeypatch):
    db, unmarked = world
    steps = _Steps({"done": False, "steps_done": 0, "steps_total": 5, "deleted_any": False},
                   {"done": False, "steps_done": 3, "steps_total": 5, "deleted_any": True}, DONE)
    monkeypatch.setattr(db, "rpc", steps, raising=False)
    plat._carry_out(dict(ROW), ADMIN, ["p1", "p2"], False)
    assert [c for c, _ in steps.calls] == ["platform_purge_firm_step"] * 3
    assert all(p == {"p_request_id": "req-1"} for _, p in steps.calls)
    row = _request(db)
    assert row["status"] == "wiped" and row["outcome"]["clients_deleted"] == 2 and row["outcome"]["files_removed"] == 1
    assert "files" not in row["outcome"] and unmarked == []
    audit = db.rows["platform_audit"][-1]
    assert audit["action"] == "platform_purge" and audit["metadata"]["people_marked_closed"] == 2


def test_a_step_that_fails_before_anything_was_deleted_gives_the_request_back(world, monkeypatch):
    db, unmarked = world
    steps = _Steps({"done": False, "steps_done": 0, "steps_total": 300, "deleted_any": False},
                   RuntimeError("canceling statement due to statement timeout"))
    monkeypatch.setattr(db, "rpc", steps, raising=False)
    plat._carry_out(dict(ROW), ADMIN, ["p1", "p2"], False)
    row = _request(db)
    assert row["status"] == "waiting" and row["failure"] == X.NOTHING_DELETED and row["confirmed_at"] is None
    assert unmarked == [["p1", "p2"]], "the markers of a firm that is still whole were left standing"
    assert db.rows["platform_audit"] == []


def test_a_step_that_fails_part_way_says_how_far_it_got_and_keeps_the_markers(world, monkeypatch):
    db, unmarked = world
    steps = _Steps({"done": False, "steps_done": 0, "steps_total": 300, "deleted_any": False},
                   {"done": False, "steps_done": 120, "steps_total": 300, "rows_deleted": 4500, "deleted_any": True},
                   RuntimeError("canceling statement due to statement timeout"))
    monkeypatch.setattr(db, "rpc", steps, raising=False)
    plat._carry_out(dict(ROW), ADMIN, ["p1"], False)
    row = _request(db)
    assert row["status"] == "failed" and "120 of 300 steps" in row["failure"] and "4,500 rows" in row["failure"]
    assert "Carry on with the delete" in row["failure"] and unmarked == []
    assert db.rows["platform_audit"] == []


def test_carrying_on_starts_from_the_steps_and_marks_nobody_again(world, monkeypatch):
    db, unmarked = world
    marked = []
    monkeypatch.setattr(plat, "_mark_closed_accounts", lambda _db, firm_id: marked.append(firm_id) or [])
    steps = _Steps(DONE)
    monkeypatch.setattr(db, "rpc", steps, raising=False)
    plat._carry_out(dict(ROW), ADMIN, [], True)
    assert marked == [] and _request(db)["status"] == "wiped"


def test_a_failure_while_carrying_on_is_part_way_whatever_the_first_answer_said(world, monkeypatch):
    db, unmarked = world
    steps = _Steps(RuntimeError("the database went away"))
    monkeypatch.setattr(db, "rpc", steps, raising=False)
    plat._carry_out(dict(ROW), ADMIN, [], True)
    assert _request(db)["status"] == "failed" and unmarked == []


def test_a_delete_that_runs_out_of_calls_is_stopped_and_never_finished(world, monkeypatch):
    db, _unmarked = world
    monkeypatch.setattr(plat, "_MOST_STEP_CALLS", 4)
    steps = _Steps()                                     # answers "not done, something deleted" for ever
    monkeypatch.setattr(db, "rpc", steps, raising=False)
    plat._carry_out(dict(ROW), ADMIN, [], False)
    assert len(steps.calls) == 4 and _request(db)["status"] == "failed"
