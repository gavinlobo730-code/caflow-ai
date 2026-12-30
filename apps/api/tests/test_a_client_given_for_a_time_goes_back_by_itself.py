"""A client given to a member for a time goes back by itself (POST-B-043, migration 1000; the owner's decision of 1-12-2026).

THE RULE. An assignment may carry a last day. The day is included and is the Indian one; from the day after, the row grants nothing anywhere: not in the
API's own checks, not in the lists of who has a client, and not in the database's rules (that half is the _pg file). The row is kept, so that who had the
client, and until when, can still be read, and giving the client again moves or clears the day.

WHAT THIS HOLDS
    * the rule itself, and its words;
    * every reader of the table asks it, and names the column it needs (an `ends_on` a query left out would read as "no end" and let an ended row through);
    * the four routes: a day that has gone is refused in words, an ended client is given again, a live one is not shortened or lengthened by giving it twice;
    * the night job tells the member once before and once after, and the Partners once where open work is left behind.
"""
from __future__ import annotations

import ast
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import core.authz as authz
import repositories.assignment_repository as repo_mod
import routers.assignments as route
from domain.identity import assignment_term as term
from jobs import assignment_end_job as job
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 29)
FIRM = "f-1"
PARTNER = {"id": "p", "firm_id": FIRM, "auth_user_id": "auth-p", "email": "p@x.in", "role": "Partner"}


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


# ── the rule ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ends_on, counts", [(None, True), ("", True), (day(1), True), (day(0), True), (day(-1), False), (TODAY, True), (day(-400), False)])
def test_the_last_day_is_included_and_the_day_after_is_not(ends_on, counts):
    assert term.is_live(ends_on, TODAY) is counts


def test_a_last_day_that_has_gone_is_refused_in_words_and_today_is_not():
    assert term.problem_with(None, TODAY) is None and term.problem_with(day(0), TODAY) is None and term.problem_with(day(30), TODAY) is None
    said = term.problem_with(day(-1), TODAY)
    assert "29 Dec 2026" in said and "take the client away" in said


@pytest.mark.parametrize("left, stage, title", [
    (6, None, None), (5, "ending", "ends on 03 Jan 2027"), (2, "ending", "ends on 31 Dec 2026"), (1, "ending", "ends tomorrow"), (0, "ending", "ends today"),
    (-1, "ended", "has ended"), (-7, "ended", "has ended")])
def test_what_the_member_is_told_and_when(left, stage, title):
    said = term.notice({"ends_on": day(left)}, "Acme", 0, 0, TODAY)
    assert (said is None) if stage is None else (said["stage"] == stage and title in said["title"] and "Acme" in said["body"])


def test_an_assignment_with_no_end_says_nothing():
    assert term.notice({"ends_on": None}, "Acme", 3, 3, TODAY) is None


@pytest.mark.parametrize("tasks, deadlines, words", [(0, 0, ""), (1, 0, "1 open task"), (3, 1, "3 open tasks and 1 open deadline"), (0, 2, "2 open deadlines")])
def test_the_open_work_is_named(tasks, deadlines, words):
    assert term.work_words(tasks, deadlines) == words
    for left in (3, -1):
        body = term.notice({"ends_on": day(left)}, "Acme", tasks, deadlines, TODAY)["body"]
        assert (words in body) if words else ("open task" not in body and "open deadline" not in body)
    if tasks + deadlines:
        said = term.left_open_notice("Ravi", "Acme", tasks, deadlines, day(-1))
        assert words in said["title"] and words in said["body"] and (" is still" if tasks + deadlines == 1 else " are still") in said["body"]


# ── every reader asks it ─────────────────────────────────────────────────────

def _reads() -> dict[str, list[str]]:
    """{module: [what each `.table("user_client_assignments").select(...)` selects]}"""
    out: dict[str, list[str]] = {}
    for path in [p for part in ("core", "services", "repositories", "routers", "domain", "jobs", "middleware") for p in (API / part).rglob("*.py")]:
        text = path.read_text(encoding="utf-8")
        if '"user_client_assignments"' not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "select"
                    and isinstance(node.func.value, ast.Call) and [getattr(a, "value", None) for a in node.func.value.args] == ["user_client_assignments"]):
                out.setdefault(path.relative_to(API).as_posix(), []).append(node.args[0].value)
    return out


