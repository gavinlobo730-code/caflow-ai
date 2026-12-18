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

USER = {"id": "u-1", "firm_id": "f-1", "role": "Partner", "auth_user_id": "a-1", "email": "p@f.in"}
ROW_4N = {"code": "4N", "label": "Supplies and advances on which tax is to be paid (H + M above)", "txval_paise": 10_00_000_00,
          "igst_paise": 60_000_00, "cgst_paise": 30_000_00, "sgst_paise": 30_000_00, "cess_paise": 1_000_00}


class _Reg:
    gstin = "27AAACA1234A1ZK"


@pytest.fixture()
def wired(monkeypatch):
    seen = {}
    monkeypatch.setattr(W, "_USE_MOCK", False)
    monkeypatch.setattr(W, "assert_client_access", lambda user, cid, **k: seen.setdefault("access", cid))
    import core.supabase_client as sc
    import services.client_gst_registration_service as regs
    monkeypatch.setattr(sc, "get_supabase", lambda: object())
    monkeypatch.setattr(regs, "resolve", lambda db, firm, client, gstin: seen.setdefault("asked_gstin", gstin) and _Reg() or _Reg())
    monkeypatch.setattr(W, "save_gstr9", lambda data, user: seen.setdefault("saved", data) and {"success": True})
    return seen


def _working(monkeypatch, *, complete: bool, gaps=None):
    import services.gstr9_service as svc
    monkeypatch.setattr(svc, "build", lambda db, firm, client, *, financial_year, gstin, inputs=None: {
        "financial_year": financial_year, "gstin": gstin, "tables": {"4": [ROW_4N]}, "hsn": [], "months": [],
        "gaps": gaps or [], "is_complete": complete, "not_built": {}, "source": "consolidated"})


def test_an_incomplete_year_is_refused_naming_the_months_outstanding(monkeypatch, wired):
    _working(monkeypatch, complete=False, gaps=[
        "This year's monthly returns are not all filed, so what follows is a consolidation of PART of the year. "
        "GSTR-1 outstanding: 032026. GSTR-3B outstanding: 022026, 032026. The portal opens FORM GSTR-9 once every one of them is "
        "furnished (CGST Act s.44 with Rule 80(1))."])
    with pytest.raises(HTTPException) as e:
        W.save_gstr9_working(W.GSTR9FromWorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    assert e.value.status_code == 422
    assert "cannot be saved yet" in e.value.detail and "GSTR-1 outstanding: 032026." in e.value.detail
    assert "GSTR-3B outstanding: 022026, 032026." in e.value.detail and "saved" not in wired


def test_a_complete_year_saves_the_servers_working_with_table_4n_as_its_headline(monkeypatch, wired):
    _working(monkeypatch, complete=True)
    W.save_gstr9_working(W.GSTR9FromWorkingIn(client_id="c-1", financial_year="2025-26"), USER)
    saved = wired["saved"]
    assert wired["access"] == "c-1" and wired["asked_gstin"] is None, "the registration is the server's choice when none is named"
    assert (saved.client_id, saved.financial_year, saved.gstin) == ("c-1", "2025-26", "27AAACA1234A1ZK")
    assert saved.total_taxable_paise == 10_00_000_00
    assert (saved.total_igst_paise, saved.total_cgst_paise, saved.total_sgst_paise) == (60_000_00, 30_000_00, 30_000_00)
    assert saved.total_tax_paise == 60_000_00 + 30_000_00 + 30_000_00 + 1_000_00
    assert saved.payload_json["tables"] == {"4": [ROW_4N]} and saved.summary_json["headline_row"] == "4N"


def test_the_route_takes_no_figures_and_asks_who_may_compute():
    assert set(W.GSTR9FromWorkingIn.model_fields) == {"client_id", "financial_year", "gstin"}
    assert 'rbac("gst", "compute")' in inspect.getsource(W.save_gstr9_working)
