"""POST-B-325 (slice 1): an engagement holds an hour and a fee budget and the level it alerts at, and how much of each is used is
worked out from its time entries on every read.

The rules held here: hours used are the entries' minutes; fee used is each entry valued at its own rate by the one valuation, an
entry with no rate counted and said, never valued at 0; a share is in basis points; 10 budgeted hours with 9 logged at an 80%
alert is reached; over 100% is over budget; no budget says so; a budget that cannot be saved is refused in words; the routes ask
the caller's scope and the list route is not read as an engagement id.
"""
from __future__ import annotations

import pytest

from domain.practice import engagement_budget as eb
from tests import stores

ITS_CLIENTS = {"f-1": ["c-1"]}


def entry(minutes, rate=None):
    return {"duration_minutes": minutes, "billable_rate_paise": rate}


def test_ten_budgeted_hours_with_nine_logged_reach_an_eighty_percent_alert():
    out = eb.burn({"budget_minutes": 600, "budget_alert_percent": 80}, [entry(300, 200000), entry(240, 200000)])
    assert (out["used_minutes"], out["hours_used_bps"], out["alert_reached"], out["over_budget"]) == (540, 9000, True, False)
    assert out["sentence"].startswith("At or past 80%")


def test_below_the_level_is_within_budget_and_past_a_hundred_is_over():
    assert eb.burn({"budget_minutes": 600, "budget_alert_percent": 80}, [entry(300)])["sentence"] == "Within budget."
    over = eb.burn({"budget_minutes": 600, "budget_alert_percent": 80}, [entry(700)])
    assert over["over_budget"] and over["sentence"] == "Over budget."


def test_the_fee_used_values_each_entry_at_its_own_rate_and_says_an_unpriced_one():
    # 90 minutes at Rs 2,000 an hour is Rs 3,000; 30 minutes at Rs 1,500 is Rs 750; one entry has no rate.
    out = eb.burn({"budget_fee_paise": 500000, "budget_alert_percent": 75},
                  [entry(90, 200000), entry(30, 150000), entry(60, None)])
    assert (out["used_fee_paise"], out["unpriced_entries"], out["fee_used_bps"]) == (375000, 1, 7500)
    assert out["alert_reached"] and "1 time entry has no rate" in out["sentence"]


def test_no_budget_says_so_and_alerts_at_nothing():
    out = eb.burn({}, [entry(600, 100000)])
    assert (out["hours_used_bps"], out["fee_used_bps"], out["alert_reached"]) == (None, None, False)
    assert out["sentence"] == "No budget is set for this engagement."


@pytest.mark.parametrize("args,problem", [
    ((0, None, None), True), ((None, -5, None), True), ((600, None, 0), True), ((600, None, 101), True),
    ((None, None, 80), True), ((600, None, 80), False), ((None, 500000, None), False), ((None, None, None), False),
])
def test_a_budget_that_cannot_be_saved_is_refused_in_words(args, problem):
    assert (eb.budget_problem(*args) is not None) is problem


@pytest.fixture()
def partner():
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from main import app
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "u-1", "user_id": "u-1", "firm_id": "f-1", "role": "Partner", "email": "p@example.com"}
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)


def test_the_list_route_is_its_own_and_not_read_as_an_engagement_id(partner):
    r = partner.get("/api/engagements/budgets")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert isinstance(data["budgets"], list) and data["total"] == len(data["budgets"])


def test_a_refused_budget_is_said_in_words_through_the_route(partner, monkeypatch):
    import routers.engagements as er
    import repositories.engagement_repository as rep
    row = {"id": "e-1", "firm_id": "f-1", "client_id": "c-1", "service_type": "GST", "status": "Active"}

    class _Repo:
        def find_by_id(self, eid, *, firm_id):
            return row if eid == "e-1" else None

        def find_all(self, **k):
            return [row]
    monkeypatch.setattr(er, "engagement_repo", _Repo())
    monkeypatch.setattr(rep, "engagement_repo", _Repo())
    eid = "e-1"
    bad = partner.put(f"/api/engagements/{eid}/budget", json={"budget_alert_percent": 80})
    assert bad.status_code == 422 and "needs an hour or a fee budget" in bad.text
    stores.CURRENT.seed("fee_engagements", dict(row))
    ok = partner.put(f"/api/engagements/{eid}/budget", json={"budget_minutes": 600, "budget_alert_percent": 80})
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["budget_minutes"] == 600


