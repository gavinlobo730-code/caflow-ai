"""Form XXIII, the one return the four labour codes ask for in a year (POST-C-143, read 27-12-2026).

WHAT THE TEXTS SAY. Rule 53(5)(a) of the Social Security (Central) Rules, 2026: an employer under Chapters V and VI of the Code uploads a unified
annual return by the last day of February for the preceding year. The rules bind only an establishment whose appropriate Government is the Central
one, which for an ordinary business is one with branches in more than one State (section 2(3)(a)); the Ministry's own FAQ says the State's rules apply
to the rest, and none is held. So the row is made where the client's records show ten or more staff and more than one State, it says why, and it can
be recorded as not required.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain import compliance_engine as ce
from services import compliance_obligation_service as cos

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def test_the_texts_say_when_it_is_due_and_whose_rules_they_are():
    rules = _text("social-security-central-rules-gsr-344e-2026-05-08.txt")
    assert "The employer to which the provisions of Chapter V and Chapter VI of the Code apply, on or before the 28th or 29th day of February in each year" in rules
    assert "in respect of the preceding year" in rules and "ENDING 31 December" in rules
    code = _text("code-on-social-security-2020.txt")
    assert "an establishment having departments or branches in more than one State, as the case may be, the Central Government" in code
    assert "in relation to any other establishment, the State Government" in code
    faq = _text("mole-additional-faqs-on-labour-codes-2026-03-16.txt")
    assert "where State Government is Appropriate Government" in faq


def test_the_first_is_for_2026_and_a_leap_february_is_the_29th():
    first = ce.labour_annual_return(2027)
    assert (first["period_start"], first["period_end"], first["due_date"]) == (date(2026, 1, 1), date(2026, 12, 31), date(2027, 2, 28))
    assert ce.labour_annual_return(2028)["due_date"] == date(2028, 2, 29)
    assert ce.labour_annual_return(2026) is None, "the rules began on 8 May 2026, so nothing is said of the year 2025"


class _Db:
    def __init__(self, staff):
        self.staff = staff

    def table(self, _name):
        return self


@pytest.fixture
def client(monkeypatch):
    def _with(states, gstins=(), broken=False):
        staff = [{"id": str(i), "pt_state": s} for i, s in enumerate(states)]
        from core import db_provider
        from services import client_gst_registration_service as regs
        monkeypatch.setattr(cos, "_USE_MOCK", False)
        monkeypatch.setattr(db_provider, "service_db", lambda: _Db(staff))

        def _read(_q, **_k):
            if broken:
                raise RuntimeError("unread")
            return staff
        monkeypatch.setattr(cos, "fetch_all", _read)
        monkeypatch.setattr(regs, "held", lambda *_a: [type("R", (), {"gstin": g})() for g in gstins])
        return cos._labour_annual_return_obligation("2026-27", cos.labour_annual_return_for("Payroll", "c1", "f1"))
    return _with


def test_ten_staff_in_two_states_get_the_row_and_the_reason(client):
    specs, said = client(["MH"] * 6 + ["KA"] * 4)
    assert [(s["obligation_type"], s["period_start"], s["period_end"], s["due_date"]) for s in specs] == [
        ("LABOUR_ANNUAL_RETURN", "2026-01-01", "2026-12-31", "2027-02-28")]
    assert "10 staff" in said[0] and "Karnataka and Maharashtra" in said[0] and "28 Feb 2027" in said[0] and "not required" in said[0]


def test_registrations_in_two_states_say_it_too(client):
    specs, said = client(["MH"] * 10, gstins=("27AAAAA0000A1Z5", "29AAAAA0000A1Z1"))
    assert len(specs) == 1 and "registered for GST in 2 States" in said[0]


@pytest.mark.parametrize("states, gstins", [(["MH"] * 10, ("27AAAAA0000A1Z5",)), (["MH"] * 5 + ["KA"] * 4, ()), ([""] * 12, ())])
def test_one_state_or_fewer_than_ten_staff_get_nothing(client, states, gstins):
    assert client(states, gstins) == ([], [])


def test_a_record_that_cannot_be_read_is_said_and_not_taken_for_no(client):
    assert client(["MH"] * 10, broken=True) == ([], [cos.LABOUR_RETURN_NOT_READ])


def test_only_a_payroll_engagement_is_asked():
    assert cos.labour_annual_return_for("GST", "c1", "f1") == (0, "")


def test_it_is_a_return_of_a_year_that_has_ended_and_may_be_recorded_as_not_required():
    from domain.compliance_record_service import NOT_REQUIRABLE_OBLIGATION_TYPES, REOPENABLE_OBLIGATION_TYPES
    assert "LABOUR_ANNUAL_RETURN" in cos.RETURN_OBLIGATION_TYPES
    assert "LABOUR_ANNUAL_RETURN" in NOT_REQUIRABLE_OBLIGATION_TYPES & REOPENABLE_OBLIGATION_TYPES
