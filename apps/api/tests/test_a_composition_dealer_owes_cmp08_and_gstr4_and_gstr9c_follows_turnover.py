"""The compliance calendar owes each GST client the returns its registration type and turnover call for (POST-B-099).

THE RULES UNDER TEST (CGST Rules 2017, stored, read 18-12-2026)
    * rule 62(1)(i): a person paying tax under section 10 furnishes FORM GST CMP-08 for each quarter "till the 18th day of the month
      succeeding such quarter";
    * rule 62(1)(ii) with the proviso Notification 12/2024-Central Tax inserted: FORM GSTR-4 for the year by 30 April, and by 30 June
      "for a financial year from FY 2024-25 onwards";
    * rule 80(1): a person paying tax under section 10 is not among those who furnish GSTR-9, and the monthly returns are for others,
      so a composition dealer's calendar holds no GSTR-1, GSTR-3B, PMT-06 or GSTR-9;
    * rule 80(3): GSTR-9C "along with the annual return" where the aggregate turnover of the year "exceeds five crore rupees"; with no
      turnover recorded it is not generated, and for a year that has ended the generation names that;
    * a stale deadline a change of registration type leaves behind is reconciled as a frequency switch's is: removed when untouched,
      named when work is on it.
"""
from __future__ import annotations

from datetime import date

import pytest

import services.compliance_obligation_service as svc
from services import compliance_engine as ce


@pytest.mark.parametrize("end, due", [((2025, 6), date(2025, 7, 18)), ((2025, 9), date(2025, 10, 18)),
                                      ((2025, 12), date(2026, 1, 18)), ((2026, 3), date(2026, 4, 18))])
def test_cmp08_is_due_on_the_18th_of_the_month_after_the_quarter(end, due):
    assert ce.cmp08_due_date(*end) == due


def test_gstr4_moves_from_30_april_to_30_june_from_fy_2024_25():
    assert ce.gstr4_due_date(2024) == date(2024, 4, 30)      # FY 2023-24
    assert ce.gstr4_due_date(2025) == date(2025, 6, 30)      # FY 2024-25
    assert ce.gstr4_due_date(2027) == date(2027, 6, 30)      # FY 2026-27


def _types(specs):
    return [s["obligation_type"] for s in specs]


def test_a_composition_dealer_owes_four_cmp08s_and_a_gstr4_and_nothing_a_regular_person_files():
    specs = svc._gst_obligations("2025-26", ce.QUARTERLY, "27", None, "composition", True)
    assert _types(specs) == ["CMP08", "CMP08", "CMP08", "CMP08", "GSTR4"]
    assert [s["due_date"] for s in specs] == ["2025-07-18", "2025-10-18", "2026-01-18", "2026-04-18", "2026-06-30"]
    assert specs[0]["period_label"] == "CMP-08 Apr-Jun 2025" or specs[0]["period_label"].startswith("CMP-08 ")
    assert specs[-1]["period_start"] == "2025-04-01" and specs[-1]["period_end"] == "2026-03-31"
    late = svc._gst_obligations("2025-26", ce.MONTHLY, "27", date(2025, 11, 5), "composition")
    assert _types(late) == ["CMP08", "CMP08", "GSTR4"], "a quarter that ended before the registration is not owed"


def test_a_regular_person_keeps_the_monthly_set_and_owes_gstr9c_only_above_five_crore():
    plain = svc._gst_obligations("2025-26", ce.MONTHLY, "27", None, "regular", None)
    assert "GSTR9C" not in _types(plain) and _types(plain).count("GSTR9") == 1 and _types(plain).count("GSTR1") == 12
    assert "GSTR9C" not in _types(svc._gst_obligations("2025-26", ce.MONTHLY, "27", None, None, False))
    big = svc._gst_obligations("2025-26", ce.MONTHLY, "27", None, "regular", True)
    nine_c = [s for s in big if s["obligation_type"] == "GSTR9C"]
    assert len(nine_c) == 1 and nine_c[0]["due_date"] == "2026-12-31"


def test_gstr9c_follows_the_recorded_turnover_and_never_a_guess():
    assert svc.gstr9c_owed(None) is None
    assert svc.gstr9c_owed(5_00_00_000_00) is False, "Rule 80(3) asks above five crore, not at it"
    assert svc.gstr9c_owed(5_00_00_000_01) is True


def test_the_profile_names_an_unrecorded_turnover_only_for_a_year_that_has_ended(monkeypatch):
    monkeypatch.setattr(svc, "_USE_MOCK", False)
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda cid, firm_id=None: {"gst_registration_type": "regular"})
    import core.supabase_client as sc
    import services.client_gst_turnover_service as t
    monkeypatch.setattr(sc, "get_supabase", lambda: object())
    monkeypatch.setattr(t, "turnover_for_fy", lambda db, f, c, fy: None)
    monkeypatch.setattr(svc, "ist_today", lambda: date(2026, 12, 18))
    kind, owed, gap = svc.gst_return_profile("c-1", "f-1", "2025-26")
    assert (kind, owed) == ("regular", None) and "GSTR-9C for FY 2025-26 is not on the calendar" in gap
    assert svc.gst_return_profile("c-1", "f-1", "2026-27")[2] is None, "the current year's turnover is not yet known"
    monkeypatch.setattr(t, "turnover_for_fy", lambda db, f, c, fy: 6_00_00_000_00)
    assert svc.gst_return_profile("c-1", "f-1", "2025-26") == ("regular", True, None)
    monkeypatch.setattr(svc.client_repo, "find_by_id", lambda cid, firm_id=None: {"gst_registration_type": "composition"})
    assert svc.gst_return_profile("c-1", "f-1", "2025-26") == ("composition", None, None)


def test_a_composition_dealers_untouched_monthly_and_annual_rows_are_removed_and_a_worked_one_is_named(monkeypatch):
    removed = []
    monkeypatch.setattr(svc.compliance_records_repo, "soft_delete", lambda rid, **k: removed.append(rid))
    specs = svc._gst_obligations("2025-26", ce.QUARTERLY, "27", None, "composition")
    existing = [
        {"id": "r-1", "obligation_type": "GSTR1", "period_start": "2025-04-01", "period_end": "2025-04-30", "status": "Not Started"},
        {"id": "r-2", "obligation_type": "GSTR9", "period_start": "2025-04-01", "period_end": "2026-03-31", "status": "Not Started"},
        {"id": "r-3", "obligation_type": "GSTR3B", "period_start": "2025-05-01", "period_end": "2025-05-31", "status": "In Progress",
         "period_label": "GSTR-3B May 2025"},
        {"id": "r-4", "obligation_type": "CMP08", "period_start": "2025-04-01", "period_end": "2025-06-30", "status": "Not Started"},
    ]
    seen3, blocked, gaps = svc._reconcile_stale_gst_obligations("f-1", "c-1", "2025-26", specs, existing, owns_the_gst_leg=True)
    assert removed == ["r-1", "r-2"]
    assert ("CMP08", "2025-04-01", "2025-06-30") in seen3, "the CMP-08 already on file matches and is kept"
    assert ("GSTR3B", "2025-05-01") in blocked and "registration type" in gaps[0] and "GSTR-3B May 2025" in gaps[0]
