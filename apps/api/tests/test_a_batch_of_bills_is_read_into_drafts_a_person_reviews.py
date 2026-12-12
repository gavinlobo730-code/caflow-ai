"""POST-B-083 (slice 1): a batch of supplier bills is read one by one into DRAFT bills in a review queue; nothing posts.

The owner decided on 29-11-2026: background reading per file, every bill a draft with its confidence, the totals check and
near-duplicate warnings, a person approves each. Asserted against the real routes in mock mode, with the model's reading and the
draft door stood in where they need a provider or a database:
  * at most twenty files a batch; a file of the wrong kind is queued as failed, said so, and the others still go;
  * each stored file is read in the background and ends as drafted (with the bill), needs a supplier, or failed in words;
  * a reading no vendor matched waits for a person to pick the supplier, which makes the draft with that supplier;
  * a failed or stuck file can be read again, and one that is drafted cannot;
  * the totals check's failures are warnings on the row, and a bill of the same supplier with the same number is flagged;
  * the draft door takes a chosen supplier only when it is the client's, and attaches a stored file only from the client's folder.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services import bill_upload_service as svc

_USER = {"auth_user_id": "u-partner", "id": "u-partner", "firm_id": "firm-1", "email": "p@test.example", "role": "Partner"}
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


@pytest.fixture
def client(monkeypatch):
    from main import app
    from core.auth import get_current_user
    import core.authz as authz
    import routers.bill_uploads as r
    monkeypatch.setattr(authz, "assert_client_access", lambda user, cid, **k: None)
    monkeypatch.setattr(r, "assert_client_access", lambda user, cid, **k: None)
    monkeypatch.setattr(r, "assert_partner_for_internal_id", lambda cid, user: None)
    app.dependency_overrides[get_current_user] = lambda: _USER
    svc._MOCK_ITEMS.clear()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        svc._MOCK_ITEMS.clear()


@pytest.fixture
def reading(monkeypatch):
    """A stand-in reading and draft door: each file name decides what the model read and what the door answers."""
    import routers.document_intelligence_v1 as di
    made: list[dict] = []

    def run_extraction(content, content_type, filename, **k):
        if "unreadable" in filename:
            return None, "A scanned PDF of more than three pages is not read in part.", 422
        total = 118000 if "bad-total" not in filename else 999
        return ({"vendor_name": "Sharma Traders", "invoice_no": "INV-7", "invoice_date": "2026-11-20",
                 "taxable_amount_paise": 100000, "cgst_paise": 9000, "sgst_paise": 9000, "total_paise": total,
                 "line_items": [{"description": "Steel", "amount_paise": 100000, "gst_rate_bps": 1800}]}, None, 200)

    def make_draft(current_user, item, extracted, vendor_id=None):
        if "unknown-supplier" in item["file_name"] and not vendor_id:
            raise HTTPException(status_code=422, detail="No vendor on this client's books matches the supplier on this document.")
        bill = {"id": f"bill-{len(made) + 1}", "vendor_id": vendor_id or "v-1", "bill_no": extracted.get("invoice_no"),
                "bill_date": extracted.get("invoice_date"), "total_paise": extracted.get("total_paise"), "status": "draft"}
        made.append(bill)
        return bill

    monkeypatch.setattr(di, "_run_extraction", run_extraction)
    monkeypatch.setattr(di, "_client_for_checks", lambda cid, fid: None)
    monkeypatch.setattr(svc, "_make_draft", make_draft)
    return made


def _upload(client, *names, mime="application/pdf", body=PDF):
    files = [("files", (n, io.BytesIO(body), mime)) for n in names]
    return client.post("/api/purchase-bills/uploads", data={"client_id": "c-1"}, files=files)


def test_each_file_is_read_in_the_background_into_a_draft_and_nothing_posts(client, reading):
    r = _upload(client, "bill-1.pdf", "bill-2.pdf")
    assert r.status_code == 200, r.text
    items = client.get("/api/purchase-bills/uploads?client_id=c-1").json()["data"]["items"]
    assert sorted(i["status"] for i in items) == ["drafted", "drafted"]
    assert all(i["bill_id"] and i["reading"]["confidence"] is not None for i in items)
    assert all(b["status"] == "draft" for b in reading)


def test_a_wrong_kind_of_file_is_queued_as_failed_and_the_others_still_go(client, reading):
    files = [("files", ("bill.pdf", io.BytesIO(PDF), "application/pdf")),
             ("files", ("notes.txt", io.BytesIO(b"hello"), "text/plain"))]
    client.post("/api/purchase-bills/uploads", data={"client_id": "c-1"}, files=files)
    items = {i["file_name"]: i for i in client.get("/api/purchase-bills/uploads?client_id=c-1").json()["data"]["items"]}
    assert items["bill.pdf"]["status"] == "drafted"
    failed = [i for n, i in items.items() if n != "bill.pdf"][0]
    assert failed["status"] == "failed" and "cannot be uploaded here" in failed["error"]


def test_more_than_twenty_files_is_refused(client, reading):
    r = _upload(client, *[f"b{i}.pdf" for i in range(svc.MAX_FILES + 1)])
    assert r.status_code == 422 and str(svc.MAX_FILES) in r.text


def test_a_reading_no_vendor_matched_waits_for_a_person_to_pick_the_supplier(client, reading):
    _upload(client, "unknown-supplier.pdf")
    item = client.get("/api/purchase-bills/uploads?client_id=c-1").json()["data"]["items"][0]
    assert item["status"] == "needs_vendor" and item["bill_id"] is None and item["reading"]["extracted"]["invoice_no"] == "INV-7"
    picked = client.post(f"/api/purchase-bills/uploads/{item['id']}/vendor", json={"vendor_id": "v-9"})
    assert picked.status_code == 200, picked.text
    assert picked.json()["data"]["status"] == "drafted" and reading[-1]["vendor_id"] == "v-9"
    again = client.post(f"/api/purchase-bills/uploads/{item['id']}/vendor", json={"vendor_id": "v-9"})
    assert again.status_code == 409


def test_a_reading_that_failed_says_why_and_can_be_read_again_and_a_drafted_one_cannot(client, reading, monkeypatch):
    _upload(client, "unreadable.pdf", "fine.pdf")
    items = {i["file_name"]: i for i in client.get("/api/purchase-bills/uploads?client_id=c-1").json()["data"]["items"]}
    bad, good = items["unreadable.pdf"], items["fine.pdf"]
    assert bad["status"] == "failed" and "three pages" in bad["error"] and bad["may_read_again"] is True
    assert good["may_read_again"] is False
    assert client.post(f"/api/purchase-bills/uploads/{good['id']}/read-again").status_code == 409
    # Read again from the stored file: in mock mode there is none, which is said in words.
    assert client.post(f"/api/purchase-bills/uploads/{bad['id']}/read-again").status_code == 200
    after = svc.get_item("firm-1", bad["id"])
    assert after["status"] == "failed" and "could not be read back" in after["error"]


def test_a_file_left_waiting_too_long_may_be_read_again():
    now = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    fresh = {"status": "waiting", "updated_at": (now - timedelta(minutes=1)).isoformat()}
    stuck = {"status": "reading", "updated_at": (now - timedelta(minutes=10)).isoformat()}
    assert svc.may_read_again(fresh, now) is False and svc.may_read_again(stuck, now) is True
    assert svc.may_read_again({"status": "drafted"}, now) is False


def test_a_reading_that_does_not_add_up_is_a_warning_on_the_row(client, reading):
    _upload(client, "bad-total.pdf")
    item = client.get("/api/purchase-bills/uploads?client_id=c-1").json()["data"]["items"][0]
    assert item["status"] == "drafted" and item["warnings"]


def test_a_bill_of_the_same_supplier_with_the_same_number_is_flagged(monkeypatch):
    rows = [{"id": "old", "bill_no": "inv/0007", "bill_date": "2026-10-01", "total_paise": 5, "status": "received"},
            {"id": "other", "bill_no": "INV-8", "bill_date": "2026-11-22", "total_paise": 118000, "status": "draft"},
            {"id": "far", "bill_no": "INV-9", "bill_date": "2026-09-01", "total_paise": 118000, "status": "draft"}]
    monkeypatch.setattr(svc, "_USE_MOCK", False)
    monkeypatch.setattr(svc, "_db", lambda: object())
    import core.db_paging as paging
    monkeypatch.setattr(paging, "fetch_all", lambda build, **k: rows)
    out = svc.near_duplicates("f", "c", {"id": "new", "vendor_id": "v", "bill_no": "INV-7", "bill_date": "2026-11-20",
                                         "total_paise": 118000})
    assert len(out) == 2 and "inv/0007" in out[0] and "the same number" in out[0]
    assert "INV-8" in out[1] and "the same total" in out[1]


def test_the_draft_door_attaches_a_stored_file_only_from_the_clients_own_folder():
    from routers.purchase_bills import _own_document_path
    assert _own_document_path("f/c/purchase_bill/x.pdf", "f", "c") == "f/c/purchase_bill/x.pdf"
    assert _own_document_path("f/other/purchase_bill/x.pdf", "f", "c") is None
    assert _own_document_path("f/c/../other/x.pdf", "f", "c") is None
    assert _own_document_path(None, "f", "c") is None


def test_the_draft_door_takes_a_chosen_supplier_only_when_it_is_the_clients(monkeypatch):
    from routers import purchase_bills as pb
    from routers.vendors import MOCK_VENDORS
    monkeypatch.setattr(pb, "_USE_MOCK", True)
    saved = list(MOCK_VENDORS)
    MOCK_VENDORS[:] = [{"id": "v-mine", "client_id": "c"}, {"id": "v-theirs", "client_id": "other"}]
    try:
        assert pb._chosen_vendor("f", "c", "v-mine") == "v-mine"
        assert pb._chosen_vendor("f", "c", "v-theirs") is None
    finally:
        MOCK_VENDORS[:] = saved
