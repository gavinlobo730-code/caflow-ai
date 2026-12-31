"""POST-B-123: an income-tax notice a CA types is a row of `government_notices`, the one register, and everything that reads the register sees it.

THE FAULT. The income-tax notices screen wrote `it_notices` straight from the browser and nothing else in the product read that table: a scrutiny notice
entered there never lowered the client's health score, made no task, told no partner, and its response date was on no list. The AI's reading of the same
paper went to `government_notices` and did all four.
"""
from __future__ import annotations

import ast
import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import routers.health as health
import routers.income_tax_notices as door
import services.income_tax_notice_service as svc
from core.ist_clock import ist_today
from domain import notices
from domain.ai.extraction_schemas import NOTICE_TYPES
from tests.e2e_harness import FakeDB
from services import client_health_scoring

API = Path(__file__).resolve().parents[1]
WEB = API.parents[1] / "apps" / "web"
FIRM, OTHER = "firm-001", "firm-002"
CLIENT, UNREACHED = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
ITS_CLIENTS = {FIRM: [CLIENT, "22222222-2222-3333-4444-555555555555"]}
ITS_MEMBERS = {FIRM: ["Reviewer-1", "Executive-1", "Manager-1"]}
TODAY = ist_today()
URL = "/api/income-tax/notices"


@pytest.fixture
def world(monkeypatch, dev_header_auth):
    from main import app
    db = FakeDB()
    for uid, role in (("Partner-1", "Partner"), ("Partner-2", "Partner"), ("Executive-1", "Executive")):
        db.seed("users", {"id": uid, "firm_id": FIRM, "email": f"{uid}@f.in", "role": role, "is_active": True})
    monkeypatch.setattr(door, "_reader", lambda: db)
    monkeypatch.setattr(door, "_writer", lambda: db)
    monkeypatch.setattr(door, "can_access_client", lambda user, client: client != UNREACHED)
    monkeypatch.setattr(door, "assert_partner_for_internal_id", lambda *a, **k: None)
    removed: list[list[str]] = []

    class _Folder:
        def remove(self, paths):
            removed.append(paths)
            return [{"name": p} for p in paths]
    monkeypatch.setattr(svc, "storage_folder", lambda *parts: _Folder())
    audit, timeline = [], []
    monkeypatch.setattr(svc, "log_event", lambda *a, **k: audit.append((a, k)))
    monkeypatch.setattr(svc.timeline_service, "log_timeline_event", lambda **k: timeline.append(k))
    client = TestClient(app, raise_server_exceptions=False)
    return type("W", (), {"db": db, "client": client, "audit": audit, "timeline": timeline, "removed": removed})


def _h(role="Partner"):
    return {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}


def _typed(**over):
    return {"client_id": CLIENT, "section": "143(2)", "assessment_year": "2025-26", "received_on": (TODAY - timedelta(days=3)).isoformat(),
            "response_due_date": (TODAY + timedelta(days=12)).isoformat(), "amount_demanded_paise": 12_34_567_00, "reference_no": "ITBA/AST/S/1",
            "notes": "Details of expenses", **over}


def _record(world, role="Partner", **over):
    r = world.client.post(URL, json=_typed(**over), headers=_h(role))
    assert r.status_code == 200, r.text
    return r.json()["data"]["notice"]


# ── what a typed notice does ─────────────────────────────────────────────────

def test_a_typed_notice_is_in_the_register_stands_at_once_and_is_answered_for_by_the_person_who_typed_it(world):
    made = _record(world, "Executive")
    [row] = world.db.rows("government_notices")
    assert world.db.rows("it_notices") == []
    assert (row["notice_type"], row["authority"], row["section"], row["status"]) == ("income_tax_notice", "Income Tax Department", "143(2)", "open")
    assert row["amount_demanded_paise"] == 12_34_567_00 and row["description"] == "Details of expenses" and row["received_on"] == _typed()["received_on"]
    assert row["ca_approved"] is True and row["ca_approved_by"] == "Executive-1" and row["ca_approved_at"]
    assert made["label"] == "Income tax notice under s.143(2)" and made["task_created"] is True


