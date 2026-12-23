"""One document store, and an identical file is named beside the upload (POST-B-303, POST-B-329; the owner's decisions of 30-11-2026).

THE FAULTS. The practice's Documents page and a bank line's file box wrote a table of their own, so a file kept there was in neither the client's
Documents tab nor the vault, and one kept there was not on the page. And two copies of one file sat beside each other without a word.

WHAT IS HELD
    * The practice's page lists every live document of the clients the caller reaches, newest first, past the database's row cap; the practice's own
      client is not in it (guardrail G2), nobody's clients is an empty list and never everybody's, and it serves the types the firm files under.
    * An upload is compared with the client's live documents by CONTENT: an identical file is named whatever either is called, a different file with the
      same name is not, another client's copy is never named, and a deleted one is not either. It is never refused.
    * A document stored before fingerprints were kept has none, and is never said to be the same.
    * A client with a live document cannot be permanently deleted, and the count comes from this store.
    * A bank line's file is one of the same client's documents, and a deleted one is refused.
"""
from __future__ import annotations

import hashlib

import pytest

import routers.client_documents as cd
from services import client_document_store as store_reads
from tests.test_a_clients_documents_are_listed_stored_and_deleted_by_the_server import (  # noqa: F401  (world is the fixture)
    CLIENT, FIRM, OTHER_CLIENT, OTHER_FIRM, PDF, USER, _file, _row, _upload, world)

OURS = "00000000-0000-4000-8000-0000000303aa"   # the practice's own client
OTHER_PDF = PDF + b"%another\n"


@pytest.fixture(autouse=True)
def _one_client_is_everybodys(monkeypatch):
    monkeypatch.setattr(store_reads, "privileged_for", lambda db: db)
    monkeypatch.setattr(cd, "get_internal_client_id", lambda firm_id: OURS)
    monkeypatch.setattr(cd, "effective_client_ids", lambda user: None)


def _all(user=USER):
    return cd.list_firm_documents(current_user=user)["data"]


# ── the practice's page ─────────────────────────────────────────────────────────────────────────────────────────────

def test_the_page_lists_every_clients_live_documents_newest_first_past_the_row_cap(world):  # noqa: F811
    world.db.tables["client_documents"] = ([_row(i) for i in range(1200)] + [_row(5000 + i, client=OTHER_CLIENT) for i in range(1100)]
                                           + [_row(9001, firm=OTHER_FIRM), _row(9002, client=OURS), _row(9003, deleted_at="2026-10-01T00:00:00+00:00")])
    body = _all()
    ids = [d["id"] for d in body["documents"]]
    assert body["returned"] == len(set(ids)) == 2300
    assert {d["client_id"] for d in body["documents"]} == {CLIENT, OTHER_CLIENT}
    stamps = [d["created_at"] for d in body["documents"]]
    assert stamps == sorted(stamps, reverse=True)
    assert "firm_id" not in body["documents"][0]
    assert body["categories"][: len(cd.CATEGORIES)] == list(cd.CATEGORIES) and body["max_upload_bytes"] == cd.MAX_BYTES


def test_a_scoped_member_gets_their_own_clients_and_a_member_with_none_gets_nothing(world, monkeypatch):  # noqa: F811
    world.db.tables["client_documents"] = [_row(1), _row(2, client=OTHER_CLIENT)]
    monkeypatch.setattr(cd, "effective_client_ids", lambda user: {OTHER_CLIENT})
    assert [d["client_id"] for d in _all()["documents"]] == [OTHER_CLIENT]
    monkeypatch.setattr(cd, "effective_client_ids", lambda user: set())
    assert _all()["documents"] == []


# ── the same file twice ─────────────────────────────────────────────────────────────────────────────────────────────

def test_an_identical_file_is_stored_and_the_copy_already_there_is_named_whatever_either_is_called(world):  # noqa: F811
    first = _upload(description="PAN card")["data"]
    assert first["same_file_as"] == []
    second = _upload(file=_file("renamed.pdf"), description="Identity proof")["data"]
    assert [s["description"] for s in second["same_file_as"]] == ["PAN card"]
    assert set(second["same_file_as"][0]) == {"id", "file_name", "description", "created_at"}
    rows = world.db.tables["client_documents"]
    assert len(rows) == 2 and {r["content_sha256"] for r in rows} == {hashlib.sha256(PDF).hexdigest()}


def test_a_different_file_of_the_same_name_is_not_the_same_file(world):  # noqa: F811
    _upload()
    assert _upload(file=_file("pan.pdf", OTHER_PDF))["data"]["same_file_as"] == []


@pytest.mark.parametrize("stored", [
    {"client": OTHER_CLIENT}, {"firm": OTHER_FIRM}, {"deleted_at": "2026-10-01T00:00:00+00:00"}, {"content_sha256": None},
], ids=["another client's", "another firm's", "deleted", "stored before fingerprints were kept"])
def test_a_copy_that_is_not_this_clients_live_document_is_never_named(world, stored):  # noqa: F811
    world.db.tables["client_documents"] = [_row(1, **{"content_sha256": hashlib.sha256(PDF).hexdigest(), **stored})]
    assert _upload()["data"]["same_file_as"] == []


def test_a_file_the_client_sends_through_the_portal_is_compared_later_like_any_other():
    import inspect

    import services.portal_upload_service as portal
    assert "fingerprint(" in inspect.getsource(portal), "the portal's upload stores no fingerprint, so its file could never be named"


# ── who counts a client's documents ─────────────────────────────────────────────────────────────────────────────────

def test_the_permanent_delete_counts_the_live_documents_of_the_store(monkeypatch):
    import routers.clients as rc
    asked = []
    monkeypatch.setattr(rc.client_document_store, "live_count", lambda db, firm, client, **k: asked.append((firm, client)) or 3)
    assert rc._document_count(FIRM, CLIENT) == 3 and asked == [(FIRM, CLIENT)]


def test_a_bank_line_takes_a_live_document_of_its_own_client_only(world):  # noqa: F811
    from fastapi import HTTPException

    from services.bank_batch_service import bank_batch_service
    world.db.tables["client_documents"] = [_row(1), _row(2, client=OTHER_CLIENT), _row(3, deleted_at="2026-10-01T00:00:00+00:00")]
    bank_batch_service._assert_document_in_firm(world.db, FIRM, "d000001", client_id=CLIENT)
    for wrong in ("d000002", "d000003", "nowhere"):
        with pytest.raises(HTTPException) as e:
            bank_batch_service._assert_document_in_firm(world.db, FIRM, wrong, client_id=CLIENT)
        assert e.value.status_code == 404


@pytest.mark.parametrize("typed", ["pan card", "scan_004", "identity"])
def test_the_search_finds_a_document_by_its_name_its_file_or_its_type_and_opens_its_clients_tab(monkeypatch, typed):
    import routers.search as search
    monkeypatch.setattr(search, "_USE_MOCK", False)
    monkeypatch.setattr(search, "_db", lambda: None)
    monkeypatch.setattr(search, "get_internal_client_id", lambda firm_id: OURS)
    row = {"id": "d1", "client_id": CLIENT, "description": "PAN card", "file_name": "scan_004.pdf", "doc_type": "Identity"}
    monkeypatch.setattr(search.client_document_store, "for_clients", lambda db, firm_id, allowed, **k: [row])
    out = search.global_search(q=typed, current_user=USER)["data"]
    found = [r for r in (out["results"] if isinstance(out, dict) else out) if r["category"] == "documents"]
    assert found == [{"id": "d1", "category": "documents", "title": "PAN card", "subtitle": "Identity", "href": f"/clients/{CLIENT}/documents"}]