def test_every_read_names_the_last_day():
    reads = _reads()
    assert set(reads) >= {"repositories/assignment_repository.py", "services/staff_team_service.py", "jobs/assignment_end_job.py"}
    short = {(module, columns) for module, found in reads.items() for columns in found if columns != "*" and "ends_on" not in columns}
    assert not short, f"an ended assignment would read as one with no end: {short}"


def test_every_module_that_reads_it_asks_the_rule():
    """The firm's own copy of its data is the one reader that wants every row, ended or not."""
    for module in set(_reads()) - {"services/export_sections.py"}:
        text = (API / module).read_text(encoding="utf-8")
        assert "assignment_term" in text, f"{module} reads who has which client and never asks whether the assignment has ended"


def test_who_has_a_client_today_is_asked_of_the_one_view():
    """An assignment, a team, the last day of either and the firm's own practice are judged in `public.who_has_a_client` (migration 1001), and nowhere again."""
    for module, times in (("core/authz.py", 3), ("services/practice_mail_service.py", 1), ("repositories/assignment_repository.py", 2)):
        text = (API / module).read_text(encoding="utf-8")
        assert text.count('table("who_has_a_client")') == times, module
    assert not set(_reads()) & {"core/authz.py", "services/practice_mail_service.py"}


class _Rows:
    """A query double that answers every chain on the view with the rows it was given, narrowed by each `.eq`."""

    def __init__(self, rows, table=None):
        self.rows, self.name = rows, table

    def table(self, name):
        assert name == "who_has_a_client", name
        return _Rows(list(self.rows), name)

    def select(self, *_a, **_k):
        return self

    limit = select

    def eq(self, column, value):
        return _Rows([r for r in self.rows if r.get(column) == value], self.name)

    def execute(self):
        return SimpleNamespace(data=self.rows)


@pytest.fixture()
def rows(monkeypatch):
    given: list[dict] = []
    monkeypatch.setattr(authz, "_USE_MOCK", False)
    monkeypatch.setattr(authz, "_db", lambda: _Rows(given))
    return given


def test_the_apis_own_checks_are_the_views_answer_for_this_member_in_this_firm(rows):
    member = {"id": "u", "firm_id": FIRM, "role": "Executive"}
    rows += [{"user_id": "u", "firm_id": FIRM, "client_id": "works-on", "access": "full"}, {"user_id": "u", "firm_id": FIRM, "client_id": "looks-at", "access": "read_only"},
             {"user_id": "another", "firm_id": FIRM, "client_id": "theirs", "access": "read_only"}, {"user_id": "u", "firm_id": "f-2", "client_id": "planted", "access": "full"}]
    assert authz.assigned_client_ids(member) == {"works-on", "looks-at"} and authz.read_only_client_ids(member) == {"looks-at"}
    assert [authz.is_client_assigned("u", c, FIRM) for c in ("works-on", "looks-at", "theirs", "planted", "ended")] == [True, True, False, False, False]


def test_a_clients_message_reaches_nobody_whose_time_with_the_client_is_over(monkeypatch):
    import services.practice_mail_service as mail
    monkeypatch.setattr(mail, "ist_today", lambda: TODAY)
    monkeypatch.setattr(repo_mod, "_MOCK_ASSIGNMENTS", [{"firm_id": FIRM, "client_id": "c", "user_id": "now", "ends_on": day(0)},
                                                       {"firm_id": FIRM, "client_id": "c", "user_id": "then", "ends_on": day(-1)}])
    monkeypatch.setattr(mail, "_staff_member", lambda firm, user: {"id": user, "is_active": True})
    assert [p["id"] for p in mail.staff_for_client(FIRM, "c")] == ["now"]


# ── the routes ──────────────────────────────────────────────────────────────

@pytest.fixture()
def given(monkeypatch):
    kept: list[dict] = []
    logged: list[dict] = []
    monkeypatch.setattr(repo_mod, "_MOCK_ASSIGNMENTS", kept)
    monkeypatch.setattr(repo_mod, "ist_today", lambda: TODAY)
    monkeypatch.setattr(route, "ist_today", lambda: TODAY)
    monkeypatch.setattr(route, "_validate_client_in_firm", lambda *a: None)
    monkeypatch.setattr(route, "log_event", lambda *a, **k: logged.append({"what": a[3], **k}))
    return SimpleNamespace(rows=kept, log=logged)


