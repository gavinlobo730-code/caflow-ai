"""A practice sends a client a list of questions, and the client answers on the portal (POST-A-207).

WHAT WAS WRONG
    A document could be asked for on the portal and a question could not. What a practice needs to know each season (what was sold, what was paid, what changed) was asked by
    phone and kept nowhere, and nothing turned an answer into work for whoever prepares the return.

WHAT IS HELD
    * a question is asked only where the answer it depends on was given; what is not answered is said, never shown as a zero or a no;
    * a client saves part-way and nobody is told; sending makes a version, sending again makes another and the first is kept with what changed marked;
    * a client reaches only their own list and only the files they sent for it;
    * an answer makes a piece of work, ticked against the answer it was done for, and a changed answer opens it again;
    * changing the firm's list changes nothing a client was already asked.
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from core import db_provider
from core.permissions import Role
from domain.practice import questionnaire_lists, questionnaires as rule
from repositories import client_repository
from services import portal_notice_service, portal_upload_service, questionnaire_service as svc
from tests.e2e_harness import FakeDB
from tests import stores

FIRM, CLIENT, OTHER = "f-207", "c-207", "c-other"
PARTNER = {"auth_user_id": "a-1", "id": "u-1", "firm_id": FIRM, "email": "p@test.example", "full_name": "Priya Partner", "role": Role.PARTNER.value}
PORTAL = {"portal": True, "firm_id": FIRM, "client_id": CLIENT, "portal_contact_id": "pc-1", "email": "owner@client.example", "name": "Meena Shah", "role": "PortalClient"}
QUESTIONS = [
    {"key": "sold", "kind": "yes_no", "words": "Did you sell anything?", "required": True, "section": "Sales"},
    {"key": "what", "kind": "words", "words": "What?", "only_if": {"key": "sold", "is": "yes"}, "required": True, "work": "Work out the gain"},
    {"key": "papers", "kind": "files", "words": "The papers", "only_if": {"key": "sold", "is": "yes"}},
    {"key": "rent", "kind": "amount", "words": "Rent received", "work": "Enter the rent"},
]
PDF = b"%PDF-1.7\n%%EOF\n"


@pytest.fixture
def world(monkeypatch):
    from core.auth import get_current_user
    from core.portal_auth import get_current_portal_client
    from main import app
    db = FakeDB()
    for name in ("service_db", "service_db_or_none", "request_db"):
        monkeypatch.setattr(db_provider, name, lambda: db)
    for module in (db_provider, svc):
        monkeypatch.setattr(module, "privileged_for", lambda d: d)
    monkeypatch.setattr(portal_upload_service, "_store", lambda *_a: None)
    told, answered, logged = [], [], []
    monkeypatch.setattr(svc, "log_event", lambda _firm, kind, _id, action, **k: logged.append((kind, action, k.get("actor_id"), k.get("actor_email"))))
    monkeypatch.setattr(portal_notice_service, "questions_sent", lambda f, c, row, again=False: told.append((c, row["title"], row.get("asked_again"), again)) or {"contacts": 1, "emailed": 1, "reason": None})
    monkeypatch.setattr(portal_notice_service, "client_answered", lambda f, c, row, version, name=None: answered.append((c, version, name)))
    monkeypatch.setattr(client_repository.client_repo, "find_by_id", lambda cid, firm_id=None: {"id": cid, "firm_id": FIRM, "client_name": "X"})
    db.seed("users", {"id": "u-1", "firm_id": FIRM, "role": "Partner", "deleted_at": None})
    tasks = list(stores.TASKS_ROWS)
    stores.TASKS_ROWS.clear()
    w = type("W", (), {})()
    w.db, w.told, w.answered, w.logged = db, told, answered, logged
    w.api, w.user, w.portal = TestClient(app), dict(PARTNER), dict(PORTAL)
    app.dependency_overrides[get_current_user] = lambda: w.user
    app.dependency_overrides[get_current_portal_client] = lambda: w.portal
    try:
        yield w
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_portal_client, None)
        stores.TASKS_ROWS[:] = tasks


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _own_list(w, questions=QUESTIONS):
    return _ok(w.api.post("/api/questionnaires/lists", json={"name": "Sales", "purpose": "itr", "questions": questions}))["id"]


def _sent(w, **over):
    return _ok(w.api.post("/api/questionnaires", json={"client_id": CLIENT, "list_id": _own_list(w), "period": "2026-27", **over}))["id"]


def _send(w, qid, answers, code=200):
    r = w.api.post(f"/api/portal/self/questions/{qid}/send", json={"answers": answers})
    assert r.status_code == code, r.text
    return r.json()["data"] if code == 200 else r.json()["detail"]


def _staff(w, qid=None):
    rows = _ok(w.api.get("/api/questionnaires", params={"client_id": CLIENT}))["questionnaires"]
    return rows if qid is None else next(r for r in rows if r["id"] == qid)


# ---- the grammar ------------------------------------------------------------------------------------------------------------------------------

def test_the_two_lists_the_product_comes_with_can_be_sent_and_name_no_law():
    for key, (_name, purpose, _about, questions) in questionnaire_lists.BUILT_IN.items():
        assert rule.problem_with(questions) is None, key
        assert purpose in rule.PURPOSES and rule.as_kept(questions) == rule.as_kept(rule.as_kept(questions))
        text = " ".join(str(v) for q in questions for v in q.values()).lower()
        assert "section " not in text and "§" not in text and "%" not in text, f"{key} states law, which goes stale"
        assert any(q.get("work") for q in questions)


@pytest.mark.parametrize("questions, says", [
    ([], "at least one"), ([{**QUESTIONS[0]}] * 2, "same name"), ([{"key": "A b", "kind": "words", "words": "x"}], "no name"),
    ([{"key": "a", "kind": "poem", "words": "x"}], "how it is answered"), ([{"key": "a", "kind": "words", "words": " "}], "write the question"),
    ([{"key": "a", "kind": "choice", "words": "x", "choices": ["one"]}], "2 to 12"), ([QUESTIONS[1]], "earlier question"),
    ([{"key": "a", "kind": "words", "words": "x"}, {"key": "b", "kind": "words", "words": "y", "only_if": {"key": "a", "is": "yes"}}], "a yes, a no or a choice"),
    ([{"key": "a", "kind": "words", "words": "x" * 301}], "at most 300"), ("not a list", "at least one")])
def test_a_list_that_could_not_be_answered_is_refused_in_words(questions, says):
    assert says in rule.problem_with(questions)


def test_a_question_is_asked_only_where_the_one_it_depends_on_was_answered_so():
    chain = [*QUESTIONS[:2], {"key": "deep", "kind": "words", "words": "Deeper", "only_if": {"key": "c", "is": "x"}}]
    assert [q["key"] for q in rule.asked(QUESTIONS, {})] == ["sold", "rent"]
    assert [q["key"] for q in rule.asked(QUESTIONS, {"sold": "yes"})] == ["sold", "what", "papers", "rent"]
    assert [q["key"] for q in rule.asked(chain, {"c": "x"})] == ["sold"], "it hangs from a question that was not asked"


@pytest.mark.parametrize("key, value", [("sold", "maybe"), ("rent", -1), ("rent", "500"), ("rent", True), ("rent", 10 ** 14), ("what", 5), ("what", "x" * 2001), ("papers", "d-1")])
def test_an_answer_that_is_not_one_is_refused_and_names_its_question(key, value):
    with pytest.raises(rule.CannotBeTaken) as e:
        rule.taken(QUESTIONS, {key: value}, [])
    assert next(q["words"] for q in QUESTIONS if q["key"] == key) in str(e.value)


def test_what_is_not_answered_is_said_and_never_a_zero_or_a_no():
    said = {line["key"]: line["answer"] for line in rule.lines(QUESTIONS, {"sold": "yes", "rent": 0}, {})}
    assert said == {"sold": "Yes", "what": rule.NOT_ANSWERED, "papers": rule.NOT_ANSWERED, "rent": "₹0.00"}
    assert "what" not in {line["key"] for line in rule.lines(QUESTIONS, {"sold": "no"}, {})}, "a question nobody was asked is not shown as unanswered"


# ---- sending, saving, answering --------------------------------------------------------------------------------------------------------------

def test_a_client_saves_part_way_tells_nobody_and_sends_when_ready(world):
    qid = _sent(world)
    assert world.told == [(CLIENT, "Sales", None, False)] and _staff(world, qid)["state"] == "sent"
    saved = _ok(world.api.put(f"/api/portal/self/questions/{qid}/draft", json={"answers": {"sold": "yes", "stranger": "x"}}))
    assert saved["answers"] == {"sold": "yes"} and world.answered == [] and _staff(world, qid)["state"] == "started"
    assert _staff(world, qid)["lines"] == [], "what a client has not sent is theirs"
    assert "Please answer \"What?\"" in _send(world, qid, {"sold": "yes"}, 422)
    assert _send(world, qid, {"sold": "yes", "what": "A flat", "rent": 1200000})["version"] == 1
    row = _staff(world, qid)
    assert row["state"] == "answered" and [(line["words"], line["answer"]) for line in row["lines"]] == [
        ("Did you sell anything?", "Yes"), ("What?", "A flat"), ("The papers", "Not answered"), ("Rent received", "₹12,000.00")]
    assert world.answered == [(CLIENT, 1, "Meena Shah")]
    [task] = stores.TASKS_ROWS
    assert task["client_id"] == CLIENT and "Work out the gain" in task["description"]


def test_sending_again_keeps_the_first_and_marks_what_changed(world):
    qid = _sent(world)
    _send(world, qid, {"sold": "yes", "what": "A flat"})
    _send(world, qid, {"sold": "no", "what": "A flat"})
    row = _staff(world, qid)
    assert [v["version"] for v in row["versions"]] == [2, 1] and len(stores.TASKS_ROWS) == 1, "one task, however often it is sent"
    assert {line["key"]: line.get("was") for line in row["lines"]} == {"sold": "Yes", "rent": None}
    kept = [r["answers"] for r in sorted(world.db.rows("client_questionnaire_answers"), key=lambda r: r["version"])]
    assert kept == [{"sold": "yes", "what": "A flat"}, {"sold": "no"}], "an answer to a question no longer asked is not sent"
    first = _ok(world.api.get(f"/api/questionnaires/{qid}/versions/1"))
    assert first["lines"][1]["answer"] == "A flat" and world.api.get(f"/api/questionnaires/{qid}/versions/9").status_code == 404
    assert world.logged == [("questionnaire_list", "create", "a-1", "p@test.example"), ("client_questionnaire", "create", "a-1", "p@test.example"), *[("client_questionnaire", "answered", None, "owner@client.example")] * 2]
    assert _send(world, qid, {"sold": "no"})["unchanged"] is True and len(world.db.rows("client_questionnaire_answers")) == 2


def test_the_client_sees_their_last_answers_and_a_draft_over_them(world):
    qid = _sent(world)
    _send(world, qid, {"sold": "no"})
    def mine():
        return _ok(world.api.get("/api/portal/self/questions"))["questionnaires"][0]
    assert (mine()["answers"], mine()["unsent"], mine()["times_sent"]) == ({"sold": "no"}, False, 1)
    _ok(world.api.put(f"/api/portal/self/questions/{qid}/draft", json={"answers": {"sold": "yes"}}))
    assert (mine()["answers"], mine()["unsent"]) == ({"sold": "yes"}, True) and _staff(world, qid)["state"] == "answering_again"


def test_a_closed_list_takes_nothing_and_asking_again_opens_it(world):
    qid = _sent(world)
    _ok(world.api.put(f"/api/portal/self/questions/{qid}/draft", json={"answers": {"sold": "yes"}}))
    _ok(world.api.post(f"/api/questionnaires/{qid}/close"))
    assert [r["draft"] for r in world.db.rows("client_questionnaires") if r["id"] == qid] == [None]      # what was half typed is not kept
    assert "closed these questions" in _send(world, qid, {"sold": "no"}, 409)
    assert world.api.put(f"/api/portal/self/questions/{qid}/draft", json={"answers": {}}).status_code == 409
    _ok(world.api.post(f"/api/questionnaires/{qid}/ask-again", json={"words": "Please add the rent."}))
    assert world.told[-1] == (CLIENT, "Sales", "Please add the rent.", True)
    assert _ok(world.api.get("/api/portal/self/questions"))["questionnaires"][0]["asked_again"] == "Please add the rent."
    _send(world, qid, {"sold": "no"})
    assert _ok(world.api.get("/api/portal/self/questions"))["questionnaires"][0]["asked_again"] is None


# ---- whose it is ------------------------------------------------------------------------------------------------------------------------------

def test_another_clients_list_is_a_missing_one(world):
    qid = _sent(world)
    world.portal = {**PORTAL, "client_id": OTHER}
    assert _ok(world.api.get("/api/portal/self/questions"))["questionnaires"] == []
    for call in (lambda: world.api.post(f"/api/portal/self/questions/{qid}/send", json={"answers": {"sold": "no"}}),
                 lambda: world.api.put(f"/api/portal/self/questions/{qid}/draft", json={"answers": {"sold": "no"}}),
                 lambda: world.api.post(f"/api/portal/self/questions/{qid}/files/papers", files={"file": ("a.pdf", io.BytesIO(PDF), "application/pdf")})):
        assert call().status_code == 404
    assert world.db.rows("client_questionnaire_answers") == []


def test_a_member_not_on_the_client_reads_and_changes_nothing(world, monkeypatch):
    qid = _sent(world)
    from core import authz
    world.user = {**PARTNER, "id": "u-9", "auth_user_id": "a-9", "role": Role.EXECUTIVE.value}
    monkeypatch.setattr(authz, "effective_client_ids", lambda _u: set())
    monkeypatch.setattr(authz, "can_access_client", lambda *_a, **_k: False, raising=False)
    calls = [world.api.get("/api/questionnaires", params={"client_id": CLIENT}), world.api.get(f"/api/questionnaires/{qid}/versions/1"), world.api.post(f"/api/questionnaires/{qid}/close"),
             world.api.post(f"/api/questionnaires/{qid}/ask-again", json={}), world.api.post(f"/api/questionnaires/{qid}/work/what", json={"done": True}),
             world.api.post("/api/questionnaires", json={"client_id": CLIENT, "list_key": "gst_month"})]
    assert {c.status_code for c in calls} <= {403, 404}, [c.status_code for c in calls]


def test_a_file_goes_into_the_clients_folder_and_only_their_own_files_answer(world):
    qid = _sent(world)
    _ok(world.api.put(f"/api/portal/self/questions/{qid}/draft", json={"answers": {"sold": "yes", "what": "A flat"}}))
    sent = _ok(world.api.post(f"/api/portal/self/questions/{qid}/files/papers", files={"file": ("deed.pdf", io.BytesIO(PDF), "application/pdf")}))
    [doc] = world.db.rows("client_documents")
    assert doc["client_id"] == CLIENT and doc["tags"] == ["portal", f"questions:{qid}", "question:papers"]
    assert world.logged[-1] == ("client_document", "portal_upload", None, "owner@client.example")
    mine = _ok(world.api.get("/api/portal/self/questions"))["questionnaires"][0]
    assert mine["answers"]["papers"] == [sent["id"]] and mine["answers"]["what"] == "A flat" and mine["files"][0]["file_name"] == "deed.pdf"
    world.db.seed("client_documents", {"id": "d-theirs", "firm_id": FIRM, "client_id": CLIENT, "tags": ["portal", "request:r"], "deleted_at": None, "file_name": "secret.pdf"})
    _send(world, qid, {"sold": "yes", "what": "A flat", "papers": [sent["id"], "d-theirs"]})
    assert world.db.rows("client_questionnaire_answers")[0]["answers"]["papers"] == [sent["id"]]
    assert _staff(world, qid)["lines"][2] == {"key": "papers", "section": None, "words": "The papers", "answer": "deed.pdf", "answered": True, "files": [sent["id"]]}
    assert world.api.post(f"/api/portal/self/questions/{qid}/files/what", files={"file": ("a.pdf", io.BytesIO(PDF), "application/pdf")}).status_code == 404


# ---- the preparer's work ----------------------------------------------------------------------------------------------------------------------

def test_a_piece_of_work_is_ticked_against_its_answer_and_a_changed_answer_opens_it(world):
    qid = _sent(world)
    _send(world, qid, {"sold": "yes", "what": "A flat"})
    assert [(p["key"], p["done"]) for p in _staff(world, qid)["work"]] == [("what", False)], "rent was not answered, so it makes no work"
    _ok(world.api.post(f"/api/questionnaires/{qid}/work/what", json={"done": True}))
    [piece] = _staff(world, qid)["work"]
    assert piece["done"] and piece["done_by"] == "Priya Partner" and not piece["changed_since"] and world.logged[-1][:3] == ("client_questionnaire", "work_done", "a-1")
    _send(world, qid, {"sold": "yes", "what": "Two flats", "rent": 500})
    work = {p["key"]: p for p in _staff(world, qid)["work"]}
    assert not work["what"]["done"] and work["what"]["changed_since"] and not work["rent"]["done"]
    _ok(world.api.post(f"/api/questionnaires/{qid}/work/what", json={"done": True}))
    _ok(world.api.post(f"/api/questionnaires/{qid}/work/what", json={"done": False}))
    assert not _staff(world, qid)["work"][0]["done"]
    assert world.api.post(f"/api/questionnaires/{qid}/work/sold", json={"done": True}).status_code == 404


def test_a_tick_is_put_on_what_a_colleague_ticked_in_between(world, monkeypatch):
    qid = _sent(world)
    _send(world, qid, {"sold": "yes", "what": "A flat", "rent": 500})
    stale = dict(svc.the_one(world.db, FIRM, qid))
    svc.tick(world.db, PARTNER, dict(stale), "rent", True)
    svc.tick(world.db, PARTNER, {**stale, "updated_at": "2020-01-01T00:00:00+00:00", "work_done": {}}, "what", True)
    assert {p["key"]: p["done"] for p in _staff(world, qid)["work"]} == {"what": True, "rent": True}, "one tick wrote over the other"


# ---- the firm's lists -------------------------------------------------------------------------------------------------------------------------

def test_changing_or_putting_away_a_list_leaves_what_was_sent(world):
    list_id = _own_list(world)
    qid = _ok(world.api.post("/api/questionnaires", json={"client_id": CLIENT, "list_id": list_id}))["id"]
    _ok(world.api.put(f"/api/questionnaires/lists/{list_id}", json={"name": "New", "purpose": "gst", "questions": QUESTIONS[:1]}))
    assert len(_ok(world.api.get("/api/portal/self/questions"))["questionnaires"][0]["questions"]) == 4
    _ok(world.api.post(f"/api/questionnaires/lists/{list_id}/archive"))
    names = [one["name"] for one in _ok(world.api.get("/api/questionnaires/lists"))["lists"]]
    assert "New" not in names and names[:2] == [v[0] for v in questionnaire_lists.BUILT_IN.values()]
    assert world.api.post("/api/questionnaires", json={"client_id": CLIENT, "list_id": list_id}).status_code == 409
    assert _staff(world, qid)["title"] == "Sales"
    assert world.api.post("/api/questionnaires", json={"client_id": CLIENT}).status_code == 422
    assert world.api.post("/api/questionnaires", json={"client_id": CLIENT, "list_key": "gst_month", "assigned_to": "u-nobody"}).status_code == 404


def test_the_mail_says_where_to_answer_and_quotes_no_question(monkeypatch):
    from services import email_service
    sent = []
    monkeypatch.setattr(email_service, "_send", lambda to, subject, html, **_k: sent.append((subject, html)) or True)
    email_service.send_questions_notice("a@b.example", "Meena", "Shah & Co", "Your <year>", "31 Jul 2027", "Please add the rent", "https://portal", again=True)
    [(subject, html)] = sent
    assert "Your <year>" in subject and "&lt;year&gt;" in html and "31 Jul 2027" in html and "Please add the rent" in html and "asked for your answers again" in html


def test_the_browser_and_the_server_ask_the_same_questions():
    import json
    import pathlib
    vectors = json.loads((pathlib.Path(__file__).resolve().parents[3] / "shared" / "questionnaire-vectors.json").read_text(encoding="utf-8"))
    assert rule.problem_with(vectors["questions"]) is None and len(vectors["cases"]) >= 5
    for case in vectors["cases"]:
        assert [q["key"] for q in rule.asked(vectors["questions"], case["answers"])] == case["asked"], case["answers"]
