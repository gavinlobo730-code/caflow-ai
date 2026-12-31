"""A deleted client document is kept, with who deleted it and when, and a Partner can restore it (POST-B-017, migration 796).

WHAT WAS WRONG
    `DELETE /api/client-documents/{id}` removed the stored file and then the record, so one slip on the Document Vault, a client's
    Documents tab or the portal page took the client's file away for good. The owner decided on 1-12-2026 that the delete is soft:
    the server records who did it, a Partner can restore it inside the keeping window, and only after that window is the file
    removed (that last step waits on the owner's list, S3, and is not built: nothing removes a deleted file).

THE RULES
    * A delete marks the record (`deleted_at`, `deleted_by`) and never touches the file (pinned beside the other routes in
      `test_a_clients_documents_are_listed_stored_and_deleted_by_the_server.py`).
    * The deleted documents are listed, newest deletion first, with who deleted each, to whoever may delete (a Partner); the
      stored path is not served.
    * Restore brings a deleted document back; restoring a live one, another firm's or an unassigned client's is one fixed 404.
    * EVERY read of `client_documents` in the API asks for live documents, except the list of deleted ones and the restore, which
      ask for deleted ones: the portal's list and download, the ownership check a row's evidence link goes through, the vault's
      list, a link, a new version and the reference check. A guard reads the source, so a new read that forgets it fails here.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.client_documents as cd
from tests.test_a_clients_documents_are_listed_stored_and_deleted_by_the_server import (  # noqa: F401 - fixtures by name
    CLIENT, FIRM, OTHER_FIRM, USER, _refused, _row, app_world, world, _h)

ITS_MEMBERS = {"firm-001": ["Partner-1", "Manager-1", "Executive-1", "Reviewer-1"]}

ITS_CLIENTS = {"firm-001": ["11111111-2222-3333-4444-555555555555"]}

API = Path(__file__).resolve().parents[1]
DELETED = {"deleted_at": "2026-12-04T03:00:00+00:00", "deleted_by": "internal-user-id"}


def test_the_deleted_documents_are_listed_with_who_deleted_each_and_no_stored_path(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1), _row(2, **DELETED),
                                           _row(3, deleted_at="2026-12-04T05:00:00+00:00", deleted_by="gone-member")]
    world.db.tables["users"] = [{"id": "internal-user-id", "firm_id": FIRM, "full_name": "Asha Partner"}]
    body = cd.list_deleted_client_documents(client_id=CLIENT, current_user=USER)["data"]
    assert [d["id"] for d in body["documents"]] == ["d000003", "d000002"]        # the latest deletion first
    by_id = {d["id"]: d for d in body["documents"]}
    assert by_id["d000002"]["deleted_by_name"] == "Asha Partner"
    assert by_id["d000003"]["deleted_by_name"] is None                         # a member no longer on the books
    assert all("file_path" not in d and "firm_id" not in d and "deleted_by" not in d for d in body["documents"])
    live = cd.list_client_documents(client_id=CLIENT, with_links=False, current_user=USER)["data"]["documents"]
    assert [d["id"] for d in live] == ["d000001"]


def test_a_restore_brings_a_deleted_document_back_and_logs_it(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1, **DELETED)]
    assert cd.restore_client_document("d000001", current_user=USER)["data"] == {"restored": True}
    [row] = world.db.tables["client_documents"]
    assert row["deleted_at"] is None and row["deleted_by"] is None
    assert [d["id"] for d in cd.list_client_documents(client_id=CLIENT, with_links=False, current_user=USER)["data"]["documents"]] \
        == ["d000001"]
    [(args, _kwargs)] = world.events
    assert args[1:4] == ("client_document", "d000001", "restore")
    assert world.storage.calls == []


def test_a_live_another_firms_an_unassigned_or_a_missing_document_is_not_restored_and_says_the_same_thing(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1), _row(2, firm=OTHER_FIRM, **DELETED), _row(3, client="unassigned", **DELETED)]
    for doc_id in ("d000001", "d000002", "d000003", "missing"):
        assert _refused(404, cd.restore_client_document, doc_id, current_user=USER) == "Deleted document not found"
    assert world.events == []


def test_a_restore_the_database_hid_is_never_reported_as_done(world):  # noqa: F811 — `world` is the imported fixture
    world.db.tables["client_documents"] = [_row(1, **DELETED)]
    world.db.hide_delete = True                       # the double's switch for an update that changed no row
    detail = _refused(409, cd.restore_client_document, "d000001", current_user=USER)
    assert "was not restored" in detail and world.events == []


@pytest.mark.parametrize("role, status", [("Partner", 200), ("Manager", 403), ("Executive", 403), ("Reviewer", 403)])
def test_only_who_may_delete_lists_the_deleted_and_restores(app_world, role, status):  # noqa: F811 — `app_world` is the imported fixture
    client, w = app_world
    w.db.tables["client_documents"] = [_row(1, **DELETED)]
    listed = client.get(f"/api/client-documents/deleted?client_id={CLIENT}", headers=_h(role))
    assert listed.status_code == status, listed.text
    restored = client.post("/api/client-documents/d000001/restore", headers=_h(role))
    assert restored.status_code == status, restored.text
    assert (w.db.tables["client_documents"][0]["deleted_at"] is None) is (status == 200)


def test_the_portal_neither_lists_nor_opens_a_deleted_document_and_no_row_may_name_one(monkeypatch):
    from services import named_row_ownership as own
    from services import portal_data_service as portal
    from tests.test_a_clients_documents_are_listed_stored_and_deleted_by_the_server import _DB
    db = _DB(client_documents=[_row(1), _row(2, **DELETED)])
    monkeypatch.setattr(portal, "privileged_for", lambda d: d)
    monkeypatch.setattr(own, "privileged_for", lambda d: d)
    assert [d["id"] for d in portal.list_documents(FIRM, CLIENT, db=db)] == ["d000001"]
    assert portal.document_in_scope(FIRM, CLIENT, "d000002", db=db) is None
    assert portal.document_in_scope(FIRM, CLIENT, "d000001", db=db)["id"] == "d000001"
    own.client_document_is_the_clients(db, FIRM, CLIENT, "d000001")
    with pytest.raises(HTTPException) as caught:
        own.client_document_is_the_clients(db, FIRM, CLIENT, "d000002")
    assert caught.value.status_code == 404


# ── the rule over the source ─────────────────────────────────────────────────────────────────────────────────────────

#: The functions that read DELETED documents on purpose: the list of them and the restore. Every other read asks for live ones.
READS_THE_DELETED = {("routers/client_documents.py", "list_deleted_client_documents"),
                     ("routers/client_documents.py", "restore_client_document")}
#: The firm's own copy of everything it holds (POST-A-205), which a Partner alone asks for: a deleted document that can still be restored is held, so it
#: goes with the rest and its row says the day it was removed (`removed_on`, `deleted_at`).
#: And the number of documents held for a person who asks (POST-A-954): one that can still be restored is held.
COPIES_EVERYTHING = {("services/documents_export_service.py", "_titles"), ("services/export_sections.py", "<module>"),
                     ("services/person_answer_service.py", "<module>")}


def _chains(tree: ast.AST):
    """(the enclosing function, the method names of the chain, the first arguments) for every outermost call chain that starts
    at `.table("client_documents")`."""
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def enclosing(node):
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return "<module>"

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        up = parents.get(node)
        while isinstance(up, ast.Attribute):                  # through `.not_` and the method name itself
            up = parents.get(up)
        if isinstance(up, ast.Call) and isinstance(up.func, ast.Attribute):
            continue                                          # not the outermost call of its chain
        calls, cur = [], node
        while True:
            if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
                first = cur.args[0].value if cur.args and isinstance(cur.args[0], ast.Constant) else None
                calls.append((cur.func.attr, first))
                cur = cur.func.value
            elif isinstance(cur, ast.Attribute):
                calls.append((cur.attr, None))
                cur = cur.value
            else:
                break
        if ("table", "client_documents") in calls:
            yield enclosing(node), calls


def test_every_read_of_client_documents_asks_for_live_documents_or_is_named():
    seen, bad = 0, []
    for path in sorted(API.rglob("*.py")):
        rel = path.relative_to(API).as_posix()
        if rel.startswith(("tests/", "scripts/")) or "client_documents" not in path.read_text(encoding="utf-8"):
            continue
        for func, calls in _chains(ast.parse(path.read_text(encoding="utf-8"))):
            names = [n for n, _ in calls]
            if "insert" in names:
                continue                                     # an upload writes a live document
            seen += 1
            if (rel, func) in COPIES_EVERYTHING:
                continue
            asks_deleted_at = ("is_", "deleted_at") in calls
            negated = "not_" in names
            if (rel, func) in READS_THE_DELETED:
                if not (asks_deleted_at and negated):
                    bad.append(f"{rel}::{func} reads the deleted documents and must ask `.not_.is_(\"deleted_at\", \"null\")`")
            elif not asks_deleted_at or negated:
                bad.append(f"{rel}::{func} reads client_documents without `.is_(\"deleted_at\", \"null\")`, so a deleted "
                           "document would be shown, opened or named")
    assert seen >= 8, f"the reader found only {seen} reads: it is broken"
    assert not bad, "\n".join(bad)
