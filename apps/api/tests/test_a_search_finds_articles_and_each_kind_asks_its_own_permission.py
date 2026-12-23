"""The global search finds knowledge-base articles, and a kind of result is returned only to who may open its screen (POST-B-287).

WHAT WAS WRONG. `GET /api/search` asks for the client list (`client:read`) and nothing else, and answered with journals, ledgers, engagement
letters, tasks, documents and digital signatures as well. A Partner who blocked a member from accounting had not blocked the narrations of
the journals: the member read them by searching. Each kind is held now to the permission its own screen asks, in one table.

WHAT WAS MISSING. An article could be found only on the knowledge page itself. It is found here by the knowledge service's own search, so
what a person may read is decided once: the firm's and departments' articles, a client's where the client is theirs, and the internal
practice's for a Partner.
"""
from __future__ import annotations

import pytest

import routers.search as search
import services.knowledge_service as kb
from core.permissions import is_known_permission
from tests.e2e_harness import FakeDB

FIRM, MINE, THEIRS, INTERNAL = "F1", "C-MINE", "C-THEIRS", "C-PRACTICE"


@pytest.fixture()
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(kb, "_USE_MOCK", False)
    monkeypatch.setattr(kb, "_db", lambda: fake)
    monkeypatch.setattr(kb, "is_internal_client", lambda cid, fid: cid == INTERNAL)
    monkeypatch.setattr(kb, "is_assigned", lambda firm_id, user_id, client_id: client_id == MINE)
    monkeypatch.setattr(search, "_USE_MOCK", False)
    monkeypatch.setattr(search, "_db", lambda: fake)
    monkeypatch.setattr(search, "effective_client_ids", lambda u: None)
    monkeypatch.setattr(search.client_repo, "find_all", lambda **k: [{"id": MINE, "client_name": "Rent Collectors", "gstin": None}])
    for repo in ("repositories.task_repository.task_repo", "repositories.dsc_repository.dsc_repo"):
        monkeypatch.setattr(f"{repo}.find_all", _rows_of(repo), raising=True)
    fake.seed("client_documents", {"id": "d1", "firm_id": FIRM, "client_id": MINE, "file_name": "rent.pdf", "created_at": "2026-11-01T10:00:00+00:00"})
    fake.seed("chart_of_accounts", {"id": "a1", "firm_id": FIRM, "account_code": "5100", "account_name": "Rent", "client_id": MINE})
    fake.seed("journal_entries", {"id": "j1", "firm_id": FIRM, "narration": "Rent for June", "entry_date": "2026-06-30", "client_id": MINE})
    fake.seed("leads", {"id": "l1", "firm_id": FIRM, "company_name": "Rent Leads", "stage": "Lead"})
    fake.seed("engagements", {"id": "e1", "firm_id": FIRM, "title": "Rent engagement", "status": "Sent", "client_id": MINE})
    return fake


def _rows_of(repo):
    rows = {"task": [{"id": "t1", "title": "Rent task", "client_id": MINE}], "dsc": [{"id": "s1", "holder_name": "Rent Holder"}]}
    kind = repo.split(".")[1].split("_")[0]
    return lambda *a, **k: rows[kind]


def _article(db, aid, title, text, scope="firm", client=None):
    db.seed("knowledge_articles", {"id": aid, "firm_id": FIRM, "scope": scope, "client_id": client, "title": title, "is_archived": False,
                                   "current_version": 1, "updated_at": "2026-11-01T10:00:00+00:00", "tags": []})
    db.seed("knowledge_article_versions", {"firm_id": FIRM, "article_id": aid, "version": 1, "content": text})


def _search(q="rent", role="Partner", blocked=()):
    user = {"id": "u1", "firm_id": FIRM, "role": role, "permission_overrides": {pair: False for pair in blocked}}
    return search.global_search(q=q, current_user=user)["data"]["results"]


def test_an_article_is_found_by_its_title_or_its_text_and_opens_where_it_is_kept(db):
    _article(db, "k1", "TDS on rent", "Section 194-I.")
    _article(db, "k2", "Property clients", "Ask for the rent agreement.", scope="client", client=MINE)
    got = {r["id"]: r for r in _search() if r["category"] == "knowledge"}
    assert got["k1"] == {"id": "k1", "category": "knowledge", "title": "TDS on rent", "subtitle": "Firm article", "href": "/knowledge?article=k1"}
    assert (got["k2"]["subtitle"], got["k2"]["href"]) == ("Client article · in its text", f"/clients/{MINE}/knowledge?article=k2")


def test_an_article_of_a_client_who_is_not_theirs_or_of_the_practice_is_not_found(db):
    _article(db, "k1", "Rent, theirs", "x", scope="client", client=THEIRS)
    _article(db, "k2", "Rent, the practice's", "x", scope="client", client=INTERNAL)
    _article(db, "k3", "Rent, mine", "x", scope="client", client=MINE)
    assert [r["id"] for r in _search(role="Executive") if r["category"] == "knowledge"] == ["k3"]
    assert {r["id"] for r in _search(role="Partner") if r["category"] == "knowledge"} >= {"k2", "k3"}


def test_more_words_than_an_article_search_takes_still_answers_with_the_other_kinds(db, monkeypatch):
    told = []
    monkeypatch.setattr(search, "capture_soft_failure", lambda *a, **k: told.append(k.get("operation")))
    assert _search("one two three four five six seven eight nine") == []
    assert "search.knowledge" not in told


@pytest.mark.parametrize("pair, gone", [
    (("accounting", "read"), {"accounts", "journals"}), (("engagement", "read"), {"engagements"}), (("task", "read"), {"tasks"}),
    (("document", "read"), {"documents"}), (("dsc", "read"), {"dsc"}), (("knowledge", "read"), {"knowledge"}),
])
def test_a_member_blocked_from_a_screen_does_not_find_its_rows_by_searching(db, pair, gone):
    _article(db, "k1", "TDS on rent", "x")
    everything = {r["category"] for r in _search()}
    assert everything == set(search.KIND_NEEDS), "the seed holds one of every kind"
    assert {r["category"] for r in _search(blocked=[pair])} == everything - gone


def test_every_kind_names_a_permission_that_exists():
    assert all(is_known_permission(*pair) for pair in search.KIND_NEEDS.values())