def test_it_makes_the_response_task_an_approved_reading_makes_and_tells_the_other_partners(world):
    _record(world)
    [task] = world.db.rows("tasks")
    assert task["title"] == "Respond to income tax notice under s.143(2) from Income Tax Department"
    assert task["due_date"] == _typed()["response_due_date"] and task["priority"] == "high" and task["source"] == "Income Tax"
    assert world.db.rows("government_notices")[0]["task_id"] == task["id"]
    told = world.db.rows("notifications")
    assert [n["user_id"] for n in told] == ["Partner-2"], "the partner who typed it is not told about it, and an executive is not a partner"
    assert told[0]["action_url"] == "/income-tax/notices" and told[0]["title"].startswith("Income tax notice recorded")
    assert [t["event_type"] for t in world.timeline] == ["notice_recorded"] and [a[0][3] for a in world.audit] == ["create"]


@pytest.mark.parametrize("status", ["responded", "closed", "appeal"])
def test_one_typed_as_already_answered_asks_nobody_for_anything(world, status):
    made = _record(world, status=status)
    assert world.db.rows("tasks") == [] and world.db.rows("notifications") == [] and made["task_wanted"] is False


def test_the_clients_health_counts_it_and_an_overdue_one_makes_the_client_critical(world):
    quiet = client_health_scoring._dim_compliance_health_db(world.db, CLIENT, FIRM)
    _record(world, response_due_date=(TODAY - timedelta(days=1)).isoformat())
    assert client_health_scoring._dim_compliance_health_db(world.db, CLIENT, FIRM) == quiet - 20
    assert client_health_scoring._detect_hard_override_with_reason_db(world.db, CLIENT, FIRM)[0] == "notice_deadline_missed"
    [line] = health._dimension_detail_db(world.db, CLIENT, FIRM, "open_notices")
    assert line["label"].startswith("Income tax notice under s.143(2): reply was due ") and line["action_url"] == f"/clients/{CLIENT}/compliance"


def test_an_amount_nobody_typed_is_not_recorded_and_a_typed_nil_is_nil(world):
    assert _record(world, amount_demanded_paise=None, reference_no=None)["amount_demanded_paise"] is None
    assert _record(world, amount_demanded_paise=0, reference_no=None)["amount_demanded_paise"] == 0


# ── what is refused ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("over, words", [
    ({"received_on": (TODAY + timedelta(days=1)).isoformat()}, "has not come yet"),
    ({"received_on": (TODAY - timedelta(days=4000)).isoformat(), "response_due_date": None}, "more than 10 years ago"),
    ({"response_due_date": (TODAY + timedelta(days=900)).isoformat()}, "more than two years away"),
])
def test_a_day_no_notice_could_carry_is_refused_in_words_and_nothing_is_kept(world, over, words):
    r = world.client.post(URL, json=_typed(**over), headers=_h())
    assert r.status_code == 422 and words in r.text, r.text
    assert world.db.rows("government_notices") == [] and world.db.rows("tasks") == []


def test_a_notice_found_after_its_reply_date_had_passed_is_recorded(world):
    _record(world, response_due_date=(TODAY - timedelta(days=30)).isoformat())
    assert len(world.db.rows("government_notices")) == 1


def test_one_paper_is_one_row_whichever_way_it_came_in(world):
    world.db.seed("government_notices", {"id": "read", "firm_id": FIRM, "client_id": CLIENT, "notice_type": "income_tax_notice", "reference_no": "ITBA/AST/S/1"})
    r = world.client.post(URL, json=_typed(), headers=_h())
    assert r.status_code == 409 and "ITBA/AST/S/1" in r.text
    _record(world, client_id="22222222-2222-3333-4444-555555555555")


@pytest.mark.parametrize("method, role, status", [
    ("post", "Reviewer", 403), ("post", "Executive", 200), ("get", "Reviewer", 200),
    ("patch", "Reviewer", 403), ("patch", "Executive", 200), ("delete", "Executive", 403), ("delete", "Manager", 200), ("delete", "Partner", 200)])
