"""A filing walk-through can end by recording the return as filed in PracticeSync, marked as a simulation (POST-A-649).

The owner's decision of the night of 6 to 7 December 2026 (IST): no real client's data is in the product until real filing
exists, so finishing a walk-through should leave the books as a real filing would, with the month locked and the deadline
closed, under a reference that says on its face that nothing reached the authority. These tests hold how that is done:
  * through the module's GENUINE status door (the one a CA uses after filing on the portal), never a second path;
  * with the honest SIM-NOT-FILED reference as the acknowledgement, and the day the CA finished it (today, unless stated);
  * only for a return a CA has approved, of the client named, by a person who may approve the module's returns;
  * never when the filing-simulation switch is off, and never for a flow that cannot record yet, which says so.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.filing_demo as fd
import routers.gst_workspace as gw
from core.ist_clock import ist_today
from services.filing_demo.common import honest_reference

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


def test_a_flow_that_cannot_record_yet_says_so(door):
    _refused(422, "cannot record a filing yet", flow="itr")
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
    _refused(409, "Approve or finalise it first")
    assert not door


def test_a_refusal_from_the_door_is_the_answer(door, monkeypatch):
    monkeypatch.setattr(gw, "update_gstr3b_status",
                        lambda **kw: {"success": False, "data": None, "error": "The filing date is before the period ends."})
    out = _record()
    assert out == {"success": False, "data": None, "error": "The filing date is before the period ends."}


def test_the_server_says_which_walk_throughs_may_record(monkeypatch):
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "true")
    caps = fd.capabilities(current_user=PARTNER)["data"]
    assert caps["recordable"] == ["gstr1", "gstr3b", "tds", "pf", "esi"] and caps["real_filing"] is False
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "false")
    assert fd.capabilities(current_user=PARTNER)["data"]["recordable"] == []


RUN = {"id": "run-0001-abcd", "client_id": "C", "status": "finalized", "month": "2025-10", "total_esi_paise": 4_321_00}


@pytest.fixture
def doors(monkeypatch):
    """The TDS, PF and ESI genuine doors and the calendar's mark-filed, recorded instead of run."""
    import routers.compliance_ops as co
    import routers.payroll as pr
    import routers.tds_workspace as tw
    calls = []
    monkeypatch.setattr(tw, "update_return_status",
                        lambda **kw: calls.append(("tds", kw)) or {"success": True, "data": {"status": "filed"}, "error": None})
    monkeypatch.setattr(pr, "record_ecr_filed",
                        lambda **kw: calls.append(("pf", kw)) or {"success": True, "data": {"filing": {"id": "f1"}}, "error": None})
    monkeypatch.setattr(pr, "record_remittance",
                        lambda **kw: calls.append(("esi", kw)) or {"success": True, "data": {"remittance": {}}, "error": None})
    monkeypatch.setattr(co, "mark_filed_obligation", lambda **kw: calls.append(("deadline", kw)) or {"success": True})
    monkeypatch.setattr(fd, "_close_the_pf_deadline",
                        lambda run, ref, on, user: calls.append(("deadline", {"ref": ref, "on": on})))
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: (dict(RETURN, id=rid) if flow == "tds" else dict(RUN, id=rid)))
    monkeypatch.setattr(fd, "assert_client_access", lambda user, cid: None)
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "true")
    return calls


def test_a_tds_statement_is_marked_filed_with_the_reference_as_its_prn(doors):
    out = _record("tds")
    (name, kw), = doors
    assert name == "tds" and kw["body"].status == "filed" and kw["body"].ca_approved is True
    assert kw["body"].prn == honest_reference("tds", RETURN["id"]) and kw["body"].filing_date == ist_today().isoformat()
    assert "TRACES" in out["data"]["recorded"]


def test_a_pf_return_is_recorded_and_its_deposit_deadline_closed(doors):
    _record("pf", ref={"run_id": RUN["id"]}, filed_date="2025-11-15")
    (name, kw), (closed, how) = doors
    assert name == "pf" and kw["run_id"] == RUN["id"] and kw["body"].return_file_id == honest_reference("pf", RUN["id"])
    assert kw["body"].submitted_on == "2025-11-15" and kw["body"].status == "approved"
    assert closed == "deadline" and how == {"ref": honest_reference("pf", RUN["id"]), "on": "2025-11-15"}


def test_the_esi_payment_is_recorded_with_the_runs_own_total(doors):
    _record("esi", ref={"run_id": RUN["id"]}, filed_date="2025-11-15")
    (name, kw), = doors
    body = kw["body"]
    assert name == "esi" and kw["client_id"] == "C" and body.scheme == "esic" and body.status == "paid"
    assert body.amount_paise == RUN["total_esi_paise"] and body.wage_month == "2025-10" and body.run_id == RUN["id"]
    assert body.challan_number == honest_reference("esi", RUN["id"]) and body.paid_on == "2025-11-15"


def test_a_payroll_run_that_is_not_finalised_is_not_recorded(doors, monkeypatch):
    monkeypatch.setattr(fd, "_the_record", lambda flow, rid, firm: dict(RUN, status="draft"))
    _refused(409, "finalise it first", flow="pf", ref={"run_id": RUN["id"]})
    assert not doors


def test_a_payroll_filing_asks_what_the_payroll_record_asks(doors, monkeypatch):
    monkeypatch.setattr(fd, "can_user", lambda user, resource, action: not (resource == "payroll" and action == "finalize"))
    _refused(403, "permissions", flow="esi", ref={"run_id": RUN["id"]})
    assert not doors
