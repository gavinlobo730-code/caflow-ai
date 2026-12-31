"""
TDS filing pipeline — regression tests (H9).

update_return_status() (the PATCH /returns/{id}/status endpoint) previously
only ever persisted `status` — never the PRN/acknowledgement number/filing
date columns migration 037 added to tds_returns — so a CA could mark a
return "filed" with zero government proof-of-filing captured server-side.
Meanwhile the frontend never called this endpoint at all: lib/data/tds.ts's
approveTDSReturn()/markTDSFiled() wrote tds_returns directly from the
browser, bypassing RBAC, the audit log, and the timeline event this endpoint
already had.

The fix: this endpoint now requires and persists a PRN before allowing a
"filed" transition, guards against re-filing an already-filed return, and
the frontend now calls this endpoint instead of writing Supabase directly.
"""
import sys
import os
from tests import stores

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from routers.tds_workspace import (
    CreateReturnRequest, UpdateReturnStatusRequest, create_return, update_return_status,
)
from tests._route_answer import answer

USER = {"firm_id": "firm-1", "id": "u1", "role": "partner"}
CLIENT_ID = "client-1"
ITS_CLIENTS = {"firm-1": [CLIENT_ID]}


@pytest.fixture(autouse=True)
def clear_mock_store():
    stores.TDS_RETURNS.clear()
    yield


def _create():
    result = answer(create_return, 
        CreateReturnRequest(client_id=CLIENT_ID, return_type="26Q", quarter="Q1", financial_year="2025-26"),
        USER,
    )
    return result["data"]["id"]


def _approve(return_id):
    """A statement is marked filed from CA approved (the screen offers it nowhere else, and the door now agrees)."""
    out = answer(update_return_status, 
        return_id, UpdateReturnStatusRequest(status="ca_approved", ca_approved=True, acknowledge_incomplete=True), USER)
    assert out["success"] is True, out


def test_successful_filing_persists_prn_ack_and_filed_at():
    return_id = _create()
    _approve(return_id)
    result = answer(update_return_status, 
        return_id,
        UpdateReturnStatusRequest(status="filed", ca_approved=True, prn="123456789012345", ack_number="ACK-001",
                                  filing_date="2025-07-20", acknowledge_incomplete=True),
        USER,
    )
    assert result["success"] is True
    rec = result["data"]
    assert rec["status"] == "filed"
    assert rec["prn"] == "123456789012345"
    assert rec["ack_number"] == "ACK-001"
    assert str(rec["filed_at"])[:10] == "2025-07-20"


def test_failed_filing_without_prn_is_rejected():
    return_id = _create()
    result = answer(update_return_status, 
        return_id,
        UpdateReturnStatusRequest(status="filed", ca_approved=True, prn="", acknowledge_incomplete=True),
        USER,
    )
    assert result["success"] is False and result["status_code"] == 422
    assert stores.TDS_RETURNS[return_id]["status"] != "filed"


def test_failed_filing_without_ca_approved_is_rejected():
    return_id = _create()
    result = answer(update_return_status, 
        return_id,
        UpdateReturnStatusRequest(status="filed", ca_approved=False, prn="123456789012345"),
        USER,
    )
    assert result["success"] is False and result["status_code"] == 422
    assert stores.TDS_RETURNS[return_id]["status"] != "filed"


def test_retry_after_failure_succeeds_cleanly():
    return_id = _create()
    _approve(return_id)
    failed = answer(update_return_status, 
        return_id, UpdateReturnStatusRequest(status="filed", ca_approved=True, prn="", acknowledge_incomplete=True), USER,
    )
    assert failed["success"] is False and failed["status_code"] == 422

    succeeded = answer(update_return_status, 
        return_id,
        UpdateReturnStatusRequest(status="filed", ca_approved=True, prn="123456789012345", ack_number="ACK-002",
                                  filing_date="2025-07-20", acknowledge_incomplete=True),
        USER,
    )
    assert succeeded["success"] is True
    assert succeeded["data"]["status"] == "filed"
    assert succeeded["data"]["prn"] == "123456789012345"


def test_duplicate_filing_prevention_never_overwrites_original_prn():
    return_id = _create()
    _approve(return_id)
    first = answer(update_return_status, 
        return_id,
        UpdateReturnStatusRequest(status="filed", ca_approved=True, prn="FIRST-PRN", ack_number="ACK-FIRST",
                                  filing_date="2025-07-20", acknowledge_incomplete=True),
        USER,
    )
    assert first["success"] is True

    second = answer(update_return_status, 
        return_id,
        UpdateReturnStatusRequest(status="filed", ca_approved=True, prn="SECOND-PRN", ack_number="ACK-SECOND",
                                  filing_date="2025-07-21", acknowledge_incomplete=True),
        USER,
    )
    assert second["success"] is False and second["status_code"] == 409
    assert "already been filed" in second["error"], "refused for the duplicate, not for a missing date or approval"
    # The original filing's PRN must survive a duplicate/repeated attempt untouched.
    assert stores.TDS_RETURNS[return_id]["prn"] == "FIRST-PRN"
    assert stores.TDS_RETURNS[return_id]["ack_number"] == "ACK-FIRST"


def test_ca_approval_persists_approver_and_timestamp():
    return_id = _create()
    result = answer(update_return_status, 
        return_id, UpdateReturnStatusRequest(status="ca_approved", ca_approved=True, acknowledge_incomplete=True), USER,
    )
    assert result["success"] is True
    assert result["data"]["ca_approved_by"] == USER["id"]
    assert result["data"]["ca_approved_at"] is not None
