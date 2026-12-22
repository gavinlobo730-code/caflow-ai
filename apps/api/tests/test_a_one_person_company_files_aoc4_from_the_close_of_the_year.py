"""A One Person Company's AOC-4 is due one hundred eighty days from the close of its financial year, whatever its member's resolution
is dated (POST-A-734; Companies Act 2013 s.137(1), third proviso, stored in docs/compliance/sources/companies-act/).

The calendar counted it from the member's resolution as if that were an AGM, or from an assumed 30 September, so an OPC was shown
30 October where the Act gives 27 September: a month in which the additional fee and the penalty run unannounced."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

import routers.mca_workspace as mw
import services.compliance_obligation_service as ob
from domain import compliance_engine as ce
from domain.compliance import dates_in_force
from domain.mca.annual_filing_pack import annual_filing_pack

ACT = Path(__file__).resolve().parents[3] / "docs/compliance/sources/companies-act/companies-act-2013-s137-1-and-2.txt"
OPC, OTHER, BOTH = (True, False), (False, True), (True, True)


def test_the_act_gives_one_hundred_eighty_days_from_the_closure_of_the_year():
    text = " ".join(ACT.read_text(encoding="utf-8").split())
    assert ("a One Person Company shall file a copy of the financial statements duly adopted by its member, along with all the documents "
            "which are required to be attached to such financial statements, within one hundred eighty days from the closure of the "
            "financial year") in text
    assert ce.OPC_FINANCIAL_STATEMENTS_DAYS == 180


@pytest.mark.parametrize("fye", [2024, 2025, 2026, 2027])
def test_the_date_is_27_september_in_every_year(fye):
    assert ce.opc_financial_statements_due_date(fye) == date(fye, 9, 27)
    assert dates_in_force.opc_financial_statements(fye) == date(fye, 9, 27)


def _aoc4(**kw):
    return next(s for s in ob.obligations_for_service("ROC filing", "2025-26", **kw) if s["obligation_type"] == "MCA_AOC4")["due_date"]


def test_the_calendar_dates_an_opc_from_the_close_of_the_year_and_every_other_company_from_its_agm():
    assert _aoc4() == _aoc4(company_kinds=OTHER) == "2026-10-30"
    assert _aoc4(agm_date="2026-09-25", company_kinds=OTHER) == "2026-10-25"
    # The resolution's date does not move it, early or late.
    assert _aoc4(company_kinds=OPC) == _aoc4(agm_date="2026-07-01", company_kinds=OPC) == _aoc4(agm_date="2026-12-01", company_kinds=OPC) == "2026-09-27"


def test_a_client_with_both_kinds_of_company_is_dated_by_the_earlier():
    assert _aoc4(company_kinds=BOTH) == "2026-09-27"
    assert _aoc4(agm_date="2026-08-01", company_kinds=BOTH) == "2026-08-31"


def test_the_annual_return_of_an_opc_is_still_sixty_days_from_the_resolution():
    specs = ob.obligations_for_service("ROC filing", "2025-26", agm_date="2026-09-20", company_kinds=OPC)
    assert next(s for s in specs if s["obligation_type"] == "MCA_MGT7")["due_date"] == "2026-11-19"


class _Records:
    def __init__(self, rows):
        self.rows, self.written = rows, {}

    def find_all(self, **_kw):
        return self.rows

    def update(self, rid, values, **_kw):
        self.written[rid] = values["due_date"]


def _row(rid, kind, due, status="pending", start="2025-04-01"):
    return {"id": rid, "obligation_type": kind, "due_date": due, "status": status, "period_start": start}


def test_recording_the_resolution_moves_the_annual_return_and_not_the_accounts(monkeypatch):
    records = _Records([_row("a", "MCA_AOC4", "2026-10-30"), _row("m", "MCA_MGT7", "2026-11-29")])
    monkeypatch.setattr(ob, "compliance_records_repo", records)
    monkeypatch.setattr(ob, "company_kinds_for", lambda *_a: OPC)
    ob.redate_roc_obligations("f", "c", date(2026, 8, 10))
    assert records.written == {"a": "2026-09-27", "m": "2026-10-09"}


def test_recording_an_opc_moves_the_open_accounts_filings_and_leaves_a_filed_one(monkeypatch):
    records = _Records([_row("open", "MCA_AOC4", "2026-10-30"), _row("filed", "MCA_AOC4", "2025-10-30", "Filed", "2024-04-01"),
                        _row("m", "MCA_MGT7", "2026-11-29")])
    monkeypatch.setattr(ob, "compliance_records_repo", records)
    monkeypatch.setattr(ob, "agm_date_for", lambda *_a: None)
    monkeypatch.setattr(ob, "company_kinds_for", lambda *_a: OTHER)
    assert ob.redate_opc_financial_statements("f", "c") == [] and records.written == {}
    monkeypatch.setattr(ob, "company_kinds_for", lambda *_a: OPC)
    ob.redate_opc_financial_statements("f", "c")
    assert records.written == {"open": "2026-09-27"}


def test_the_company_master_says_which_kind_and_a_struck_off_company_is_not_counted(monkeypatch):
    class _Q:
        def __init__(self, rows):
            self.rows = rows
        table = select = eq = lambda self, *_a, **_k: self
        def execute(self):
            return type("R", (), {"data": self.rows})()
    import core.supabase_client as sc
    monkeypatch.setattr(ob, "_USE_MOCK", False)
    for rows, kinds in (([{"company_category": "OPC", "is_active": True}], OPC),
                        ([{"company_category": "Private Limited", "is_active": True}, {"company_category": "OPC", "is_active": False}], OTHER),
                        ([{"company_category": "OPC", "is_active": True}, {"company_category": "Section 8", "is_active": True}], BOTH),
                        ([{"company_category": "LLP", "is_active": True}], (False, False)), ([], (False, False))):
        monkeypatch.setattr(sc, "get_supabase", lambda rows=rows: _Q(rows))
        assert ob.company_kinds_for("c", "f") == kinds


def _firm_calendar(monkeypatch, company):
    monkeypatch.setattr(mw, "_USE_MOCK", True)
    monkeypatch.setattr(mw, "_MOCK_COMPANIES", {"1": {"client_id": "c", "company_name": "Solo (OPC) Private Limited", "cin": "X", **company}})
    monkeypatch.setattr(mw, "effective_client_ids", lambda _u: None)
    route = next(r for r in mw.router.routes if r.path.endswith("/calendar/firm"))
    return route.endpoint(current_user={"firm_id": "f"})["data"]


def test_the_firm_calendar_dates_the_opc_from_the_year_the_resolution_adopts(monkeypatch):
    out = _firm_calendar(monkeypatch, {"company_category": "OPC", "last_agm_date": "2026-08-10"})
    by_form = {d["form_type"]: d for d in out["deadlines"]}
    assert by_form["AOC-4"]["due_date"] == "2026-09-27" and "180 days from the close of FY 2025-26" in by_form["AOC-4"]["description"]
    assert by_form["MGT-7"]["due_date"] == "2026-10-09" and "member's resolution + 60 days" in by_form["MGT-7"]["description"]
    assert out["without_agm_date"] == []


def test_a_resolution_that_names_no_year_gives_no_date_and_says_why(monkeypatch):
    out = _firm_calendar(monkeypatch, {"company_category": "OPC", "last_agm_date": "2026-02-10"})
    assert "AOC-4" not in {d["form_type"] for d in out["deadlines"]}
    assert "does not say which year's accounts it adopts" in out["without_agm_date"][0]["what_it_means"]


def test_any_other_company_is_unchanged_on_the_firm_calendar(monkeypatch):
    out = _firm_calendar(monkeypatch, {"company_category": "Private Limited", "last_agm_date": "2026-09-30"})
    assert {d["form_type"]: d["due_date"] for d in out["deadlines"]} == {"ADT-1": "2026-10-15", "AOC-4": "2026-10-30", "MGT-7": "2026-11-29"}
    assert all("AGM + " in d["description"] for d in out["deadlines"])


def test_the_upload_pack_gives_the_opcs_own_date():
    note = next(n for n in annual_filing_pack(form="AOC-4", financial_year="2025-26")["notes"] if "One Person Company" in n)
    assert "one hundred and eighty days of the close" in note and "by 27 September 2026 for FY 2025-26" in note
