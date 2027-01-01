"""The home page's "Upcoming Deadlines" is the server's statutory calendar, built from the dates in force (POST-A-635).

THE RULES UNDER TEST
    * the rows are the engine's dates in force: a recorded extension moves a row, and a quarterly filer's or an audited
      assessee's case is named in words where the row shows another;
    * nothing past is listed, nearest first, at most the number asked for, and the ITR and GSTR-9 rows are the next ones;
    * the route answers for India's day and asks the compliance read permission;
    * the browser builds no statutory date: the home page reads the route.
"""
from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path

from domain.compliance import due_date_extensions as R
from domain.compliance import statutory_calendar as C
from routers import compliance as Cr

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"


def _names(today: date, limit: int = 20) -> dict[str, dict]:
    return {r["name"]: r for r in C.upcoming(today, limit)}


def test_the_rows_are_the_engines_dates_and_a_case_that_depends_on_the_client_says_so():
    rows = _names(date(2026, 12, 9))
    assert rows["GSTR-1 (Nov 2026)"]["due_date"] == "2026-12-11" and rows["GSTR-3B (Nov 2026)"]["due_date"] == "2026-12-20"
    assert "monthly filer" in rows["GSTR-3B (Nov 2026)"]["one_case"]
    assert rows["Advance Tax — 3rd (75%)"]["due_date"] == "2026-12-15" and rows["Advance Tax — 3rd (75%)"]["one_case"] is None
    assert rows["GSTR-9 Annual Return (FY 2025-26)"]["due_date"] == "2026-12-31"
    assert rows["TDS Return Q3"]["due_date"] == "2027-01-31"
    itr = rows["ITR (FY 2026-27)"]
    assert itr["due_date"] == "2027-07-31" and "31 Oct 2027" in itr["one_case"] and "31 Aug 2027" in itr["one_case"]


def test_a_recorded_extension_moves_the_home_pages_row(monkeypatch):
    e = R.Extension(obligation_type="GSTR3B", covers_from=date(2026, 11, 1), covers_to=date(2026, 11, 1),
                    extended_due_date=date(2026, 12, 27), notification="n", notification_date=date(2026, 12, 1), source="s",
                    read_on=date(2026, 12, 1), also_moves=frozenset())
    monkeypatch.setattr(R, "EXTENSIONS", (e,))
    assert _names(date(2026, 12, 9))["GSTR-3B (Nov 2026)"]["due_date"] == "2026-12-27"


def test_nothing_past_nearest_first_and_the_next_itr_and_gstr9():
    for today in (date(2026, 4, 1), date(2026, 7, 31), date(2026, 8, 1), date(2026, 12, 31), date(2027, 1, 1), date(2027, 3, 31)):
        rows = C.upcoming(today, 6)
        assert len(rows) == 6 and all(r["days_left"] >= 0 for r in rows), today
        assert [r["due_date"] for r in rows] == sorted(r["due_date"] for r in rows), today
        every = _names(today)
        assert sum(n.startswith("ITR") for n in every) == 1 and sum(n.startswith("GSTR-9") for n in every) == 1, today
    assert "ITR (FY 2025-26)" in _names(date(2026, 7, 31)) and "ITR (FY 2026-27)" in _names(date(2026, 8, 1))
    assert "GSTR-9 Annual Return (FY 2025-26)" in _names(date(2026, 12, 31))
    assert "GSTR-9 Annual Return (FY 2026-27)" in _names(date(2027, 1, 1))


def test_the_route_answers_for_indias_day_and_asks_the_compliance_read_permission(monkeypatch):
    import core.ist_clock as clock
    monkeypatch.setattr(clock, "ist_today", lambda: date(2026, 12, 9))
    out = Cr.statutory_calendar(limit=3, current_user={"firm_id": "f", "role": "Executive"})["data"]
    assert out["today"] == "2026-12-09" and [r["name"] for r in out["rows"]] == [
        "GSTR-1 (Nov 2026)", "Advance Tax — 3rd (75%)", "GSTR-3B (Nov 2026)"]
    assert 'rbac("compliance_record", "read")' in inspect.getsource(Cr.statutory_calendar)


def test_the_home_page_builds_no_statutory_date_and_reads_the_route():
    page = (WEB / "app/DashboardContent.tsx").read_text(encoding="utf-8")
    assert "getUpcomingDeadlines" not in page and "api.compliance.statutoryCalendar(" in page
    for day in (", 11)", ", 20)", ", 31)", ", 15)"):
        assert "new Date(" not in page or day not in page, f"a statutory day built in the browser: {day}"
    client = (WEB / "lib/api/index.ts").read_text(encoding="utf-8")
    assert "/api/compliance/statutory-calendar?limit=" in client
