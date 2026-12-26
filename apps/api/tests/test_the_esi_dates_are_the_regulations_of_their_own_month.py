"""The ESI dates rest on the regulations in force for their own wage month, and Form 8B is on the calendar (POST-A-905; POST-A-747 before it).

THE TEXTS, in docs/compliance/sources/labour-codes/: the ESI (General) Regulations 1950 (India Code) and the Employees' State Insurance
(General) Regulations, 2026 (Gazette of India Extraordinary No. 690 of 21-11-2026, brought by the owner on 26-12-2026), which superseded
them "except as respects things done or omitted to be done before".

WHAT WAS WRONG
  * Every ESI date was put on regulation 31 of the 1950 text beside a sentence saying it was open whether that text still governed. It does
    not: from 21-11-2026 it is regulations 16 and 19 of the 2026 text. No payment date moves (fifteen days, both times).
  * The half-yearly return of regulation 26 was shown for October 2026 to March 2027, due 12 May 2027. That return is gone: a return is due
    every month, with 45 days after the half-year as the last day for any of them (15 May 2027).
  * A return in Form 8B is owed at least once in every month, nil included (regulation 38(3)), and no calendar had it.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain import compliance_engine as ce
from domain.payroll import handoff
from services import compliance_obligation_service as cos

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/labour-codes"
OLD, NEW = "ESI (General) Regulations 1950", "ESI (General) Regulations, 2026"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_2026_text_says_what_the_dates_rest_on():
    text = _flat("esi-general-regulations-2026-gazette-690-2026-11-21.txt")
    for said in ("in supersession of the Employees’ State Insurance (General) Regulation 1950",
                 "Except as respects things done or omitted to be done before such supersession",
                 "are payable, within fifteen days from the end of the month",
                 "within 45 days of the termination of the contribution period",
                 "within 15 days of the last day of the calendar month in which the contributions fall due",
                 "at least once in every month",
                 "where there is no such insured person, a nil return shall be furnished",
                 "for a period of five years from the date of last entry therein"):
        assert said in text, said
    assert "published 21-11-2026" in text


@pytest.mark.parametrize("year, month, due, regulations", [
    (2026, 4, "2026-05-15", OLD),
    (2026, 10, "2026-11-15", OLD),        # ended, and fell due, before the new text
    (2026, 11, "2026-12-15", NEW),        # the first month to end under it
    (2027, 3, "2027-04-15", NEW),
])
def test_a_months_esi_date_is_unmoved_and_names_its_own_regulations(year, month, due, regulations):
    (row,) = [d for d in ce.payroll_deposit_due_dates(year, month) if d["label"] == "ESI contribution"]
    assert row["due_date"].isoformat() == due and regulations in row["statute"]
    assert (OLD in row["statute"]) != (NEW in row["statute"])


def _panel(wage_month: str):
    return handoff.esic_obligation(wage_month=wage_month, contribution_period="2026-10", due_date="2026-12-15", employer_code=None,
                                   identity_gaps=[], file_totals={}, employee_share_paise=0, employer_share_paise=0, problems=[],
                                   filable=False, filename=None)


def test_the_hand_offs_esi_panel_says_what_falls_on_the_day_and_what_has_none():
    before, after = _panel("2026-10"), _panel("2026-11")
    assert before.due_note is None and OLD in before.statute
    assert after.due_note == ce.ESI_MONTH_NOTE and after.to_dict()["due_note"] == ce.ESI_MONTH_NOTE and NEW in after.statute
    assert "Form 8B" in ce.ESI_MONTH_NOTE and "is not prepared here" in ce.ESI_MONTH_NOTE


def test_the_half_yearly_return_ends_with_september_2026_and_the_months_returns_have_a_last_day():
    assert [(r["period_end"], r["due_date"]) for r in ce.esi_returns_of_contributions(2027)] == [
        (date(2026, 3, 31), date(2026, 5, 12)), (date(2026, 9, 30), date(2026, 11, 11)), (date(2027, 3, 31), date(2027, 5, 15))]
    old, same_old, new = ce.esi_returns_of_contributions(2027)
    assert old["note"] == same_old["note"] == ce.ESI_RETURN_STANDING and "reg. 26" in old["statute"]
    assert new["note"] == ce.ESI_MONTHLY_RETURNS_NOTE and "reg. 16" in new["statute"] and "last day" in new["label"]
    assert [r["due_date"] for r in ce.esi_returns_of_contributions(2028)] == [date(2027, 5, 15), date(2027, 11, 14), date(2028, 5, 15)]


def test_form_8b_is_owed_every_month_from_the_first_whole_one_and_shown_on_its_last_day():
    assert ce.esi_form_8b_due_date(2026, 11) is None and ce.esi_form_8b_due_date(2026, 12) == date(2026, 12, 31)
    assert [r["due_date"] for r in ce.esi_form_8b_returns(2027)] == [
        date(2026, 12, 31), date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]
    assert ce.esi_form_8b_returns(2026) == [] and len(ce.esi_form_8b_returns(2028)) == 12
    assert "do not say whether November owed one" in ce.ESI_FORM_8B_NOTE


def test_both_payroll_calendars_are_served_them_and_the_open_question_is_gone():
    import routers.compliance as rc
    app = FastAPI()
    app.include_router(rc.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1"}
    c = TestClient(app)
    month = c.get("/api/compliance/payroll-deposit-due-dates", params={"year": 2026, "month": 12}).json()["data"]
    year = c.get("/api/compliance/payroll-deposit-due-dates/fy", params={"financial_year": "2026-27"}).json()["data"]
    assert month["esi_returns"] == year["esi_returns"]
    assert [(r["kind"], r["due_date"]) for r in year["esi_returns"]] == [
        ("half_year", "2026-05-12"), ("half_year", "2026-11-11"), ("form_8b", "2026-12-31"), ("form_8b", "2027-01-31"),
        ("form_8b", "2027-02-28"), ("form_8b", "2027-03-31"), ("half_year", "2027-05-15")]
    assert not [g for g in month["gaps"] + year["gaps"] if "164(2)" in g or "not settled by the text" in g]


# ── the client's own calendar ─────────────────────────────────────────────────

FIRM, CLIENT = "FIRM-ESI", "CLI-ESI"


class _DB:
    """The two tables `in_esi_for` reads, filtered as PostgREST would. A table asked without its firm and client is a failure."""
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        outer = self

        class Q:
            def __init__(self):
                self.f = {}

            def select(self, *_a):
                return self

            def eq(self, k, v):
                self.f[k] = v
                return self

            def limit(self, _n):
                return self

            def execute(self):
                assert self.f.get("firm_id") == FIRM and self.f.get("client_id") == CLIENT, name
                rows = [r for r in outer.tables.get(name, []) if all(r.get(k) == v for k, v in self.f.items())]
                return type("R", (), {"data": rows})()
        return Q()


def _ask(monkeypatch, db, service="Payroll"):
    monkeypatch.setattr(cos, "_USE_MOCK", False)
    monkeypatch.setattr("core.db_provider.service_db", lambda: db)
    return cos.in_esi_for(service, CLIENT, FIRM)


_ROW = {"firm_id": FIRM, "client_id": CLIENT}


@pytest.mark.parametrize("tables, answer", [
    ({}, False),
    ({"client_statutory_identity": [{**_ROW, "esic_employer_code": " "}]}, False),
    ({"client_statutory_identity": [{**_ROW, "esic_employer_code": "31000123450000999"}]}, True),
    ({"payroll_employees": [{**_ROW, "id": "e", "is_active": True, "esi_applicable": True}]}, True),
    ({"payroll_employees": [{**_ROW, "id": "e", "is_active": False, "esi_applicable": True}]}, False),
    ({"payroll_employees": [{**_ROW, "id": "e", "is_active": True, "esi_applicable": False}]}, False),
])
def test_a_client_is_in_esi_by_its_code_or_by_an_active_employee_marked_for_it(monkeypatch, tables, answer):
    assert _ask(monkeypatch, _DB(**tables)) is answer
    assert _ask(monkeypatch, _DB(**tables), service="GST") is False


def test_a_read_that_fails_is_said_and_adds_no_date(monkeypatch):
    class Broken:
        def table(self, _n):
            raise RuntimeError("down")
    assert _ask(monkeypatch, Broken()) is None
    assert cos._esi_form_8b_obligations("2026-27", None) == ([], [cos.ESI_COVER_NOT_READ])


def test_a_payroll_engagement_of_a_client_in_esi_gets_a_row_for_each_month_and_one_outside_it_none(monkeypatch):
    for in_esi, rows in ((True, 4), (False, 0)):
        monkeypatch.setattr(cos, "in_esi_for", lambda *_a, _x=in_esi: _x)
        specs, _pt, said = cos._owed_under_an_engagement(FIRM, {"client_id": CLIENT, "service_type": "Payroll"}, "2026-27", None)
        mine = [s for s in specs if s["obligation_type"] == "ESI_FORM_8B"]
        assert len(mine) == rows and cos.ESI_COVER_NOT_READ not in said
    monkeypatch.setattr(cos, "in_esi_for", lambda *_a: True)
    specs, _pt, _said = cos._owed_under_an_engagement(FIRM, {"client_id": CLIENT, "service_type": "Payroll"}, "2026-27", None)
    first = next(s for s in specs if s["obligation_type"] == "ESI_FORM_8B")
    assert (first["period_label"], first["due_date"], first["compliance_type"]) == ("ESI Form 8B December 2026", "2026-12-31", "Payroll")
    monkeypatch.setattr(cos, "in_esi_for", lambda *_a: None)
    _specs, _pt, said = cos._owed_under_an_engagement(FIRM, {"client_id": CLIENT, "service_type": "Payroll"}, "2026-27", None)
    assert cos.ESI_COVER_NOT_READ in said


def test_form_8b_can_be_recorded_as_filed_within_its_own_month():
    """Regulation 38(3): at intervals the employer chooses, at least once in every month. A type held as a RETURN cannot be filed before
    its period ends, which would leave the last day alone."""
    assert "ESI_FORM_8B" not in cos.RETURN_OBLIGATION_TYPES
    from domain.compliance_record_service import NOT_REQUIRABLE_OBLIGATION_TYPES, REOPENABLE_OBLIGATION_TYPES
    assert "ESI_FORM_8B" in REOPENABLE_OBLIGATION_TYPES
    assert "ESI_FORM_8B" not in NOT_REQUIRABLE_OBLIGATION_TYPES, "a month with nobody to report owes a nil return, not nothing"


def test_the_robot_closes_its_companys_form_8b_within_the_month_and_says_nothing_was_filed():
    """The demo company's calendar must not go overdue every month on a nil return nobody records (and nothing before December 2026)."""
    from scripts.robot_ca.payroll import Payroll

    class Api:
        doing, posts, reads = "", [], 0

        def get(self, _path, _params):
            Api.reads += 1
            return {"obligations": [
                {"id": "epf", "obligation_type": "EPF_DEPOSIT", "period_start": "2026-12-01", "status": "Not Started"},
                {"id": "8b-dec", "obligation_type": "ESI_FORM_8B", "period_start": "2026-12-01", "status": "Not Started"},
                {"id": "8b-jan", "obligation_type": "ESI_FORM_8B", "period_start": "2027-01-01", "status": "Filed"}]}

        def post(self, path, body):
            Api.posts.append((path, body))

    robot = Payroll.__new__(Payroll)
    robot.api, robot.client = Api(), "C"
    for d in (date(2026, 11, 30), date(2026, 12, 31), date(2027, 1, 29)):
        robot.form_8b(d)
    assert Api.reads == 2, "November owes none, so nothing is even read"
    assert Api.posts == [("/api/compliance/obligations/8b-dec/mark-filed",
                          {"acknowledgement_no": "SIM-NOT-FILED-ESI8B-2026-12", "filed_date": "2026-12-31"})]
