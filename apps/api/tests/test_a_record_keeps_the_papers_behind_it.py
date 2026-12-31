"""POST-A-736 and POST-A-199: the paper behind a quotation, a receipt, a supplier, an asset, a challan or a task is kept with it, by one set of rules.

THE FAULT. A stored document could be attached to a purchase bill, a supplier's note, a bank line, a journal and a sales invoice, each through code of its
own, and to nothing else.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import routers.kept_documents as door
import services.kept_documents_service as svc
from core.permissions import PERMISSIONS, route_change_actions
from domain import task_checklist
from tests.e2e_harness import FakeDB

ROOT = Path(__file__).resolve().parents[3]
FIRM, OTHER = "firm-001", "firm-002"
CLIENT, UNREACHED = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
ITS_CLIENTS = {FIRM: [CLIENT]}
DOC, THEIRS = "aaaaaaaa-2222-3333-4444-555555555555", "bbbbbbbb-2222-3333-4444-555555555555"
TABLES = {"quotation": "sales_quotations", "sales-order": "sales_orders", "credit-note": "credit_notes", "debit-note": "sales_debit_notes", "receipt": "receipts",
          "supplier-payment": "purchase_payments", "customer": "customers", "supplier": "vendors", "fixed-asset": "fixed_assets", "tds-challan": "tds_challans",
          "task": "tasks", "asset-valuation": "fixed_asset_valuations"}
NOTES = ("credit-note", "debit-note")


@pytest.fixture
def world(monkeypatch, dev_header_auth):
    from main import app
    db = FakeDB()
    for table in TABLES.values():
        for i, firm, client in (("r-1", FIRM, CLIENT), ("r-2", FIRM, UNREACHED), ("r-3", OTHER, CLIENT)):
            db.seed(table, {"id": i, "firm_id": firm, "client_id": client, "status": "draft", "attachments": [], "updated_at": "2026-12-27T01:00:00+00:00", "deleted_at": None})
    db.seed("client_documents", {"id": DOC, "firm_id": FIRM, "client_id": CLIENT, "deleted_at": None})
    db.seed("client_documents", {"id": THEIRS, "firm_id": FIRM, "client_id": UNREACHED, "deleted_at": None})
    monkeypatch.setattr(door, "_reader", lambda: db)
    monkeypatch.setattr(svc, "privileged_for", lambda _db: db)
    monkeypatch.setattr(svc.named_row_ownership, "privileged_for", lambda _db: db)
    monkeypatch.setattr(svc, "can_access_client", lambda user, client: client != UNREACHED)
    audit: list = []
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: audit.append((a, k)))
    return type("W", (), {"db": db, "client": TestClient(app, raise_server_exceptions=False), "audit": audit})


def _h(role="Partner"):
    return {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}


def _url(kind, record="r-1", tail=""):
    return f"/api/kept-documents/{kind}/{record}{tail}"


LINK = {"name": "Purchase order 44", "url": "https://drive.example.com/po-44"}


@pytest.mark.parametrize("kind", TABLES)
def test_a_paper_is_kept_with_every_kind_of_record_and_taken_off_again(world, kind):
    assert world.client.get(_url(kind), headers=_h()).json()["data"] == {"documents": [], "unreadable": None, "client_id": CLIENT, "can_remove": True}
    kept = world.client.post(_url(kind), json=LINK, headers=_h())
    assert kept.status_code == 200 and kept.json()["data"]["documents"] == [LINK]
    stored = world.client.post(_url(kind), json={"name": "GST certificate.pdf", "document_id": DOC}, headers=_h()).json()["data"]["documents"]
    assert stored == [LINK, {"name": "GST certificate.pdf", "document_id": DOC}], "a stored file is kept by its id and never by a link that expires"
    assert world.client.get(_url(kind), headers=_h()).json()["data"]["documents"] == stored
    gone = world.client.post(_url(kind, tail="/remove"), json={"document_id": DOC}, headers=_h())
    assert gone.status_code == 200 and gone.json()["data"]["documents"] == [LINK]
    assert [r["attachments"] for r in world.db.rows(TABLES[kind]) if r["id"] != "r-1"] == [[], []], "another record was written"


@pytest.mark.parametrize("kind", TABLES)
def test_a_record_that_is_not_theirs_reads_as_one_that_is_not_there(world, kind):
    said = {world.client.request(verb, _url(kind, record, tail), json=body, headers=_h()).json()["detail"]
            for record in ("r-2", "r-3", "r-9") for verb, tail, body in (("GET", "", None), ("POST", "", LINK), ("POST", "/remove", {"url": LINK["url"]}))}
    assert len(said) == 1 and next(iter(said)).endswith("was not found.")
    assert all(r["attachments"] == [] for r in world.db.rows(TABLES[kind]))


def test_only_a_document_of_the_records_own_client_can_be_kept(world):
    for document in (THEIRS, "cccccccc-2222-3333-4444-555555555555"):
        res = world.client.post(_url("receipt"), json={"name": "x.pdf", "document_id": document}, headers=_h())
        assert res.status_code == 404 and res.json()["detail"] == "That document was not found."
    assert world.db.rows("receipts")[0]["attachments"] == []


@pytest.mark.parametrize("body, words", [
    ({"name": "x", "url": "javascript:alert(1)"}, "http or https"), ({"name": "../x", "url": "https://a.in/x"}, "path"),
    ({"name": "", "url": "https://a.in/x"}, "needs a name"), ({"name": "x"}, "needs a link"),
    ({"name": "x", "url": "https://a.in/x", "document_id": DOC}, "expires within the hour"),
])
def test_what_cannot_be_kept_is_refused_in_words(world, body, words):
    res = world.client.post(_url("customer"), json=body, headers=_h())
    assert res.status_code == 422 and words in res.json()["detail"], res.text


def test_the_same_paper_twice_is_refused_and_one_already_gone_is_not_an_error(world):
    world.client.post(_url("supplier"), json=LINK, headers=_h())
    again = world.client.post(_url("supplier"), json={**LINK, "name": "again"}, headers=_h())
    assert again.status_code == 422 and "already attached" in again.json()["detail"]
    changes = len(world.audit)
    res = world.client.post(_url("supplier", tail="/remove"), json={"url": "https://a.in/other"}, headers=_h())
    assert res.status_code == 200 and res.json()["data"]["documents"] == [LINK]
    assert len(world.audit) == changes, "nothing changed and a change was recorded"


@pytest.mark.parametrize("kind", NOTES)
def test_an_issued_note_takes_another_paper_and_loses_none(world, kind):
    world.client.post(_url(kind), json=LINK, headers=_h())
    world.db.rows(TABLES[kind])[0]["status"] = "issued"
    added = world.client.post(_url(kind), json={"name": "Goods return note", "document_id": DOC}, headers=_h()).json()["data"]
    assert len(added["documents"]) == 2 and added["can_remove"] is False
    res = world.client.post(_url(kind, tail="/remove"), json={"url": LINK["url"]}, headers=_h())
    assert res.status_code == 409 and "has been issued" in res.json()["detail"]
    assert len(world.db.rows(TABLES[kind])[0]["attachments"]) == 2


def test_only_the_notes_freeze(world):
    assert {k for k, v in svc.KINDS.items() if v.keeps_when_issued} == set(NOTES)


def test_a_task_of_the_firms_own_keeps_a_link_and_has_no_store_to_take_a_file_from(world):
    world.db.seed("tasks", {"id": "t-1", "firm_id": FIRM, "client_id": None, "attachments": [], "updated_at": None, "deleted_at": None})
    assert world.client.post(_url("task", "t-1"), json=LINK, headers=_h()).json()["data"]["documents"] == [LINK]
    res = world.client.post(_url("task", "t-1"), json={"name": "x.pdf", "document_id": DOC}, headers=_h())
    assert res.status_code == 422 and "not about one client" in res.json()["detail"]


def test_two_people_adding_at_once_lose_neither_paper(world, monkeypatch):
    """The second read the list before the first wrote it. Its write names the stamp it read, finds the row moved on, and is refused in words."""
    row = world.db.rows("receipts")[0]
    real = svc.papers.add

    def _somebody_else_first(existing, *a, **k):
        row.update(attachments=[{"name": "first", "url": "https://a.in/first"}], updated_at="2026-12-27T01:00:01+00:00")
        return real(existing, *a, **k)
    monkeypatch.setattr(svc.papers, "add", _somebody_else_first)
    res = world.client.post(_url("receipt"), json=LINK, headers=_h())
    assert res.status_code == 409 and "same moment" in res.json()["detail"]
    assert [a["name"] for a in row["attachments"]] == ["first"]


def test_every_change_says_who_made_it_and_what_the_list_was(world):
    world.client.post(_url("sales-order"), json=LINK, headers=_h("Executive"))
    world.client.post(_url("sales-order", tail="/remove"), json={"url": LINK["url"]}, headers=_h())
    (first, first_kw), (second, second_kw) = world.audit
    assert first[:4] == (FIRM, "sales_order", "r-1", "update") and second[:4] == first[:4]
    assert first_kw["old_data"] == {"attachments": []} and first_kw["new_data"] == {"attachments": [LINK]} and first_kw["actor_id"]
    assert second_kw["old_data"] == {"attachments": [LINK]} and second_kw["new_data"] == {"attachments": []}


def test_a_stored_list_that_cannot_be_read_is_said_and_never_shown_as_fine(world):
    world.db.rows("vendors")[0]["attachments"] = [{"name": "x", "url": "javascript:alert(1)"}]
    data = world.client.get(_url("supplier"), headers=_h()).json()["data"]
    assert data["documents"] == [] and "http or https" in data["unreadable"]
    res = world.client.post(_url("supplier"), json=LINK, headers=_h())
    assert res.status_code == 422, "a paper was added over a list nobody could read"


# ── who ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_each_kind_asks_its_own_records_permission():
    pairs = {(r.path, m): route_change_actions(r) for r in door.router.routes for m in r.methods}
    for kind, k in svc.KINDS.items():
        assert k.read_pair[1] in PERMISSIONS[k.read_pair[0]] and k.write_pair[1] in PERMISSIONS[k.write_pair[0]]
        base = f"/api/kept-documents/{kind}/{{record_id}}"
        assert pairs[(base, "GET")] == [] and pairs[(base, "POST")] == [":".join(k.write_pair)] == pairs[(base + "/remove", "POST")]


@pytest.mark.parametrize("kind", TABLES)
def test_a_reviewer_reads_what_their_role_reads_and_changes_nothing(world, kind):
    k = svc.KINDS[kind]
    assert world.client.get(_url(kind), headers=_h("Reviewer")).status_code == (200 if "Reviewer" in {getattr(r, "value", r) for r in PERMISSIONS[k.read_pair[0]][k.read_pair[1]]} else 403)
    assert world.client.post(_url(kind), json=LINK, headers=_h("Reviewer")).status_code == 403


def test_the_screen_lists_the_kinds_the_server_does_and_asks_the_same_permission():
    src = (ROOT / "apps/web/lib/documents/recordPapers.ts").read_text(encoding="utf-8")
    listed = {m[0]: (m[1], m[2]) for m in re.findall(r'^  "?([a-z-]+)"?: \{ what: .*change: \["(\w+)", "(\w+)"\]', src, re.M)}
    assert listed == {k: v.write_pair for k, v in svc.KINDS.items()}
    drawn = {m for f in (ROOT / "apps/web").glob("**/*.tsx") if "node_modules" not in f.parts and ".next" not in f.parts
             for m in re.findall(r'<(?:PapersButton|RecordPapersDialog|RecordPapers) (?:key="\w+" )?kind="([a-z-]+)"', f.read_text(encoding="utf-8"))}
    assert drawn == set(svc.KINDS), "a kind has no screen, or a screen names one the server does not have"


# ── a template's checklist ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_templates_steps_are_judged_as_a_tasks_are():
    assert task_checklist.template_lines(["  Collect the statement ", "", "Reconcile it"]) == ["Collect the statement", "Reconcile it"]
    for lines, words in ((["x" * 301], "Step 1"), (["a", "A"], "twice"), ([f"s{i}" for i in range(51)], "at most 50")):
        with pytest.raises(ValueError, match=words):
            task_checklist.template_lines(lines)


@pytest.fixture
def templates(monkeypatch, dev_header_auth):
    import routers.task_templates as tt
    from main import app
    import repositories.task_extras_repository as extras
    db = FakeDB()
    db.seed("task_templates", {"id": "tpl-1", "firm_id": FIRM, "name": "GST filing", "default_priority": "high", "tags": [], "checklist": ["Collect", "Reconcile", "File"]})
    db.seed("task_templates", {"id": "tpl-2", "firm_id": FIRM, "name": "Old", "default_priority": "low", "tags": []})
    monkeypatch.setattr("repositories.task_template_repository._get_db", lambda: db)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    monkeypatch.setattr(tt, "assert_client_access", lambda *a, **k: None)
    events: list = []
    monkeypatch.setattr(extras.task_extras_repo, "log_event", lambda **k: events.append(k))
    return type("T", (), {"db": db, "client": TestClient(app, raise_server_exceptions=False), "events": events, "extras": extras.task_extras_repo})


def test_a_task_made_from_a_template_begins_with_its_steps_in_order(templates):
    res = templates.client.post("/api/task-templates/tpl-1/instantiate", json={"client_id": CLIENT}, headers=_h())
    assert res.status_code == 200, res.text
    assert (res.json()["data"]["checklist_steps"], res.json()["data"]["checklist_written"]) == (3, 3)
    steps = [e for e in templates.events if e["event_type"] == task_checklist.ADDED]
    assert [e["new_value"]["title"] for e in steps] == ["Collect", "Reconcile", "File"]
    replayed = task_checklist.replay([{**e, "id": i, "created_at": f"2026-12-27T00:00:0{i}"} for i, e in enumerate(steps)])
    assert (replayed["done"], replayed["total"]) == (0, 3) and [i["title"] for i in replayed["items"]] == ["Collect", "Reconcile", "File"]


def test_a_template_with_no_steps_makes_a_task_with_none(templates):
    data = templates.client.post("/api/task-templates/tpl-2/instantiate", json={"client_id": CLIENT}, headers=_h()).json()["data"]
    assert (data["checklist_steps"], data["checklist_written"]) == (0, 0)


def test_steps_that_could_not_be_written_are_counted_and_never_said_to_be_there(templates, monkeypatch):
    def _second_fails(**k):
        if k["event_type"] == task_checklist.ADDED and any(e["event_type"] == task_checklist.ADDED for e in templates.events):
            raise RuntimeError("down")
        templates.events.append(k)
    monkeypatch.setattr(templates.extras, "log_event", _second_fails)
    data = templates.client.post("/api/task-templates/tpl-1/instantiate", json={"client_id": CLIENT}, headers=_h()).json()["data"]
    assert (data["checklist_steps"], data["checklist_written"]) == (3, 1)


def test_the_steps_are_kept_on_the_template_and_a_bad_one_is_refused(templates):
    made = templates.client.post("/api/task-templates", json={"name": "New", "checklist": [" One ", "", "Two"]}, headers=_h())
    assert made.json()["data"]["template"]["checklist"] == ["One", "Two"]
    templates.client.put("/api/task-templates/tpl-1", json={"checklist": ["Only"]}, headers=_h())
    assert templates.db.rows("task_templates")[0]["checklist"] == ["Only"]
    templates.client.put("/api/task-templates/tpl-1", json={"name": "Renamed"}, headers=_h())
    assert templates.db.rows("task_templates")[0]["checklist"] == ["Only"], "an edit that did not send the steps took them away"
    assert templates.client.put("/api/task-templates/tpl-1", json={"checklist": ["a", "a"]}, headers=_h()).status_code == 422


def test_every_kinds_save_starts_at_the_servers_own_client_and_names_the_record_the_firm_and_the_client():
    """The signed-in role holds no write on most of these tables, and a list kept in lambdas is one the tree-wide rule cannot follow."""
    import ast
    tree = ast.parse((ROOT / "apps/api/services/kept_documents_service.py").read_text(encoding="utf-8"))
    writes = [ast.unparse(n.body) for n in ast.walk(tree) if isinstance(n, ast.Lambda) and ".update(" in ast.unparse(n.body)]
    assert len(writes) == len(svc.KINDS)
    for w in writes:
        assert w.startswith("privileged_for(db).table("), w
        assert ".eq('id', i)" in w and ".eq('firm_id', f)" in w and (".eq('client_id', c)" in w or "'tasks'" in w), w