def _give(client="c", ends_on=None):
    return route.create_assignment(route.AssignmentBody(user_id="u", client_id=client, ends_on=ends_on), current_user=PARTNER)["data"]


def _of(user="u"):
    return route.list_user_assignments(user, current_user=PARTNER)["data"]


def test_a_client_is_given_until_a_day_and_the_list_says_so(given):
    _give("a")
    _give("b", day(3))
    assert _of() == {"user_id": "u", "client_ids": ["a", "b"], "read_only_client_ids": [], "last_days": {"b": day(3)}, "through_teams": [], "ended": []}
    assert given.log[-1]["new_data"]["ends_on"] == day(3)


def test_an_ended_one_is_listed_apart_and_is_nobodys(given):
    given.rows += [{"firm_id": FIRM, "user_id": "u", "client_id": "a", "ends_on": day(-9)}, {"firm_id": FIRM, "user_id": "u", "client_id": "b", "ends_on": day(-1), "access": "read_only"}]
    out = _of()
    assert out["client_ids"] == [] == out["read_only_client_ids"]
    assert out["ended"] == [{"client_id": "b", "ends_on": day(-1), "access": "read_only"}, {"client_id": "a", "ends_on": day(-9), "access": "full"}]
    assert route.list_client_assignments("b", current_user=PARTNER)["data"]["user_ids"] == []


def test_giving_an_ended_client_again_brings_it_back_for_good_or_until_another_day_as_it_was(given):
    given.rows.append({"firm_id": FIRM, "user_id": "u", "client_id": "a", "ends_on": day(-1), "access": "read_only"})
    _give("a")
    assert _of()["client_ids"] == ["a"] == _of()["read_only_client_ids"] and _of()["last_days"] == {} and len(given.rows) == 1
    given.rows[0]["ends_on"] = day(-1)
    _give("a", day(10))
    assert _of()["last_days"] == {"a": day(10)}


def test_giving_a_live_client_twice_does_not_take_its_end_away(given):
    _give("a", day(5))
    _give("a")
    assert _of()["last_days"] == {"a": day(5)}
    route.create_bulk(route.BulkAssignmentBody(user_id="u", client_ids=["a", "b"]), current_user=PARTNER)
    assert _of()["last_days"] == {"a": day(5)} and _of()["client_ids"] == ["a", "b"]
    _give("a", day(8))
    assert _of()["last_days"] == {"a": day(8)}


def test_the_last_day_is_written_moved_and_cleared_and_each_is_logged(given):
    def put(ends_on, client="a"):
        return route.set_assignment_last_day(route.LastDayBody(user_id="u", client_id=client, ends_on=ends_on), current_user=PARTNER)["data"]
    _give("a")
    for ends_on in (day(0), day(20), None):
        assert put(ends_on)["ends_on"] == ends_on and _of()["last_days"] == ({"a": ends_on} if ends_on else {})
    assert [(e["old_data"]["ends_on"], e["new_data"]["ends_on"]) for e in given.log if e["what"] == "last_day"] == [(None, day(0)), (day(0), day(20)), (day(20), None)]
    with pytest.raises(HTTPException) as refused:
        put(day(5), "somebody-elses")
    assert refused.value.status_code == 404 and "not assigned" in refused.value.detail


@pytest.mark.parametrize("ask", [
    lambda d: _give("a", d), lambda d: route.create_bulk(route.BulkAssignmentBody(user_id="u", client_ids=["a"], ends_on=d), current_user=PARTNER),
    lambda d: route.set_assignment_last_day(route.LastDayBody(user_id="u", client_id="a", ends_on=d), current_user=PARTNER)])
def test_a_day_that_has_gone_is_refused_by_each_door_and_nothing_is_written(given, ask):
    with pytest.raises(HTTPException) as refused:
        ask(day(-1))
    assert refused.value.status_code == 422 and given.rows == []


