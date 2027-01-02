"""Professional tax dates reach the calendar for the states whose own text has been read, and for no other (POST-A-883, POST-B-152).

The owner decided on 01-12-2026: built-in dates, one state at a time, each after its notification is read; no date a firm types. Until
26-12-2026 no professional tax date was on any calendar. Read 25-12-2026: Maharashtra's rule 11(3) as amended on 28-02-2026 (a Marathi
PDF read from its page images), Karnataka's sections 6 and 6A, West Bengal's rule 12 with the Department's own page.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.payroll as pr
from tests import seams
import services.compliance_obligation_service as ob
from domain import compliance_engine as ce
from domain.compliance_names import OBLIGATION_NAMES
from domain.payroll import handoff
from domain.payroll.professional_tax import LEVYING_STATES, MODELLED_STATES
from models.payroll import PTRegistrationIn
from repositories.compliance_records_repository import compliance_records_repo
from tests import stores

ITS_CLIENTS = {"f1": ["c1"]}

FY = "2026-27"
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-professional-tax"
USER = {"id": "u1", "auth_user_id": "a1", "firm_id": "f1", "role": "Partner", "email": "p@f.in"}


def _text(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def _due(state, fy_end, how_often=None, kind=None):
    return [r["due_date"] for r in ce.professional_tax_dates(state, fy_end, how_often) if kind in (None, r["kind"])]


# ── the texts, and the dates they give ────────────────────────────────────────

def test_karnataka_is_twenty_days_from_the_month_and_sixty_from_the_year():
    act = _text("karnataka-pt-act-1976-as-amended-to-act-22-of-2026.txt")
    assert "furnish to the assessing authority within twenty days of the expiry of a month, a statement" in act
    assert "furnish to the assessing authority within sixty days of the expiry of the year, a return" in act
    monthly = _due("KA", 2027, kind=ce.PT_MONTHLY)
    assert len(monthly) == 12 and monthly[0] == date(2026, 5, 20) and monthly[-1] == date(2027, 4, 20)
    assert {d.day for d in monthly} == {20}
    assert _due("KA", 2027, kind=ce.PT_YEARLY) == [date(2027, 5, 30)], "31 March and sixty days"


def test_west_bengal_is_twenty_one_days_from_the_month_and_a_month_from_the_year():
    rules, page = _text("west-bengal-pt-rules-1979-department-copy-2008.txt"), _text("west-bengal-department-faq-2026-12-25.txt")
    assert "within twenty-one days from the expiry of each month" in rules
    assert "annually in Form III within one month from the date immediately following the date of expiry of such year" in rules
    assert "pay tax within 21st of the next month and file return within 30th April" in page
    monthly = _due("WB", 2027, kind=ce.PT_MONTHLY)
    assert len(monthly) == 12 and {d.day for d in monthly} == {21} and monthly[-1] == date(2027, 4, 21)
    assert _due("WB", 2027, kind=ce.PT_YEARLY) == [date(2027, 4, 30)]


def test_maharashtra_is_the_15th_from_march_2026_and_the_last_day_before():
    rules = _text("maharashtra-pt-rules-1975-india-code.txt")
    assert "was less than Rs. 1,00,000] shall furnish an annual return on or before the 31st of March" in rules
    assert "was Rs. 1,00,000 or more] shall furnish a monthly return on or before the last date of the month" in rules
    assert "month of March of the immediately preceding year and the eleven months from April to February" in rules
    assert _due("MH", 2027, ce.PT_YEARLY) == [date(2027, 3, 15)] and _due("MH", 2025, ce.PT_YEARLY) == [date(2025, 3, 31)]
    assert _due("MH", 2026, ce.PT_YEARLY) == [date(2026, 3, 15)], "the amendment of 28-02-2026 came before that return was due"
    year = ce.professional_tax_dates("MH", 2027, ce.PT_MONTHLY)
    assert len(year) == 12 and {r["due_date"].day for r in year} == {15}
    # The rule's own illustration: April's salary is in the return for May.
    april = next(r for r in year if r["period_start"] == date(2026, 4, 1))
    assert april["due_date"] == date(2026, 5, 15)
    assert (year[0]["period_start"], year[-1]["period_end"]) == (date(2026, 3, 1), date(2027, 2, 28)), "March to February"
    assert _due("MH", 2026, ce.PT_MONTHLY)[-3:] == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 15)]


def test_no_date_is_given_where_none_is_known():
    assert ce.professional_tax_dates("MH", 2027) == [], "how often it files is not said"
    assert ce.professional_tax_dates("GJ", 2027) == [] and ce.professional_tax_dates("TN", 2027) == []
    assert ce.professional_tax_dates("MH", 2019, ce.PT_YEARLY) == []
    for code in ce.PT_DATED_STATES:
        assert code in MODELLED_STATES, "a state with dates and no rates would date a deduction the payroll cannot make"
        assert LEVYING_STATES[code] == ce.PT_DATED_STATES[code]


# ── the calendar ──────────────────────────────────────────────────────────────

def test_every_dated_row_has_a_key_a_name_and_its_own_state():
    want = {(s, r["kind"]) for s in ce.PT_DATED_STATES for how in (ce.PT_MONTHLY, ce.PT_QUARTERLY, ce.PT_YEARLY) for r in ce.professional_tax_dates(s, 2027, how)}
    assert set(ob.PT_OBLIGATION_TYPES) == want and len(set(ob.PT_OBLIGATION_TYPES.values())) == len(want)
    for (state, _kind), key in ob.PT_OBLIGATION_TYPES.items():
        assert key.startswith(f"PT_{state}_") and ce.PT_DATED_STATES[state] in OBLIGATION_NAMES[key]


def test_a_client_with_staff_in_two_states_gets_both_for_the_same_month():
    specs, gaps = ob._professional_tax_obligations(FY, [ob.PtState("KA"), ob.PtState("MH", ce.PT_MONTHLY, FY)])
    june = {s["obligation_type"]: s["due_date"] for s in specs if s["period_start"] == "2026-06-01"}
    assert june == {"PT_KA_DEPOSIT": "2026-07-20", "PT_MH_DEPOSIT": "2026-07-15"} and gaps == []
    assert next(s for s in specs if s["obligation_type"] == "PT_MH_DEPOSIT")["period_label"] == \
        "Professional tax Maharashtra, tax and return March 2026"
    assert next(s for s in specs if s["obligation_type"] == "PT_KA_RETURN")["period_label"] == \
        "Professional tax Karnataka, yearly return FY 2026-27"


@pytest.mark.parametrize("state, says", [
    (ob.PtState("MH"), "whether this client files there monthly or yearly."),
    (ob.PtState("MH", ce.PT_YEARLY, "2025-26"), "What is recorded is for FY 2025-26, and it is asked again each year."),
])
def test_maharashtra_waits_until_somebody_says_how_often_for_this_year(state, says):
    specs, gaps = ob._professional_tax_obligations(FY, [state])
    assert specs == [] and len(gaps) == 1 and says in gaps[0] and "FY 2026-27" in gaps[0]


def test_a_state_not_read_is_named_and_a_state_that_levies_none_is_not():
    specs, gaps = ob._professional_tax_obligations(FY, [ob.PtState("DL"), ob.PtState("BR"), ob.PtState("TN")])
    assert specs == [] and len(gaps) == 1
    assert "Professional tax for Bihar and Tamil Nadu has no date here" in gaps[0] and "Delhi" not in gaps[0]
    assert ob._professional_tax_obligations(FY, []) == ([], [])
    assert ob._professional_tax_obligations(FY, None) == ([], [ob.PT_NOT_READ]), "an unreadable registration is not 'none owed'"


def test_west_bengal_says_what_its_older_rules_ask():
    rules = _text("west-bengal-pt-rules-1979-department-copy-2008.txt")
    assert "shall furnish return quarterly in Form III" in rules and "for an amount not exceeding thirty thousand rupees" in rules
    _specs, gaps = ob._professional_tax_obligations(FY, [ob.PtState("WB")])
    assert gaps == [ob.PT_WEST_BENGAL_NOTE] and "Rs 30,000" in gaps[0]


class _Rows:
    def __init__(self, rows):
        self.rows, self.filters = rows, []

    def select(self, *_a, **_k):
        return self

    def eq(self, col, value):
        self.filters.append((col, value))
        return self

    def execute(self):
        return type("R", (), {"data": [r for r in self.rows if all(r.get(c) == v for c, v in self.filters)]})()


def test_the_states_come_from_the_registrations_and_the_staff_of_this_client_only(monkeypatch):
    mine = {"firm_id": "f1", "client_id": "c1"}
    tables = {
        "payroll_employees": [{**mine, "id": "1", "pt_state": "ka", "is_active": True, "pt_applicable": True},
                              {**mine, "id": "2", "pt_state": "WB", "is_active": False, "pt_applicable": True},
                              {**mine, "id": "3", "pt_state": "GJ", "is_active": True, "pt_applicable": False},
                              {"firm_id": "f1", "client_id": "c2", "id": "4", "pt_state": "OD", "is_active": True, "pt_applicable": True}],
        "client_pt_registrations": [
            {**mine, "state": "MH", "ptrc_number": "27P", "return_frequency": "annual", "return_frequency_fy": FY},
            {**mine, "state": "TN", "ptrc_number": None},                   # an enrolment of its own, and no staff there
            {"firm_id": "f2", "client_id": "c1", "state": "AS", "ptrc_number": "x"}],
    }
    from core import db_provider
    monkeypatch.setattr(db_provider, "service_db", lambda: type("D", (), {"table": lambda self, t: _Rows(tables[t])})())
    assert ob.professional_tax_states_for("Payroll", "c1", "f1") == [ob.PtState("KA"), ob.PtState("MH", "annual", FY)]
    assert ob.professional_tax_states_for("GST Returns", "c1", "f1") == [], "only a payroll engagement brings them"
    monkeypatch.setattr(db_provider, "service_db", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    assert ob.professional_tax_states_for("Payroll", "c1", "f1") is None


def _generate(monkeypatch, states, client="pt-client"):
    monkeypatch.setattr(ob, "professional_tax_states_for", lambda *_a: states)
    return ob.generate_for_engagement("f1", {"id": "e-pt", "client_id": client, "service_type": "Payroll"}, FY)


def _pt_rows(client):
    return {(r["obligation_type"], str(r["period_start"])[:10]): r for r in compliance_records_repo.find_all(firm_id="f1", client_id=client)
            if str(r.get("obligation_type") or "").startswith("PT_")}


def test_a_client_said_to_file_yearly_after_monthly_keeps_only_the_rows_it_owes_and_the_ones_already_worked(monkeypatch):
    client = "pt-switch"
    _generate(monkeypatch, [ob.PtState("MH", ce.PT_MONTHLY, FY)], client)
    rows = _pt_rows(client)
    assert len(rows) == 12
    done = rows[("PT_MH_DEPOSIT", "2026-04-01")]
    compliance_records_repo.update(done["id"], {"status": "Filed"}, firm_id="f1", client_id=client)

    out = _generate(monkeypatch, [ob.PtState("MH", ce.PT_YEARLY, FY)], client)
    assert set(_pt_rows(client)) == {("PT_MH_DEPOSIT", "2026-04-01"), ("PT_MH_YEARLY_DEPOSIT", "2026-03-01")}
    assert any("is Filed and was left on the calendar" in g for g in out["statutory_gaps"])

    # Next year's answer replaces this one on the registration. It must not take this year's dates off the calendar.
    _generate(monkeypatch, [ob.PtState("MH", ce.PT_MONTHLY, "2027-28")], client)
    assert ("PT_MH_YEARLY_DEPOSIT", "2026-03-01") in _pt_rows(client)
    again = _generate(monkeypatch, [ob.PtState("MH", ce.PT_YEARLY, FY)], client)
    assert again["generated"] == 0, "a second run adds nothing"


# ── the question on the registration ──────────────────────────────────────────

@pytest.fixture
def mock_mode(monkeypatch):
    seams.put(monkeypatch, "payroll", "assert_payroll_enabled", lambda *_a, **_k: None)
    stores.CLIENT_PT_REGISTRATIONS.clear()
    yield
    stores.CLIENT_PT_REGISTRATIONS.clear()


def test_the_answer_and_its_year_are_recorded_together_and_cleared_together(mock_mode, monkeypatch):
    asked = []
    monkeypatch.setattr(ob, "generate_due", lambda firm, **k: asked.append(k) or {"generated": 1})
    out = pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="MH", return_frequency="annual", return_frequency_fy=FY), USER)
    assert out["data"]["calendar"] == "Saved. 1 due date(s) for FY 2026-27 were added to the compliance calendar."
    assert asked == [{"client_id": "c1", "financial_year": FY, "actor": USER}]
    read = pr.get_statutory_identity(client_id="c1", current_user=USER)["data"]
    assert (read["pt_registrations"][0]["return_frequency"], read["pt_registrations"][0]["return_frequency_fy"]) == ("annual", FY)
    asks = {a["state"]: a for a in read["pt_filing_frequency"]["asks"]}
    assert sorted(asks) == ["GJ", "MH"] and "Rs 1,00,000 or more" in asks["MH"]["note"] and [c["value"] for c in asks["GJ"]["choices"]] == ["monthly", "quarterly"]
    out = pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="MH", return_frequency=None, return_frequency_fy=None), USER)
    assert out["data"]["return_frequency"] is None and out["data"]["calendar"] is None and len(asked) == 1
    for bad in ({"return_frequency": "annual"}, {"return_frequency": "weekly", "return_frequency_fy": FY},
                {"return_frequency": "annual", "return_frequency_fy": "2026-28"}):
        with pytest.raises(ValidationError):
            PTRegistrationIn(client_id="c1", state="MH", **bad)


def test_a_number_saved_alone_leaves_the_answer_as_it_was(mock_mode, monkeypatch):
    monkeypatch.setattr(ob, "generate_due", lambda *_a, **_k: {"generated": 0})
    pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="MH", return_frequency="monthly", return_frequency_fy=FY), USER)
    out = pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="MH", ptrc_number="27123456789P"), USER)["data"]
    assert (out["return_frequency"], out["ptrc_number"]) == ("monthly", "27123456789P")


def test_no_other_state_is_asked(mock_mode):
    with pytest.raises(HTTPException) as refused:
        pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="KA", return_frequency="annual", return_frequency_fy=FY), USER)
    assert refused.value.status_code == 422 and "Gujarat and Maharashtra only" in refused.value.detail
    with pytest.raises(HTTPException) as refused:
        pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="MH", return_frequency="quarterly", return_frequency_fy=FY), USER)
    assert refused.value.detail == "In Maharashtra an employer files monthly or yearly."


def test_a_calendar_that_cannot_be_written_does_not_lose_the_answer(mock_mode, monkeypatch):
    monkeypatch.setattr(ob, "generate_due", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down")))
    out = pr.put_pt_registration(PTRegistrationIn(client_id="c1", state="MH", return_frequency="annual", return_frequency_fy=FY), USER)
    assert out["success"] and "could not be added" in out["data"]["calendar"]
    assert stores.CLIENT_PT_REGISTRATIONS[("f1", "c1", "MH")]["return_frequency"] == "annual"


# ── the hand-off panel ────────────────────────────────────────────────────────

def _panel(state, month="2026-08", **registration):
    return handoff.professional_tax_obligations(wage_month=month, by_state={state: 20_000}, headcount_by_state={state: 1},
                                                registrations=[{"state": state, "ptrc_number": "1", **registration}])[0]


def test_the_hand_off_gives_the_states_own_day():
    ka = _panel("KA")
    assert (ka.due_date, ka.title, ka.authority) == ("2026-09-20", "Professional tax — Karnataka", "Karnataka commercial tax department")
    assert ka.statute.startswith("Section 6A, Karnataka")
    assert _panel("WB").due_date == "2026-09-21"
    assert _panel("MH", return_frequency="monthly", return_frequency_fy=FY).due_date == "2026-09-15"
    yearly = _panel("MH", return_frequency="annual", return_frequency_fy=FY)
    assert yearly.due_date == "2027-03-15" and "yearly return" in yearly.due_note


def test_march_belongs_to_the_year_that_follows_in_maharashtra():
    """A return reports the month before it, so March 2027's tax goes with FY 2027-28's returns and that year's answer decides it."""
    this_year = _panel("MH", month="2027-03", return_frequency="annual", return_frequency_fy=FY)
    assert this_year.due_date is None and "for FY 2027-28" in this_year.due_note
    assert _panel("MH", month="2027-03", return_frequency="monthly", return_frequency_fy="2027-28").due_date == "2027-04-15"


def test_the_hand_off_still_gives_no_day_for_a_state_not_read():
    br = _panel("BR")
    assert br.due_date is None and "each state fixes its own" in br.due_note and br.title == "Professional tax — Bihar"


def test_an_extension_of_a_states_date_reaches_the_hand_off(monkeypatch):
    from domain.compliance import dates_in_force
    moved = []

    def held(kind, start, rule, state_code=None, *, clock):
        moved.append((kind, start, clock))
        return date(2026, 9, 30)
    monkeypatch.setattr(dates_in_force, "in_force", held)
    assert _panel("KA").due_date == "2026-09-30" and moved == [("PT_KA_DEPOSIT", date(2026, 8, 1), dates_in_force.CLOCK_DEADLINE)]
