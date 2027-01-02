"""What a supplier was credited earlier in the year than the client's books came here (POST-B-139, migration 874).

THE LIMITS OF SECTION 194 ARE THE YEAR'S (s.194C(5)'s proviso: the aggregate credited or paid "during the financial year"). A client whose
books came here in October had six months nothing here could see, so a supplier long over the limit was paid with nothing withheld. The CA
records the figure; the year counts it, the tax on it is credited (s.200), and no statement built here carries it.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from core.auth import get_current_user
from tests.test_a_typed_deduction_that_names_its_supplier_shares_the_suppliers_year import (  # noqa: F401  (app_db is the fixture)
    CLIENT, DAY, EXEC, FIRM, FY, OTHER, OTHER_CLIENT, PAN, PARTNER, SECOND, SUPPLIER, _bill, _engine, _post, _supplier, _threshold, app_db)

ITS_CLIENTS = {"F1": ["C1"]}
ITS_MEMBERS = {"F1": ["u2"]}


EARLIER = "/api/tds-workspace/earlier-in-the-year"
UP_TO = "2026-05-31"


@pytest.fixture
def books(app_db, monkeypatch):  # noqa: F811
    import datetime as dt

    import routers.tds_carried_in as route
    from services import vendor_tds_carried_in_service as svc
    app, db = app_db
    app.include_router(route.router)
    monkeypatch.setattr(route, "_db", lambda: db)
    events = []
    monkeypatch.setattr(route, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(svc, "ist_today", lambda: dt.date(2026, 10, 1))
    return app, db, events


def _call(app, method, path=EARLIER, user=PARTNER, **kw):
    app.dependency_overrides[get_current_user] = lambda: user
    return getattr(TestClient(app, raise_server_exceptions=False), method)(path, **kw)


def _record(app, user=PARTNER, **over):
    body = {"client_id": CLIENT, "vendor_id": SUPPLIER, "financial_year": FY, "section": "194J(B)", "credited_paise": 60_000_00,
            "tds_paise": 0, "up_to": UP_TO, **over}
    return _call(app, "put", user=user, json=body)


def _aggregate(db, vendor=SUPPLIER, section="194J(B)", **kw):
    from services import vendor_tds
    return vendor_tds.aggregate_so_far(db, firm_id=FIRM, vendor_id=vendor, section=section, on_date=DAY, client_id=CLIENT, vendor_pan=PAN, **kw)


# ── what it does to the tax ────────────────────────────────────────────────────────────────────────────────────────

def test_a_limit_crossed_before_the_books_came_is_crossed_here(books):
    """Rs 40,000 here is under the yearly limit on its own. With what was credited before, the year is over it and the whole year is charged."""
    app, db, _ = books
    _supplier(db)
    before, now = _threshold() - 10_000_00, 40_000_00
    assert _post(app, vendor_id=SUPPLIER, payment_amount_paise=now).json()["data"]["tds_paise"] == 0
    db.table("tds_deductions").delete().eq("firm_id", FIRM).execute()
    assert _record(app, credited_paise=before).status_code == 200
    d = _post(app, vendor_id=SUPPLIER, payment_amount_paise=now).json()["data"]
    expected = _engine(now, prior=before)
    assert expected.applies and d["tds_paise"] == min(expected.tds_paise, now) > 0


def test_the_tax_deducted_before_is_credited_and_the_sentence_says_what_it_counted(books):
    app, db, _ = books
    from services import vendor_tds
    _supplier(db)
    before, tax = _threshold() + 50_000_00, 10_000_00
    _record(app, credited_paise=before, tds_paise=tax)
    w = vendor_tds.resolve_resident_tds(db.rows("vendors")[0], "194J(B)", 40_000_00, DAY, FIRM, db, client_id=CLIENT)
    assert (w.fy_prior_paise, w.fy_prior_tds_paise) == (before, tax)
    assert "credited up to 31 May 2026, before the books came here" in w.why and "₹10,000 deducted" in w.why


def test_it_counts_for_the_section_it_was_recorded_under_and_the_year_it_was_recorded_for(books):
    app, db, _ = books
    _supplier(db)
    _record(app, credited_paise=80_000_00)
    assert _aggregate(db).carried_in_base_paise == 80_000_00
    assert _aggregate(db, section="194C").carried_in_base_paise == 0
    from services import vendor_tds
    next_year = vendor_tds.aggregate_so_far(db, firm_id=FIRM, vendor_id=SUPPLIER, section="194J(B)", on_date="2027-06-15", client_id=CLIENT, vendor_pan=PAN)
    assert (next_year.base_paise, next_year.carried_in_base_paise) == (0, 0)


def test_two_records_of_one_payee_share_it(books):
    """POST-A-444: one PAN is one payee, so what one of its two records was credited before counts in the person's year once."""
    app, db, _ = books
    _supplier(db)
    _supplier(db, SECOND)
    _record(app, credited_paise=80_000_00, tds_paise=8_000_00)
    for vendor in (SUPPLIER, SECOND):
        agg = _aggregate(db, vendor)
        assert (agg.base_paise, agg.tds_paise, agg.carried_in_base_paise) == (80_000_00, 8_000_00, 80_000_00), vendor