def test_a_request_to_change_the_last_day_names_it():
    with pytest.raises(ValueError):
        route.LastDayBody(user_id="u", client_id="c")
    with pytest.raises(ValueError):
        route.LastDayBody(user_id="u", client_id="c", ends_on="31/12/2026x")


def test_a_partner_has_no_last_day(given, monkeypatch):
    monkeypatch.setattr(route, "_USE_MOCK", False)
    monkeypatch.setattr(route.user_repo, "find_by_id", lambda *a, **k: {"id": "u", "role": "Partner"})
    with pytest.raises(HTTPException) as refused:
        route.set_assignment_last_day(route.LastDayBody(user_id="u", client_id="a", ends_on=day(3)), current_user=PARTNER)
    assert refused.value.status_code == 422 and "every client" in refused.value.detail


# ── the night job ───────────────────────────────────────────────────────────

PEOPLE = [{"id": "ravi", "role": "Executive", "full_name": "Ravi", "is_active": True}, {"id": "p1", "role": "Partner", "is_active": True},
          {"id": "p2", "role": "Partner", "is_active": True}, {"id": "left", "role": "Executive", "is_active": False}]


@pytest.fixture()
def night(monkeypatch):
    db = FakeDB()
    db._tables.update({
        "clients": [{"id": "c", "firm_id": FIRM, "client_name": "Acme", "is_internal": False, "deleted_at": None},
                    {"id": "gone", "firm_id": FIRM, "client_name": "Gone", "is_internal": False, "deleted_at": "2026-12-01"}],
        "user_client_assignments": [], "staff_team_clients": [], "staff_team_members": [], "tasks": [], "compliance_records": [], "notifications": []})
    monkeypatch.setattr(job.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(job.user_repo, "find_all", lambda **k: PEOPLE)

    def ring(row, *, db=None):
        db._tables["notifications"].append({"id": f"n{len(db._tables['notifications'])}", "created_at": f"{TODAY.isoformat()}T01:00:00+00:00", **row})
        return row
    monkeypatch.setattr(job.notifications_repo, "create", ring)

    def assign(client="c", user="ravi", ends=3):
        rows = db._tables["user_client_assignments"]
        rows.append({"id": f"a{len(rows)}", "firm_id": FIRM, "user_id": user, "client_id": client, "ends_on": day(ends)})
        return rows[-1]
    return SimpleNamespace(db=db, assign=assign, bells=db._tables["notifications"], run=lambda n=0: job.run_for_firm(FIRM, today=TODAY + timedelta(days=n)))


def test_the_member_is_told_once_before_and_once_after(night):
    night.assign(ends=5)
    assert night.run()["members_told"] == 1 and night.run()["members_told"] == 0 and night.run(3)["members_told"] == 0
    assert night.bells[0]["user_id"] == "ravi" and night.bells[0]["client_id"] == "c" and "ends on 03 Jan 2027" in night.bells[0]["title"]
    assert night.run(6) == {"with_a_last_day_near": 1, "members_told": 1, "partners_told": 0} and night.run(7)["members_told"] == 0
    assert "has ended" in night.bells[1]["title"] and night.bells[1]["client_id"] is None, "the bell leaves out a client its reader cannot open"
    assert all(b["type"] == "assignment_ending" and b["firm_id"] == FIRM for b in night.bells) and len(night.bells) == 2


def test_a_last_day_that_is_moved_is_told_again(night):
    row = night.assign(ends=2)
    night.run()
    row["ends_on"] = day(4)
    assert night.run()["members_told"] == 1 and [b["metadata"]["ends_on"] for b in night.bells] == [day(2), day(4)]


def test_work_left_behind_is_told_to_each_partner_once_and_only_once_it_has_ended(night):
    night.assign(ends=1)
    night.db._tables["tasks"] += [
        {"id": "t1", "firm_id": FIRM, "client_id": "c", "assignee_id": "ravi", "assigned_to": None, "status": "todo", "deleted_at": None},
        {"id": "t2", "firm_id": FIRM, "client_id": "c", "assignee_id": None, "assigned_to": "ravi", "status": "in_progress", "deleted_at": None},
        {"id": "t3", "firm_id": FIRM, "client_id": "c", "assignee_id": "ravi", "assigned_to": None, "status": "completed", "deleted_at": None},
        {"id": "t4", "firm_id": FIRM, "client_id": "c", "assignee_id": "p1", "assigned_to": "ravi", "status": "todo", "deleted_at": None}]
    night.db._tables["compliance_records"] += [
        {"id": "r1", "firm_id": FIRM, "client_id": "c", "preparer_id": "ravi", "assigned_to": None, "status": "Upcoming", "deleted_at": None},
        {"id": "r2", "firm_id": FIRM, "client_id": "c", "preparer_id": "ravi", "assigned_to": None, "status": "Filed", "deleted_at": None}]
    assert night.run() == {"with_a_last_day_near": 1, "members_told": 1, "partners_told": 0}
    assert "2 open tasks and 1 open deadline" in night.bells[0]["body"]
    assert night.run(2)["partners_told"] == 2 and night.run(3)["partners_told"] == 0
    assert [b["user_id"] for b in night.bells[2:]] == ["p1", "p2"] and "Ravi" in night.bells[2]["title"] and night.bells[2]["client_id"] == "c"


@pytest.mark.parametrize("who", [{"user": "p1"}, {"user": "left"}, {"client": "gone"}, {"ends": 30}, {"ends": -8}, {"user": "another-firms"}])
def test_nobody_is_told_who_has_nothing_to_be_told(night, who):
    night.assign(**who)
    out = night.run()
    assert (out["members_told"], out["partners_told"], night.bells) == (0, 0, [])


def _team(night, ends, *members, team="t", client="c"):
    night.db._tables["staff_team_clients"].append({"id": f"tc-{team}-{client}", "firm_id": FIRM, "team_id": team, "client_id": client, "ends_on": day(ends) if ends is not None else None})
    night.db._tables["staff_team_members"] += [{"id": f"tm-{team}-{m}", "firm_id": FIRM, "team_id": team, "user_id": m} for m in members]


def test_a_client_a_team_has_until_a_day_is_told_to_each_of_its_members(night):
    _team(night, 3, "ravi", "p1", "left")
    assert night.run() == {"with_a_last_day_near": 3, "members_told": 1, "partners_told": 0} and night.bells[0]["user_id"] == "ravi"
    assert night.run(4)["members_told"] == 1 and "has ended" in night.bells[1]["title"] and night.run(5)["members_told"] == 0


@pytest.mark.parametrize("own, team, told", [(3, None, None), (3, 90, None), (None, 3, None), (2, 4, 4), (4, 2, 4), (-2, 3, 3), (-1, None, None)])
def test_what_is_told_is_when_the_client_ends_for_the_member_whichever_way_they_have_it(night, own, team, told):
    """`own` and `team` are the days left of the assignment and of the team's, None for no end; `told` the day named, or None where nothing is said."""
    row = night.assign(ends=own or 0)
    row["ends_on"] = day(own) if own is not None else None
    _team(night, team, "ravi")
    assert night.run()["members_told"] == (0 if told is None else 1)
    assert [b["metadata"]["ends_on"] for b in night.bells] == ([] if told is None else [day(told)])


def test_a_bell_that_cannot_ring_stops_nobody_elses(night, monkeypatch):
    night.assign(ends=1)
    night.db._tables["clients"].append({"id": "d", "firm_id": FIRM, "client_name": "Delta", "is_internal": False, "deleted_at": None})
    night.assign(client="d", ends=1)
    ring, asked = job.notifications_repo.create, []

    def first_fails(row, *, db=None):
        asked.append(row)
        if len(asked) == 1:
            raise RuntimeError("no bell")
        return ring(row, db=db)
    monkeypatch.setattr(job.notifications_repo, "create", first_fails)
    assert night.run()["members_told"] == 1 and len(night.bells) == 1 and night.run()["members_told"] == 1


def test_the_sweep_knows_the_job_and_its_kind_of_notice_is_the_databases():
    from jobs import scheduler
    assert "assignment_ends" in scheduler.KNOWN_JOBS
    sql = (API / "migrations" / "1000_an_assignment_can_have_a_last_day.sql").read_text(encoding="utf-8")
    assert f"'{term.ENDING_NOTIFICATION_TYPE}'" in sql
