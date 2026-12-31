"""A GST RETURN IS BUILT FROM THE BOOKS AND KEPT AS THE PERIOD'S DRAFT BY THE SERVER, IN ONE REQUEST (POST-A-619).

WHAT WAS WRONG (found 4-12-2026, built 12-12-2026, IST). The GST screens asked the server to build GSTR-1 or GSTR-3B from
the books and then wrote the row themselves over PostgREST, so rbac() and the person's own permission grid never ran on
the save of the draft a return is approved and filed from: only row security and the role tiers judged it. The rules the
browser's save carried (a filed return is refused, an approved one changes only in the hands of someone who may approve
and its approval is voided, a GSTR-1 is validated only when it has no error and no gap, the cash and credit-ledger columns
are the build's, a ledger block missing a part leaves the row as it was) now live in the server's build-and-keep, and this
file holds them there. `apps/web/scripts/a-filed-gst-return-locks-its-period.test.ts` holds that the browser sends the
build to this door and writes neither table itself.

The build is stubbed: what is under test is the keeping, and the build has its own tests. The stub answers in the build's
own shape, including a QRMP quarter keyed on its first month (GST-11), so the period kept is shown to be the build's.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.gst_workspace as gw
from services.gst_workspace import annual_desk, gstr1_desk, gstr3b_desk
from domain.gst import credit_ledger as cl
from domain.gst.credit_ledger import CreditBalance
from services.gst_from_books import books_returns
from tests import _answers_checked, _gst_answers
from tests.e2e_harness import FakeDB, wire_e2e

FIRM = "firm-1"
CLIENT = "client-1"
ITS_CLIENTS = {FIRM: [CLIENT]}
ITS_MEMBERS = {FIRM: ["u2"]}
GSTIN = "27AAPFU0939F1ZV"          # checksum-valid (tests/fixtures/gstin.json)
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1", "email": "p@f.test", "role": "Partner"}
A_WARNING = _gst_answers.problem("a warning", severity="warning")
EXECUTIVE = {"id": "u2", "firm_id": FIRM, "auth_user_id": "u2", "email": "e@f.test", "role": "Executive"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    wire_e2e(monkeypatch, d, [gw])
    monkeypatch.setattr(annual_desk.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    return d


def _ledger(closing_igst=365396165):
    o = cl.OpeningCredit(balance=CreditBalance(igst_paise=365496165), source=cl.SOURCE_RECORDED, window_start="2026-04-01")
    return cl.ledger_block(o, closing=CreditBalance(igst_paise=closing_igst), window_end="2026-06-30")


def _stub_3b(monkeypatch, period="042026", ledger=None, net_tax=1000):
    working = _gst_answers.gstr3b()["working"]
    built = _gst_answers.gstr3b(
        period=period, gstin=GSTIN, payload={"gstin": GSTIN, "ret_period": period},
        working={**working, "net_payable": {**working["net_payable"], "igst_paise": net_tax, "cgst_paise": 0, "sgst_paise": 0,
                                            "rcm_cash_paise": 250, "challan_total_paise": net_tax + 250}},
        validation_errors=[], validation_warnings=[A_WARNING],
        tax_liability_paise=5000, itc_claimed_paise=4000, net_tax_paise=net_tax,
        rcm_cash_paise=250, cash_payable_paise=net_tax + 250,
        credit_ledger=_ledger() if ledger is None else ledger)
    monkeypatch.setattr(books_returns, "gstr3b_from_books_endpoint", lambda *, req, current_user: built)
    return built


def _stub_1(monkeypatch, errors=(), gaps=()):
    built = _gst_answers.gstr1(period="042026", gstin=GSTIN, payload={"b2b": []}, validation_errors=list(errors), validation_warnings=[], payload_gaps=list(gaps))
    monkeypatch.setattr(books_returns, "gstr1_from_books_endpoint", lambda *, req, current_user: built)


def _build_3b(user=PARTNER, period="052026"):
    return gw.build_and_keep_gstr3b(gstr3b_desk.FromBooksRequest(client_id=CLIENT, period=period), current_user=user)


def _build_1(user=PARTNER):
    return gw.build_and_keep_gstr1(gstr1_desk.GSTR1FromBooksRequest(client_id=CLIENT, period="042026"), current_user=user)


def test_a_gstr3b_build_is_kept_as_a_draft_under_the_period_the_build_answers(db, monkeypatch):
    _stub_3b(monkeypatch, period="042026")
    res = _build_3b(period="052026")             # a QRMP quarter asked for by its second month
    rows = db.rows("gstr3b_returns")
    assert len(rows) == 1
    row = rows[0]
    assert row["period"] == "042026", "a quarter is kept under its first month, never the month asked for (GST-11)"
    assert row["status"] == "draft" and row["gstin"] == GSTIN and row["client_id"] == CLIENT
    assert res["data"]["saved"] == {"id": row["id"], "status": "draft", "revised": False}
    # The figures, the cash columns and the ledger are the build's, as the browser's save wrote them.
    assert (row["tax_liability_paise"], row["itc_claimed_paise"], row["net_tax_paise"]) == (5000, 4000, 1000)
    assert row["net_igst_paise"] == 1000 and row["rcm_cash_paise"] == 250 and row["cash_payable_paise"] == 1250
    assert row["credit_closing_igst_paise"] == 365396165 and row["credit_closing_as_of"] == "2026-06-30"
    assert row["validation_errors"] == [A_WARNING]


def test_a_second_build_revises_the_same_row(db, monkeypatch):
    _stub_3b(monkeypatch)
    first = _build_3b()["data"]["saved"]["id"]
    _stub_3b(monkeypatch, net_tax=7)
    res = _build_3b()
    rows = db.rows("gstr3b_returns")
    assert len(rows) == 1 and rows[0]["id"] == first and rows[0]["net_tax_paise"] == 7
    assert res["data"]["saved"]["revised"] is True


def test_a_filed_return_is_refused_and_left_as_it_was(db, monkeypatch):
    _stub_3b(monkeypatch)
    _build_3b()
    db.rows("gstr3b_returns")[0]["status"] = "submitted"
    _stub_3b(monkeypatch, net_tax=7)
    with pytest.raises(HTTPException) as e:
        _build_3b()
    assert e.value.status_code == 422
    assert "has already been filed and cannot be changed" in e.value.detail
    assert db.rows("gstr3b_returns")[0]["net_tax_paise"] == 1000


def test_an_approved_return_is_rebuilt_only_by_someone_who_may_approve_and_loses_its_approval(db, monkeypatch):
    _stub_3b(monkeypatch)
    _build_3b()
    row = db.rows("gstr3b_returns")[0]
    row.update({"status": "ca_approved", "ca_approved_by": "u1", "ca_approved_at": "2026-05-20T10:00:00"})
    with pytest.raises(HTTPException) as e:
        _build_3b(user=EXECUTIVE)
    assert e.value.status_code == 403 and "only someone who may approve GST returns" in e.value.detail
    assert db.rows("gstr3b_returns")[0]["status"] == "ca_approved"
    _build_3b(user=PARTNER)
    row = db.rows("gstr3b_returns")[0]
    assert row["status"] == "draft" and row["ca_approved_by"] is None and row["ca_approved_at"] is None


def test_a_ledger_block_missing_a_part_leaves_what_the_row_records(db, monkeypatch):
    _stub_3b(monkeypatch)
    _build_3b()
    broken = dict(_ledger(closing_igst=7))
    broken.pop("closing")
    _stub_3b(monkeypatch, ledger=broken, net_tax=9)
    _build_3b()
    row = db.rows("gstr3b_returns")[0]
    assert row["net_tax_paise"] == 9, "the return itself is still kept"
    assert row["credit_closing_igst_paise"] == 365396165, "never half a ledger, never a zero"
    _answers_checked.forgive()        # the builder never gives half a ledger: this one was put there on purpose


@pytest.mark.parametrize("errors,gaps,status", [
    ((), (), "validated"),
    ((_gst_answers.problem("duplicate invoice number"),), (), "draft"),
    ((), ({"kind": "b2b", "reference_no": "INV-1", "reason": "not carried", "withheld": True},), "draft"),
])
def test_a_gstr1_is_validated_only_with_no_error_and_no_gap(db, monkeypatch, errors, gaps, status):
    _stub_1(monkeypatch, errors=errors, gaps=gaps)
    res = _build_1()
    row = db.rows("gstr1_returns")[0]
    assert row["status"] == status and res["data"]["saved"]["status"] == status
    assert (row["validated_at"] is not None) is (status == "validated"), "a draft carries no validated date"


def test_a_filed_gstr1_is_refused(db, monkeypatch):
    _stub_1(monkeypatch)
    _build_1()
    db.rows("gstr1_returns")[0]["status"] = "submitted"
    with pytest.raises(HTTPException) as e:
        _build_1()
    assert e.value.status_code == 422 and "GSTR-1 for 042026 has already been filed" in e.value.detail


def test_both_doors_ask_the_compute_permission():
    import inspect

    import main
    want = {"/api/gst-workspace/gstr3b/build", "/api/gst-workspace/gstr1/build"}
    seen = {r.path for r in main.app.routes if getattr(r, "path", None) in want and "POST" in getattr(r, "methods", ())}
    assert seen == want
    for fn in (gw.build_and_keep_gstr3b, gw.build_and_keep_gstr1):
        assert 'rbac("gst", "compute")' in inspect.getsource(fn)
