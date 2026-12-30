"""The AI inside a client's workspace keeps its chats on the server, the person's own, and reads the client's books
(POST-A-677, the owner's design of 7-12-2026, IST).

Asserted by calling the real assistant route against a stand-in Groq (the same fixtures as the model test):
  * a question about a client starts a chat only once the model has answered, keeps both turns, and returns its id;
  * the next question in that chat replays the SERVER's turns, not whatever the browser sends;
  * another member's chat, or one about another client, is not found and its turns reach nobody's prompt;
  * the prompt carries the books' own totals for the year to date, and a statement that could not be read is said so;
  * a model failure leaves no empty chat behind;
  * the chat list can be read for one client.
"""
from __future__ import annotations

import httpx
import pytest

import repositories.ai_copilot_repository as repo_mod
import routers.ai_copilot_v2 as convs_router
from domain.ai.client_brief import build_books_brief
from repositories.ai_copilot_repository import MOCK_CONVERSATIONS, MOCK_MESSAGES, ai_copilot_repo
from routers import assistant as assistant_router
import tests.test_an_ai_answer_comes_from_the_configured_model_or_says_why_not as model_test

# The stand-in Groq and the test app are the model test's own fixtures, taken by name so pytest finds them here.
PARTNER = model_test.PARTNER
groq = model_test.groq
client = model_test.client

CLIENT = "client-1"


@pytest.fixture(autouse=True)
def store(monkeypatch):
    monkeypatch.setattr(repo_mod, "_USE_MOCK", True)
    convs, msgs = list(MOCK_CONVERSATIONS), list(MOCK_MESSAGES)
    MOCK_CONVERSATIONS.clear()
    MOCK_MESSAGES.clear()
    import core.authz as authz
    monkeypatch.setattr(authz, "assert_client_access", lambda user, cid: None)
    monkeypatch.setattr(assistant_router, "_client_brief", lambda cid, user: None)
    monkeypatch.setattr(assistant_router, "_books_brief", lambda cid, user: "BOOKS: net profit Rs 13,67,200.00")
    yield
    MOCK_CONVERSATIONS[:] = convs
    MOCK_MESSAGES[:] = msgs


def _ask(client, question, conversation_id=None, history=None):
    body = {"question": question, "client_id": CLIENT}
    if conversation_id:
        body["conversation_id"] = conversation_id
    if history:
        body["conversation_history"] = history
    return client.post("/api/assistant", json=body)


def test_a_client_question_starts_a_chat_keeps_both_turns_and_reads_the_books(groq, client):
    r = _ask(client, "What is the profit this year?")
    assert r.status_code == 200, r.text
    cid = r.json()["data"]["conversation_id"]
    conv = ai_copilot_repo.get_conversation(PARTNER["firm_id"], cid, user_id=PARTNER["auth_user_id"])
    assert conv["context_type"] == "client" and conv["context_id"] == CLIENT
    assert conv["title"] == "What is the profit this year?"
    assert [(m["role"], m["content"]) for m in ai_copilot_repo.list_messages(cid, firm_id=PARTNER["firm_id"])] == [
        ("user", "What is the profit this year?"), ("assistant", "GSTR-1 is due on the 11th.")]
    system = [m["content"] for m in groq.sent[-1]["messages"] if m["role"] == "system"]
    assert any("BOOKS: net profit" in s for s in system)


def test_the_next_question_replays_the_servers_turns_not_the_browsers(groq, client):
    cid = _ask(client, "First question").json()["data"]["conversation_id"]
    _ask(client, "Second question", conversation_id=cid,
         history=[{"role": "assistant", "content": "A turn the browser invented"}])
    sent = [(m["role"], m["content"]) for m in groq.sent[-1]["messages"] if m["role"] != "system"]
    assert sent == [("user", "First question"), ("assistant", "GSTR-1 is due on the 11th."), ("user", "Second question")]


def test_another_members_chat_or_another_clients_is_not_found(groq, client):
    theirs = ai_copilot_repo.create_conversation(PARTNER["firm_id"], "someone-else", {"context_type": "client", "context_id": CLIENT})
    ai_copilot_repo.add_message(PARTNER["firm_id"], theirs["id"], "user", "Their secret question")
    other_client = ai_copilot_repo.create_conversation(PARTNER["firm_id"], PARTNER["auth_user_id"], {"context_type": "client", "context_id": "client-2"})
    for cid in (theirs["id"], other_client["id"]):
        assert _ask(client, "Q", conversation_id=cid).status_code == 404
    assert not any("Their secret question" in str(s) for s in groq.sent)


def test_a_model_failure_leaves_no_empty_chat(groq, client):
    groq.respond = lambda req: httpx.Response(401, json={"error": {"message": "bad key"}})
    assert _ask(client, "What is the profit?").status_code != 200
    assert MOCK_CONVERSATIONS == [] and MOCK_MESSAGES == []


def test_a_general_question_keeps_no_chat_and_returns_the_answer_alone(groq, client):
    r = client.post("/api/assistant", json={"question": "When is GSTR-1 due?"})
    data = r.json()["data"]
    assert data["answer"] == "GSTR-1 is due on the 11th." and set(data) == {"answer", "law"}
    # The model named no passage it was shown, so none is put under its answer and the answer says so (POST-C-025).
    assert data["law"]["quotations"] == [] and "nothing is quoted" in data["law"]["note"]
    assert MOCK_CONVERSATIONS == []


def test_the_chat_list_can_be_read_for_one_client():
    me = PARTNER["auth_user_id"]
    a = ai_copilot_repo.create_conversation(PARTNER["firm_id"], me, {"context_type": "client", "context_id": CLIENT})
    ai_copilot_repo.create_conversation(PARTNER["firm_id"], me, {"context_type": "client", "context_id": "client-2"})
    ai_copilot_repo.create_conversation(PARTNER["firm_id"], me, {"context_type": "global"})
    out = convs_router.list_conversations(is_archived=False, limit=30, context_id=CLIENT, current_user=PARTNER)
    assert [c["id"] for c in out["data"]["conversations"]] == [a["id"]]


def test_the_books_brief_says_the_totals_and_says_what_could_not_be_read():
    pl = {"revenue": {"total_paise": 548170000}, "cost_of_sales": {"total_paise": 301250000},
          "operating_expenses": {"total_paise": 110200000}, "net_profit_paise": 136720000}
    bs = {"total_assets_paise": 341810000, "total_liabilities_equity_paise": 341810000}
    text = build_books_brief("2026-27", "2026-04-01", "2026-12-11", pl, bs)
    assert "revenue Rs 54,81,700.00" in text and "expenses Rs 41,14,500.00" in text and "net profit Rs 13,67,200.00" in text
    assert "total assets Rs 34,18,100.00" in text
    assert "do not recompute" in text
    loss = build_books_brief("2026-27", "2026-04-01", "2026-12-11", {**pl, "net_profit_paise": -5000}, None)
    assert "net loss Rs 50.00" in loss and "balance sheet as at 11 Dec 2026 could not be read" in loss
