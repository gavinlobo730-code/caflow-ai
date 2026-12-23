"""A recurring task keeps the day it started on, a late one makes one task, and the task goes to somebody who can do it (POST-B-334).

WHAT WAS WRONG, before a screen made any of it reachable
    * The next due date was stepped from the last one, so a task on the 31st became one on the 28th in February and stayed there.
    * A series that had fallen behind (a paused one resumed, a date typed in the past) made one task a night until it caught up, each already late.
    * A person whose access was suspended, or who could no longer open the client, was still given the task.
    * Two runs at once (the nightly one and a person's) could both make it, because the date moved on only after the task was written.
    * The edit route read an emptied box as "not touched".
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
import routers.task_recurring as trc
from core.auth import get_current_user
from domain.practice import recurring_task_dates as dates
from services import recurring_task_service as svc

FIRM = "firm-1"
D = date.fromisoformat


# ── The dates ────────────────────────────────────────────────────────────────

def test_the_thirty_first_comes_back_after_a_short_month():
    anchor, day, seen = D("2026-01-31"), D("2026-01-31"), []
    for _ in range(4):
        day = dates.next_after("monthly", anchor, day)
        seen.append(day.isoformat())
    assert seen == ["2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31"]


@pytest.mark.parametrize("frequency, expected", [
    ("daily", "2026-01-16"), ("weekly", "2026-01-22"), ("monthly", "2026-02-15"), ("quarterly", "2026-04-15"), ("annual", "2027-01-15")])
def test_each_frequency_moves_one_period(frequency, expected):
    assert dates.next_after(frequency, D("2026-01-15"), D("2026-01-15")).isoformat() == expected


def test_a_frequency_nobody_knows_is_refused_and_never_read_as_daily():
    for call in (lambda: dates.next_after("fortnightly", D("2026-01-15"), D("2026-01-15")),
                 lambda: dates.due_by("fortnightly", D("2026-01-15"), D("2026-01-15"), D("2026-01-15"))):
        with pytest.raises(ValueError, match="fortnightly"):
            call()


@pytest.mark.parametrize("frequency, stored, today, expected", [
    ("monthly", "2026-06-20", "2026-06-19", None),          # not yet
    ("monthly", "2026-06-20", "2026-06-20", "2026-06-20"),  # on the day
    ("monthly", "2026-06-20", "2026-06-23", "2026-06-20"),  # three nights missed: the one that fell due
    ("monthly", "2026-01-20", "2026-06-23", "2026-06-20"),  # five months behind: the latest, not the oldest
    ("daily", "2026-06-20", "2026-06-23", "2026-06-23"),
    ("weekly", "2026-06-01", "2026-06-23", "2026-06-22")])
def test_the_task_made_is_the_latest_one_that_has_fallen_due(frequency, stored, today, expected):
    got = dates.due_by(frequency, D(stored), D(stored), D(today))
    assert (got.isoformat() if got else None) == expected


# ── The run ──────────────────────────────────────────────────────────────────

class _Q:
    """The five calls the engine makes on a table, over rows held in a list: an update answers with the rows it changed, as PostgREST does."""

    def __init__(self, db, name):
        self.db, self.name, self.where, self.op, self.payload, self.one = db, name, [], "select", None, False

    def select(self, *_a):
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def eq(self, col, val):
        self.where.append(lambda r: r.get(col) == val)
        return self

    def lte(self, col, val):
        self.where.append(lambda r: str(r.get(col)) <= val)
        return self

    def in_(self, col, vals):
        self.where.append(lambda r: r.get(col) in vals)
        return self

    def is_(self, col, _null):
        self.where.append(lambda r: r.get(col) is None)
        return self

    def order(self, *_a, **_k):
        return self

    def or_(self, _expr):
        return self

    def maybe_single(self):
        self.one = True
        return self

    def execute(self):
        rows = self.db.rows.setdefault(self.name, [])
        if self.op == "insert":
            if self.name in self.db.refuses:
                raise RuntimeError("the insert was refused")
            row = {"id": f"{self.name}-{len(rows) + 1}", **self.payload}
            rows.append(row)
            return SimpleNamespace(data=[row])
        found = [r for r in rows if all(w(r) for w in self.where)]
        if self.op == "update":
            if self.db.before_update:
                self.db.before_update.pop()()
                found = [r for r in rows if all(w(r) for w in self.where)]
            for r in found:
                r.update(self.payload)
        return SimpleNamespace(data=(found[0] if found else None) if self.one else [dict(r) for r in found])


class _Db:
    def __init__(self, **rows):
        self.rows, self.refuses, self.before_update = rows, set(), []

    def table(self, name):
        return _Q(self, name)


def _config(**over):
    return {"id": "cfg-1", "firm_id": FIRM, "client_id": "c1", "template_id": None, "assignee_id": "u1", "title": "Monthly close",
            "description": None, "priority": "medium", "frequency": "monthly", "next_due_date": "2026-02-28", "anchor_date": "2026-01-31",
            "last_generated_at": None, "is_active": True, **over}


@pytest.fixture
def run(monkeypatch):
    """`run(config, today, users)` -> (db, the tasks made)."""
    monkeypatch.setattr("repositories.task_extras_repository.task_extras_repo.log_event", lambda **_k: {})
    monkeypatch.setattr("repositories.assignment_rule_repository.assignment_rule_repo.evaluate_rules", lambda **_k: None)
    monkeypatch.setattr("repositories.user_repository.user_repo.find_by_id", lambda *_a, **_k: None)

    def _go(config, today, users=({"id": "u1", "role": "Partner", "is_active": True},), db=None):
        db = db or _Db(task_recurring_configs=[config])
        monkeypatch.setattr(svc, "_get_db", lambda: db)
        monkeypatch.setattr(svc, "ist_today", lambda: D(today))
        monkeypatch.setattr("repositories.user_repository.user_repo.find_all", lambda **_k: [dict(u) for u in users])
        return db, svc.generate_due_recurring_tasks()
    return _go


def test_the_run_measures_the_next_date_from_the_day_the_series_started_on(run):
    db, made = run(_config(), "2026-02-28")
    assert [t["due_date"] for t in made] == ["2026-02-28"]
    assert db.rows["task_recurring_configs"][0]["next_due_date"] == "2026-03-31"


def test_a_series_five_months_behind_makes_one_task_and_goes_on_from_today(run):
    db, made = run(_config(next_due_date="2026-01-31"), "2026-06-10")
    assert [t["due_date"] for t in made] == ["2026-05-31"]
    assert db.rows["task_recurring_configs"][0]["next_due_date"] == "2026-06-30"


def test_two_runs_at_once_make_one_task(run):
    """The second run moved the series on between this run's read and its claim: nothing is written by this one."""
    db = _Db(task_recurring_configs=[_config()])
    db.before_update.append(lambda: db.rows["task_recurring_configs"][0].update({"next_due_date": "2026-03-31"}))
    _, made = run(None, "2026-02-28", db=db)
    assert made == [] and db.rows.get("tasks", []) == []


