"""The three-year bar on furnishing a GST return (POST-B-095).

THE RULES UNDER TEST (CGST Act ss.37(5), 39(11), 44(2), inserted by the Finance Act 2023 ss.142 to 144, stored, read 18-12-2026)
    * a return "shall not be allowed" to be furnished "after the expiry of a period of three years from the due date"; the period runs
      from the day after the due date, so the third anniversary is the last day and the day after it the portal will not take it;
    * GSTR-1, GSTR-3B and GSTR-9 are reached, each with its own section; PMT-06 (a payment) and GSTR-9C (not in GSTN's list) are not;
    * a period is listed once its last day is within ninety days, or past; further off, it is not listed;
    * an extension recorded on the obligation gives two last days, and the state is "past" only once the later has gone;
    * a filed or not-required obligation is not listed; the list names each client and runs oldest last day first;
    * the wording is "cannot be furnished on the portal", never "time-barred".
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.gst import filing_bar as fb
from services import compliance_obligation_service as svc

TODAY = date(2026, 12, 18)


def test_the_third_anniversary_is_the_last_day_and_the_next_is_barred():
    due = date(2023, 12, 20)                                    # GSTR-3B for November 2023
    assert fb.third_anniversary(due) == date(2026, 12, 20)
    on_it = fb.status_of("GSTR3B", due, due, date(2026, 12, 20))
    assert on_it.state == "within_reach" and on_it.days_left == 0 and "until 20 Dec 2026" in on_it.sentence
    after = fb.status_of("GSTR3B", due, due, date(2026, 12, 21))
    assert after.state == "past" and after.days_left == -1
    assert after.sentence.startswith("Cannot be furnished on the portal") and "section 39(11)" in after.sentence
    assert fb.third_anniversary(date(2024, 2, 29)) == date(2027, 2, 28)


@pytest.mark.parametrize("kind, section", [("GSTR1", "section 37(5)"), ("GSTR3B", "section 39(11)"), ("GSTR9", "section 44(2)")])
def test_each_return_names_its_own_section(kind, section):
    bar = fb.status_of(kind, date(2023, 11, 11), None, TODAY)
    assert bar is not None and section in bar.provision and section in bar.sentence


@pytest.mark.parametrize("kind", ["PMT06", "GSTR9C", "TDS_RETURN", ""])
def test_a_return_the_bar_does_not_reach_is_not_assessed(kind):
    assert fb.status_of(kind, date(2020, 1, 20), None, TODAY) is None


def test_only_a_period_within_ninety_days_or_past_is_listed():
    assert fb.status_of("GSTR1", date(2024, 4, 11), None, TODAY) is None          # last day 11-04-2027: 114 days away
    near = fb.status_of("GSTR1", date(2024, 3, 11), None, TODAY)                   # last day 11-03-2027: 83 days away
    assert near.state == "within_reach" and near.days_left == 83
    assert fb.status_of("GSTR1", "not a date", None, TODAY) is None


def test_an_extension_gives_two_last_days_and_past_waits_for_the_later():
    bar = fb.status_of("GSTR9", date(2023, 12, 31), date(2024, 2, 10), TODAY)     # original 31-12-2026, extended 10-02-2027
    assert bar.last_day == date(2026, 12, 31) and bar.last_day_if_extended == date(2027, 2, 10) and bar.state == "within_reach"
    later = fb.status_of("GSTR9", date(2023, 12, 31), date(2024, 2, 10), date(2027, 1, 5))
    assert later.state == "within_reach" and "May no longer be furnished" in later.sentence and "10 Feb 2027" in later.sentence
    gone = fb.status_of("GSTR9", date(2023, 12, 31), date(2024, 2, 10), date(2027, 2, 11))
    assert gone.state == "past"


def test_the_list_leaves_out_what_is_settled_names_the_client_and_runs_oldest_first(monkeypatch):
    monkeypatch.setattr(svc, "_dashboard_names", lambda firm, clients, staff: ({"c-1": "Acme Traders"}, {}))
    records = [
        {"id": "o-1", "client_id": "c-1", "obligation_type": "GSTR3B", "status": "Pending", "period_label": "GSTR-3B Nov 2023",
         "statutory_due_date": "2023-12-20", "due_date": "2023-12-20", "period_start": "2023-11-01"},
        {"id": "o-2", "client_id": "c-1", "obligation_type": "GSTR1", "status": "Pending", "period_label": "GSTR-1 Oct 2023",
         "statutory_due_date": "2023-11-11", "due_date": "2023-11-11", "period_start": "2023-10-01"},
        {"id": "o-3", "client_id": "c-1", "obligation_type": "GSTR1", "status": "Filed", "period_label": "GSTR-1 Sep 2023",
         "statutory_due_date": "2023-10-11", "due_date": "2023-10-11"},
        {"id": "o-4", "client_id": "c-1", "obligation_type": "PMT06", "status": "Pending", "statutory_due_date": "2023-10-25",
         "due_date": "2023-10-25"},
    ]
    out = svc.gst_filing_bar("f-1", records, today=TODAY)
    assert [r["obligation_id"] for r in out["rows"]] == ["o-2", "o-1"], "oldest last day first; filed and PMT-06 left out"
    first = out["rows"][0]
    assert first["client_name"] == "Acme Traders" and first["state"] == "past" and first["last_day"] == "2026-11-11"
    assert out["within_days"] == 90 and "Finance Act 2023" in out["source"] and out["extension_note"] is None


def test_the_wording_never_says_time_barred():
    import inspect
    assert "time-barred" not in inspect.getsource(fb).replace('never "time-barred"', "")
    assert "cannot be furnished on the portal".lower() in fb.status_of("GSTR1", date(2020, 1, 11), None, TODAY).sentence.lower()


def test_the_route_is_scoped_and_asserts_a_named_client():
    import routers.compliance_ops as R
    src = inspect_source = __import__("inspect").getsource(R.gst_filing_bar)
    assert 'rbac("compliance", "read")' in src and "filter_by_client(current_user, rows)" in src
    assert "assert_client_access(current_user, client_id)" in inspect_source