def test_who_may(world, method, role, status):
    world.db.seed("government_notices", {"id": "n1", "firm_id": FIRM, "client_id": CLIENT, "notice_type": "income_tax_notice", "status": "open",
                                         "ca_approved": True})
    send = {"post": lambda: world.client.post(URL, json=_typed(), headers=_h(role)), "get": lambda: world.client.get(URL, headers=_h(role)),
            "patch": lambda: world.client.patch(f"{URL}/n1", json={"status": "responded"}, headers=_h(role)),
            "delete": lambda: world.client.delete(f"{URL}/n1", headers=_h(role))}[method]
    r = send()
    assert r.status_code == status, r.text


# ── the list ─────────────────────────────────────────────────────────────────

def test_the_list_is_every_income_tax_notice_of_the_firm_typed_or_read_and_no_other_kind(world):
    base = {"firm_id": FIRM, "client_id": CLIENT, "status": "open"}
    world.db.seed("government_notices", {**base, "id": "typed", "notice_type": "income_tax_notice", "section": "148", "received_on": "2026-05-01", "ca_approved": True,
                                         "notice_storage_path": f"{FIRM}/{CLIENT}/notices/typed/a.pdf"})
    world.db.seed("government_notices", {**base, "id": "read", "notice_type": "income_tax_demand", "issue_date": "2026-06-01", "ca_approved": False})
    world.db.seed("government_notices", {**base, "id": "gst", "notice_type": "gst_scrutiny"})
    world.db.seed("government_notices", {**base, "id": "elsewhere", "firm_id": OTHER, "notice_type": "income_tax_notice"})
    rows = world.client.get(URL, headers=_h()).json()["data"]["notices"]
    assert [r["id"] for r in rows] == ["read", "typed"]
    assert rows[1]["has_notice_document"] is True and rows[1]["has_response_document"] is False
    assert not {"notice_storage_path", "response_storage_path", "firm_id"} & set(rows[1]), "the place of a file in the store is not the browser's business"
    assert rows[0]["label"] == "Income tax demand"


def test_the_list_is_the_callers_own_clients(world, monkeypatch):
    for i, c in enumerate((CLIENT, UNREACHED)):
        world.db.seed("government_notices", {"id": f"n{i}", "firm_id": FIRM, "client_id": c, "notice_type": "income_tax_notice"})
    monkeypatch.setattr(door, "effective_client_ids", lambda user: {CLIENT})
    assert [r["id"] for r in world.client.get(URL, headers=_h("Executive")).json()["data"]["notices"]] == ["n0"]
    monkeypatch.setattr(door, "effective_client_ids", lambda user: set())
    assert world.client.get(URL, headers=_h("Executive")).json()["data"]["notices"] == []


# ── moving one on, and removing one ──────────────────────────────────────────

def test_answering_a_notice_says_its_task_is_still_open_and_does_not_touch_the_task(world):
    made = _record(world)
    out = world.client.patch(f"{URL}/{made['id']}", json={"status": "responded"}, headers=_h()).json()["data"]["notice"]
    assert out["status"] == "responded" and out["response_task_open"] is True
    assert world.db.rows("tasks")[0]["status"] == "todo"
    world.db.rows("tasks")  # the row list is a copy; finish the task through the store
    world.db.table("tasks").update({"status": "completed"}).eq("id", made["task_id"]).execute()
    assert world.client.patch(f"{URL}/{made['id']}", json={"status": "closed"}, headers=_h()).json()["data"]["notice"]["response_task_open"] is False


def test_a_reading_nobody_has_checked_is_not_moved_on(world):
    world.db.seed("government_notices", {"id": "read", "firm_id": FIRM, "client_id": CLIENT, "notice_type": "income_tax_notice", "status": "open", "ca_approved": False})
    r = world.client.patch(f"{URL}/read", json={"status": "closed"}, headers=_h())
    assert r.status_code == 409 and "nobody has checked it yet" in r.text and world.db.rows("government_notices")[0]["status"] == "open"


