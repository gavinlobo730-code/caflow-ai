"""The robot files the year's GSTR-9 by the GSTR-9 tab's steps, on its due date from the calendar (POST-A-648).

THE RULES UNDER TEST
    * an open GSTR-9 deadline whose due date has come is filed: the draft saved from the year's working (the server builds it; the
      robot sends no figure), marked validated and approved through the return store's status door, walked through and recorded as
      filed on its due date;
    * a year already recorded is not touched again, and one saved and approved is taken up from the walk-through;
    * a deadline still ahead, or one already settled, is left alone.
"""
from __future__ import annotations

from datetime import date

from scripts.robot_ca.gst import Gst


class _Api:
    def __init__(self, draft=None):
        self.draft = draft
        self.calls: list[tuple] = []
        self.doing = ""

    def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        return self.draft

    def post(self, path, body=None, **_):
        self.calls.append(("POST", path, body))
        if path.endswith("/save-working"):
            assert set(body) == {"client_id", "financial_year"}, "the robot sent figures for the server to store"
            return {"id": "g9-1", "status": "draft"}
        return {}

    def patch(self, path, body):
        self.calls.append(("PATCH", path, body))
        return {}


def _gst(api) -> Gst:
    g = Gst(api, say=lambda *_: None)
    g.client = "c-1"
    g.annual = [{"obligation_type": "GSTR9", "status": "Pending", "period_start": "2025-04-01", "due_date": "2026-12-31"}]
    return g


def test_on_its_due_date_the_draft_is_saved_approved_walked_through_and_recorded():
    api = _Api(draft=None)
    g = _gst(api)
    g.day(date(2026, 12, 30))
    assert api.calls == [], "a deadline still ahead is left alone"
    g.day(date(2026, 12, 31))
    steps = [(m, p) for m, p, _ in api.calls]
    assert steps == [
        ("GET", "/api/gst-workspace/gstr9"),
        ("POST", "/api/gst-workspace/gstr9/save-working"),
        ("PATCH", "/api/gst-workspace/gstr1/g9-1/status"),
        ("PATCH", "/api/gst-workspace/gstr1/g9-1/status"),
        ("POST", "/api/filing-demo/gstr9/preview"),
        ("POST", "/api/filing-demo/gstr9/record"),
    ]
    assert api.calls[1][2] == {"client_id": "c-1", "financial_year": "2025-26"}
    assert [b["status"] for m, p, b in api.calls if m == "PATCH"] == ["validated", "ca_approved"]
    assert api.calls[-1][2] == {"client_id": "c-1", "ref": {"return_id": "g9-1"}, "filed_date": "2026-12-31"}
    assert g.done["gstr9"] == 1 and g.annual[0]["status"] == "Filed"
    g.day(date(2027, 1, 1))
    assert len(api.calls) == 6, "a filed year is not filed again in the same night"


def test_a_recorded_year_is_skipped_and_an_approved_one_is_taken_up_from_the_walk_through():
    done = _Api(draft={"id": "g9-1", "status": "submitted"})
    _gst(done).day(date(2027, 1, 5))
    assert [(m, p) for m, p, _ in done.calls] == [("GET", "/api/gst-workspace/gstr9")]
    approved = _Api(draft={"id": "g9-2", "status": "ca_approved"})
    _gst(approved).day(date(2027, 1, 5))
    assert [(m, p) for m, p, _ in approved.calls] == [
        ("GET", "/api/gst-workspace/gstr9"), ("POST", "/api/filing-demo/gstr9/preview"), ("POST", "/api/filing-demo/gstr9/record")]
    assert approved.calls[-1][2]["ref"] == {"return_id": "g9-2"}


def test_a_settled_deadline_is_left_alone():
    api = _Api(draft=None)
    g = _gst(api)
    g.annual[0]["status"] = "Filed"
    g.day(date(2027, 1, 5))
    assert api.calls == []