def test_a_task_that_could_not_be_written_leaves_the_series_where_it_was(run):
    db = _Db(task_recurring_configs=[_config()])
    db.refuses.add("tasks")
    _, made = run(None, "2026-02-28", db=db)
    assert made == []
    assert db.rows["task_recurring_configs"][0]["next_due_date"] == "2026-02-28"
    assert db.rows["task_recurring_configs"][0]["last_generated_at"] is None


@pytest.mark.parametrize("users, taken", [
    ([{"id": "u1", "role": "Partner", "is_active": True}], "u1"),
    ([{"id": "u1", "role": "Partner", "is_active": False}], None),
    ([{"id": "u2", "role": "Partner", "is_active": True}], None),
    ([], "u1")], ids=["active", "suspended", "left the firm", "the team could not be read"])
def test_the_task_goes_to_somebody_who_can_do_it_or_to_nobody(run, users, taken):
    _, made = run(_config(), "2026-02-28", users=users)
    assert [(t["assigned_to"], t["assignee_id"]) for t in made] == [(taken, taken)]


def test_a_member_who_can_no_longer_open_the_client_is_not_given_its_task(run, monkeypatch):
    monkeypatch.setattr(svc, "member_reaches_client", lambda member, client_id, firm_id: False)
    _, made = run(_config(), "2026-02-28", users=[{"id": "u1", "role": "Executive", "is_active": True}])
    assert [t["assigned_to"] for t in made] == [None]


# ── The routes ───────────────────────────────────────────────────────────────

TODAY = D("2026-06-10")
MEMBERS = [{"id": "u1", "firm_id": FIRM, "full_name": "Asha Rao", "role": "Executive", "is_active": True},
           {"id": "u2", "firm_id": FIRM, "full_name": "Ravi Shah", "role": "Executive", "is_active": False}]


@pytest.fixture
def api(monkeypatch):
    db = _Db(task_recurring_configs=[_config(next_due_date="2026-06-30", description="Send the pack")], users=[dict(m) for m in MEMBERS],
             clients=[{"id": "c1", "firm_id": FIRM, "client_name": "Asha Traders"}], task_templates=[])
    monkeypatch.setattr(trc, "_get_db", lambda: db)
    monkeypatch.setattr(trc, "ist_today", lambda: TODAY)
    monkeypatch.setattr(trc.named_row_ownership, "member_is_the_firms", lambda *_a: None)
    monkeypatch.setattr(trc.named_row_ownership, "member_reaches_client", lambda *_a: None)
    main.app.dependency_overrides[get_current_user] = lambda: {"id": "p1", "auth_user_id": "p1", "firm_id": FIRM, "role": "Partner"}
    try:
        yield db, TestClient(main.app)
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)