def test_two_people_moving_one_notice_at_once_do_not_overwrite_each_other(world):
    made = _record(world)
    as_read = {**world.db.rows("government_notices")[0]}
    world.client.patch(f"{URL}/{made['id']}", json={"status": "appeal"}, headers=_h())
    with pytest.raises(svc.NoticeRefused) as e:
        svc.set_status(world.db, world.db, {"firm_id": FIRM}, as_read, "closed")
    assert e.value.status_code == 409 and world.db.rows("government_notices")[0]["status"] == "appeal"


def test_removing_a_notice_removes_its_documents_keeps_the_whole_row_in_the_log_and_leaves_the_task(world):
    made = _record(world)
    paths = {"notice_storage_path": f"{FIRM}/{CLIENT}/notices/x/a.pdf", "response_storage_path": f"{FIRM}/{CLIENT}/notices/x/b.pdf"}
    world.db.table("government_notices").update(paths).eq("id", made["id"]).execute()
    out = world.client.delete(f"{URL}/{made['id']}", headers=_h()).json()["data"]
    assert out == {"deleted": True, "documents_left_behind": 0, "response_task_open": True}
    assert world.db.rows("government_notices") == [] and len(world.db.rows("tasks")) == 1
    assert world.removed == [[paths["notice_storage_path"]], [paths["response_storage_path"]]]
    (args, kept) = world.audit[-1]
    assert args[3] == "delete" and kept["old_data"]["section"] == "143(2)"


@pytest.mark.parametrize("row", [
    {"firm_id": OTHER}, {"client_id": UNREACHED}, {"notice_type": "gst_scrutiny"}, None])
def test_another_firms_an_unreached_clients_a_gst_one_and_a_missing_one_say_the_same_words(world, row):
    if row is not None:
        world.db.seed("government_notices", {"id": "n1", "firm_id": FIRM, "client_id": CLIENT, "notice_type": "income_tax_notice", "status": "open",
                                             "ca_approved": True, **row})
    for r in (world.client.patch(f"{URL}/n1", json={"status": "closed"}, headers=_h()), world.client.delete(f"{URL}/n1", headers=_h())):
        assert r.status_code == 404 and "Notice not found" in r.text
    assert len(world.db.rows("government_notices")) == (0 if row is None else 1)


# ── the words, and the links ─────────────────────────────────────────────────

def test_every_type_a_notice_may_have_has_words():
    assert set(notices.LABELS) == set(NOTICE_TYPES)
    assert notices.label({"notice_type": "gst_scrutiny"}, inside_a_sentence=True) == "GST scrutiny notice"
    assert notices.label({"notice_type": "something new"}) == "Government notice"
    assert set(door.Status.__args__) == set(notices.STATUSES)


def _client_links() -> dict[str, set[str]]:
    """Every client page a string the API builds points at: an f-string beginning "/clients/{...}/". A route's own path is a plain string."""
    found: dict[str, set[str]] = {}
    for folder in ("routers", "services", "domain", "jobs"):
        for path in (API / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.JoinedStr) and len(node.values) >= 3 and isinstance(node.values[0], ast.Constant) and node.values[0].value == "/clients/":
                    tail = node.values[2]
                    if isinstance(tail, ast.Constant) and re.match(r"/[a-z]", str(tail.value)):
                        found.setdefault(re.split(r"[?#]", tail.value)[0].strip("/"), set()).add(path.relative_to(API).as_posix())
    return found


@pytest.mark.skipif(not WEB.is_dir(), reason="frontend not in this checkout")
def test_every_client_page_the_api_links_to_exists():
    """The health screen's "Respond", "Acknowledge" and "Update Status" buttons opened /notices, /insights and /work under a client, and no such page
    was ever built."""
    links = _client_links()
    assert {"compliance", "ai-insights", "tasks", "documents"} <= set(links), sorted(links)
    missing = {page: sorted(where) for page, where in links.items() if not (WEB / "app/clients/[id]" / page / "page.tsx").exists()}
    assert not missing, f"the API links to a client page that does not exist: {missing}"
