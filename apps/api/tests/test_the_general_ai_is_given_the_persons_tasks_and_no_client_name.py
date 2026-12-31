"""The general AI is given the person's own open tasks with every client as a token, and a change it proposes is only a proposal.

POST-A-677, the owner's design of 7-12-2026 (IST): the general AI reads no client's data; it answers about the person's own work
and proposes a task update that a Confirm button applies; the server builds the task list and matches a client's name itself,
so no name goes to the AI provider. These hold:
  * the list is the person's open tasks, earliest due first, each client a token, a name in a title replaced;
  * no client's name reaches the model: not in the list, the question, nor an earlier turn replayed with it (an earlier
    question sent into a client used to be replayed, its name with it), and a client the caller may not open included;
  * the reply is read back to names, so the person reads them;
  * a proposal is cut from the reply and returned, checked against the Tasks screen's moves, and a bad one is dropped in words;
  * a question about the person's tasks that names a client with a task on the list is answered here, any other question
    naming a client is still sent into the client;
  * the route that shows the list answers a failed read with a 503 in words, never an empty list.
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

import services.ai_copilot_service as svc
from domain.ai.my_tasks import TaskBrief, open_tasks, parse_proposal
from services.task_service import VALID_TRANSITIONS

TODAY = date(2026, 12, 12)
CLIENTS = [{"id": "c1", "client_name": "Sharma Traders"},
           {"id": "c2", "client_name": "Demo Fabrication Works Private Limited"},
           {"id": "c3", "client_name": "Hidden Hotels Limited"}]
TASKS = [
    {"id": "t-late", "client_id": "c2", "title": "Reconcile Demo Fabrication Works bank", "status": "in_progress",
     "priority": "high", "due_date": "2026-12-10"},
    {"id": "t-gst", "client_id": "c1", "title": "File GSTR-3B for Sharma Traders", "status": "todo", "priority": "high",
     "due_date": "2026-12-20"},
    {"id": "t-none", "client_id": "c1", "title": "Call about TDS", "status": "todo", "priority": "low", "due_date": None},
    {"id": "t-done", "client_id": "c1", "title": "Old", "status": "completed", "priority": "low", "due_date": "2026-12-01"},
]


def brief(tasks=TASKS, clients=CLIENTS[:2]) -> TaskBrief:
    return TaskBrief(tasks, clients, TODAY)


def test_the_list_is_the_open_tasks_earliest_due_first_and_no_due_day_last():
    assert [t["id"] for t in open_tasks(TASKS)] == ["t-late", "t-gst", "t-none"]
    b = brief()
    assert [r["ref"] for r in b.refs] == ["T1", "T2", "T3"]
    assert b.refs[0]["client_name"] == "Demo Fabrication Works Private Limited"


def test_each_client_is_a_token_and_no_name_is_in_the_block():
    b = brief()
    block = b.block()
    assert "client C1" in block and "client C2" in block
    for name in ("Sharma", "Demo Fabrication"):
        assert name not in block
    assert "2 days overdue" in block and "no due day" in block
    assert "PROPOSE T<n> status=" in block


def test_a_name_is_replaced_by_its_token_or_by_a_client_and_read_back():
    b = brief()
    assert b.tokenise("what about sharma  traders?") == "what about client C2?"
    # A title typed without the legal ending is matched too: the CA wrote "Demo Fabrication Works", the client is "... Private
    # Limited". Before this, that title reached the model with the name in it.
    assert b.tokenise("Reconcile Demo Fabrication Works bank") == "Reconcile client C1 bank"
    everyone = TaskBrief([], CLIENTS, TODAY)
    assert everyone.tokenise("and Hidden Hotels Limited") == "and a client"
    assert b.read_back("Finish [client C1] first, then client C2.") == (
        "Finish Demo Fabrication Works Private Limited first, then Sharma Traders.")


def test_a_list_too_long_says_how_many_were_left_out():
    many = [{"id": f"t{i}", "client_id": "c1", "title": f"Task {i}", "status": "todo", "priority": "low",
             "due_date": "2026-12-20"} for i in range(25)]
    b = brief(many)
    assert len(b.refs) == 20 and b.left_out == 5 and "5 more open tasks not listed" in b.block()


@pytest.mark.parametrize("line, field, to", [
    ("PROPOSE T2 status=in_progress", "status", "in_progress"),
    ("**PROPOSE T1 status=completed**", "status", "completed"),
    ("PROPOSE T3 due=2026-12-31", "due_date", "2026-12-31"),
])
def test_a_proposal_is_cut_from_the_reply_and_returned(line, field, to):
    text, proposal, note = parse_proposal(f"I suggest this.\n{line}", brief(), VALID_TRANSITIONS)
    assert text == "I suggest this." and note is None
    assert proposal["field"] == field and proposal["to"] == to and proposal["task_id"]


@pytest.mark.parametrize("line, words", [
    ("PROPOSE T9 status=completed", "not on your list"),
    ("PROPOSE T2 status=completed", "cannot move from To do straight to Completed"),
    ("PROPOSE T2 status=archived", "does not exist"),
    ("PROPOSE T2 status=todo", "already To do"),
    ("PROPOSE T3 due=2026-02-30", "not a calendar day"),
    ("PROPOSE T2 please mark it", "could not read"),
])
def test_a_bad_proposal_is_dropped_in_words_and_its_line_is_never_shown(line, words):
    text, proposal, note = parse_proposal(f"Here is my answer.\n{line}", brief(), VALID_TRANSITIONS)
    assert proposal is None and words in note
    assert "PROPOSE" not in text


class _Repo:
    def __init__(self, earlier=()):
        self.added = [dict(m) for m in earlier]

    def add_message(self, firm_id, conversation_id, role, content, tokens_used=None, metadata=None, model_used=None):
        m = {"id": f"m{len(self.added)}", "role": role, "content": content, "metadata": metadata or {}}
        self.added.append(m)
        return m

    def list_messages(self, conversation_id, limit=20, *, firm_id):
        return list(self.added)


@pytest.fixture
def service(monkeypatch):
    def make(reply, earlier=()):
        s = svc.AICopilotService.__new__(svc.AICopilotService)
        s._repo = _Repo(earlier)
        sent = []

        async def _call(messages):
            sent.append(messages)
            return reply, 10
        monkeypatch.setattr(s, "_call_groq", _call)
        monkeypatch.setattr(s, "_build_context", lambda *a, **k: "CONTEXT")
        monkeypatch.setattr(s, "_generate_suggestions", lambda *a, **k: [])
        monkeypatch.setattr(svc, "_get_client_repo",
                            lambda: type("R", (), {"find_all": staticmethod(lambda firm_id: CLIENTS)}))
        return s, sent
    return make


def _chat(s, question, allowed=frozenset({"c1", "c2"}), with_tasks=True):
    return asyncio.run(s.chat(firm_id="F", user_id="u", conversation_id="conv", user_message=question,
                              context_type="global", allowed_client_ids=set(allowed),
                              task_brief=brief() if with_tasks else None,
                              task_brief_gap=None if with_tasks else "Your tasks could not be read just now.",
                              task_moves=VALID_TRANSITIONS))


def _everything_sent(sent) -> str:
    return "\n".join(m["content"] for call in sent for m in call)


def test_no_client_name_reaches_the_model_from_the_list_the_question_or_an_earlier_turn(service):
    earlier = [{"role": "user", "content": "Is GSTR-3B for Hidden Hotels Limited filed?"},
               {"role": "assistant", "content": "That question is about Sharma Traders. Choose the client below."}]
    s, sent = service("Start with client C1.\nPROPOSE T2 status=in_progress", earlier)
    _chat(s, "Which of my tasks for Sharma Traders should I start today?")
    assert sent, "a question about the person's own tasks was sent elsewhere"
    everything = _everything_sent(sent)
    for name in ("Sharma", "Demo Fabrication", "Hidden Hotels"):
        assert name not in everything, f"{name} reached the model"
    assert "client C2" in everything and "YOUR TASKS" in everything


def test_the_reply_is_read_back_to_names_and_the_proposal_is_returned_not_made(service):
    s, _sent = service("Start with client C1.\nPROPOSE T2 status=in_progress")
    out = _chat(s, "What should I start on my tasks?")
    assert out["message"]["content"] == "Start with Demo Fabrication Works Private Limited."
    p = out["proposed_update"]
    assert p["task_id"] == "t-gst" and p["field"] == "status" and p["to"] == "in_progress"
    assert "Sharma Traders" in p["sentence"] and "To do now" in p["sentence"]
    assert out["message"]["metadata"]["proposed_update"] == p
    assert [r["ref"] for r in out["my_tasks"]] == ["T1", "T2", "T3"]


def test_a_question_naming_a_client_that_is_not_about_tasks_is_still_sent_into_the_client(service):
    s, sent = service("unused")
    out = _chat(s, "What is the profit of Sharma Traders?")
    assert not sent and out["ask_inside_client"] == [{"id": "c1", "client_name": "Sharma Traders"}]


def test_tasks_that_could_not_be_read_are_said_to_the_model_and_nothing_is_proposed(service):
    s, sent = service("You have nothing.\nPROPOSE T1 status=completed")
    out = _chat(s, "What are my tasks?", with_tasks=False)
    assert "could not be read" in _everything_sent(sent) and "propose no change" in _everything_sent(sent)
    assert out["proposed_update"] is None and out["my_tasks"] is None and "could not be read" in out["my_tasks_gap"]


def test_the_route_that_shows_the_list_says_a_failed_read_in_words(monkeypatch):
    from fastapi import HTTPException

    import routers.ai_copilot_v2 as route
    import services.my_tasks_service as mts
    monkeypatch.setattr(mts, "brief_for", lambda user, scope: (None, "Your tasks could not be read just now."))
    with pytest.raises(HTTPException) as e:
        route.my_tasks(current_user={"id": "u", "firm_id": "F"})
    assert e.value.status_code == 503 and "could not be read" in e.value.detail
    monkeypatch.setattr(mts, "brief_for", lambda user, scope: (brief(), None))
    out = route.my_tasks(current_user={"id": "u", "firm_id": "F"})
    assert [r["id"] for r in out["data"]["tasks"]] == ["t-late", "t-gst", "t-none"]


def test_the_service_reads_only_the_callers_own_tasks_of_clients_they_may_open(monkeypatch):
    import services.my_tasks_service as mts
    from repositories.client_repository import client_repo
    from repositories.task_repository import task_repo
    asked = {}

    def find_all(**kw):
        asked.update(kw)
        return TASKS + [{"id": "t-hidden", "client_id": "c3", "title": "x", "status": "todo", "priority": "low"}]
    monkeypatch.setattr(task_repo, "find_all", find_all)
    monkeypatch.setattr(client_repo, "find_all", lambda **kw: CLIENTS)
    scope = lambda user, rows: [r for r in rows if r.get("client_id") != "c3"]   # noqa: E731
    monkeypatch.setattr(mts, "effective_client_ids", lambda user: {"c1", "c2"})
    b, gap = mts.brief_for({"id": "user-internal", "firm_id": "F"}, scope)
    assert gap is None and asked["assigned_to"] == "user-internal" and asked["firm_id"] == "F"
    assert "t-hidden" not in [r["id"] for r in b.refs]
    monkeypatch.setattr(task_repo, "find_all", lambda **kw: (_ for _ in ()).throw(RuntimeError("down")))
    b, gap = mts.brief_for({"id": "user-internal", "firm_id": "F"}, scope)
    assert b is None and "could not be read" in gap