def test_an_entry_whose_minutes_cannot_be_read_is_counted_and_said_never_read_as_none():
    """A stored duration that is not a whole number of minutes is not 0: the hours used become a floor and the sentence says so."""
    from domain.practice.engagement_budget import burn

    out = burn({"budget_minutes": 600, "budget_fee_paise": None, "budget_alert_percent": None},
               [{"duration_minutes": 120, "billable_rate_paise": None}, {"duration_minutes": "two hours", "billable_rate_paise": None}])
    assert out["used_minutes"] == 120
    assert out["unreadable_minutes_entries"] == 1
    assert "at least this and may be more" in out["sentence"]


# ── the bell (POST-B-325, 27-12-2026) ────────────────────────────────────────
@pytest.fixture
def ringing(monkeypatch):
    from tests.e2e_harness import FakeDB
    from services import engagement_budget_service as svc
    db = FakeDB()
    db.seed("fee_engagements", {"id": "E1", "firm_id": "F1", "client_id": "C1", "service_type": "tax_audit", "budget_minutes": 600, "budget_fee_paise": None, "budget_alert_percent": 80})
    db.seed("fee_engagements", {"id": "E2", "firm_id": "F1", "client_id": "C1", "service_type": "gst", "budget_minutes": None, "budget_fee_paise": None, "budget_alert_percent": None})
    db.seed("clients", {"id": "C1", "firm_id": "F1", "client_name": "Demo Fabrication Works"})
    monkeypatch.setattr(svc.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(svc.user_repo, "find_all", lambda firm_id=None, role=None: [{"id": "P1", "role": "Partner"}, {"id": "P2", "role": "Partner", "is_active": False}])
    rung: list = []
    monkeypatch.setattr(svc.notifications_repo, "create", lambda data, db=None: rung.append(data))

    def logs(entry_id, minutes, before=None, engagement="E1"):
        row = {"id": entry_id, "firm_id": "F1", "client_id": "C1", "engagement_id": engagement, "duration_minutes": minutes, "billable_rate_paise": 150000}
        old = next((r for r in db.rows("time_entries") if r["id"] == entry_id), None)
        was = dict(old) if old else before
        if old:
            old.update(row)
        else:
            db.seed("time_entries", row)
        return svc.tell_when_a_budget_is_reached("F1", was, row)
    return type("R", (), {"logs": staticmethod(logs), "rung": rung, "svc": svc, "monkeypatch": monkeypatch})


def test_a_bell_rings_once_at_the_level_and_once_past_the_budget(ringing):
    assert [ringing.logs("a", 400), ringing.logs("b", 100), ringing.logs("c", 50), ringing.logs("d", 60), ringing.logs("e", 30)] == [0, 1, 0, 1, 0]
    assert [(n["user_id"], n["type"], n["severity"], n["title"]) for n in ringing.rung] == [
        ("P1", "engagement_budget", "medium", "Demo Fabrication Works: budget level reached"), ("P1", "engagement_budget", "high", "Demo Fabrication Works: over budget")]
    assert ringing.rung[0]["body"] == "Tax audit. At or past 80% of the budget. Used: 83% of its hours."


def test_a_timer_that_stops_and_an_entry_made_longer_count_for_what_they_add(ringing):
    ringing.logs("a", 400)
    # A timer is recorded with no minutes when it starts and is given them when it stops.
    assert ringing.logs("b", None) == 0
    assert ringing.logs("b", 90) == 1
    assert ringing.logs("b", 95) == 0, "it was already past the level"
    assert ringing.logs("b", 210) == 1, "made longer, past the budget"


def test_an_entry_made_shorter_or_an_engagement_with_no_budget_rings_nothing(ringing):
    ringing.logs("a", 590)
    ringing.rung.clear()
    assert ringing.logs("a", 500) == 0
    assert ringing.logs("z", 9000, engagement="E2") == 0 and ringing.logs("y", 9000, engagement=None) == 0
    assert ringing.rung == []


def test_a_bell_that_cannot_ring_does_not_undo_the_time(ringing):
    def down(*_a, **_k):
        raise RuntimeError("the notices table is away")
    ringing.monkeypatch.setattr(ringing.svc.notifications_repo, "create", down)
    assert ringing.logs("a", 600) == 0
