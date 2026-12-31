"""The GSTR-9 draft is the server's own working, saved only when the year's returns are all furnished (POST-A-648's GSTR-9 step).

THE RULES UNDER TEST
    * the draft is built here from the year's own returns (`gstr9_service.build`) and never from figures a screen sends; its headline
      figures are Table 4N's (taxable value and each head of tax, the total the sum of the heads and cess);
    * while any month lacks a furnished GSTR-1 or GSTR-3B the save is refused, naming those months in the builder's own words, because
      the portal opens GSTR-9 only then (CGST Act s.44 with Rule 80(1));
    * the registration is resolved by the server (the primary where none is named) and the caller's access to the client is asked.
"""
from __future__ import annotations

import inspect

import pytest
from fastapi import HTTPException

import routers.gst_workspace as W
from models import gst_workspace_requests
from services.gst_workspace import annual_desk
from tests import seams

USER = {"id": "u-1", "firm_id": "f-1", "role": "Partner", "auth_user_id": "a-1", "email": "p@f.in"}
ROW_4N = {"code": "4N", "label": "Supplies and advances on which tax is to be paid (H + M above)", "txval_paise": 10_00_000_00,
          "igst_paise": 60_000_00, "cgst_paise": 30_000_00, "sgst_paise": 30_000_00, "cess_paise": 1_000_00}


class _Reg:
    gstin = "27AAACA1234A1ZK"


@pytest.fixture()
def wired(monkeypatch):
    seen = {}
    seams.put(monkeypatch, "gst_workspace", "assert_client_access", lambda user, cid, **k: seen.setdefault("access", cid))
    import services.client_gst_registration_service as regs
    monkeypatch.setattr(regs, "resolve", lambda db, firm, client, gstin: seen.setdefault("asked_gstin", gstin) and _Reg() or _Reg())
    monkeypatch.setattr(annual_desk, "save_gstr9", lambda *, data, current_user: seen.setdefault("saved", data) and {"success": True})
    import services.gstr9_service as svc
    import services.late_credit_service as late
    monkeypatch.setattr(late, "beside_the_figures", lambda db, firm, client, fy, gstin: {"itc_availed_next_fy": f"The books of {gstin} hold a late bill."})
    # The year's draft holds no annual figures unless a test says so (POST-A-630).
    monkeypatch.setattr(svc, "saved_figures",
                        lambda db, firm, client, fy, gstin: seen.setdefault("figures_gstin", gstin) and seen.get("saved_figures"))
    return seen

#: Table 15's seven rows, which the form asks for in every year (POST-B-098).
TABLE_15 = ["15A", "15B", "15C", "15D", "15E", "15F", "15G"]


def _working(monkeypatch, *, complete: bool, gaps=None):
    import services.gstr9_service as svc
    def build(db, firm, client, *, financial_year, gstin, inputs=None):
        _working.inputs = inputs
        return {"financial_year": financial_year, "gstin": gstin, "tables": {"4": [ROW_4N]}, "hsn": [], "months": [],
                "gaps": gaps or [], "is_complete": complete, "source": "consolidated"}
    monkeypatch.setattr(svc, "build", build)


