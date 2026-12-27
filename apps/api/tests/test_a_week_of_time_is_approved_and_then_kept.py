"""POST-B-325: a member sends their week of time in, an approver approves it or sends it back, and while it waits or is approved its time is kept.

THE FAULT. An hour could be changed or deleted at any time after it was recorded: nothing held that a week had been looked at and agreed.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

import routers.time_tracking as tt
import services.timesheet_service as svc
from core.permissions import PERMISSIONS
from domain.practice import timesheet as rules
from tests.e2e_harness import FakeDB

FIRM = "firm-001"
ANU, RAVI, MEERA, PARTNER = "u-anu", "u-ravi", "u-meera", "u-partner"
CLIENT, UNREACHED = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
MONDAY, NEXT = "2026-12-21", "2026-12-28"
PEOPLE = [{"id": ANU, "firm_id": FIRM, "full_name": "Anu", "role": "Executive"}, {"id": RAVI, "firm_id": FIRM, "full_name": "Ravi", "role": "Executive"},
          {"id": MEERA, "firm_id": FIRM, "full_name": "Meera", "role": "Manager"}, {"id": PARTNER, "firm_id": FIRM, "full_name": "Devika", "role": "Partner"},
          {"id": "u-gone", "firm_id": FIRM, "full_name": "Gone", "role": "Executive", "is_active": False}]


def _entry(eid, day="2026-12-22", user=ANU, minutes=60, **over):
    return {"id": eid, "firm_id": FIRM, "user_id": user, "client_id": CLIENT, "engagement_id": None, "task_id": None, "description": "Work", "started_at": f"{day}T04:30:00+00:00",
            "ended_at": f"{day}T05:30:00+00:00", "duration_minutes": minutes, "is_billable": True, "billable_rate_paise": 150000, "hourly_rate_paise": None,
            "billed_invoice_id": None, **over}


@pytest.fixture
def world(monkeypatch, dev_header_auth):
    from main import app
    db = FakeDB()
    for e in (_entry("e-1"), _entry("e-2", "2026-12-23", minutes=90, is_billable=False), _entry("e-3", "2026-12-24", billable_rate_paise=None),
              _entry("e-old", "2026-12-15"), _entry("e-ravi", user=RAVI, client_id=UNREACHED), _entry("e-other", firm_id="firm-002")):
        db.seed("time_entries", e)
    monkeypatch.setattr(svc.db_provider, "request_db_or_503", lambda _why: db)
    monkeypatch.setattr(svc.db_provider, "request_db_or_none", lambda: db)
    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: None)
    monkeypatch.setattr(svc.db_provider, "privileged_for", lambda d: d)
    import repositories.time_tracking_repository as repo
    monkeypatch.setattr(repo, "_get_db", lambda: db)
    monkeypatch.setattr(svc, "ist_today", lambda: date(2026, 12, 27))
    monkeypatch.setattr(svc.user_repo, "find_all", lambda firm_id=None, role=None, **k: [p for p in PEOPLE if role in (None, p["role"])])
    monkeypatch.setattr(svc, "effective_client_ids", lambda user: None if user["role"] == "Partner" else {CLIENT})
    monkeypatch.setattr(tt, "can_access_client", lambda user, client: True)
    monkeypatch.setattr(tt, "assert_client_access", lambda *a, **k: None)
    bells, audit = [], []
    monkeypatch.setattr(svc.notifications_repo, "create", lambda data, db=None: bells.append(data))
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: audit.append((a, k)))
    client = TestClient(app, raise_server_exceptions=False)

    def ask(verb, path, who=ANU, role="Executive", **body):
        r = client.request(verb, f"/api{path}", json=body or None, headers={"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": who})
        return r.status_code, (r.json().get("data") if r.status_code == 200 else r.json().get("detail"))
    return type("W", (), {"db": db, "ask": staticmethod(ask), "bells": bells, "audit": audit})


def _weeks(world):
    return {(w["user_id"], str(w["week_start"])): w for w in world.db.rows("timesheet_weeks")}


def _send(world, who=ANU, week=MONDAY):
    status, out = world.ask("POST", "/timesheets/mine/submit", who=who, week_start=week)
    assert status == 200, out
    return out


def _decide(world, decision, who=PARTNER, role="Partner", member=ANU, note=None, stamp=None):
    row = _weeks(world).get((member, MONDAY)) or {}
    return world.ask("POST", "/timesheets/team/decide", who=who, role=role, user_id=member, week_start=MONDAY, decision=decision, note=note,
                     submitted_at=stamp or row.get("submitted_at"))


# ── the week itself ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_week_is_monday_to_sunday_and_shows_what_was_recorded_on_each_indian_day(world):
    status, week = world.ask("GET", "/timesheets/mine?week=2026-12-24")
    assert status == 200 and (week["week_start"], week["week_end"], week["status_words"]) == (MONDAY, "2026-12-27", "Not sent")
    assert (week["minutes"], week["billable_minutes"], week["entries"], week["unpriced"]) == (210, 120, 3, 1)
    assert [d["minutes"] for d in week["days"]] == [0, 60, 90, 60, 0, 0, 0]
    # 18:30 UTC on Sunday the 20th is Monday the 21st in India, and 18:29 is not (the test database compares text, so the rule itself is asked).
    edge = [_entry("a", started_at="2026-12-20T18:30:00+00:00"), _entry("b", started_at="2026-12-20T18:29:00+00:00")]
    assert [d["minutes"] for d in rules.days(edge, date(2026, 12, 21))] == [60, 0, 0, 0, 0, 0, 0]
    assert week["can_submit"] and not week["kept"]
    assert world.ask("GET", "/timesheets/mine")[1]["week_start"] == MONDAY, "with no day asked for it is this week"


def test_a_week_that_has_not_begun_one_with_a_running_timer_and_a_day_that_is_not_a_monday_are_refused(world):
    assert world.ask("POST", "/timesheets/mine/submit", week_start=NEXT) == (409, "That week has not begun.")
    assert world.ask("POST", "/timesheets/mine/submit", week_start="2026-12-22")[0] == 422
    world.db.seed("time_entries", _entry("e-run", ended_at=None, duration_minutes=None))
    status, said = world.ask("POST", "/timesheets/mine/submit", week_start=MONDAY)
    assert status == 409 and "still running" in said
    assert _weeks(world) == {}


def test_a_person_sends_only_their_own_week(world):
    _send(world)
    assert set(_weeks(world)) == {(ANU, MONDAY)}
    assert world.ask("POST", "/timesheets/mine/submit", week_start=MONDAY) == (409, "This week is already waiting for approval.")


# ── what is kept ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
CHANGES = [("POST", "/time-entries", {"started_at": "2026-12-25T04:30:00+00:00", "ended_at": "2026-12-25T05:30:00+00:00"}),
           ("PATCH", "/time-entries/e-1", {"duration_minutes": 75}), ("PATCH", "/time-entries/e-1", {"description": "Other work"}),
           ("PATCH", "/time-entries/e-1", {"billable_rate_paise": 1}), ("PATCH", "/time-entries/e-old", {"started_at": "2026-12-22T04:30:00+00:00"}),
           ("POST", "/time-entries/start", {"description": "x"})]


@pytest.mark.parametrize("verb, path, body", CHANGES)
def test_a_week_that_waits_or_is_approved_keeps_its_time(world, monkeypatch, verb, path, body):
    monkeypatch.setattr(tt, "_now", lambda: "2026-12-26T06:00:00+00:00")
    before = [dict(r) for r in world.db.rows("time_entries")]
    _send(world)
    status, said = world.ask(verb, path, **body)
    assert status == 409 and said == rules.kept_sentence("submitted", own=True)
    assert _decide(world, "approve")[0] == 200
    status, said = world.ask(verb, path, **body)
    assert status == 409 and said == rules.kept_sentence("approved", own=True)
    assert world.db.rows("time_entries") == before


def test_an_approver_is_refused_the_same_and_told_what_to_do(world):
    _send(world)
    status, said = world.ask("DELETE", "/time-entries/e-1", who=PARTNER, role="Partner")
    assert status == 409 and said == rules.kept_sentence("submitted", own=False)


def test_an_hour_with_no_rate_can_still_be_given_one_and_only_that(world):
    _send(world)
    assert world.ask("PATCH", "/time-entries/e-3", billable_rate_paise=200000)[0] == 200
    assert world.ask("PATCH", "/time-entries/e-3", billable_rate_paise=1)[0] == 409, "it has one now, and it is kept with the rest"
    assert next(r for r in world.db.rows("time_entries") if r["id"] == "e-3")["billable_rate_paise"] == 200000


def test_time_in_another_week_and_another_persons_time_are_untouched(world):
    _send(world)
    assert world.ask("PATCH", "/time-entries/e-old", duration_minutes=30)[0] == 200
    assert world.ask("PATCH", "/time-entries/e-ravi", who=RAVI, duration_minutes=30)[0] == 200


def test_taking_a_week_back_opens_it_and_an_approved_one_is_the_approvers_to_send_back(world):
    _send(world)
    assert world.ask("POST", "/timesheets/mine/take-back", week_start=MONDAY)[1]["status"] == "open"
    assert world.ask("PATCH", "/time-entries/e-1", duration_minutes=75)[0] == 200
    _send(world)
    assert _decide(world, "approve")[0] == 200
    assert world.ask("POST", "/timesheets/mine/take-back", week_start=MONDAY) == (409, "This week is approved. Ask for it to be sent back.")


def test_time_on_an_invoice_keeps_its_length_whatever_its_week_says(world):
    world.db.seed("time_entries", _entry("e-billed", billed_invoice_id="inv-1"))
    for change in ({"duration_minutes": 10}, {"is_billable": False}, {"started_at": "2026-12-22T04:00:00+00:00"}):
        status, said = world.ask("PATCH", "/time-entries/e-billed", **change)
        assert status == 409 and "already on an invoice" in said


# ── the decision ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_approving_records_what_the_week_held_who_decided_and_tells_the_member(world):
    _send(world)
    assert _decide(world, "approve", who=MEERA, role="Manager")[0] == 200
    week = _weeks(world)[(ANU, MONDAY)]
    assert (week["status"], week["minutes"], week["billable_minutes"], week["decided_by"]) == ("approved", 210, 120, MEERA)
    assert [(b["user_id"], b["type"], b["title"]) for b in world.bells] == [(ANU, "timesheet", "Your timesheet is approved")]
    assert [a[0][3] for a in world.audit] == ["submit", "approve"]
    assert world.ask("GET", f"/timesheets/mine?week={MONDAY}")[1]["decided_by_name"] == "Meera"


def test_a_week_is_sent_back_with_a_reason_before_or_after_it_is_approved_and_is_open_again(world):
    _send(world)
    assert _decide(world, "return") == (409, "Say what is to be corrected, so the member knows.")
    assert _decide(world, "approve")[0] == 200
    assert _decide(world, "return", note="  Tuesday was leave ")[0] == 200
    week = _weeks(world)[(ANU, MONDAY)]
    assert (week["status"], week["note"], week["minutes"]) == ("returned", "Tuesday was leave", None)
    assert "Tuesday was leave" in world.bells[-1]["body"]
    assert world.ask("DELETE", "/time-entries/e-1", who=PARTNER, role="Partner")[0] == 200
    assert _send(world)["status"] == "submitted"
    assert _weeks(world)[(ANU, MONDAY)]["note"] is None


def test_nobody_approves_their_own_week_but_a_partner(world):
    world.db.seed("time_entries", _entry("e-m", user=MEERA))
    _send(world, who=MEERA)
    assert _decide(world, "approve", who=MEERA, role="Manager", member=MEERA) == (409, "Somebody else approves your own week.")
    world.db.seed("time_entries", _entry("e-p", user=PARTNER))
    _send(world, who=PARTNER)
    assert _decide(world, "approve", member=PARTNER)[0] == 200
    assert world.bells == [], "a Partner is not told of their own decision"


def test_a_week_with_time_for_a_client_the_approver_does_not_reach_is_somebody_elses_and_its_hours_are_not_shown(world):
    _send(world, who=RAVI)
    row = {m["user_id"]: m for m in world.ask("GET", f"/timesheets/team?week={MONDAY}", who=MEERA, role="Manager")[1]["members"]}[RAVI]
    assert (row["status"], row["minutes"], row["can_approve"]) == ("submitted", None, False) and "not assigned to" in row["why_not"]
    status, said = _decide(world, "approve", who=MEERA, role="Manager", member=RAVI)
    assert status == 409 and "not assigned to" in said
    assert _decide(world, "approve", member=RAVI)[0] == 200


def test_a_week_that_changed_after_it_was_opened_is_not_decided(world):
    _send(world)
    assert _decide(world, "approve", stamp="2026-12-27T00:00:00+00:00") == (409, svc.CHANGED)
    # The same instant in another spelling is the same week.
    stamp = _weeks(world)[(ANU, MONDAY)]["submitted_at"]
    assert _decide(world, "approve", stamp=stamp.replace("+00:00", "Z"))[0] == 200


def test_a_week_nobody_sent_is_not_there_and_an_executive_decides_nothing(world):
    assert _decide(world, "approve", stamp="2026-12-27T00:00:00Z")[0] == 404
    _send(world)
    assert _decide(world, "approve", who=RAVI, role="Executive")[0] == 403
    assert world.ask("GET", "/timesheets/team", who=RAVI)[0] == 403
    assert PERMISSIONS["time_entry"]["approve"] == PERMISSIONS["time_entry"]["report"]


def test_the_approvers_list_names_every_active_member_those_waiting_first_and_the_other_weeks_that_wait(world):
    _send(world)
    _send(world, week="2026-12-14")
    out = world.ask("GET", f"/timesheets/team?week={MONDAY}", who=PARTNER, role="Partner")[1]
    assert [(m["name"], m["status_words"]) for m in out["members"]] == [("Anu", "Waiting for approval"), ("Devika", "Not sent"), ("Meera", "Not sent"), ("Ravi", "Not sent")]
    assert out["members"][0]["minutes"] == 210 and out["members"][0]["can_approve"]
    assert out["waiting"] == [{"week_start": "2026-12-14", "count": 1}, {"week_start": MONDAY, "count": 1}] and out["waiting_more"] is False


def test_a_firm_that_sends_no_week_in_is_unchanged(world):
    for verb, path, body in CHANGES[:4]:
        assert world.ask(verb, path, **body)[0] == 200
