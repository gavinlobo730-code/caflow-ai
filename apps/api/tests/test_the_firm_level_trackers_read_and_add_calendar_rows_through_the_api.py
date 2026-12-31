"""The firm-level /gst and /income-tax trackers read and add to the one deadline list through the API (POST-A-208, POST-B-326).

WHAT WAS WRONG
    Both trackers read `compliance_calendar` from the browser over PostgREST and the income-tax one inserted into it there too (POST-A-208
    moved both behind the API). That table was a second deadline list nothing kept in step with `compliance_records`, the one Deadlines,
    the hub, the health score and the risk engine read, so a return added on a tracker was on no other screen and a partner could be told
    two different things. The owner decided on 1-12-2026 that there is one list (POST-B-326): the trackers read and add obligations.

WHAT IS HELD (through the real routes over the obligation store)
    * the GST family lists GSTR-1, GSTR-3B and GSTR-9 and nothing else, the income-tax family only the ITR; a deleted obligation is not
      listed; a row carries the kind as `compliance_type`, the state in the three words (`filing_status`) and the acknowledgement as
      `arn_number`, the names the screens draw from;
    * only this firm's obligations, oldest due date first; a caller assigned to some clients reads only those (a Partner reads all);
    * adding a return creates an ordinary obligation NOT STARTED, keyed the way the generator keys one (so the generator never adds it
      again), with the form in the notes and a label in the generator's shape, for the caller's own client only (404 otherwise, nothing
      stored); a second for the same client, kind and period start is answered in a sentence (409), as is the database's own refusal;
    * a return type the trackers do not take, a day that is not one and a period that ends before it starts are 422s;
    * the reads and the add are asked of `compliance_record` read and write, and nothing names the retired calendar.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.compliance as comp
from repositories.compliance_records_repository import compliance_records_repo
from services import compliance_obligation_service as obligations
from tests import stores

FIRM = "firm-1"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "a1", "email": "p@f.test", "role": "Partner"}
EXEC = {"id": "u2", "firm_id": FIRM, "auth_user_id": "a2", "email": "e@f.test", "role": "Executive"}


@pytest.fixture
def world(monkeypatch):
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    audited = []
    monkeypatch.setattr(obligations, "_audit_timeline_generate", lambda firm, rec, actor, source="": audited.append((rec, source)))
    monkeypatch.setattr(comp, "assert_client_access", lambda user, cid, **k: None)

    def row(i, otype, due, client="c1", firm=FIRM, **extra):
        rec = {"id": i, "firm_id": firm, "client_id": client, "compliance_type": "GST", "obligation_type": otype,
               "period_label": f"{otype} April 2026", "period_start": "2026-04-01", "period_end": "2026-04-30", "due_date": due,
               "status": "Not Started", **extra}
        stores.COMPLIANCE_RECORDS_ROWS.append(rec)
        return rec
    row("r3", "GSTR3B", "2026-05-20"); row("r1", "GSTR1", "2026-05-11", status="Filed", acknowledgement_no="AA1")
    row("r9", "GSTR9", "2026-12-31", status="Not Required")
    row("t1", "TDS26Q", "2026-07-31"); row("i1", "ITR", "2026-07-31"); row("x1", "GSTR1", "2026-05-11", firm="firm-2")
    row("gone", "GSTR1", "2026-06-11", deleted_at="2026-06-01T00:00:00+00:00")
    world = type("W", (), {})()
    world.row, world.audited = row, audited
    yield world
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _rows(out):
    assert out["success"] is True, out
    return out["data"]


def _ids(out):
    return [r["id"] for r in _rows(out)]


def test_the_gst_family_lists_the_three_gst_returns_and_nothing_else_oldest_due_first(world):
    assert _ids(comp.calendar_tracker_rows(family="gst", current_user=PARTNER)) == ["r1", "r3", "r9"]


def test_a_row_carries_the_kind_the_state_and_the_acknowledgement_in_the_screens_words(world):
    rows = {r["id"]: r for r in _rows(comp.calendar_tracker_rows(family="gst", current_user=PARTNER))}
    assert (rows["r1"]["compliance_type"], rows["r1"]["filing_status"], rows["r1"]["arn_number"]) == ("GSTR1", "filed", "AA1")
    assert rows["r3"]["filing_status"] == "pending" and rows["r9"]["filing_status"] == "na"


def test_the_itr_family_lists_only_the_income_tax_return(world):
    assert _ids(comp.calendar_tracker_rows(family="itr", current_user=PARTNER)) == ["i1"]


def test_another_firms_and_a_deleted_obligation_are_never_listed(world):
    ids = _ids(comp.calendar_tracker_rows(family="gst", current_user=PARTNER))
    assert "x1" not in ids and "gone" not in ids


def test_a_caller_assigned_to_some_clients_reads_only_those(world, monkeypatch):
    world.row("r2c2", "GSTR1", "2026-06-11", client="c2")
    monkeypatch.setattr("core.authz.effective_client_ids", lambda u: {"c2"})
    assert _ids(comp.calendar_tracker_rows(family="gst", current_user=EXEC)) == ["r2c2"]
    monkeypatch.setattr("core.authz.effective_client_ids", lambda u: None)
    assert "r2c2" in _ids(comp.calendar_tracker_rows(family="gst", current_user=PARTNER))


def _add(user=PARTNER, **kw):
    body = {"client_id": "c1", "compliance_type": "ITR", "period_start": "2025-04-01", "period_end": "2026-03-31",
            "due_date": "2026-07-31", "notes": "ITR-3", **kw}
    return comp.add_calendar_entry(comp.CalendarEntryIn(**body), current_user=user)


def _added():
    return [r for r in stores.COMPLIANCE_RECORDS_ROWS if r.get("period_start") == "2025-04-01"]


def test_an_added_return_is_an_ordinary_obligation_not_started_with_the_form_and_is_audited(world):
    out = _add()
    assert out["success"] is True, out
    [rec] = _added()
    assert (rec["obligation_type"], rec["compliance_type"], rec["status"]) == ("ITR", "Income Tax", "Not Started")
    assert rec["notes"] == "ITR-3" and rec["firm_id"] == FIRM and rec["period_label"] == "ITR FY 2025-26"
    assert out["data"]["filing_status"] == "pending" and out["data"]["compliance_type"] == "ITR"
    [(audited, source)] = world.audited
    assert audited["id"] == rec["id"] and source == "added_by_hand"


def test_a_month_is_labelled_as_the_generator_labels_it(world):
    _add(compliance_type="GSTR1", period_start="2025-04-01", period_end="2025-04-30", due_date="2025-05-11", notes=None)
    [rec] = _added()
    assert rec["period_label"] == "GSTR-1 April 2025" and rec["compliance_type"] == "GST"


def test_a_blank_note_is_stored_as_none(world):
    _add(compliance_type="GSTR1", notes="  ")
    [rec] = _added()
    assert rec.get("notes") is None


def test_a_client_the_caller_may_not_reach_is_a_404_and_nothing_is_stored(world, monkeypatch):
    def refuse(user, cid, **k):
        raise HTTPException(status_code=404, detail="Not found")
    monkeypatch.setattr(comp, "assert_client_access", refuse)
    before = len(stores.COMPLIANCE_RECORDS_ROWS)
    with pytest.raises(HTTPException) as e:
        _add()
    assert e.value.status_code == 404 and len(stores.COMPLIANCE_RECORDS_ROWS) == before and world.audited == []


def test_a_return_already_on_the_list_is_answered_in_a_sentence_and_nothing_is_added(world):
    _add()
    with pytest.raises(HTTPException) as e:
        _add()
    assert e.value.status_code == 409 and "already has a ITR on the deadline list" in e.value.detail
    assert len(_added()) == 1 and len(world.audited) == 1


def test_the_databases_own_refusal_of_a_duplicate_is_a_sentence_too(world, monkeypatch):
    def boom(data):
        raise RuntimeError('{"code": "23505", "message": "duplicate key value violates unique constraint"}')
    monkeypatch.setattr(compliance_records_repo, "create", boom)
    with pytest.raises(HTTPException) as e:
        _add()
    assert e.value.status_code == 409 and "23505" not in e.value.detail and world.audited == []


@pytest.mark.parametrize("bad", [{"compliance_type": "TDS26Q"}, {"due_date": "31/07/2026"}, {"period_start": "2026-02-30"},
                                 {"period_start": "2026-04-01", "period_end": "2026-03-31"}])
def test_a_value_the_list_cannot_hold_is_refused(bad):
    with pytest.raises(ValidationError):
        comp.CalendarEntryIn(**{"client_id": "c1", "compliance_type": "ITR", "period_start": "2025-04-01",
                                "period_end": "2026-03-31", "due_date": "2026-07-31", **bad})


def test_the_routes_ask_the_right_permission_and_name_no_retired_table():
    src = Path(comp.__file__).read_text()
    tree = ast.parse(src)
    fns = {n.name: ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "rbac('compliance_record', 'read')" in fns["calendar_tracker_rows"]
    assert "rbac('compliance_record', 'write')" in fns["add_calendar_entry"]
    assert "rbac('compliance_record', 'write')" in fns["mark_calendar_entry_filed"]
    assert "assert_client_access" in fns["add_calendar_entry"] and "assert_client_access" in fns["mark_calendar_entry_filed"]
    assert "filter_by_client" in fns["calendar_tracker_rows"] and "fetch_all_ordered" in fns["calendar_tracker_rows"]
    assert "compliance_record_service.mark_filed" in fns["mark_calendar_entry_filed"]
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not [s for s in strings if s == "compliance_calendar"], "a route still names the retired calendar as a table"
