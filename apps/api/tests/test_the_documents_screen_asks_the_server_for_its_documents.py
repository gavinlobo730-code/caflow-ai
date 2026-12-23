"""POST-A-010, the Client Portal page's document requests.

The Client Portal page listed and deleted `document_requests` straight from PostgREST. It asks the server now, so the Portal permission and the client
assignment are asked once, in the route. `DELETE /api/portal/document-requests/{id}` is at the tier the database asks (Executive and above), scoped as the
complete route is, and answers `success: false` when no row went.

The other half of this file held the practice's Documents page over a table of its own. That store is retired (POST-B-303, 24-12-2026): the page reads and
writes `client_documents`, whose list, upload, clean-up and links are held in `test_a_file_is_kept_in_one_store_and_an_identical_one_is_named.py` and
`test_a_clients_documents_are_listed_stored_and_deleted_by_the_server.py`.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

FIRM = "firm-001"
CLIENT = "11111111-2222-3333-4444-555555555555"


# ── a document request can be withdrawn ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def requests_store(dev_header_auth):
    import domain.portal_service as ps
    ps._MOCK_DOC_REQUESTS.clear()
    yield ps
    ps._MOCK_DOC_REQUESTS.clear()


def _h(role: str, firm: str = FIRM) -> dict:
    return {"X-User-Role": role, "X-Firm-Id": firm, "X-User-Id": f"{role}-1"}


def _client() -> TestClient:
    from main import app
    return TestClient(app, raise_server_exceptions=False)


def test_a_request_is_withdrawn_by_the_firm_that_made_it(requests_store):
    rec = requests_store.create_document_request(FIRM, CLIENT, "Bank statements")
    r = _client().delete(f"/api/portal/document-requests/{rec['id']}", headers=_h("Executive"))
    assert r.status_code == 200, r.text
    assert r.json() == {"success": True, "data": {"deleted": True}, "error": None}
    assert requests_store.get_document_request(rec["id"]) is None


def test_the_answer_says_no_when_no_row_went(requests_store):
    c = _client()
    gone = c.delete("/api/portal/document-requests/never-existed", headers=_h("Partner"))
    assert gone.status_code == 200 and gone.json()["success"] is False
    assert gone.json()["error"] == "Document request not found"


def test_another_firms_request_is_not_withdrawn_and_reads_as_missing(requests_store):
    rec = requests_store.create_document_request("other-firm", CLIENT, "Their request")
    r = _client().delete(f"/api/portal/document-requests/{rec['id']}", headers=_h("Partner"))
    assert r.json()["success"] is False and r.json()["error"] == "Document request not found"
    assert requests_store.get_document_request(rec["id"]) is not None


def test_a_reviewer_may_not_withdraw_a_request(requests_store):
    """The database's own tier for a document request is Executive; the route asks portal:write, which is the same."""
    rec = requests_store.create_document_request(FIRM, CLIENT, "Bank statements")
    r = _client().delete(f"/api/portal/document-requests/{rec['id']}", headers=_h("Reviewer"))
    assert r.status_code == 403, r.text
    assert requests_store.get_document_request(rec["id"]) is not None


def test_the_in_memory_twin_reports_whether_a_row_went(requests_store):
    rec = requests_store.create_document_request(FIRM, CLIENT, "x")
    assert requests_store.delete_document_request(rec["id"]) is True
    assert requests_store.delete_document_request(rec["id"]) is False
