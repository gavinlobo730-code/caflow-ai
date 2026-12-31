"""POST-B-083 (slice 1): a batch of supplier bills is read one by one into DRAFT bills in a review queue; nothing posts.

The owner decided on 29-11-2026: background reading per file, every bill a draft with its confidence, the totals check and
near-duplicate warnings, a person approves each. Asserted against the real routes in mock mode, with the model's reading and the
draft door stood in where they need a provider or a database:
  * at most twenty files a batch; a file of the wrong kind is queued as failed, said so, and the others still go;
  * each stored file is read in the background and ends as drafted (with the bill), needs a supplier, or failed in words;
  * a reading no vendor matched waits for a person to pick the supplier, which makes the draft with that supplier;
  * a failed or stuck file can be read again, and one that is drafted cannot;
  * the totals check's failures are warnings on the row, and a bill of the same supplier with the same number is flagged;
  * a bill that looks already entered waits for a person BEFORE a draft is made (migration 928): "different" makes the draft under the
    supplier it was compared with, "the same" sets it aside, and one set aside can be taken up again;
  * two presses make one draft; a file at the end of a long batch is not stopped while the others are read; and what a restart left
    unread is taken up once by the server, as the uploader while they could still upload it;
  * the draft door takes a chosen supplier only when it is the client's, and attaches a stored file only from the client's folder.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services import bill_upload_service as svc
from tests import stores
from tests import seams

ITS_ROWS = {"vendors": [{"id": "v-mine", "firm_id": "f", "client_id": "c"}]}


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
    stores.BILL_UPLOAD_ITEMS.clear()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        stores.BILL_UPLOAD_ITEMS.clear()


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

    seams.put(monkeypatch, [di], "_run_extraction", run_extraction)
    seams.put(monkeypatch, [di], "_client_for_checks", lambda cid, fid: None)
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
    # Read again from the stored file: this one is no longer in the store, which is said in words.
    stores.CURRENT.storage._buckets.clear()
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
    stores.serve(object(), monkeypatch)
    import core.db_paging as paging
    monkeypatch.setattr(paging, "fetch_all", lambda build, **k: rows)
    out = svc.near_duplicates("f", "c", {"id": "new", "vendor_id": "v", "bill_no": "INV-7", "bill_date": "2026-11-20",
                                         "total_paise": 118000})
    assert len(out) == 2 and "inv/0007" in out[0] and "the same number" in out[0]
    assert "INV-8" in out[1] and "the same total" in out[1]


def test_the_draft_door_attaches_a_stored_file_only_from_the_clients_own_folder():
    from services.purchase_bills.bill_from_papers import _own_document_path
    assert _own_document_path("f/c/purchase_bill/x.pdf", "f", "c") == "f/c/purchase_bill/x.pdf"
    assert _own_document_path("f/other/purchase_bill/x.pdf", "f", "c") is None
    assert _own_document_path("f/c/../other/x.pdf", "f", "c") is None
    assert _own_document_path(None, "f", "c") is None


def test_the_draft_door_takes_a_chosen_supplier_only_when_it_is_the_clients(monkeypatch):
    from services.purchase_bills import bill_from_papers
    saved = list(stores.VENDORS)
    stores.VENDORS[:] = [{"id": "v-mine", "firm_id": "f", "client_id": "c"}, {"id": "v-theirs", "firm_id": "f", "client_id": "other"}]
    try:
        assert bill_from_papers._chosen_vendor("f", "c", "v-mine") == "v-mine"
        assert bill_from_papers._chosen_vendor("f", "c", "v-theirs") is None
    finally:
        stores.VENDORS[:] = saved


# ── a bill that looks already entered (migration 928) ─────────────────────────────────────────────────────────────────

LOOKS = ["This supplier already has bill INV-7 dated 20 Nov 2026 (received) with the same number. Check it is not entered twice."]


@pytest.fixture
def entered(monkeypatch):
    """The supplier the door would match, and one bill of theirs already in the books."""
    monkeypatch.setattr(svc, "_supplier_of", lambda firm, client, extracted: "v-1")
    asked: list[dict] = []
    monkeypatch.setattr(svc, "near_duplicates", lambda firm, client, bill: asked.append(bill) or (list(LOOKS) if bill["vendor_id"] in ("v-1", "v-9") else []))
    return asked


def _items(client):
    return client.get("/api/purchase-bills/uploads?client_id=c-1").json()["data"]


def test_a_bill_that_looks_already_entered_waits_before_a_draft_is_made(client, reading, entered):
    _upload(client, "again.pdf")
    data = _items(client)
    item = data["items"][0]
    assert item["status"] == "looks_entered" and item["bill_id"] is None and item["warnings"][0] == LOOKS[0]
    assert reading == [], "a second draft was made of a bill already entered"
    assert entered[0] == {"vendor_id": "v-1", "bill_no": "INV-7", "bill_date": "2026-11-20", "total_paise": 118000}
    assert data["waiting"] == {"drafts": 0, "needs_vendor": 0, "looks_entered": 1, "failed": 0}
    assert item["may_read_again"] is False


def test_a_person_says_it_is_a_different_bill_and_one_draft_is_made_however_often_they_press(client, reading, entered):
    _upload(client, "again.pdf")
    item = _items(client)["items"][0]
    done = client.post(f"/api/purchase-bills/uploads/{item['id']}/different-bill")
    assert done.status_code == 200, done.text
    assert done.json()["data"]["status"] == "drafted" and done.json()["data"]["warnings"] == [], "the question was answered, so it is not asked again on the row"
    assert client.post(f"/api/purchase-bills/uploads/{item['id']}/different-bill").status_code == 409
    assert len(reading) == 1 and reading[0]["vendor_id"] == "v-1"


def test_a_person_says_it_is_the_same_bill_and_may_change_their_mind(client, reading, entered):
    _upload(client, "again.pdf")
    item = _items(client)["items"][0]
    aside = client.post(f"/api/purchase-bills/uploads/{item['id']}/same-bill")
    assert aside.status_code == 200 and aside.json()["data"]["status"] == "set_aside" and reading == []
    assert aside.json()["data"]["reading"]["extracted"]["invoice_no"] == "INV-7", "the reading was thrown away"
    assert client.post(f"/api/purchase-bills/uploads/{item['id']}/same-bill").status_code == 409
    assert client.post(f"/api/purchase-bills/uploads/{item['id']}/different-bill").json()["data"]["status"] == "drafted"


def test_a_supplier_a_person_picked_is_kept_while_the_bill_waits(client, reading, entered, monkeypatch):
    monkeypatch.setattr(svc, "_supplier_of", lambda firm, client, extracted: None)
    _upload(client, "unknown-supplier.pdf")
    item = _items(client)["items"][0]
    assert item["status"] == "needs_vendor"
    looks = client.post(f"/api/purchase-bills/uploads/{item['id']}/vendor", json={"vendor_id": "v-9"}).json()["data"]
    assert looks["status"] == "looks_entered" and reading == []
    client.post(f"/api/purchase-bills/uploads/{item['id']}/different-bill")
    assert [b["vendor_id"] for b in reading] == ["v-9"]


@pytest.mark.parametrize("answer", ["different-bill", "same-bill"])
def test_a_bill_that_is_not_waiting_for_the_answer_is_not_changed_by_it(client, reading, answer):
    _upload(client, "fine.pdf")
    item = _items(client)["items"][0]
    assert client.post(f"/api/purchase-bills/uploads/{item['id']}/{answer}").status_code == 409
    assert client.post(f"/api/purchase-bills/uploads/not-one/{answer}").status_code == 404


def test_a_draft_that_could_not_be_made_does_not_stay_as_being_read(client, reading, entered, monkeypatch):
    _upload(client, "again.pdf")
    item = _items(client)["items"][0]

    def broken(*a, **k):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(svc, "_make_draft", broken)
    after = client.post(f"/api/purchase-bills/uploads/{item['id']}/different-bill").json()["data"]
    assert after["status"] == "failed" and after["error"] == svc.DRAFT_NOT_MADE and after["reading"]["extracted"]


def test_a_cancelled_bill_and_a_total_nobody_read_are_near_nothing(monkeypatch):
    import core.db_paging as paging
    seen: list[str] = []

    class Query:
        def __getattr__(self, name):
            return lambda *a, **k: (seen.append(f"{name}{a}"), self)[1]

    def fetch_all(build, **k):
        build()
        return [{"id": "zero", "bill_no": "X-1", "bill_date": "2026-11-20", "total_paise": 0, "status": "draft"}]
    stores.serve(Query(), monkeypatch)
    monkeypatch.setattr(paging, "fetch_all", fetch_all)
    assert svc.near_duplicates("f", "c", {"vendor_id": "v", "bill_no": "", "bill_date": "2026-11-20", "total_paise": None}) == []
    assert "neq('status', 'cancelled')" in seen


# ── a batch the server stopped reading ────────────────────────────────────────────────────────────────────────

NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)


def _row(n, minutes, batch="b-1", **over):
    at = (NOW - timedelta(minutes=minutes)).isoformat()
    return {"id": f"i-{n}", "firm_id": "firm-1", "client_id": "c-1", "batch_id": batch, "file_name": f"{n}.pdf", "storage_path": f"firm-1/c-1/purchase_bill/{n}",
            "content_type": "application/pdf", "status": "waiting", "uploaded_by": "u-1", "created_at": at, "updated_at": at, "resumed_at": None, **over}


def test_the_last_file_of_a_long_batch_is_not_stopped_while_the_others_are_read():
    batch = [_row(1, 1, status="reading"), _row(2, 12)]
    assert svc.may_read_again(batch[1], NOW, batch=batch) is False, "it was offered again while its batch was being read"
    assert svc.may_read_again(batch[1], NOW, batch=[_row(1, 9, status="drafted"), batch[1]]) is True


@pytest.fixture
def stopped(monkeypatch):
    from jobs import bill_upload_job as job
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("users", {"id": "u-1", "firm_id": "firm-1", "role": "Executive", "is_active": True, "auth_user_id": "a-1", "email": "e@f.test", "full_name": "E", "deleted_at": None})
    monkeypatch.setattr(job.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(job.db_provider, "service_db", lambda: db)
    stores.serve(db, monkeypatch)
    monkeypatch.setattr(job.authz, "can_access_client", lambda user, cid: user["id"] == "u-1" and cid == "c-1")
    read: list[tuple] = []
    monkeypatch.setattr(svc, "read_one", lambda who, item, content=None: read.append((who["auth_user_id"], item["id"])))
    return job, db, read


def test_what_a_restart_left_unread_is_taken_up_once_as_the_person_who_uploaded_it(stopped):
    job, db, read = stopped
    for row in (_row(1, 30, status="reading"), _row(2, 30), _row(3, 1, batch="live", status="reading"), _row(4, 30, batch="live"),
                _row(5, 30, batch="done", status="drafted")):
        db.seed("bill_upload_items", row)
    assert job.tick(NOW) == {"read": 2, "left_for_a_person": 0}
    assert sorted(read) == [("a-1", "i-1"), ("a-1", "i-2")], "a batch still being read, or a file already read, was taken up"
    rows = {r["id"]: r for r in db.rows("bill_upload_items")}
    assert rows["i-1"]["resumed_at"] and rows["i-1"]["status"] == "reading" and rows["i-4"]["resumed_at"] is None
    # The server went down again on them: not a third time.
    later = NOW + timedelta(minutes=30)
    for r in ("i-3", "i-4"):
        rows[r]["status"] = "drafted"
    assert job.tick(later) == {"read": 0, "left_for_a_person": 2} and len(read) == 2
    rows = {r["id"]: r for r in db.rows("bill_upload_items")}
    assert rows["i-1"]["status"] == "failed" and "tried once already" in rows["i-1"]["error"] and svc.may_read_again(rows["i-1"], later)


@pytest.mark.parametrize("change", [
    {"is_active": False}, {"deleted_at": "2026-12-01"}, {"role": None}, {"role": "Reviewer"}])
def test_a_file_whose_uploader_could_not_upload_it_now_is_left_for_a_person(stopped, change):
    job, db, read = stopped
    db.rows("users")[0].update(change)
    db.seed("bill_upload_items", _row(1, 30))
    assert job.tick(NOW) == {"read": 0, "left_for_a_person": 1} and read == []
    row = db.rows("bill_upload_items")[0]
    assert row["status"] == "failed" and "can no longer enter bills for this client" in row["error"] and row["error"].endswith("Press Read again.")


def test_an_uploader_blocked_from_accounting_or_unassigned_or_made_read_only_is_not_acted_for(stopped, monkeypatch):
    job, db, read = stopped
    item = _row(1, 30)
    assert job.uploader(db, item)["id"] == "u-1"
    assert job.uploader(db, {**item, "client_id": "c-2"}) is None

    def read_only(user, cid):
        raise HTTPException(status_code=403, detail="read-only")
    monkeypatch.setattr(job.authz, "can_access_client", read_only)
    assert job.uploader(db, item) is None
    monkeypatch.setattr(job.authz, "can_access_client", lambda user, cid: True)
    db.seed("user_permissions", {"id": "p", "firm_id": "firm-1", "user_id": "u-1", "resource": "accounting", "action": "write", "granted": False})
    assert job.uploader(db, item) is None
    db.rows("user_permissions").clear()
    db.seed("firms", {"id": "firm-1", "is_active": False, "deleted_at": None})
    assert job.uploader(db, item) is None


def test_a_row_somebody_else_took_is_not_taken_again(stopped):
    _job, db, _read = stopped
    db.seed("bill_upload_items", _row(1, 30))
    seen = dict(db.rows("bill_upload_items")[0])
    assert svc.claim(seen) is True and svc.claim(seen) is False
