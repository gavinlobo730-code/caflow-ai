"""A portal client sends a file against something their accountant asked for (POST-B-327).

THE RULES UNDER TEST (the owner's decision of 29-11-2026: PDF, image and Excel only, a size cap per file, every upload logged in the
client's folder)
    * a PDF, a photo and an Excel file are taken; a CSV, a Word file, a file renamed to look like a PDF and one over 10 MB are refused
      in words, and nothing is stored or recorded for them;
    * the file lands in the client's own folder (`client_documents`), named as sent through the portal for the request and tagged
      with the request, stored under the client's folder with OUR content type; the request records it and becomes fulfilled, and a
      later file keeps the first fulfilment's moment;
    * a request of another client, or of another firm, answers as a missing one and stores nothing;
    * twenty files is the most one request takes, a deleted one not counting;
    * a stored file whose record cannot be written is taken out again;
    * every upload is in the edit log naming the portal contact, and the staff assigned to the client are told in the app;
    * the list of requests carries the server's limits, and the portal's sentence no longer says uploading is not available.
"""
from __future__ import annotations

import io

import pytest
from fastapi import HTTPException, UploadFile

import routers.portal_data as R
import routers.portal_self as S
from core import db_provider
from services import portal_upload_service as U
from tests.e2e_harness import FakeDB

FIRM, OTHER_FIRM = "f-327", "f-other"
CLIENT, OTHER_CLIENT = "c-327", "c-other"
PORTAL = {"portal": True, "firm_id": FIRM, "client_id": CLIENT, "portal_contact_id": "pc-1", "email": "owner@client.in",
          "name": "Meena Shah", "role": "PortalClient"}
PDF = b"%PDF-1.7\n% a bank statement\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
XLSX = b"PK\x03\x04" + b"\x00" * 32


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(db_provider, "privileged_for", lambda d: d)
    stored, removed, audited, told = {}, [], [], []
    monkeypatch.setattr(U, "_store", lambda firm, client, path, content, ctype: stored.update({path: (firm, client, content, ctype)}))
    monkeypatch.setattr(U, "_unstore", lambda firm, client, path: removed.append(path))
    monkeypatch.setattr(U, "_audit", lambda portal, doc_id, request_id, file_name: audited.append((portal["email"], doc_id,
                                                                                                     request_id, file_name)))
    monkeypatch.setattr(U, "_notify", lambda firm, client, req, doc, name: told.append((firm, client, req["id"], doc.get("file_name"))))
    db.seed("document_requests", {"id": "r-1", "firm_id": FIRM, "client_id": CLIENT, "title": "Bank statement for March",
                                  "status": "pending", "fulfilled_at": None, "storage_path": None, "file_name": None})
    db.seed("document_requests", {"id": "r-their", "firm_id": FIRM, "client_id": OTHER_CLIENT, "title": "PAN card",
                                  "status": "pending", "fulfilled_at": None})
    db.seed("document_requests", {"id": "r-far", "firm_id": OTHER_FIRM, "client_id": CLIENT, "title": "PAN card",
                                  "status": "pending", "fulfilled_at": None})
    w = type("W", (), {})()
    w.db, w.stored, w.removed, w.audited, w.told = db, stored, removed, audited, told
    return w


def _send(name: str, content: bytes, request_id: str = "r-1", portal: dict = PORTAL) -> dict:
    out = R.portal_upload_against_request(request_id, UploadFile(filename=name, file=io.BytesIO(content)), portal=portal)
    assert out["success"] is True
    return out["data"]


