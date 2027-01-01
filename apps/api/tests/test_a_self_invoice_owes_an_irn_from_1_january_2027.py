"""From 1 January 2027 a self-invoice owes an IRN, and the missing-IRN list and the IRN record take it (POST-A-711).

THE TEXTS, stored and quoted below: Notification 04/2026-Central Tax substitutes the supply limb of Notification 13/2020-Central
Tax with four clauses, (iii) a supply received from an unregistered person on which the recipient pays tax on reverse charge and
(iv) an import of services among them, "on the first day of January, 2027"; Notification 05/2026-Central Tax item 67 gives FORM
GST INV-01 schema 1.2's supply types RCMDOM and RCMIMP; GSTN advisory 688 says the IRPs take both from 15 December 2026 for
documents dated then or later, voluntarily until 31 December.

WHAT IS HELD: the scope by the document's own date (none before 1 January 2027, voluntary from 15 December, the ordinary
turnover limb from 1 January); the supply type from the supplier's recorded residence, an unrecorded one named; a self-invoice on
the missing-IRN list with the IRP's thirty days, until a live IRN record names it; and the record route's refusals.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.einvoice as router
import services.irn_worklist_service as svc
from domain.gst import irn_scope, irn_worklist as wl
from tests.e2e_harness import FakeDB

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
CRORE = 1_00_00_000 * 100
FIRM, CLIENT, VENDOR = "FIRM-S", "CLI-S", "VEN-S"


def _text(*parts: str) -> str:
    return " ".join((SOURCES.joinpath(*parts)).read_text(encoding="utf-8").split())


# ── the texts ─────────────────────────────────────────────────────────────────

def test_the_three_texts_say_what_the_module_holds():
    n04 = _text("gst-notifications", "04-2026-central-tax.txt")
    assert ("(iii) supply of goods or services or both received from an unregistered person where the tax is payable on reverse "
            "charge basis by the recipient of such goods or services or both; or (iv) import of services") in n04
    assert "This notification shall come into force on the first day of January, 2027" in n04
    n05 = _text("gst-notifications", "05-2026-central-tax.txt")
    assert "RCMDOM: Domestic supply from unregistered person under RCM" in n05
    assert "RCMIMP: Import of services" in n05
    a688 = _text("gstn-advisories", "advisory-688-e-invoice-rcmdom-rcmimp-from-2027-01-01-2026-11-17.txt")
    assert "the system will accept documents dated 15 December 2026 or later" in a688
    assert "mandatory e-Invoicing for these two supply types would take effect from 1 January 2027 only" in a688
    assert irn_scope.SELF_INVOICE_SCOPE_FROM == "2027-01-01"
    assert irn_scope.SELF_INVOICE_IRP_ACCEPTS_FROM == "2026-12-15"
    assert irn_scope.SELF_INVOICE_SUPPLY_TYPES == ("RCMDOM", "RCMIMP")


# ── the scope, by the document's own date ─────────────────────────────────────

def _assess(day, aato=20 * CRORE, kind="RCMDOM"):
    return irn_scope.assess_self_invoice(document_date=day, irp_type=kind, highest_aato_paise=aato)


def test_before_15_december_2026_no_irn_is_owed_or_possible():
    a = _assess("2026-12-10")
    assert a.verdict == "not_required" and not a.supply_in_scope
    assert "voluntarily" not in a.reason


def test_from_15_to_31_december_it_is_voluntary_and_said_so():
    a = _assess("2026-12-20")
    assert a.verdict == "not_required"
    assert "voluntarily" in a.reason and "advisory 688" in a.reason


def test_from_1_january_2027_it_is_owed_above_the_limit():
    a = _assess("2027-01-01")
    assert a.verdict == "required" and a.supply_in_scope
    assert "Notification 04/2026-Central Tax" in a.supply_reason and "RCMDOM" in a.supply_reason


def test_the_person_limb_is_the_same_one_an_invoice_is_asked():
    assert _assess("2027-01-05", aato=4 * CRORE).verdict == "not_required"
    unknown = _assess("2027-01-05", aato=None)
    assert unknown.verdict == "not_known" and unknown.turnover_unknown
    assert irn_scope.TURNOVER_NOT_RECORDED in unknown.gaps


def test_an_import_of_services_is_named_as_such():
    a = _assess("2027-01-05", kind="RCMIMP")
    assert "import of services" in a.supply_reason and "RCMIMP" in a.supply_reason


def test_an_unknown_type_is_refused():
    with pytest.raises(ValueError):
        _assess("2027-01-05", kind="B2B")


@pytest.mark.parametrize("status,expected,gap", [
    ("non_resident", "RCMIMP", False), ("resident", "RCMDOM", False), (None, None, True), ("", None, True)])
def test_the_type_follows_the_suppliers_recorded_residence(status, expected, gap):
    kind, why = irn_scope.self_invoice_irp_type(status)
    assert kind == expected and bool(why) is gap


# ── the missing-IRN list ──────────────────────────────────────────────────────

TODAY = date(2027, 1, 20)


@pytest.fixture
def db():
    x = FakeDB()
    x.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Big Co", "legal_name": "Big Company Pvt Ltd"})
    x.seed("client_gst_turnover", {"firm_id": FIRM, "client_id": CLIENT, "financial_year": "2025-26",
                                   "aggregate_turnover_paise": 20 * CRORE})
    x.seed("vendors", {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Ramesh Transport",
                       "residential_status": "resident"})
    return x


def _self_invoice(db, no, day, **extra):
    return db.seed("rcm_documents", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "kind": "self_invoice", "document_no": no,
        "document_date": day, "taxable_paise": 1_00_000_00, "cgst_paise": 2_500_00, "sgst_paise": 2_500_00,
        "igst_paise": 0, "cess_paise": 0, "deleted_at": None, **extra})


def _list(db):
    return svc.worklist(db, FIRM, as_at=TODAY)


def test_a_self_invoice_from_january_with_no_irn_is_listed_with_its_clock(db):
    doc = _self_invoice(db, "RCM-SI/1", "2027-01-05")
    out = _list(db)
    rows = [r for r in out["invoices"] if r.get("document_kind") == "self_invoice"]
    assert len(rows) == 1
    r = rows[0]
    assert r["rcm_document_id"] == doc["id"] and r["invoice_id"] is None
    assert r["irp_supply_type"] == "RCMDOM" and r["supplier_name"] == "Ramesh Transport"
    assert r["total_paise"] == 1_05_000_00
    assert r["window"]["status"] == wl.WITHIN_WINDOW


def test_a_december_self_invoice_is_not_listed(db):
    _self_invoice(db, "RCM-SI/DEC", "2026-12-20")
    assert not [r for r in _list(db)["invoices"] if r.get("document_kind") == "self_invoice"]


def test_a_live_irn_record_naming_it_takes_it_off_and_a_cancelled_one_does_not(db):
    doc = _self_invoice(db, "RCM-SI/2", "2027-01-06")
    db.seed("einvoice_records", {"firm_id": FIRM, "client_id": CLIENT, "rcm_document_id": doc["id"],
                                 "irp_supply_type": "RCMDOM", "invoice_number": "RCM-SI/2", "invoice_date": "2027-01-06",
                                 "status": "cancelled", "irn": "c" * 64})
    assert [r for r in _list(db)["invoices"] if r.get("rcm_document_id") == doc["id"]]
    db.seed("einvoice_records", {"firm_id": FIRM, "client_id": CLIENT, "rcm_document_id": doc["id"],
                                 "irp_supply_type": "RCMDOM", "invoice_number": "RCM-SI/2", "invoice_date": "2027-01-06",
                                 "status": "generated", "irn": "a" * 64})
    assert not [r for r in _list(db)["invoices"] if r.get("rcm_document_id") == doc["id"]]


def test_a_payment_voucher_and_a_deleted_self_invoice_are_not_listed(db):
    _self_invoice(db, "RCM-PV/1", "2027-01-07", kind="payment_voucher")
    _self_invoice(db, "RCM-SI/DEL", "2027-01-07", deleted_at="2027-01-08T00:00:00+00:00")
    assert not [r for r in _list(db)["invoices"] if r.get("document_kind") == "self_invoice"]


def test_an_unrecorded_residence_is_said_once(db):
    db.seed("vendors", {"id": "VEN-U", "firm_id": FIRM, "client_id": CLIENT, "name": "Unknown Co", "residential_status": None})
    _self_invoice(db, "RCM-SI/3", "2027-01-08", vendor_id="VEN-U")
    _self_invoice(db, "RCM-SI/4", "2027-01-09", vendor_id="VEN-U")
    out = _list(db)
    assert out["caveats"].count(irn_scope.SELF_INVOICE_RESIDENCY_UNRECORDED) == 1


# ── the record route ──────────────────────────────────────────────────────────

class _Req:
    def __init__(self, **kw):
        self.client_id = CLIENT
        self.invoice_number = "RCM-SI/1"
        self.invoice_date = "2027-01-05"
        self.sales_invoice_id = None
        self.provider = "manual"
        self.gst_treatment = None
        self.lut_number = None
        self.rcm_document_id = "DOC-1"
        self.__dict__.update(kw)


USER = {"id": "U-1", "firm_id": FIRM, "role": "Partner"}


def _doc(day="2027-01-05", residence="resident"):
    return {"id": "DOC-1", "client_id": CLIENT, "kind": "self_invoice", "document_no": "RCM-SI/1", "document_date": day,
            "vendor": {"name": "Ramesh Transport", "residential_status": residence}}


@pytest.fixture
def route(monkeypatch):
    from domain.income_tax import einvoice_service
    from services import rcm_document_service
    made = []
    state = {"doc": _doc(), "live": None}
    monkeypatch.setattr(rcm_document_service, "self_invoice_for_irn", lambda db, **kw: state["doc"])
    monkeypatch.setattr(einvoice_service, "live_einvoice_for_self_invoice", lambda firm, doc: state["live"])
    monkeypatch.setattr(einvoice_service, "create_einvoice_record", lambda **kw: made.append(kw) or {"id": "R-1", **kw})
    monkeypatch.setattr("services.named_row_ownership.rcm_document_is_the_clients", lambda *a, **k: None, raising=False)
    return state, made


def _status(fn):
    with pytest.raises(HTTPException) as e:
        fn()
    return e.value.status_code, str(e.value.detail)


def test_a_record_for_a_self_invoice_carries_its_type(route):
    state, made = route
    out = router._create_self_invoice_record(_Req(), USER)
    assert made[0]["rcm_document_id"] == "DOC-1" and made[0]["irp_supply_type"] == "RCMDOM"
    assert made[0].get("sales_invoice_id") is None
    state["doc"] = _doc(residence="non_resident")
    router._create_self_invoice_record(_Req(), USER)
    assert made[1]["irp_supply_type"] == "RCMIMP"
    assert out is not None


def test_no_record_is_prepared_for_a_supplier_whose_residence_nobody_recorded(route):
    """The type is RCMDOM or RCMIMP by where the supplier is; RCMDOM was taken, with a note, until POST-A-998."""
    state, made = route
    state["doc"] = _doc(residence=None)
    code, said = _status(lambda: router._create_self_invoice_record(_Req(), USER))
    assert code == 422 and "Record the supplier's residential status" in said and made == []
    a = irn_scope.assess_self_invoice(document_date="2027-01-05", irp_type=None, highest_aato_paise=20 * CRORE)
    assert a.verdict == "required" and "RCMDOM or RCMIMP" in a.supply_reason, "an IRN is owed whichever it is"


def test_the_refusals(route):
    state, _made = route
    assert _status(lambda: router._create_self_invoice_record(_Req(sales_invoice_id="INV-1"), USER))[0] == 422
    assert _status(lambda: router._create_self_invoice_record(_Req(gst_treatment="regular"), USER))[0] == 422
    code, why = _status(lambda: router._create_self_invoice_record(_Req(invoice_number="OTHER"), USER))
    assert code == 422 and "RCM-SI/1" in why
    state["doc"] = _doc(day="2026-12-10")
    code, why = _status(lambda: router._create_self_invoice_record(_Req(invoice_date="2026-12-10"), USER))
    assert code == 422 and "15 December 2026" in why
    state["doc"] = _doc()
    state["live"] = {"id": "R-0", "status": "draft"}
    code, why = _status(lambda: router._create_self_invoice_record(_Req(), USER))
    assert code == 409 and "self-invoice" in why
    state["live"] = None
    state["doc"] = None              # the client's document, but not a self-invoice (a payment voucher)
    code, why = _status(lambda: router._create_self_invoice_record(_Req(), USER))
    assert code == 422 and "payment voucher" in why


def test_a_document_of_another_client_is_not_found_in_the_words_a_missing_one_gets():
    from services import named_row_ownership as own
    db = FakeDB()
    db.seed("rcm_documents", {"id": "rd-1", "firm_id": FIRM, "client_id": "OTHER-CLIENT", "deleted_at": None})
    db.seed("rcm_documents", {"id": "rd-2", "firm_id": FIRM, "client_id": CLIENT, "deleted_at": None})
    for named in ("rd-1", "rd-missing"):
        with pytest.raises(HTTPException) as e:
            own.rcm_document_is_the_clients(db, FIRM, CLIENT, named)
        assert e.value.status_code == 404 and e.value.detail == "That document was not found."
    own.rcm_document_is_the_clients(db, FIRM, CLIENT, "rd-2")


def test_the_create_route_hands_a_self_invoice_to_its_own_path():
    import inspect
    src = inspect.getsource(router.create_record)
    assert "if req.rcm_document_id:" in src and "_create_self_invoice_record(req, current_user)" in src
