"""A filing walk-through can end by recording the return as filed in PracticeSync, marked as a simulation (POST-A-649).

The owner's decision of the night of 6 to 7 December 2026 (IST): no real client's data is in the product until real filing
exists, so finishing a walk-through should leave the books as a real filing would, with the month locked and the deadline
closed, under a reference that says on its face that nothing reached the authority. These tests hold how that is done:
  * through the module's GENUINE status door (the one a CA uses after filing on the portal), never a second path;
  * with the honest SIM-NOT-FILED reference as the acknowledgement, and the day the CA finished it (today, unless stated);
  * only for a return a CA has approved, of the client named, by a person who may approve the module's returns;
  * never when the filing-simulation switch is off, and never for a flow the framework does not have, which says so;
  * every walk-through can record (slice 3, 7-12-2026: GSTR-9 through the GST status door and the return of income through
    its acknowledgement, each with the reference in the field the door keeps it in);
  * the TDS statement, the PF return, the ESI payment and the MCA forms record NOTHING here since 17-12-2026 (POST-A-476): their
    walk-throughs were retired because no software can file them, so each is recorded only through its own screen.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.filing_demo as fd
import routers.gst_workspace as gw
from core.ist_clock import ist_today
from services.filing_demo.common import honest_reference
from tests._route_answer import answer

PARTNER = {"id": "u1", "auth_user_id": "a1", "firm_id": "F", "role": "Partner"}
RETURN = {"id": "ret-0001-abcd", "client_id": "C", "status": "ca_approved"}


@pytest.fixture
def door(monkeypatch):
    """The genuine GSTR-3B and GSTR-1 status doors, recorded instead of run."""
    calls = []

    def fake(name):
        def _door(*, return_id, current_user, body):
            calls.append((name, return_id, body))
            return {"success": True, "data": {"id": return_id, "status": body.status, "arn": body.arn}, "error": None}
        return _door
    monkeypatch.setattr(gw, "update_gstr3b_status", fake("gstr3b"))
    monkeypatch.setattr(gw, "update_gstr1_status", fake("gstr1"))
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: dict(RETURN, id=rid) if rid == RETURN["id"] else {})
    monkeypatch.setattr(fd, "assert_client_access", lambda user, cid: None)
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "true")
    return calls


def _record(flow="gstr3b", **kw):
    flow = kw.pop("flow", flow)
    body = fd.RecordRequest(client_id=kw.pop("client_id", "C"), ref=kw.pop("ref", {"return_id": RETURN["id"]}), **kw)
    return fd.record(flow, body, current_user=PARTNER)


@pytest.mark.parametrize("flow", ["gstr1", "gstr3b"])
def test_it_records_through_the_genuine_door_with_the_honest_reference(door, flow):
    out = _record(flow)
    assert out["success"] is True
    (name, rid, body), = door
    assert name == flow and rid == RETURN["id"]
    assert body.status == "submitted" and body.ca_approved is True
    assert body.arn == honest_reference(flow, RETURN["id"]) and body.arn.startswith("SIM-NOT-FILED-")
    assert body.filed_date == ist_today().isoformat()
    assert out["data"]["simulated"] is True and out["data"]["transmitted"] is False
    assert "Nothing was sent to the GST portal" in out["data"]["recorded"]


def test_the_day_it_was_finished_is_the_day_stated(door):
    _record(filed_date="2025-11-20")
    assert door[0][2].filed_date == "2025-11-20"


def _refused(status, words, **kw):
    with pytest.raises(HTTPException) as e:
        _record(**kw)
    assert e.value.status_code == status and words in str(e.value.detail)


def test_switched_off_it_records_nothing(door, monkeypatch):
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "false")
    _refused(409, "switched off")
    assert not door


def test_a_flow_the_framework_does_not_have_records_nothing(door):
    _refused(422, "cannot record a filing", flow="gstr4")
    assert not door


def test_a_person_who_may_not_approve_the_modules_returns_records_nothing(door, monkeypatch):
    monkeypatch.setattr(fd, "can_user", lambda user, resource, action: action != "approve")
    _refused(403, "permissions")
    assert not door


def test_only_an_approved_return_of_the_named_client_is_recorded(door, monkeypatch):
    with pytest.raises(HTTPException) as e:
        _record(client_id="OTHER")
    assert e.value.status_code == 404
    with pytest.raises(HTTPException):
        _record(ref={"return_id": "somebody-elses"})
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: dict(RETURN, status="draft"))
    _refused(409, "Approve it first")
    assert not door


def test_a_refusal_from_the_door_is_the_answer(door, monkeypatch):
    def refuses(**_asked):
        raise HTTPException(status_code=422, detail="The filing date is before the period ends.")
    monkeypatch.setattr(gw, "update_gstr3b_status", refuses)
    _refused(422, "The filing date is before the period ends.")


def test_the_server_says_which_walk_throughs_may_record(monkeypatch):
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "true")
    caps = fd.capabilities(current_user=PARTNER)["data"]
    assert caps["recordable"] == ["gstr1", "gstr3b", "gstr9", "itr"] and caps["real_filing"] is False
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "false")
    assert fd.capabilities(current_user=PARTNER)["data"]["recordable"] == []


@pytest.mark.parametrize("flow", ["tds", "pf", "esi", "mca"])
def test_a_retired_walk_through_records_nothing_and_says_there_is_none(door, monkeypatch, flow):
    """No software can file a TDS statement, a PF return, an ESI payment or an MCA form, so the owner retired their
    walk-throughs on 16-12-2026 (POST-A-476): none is offered, built or recorded here. Each is recorded through its own screen,
    after the CA files it on the portal."""
    import routers.mca_workspace as mw
    import routers.payroll as pr
    import routers.tds_workspace as tw
    touched = []
    for module, name in ((tw, "update_return_status"), (pr, "record_ecr_filed"), (pr, "record_remittance"),
                         (mw, "complete_filing")):
        monkeypatch.setattr(module, name, lambda *a, _n=name, **k: touched.append(_n))
    _refused(422, f"There is no {flow} walk-through", flow=flow)
    assert not door and not touched
    caps = fd.capabilities(current_user=PARTNER)["data"]
    assert flow not in caps["flows"] and flow not in caps["recordable"]
    out = answer(fd.preview, flow, fd.PreviewRequest(client_id="C", ref={}), current_user=PARTNER)
    assert out["success"] is False and out["status_code"] == 404 and "Unknown filing demo" in out["error"]


def test_a_gstr9_is_recorded_through_the_gst_status_door_and_only_as_a_gstr9(door, monkeypatch):
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: dict(RETURN, id=rid))
    out = _record("gstr9")
    (name, rid, body), = door
    assert name == "gstr1" and body.status == "submitted" and body.arn == honest_reference("gstr9", RETURN["id"])
    assert "annual return" in out["data"]["recorded"]


def test_one_table_holds_gstr1_and_gstr9_and_each_walk_through_records_only_its_own(monkeypatch):
    """`_the_record` reads gstr1_returns for both, and a GSTR-9 row named to the GSTR-1 walk-through (or the other way round)
    is not found, so it is never recorded as the other return."""
    rows = {"g1": {"id": "g1", "client_id": "C", "status": "ca_approved", "return_type": "gstr1"},
            "g9": {"id": "g9", "client_id": "C", "status": "ca_approved", "return_type": "gstr9"}}

    class _Q:
        def __init__(self, rid=None): self.rid = rid
        def select(self, *_): return self
        def eq(self, col, val):
            return _Q(val) if col == "id" else self
        def limit(self, *_): return self
        def execute(self):
            return type("R", (), {"data": [rows[self.rid]] if self.rid in rows else []})()

    class _DB:
        def table(self, name):
            assert name == "gstr1_returns"
            return _Q()
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase", lambda: _DB())
    assert fd._the_record("gstr9", "g9", "F")["id"] == "g9" and fd._the_record("gstr9", "g1", "F") == {}
    assert fd._the_record("gstr1", "g1", "F")["id"] == "g1" and fd._the_record("gstr1", "g9", "F") == {}


FILING = {"id": "fil-0001-abcd", "client_id": "C"}


@pytest.fixture
def filings(monkeypatch):
    """The ITR acknowledgement door, recorded instead of run."""
    import routers.itr_workspace as iw
    calls = []
    monkeypatch.setattr(iw, "record_acknowledgement",
                        lambda **kw: calls.append(("itr", kw)) or {"success": True, "data": {"status": "filed"}, "error": None})
    monkeypatch.setattr(fd, "assert_client_access", lambda user, cid: None)
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "true")
    return calls


def test_a_return_of_income_is_recorded_through_its_acknowledgement(filings, monkeypatch):
    from domain.income_tax.itr_workflow import MAY_BECOME_FILED
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: dict(FILING, status=sorted(MAY_BECOME_FILED)[0]))
    out = _record("itr", ref={"filing_id": FILING["id"]}, filed_date="2026-10-31")
    (name, kw), = filings
    assert name == "itr" and kw["filing_id"] == FILING["id"]
    assert kw["req"].acknowledgement_number == honest_reference("itr", FILING["id"]) and kw["req"].filing_date == "2026-10-31"
    assert "income-tax portal" in out["data"]["recorded"]


def test_a_return_of_income_still_in_review_is_not_recorded(filings, monkeypatch):
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: dict(FILING, status="draft"))
    with pytest.raises(HTTPException) as e:
        _record("itr", ref={"filing_id": FILING["id"]})
    assert e.value.status_code == 409 and not filings
