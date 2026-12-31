"""POST-A-589 (slice 1): one appraisal per member per financial year, a rating the Partner chooses, notes and the increment decided.

Held here: what cannot be saved is refused in words (a rating outside 1 to 5, an increment without its date or below nothing, over-
long notes); a second save for the same member and year replaces the first; a Partner reads the year's appraisals for everyone; a
member reads their own and nobody else's, with no id to substitute; the screen is told the increment does not change the payroll.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.practice import appraisal
from tests import stores

ITS_ROWS = {"users": [{"id": "u-asha", "firm_id": "f-1", "client_id": None}, {"id": "u-ravi", "firm_id": "f-1", "client_id": None}]}


@pytest.mark.parametrize("args,refused", [
    ((0, None, None, None), True), ((6, None, None, None), True), (("4", None, None, None), True), ((True, None, None, None), True),
    ((4, "x" * 4001, None, None), True), ((4, None, -1, date(2027, 4, 1)), True), ((4, None, 500000, None), True),
    ((4, None, None, date(2027, 4, 1)), True), ((5, "Led the audit season", 500000, date(2027, 4, 1)), False),
    ((3, None, None, None), False), ((1, "", 0, date(2027, 4, 1)), False),
])
def test_what_cannot_be_saved_is_refused_in_words(args, refused):
    assert (appraisal.problem(*args) is not None) is refused


def _client(role: str, uid: str):
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from main import app
    app.dependency_overrides[get_current_user] = lambda: {
        "id": uid, "user_id": uid, "firm_id": "f-1", "role": role, "email": f"{uid}@example.com"}
    return TestClient(app)


@pytest.fixture()
def clean():
    stores.TEAM_APPRAISALS.clear()
    yield
    from core.auth import get_current_user
    from main import app
    app.dependency_overrides.pop(get_current_user, None)
    stores.TEAM_APPRAISALS.clear()


def test_a_partner_records_and_replaces_and_reads_the_year(clean):
    p = _client("Partner", "u-partner")
    r = p.put("/api/team/appraisals/u-asha", params={"financial_year": "2026-27"},
              json={"rating": 4, "notes": "Steady", "increment_monthly_paise": 500000, "increment_effective_from": "2027-04-01"})
    assert r.status_code == 200, r.text
    r = p.put("/api/team/appraisals/u-asha", params={"financial_year": "2026-27"}, json={"rating": 5})
    assert r.status_code == 200, r.text
    p.put("/api/team/appraisals/u-ravi", params={"financial_year": "2026-27"}, json={"rating": 3})
    rows = p.get("/api/team/appraisals", params={"financial_year": "2026-27"}).json()["data"]
    by = {a["member_id"]: a for a in rows["appraisals"]}
    assert set(by) == {"u-asha", "u-ravi"} and by["u-asha"]["rating"] == 5 and by["u-asha"]["increment_monthly_paise"] is None
    assert "changes no salary by itself" in rows["payroll_note"]


def test_a_refusal_comes_back_in_words(clean):
    p = _client("Partner", "u-partner")
    r = p.put("/api/team/appraisals/u-asha", params={"financial_year": "2026-27"}, json={"rating": 4, "increment_monthly_paise": 1000})
    assert r.status_code == 422 and "both its monthly amount and the date" in r.text
    assert p.put("/api/team/appraisals/u-asha", params={"financial_year": "2026-28"}, json={"rating": 4}).status_code == 422


def test_a_member_reads_their_own_and_nobody_elses(clean):
    p = _client("Partner", "u-partner")
    p.put("/api/team/appraisals/u-asha", params={"financial_year": "2025-26"}, json={"rating": 3})
    p.put("/api/team/appraisals/u-asha", params={"financial_year": "2026-27"}, json={"rating": 4})
    p.put("/api/team/appraisals/u-ravi", params={"financial_year": "2026-27"}, json={"rating": 2})
    me = _client("Executive", "u-asha")
    rows = me.get("/api/team/appraisals/mine").json()["data"]["appraisals"]
    assert [(a["member_id"], a["financial_year"]) for a in rows] == [("u-asha", "2026-27"), ("u-asha", "2025-26")]
    assert me.get("/api/team/appraisals", params={"financial_year": "2026-27"}).status_code == 403
    assert me.put("/api/team/appraisals/u-asha", params={"financial_year": "2026-27"}, json={"rating": 5}).status_code == 403
