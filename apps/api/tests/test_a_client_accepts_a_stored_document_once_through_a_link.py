"""POST-A-202 (first slice): a client accepts a stored PDF once through a link, and a signed copy with an audit page is kept.

  * only a PDF can be sent (the signed copy adds a page), for a named person, for 1 to 90 days; the link is shown once and only its
    hash is kept, with the fingerprint of the document's bytes;
  * the public page shows the request and nothing internal, and says it is click-to-accept consent, not an Aadhaar eSign or a DSC;
  * acceptance needs the name and the consent, happens once, and stores the signed copy: the document's pages, then the audit page
    naming the fingerprint, the person and the time;
  * a document changed since the link was made cannot be accepted; a withdrawn, declined or expired request cannot be answered;
  * a stored-form or short token opens nothing.
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from domain.engagement import sign_token as token_form
from tests import stores

_USER = {"auth_user_id": "u-p", "id": "u-p", "firm_id": "firm-1", "email": "p@test.example", "role": "Partner", "full_name": "P"}


def _pdf(text: str) -> bytes:
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, text)
    c.save()
    return b.getvalue()


@pytest.fixture
def world(monkeypatch):
    from main import app
    from core.auth import get_current_user
    import routers.client_documents as cd
    import routers.document_acceptance as da
    from services import document_acceptance_service as svc
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    monkeypatch.setattr(da, "assert_client_access", lambda user, cid, **k: None)
    docs = [{"id": "d-pdf", "client_id": "c-1", "firm_id": "firm-1", "file_name": "Representation letter.pdf",
             "file_path": "firm-1/c-1/letters/rep.pdf", "mime_type": "application/pdf"},
            {"id": "d-xls", "client_id": "c-1", "firm_id": "firm-1", "file_name": "Ledger.xlsx",
             "file_path": "firm-1/c-1/x/ledger.xlsx", "mime_type": "application/vnd.ms-excel"}]
    stores.CLIENT_DOCUMENTS.hold(docs)
    monkeypatch.setattr(cd, "_own_row", lambda user, doc_id: next(d for d in docs if d["id"] == doc_id))
    stores.DOCUMENT_ACCEPTANCE_REQUESTS.clear()
    stores.CURRENT.storage.files(svc.BUCKET)["firm-1/c-1/letters/rep.pdf"] = _pdf("I confirm the books are complete.")
    app.dependency_overrides[get_current_user] = lambda: _USER
    try:
        yield TestClient(app), svc
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _ask(c, doc="d-pdf", days=14):
    return c.post(f"/api/document-acceptance/documents/{doc}", json={"recipient_name": "Meera Shah", "days": days})


def _token(r) -> str:
    return r.json()["data"]["link"].split("?t=", 1)[1]


def test_only_a_pdf_is_sent_and_the_link_is_shown_once_and_kept_as_a_hash(world):
    c, svc = world
    assert _ask(c, "d-xls").status_code == 422
    r = _ask(c)
    assert r.status_code == 200 and r.json()["data"]["link"].startswith("https://app.example.test/accept/?t=")
    t = _token(r)
    row = stores.DOCUMENT_ACCEPTANCE_REQUESTS[0]
    assert row["token_hash"] == token_form.stored_form(t) and t not in str(row) and len(row["document_sha256"]) == 64
    assert "token_hash" not in r.json()["data"]["request"]
    listed = c.get("/api/document-acceptance/documents/d-pdf").json()["data"]["requests"]
    assert len(listed) == 1 and "token_hash" not in listed[0]


def test_the_public_page_says_what_kind_of_acceptance_it_is_and_shows_nothing_internal(world):
    c, svc = world
    t = _token(_ask(c))
    view = c.get(f"/api/public/document-acceptance/{t}").json()["data"]
    assert view["document_name"] == "Representation letter.pdf" and view["status"] == "sent"
    assert "not an Aadhaar eSign" in view["kind"] and "digital signature certificate" in view["kind"]
    assert not {"id", "firm_id", "client_id", "token_hash", "document_sha256"} & set(view)
    assert stores.DOCUMENT_ACCEPTANCE_REQUESTS[0]["viewed_at"]


def test_acceptance_happens_once_and_keeps_a_signed_copy_with_the_audit_page(world):
    from pypdf import PdfReader
    c, svc = world
    t = _token(_ask(c))
    assert c.post(f"/api/public/document-acceptance/{t}/accept", json={"name": "Meera Shah", "consent": False}).status_code == 422
    ok = c.post(f"/api/public/document-acceptance/{t}/accept", json={"name": "Meera Shah", "consent": True})
    assert ok.status_code == 200 and ok.json()["data"]["status"] == "accepted"
    row = stores.DOCUMENT_ACCEPTANCE_REQUESTS[0]
    copy = PdfReader(io.BytesIO(stores.CURRENT.storage.files(svc.BUCKET)[row["signed_copy_path"]]))
    assert len(copy.pages) == 2
    assert "I confirm the books are complete." in copy.pages[0].extract_text()
    audit = copy.pages[1].extract_text()
    assert "Record of acceptance" in audit and "Meera Shah" in audit and row["document_sha256"][:20] in audit
    assert c.post(f"/api/public/document-acceptance/{t}/accept", json={"name": "Meera Shah", "consent": True}).status_code == 409
    assert c.post(f"/api/public/document-acceptance/{t}/decline", json={}).status_code == 409


def test_a_document_changed_since_the_link_cannot_be_accepted(world):
    c, svc = world
    t = _token(_ask(c))
    stores.CURRENT.storage.files(svc.BUCKET)["firm-1/c-1/letters/rep.pdf"] = _pdf("A different letter.")
    r = c.post(f"/api/public/document-acceptance/{t}/accept", json={"name": "Meera Shah", "consent": True})
    assert r.status_code == 409 and "changed" in r.text
    assert stores.DOCUMENT_ACCEPTANCE_REQUESTS[0]["status"] == "sent"


def test_a_withdrawn_or_expired_request_cannot_be_answered(world):
    c, svc = world
    t = _token(_ask(c))
    rid = stores.DOCUMENT_ACCEPTANCE_REQUESTS[0]["id"]
    assert c.post(f"/api/document-acceptance/{rid}/withdraw").json()["data"]["status"] == "withdrawn"
    assert c.post(f"/api/public/document-acceptance/{t}/accept", json={"name": "M", "consent": True}).status_code == 409
    t2 = _token(_ask(c))
    stores.DOCUMENT_ACCEPTANCE_REQUESTS[-1]["expires_on"] = "2020-01-01"
    assert c.post(f"/api/public/document-acceptance/{t2}/accept", json={"name": "M", "consent": True}).status_code == 410


def test_a_declined_request_keeps_its_reason(world):
    c, svc = world
    t = _token(_ask(c))
    assert c.post(f"/api/public/document-acceptance/{t}/decline", json={"reason": "Figures wrong"}).json()["data"]["status"] == "declined"
    assert stores.DOCUMENT_ACCEPTANCE_REQUESTS[0]["declined_reason"] == "Figures wrong"


def test_a_stored_form_or_short_token_opens_nothing(world):
    c, _svc = world
    t = _token(_ask(c))
    assert c.get(f"/api/public/document-acceptance/{token_form.stored_form(t)}").status_code == 404
    assert c.get("/api/public/document-acceptance/short").status_code == 404


def test_the_clients_answer_goes_into_the_firms_audit_log(world, monkeypatch):
    """An acceptance and a decline through the link each leave an audit event naming the request, its new status and the channel,
    as an engagement letter's signing does; nobody signed in made either, so no auth id is claimed."""
    import services.audit_service as audit
    seen: list[dict] = []
    c = world[0] if isinstance(world, tuple) else world
    t1, t2 = _token(_ask(c)), _token(_ask(c))
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: seen.append({"args": a, **k}))
    assert c.post(f"/api/public/document-acceptance/{t1}/accept", json={"name": "Meera Shah", "consent": True}).status_code == 200
    assert c.post(f"/api/public/document-acceptance/{t2}/decline", json={"reason": "Wrong year"}).status_code == 200
    answers = [(e["args"][1], e["new_data"]["status"], e["actor_id"], e["metadata"]["channel"]) for e in seen
               if e["args"][1] == "document_acceptance"]
    assert answers == [("document_acceptance", "accepted", None, "public_link"),
                       ("document_acceptance", "declined", None, "public_link")]