def test_an_incomplete_year_is_refused_naming_the_months_outstanding(monkeypatch, wired):
    _working(monkeypatch, complete=False, gaps=[
        "This year's monthly returns are not all filed, so what follows is a consolidation of PART of the year. "
        "GSTR-1 outstanding: 032026. GSTR-3B outstanding: 022026, 032026. The portal opens FORM GSTR-9 once every one of them is "
        "furnished (CGST Act s.44 with Rule 80(1))."])
    with pytest.raises(HTTPException) as e:
        W.save_gstr9_working(gst_workspace_requests.GSTR9FromWorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    assert e.value.status_code == 422
    assert "cannot be saved yet" in e.value.detail and "GSTR-1 outstanding: 032026." in e.value.detail
    assert "GSTR-3B outstanding: 022026, 032026." in e.value.detail and "saved" not in wired


def test_a_complete_year_saves_the_servers_working_with_table_4n_as_its_headline(monkeypatch, wired):
    _working(monkeypatch, complete=True)
    W.save_gstr9_working(gst_workspace_requests.GSTR9FromWorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    saved = wired["saved"]
    assert wired["access"] == "c-1" and wired["asked_gstin"] is None, "the registration is the server's choice when none is named"
    assert (saved.client_id, saved.financial_year, saved.gstin) == ("c-1", "2025-26", "27AAACA1234A1ZK")
    assert saved.total_taxable_paise == 10_00_000_00
    assert (saved.total_igst_paise, saved.total_cgst_paise, saved.total_sgst_paise) == (60_000_00, 30_000_00, 30_000_00)
    assert saved.total_tax_paise == 60_000_00 + 30_000_00 + 30_000_00 + 1_000_00
    assert saved.payload_json["tables"] == {"4": [ROW_4N]} and saved.summary_json["headline_row"] == "4N"


def test_the_route_takes_no_computed_figure_only_the_cas_annual_ones_and_asks_who_may_compute():
    """POST-A-630: the draft's figures are still the server's own working; what a request may add is the CA's annual figures for
    the rows the monthly returns do not carry (6A1, Table 6B's split, 8C, 8H1), which the builder takes as inputs and checks."""
    assert set(gst_workspace_requests.GSTR9FromWorkingIn.model_fields) == {"client_id", "financial_year", "gstin", "figures"}
    assert set(gst_workspace_requests.GSTR9FiguresIn.model_fields) == {"refund_claimed", "refund_sanctioned", "refund_rejected", "refund_pending", "demand_confirmed", "demand_paid",
                                                     "demand_pending", "itc_inputs", "itc_capital_goods", "itc_input_services", "itc_availed_next_fy",
                                                  "itc_of_preceding_fy", "igst_imports_availed_next_fy", "late_fee_paid",
                                                  "itc_reversed_next_fy", "itc_of_year_availed_next_fy", "differential_tax_paid",
                                                  *(f"rcm_{who}_{use}" for who in ("unregistered", "registered")
                                                    for use in ("inputs", "capital_goods", "input_services"))}
    assert 'rbac("gst", "compute")' in inspect.getsource(W.save_gstr9_working)
    assert 'rbac("gst", "compute")' in inspect.getsource(W.compute_gstr9_with_figures)


HEADS = {"igst_paise": 1_000_00, "cgst_paise": 2_000_00, "sgst_paise": 2_000_00, "cess_paise": 0}


def test_figures_sent_are_built_into_the_draft_and_kept_on_it(monkeypatch, wired):
    _working(monkeypatch, complete=True)
    figures = gst_workspace_requests.GSTR9FiguresIn(itc_of_preceding_fy=gst_workspace_requests.GSTR9HeadsIn(**HEADS), itc_availed_next_fy=gst_workspace_requests.GSTR9HeadsIn(cgst_paise=5))
    W.save_gstr9_working(gst_workspace_requests.GSTR9FromWorkingIn(client_id="c-1", financial_year="2025-26", figures=figures), USER)
    inputs = _working.inputs
    assert inputs.itc_of_preceding_fy == HEADS and inputs.itc_availed_next_fy["cgst_paise"] == 5
    assert inputs.itc_inputs is None and inputs.igst_imports_availed_next_fy is None, "a figure not sent is not stated, never nil"
    assert wired["saved"].summary_json["ca_figures"] == figures.stored()


def test_with_none_sent_the_drafts_own_figures_are_used(monkeypatch, wired):
    _working(monkeypatch, complete=True)
    wired["saved_figures"] = {"itc_inputs": HEADS}
    W.save_gstr9_working(gst_workspace_requests.GSTR9FromWorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    assert _working.inputs.itc_inputs == HEADS and _working.inputs.itc_capital_goods is None
    assert wired["saved"].summary_json["ca_figures"] == {"itc_inputs": HEADS}
    # The draft read is the registration's the return is saved under.
    assert wired["figures_gstin"] == _Reg.gstin


def test_the_working_tab_reads_the_drafts_figures_with_no_body_to_send(monkeypatch, wired):
    """The read the tab's button makes (GET) builds with the registration's draft figures and lists the rows the form asks for."""
    _working(monkeypatch, complete=False)
    wired["saved_figures"] = {"itc_inputs": HEADS}
    got = W.compute_gstr9(client_id="c-1", financial_year="2025-26", gstin=None, current_user=USER)["data"]
    assert got["figures_from"] == "saved draft" and got["figures"] == {"itc_inputs": HEADS}
    assert _working.inputs.itc_inputs == HEADS and wired["figures_gstin"] == _Reg.gstin
    assert [r["code"] for r in got["figure_rows"]] == ["6A1", "6B(1)", "6B(2)", "6B(3)", "8C", "8H1", "12", "13", "14", *TABLE_15, "19"]
    said = {r["code"]: r.get("books_say") for r in got["figure_rows"]}
    assert said["8C"] == f"The books of {_Reg.gstin} hold a late bill." and said["6A1"] is None, "said beside the box, for the registration asked"


def test_the_working_says_where_its_figures_came_from(monkeypatch, wired):
    _working(monkeypatch, complete=False)
    sent = W.compute_gstr9_with_figures(gst_workspace_requests.GSTR9WorkingIn(client_id="c-1", financial_year="2025-26",
                                                         figures=gst_workspace_requests.GSTR9FiguresIn(itc_inputs=gst_workspace_requests.GSTR9HeadsIn(**HEADS))), USER)
    assert sent["data"]["figures_from"] == "sent" and sent["data"]["figures"] == {"itc_inputs": HEADS}
    none = W.compute_gstr9_with_figures(gst_workspace_requests.GSTR9WorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    assert none["data"]["figures_from"] == "none" and none["data"]["figures"] == {} and _working.inputs.itc_inputs is None
    wired["saved_figures"] = {"itc_availed_next_fy": HEADS}
    kept = W.compute_gstr9_with_figures(gst_workspace_requests.GSTR9WorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    assert kept["data"]["figures_from"] == "saved draft" and _working.inputs.itc_availed_next_fy == HEADS


def test_a_negative_figure_is_refused_at_the_door():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        gst_workspace_requests.GSTR9HeadsIn(igst_paise=-1)


def test_the_draft_figures_are_read_from_the_years_gstr9_row():
    from services import gstr9_service as svc
    from tests.test_bank_matching import FakeDB
    db = FakeDB()
    db.store["gstr1_returns"] = [
        {"id": "r1", "firm_id": "f-1", "client_id": "c-1", "financial_year": "2025-26", "return_type": "gstr9",
         "gstin": "27AAACA1234A1ZK", "summary_json": {"ca_figures": {"itc_inputs": HEADS}}},
        {"id": "r2", "firm_id": "f-2", "client_id": "c-1", "financial_year": "2025-26", "return_type": "gstr9",
         "gstin": "27AAACA1234A1ZK", "summary_json": {"ca_figures": {"itc_capital_goods": HEADS}}},
        {"id": "r3", "firm_id": "f-1", "client_id": "c-1", "financial_year": "2025-26", "return_type": "gstr9",
         "gstin": "29AAACA1234A1ZG", "summary_json": {"ca_figures": {"itc_input_services": HEADS}}}]
    assert svc.saved_figures(db, "f-1", "c-1", "2025-26", "27AAACA1234A1ZK") == {"itc_inputs": HEADS}
    # Another registration's draft holds its own figures, not this one's.
    assert svc.saved_figures(db, "f-1", "c-1", "2025-26", "29AAACA1234A1ZG") == {"itc_input_services": HEADS}
    assert svc.saved_figures(db, "f-1", "c-1", "2025-26", "07AAACA1234A1ZM") is None
    assert svc.saved_figures(db, "f-1", "c-1", "2024-25", "27AAACA1234A1ZK") is None
    assert svc.inputs_from({"itc_inputs": {"igst_paise": 7}}).itc_inputs == {"igst_paise": 7, "cgst_paise": 0, "sgst_paise": 0,
                                                                             "cess_paise": 0}



def test_the_rows_asked_for_follow_the_years_form():
    from services import gstr9_service as svc
    assert [r["code"] for r in svc.figure_rows("2023-24")] == ["6B(1)", "6B(2)", "6B(3)", "8C", "12", "13", "14", *TABLE_15, "19"]
    assert [r["code"] for r in svc.figure_rows("2024-25")] == ["6A1", "6B(1)", "6B(2)", "6B(3)", "8C", "8H1", "12", "13", "14", *TABLE_15, "19"]
    credit = {"tables": {"6": [{"code": "6C+6D", "igst_paise": 0, "cgst_paise": 90_00, "sgst_paise": 90_00, "cess_paise": 0}]}}
    asked = svc.figure_rows("2025-26", credit)
    assert {r["key"] for r in asked} == {*svc.FIGURE_KEYS, *svc.TABLE_15_KEYS}
    assert [r["code"] for r in asked][4:10] == ["6C(1)", "6C(2)", "6C(3)", "6D(1)", "6D(2)", "6D(3)"]
    assert next(r for r in asked if r["code"] == "19")["heads"] == ["cgst_paise", "sgst_paise"], "section 47(2) is charged under two Acts"
    # A part stated before is still offered after the credit it split has gone, so it can be taken away.
    kept = svc.figure_rows("2025-26", None, {"rcm_registered_inputs": HEADS})
    assert [r["code"] for r in kept][4:7] == ["6D(1)", "6D(2)", "6D(3)"]


def test_a_stored_figure_that_is_not_a_figure_is_left_out_on_the_way_back_in():
    """Found by the independent review of 19-12-2026 (IST): the plain save route takes any dict, so a draft can carry an entry that is
    not one of the form's keys, or heads that are not whole non-negative paise. Read back, such an entry is not a figure: its row reads
    as not stated (a named gap), and the working does not fail."""
    from services import gstr9_service as svc
    from tests.test_bank_matching import FakeDB
    db = FakeDB()
    db.store["gstr1_returns"] = [
        {"id": "r1", "firm_id": "f-1", "client_id": "c-1", "financial_year": "2025-26", "return_type": "gstr9",
         "gstin": "27AAACA1234A1ZK", "summary_json": {"ca_figures": {
             "itc_inputs": HEADS, "itc_capital_goods": {"igst_paise": -5, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0},
             "itc_input_services": "garbage", "not_a_row": HEADS,
             "itc_availed_next_fy": {"igst_paise": 1.5, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0}}}}]
    assert svc.saved_figures(db, "f-1", "c-1", "2025-26", "27AAACA1234A1ZK") == {"itc_inputs": HEADS}
    db.store["gstr1_returns"][0]["summary_json"] = {"ca_figures": {"itc_input_services": "garbage"}}
    assert svc.saved_figures(db, "f-1", "c-1", "2025-26", "27AAACA1234A1ZK") is None
