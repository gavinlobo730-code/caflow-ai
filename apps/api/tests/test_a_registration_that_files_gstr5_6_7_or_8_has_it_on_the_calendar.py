"""The calendar holds the monthly return of a registration that files neither GSTR-1 nor GSTR-3B, and says what it does not hold (POST-A-852).

WHAT WAS WRONG
    Since 24-12-2026 such a client was given none of the returns it does not owe, and none of the one it does: a tax deductor's 10th and a credit
    distributor's 13th were on no list. A company that distributes credit holds that registration BESIDE its ordinary one, and there the calendar
    said nothing at all. The generator's sentences about what it left out reached whoever called the route and no screen.

WHAT IS HELD HERE
    Each date from the section or rule that sets it, the years the dates are held for, the 180 days a short-lived registration can last, the
    additional registrations, and the notes a client's compliance page shows.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.gst import filing_bar, registrations as reg
from services import compliance_engine as ce
from services import compliance_obligation_service as svc

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
GSTIN = "27AAPFU0939F1ZV"


def _flat(*parts: str) -> str:
    return " ".join(SOURCES.joinpath(*parts).read_text(encoding="utf-8").split())


# ── the texts ────────────────────────────────────────────────────────────────────────────────────────────────

def test_each_day_is_the_sections_or_the_rules_own():
    act = _flat("gst-acts", "cgst-act-2017-consolidated-to-2022-09-28.txt")
    assert ("(4) Every taxable person registered as an Input Service Distributor shall, for every calendar month or part thereof, furnish, in such "
            "form and manner as may be prescribed , a return, electronically, within thirteen days after the end of such month") in act
    assert ("within 2 [thirteen] days after the end of a calendar month or within seven days after the last day of the period of registration "
            "specified under sub-section (1) of section 27 , whichever is earlier") in act
    assert "and the amount collected under sub-section (1) during a month, in such form and manner as may be prescribed , within ten days after" in act
    assert "on or before the tenth day of the month succeeding the calendar month" in _flat("gst-notifications", "20-2024-central-tax.txt")
    finance = _flat("income-tax", "finance-no-2-act-2024.txt")
    assert "shall furnish a return for every calendar month whether or not any deductions have been made during the said month" in finance
    assert "shall be valid for the period specified in the application for registration or ninety days" in act
    assert "ninety days by a further period not exceeding ninety days" in act


@pytest.mark.parametrize("form, day", [("GSTR5", 13), ("GSTR6", 13), ("GSTR7", 10), ("GSTR8", 10)])
def test_the_due_date_is_that_day_of_the_next_month(form, day):
    assert ce.other_gst_return_due_date(form, 2026, 4) == date(2026, 5, day)
    assert ce.other_gst_return_due_date(form, 2026, 12) == date(2027, 1, day)


# ── the client's own registration ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, form, name, day", [
    (reg.NON_RESIDENT, "GSTR5", "GSTR-5", "13"), (reg.ISD, "GSTR6", "GSTR-6", "13"),
    (reg.TDS_DEDUCTOR, "GSTR7", "GSTR-7", "10"), (reg.TCS_COLLECTOR, "GSTR8", "GSTR-8", "10")])
def test_the_year_holds_twelve_of_its_own_return_and_nothing_else(kind, form, name, day):
    rows = svc._gst_obligations("2026-27", registration_type=kind)
    assert [r["obligation_type"] for r in rows] == [form] * 12
    assert (rows[0]["period_label"], rows[0]["period_start"], rows[0]["period_end"], rows[0]["due_date"]) == (
        f"{name} April 2026", "2026-04-01", "2026-04-30", f"2026-05-{day}")
    assert rows[-1]["due_date"] == f"2027-04-{day}"


@pytest.mark.parametrize("kind", sorted(reg.MONTHLY_RETURN_OF))
def test_a_year_whose_dates_are_not_all_held_is_said_and_not_listed(monkeypatch, kind):
    assert svc._gst_obligations("2024-25", registration_type=kind) == []
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda cid, firm_id=None: {"gst_registration_type": kind})
    said = svc.gst_return_profile("c", "f", "2024-25")[2]
    assert f"{svc.OBLIGATION_NAMES[reg.MONTHLY_RETURN_OF[kind]]} for FY 2024-25 is not on the calendar either" in said
    assert "not on the calendar either" not in svc.gst_return_profile("c", "f", "2025-26")[2]


def test_a_month_before_the_registration_is_not_owed():
    rows = svc._gst_obligations("2026-27", registration_type=reg.TDS_DEDUCTOR, registered_from=date(2026, 8, 20))
    assert [r["period_start"] for r in rows][:2] == ["2026-08-01", "2026-09-01"] and len(rows) == 8


@pytest.mark.parametrize("kind, forms", [(reg.NON_RESIDENT, {"GSTR5"}), (reg.CASUAL, {"GSTR1", "GSTR3B"})])
def test_a_short_lived_registration_is_listed_for_180_days_and_no_longer(kind, forms):
    # 15 May 2026 plus 179 days is 10 November 2026.
    rows = svc._gst_obligations("2026-27", registration_type=kind, registered_from=date(2026, 5, 15))
    assert {r["obligation_type"] for r in rows} == forms
    assert sorted({r["period_start"] for r in rows}) == [f"2026-{m:02d}-01" for m in range(5, 12)]


@pytest.mark.parametrize("kind", sorted(reg.SHORT_LIVED))
def test_with_no_date_recorded_the_whole_year_is_listed_and_that_is_said(monkeypatch, kind):
    assert len({r["period_start"] for r in svc._gst_obligations("2026-27", registration_type=kind)}) == 12
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda cid, firm_id=None: {"gst_registration_type": kind})
    assert svc.SHORT_LIVED_WITH_NO_DATE in svc.gst_return_profile("c", "f", "2026-27")[2]
    monkeypatch.setattr(svc.client_repo, "find_by_id",
                        lambda cid, firm_id=None: {"gst_registration_type": kind, "gst_registration_date": "2026-05-15"})
    assert svc.SHORT_LIVED_WITH_NO_DATE not in svc.gst_return_profile("c", "f", "2026-27")[2]


# ── a registration held beside the ordinary one ──────────────────────────────────────────────────────────────

def _additional(kind, **over):
    return reg.Registration(gstin=GSTIN, state_code="27", registration_type=kind, **over)


def test_a_company_with_a_distributors_registration_owes_gstr6_beside_its_own_returns():
    own = svc._gst_obligations("2026-27", registration_type=reg.REGULAR)
    rows = svc._with_the_other_registrations(own, "2026-27", [_additional(reg.ISD), _additional(reg.ISD), _additional(reg.REGULAR)])
    assert rows[:len(own)] == own
    assert [r["obligation_type"] for r in rows[len(own):]] == ["GSTR6"] * 12


def test_a_cancelled_registration_owes_the_months_it_was_live_and_no_later_one():
    rows = svc._with_the_other_registrations([], "2026-27", [_additional(reg.TDS_DEDUCTOR, effective_from="2025-07-01", effective_to="2026-06-12")])
    assert [r["period_start"] for r in rows] == ["2026-04-01", "2026-05-01", "2026-06-01"]


def test_an_engagement_without_gst_lists_none_of_them():
    assert not [s for s in svc.obligations_for_service("Income Tax Return", "2026-27", other_gst_registrations=[_additional(reg.ISD)])
                if s["obligation_type"] == "GSTR6"]
    assert [s for s in svc.obligations_for_service("GST Compliance", "2026-27", other_gst_registrations=[_additional(reg.ISD)])
            if s["obligation_type"] == "GSTR6"]


# ── the generator, the notes and the bar ─────────────────────────────────────────────────────────────────────

class _Records:
    def __init__(self, rows=()):
        self.rows, self.dropped = list(rows), []

    def find_all(self, **_kw):
        return [r for r in self.rows if r["id"] not in self.dropped]

    def create(self, payload):
        self.rows.append({**payload, "id": f"n{len(self.rows)}"})
        return self.rows[-1]

    def soft_delete(self, rid, **_kw):
        self.dropped.append(rid)


@pytest.fixture
def deductor(monkeypatch):
    records = _Records([
        {"id": "wrong", "obligation_type": "GSTR3B", "period_start": "2026-04-01", "period_end": "2026-04-30", "status": "Not Started"},
        {"id": "worked", "obligation_type": "GSTR1", "period_start": "2026-04-01", "period_end": "2026-04-30", "status": "In Progress",
         "period_label": "GSTR-1 April 2026"}])
    monkeypatch.setattr(svc, "compliance_records_repo", records)
    monkeypatch.setattr(svc.client_repo, "find_by_id",
                        lambda cid, firm_id=None: {"id": cid, "gstin": GSTIN, "gst_registration_type": reg.TDS_DEDUCTOR, "state_code": "27"})
    monkeypatch.setattr(svc.engagement_repo, "find_scope", lambda firm_id, client_id=None: [])
    monkeypatch.setattr(svc, "_audit_timeline_generate", lambda *a, **k: None)
    monkeypatch.setattr(svc, "_apply_extensions", lambda *a, **k: None)
    monkeypatch.setattr(svc, "generate_for_the_practice", lambda *a, **k: {"generated": 0, "skipped": 0})
    return records


def test_generating_takes_off_the_rows_it_never_owed_names_the_one_worked_on_and_adds_its_own(deductor):
    out = svc.generate_due("f", client_id="c", financial_year="2026-27")
    assert out["generated"] == 12 and deductor.dropped == ["wrong"]
    # The run's own answer carries the sentences of a client with no engagement: it dropped them until now.
    assert any(g.startswith("GSTR-1 April 2026 is In Progress and was not replaced") for g in out["statutory_gaps"])
    assert any(g.startswith("GSTR-1, GSTR-3B and GSTR-9 are not on the calendar: a s.51 deductor files GSTR-7") for g in out["statutory_gaps"])
    assert svc.generate_due("f", client_id="c", financial_year="2026-27")["generated"] == 0


def test_the_notes_say_it_and_write_nothing(deductor):
    before = list(deductor.rows)
    notes = svc.calendar_notes("f", "c", "2026-27")
    assert len(notes) == 1 and notes[0].startswith("GSTR-1, GSTR-3B and GSTR-9 are not on the calendar: a s.51 deductor files GSTR-7")
    assert deductor.rows == before and deductor.dropped == []


def test_the_notes_of_an_engagement_are_the_generators_own(deductor, monkeypatch):
    engagement = {"id": "e", "client_id": "c", "service_type": "GST and Income Tax Return", "status": "Active"}
    monkeypatch.setattr(svc.engagement_repo, "find_scope", lambda firm_id, client_id=None: [engagement])
    notes = svc.calendar_notes("f", "c", "2026-27")
    generated = svc.generate_for_engagement("f", engagement, "2026-27")["statutory_gaps"]
    assert len(notes) >= 2 and set(notes) <= set(generated)


@pytest.mark.parametrize("kind, provision", [("GSTR4", "39(11)"), ("GSTR5", "39(11)"), ("GSTR6", "39(11)"), ("GSTR7", "39(11)"), ("GSTR8", "52(15)")])
def test_the_three_year_bar_reaches_each_return_gstns_advisory_names(kind, provision):
    bar = filing_bar.status_of(kind, None, "2025-05-13", date(2028, 6, 1))
    assert bar is not None and bar.state == "past" and provision in bar.provision
    assert "GSTR-4, GSTR-5, GSTR-5A, GSTR-6, GSTR 7, GSTR 8 and GSTR 9" in _flat("gstn-advisories", "advisory-607-barring-of-returns-after-three-years-2025-06-07.txt")
