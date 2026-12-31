"""POST-A-010, the Client Portal page's document requests.

The Client Portal page listed and deleted `document_requests` straight from PostgREST. It asks the server now, so the Portal permission and the client
assignment are asked once, in the route. `DELETE /api/portal/document-requests/{id}` is at the tier the database asks (Executive and above), scoped as the
complete route is, and answers `success: false` when no row went.

The other half of this file held the practice's Documents page over a table of its own. That store is retired (POST-B-303, 24-12-2026): the page reads and
writes `client_documents`, whose list, upload, clean-up and links are held in `test_a_file_is_kept_in_one_store_and_an_identical_one_is_named.py` and
`test_a_clients_documents_are_listed_stored_and_deleted_by_the_server.py`.
"""
from __future__ import annotations

from fastapi.testclient import TestClient
from tests import stores

FIRM = "firm-001"
CLIENT = "11111111-2222-3333-4444-555555555555"
ITS_CLIENTS = {FIRM: [CLIENT]}
ITS_MEMBERS = {FIRM: ["Executive-1"]}


# ── a document request can be withdrawn ──────────────────────────────────────────────────────────────────────────────

def _ask_for(firm_id: str, client_id: str, title: str) -> dict:
    """A document request on the table, as the route leaves one."""
    return stores.CURRENT.seed("document_requests", {"firm_id": firm_id, "client_id": client_id, "title": title, "status": "pending", "is_urgent": False,
                                                     "created_at": "2026-10-01T00:00:00+00:00"})


def _held(request_id: str) -> bool:
    return any(r["id"] == request_id for r in stores.CURRENT.rows("document_requests"))


def _h(role: str, firm: str = FIRM) -> dict:
    return {"X-User-Role": role, "X-Firm-Id": firm, "X-User-Id": f"{role}-1"}


def _client() -> TestClient:
    from main import app
    return TestClient(app, raise_server_exceptions=False)


def test_a_request_is_withdrawn_by_the_firm_that_made_it(dev_header_auth):
    rec = _ask_for(FIRM, CLIENT, "Bank statements")
    r = _client().delete(f"/api/portal/document-requests/{rec['id']}", headers=_h("Executive"))
    assert r.status_code == 200, r.text
    assert r.json() == {"success": True, "data": {"deleted": True}, "error": None}
    assert not _held(rec["id"])


def test_the_answer_says_no_when_no_row_went(dev_header_auth):
    c = _client()
    gone = c.delete("/api/portal/document-requests/never-existed", headers=_h("Partner"))
    assert gone.status_code == 404 and gone.json()["detail"] == "Document request not found"


def test_another_firms_request_is_not_withdrawn_and_reads_as_missing(dev_header_auth):
    rec = _ask_for("other-firm", CLIENT, "Their request")
    r = _client().delete(f"/api/portal/document-requests/{rec['id']}", headers=_h("Partner"))
    assert r.status_code == 404 and r.json()["detail"] == "Document request not found"
    assert _held(rec["id"])


def test_a_reviewer_may_not_withdraw_a_request(dev_header_auth):
    """The database's own tier for a document request is Executive; the route asks portal:write, which is the same."""
    rec = _ask_for(FIRM, CLIENT, "Bank statements")
    r = _client().delete(f"/api/portal/document-requests/{rec['id']}", headers=_h("Reviewer"))
    assert r.status_code == 403, r.text
    assert _held(rec["id"])
