"""A TDS statement is built from the books and kept in one request, so no figure in it came from a browser (POST-B-328).

WHAT WAS WRONG
    The two screens that build a quarter's statement asked the server for it and then sent the answer back to be saved: `POST /returns` stored whatever totals and whatever deductees the
    request carried. The statement a CA approves and records as filed was therefore what a browser said it was. The GST returns stopped working that way with POST-A-619.

WHAT THIS HOLDS
    * `POST /returns/build` keeps the build's own totals, deductees and findings, and answers the build with the row it is in;
    * the rules of the plain save are the rules of this one, because it IS that save: a statement recorded as filed is refused, an approval of earlier figures is taken back;
    * the salary statement asks payroll's permission too, as its own door does, and another client's quarter is refused.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.tds_workspace as ws
from domain.tds.deductor import Deductor

_THE_REAL_ONE = ws.tds_deductor_service.deductor_for
PARTNER = {"id": "u1", "auth_user_id": "a1", "firm_id": "f1", "role": "Partner", "email": "p@f.test"}
CLIENT = "c-1"
PAN = "ABCPK1234F"


def _built(form, tax=1_000):
    return {"form": form, "deductees": [{"deductee_pan": PAN, "deductee_name": "Kiran", "tds_paise": tax}], "total_tds_deducted_paise": tax, "total_tds_deposited_paise": tax - 100,
            "deductee_count": 1, "validation_errors": ["Rs 1 is not yet deposited."], "ca_review_required": True}


@pytest.fixture
def world(monkeypatch):
    asked = []
    monkeypatch.setattr(ws, "_MOCK_RETURNS", {})
    monkeypatch.setattr(ws, "_USE_MOCK", True)
    monkeypatch.setattr(ws, "log_event", lambda *a, **k: None)
    figures = {"tax": 1_000}
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: object())
    monkeypatch.setattr(ws.tds_deductor_service, "deductor_for", lambda _db, _firm, _client, *, tan=None, **_typed: Deductor(tan or "MUMA12345B", "A client", PAN, "Mumbai"))

    def build(_db, firm_id, client_id, return_type, year, quarter, who):
        asked.append((return_type, client_id, year, quarter, who.tan))
        return _built(return_type, figures["tax"])
    monkeypatch.setattr(ws.tds_return_service, "statement_from_books", build)
    return asked, figures


def _build(key="26Q", user=PARTNER, **over):
    return ws.build_and_keep_return(ws.BuildReturnRequest(client_id=CLIENT, financial_year="2026-27", quarter="Q1", return_type=key, **over), user)["data"]


@pytest.mark.parametrize("key", ["24Q", "26Q", "27Q"])
def test_what_is_kept_is_the_servers_own_build(world, key):
    asked, _ = world
    got = _build(key)
    assert asked == [(key, CLIENT, "2026-27", "Q1", "MUMA12345B")]
    (row,) = ws._MOCK_RETURNS.values()
    assert (row["return_type"], row["total_deductions_paise"], row["total_deposits_paise"], row["deductee_count"]) == (key, 1_000, 900, 1)
    assert row["fvu_json"]["deductees"][0]["deductee_pan"] == PAN and row["validation_errors"] == ["Rs 1 is not yet deposited."]
    assert got["saved"] == {"id": row["id"], "status": "pending"} and got["form"] == key


def test_building_again_takes_back_an_approval_and_a_filed_statement_is_refused(world):
    _asked, figures = world
    first = _build()["saved"]["id"]
    ws._MOCK_RETURNS[first].update({"status": "ca_approved", "ca_approved_by": "u1"})
    figures["tax"] = 2_000
    again = _build()["saved"]
    assert again == {"id": first, "status": "pending"} and ws._MOCK_RETURNS[first]["ca_approved_by"] is None and ws._MOCK_RETURNS[first]["total_deductions_paise"] == 2_000
    ws._MOCK_RETURNS[first].update({"status": "filed", "prn": "123456789012345"})
    figures["tax"] = 3_000
    with pytest.raises(HTTPException) as refused:
        _build()
    assert refused.value.status_code == 409 and "has already been filed (PRN 123456789012345)" in refused.value.detail and ws._MOCK_RETURNS[first]["total_deductions_paise"] == 2_000


def test_the_salary_statement_asks_payrolls_permission_and_the_others_do_not(world):
    asked, _ = world
    no_payroll = {**PARTNER, "role": "Executive"}
    with pytest.raises(HTTPException) as refused:
        _build("24Q", no_payroll)
    assert refused.value.status_code == 403 and "lists every employee's pay" in refused.value.detail and not asked and not ws._MOCK_RETURNS
    assert _build("26Q", no_payroll)["saved"]["id"]


def test_the_deductor_typed_on_the_form_reaches_the_build(world):
    asked, _ = world
    _build(tan="PNEK12345C")
    assert asked[0][-1] == "PNEK12345C"


def test_a_deductor_nobody_recorded_is_named_and_nothing_is_built_or_kept(world, monkeypatch):
    asked, _ = world
    from services import tds_deductor_service as real
    monkeypatch.setattr(real, "deductor_sources", lambda *_: ({}, {"legal_name": "A client", "pan": "ABCPK1234F", "city": "Mumbai"}))
    monkeypatch.setattr(ws, "tds_deductor_service", real)
    monkeypatch.setattr(real, "deductor_for", _THE_REAL_ONE)
    with pytest.raises(HTTPException) as refused:
        _build()
    assert refused.value.status_code == 422 and "TAN" in refused.value.detail and not asked and not ws._MOCK_RETURNS
    assert _build(tan="MUMA12345B")["saved"]["id"] and asked[0][-1] == "MUMA12345B"


@pytest.mark.parametrize("key", ["24Q", "26Q", "27Q"])
def test_each_statement_is_built_by_its_own_builder(monkeypatch, key):
    from services import tds_return_service as books
    for form in ("24q", "26q", "27q"):
        monkeypatch.setattr(books, f"tds_{form}_from_books", lambda *a, _form=form: {"form": _form, "asked": a[1:]})
    who = Deductor("MUMA12345B", "A client", PAN, "Mumbai")
    assert books.statement_from_books(None, "f1", CLIENT, key, "2026-27", "Q1", who) == {
        "form": key.lower(), "asked": ("f1", CLIENT, "2026-27", "Q1", "MUMA12345B", "A client", PAN, "Mumbai")}


def test_another_clients_quarter_is_refused_before_anything_is_built(world, monkeypatch):
    asked, _ = world

    def not_yours(user, client_id):
        raise HTTPException(404, "Client not found")
    monkeypatch.setattr(ws, "assert_client_access", not_yours)
    with pytest.raises(HTTPException):
        _build()
    assert not asked and not ws._MOCK_RETURNS


def test_what_the_books_refuse_is_said_and_nothing_is_kept(world, monkeypatch):
    def refuse(*_a):
        raise ValueError("Q5 is not a quarter.")
    monkeypatch.setattr(ws.tds_return_service, "statement_from_books", refuse)
    with pytest.raises(HTTPException) as refused:
        _build()
    assert (refused.value.status_code, refused.value.detail) == (422, "Q5 is not a quarter.") and not ws._MOCK_RETURNS