def _stored(db):
    return db.rows["task_recurring_configs"][0]


def test_a_new_series_starts_on_a_day_that_has_not_passed_and_keeps_it(api):
    db, client = api
    body = {"title": "Payroll inputs", "frequency": "monthly", "next_due_date": "2026-06-09"}
    refused = client.post("/api/task-recurring", json=body)
    assert (refused.status_code, refused.json()["detail"]) == (422, trc.PAST_FIRST_DATE)
    assert client.post("/api/task-recurring", json={**body, "next_due_date": "2026-06-10"}).status_code == 200
    made = db.rows["task_recurring_configs"][-1]
    assert (made["next_due_date"], made["anchor_date"]) == ("2026-06-10", "2026-06-10")


@pytest.mark.parametrize("wrong", [{"frequency": "fortnightly"}, {"priority": "urgent"}, {"title": "   "}])
def test_a_word_the_task_could_not_be_made_with_is_refused(api, wrong):
    db, client = api
    body = {"title": "Payroll inputs", "frequency": "monthly", "next_due_date": "2026-07-01", **wrong}
    assert client.post("/api/task-recurring", json=body).status_code == 400
    assert client.put("/api/task-recurring/cfg-1", json=wrong).status_code == 400
    assert len(db.rows["task_recurring_configs"]) == 1


def test_an_emptied_box_is_taken_away_and_an_untouched_one_stays(api):
    db, client = api
    assert client.put("/api/task-recurring/cfg-1", json={"description": None, "assignee_id": None}).status_code == 200
    assert (_stored(db)["description"], _stored(db)["assignee_id"], _stored(db)["title"]) == (None, None, "Monthly close")


def test_an_edit_that_names_no_date_moves_none(api):
    db, client = api
    assert client.put("/api/task-recurring/cfg-1", json={"title": "Month end", "next_due_date": "2026-06-30"}).status_code == 200
    assert (_stored(db)["next_due_date"], _stored(db)["anchor_date"]) == ("2026-06-30", "2026-01-31")


def test_a_date_that_is_moved_is_a_new_start(api):
    db, client = api
    assert client.put("/api/task-recurring/cfg-1", json={"next_due_date": "2026-06-01"}).status_code == 422
    assert client.put("/api/task-recurring/cfg-1", json={"next_due_date": "2026-07-15"}).status_code == 200
    assert (_stored(db)["next_due_date"], _stored(db)["anchor_date"]) == ("2026-07-15", "2026-07-15")


def test_a_paused_series_that_is_resumed_goes_on_from_the_first_day_that_has_not_passed(api):
    db, client = api
    _stored(db).update({"is_active": False, "next_due_date": "2026-02-28"})
    assert client.put("/api/task-recurring/cfg-1", json={"is_active": True}).status_code == 200
    assert (_stored(db)["is_active"], _stored(db)["next_due_date"], _stored(db)["anchor_date"]) == (True, "2026-06-30", "2026-01-31")


def test_a_new_frequency_is_measured_from_the_date_on_the_screen(api):
    db, client = api
    assert client.put("/api/task-recurring/cfg-1", json={"frequency": "weekly"}).status_code == 200
    assert (_stored(db)["next_due_date"], _stored(db)["anchor_date"]) == ("2026-06-30", "2026-06-30")


@pytest.mark.parametrize("assignee, reaches, name, problem", [
    ("u1", True, "Asha Rao", None),
    ("u1", False, "Asha Rao", trc.NOBODY_UNASSIGNED.format(name="Asha Rao")),
    ("u2", True, "Ravi Shah", trc.NOBODY_SUSPENDED.format(name="Ravi Shah")),
    ("u9", True, None, trc.NOBODY_GONE),
    (None, True, None, None)])
def test_the_list_names_who_does_the_work_and_says_when_they_will_not_be_given_it(api, monkeypatch, assignee, reaches, name, problem):
    db, client = api
    _stored(db)["assignee_id"] = assignee
    monkeypatch.setattr(trc, "member_reaches_client", lambda *_a: reaches)
    row = client.get("/api/task-recurring").json()["data"]["configs"][0]
    assert (row["assignee_name"], row["assignee_problem"], row["client_name"]) == (name, problem, "Asha Traders")


def test_the_stranger_question_is_asked_before_the_date_one(api, monkeypatch):
    """A caller who may not open the client learns that and nothing about their date."""
    _, client = api

    def _refuse(*_a, **_k):
        raise HTTPException(status_code=404, detail="Client not found")
    monkeypatch.setattr(trc, "assert_client_access", _refuse)
    body = {"client_id": "c9", "title": "X", "frequency": "monthly", "next_due_date": "2020-01-01"}
    assert client.post("/api/task-recurring", json=body).status_code == 404
