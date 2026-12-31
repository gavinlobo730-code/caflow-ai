"""GST deadlines start from the month the client's registration took effect, and none is owed before it (POST-A-663).

Found by the nightly robot CA (POST-A-648): its company was registered from 1 October 2025, and the calendar the product
generated for FY 2025-26 held a GSTR-1 and a GSTR-3B for every month from April, so the robot walked through and recorded six
months of returns for a company that did not yet exist. `clients.gst_registration_date` had been in the schema since migration
001 and no door wrote it and the generator never read it. These tests hold:
  * the generator drops a period that ended before the registration took effect and keeps the month it took effect in
    (monthly and quarterly, PMT-06 too), keeps the annual return of a year the client was registered in for any part, and
    generates nothing for a year that ended before it;
  * with no date recorded it generates exactly what it did before;
  * both generators read the date (the engagement's and the no-engagement fallback), and a date recorded after the calendar
    was generated takes away the months before it that nobody has worked on, while one with work on it is named;
  * the client models take the date as a date type.
"""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

import services.compliance_obligation_service as ob
from models.client import ClientCreate, ClientUpdate
from repositories.client_repository import client_repo
from repositories.compliance_records_repository import compliance_records_repo
from tests import stores

FIRM, FY = "F-REG", "2025-26"
GSTIN = "27AAPFU0939F1ZV"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    stores.FEE_ENGAGEMENTS_ROWS.clear()
    stores.FEE_ENGAGEMENTS.clear()
    clients_snapshot = list(stores.CLIENTS_ROWS)
    import services.audit_service as au
    import services.timeline_service as ts
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    yield
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    stores.FEE_ENGAGEMENTS_ROWS.clear()
    stores.FEE_ENGAGEMENTS.clear()
    stores.CLIENTS_ROWS[:] = clients_snapshot
    stores.CLIENTS.clear()
    stores.CLIENTS.update({c["id"]: c for c in stores.CLIENTS_ROWS})


def _months(specs, kind):
    return [s["period_start"][:7] for s in specs if s["obligation_type"] == kind]


def test_a_month_that_ended_before_the_registration_is_not_owed_and_the_month_it_took_effect_in_is():
    specs = ob._gst_obligations(FY, "monthly", "27", date(2025, 10, 15))
    assert _months(specs, "GSTR1") == ["2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03"]
    assert _months(specs, "GSTR3B") == _months(specs, "GSTR1")
    assert _months(specs, "GSTR9") == ["2025-04"], "the year's annual return is owed for a year registered in part"


def test_a_quarter_and_its_challans_follow_the_same_rule():
    specs = ob._gst_obligations(FY, "quarterly", "27", date(2025, 11, 10))
    assert _months(specs, "GSTR1") == ["2025-10", "2026-01"], "the quarter it took effect in is owed"
    assert _months(specs, "PMT06") == ["2025-11", "2026-01", "2026-02"], "October's challan ended before the registration"


def test_a_year_that_ended_before_the_registration_owes_nothing_and_no_date_owes_the_whole_year():
    assert ob._gst_obligations(FY, "monthly", "27", date(2026, 4, 1)) == []
    assert ob._gst_obligations(FY, "monthly", "27", None) == ob._gst_obligations(FY, "monthly", "27")
    assert len(ob._gst_obligations(FY, "monthly", "27")) == 25


def _client(client_id, registered=None):
    row = {"id": client_id, "firm_id": FIRM, "client_name": "Demo Fabrication", "entity_type": "Private Limited", "gstin": GSTIN,
           "gst_filing_frequency": "monthly"}
    if registered:
        row["gst_registration_date"] = registered
    return client_repo.create(row)


def _gst_rows(client_id):
    return sorted(r["period_start"][:7] for r in compliance_records_repo.find_all(firm_id=FIRM, client_id=client_id)
                  if r.get("obligation_type") == "GSTR1")


