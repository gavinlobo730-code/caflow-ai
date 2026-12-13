"""A client's document is filed in a folder, renamed or moved after upload, and filed under a type the firm added (POST-A-203).

WHAT WAS MISSING
    Every document of a client sat in one flat list under one of six fixed categories, and nothing could rename or move a
    document once it was uploaded. Versions already existed (`version`, `parent_document_id`).

THE RULES
    * A folder is a slash path within the client, trimmed level by level; an empty level, more than six levels or a backslash is
      refused in words, never turned into some other folder (`domain/documents/folders`).
    * An upload may name a folder; a new version takes its parent's folder and type when it names none.
    * The list serves every folder in use with its parent levels, the six built-in categories and the firm's own types.
    * A rename, a move, a new type or a new year is made to EVERY live version of the document, so its history stays one
      document; the stored file is not touched.
    * A firm adds its own types; a name that is already a type (without case) is refused, an unknown type is refused at the
      door, and a type documents are filed under is not removed.
"""
from __future__ import annotations

import pytest

import routers.client_documents as cd
from domain.documents import folders
from services import client_document_types as doc_types
from tests.test_a_clients_documents_are_listed_stored_and_deleted_by_the_server import (  # noqa: F401 - fixtures by name
    CLIENT, FIRM, OTHER_FIRM, USER, _refused, _row, _upload, app_world, world, _h)


@pytest.mark.parametrize("typed, stored", [
    (None, None), ("", None), ("  /  ", None), ("Audit", "Audit"), (" Audit 2025-26 / Bank ", "Audit 2025-26/Bank"),
    ("/Audit/Bank/", "Audit/Bank"), ("Audit   2025/Bank", "Audit 2025/Bank"),
])
def test_a_folder_is_trimmed_level_by_level(typed, stored):
    assert folders.normalise(typed) == stored


@pytest.mark.parametrize("typed, words", [
    ("Audit//Bank", "empty level"), ("a/b/c/d/e/f/g", "6 levels"), ("Audit\\Bank", "backslash"), ("Audit/../x", ". or .."),
    ("x" * 61, "60 characters"),
])
def test_a_folder_that_cannot_be_drawn_as_a_path_is_refused_in_words(typed, words):
    with pytest.raises(folders.FolderRefused) as caught:
        folders.normalise(typed)
    assert words in str(caught.value)


def test_the_folders_in_use_carry_their_parent_levels_once_and_in_order():
    assert folders.in_use(["Audit/Bank", None, "audit", "Audit/Bank", "GST/2025-26"]) == ["Audit", "audit", "Audit/Bank", "GST", "GST/2025-26"]


def test_an_upload_files_into_a_folder_and_a_new_version_keeps_its_parents(world):  # noqa: F811 — `world` is the imported fixture
    first = _upload(folder=" Audit / Bank ", doc_type="Financials")["data"]["document"]
    assert first["folder"] == "Audit/Bank"
    second = _upload(parent_document_id=first["id"], doc_type=None)["data"]["document"]
    assert second["version"] == 2 and second["folder"] == "Audit/Bank" and second["doc_type"] == "Financials"
    moved = _upload(parent_document_id=first["id"], folder="", doc_type=None)["data"]["document"]
    assert moved["folder"] is None                                  # an explicit top level is kept, not the parent's folder
    assert _refused(422, _upload, folder="Audit//Bank") == "A folder path cannot have an empty level: remove the extra slash."


def test_the_list_serves_the_folders_the_built_in_types_and_the_firms_own(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1, folder="Audit/Bank"), _row(2, folder=None), _row(3, folder="GST")]
    world.db.tables["client_document_types"] = [{"id": "t1", "firm_id": FIRM, "name": "Sale deed"},
                                                {"id": "t2", "firm_id": OTHER_FIRM, "name": "Someone else's"}]
    body = cd.list_client_documents(client_id=CLIENT, with_links=False, current_user=USER)["data"]
    assert body["folders"] == ["Audit", "Audit/Bank", "GST"]
    assert body["built_in_categories"] == list(doc_types.BUILT_IN)
    assert body["firm_types"] == [{"id": "t1", "name": "Sale deed"}]
    assert body["categories"] == list(doc_types.BUILT_IN) + ["Sale deed"]