@pytest.mark.parametrize("name, content, ctype", [
    ("statement.pdf", PDF, "application/pdf"),
    ("photo of the bill.PNG", PNG, "image/png"),
    ("trial balance.xlsx", XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
])
def test_a_pdf_a_photo_and_an_excel_file_land_in_the_clients_folder(world, name, content, ctype):
    out = _send(name, content)
    [doc] = world.db.rows("client_documents")
    assert (doc["firm_id"], doc["client_id"], doc["doc_type"], doc["mime_type"]) == (FIRM, CLIENT, "Other", ctype)
    assert doc["description"] == "Sent through the portal for: Bank statement for March"
    assert doc["tags"] == ["portal", "request:r-1"] and doc["uploaded_by"] is None and doc["file_size"] == len(content)
    [(path, (firm, client, stored_bytes, stored_type))] = world.stored.items()
    assert path.startswith(f"{FIRM}/{CLIENT}/") and doc["file_path"] == path
    assert (firm, client, stored_bytes, stored_type) == (FIRM, CLIENT, content, ctype), "stored under OUR content type, in the folder"
    assert out["document"]["file_name"] == doc["file_name"] and out["files_sent"] == 1


def test_the_request_records_the_file_and_is_fulfilled_and_a_later_file_keeps_the_first_moment(world):
    first = _send("statement.pdf", PDF)
    [req] = [r for r in world.db.rows("document_requests") if r["id"] == "r-1"]
    assert req["status"] == "fulfilled" and req["fulfilled_at"] == first["request"]["fulfilled_at"]
    assert req["file_name"] == "statement.pdf" and req["storage_path"].startswith(f"{FIRM}/{CLIENT}/")
    second = _send("statement page 2.pdf", PDF)
    [req] = [r for r in world.db.rows("document_requests") if r["id"] == "r-1"]
    assert req["fulfilled_at"] == first["request"]["fulfilled_at"] == second["request"]["fulfilled_at"]
    assert req["file_name"] == "statement page 2.pdf" and second["files_sent"] == 2


@pytest.mark.parametrize("name, content, words", [
    ("ledger.csv", b"date,amount\n", "cannot be uploaded here"),
    ("letter.docx", XLSX, "cannot be uploaded here"),
    ("renamed.pdf", b"MZ\x90\x00 an executable", "not a valid .pdf"),
    ("huge.pdf", b"%PDF-1.7\n" + b"0" * (U.PORTAL_MAX_BYTES + 1), "larger than 10 MB"),
])
def test_what_the_policy_does_not_take_is_refused_in_words_and_nothing_is_kept(world, name, content, words):
    with pytest.raises(HTTPException) as e:
        _send(name, content)
    assert words in e.value.detail and e.value.status_code in (413, 415)
    assert world.stored == {} and world.db.rows("client_documents") == [] and world.audited == []
    assert [r for r in world.db.rows("document_requests") if r["id"] == "r-1"][0]["status"] == "pending"


@pytest.mark.parametrize("request_id", ["r-their", "r-far", "made-up"])
def test_a_request_that_is_not_this_clients_answers_as_a_missing_one(world, request_id):
    with pytest.raises(HTTPException) as e:
        _send("statement.pdf", PDF, request_id=request_id)
    assert e.value.status_code == 404 and e.value.detail == "Document request not found."
    assert world.stored == {} and world.db.rows("client_documents") == []


def test_twenty_files_is_the_most_one_request_takes_and_a_deleted_one_does_not_count(world):
    for i in range(U.FILES_PER_REQUEST - 1):
        world.db.seed("client_documents", {"id": f"d{i}", "firm_id": FIRM, "client_id": CLIENT, "tags": ["portal", "request:r-1"],
                                           "deleted_at": None})
    world.db.seed("client_documents", {"id": "gone", "firm_id": FIRM, "client_id": CLIENT, "tags": ["portal", "request:r-1"],
                                       "deleted_at": "2026-12-01T00:00:00+05:30"})
    world.db.seed("client_documents", {"id": "theirs", "firm_id": FIRM, "client_id": CLIENT, "tags": ["portal", "request:r-9"],
                                       "deleted_at": None})
    assert _send("one more.pdf", PDF)["files_sent"] == U.FILES_PER_REQUEST
    with pytest.raises(HTTPException) as e:
        _send("too many.pdf", PDF)
    assert e.value.status_code == 409 and "20 files" in e.value.detail


def test_a_stored_file_whose_record_cannot_be_written_is_taken_out_again(world, monkeypatch):
    real = world.db.table

    def table(name):
        q = real(name)
        if name == "client_documents":
            def boom(*a, **k):
                raise RuntimeError("the database refused the row")
            q.insert = boom
        return q
    monkeypatch.setattr(world.db, "table", table)
    with pytest.raises(RuntimeError):
        _send("statement.pdf", PDF)
    assert list(world.stored) == world.removed and len(world.removed) == 1
    assert [r for r in world.db.rows("document_requests") if r["id"] == "r-1"][0]["status"] == "pending"


def test_every_upload_is_logged_naming_the_contact_and_the_staff_are_told(world):
    out = _send("statement.pdf", PDF)
    assert world.audited == [("owner@client.in", out["document"]["id"], "r-1", "statement.pdf")]
    assert world.told == [(FIRM, CLIENT, "r-1", "statement.pdf")]


def test_the_audit_row_names_the_contact_and_the_request(monkeypatch):
    seen = []
    import services.audit_service as au
    monkeypatch.setattr(au, "log_event", lambda *a, **k: seen.append((a, k)))
    U._audit(PORTAL, "doc-1", "r-1", "statement.pdf")
    [(args, kw)] = seen
    assert args == (FIRM, "client_document", "doc-1", "portal_upload")
    assert kw["actor_email"] == "owner@client.in" and kw["metadata"]["portal_contact_id"] == "pc-1"
    assert kw["new_data"] == {"file_name": "statement.pdf", "client_id": CLIENT, "document_request_id": "r-1"}


def test_with_no_database_it_says_so_in_words(monkeypatch):
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: None)
    with pytest.raises(HTTPException) as e:
        _send("statement.pdf", PDF)
    assert e.value.status_code == 503 and "database" in e.value.detail


def test_the_list_carries_the_servers_limits_and_the_portal_no_longer_says_it_cannot_take_a_file(world, monkeypatch):
    monkeypatch.setattr(R.portal_data_service, "list_document_requests", lambda firm, client: [{"id": "r-1"}])
    out = R.portal_document_requests(portal=PORTAL)["data"]
    assert out["upload"]["max_bytes"] == 10 * 1024 * 1024 and out["upload"]["files_per_request"] == 20
    assert set(out["upload"]["accepted"]) == {"pdf", "png", "jpg", "jpeg", "gif", "webp", "tif", "tiff", "heic", "heif", "xlsx", "xls"}
    assert out["upload"]["scanned_for_viruses"] is False
    note = next(s["note"] for s in S._DASHBOARD_SECTIONS if s["key"] == "requests")
    assert "not available" not in note and "PDF, a photo or an Excel file" in note


def test_the_upload_route_asks_the_portal_sign_in_and_takes_no_client_from_the_request():
    import inspect
    src = inspect.getsource(R.portal_upload_against_request)
    assert "Depends(get_current_portal_client)" in src and "client_id" not in inspect.signature(R.portal_upload_against_request).parameters
