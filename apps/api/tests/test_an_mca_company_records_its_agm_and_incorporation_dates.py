"""A company's incorporation date and last AGM can be recorded and corrected, and the AGM dates its annual filings (POST-A-664).

Found by the nightly robot CA (POST-A-648): `mca_companies.last_agm_date` has held the AGM since migration 038, and nothing
wrote it, while the firm-wide MCA calendar told the CA to "record the AGM date rather than assuming one". The compliance
calendar was never given it either, so every AOC-4 and MGT-7 was dated from an assumed 30 September. Nothing could correct a
company's incorporation date once it was created. These tests hold:
  * the door records each particular, refuses a day that has not come, an AGM before incorporation and an empty request, and
    is audited;
  * an AGM moves the open AOC-4 and MGT-7 of the year it adopts and leaves a filed one alone;
  * which year an AGM adopts, and that the generator dates the annual filings from the recorded AGM.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import HTTPException

import routers.mca_workspace as mw
import services.compliance_obligation_service as ob
from core.ist_clock import ist_today
from repositories.compliance_records_repository import compliance_records_repo
from tests import stores

PARTNER = {"id": "u1", "auth_user_id": "a1", "firm_id": "F", "role": "Partner"}
COMPANY = {"id": "co-1", "firm_id": "F", "client_id": "C", "cin": "U25111MH2025PTC999999", "company_name": "Demo",
           "incorp_date": "2025-10-01", "last_agm_date": None}


@pytest.fixture
def company(monkeypatch):
    audited = []
    monkeypatch.setattr(mw, "log_event", lambda *a, **k: audited.append((a, k)))
    monkeypatch.setattr(mw, "_visible_or_none", lambda user, rec: rec)
    stores.MCA_COMPANIES.clear()
    stores.MCA_COMPANIES[COMPANY["id"]] = dict(COMPANY)
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    import services.audit_service as au
    import services.timeline_service as ts
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    yield audited
    stores.MCA_COMPANIES.clear()
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _patch(**fields):
    return mw.update_company("co-1", mw.UpdateCompanyRequest(**fields), current_user=PARTNER)


def test_the_agm_and_the_incorporation_date_are_recorded_and_audited(company):
    out = _patch(last_agm_date="2026-09-25", incorporation_date="2025-10-01", registered_address=" Unit 7, Pune ")
    assert out["data"]["last_agm_date"] == "2026-09-25" and out["data"]["registered_office"] == "Unit 7, Pune"
    assert stores.MCA_COMPANIES["co-1"]["last_agm_date"] == "2026-09-25"
    (args, kwargs), = company
    assert args[1:4] == ("mca_company", "co-1", "update") and kwargs["new_data"]["last_agm_date"] == "2026-09-25"


@pytest.mark.parametrize("fields, words", [
    # "Tomorrow" is read when the test RUNS, not when the file is collected: a run collected before midnight IST and run after it
    # would otherwise offer today's date as tomorrow's.
    (dict(last_agm_date=lambda: (ist_today() + timedelta(days=1)).isoformat()), "has not come"),
    (dict(incorporation_date=lambda: (ist_today() + timedelta(days=1)).isoformat()), "has not come"),
    (dict(last_agm_date="2025-09-01"), "before the company was incorporated"),
    (dict(), "Say what to record"),
])
def test_what_cannot_be_true_is_refused_and_nothing_changes(company, fields, words):
    fields = {k: (v() if callable(v) else v) for k, v in fields.items()}
    with pytest.raises(HTTPException) as e:
        _patch(**fields)
    assert e.value.status_code == 422 and words in e.value.detail
    held = stores.MCA_COMPANIES["co-1"]
    assert {k: held[k] for k in COMPANY} == COMPANY and not company


def test_another_firms_or_an_unseen_company_is_not_found(company, monkeypatch):
    monkeypatch.setattr(mw, "_visible_or_none", lambda user, rec: None)
    with pytest.raises(HTTPException) as e:
        _patch(last_agm_date="2026-09-25")
    assert e.value.status_code == 404


def test_an_agm_moves_the_open_annual_filings_of_the_year_it_adopts_and_not_a_filed_one(company):
    for kind, status in (("MCA_AOC4", "Not Started"), ("MCA_MGT7", "Filed")):
        compliance_records_repo.create({"firm_id": "F", "client_id": "C", "compliance_type": "MCA", "obligation_type": kind,
                                        "period_label": kind, "period_start": "2025-04-01", "period_end": "2026-03-31",
                                        "due_date": "2026-10-30", "status": status})
    out = _patch(last_agm_date="2026-09-25")
    assert [m["obligation_type"] for m in out["data"]["deadlines_moved"]] == ["MCA_AOC4"]
    rows = {r["obligation_type"]: r for r in compliance_records_repo.find_all(firm_id="F", client_id="C")}
    assert rows["MCA_AOC4"]["due_date"][:10] == "2026-10-25", "thirty days after the AGM (s.137)"
    assert rows["MCA_MGT7"]["due_date"][:10] == "2026-10-30", "a filed return kept the date it was filed against"


@pytest.mark.parametrize("agm, year", [
    (date(2026, 9, 25), "2025-26"), (date(2026, 12, 31), "2025-26"), (date(2026, 4, 1), "2025-26"),
    (date(2026, 3, 31), None), (date(2027, 1, 2), None),
])
def test_which_year_an_agm_adopts(agm, year):
    assert ob.financial_year_of_agm(agm) == year


def test_the_generator_dates_the_annual_filings_from_the_recorded_agm(company, monkeypatch):
    from repositories.client_repository import client_repo
    client_repo.create({"id": "C", "firm_id": "F", "client_name": "Demo", "entity_type": "Private Limited"})
    monkeypatch.setattr(ob, "agm_date_for", lambda cid, firm, fy: "2026-09-25" if fy == "2025-26" else None)
    ob.generate_for_engagement("F", {"id": "e1", "client_id": "C", "service_type": "ROC annual filings"}, "2025-26")
    due = {r["obligation_type"]: r["due_date"][:10] for r in compliance_records_repo.find_all(firm_id="F", client_id="C")}
    assert due == {"MCA_AOC4": "2026-10-25", "MCA_MGT7": "2026-11-24"}


def test_with_no_database_no_agm_is_read_and_the_fallback_stands():
    assert ob.agm_date_for("C", "F", "2025-26") is None