@pytest.mark.parametrize("window, counted, known", [
    (("2026-04-01", "2027-03-31"), 80_000_00, True),      # it ran over every day the figure covers
    (("2026-06-01", "2027-03-31"), 0, True),              # it had not begun
    (("2026-05-01", "2027-03-31"), 0, False),             # it ran over some of them: how much was used then is not known
])
def test_a_certificates_limit_is_used_up_only_by_what_is_known_to_fall_in_its_days(books, window, counted, known):
    app, db, _ = books
    _supplier(db)
    _record(app, credited_paise=80_000_00)
    agg = _aggregate(db, window=window)
    assert (agg.base_in_window_paise, agg.carried_in_window_known) == (counted, known)
    assert agg.base_paise == 80_000_00, "the year's limit counts it whatever the certificate ran over"


# ── the list ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_list_names_the_supplier_and_the_bills_the_figure_counts_twice(books):
    app, db, _ = books
    _supplier(db)
    _bill(db, "B1", 12_000_00, day="2026-05-31")
    _bill(db, "B2", 7_000_00, day="2026-06-01")                  # after the last day the figure covers
    _bill(db, "B3", 5_000_00, day="2026-05-10", section="194C")   # another section's year
    _bill(db, "B4", 9_000_00, day="2026-05-10", status="cancelled")
    _record(app, credited_paise=80_000_00)
    answer = _call(app, "get", params={"client_id": CLIENT, "financial_year": FY}).json()["data"]
    [row] = answer["rows"]
    assert row["vendor_name"] == f"Supplier {SUPPLIER}"
    assert row["also_recorded_here"] == {"count": 1, "credited_paise": 12_000_00}
    offered = {s["section"] for s in answer["sections"]}
    assert {"194C", "194H"} <= offered and not {"194I(A)", "194I(B)", "195", "192", "194B"} & offered, offered


def test_recording_again_replaces_and_taking_off_removes_and_both_are_logged(books):
    app, db, events = books
    _supplier(db)
    _record(app, credited_paise=80_000_00)
    _record(app, credited_paise=90_000_00, note="  As per Tally  ")
    [row] = db.rows("vendor_tds_carried_in")
    assert (row["credited_paise"], row["note"]) == (90_000_00, "As per Tally")
    assert _call(app, "delete", f"{EARLIER}/{row['id']}", params={"client_id": CLIENT}).status_code == 200
    assert db.rows("vendor_tds_carried_in") == [] and _aggregate(db).base_paise == 0
    assert [(a[1], a[3]) for a, _k in events] == [("vendor_tds_carried_in", "save"), ("vendor_tds_carried_in", "save"), ("vendor_tds_carried_in", "delete")]
    assert _call(app, "delete", f"{EARLIER}/{row['id']}", params={"client_id": CLIENT}).status_code == 404


@pytest.mark.parametrize("over, says", [
    ({"section": "194I(A)"}, "month by month"), ({"section": "194B"}, "no limit on the year"), ({"section": "192"}, ""),
    ({"up_to": "2027-04-01"}, "has to be in 2026-27"), ({"up_to": "2026-11-01"}, "has not come yet"),
    ({"tds_paise": 60_000_01}, "cannot be more than"), ({"vendor_id": OTHER}, "not one of this client's suppliers")])
def test_what_cannot_be_recorded_is_refused_in_words(books, over, says):
    app, db, _ = books
    _supplier(db)
    r = _record(app, **over)
    assert r.status_code in (404, 422) and says in str(r.json()["detail"]), r.json()
    assert db.rows("vendor_tds_carried_in") == []


def test_another_clients_supplier_and_a_non_resident_are_refused(books):
    app, db, _ = books
    _supplier(db, client=OTHER_CLIENT)
    assert _record(app).status_code == 404
    _supplier(db, SECOND, residential_status="non_resident")
    r = _record(app, vendor_id=SECOND)
    assert r.status_code == 422 and "Section 195" in r.json()["detail"]


def test_who_may_record_and_who_may_take_off(books, monkeypatch):
    import routers.tds_carried_in as route
    app, db, _ = books
    _supplier(db)
    reviewer = {**EXEC, "role": "Reviewer"}
    assert _record(app, user=reviewer).status_code == 403
    assert _record(app, user=EXEC).status_code == 200
    row = db.rows("vendor_tds_carried_in")[0]
    assert _call(app, "delete", f"{EARLIER}/{row['id']}", user=EXEC, params={"client_id": CLIENT}).status_code == 403

    def _out_of_reach(*_a, **_k):
        raise HTTPException(status_code=403, detail="Not your client")
    monkeypatch.setattr(route, "assert_client_access", _out_of_reach)
    for r in (_record(app), _call(app, "get", params={"client_id": CLIENT, "financial_year": FY}),
              _call(app, "delete", f"{EARLIER}/{row['id']}", params={"client_id": CLIENT})):
        assert r.status_code == 403
    assert len(db.rows("vendor_tds_carried_in")) == 1


def test_a_supplier_with_such_a_figure_is_not_deleted_for_good():
    """The row cascades from the supplier, so a permanent delete would drop a figure the year's tax rests on without saying so."""
    import routers.vendors as vendors
    assert "vendor_tds_carried_in" in vendors._PRIVILEGED_VENDOR_DEPENDENCY_TABLES