def test_a_rename_or_move_is_made_to_every_live_version_and_touches_no_file(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [
        _row(1), _row(2, version=2, parent_document_id="d000001"), _row(3, version=3, parent_document_id="d000002"),
        _row(4, description="another document"), _row(5, version=4, parent_document_id="d000003", deleted_at="2026-12-01T00:00:00+00:00")]
    out = cd.update_client_document("d000002", cd.DocumentDetailsIn(description="  PAN   card ", folder="Identity proofs"),
                                    current_user=USER)["data"]
    assert out["versions_changed"] == 3
    by_id = {r["id"]: r for r in world.db.tables["client_documents"]}
    for i in ("d000001", "d000002", "d000003"):
        assert by_id[i]["description"] == "PAN card" and by_id[i]["folder"] == "Identity proofs"
    assert by_id["d000004"]["description"] == "another document" and "folder" not in by_id["d000004"]
    assert "folder" not in by_id["d000005"]                         # a deleted version is not edited
    assert world.storage.calls == []
    [(args, kwargs)] = world.events
    assert args[1:4] == ("client_document", "d000002", "update") and kwargs["new_data"]["versions_changed"] == 3


def test_a_folder_sent_as_null_moves_to_the_top_level_and_an_empty_edit_is_refused(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1, folder="Audit")]
    cd.update_client_document("d000001", cd.DocumentDetailsIn(folder=None), current_user=USER)
    assert world.db.tables["client_documents"][0]["folder"] is None
    assert _refused(422, cd.update_client_document, "d000001", cd.DocumentDetailsIn(), current_user=USER) == "Nothing to change was sent."
    assert _refused(422, cd.update_client_document, "d000001", cd.DocumentDetailsIn(description="   "), current_user=USER) \
        == "Give the document a name."


def test_another_firms_or_an_unassigned_document_is_not_edited_and_says_the_same_thing(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1, firm=OTHER_FIRM), _row(2, client="unassigned")]
    for doc_id in ("d000001", "d000002", "missing"):
        assert _refused(404, cd.update_client_document, doc_id, cd.DocumentDetailsIn(folder="x"), current_user=USER) == "Document not found"


def test_a_firm_adds_a_type_files_a_document_under_it_and_cannot_remove_it_while_in_use(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_document_types"] = []
    added = cd.add_document_type(cd.DocumentTypeIn(name="  Sale   deed "), current_user=USER)["data"]["type"]
    assert added["name"] == "Sale deed"
    assert _refused(409, cd.add_document_type, cd.DocumentTypeIn(name="sale DEED"), current_user=USER) == "“sale DEED” is already a document type."
    assert _refused(409, cd.add_document_type, cd.DocumentTypeIn(name="gst"), current_user=USER) == "“gst” is already a document type."
    doc = _upload(doc_type="sale deed")["data"]["document"]
    assert doc["doc_type"] == "Sale deed"                           # the stored spelling, whatever case was sent
    assert "Add it under Manage types first" in _refused(422, _upload, doc_type="Gift deed")
    detail = _refused(409, cd.remove_document_type, added["id"], current_user=USER)
    assert detail == "“Sale deed” is the type of 1 document. Change their type first, then remove it."
    cd.update_client_document(doc["id"], cd.DocumentDetailsIn(doc_type="Financials"), current_user=USER)
    assert cd.remove_document_type(added["id"], current_user=USER)["data"]["removed"]["name"] == "Sale deed"
    assert world.db.tables["client_document_types"] == []


def test_a_built_in_or_another_firms_type_is_not_removed(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_document_types"] = [{"id": "t2", "firm_id": OTHER_FIRM, "name": "Theirs"}]
    assert _refused(404, cd.remove_document_type, "t2", current_user=USER) == "Document type not found"
    assert _refused(404, cd.remove_document_type, "Identity", current_user=USER) == "Document type not found"


@pytest.mark.parametrize("role, status", [("Partner", 200), ("Manager", 200), ("Executive", 200), ("Reviewer", 403)])
def test_who_may_write_a_document_may_edit_one(app_world, role, status):  # noqa: F811 — `app_world` is the imported fixture
    client, w = app_world
    w.db.tables["client_documents"] = [_row(1)]
    r = client.patch("/api/client-documents/d000001", json={"folder": "Audit"}, headers=_h(role))
    assert r.status_code == status, r.text