def test_the_fallback_generator_reads_the_date():
    _client("reg", "2025-10-01")
    out = ob.generate_default_for_client(FIRM, "reg", FY)
    assert out["generated"] == 13 and _gst_rows("reg")[0] == "2025-10"


def test_the_engagement_generator_reads_the_date():
    _client("eng", "2025-10-01")
    out = ob.generate_for_engagement(FIRM, {"id": "e1", "client_id": "eng", "service_type": "GST Returns"}, FY)
    assert out["generated"] == 13 and _gst_rows("eng")[0] == "2025-10"


def test_a_date_recorded_later_takes_away_the_untouched_months_before_it_and_names_one_with_work_on_it():
    _client("late")
    assert ob.generate_default_for_client(FIRM, "late", FY)["generated"] == 25
    april = next(r for r in compliance_records_repo.find_all(firm_id=FIRM, client_id="late")
                 if r["obligation_type"] == "GSTR3B" and r["period_start"].startswith("2025-04"))
    compliance_records_repo.update(april["id"], {"status": "Filed"}, firm_id=FIRM, client_id=april["client_id"])
    stores.CLIENTS["late"]["gst_registration_date"] = "2025-10-01"
    out = ob.generate_default_for_client(FIRM, "late", FY)
    assert _gst_rows("late")[0] == "2025-10", "an untouched GSTR-1 before the registration stayed"
    assert any("April" in g or "2025-04" in g for g in out.get("statutory_gaps") or out.get("reconciliation_gaps") or []), out
    left = {r["period_start"][:7] for r in compliance_records_repo.find_all(firm_id=FIRM, client_id="late")
            if r["obligation_type"] == "GSTR3B"}
    assert "2025-04" in left, "a filed return was taken away"


def test_the_client_models_take_the_date_as_a_date():
    made = ClientCreate(client_name="X", entity_type="Private Limited", pan="AAPFU0939F", gstin=GSTIN,
                        gst_registration_date="2025-10-01")
    assert made.gst_registration_date == "2025-10-01"
    assert ClientUpdate(gst_registration_date="2025-10-01").gst_registration_date == "2025-10-01"
    with pytest.raises(ValidationError):
        ClientCreate(client_name="X", entity_type="Private Limited", pan="AAPFU0939F", gst_registration_date="31-02-2025")


def test_nothing_is_owed_for_a_period_that_ended_before_the_company_was_incorporated(monkeypatch):
    """A company incorporated on 1 October 2025 owes no TDS statement for the first two quarters, no deposit or payroll deposit
    for April to September, and no advance-tax instalment of 15 June or 15 September; the year's return and annual filings stay."""
    _client("inc")
    monkeypatch.setattr(ob, "client_began_on", lambda cid, firm=None: date(2025, 10, 1))
    for n, service in enumerate(("GST Returns, TDS Returns, Payroll, Advance Tax, ROC annual filings", "Income Tax Return")):
        ob.generate_for_engagement(FIRM, {"id": f"e{n}", "client_id": "inc", "service_type": service}, FY)
    rows = compliance_records_repo.find_all(firm_id=FIRM, client_id="inc")
    early = [r for r in rows if r["period_end"][:10] < "2025-10-01"]
    assert not early, [(r["obligation_type"], r["period_start"]) for r in early]
    kinds = {r["obligation_type"] for r in rows}
    assert {"GSTR1", "TDS24Q", "ADVANCE_TAX", "ITR", "MCA_AOC4"} <= kinds
    advance = sorted(r["due_date"][:10] for r in rows if r["obligation_type"] == "ADVANCE_TAX")
    assert advance == ["2025-12-15", "2026-03-15"]


def test_owed_since_keeps_the_period_it_began_in_and_none_keeps_everything():
    specs = [{"period_end": "2025-09-30"}, {"period_end": "2025-10-31"}, {"period_end": "2026-03-31"}]
    assert ob.owed_since(specs, date(2025, 10, 15)) == specs[1:]
    assert ob.owed_since(specs, None) == specs
    assert ob.client_began_on("anyone", FIRM) is None, "mock mode has no MCA record and must drop nothing"
