"""The client's GST and TDS tabs say what is due next, from the compliance calendar's own records (POST-A-688).

THE RULES UNDER TEST
    * for each kind of return or deposit, the earliest obligation not settled is the one shown, nearest due date first;
    * settled (filed, completed, not required) and undated obligations are not shown, and overdue is the one rule's answer;
    * an area with nothing on the calendar and one whose obligations are all settled are said in words, differently;
    * the route asks the client's access and reads the calendar; both tabs draw the panel and the GST tab's dates go through the
      one date module.
"""
from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path

import pytest

from domain.compliance import next_due as N
from routers import compliance_ops as Ops

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
TODAY = date(2026, 12, 9)


def _r(kind, start, due, status="Not Started", label=None):
    return {"id": f"{kind}-{start}", "obligation_type": kind, "period_start": start, "period_label": label or f"{kind} {start}",
            "due_date": due, "status": status}


RECORDS = [
    _r("GSTR1", "2026-10-01", "2026-11-11", "Filed"),
    _r("GSTR1", "2026-11-01", "2026-12-11"),
    _r("GSTR1", "2026-12-01", "2027-01-11"),
    _r("GSTR3B", "2026-10-01", "2026-11-20"),                 # not filed: overdue, and the earliest open GSTR-3B
    _r("GSTR3B", "2026-11-01", "2026-12-20"),
    _r("GSTR9", "2025-04-01", "2026-12-31", "Not Required"),
    _r("TDS_NON_SALARY_DEPOSIT", "2026-11-01", "2026-12-07"),
    _r("TDS26Q", "2026-10-01", "2027-01-31"),
    _r("ITR", "2026-04-01", "2027-07-31"),                    # another area
    _r("GSTR1", "2027-01-01", None),                          # undated
]


def test_the_earliest_open_obligation_of_each_kind_nearest_first():
    out = N.next_due(RECORDS, "gst", TODAY)
    assert out["state"] == "open" and out["sentence"] is None
    rows = [(r["obligation_type"], r["period_start"], r["due_date"], r["overdue"]) for r in out["rows"]]
    assert rows == [("GSTR3B", "2026-10-01", "2026-11-20", True), ("GSTR1", "2026-11-01", "2026-12-11", False)]
    assert out["rows"][0]["name"] == "GSTR-3B" and out["rows"][0]["days_left"] == -19
    tds = N.next_due(RECORDS, "tds", TODAY)["rows"]
    assert [(r["obligation_type"], r["due_date"]) for r in tds] == [("TDS_NON_SALARY_DEPOSIT", "2026-12-07"),
                                                                     ("TDS26Q", "2027-01-31")]
    assert tds[0]["overdue"] and tds[0]["name"] == "TDS deposit — other payments"


def test_nothing_on_the_calendar_and_everything_settled_are_said_differently():
    none = N.next_due([_r("ITR", "2026-04-01", "2027-07-31")], "tds", TODAY)
    assert none["state"] == "none_on_the_calendar" and none["rows"] == [] and "No TDS obligation" in none["sentence"]
    settled = N.next_due([_r("TDS26Q", "2026-04-01", "2026-07-31", "Filed"),
                          _r("TDS24Q", "2026-04-01", "2026-07-31", "Not Required")], "tds", TODAY)
    assert settled["state"] == "all_settled" and "filed or recorded as not required" in settled["sentence"]
    with pytest.raises(ValueError):
        N.next_due([], "mca", TODAY)


def test_the_route_asks_the_clients_access_and_reads_the_calendar(monkeypatch):
    asked = []
    monkeypatch.setattr(Ops, "assert_client_access", lambda user, cid: asked.append(cid))
    monkeypatch.setattr(Ops.compliance_record_service, "list_records", lambda firm_id, client_id: RECORDS)
    monkeypatch.setattr(Ops, "ist_today", lambda: TODAY)
    out = Ops.next_due_for_client(client_id="c-1", area="tds", current_user={"firm_id": "f", "role": "Executive"})["data"]
    assert asked == ["c-1"] and out["rows"][0]["due_date"] == "2026-12-07"
    assert 'rbac("compliance", "read")' in inspect.getsource(Ops.next_due_for_client)


def test_both_tabs_draw_the_panel_and_the_gst_tab_formats_its_dates():
    gst = (WEB / "app/clients/[id]/compliance/gst/page.tsx").read_text(encoding="utf-8")
    tds = (WEB / "app/clients/[id]/compliance/tds/page.tsx").read_text(encoding="utf-8")
    assert '<NextDuePanel clientId={clientId} area="gst" />' in gst
    assert '<NextDuePanel clientId={clientId} area="tds" />' in tds
    for raw in ("{data.gstr1Due}", "{data.gstr3bDue}", "{data.pmt06Due ??", "{data.iffDue ??"):
        assert raw not in gst, f"a date drawn as stored: {raw}"
    panel = (WEB / "components/compliance/NextDuePanel.tsx").read_text(encoding="utf-8")
    assert "api.complianceOps.nextDue(" in panel and "formatDate(r.due_date)" in panel
